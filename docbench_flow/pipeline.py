"""Three-engine document workflow.

This module treats parsing as evidence collection. It never combines text from
different candidates into a new sentence and never hides a disagreement.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

import pymupdf

from lab import core
from lab.config import configure, fingerprint, profiles
from lab.formats import canonical

from .checks import decide, consensus_report

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"
DEFAULT_ENGINES = ("paddle_vl_18", "mineru_cloud_vlm", "magpie_qwen4")
PADDLE_FLOW_PROMPT = (
    "严格转录当前页面，不要解释或总结。所有可见文字和每一个数字必须保留。"
    "发现表格时必须输出一个完整的 HTML table，使用 rowspan 和 colspan 表示合并单元格，"
    "保留所有行、列、空白单元格和合并关系，不要把表格压成段落。"
    "保留表头与表体的对应关系，保留负号、百分号、日期和页码。"
    "图表无法可靠转成数据时只保留标题、坐标轴、图例和可见标签，不要猜测曲线数值。"
)
PADDLE_COMPACT_PROMPT = (
    "严格转录当前页面，不要解释或总结。保留所有可见文字、数字、符号和阅读顺序。"
    "表格必须输出 HTML table，并用 rowspan/colspan 表示真实合并单元格。"
    "空白单元格只输出空的 td/th，不要输出 □、☐ 或连续占位字符，不要逐个描述空白方框。"
    "不要猜测图表数值，保留标题、坐标轴、图例和可见标签。"
)


def _pdf_pages(data: bytes) -> int:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return len(doc)


def _worker(path: Path, digest: str, pages: int, engine: dict[str, Any], folder: Path) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    job = {"path": str(path), "sha256": digest, "pages": pages, "uid": digest[:24], "pack": "flow", "ext": "pdf", "engine": engine, "folder": str(folder)}
    started = time.time()
    proc = subprocess.Popen(
        [sys.executable, "-m", "lab.worker"],
        cwd=str(Path(__file__).resolve().parents[1]),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        output, error = proc.communicate(core.dump(job) + b"\n", timeout=engine["timeout"] + 20)
        if len(output) > 2 * 1024 * 1024:
            return {"ok": False, "error": "工作进程响应超过 2 MiB", "elapsed": time.time() - started}
        lines = output.splitlines()
        result = core.loads(lines[-1]) if lines else {"ok": False, "error": "工作进程无响应"}
        if not result.get("ok") and error:
            result.setdefault("error", "工作进程失败")
        return result
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()
        return {"ok": False, "timeout": True, "error": "引擎超时", "elapsed": time.time() - started}


def _run_vision_pages(path: Path, digest: str, pages: int, engine: dict[str, Any], engine_id: str, run_dir: Path) -> dict[str, Any]:
    """Run visual engines one page at a time so a truncated page is recoverable."""
    all_pages: list[dict[str, Any]] = []
    raw: list[dict[str, Any]] = []
    started = time.time()
    failures = 0
    retry_pages: list[int] = []
    with pymupdf.open(path) as doc, tempfile.TemporaryDirectory(prefix="flow-pages-") as temp:
        temp_root = Path(temp)
        for index in range(pages):
            one = pymupdf.open()
            one.insert_pdf(doc, from_page=index, to_page=index)
            one_path = temp_root / f"page-{index + 1:04}.pdf"
            one.save(one_path)
            one.close()
            one_data = one_path.read_bytes()
            one_digest = core.sha(one_data)
            page_folder = run_dir / "engines" / engine_id / f"page-{index + 1:04}"
            page_engine = dict(engine, params=dict(engine["params"]))
            result = _worker(one_path, one_digest, 1, page_engine, page_folder)
            prediction = core.read(page_folder / "prediction.json") if result.get("ok") else None
            if not result.get("ok") and engine_id == "paddle_vl_18":
                retry_engine = dict(engine, params=dict(engine["params"], prompt=PADDLE_COMPACT_PROMPT))
                retry_pages.append(index + 1)
                retry_folder = run_dir / "engines" / engine_id / f"page-{index + 1:04}-retry"
                result = _worker(one_path, one_digest, 1, retry_engine, retry_folder)
                prediction = core.read(retry_folder / "prediction.json") if result.get("ok") else None
            raw.extend(result.get("raw", []))
            if result.get("ok") and isinstance(prediction, dict) and len(prediction.get("pages", [])) == 1:
                page = dict(prediction["pages"][0])
                page["number"] = index + 1
                all_pages.append(page)
            else:
                failures += 1
                all_pages.append({"number": index + 1, "text": "", "tables": [], "warnings": [result.get("error", "页面解析失败"), "page incomplete"]})
    status = "ok" if failures == 0 else "partial" if all_pages and failures < len(all_pages) else "failed"
    return {"engine": engine_id, "status": status, "elapsed": time.time() - started, "prediction": {"paginated": True, "pages": all_pages}, "error": "" if status == "ok" else f"{failures} 页失败", "raw": raw, "retry_pages": retry_pages, "retry_config_fingerprint": fingerprint(dict(engine, params=dict(engine["params"], prompt=PADDLE_COMPACT_PROMPT))) if retry_pages else ""}


def _run_engine(path: Path, digest: str, pages: int, engine_id: str, run_dir: Path) -> dict[str, Any]:
    engine = configure(engine_id)
    if engine_id == "paddle_vl_18":
        # The historical profile used ``OCR:`` and often returned plain text
        # for tables. Keep the shared profile untouched and use the workflow's
        # structured-output contract only inside this new service.
        engine["params"] = dict(engine["params"], prompt=PADDLE_FLOW_PROMPT, max_tokens=8192)
    if engine["kind"] == "vision":
        result = _run_vision_pages(path, digest, pages, engine, engine_id, run_dir)
        result.update(config_fingerprint=fingerprint(engine), config_version=engine.get("version", ""))
        return result
    folder = run_dir / "engines" / engine_id
    folder.mkdir(parents=True, exist_ok=True)
    started = time.time()
    result = _worker(path, digest, pages, engine, folder)
    prediction = core.read(folder / "prediction.json") if result.get("ok") else {"paginated": True, "pages": []}
    return {
        "engine": engine_id,
        "status": "ok" if result.get("ok") else "failed",
        "elapsed": result.get("elapsed", time.time() - started),
        "prediction": prediction,
        "error": result.get("error", ""),
        "raw": result.get("raw", []),
        "config_fingerprint": fingerprint(engine),
        "config_version": engine.get("version", ""),
    }


class Pipeline:
    def __init__(self, run_root: Path = RUNS):
        self.run_root = run_root
        self.run_root.mkdir(parents=True, exist_ok=True)

    def run(self, source: Path, engines: tuple[str, ...] = DEFAULT_ENGINES, *, run_id: str | None = None) -> dict[str, Any]:
        source = source.resolve()
        if not source.is_file():
            raise ValueError("输入文件不存在")
        if source.stat().st_size > 200 * 1024 * 1024:
            raise ValueError("PDF 超过 200 MiB")
        data = source.read_bytes()
        if not data.startswith(b"%PDF"):
            raise ValueError("当前版本只接受 PDF")
        pages = _pdf_pages(data)
        digest = core.sha(data)
        run_id = run_id or time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:10]
        run_dir = self.run_root / run_id
        run_dir.mkdir(parents=True, exist_ok=False)
        (run_dir / "input.pdf").write_bytes(data)
        (run_dir / "input.sha256").write_text(digest + "\n")
        engines = tuple(dict.fromkeys(engines))
        if not engines:
            raise ValueError("至少需要一个解析引擎")
        snapshot = run_dir / "input.pdf"
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(engines)) as executor:
            futures = {executor.submit(_run_engine, snapshot, digest, pages, name, run_dir): name for name in engines}
            candidates = {}
            for future, name in ((f, n) for f, n in futures.items()):
                try:
                    candidates[name] = future.result()
                except Exception as exc:
                    candidates[name] = {"engine": name, "status": "failed", "elapsed": 0, "prediction": {"paginated": True, "pages": []}, "error": type(exc).__name__ + ": " + str(exc)[:300], "raw": []}
        decision_result = decide(candidates, pages)
        final_pages = []
        for page_no, engine_id in enumerate(decision_result["selected"]):
            if engine_id is None:
                final_pages.append({"number": page_no + 1, "text": "", "tables": [], "warnings": ["没有候选结果"]})
            elif page_no >= len(candidates[engine_id].get("prediction", {}).get("pages", [])):
                final_pages.append({"number": page_no + 1, "text": "", "tables": [], "warnings": ["候选结果缺页"]})
            else:
                final_pages.append(candidates[engine_id]["prediction"]["pages"][page_no])
        output = {"run_id": run_id, "source": source.name, "input_sha256": digest, "pages": pages, "engines": list(engines), "candidates": candidates, "decision": decision_result, "consensus": consensus_report(decision_result), "flow_version": "0.1.0", "created": time.time()}
        output["final_prediction"] = {"paginated": True, "pages": final_pages}
        core.save(run_dir / "final_prediction.json", output["final_prediction"])
        core.save(run_dir / "result.json", output)
        return output

    def replay(self, candidates: dict[str, dict[str, Any]], pages: int, *, run_id: str | None = None) -> dict[str, Any]:
        run_id = run_id or "replay-" + time.strftime("%Y%m%dT%H%M%S")
        run_dir = self.run_root / run_id
        run_dir.mkdir(parents=True, exist_ok=False)
        decision_result = decide(candidates, pages)
        output = {"run_id": run_id, "pages": pages, "engines": list(candidates), "candidates": candidates, "decision": decision_result, "consensus": consensus_report(decision_result), "replay": True, "created": time.time()}
        core.save(run_dir / "result.json", output)
        return output


def public_result(result: dict[str, Any]) -> dict[str, Any]:
    """Drop raw responses from API output while retaining audit references."""
    out = json.loads(json.dumps(result, ensure_ascii=False))
    for item in out.get("candidates", {}).values():
        item.pop("prediction", None)
        item.pop("raw", None)
    return out
