"""Blind Qwen judge for stored multi-engine candidates.

The judge receives only the page image and anonymised candidate outputs.  It
does not receive standard answers, engine names, prior scores, or the flow's
selection.  Its response is a recommendation that is scored after the run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

import httpx
import pymupdf

from lab.config import configure, credential, fingerprint
from lab.core import atomic, dump, sha
from lab.media import render


JUDGE_PROMPT = """你是文档解析结果的盲审判官。你会看到一张 PDF 页面截图，以及若干匿名候选转录。
候选标签只代表不同输出，不代表模型名称。请把页面原文作为唯一事实来源，逐项检查文字、数字、阅读顺序、表格行列、合并单元格、表头归属、页码和图表标签。
请优先识别会影响检索、金额、日期、正负号、表格行列关系和原页定位的错误。无法从截图确认时选择 REVIEW。
禁止猜测缺失内容，禁止因为某个候选更长就偏好它，禁止合并不同候选的片段。
只返回 JSON，不要代码围栏，不要解释文字。格式必须是：
{"choice":"A|B|C|REVIEW","confidence":0.0,"reasons":["简短理由"]}
"""


def _short(value: Any, limit: int = 12000) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return text if len(text) <= limit else text[:limit] + "\n[候选输出截断，仅供盲审]"


def _parse(content: str, valid_choices: set[str] | None = None) -> dict[str, Any]:
    valid_choices = valid_choices or {"A", "B", "C"}
    match = re.search(r"\{.*\}", content or "", re.S)
    if not match:
        return {"choice": "REVIEW", "confidence": 0.0, "reasons": ["判官没有返回 JSON"], "valid": False}
    try:
        obj = json.loads(match.group(0))
        choice = str(obj.get("choice", "REVIEW")).upper()
        if choice != "REVIEW" and choice not in valid_choices:
            raise ValueError("choice 无效")
        confidence = float(obj.get("confidence", 0.0))
        confidence = max(0.0, min(1.0, confidence))
        reasons = obj.get("reasons", [])
        if isinstance(reasons, str):
            reasons = [reasons]
        if not isinstance(reasons, list):
            reasons = []
        return {
            "choice": choice,
            "confidence": confidence,
            "reasons": [str(x)[:300] for x in reasons[:5]],
            "valid": True,
        }
    except (ValueError, TypeError, json.JSONDecodeError):
        return {"choice": "REVIEW", "confidence": 0.0, "reasons": ["判官输出格式无效"], "valid": False}


def _labels(run_id: str, page: int, names: list[str]) -> dict[str, str]:
    # Stable per-page permutation prevents positional preference while keeping
    # the mapping auditable after the blind request has been frozen.
    seed = hashlib.sha256(f"{run_id}:{page}".encode()).digest()
    ordered = sorted(names, key=lambda name: hashlib.sha256(seed + name.encode()).digest())
    return {label: name for label, name in zip(("A", "B", "C")[: len(ordered)], ordered, strict=True)}


def _call_judge(
    image: bytes, prompt: str, engine: dict[str, Any], valid_choices: set[str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    params = dict(engine["params"])
    params.pop("dpi", None)
    params.pop("prompt", None)
    key = credential(engine)
    if engine.get("key_env") and not key:
        raise RuntimeError("判官凭证未配置")
    headers = {}
    if engine.get("key_env"):
        headers[engine.get("key_header", "Authorization")] = engine.get("key_prefix", "Bearer ") + key
    body = {
        **params,
        "temperature": 0,
        "max_tokens": 4096,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + __import__("base64").b64encode(image).decode()}},
                ],
            }
        ],
    }
    with httpx.Client(timeout=engine["timeout"], trust_env=False, follow_redirects=False) as client:
        response = client.post(engine["url"], headers=headers, json=body)
    if response.status_code != 200:
        raise RuntimeError(f"判官 HTTP {response.status_code}")
    try:
        raw = response.json() if response.content else {}
    except ValueError as exc:
        raise RuntimeError("判官返回非 JSON") from exc
    content = raw.get("choices", [{}])[0].get("message", {}).get("content", "")
    finish_reason = raw.get("choices", [{}])[0].get("finish_reason")
    parsed = _parse(content, valid_choices)
    if finish_reason == "length":
        parsed = {"choice": "REVIEW", "confidence": 0.0, "reasons": ["判官输出被截断"], "valid": False}
    return parsed, {"response": raw, "request_sha256": sha(dump(body))}


def judge_run(
    run_dir: Path,
    *,
    force: bool = False,
    force_valid: bool = False,
    pages: list[int] | None = None,
    engine_id: str = "magpie_qwen4",
) -> dict[str, Any]:
    run_dir = Path(run_dir)
    result = json.loads((run_dir / "result.json").read_text())
    source = run_dir / "input.pdf"
    if not source.is_file():
        raise FileNotFoundError(source)
    candidates = result.get("candidates", {})
    names = [x for x in ("paddle_vl_18", "mineru_cloud_vlm", "magpie_qwen4") if x in candidates]
    if len(names) < 2:
        raise ValueError("判官至少需要两路候选")
    page_count = int(result["pages"])
    requested = pages or list(range(1, page_count + 1))
    if any(p < 1 or p > page_count for p in requested):
        raise ValueError("判官页码越界")
    judge_dir = run_dir / "judge"
    judge_dir.mkdir(parents=True, exist_ok=True)
    attempts_dir = judge_dir / "attempts"
    engine = configure(engine_id)
    records = []
    with pymupdf.open(source) as doc:
        for page_no in requested:
            target = judge_dir / f"page-{page_no:04}.json"
            if target.is_file() and not force:
                try:
                    records.append(json.loads(target.read_text()))
                    continue
                except (OSError, json.JSONDecodeError):
                    # A torn page record is treated as an invalid attempt and
                    # repaired below instead of blocking the whole batch.
                    force = True
            if target.is_file() and force:
                try:
                    existing = json.loads(target.read_text())
                except (OSError, json.JSONDecodeError):
                    existing = {"result": {"valid": False}, "error": "损坏的判官页记录"}
                # A valid decision, including an explicit REVIEW, is an
                # auditable result and must not be silently replaced.  Force
                # only retries malformed, truncated, or failed calls unless
                # the caller explicitly opts into a new valid attempt.
                if existing.get("result", {}).get("valid") and not force_valid:
                    records.append(existing)
                    continue
                attempts_dir.mkdir(parents=True, exist_ok=True)
                existing_attempts = sorted(attempts_dir.glob(f"page-{page_no:04}.attempt-*.json"))
                backup = attempts_dir / f"page-{page_no:04}.attempt-{len(existing_attempts) + 1}.json"
                backup.write_bytes(target.read_bytes())
            labels = _labels(result["run_id"], page_no, names)
            sections = []
            for label, name in labels.items():
                page_list = candidates[name].get("prediction", {}).get("pages", [])
                page = page_list[page_no - 1] if page_no <= len(page_list) else {}
                sections.append(
                    f"\n===== 候选 {label} =====\n"
                    + _short(page.get("literal", page.get("text", "")) if isinstance(page, dict) else page)
                )
            prompt = JUDGE_PROMPT + "\n" + "".join(sections)
            try:
                image = render(source.read_bytes(), "pdf", page_no, engine["params"]["dpi"])
            except Exception as render_error:
                # Large camera/table pages can exceed the renderer's safety
                # bound at 160 DPI. Lower only this judge screenshot and keep
                # the original input and candidate artifacts untouched.
                fallback_dpi = max(72, int(engine["params"]["dpi"]) // 2)
                try:
                    image = render(source.read_bytes(), "pdf", page_no, fallback_dpi)
                except Exception:
                    raise render_error
            started = time.time()
            try:
                parsed, audit = _call_judge(image, prompt, engine, set(labels))
                error = ""
            except Exception as exc:
                parsed = {"choice": "REVIEW", "confidence": 0.0, "reasons": ["判官调用失败"], "valid": False}
                audit = {"response": {}, "request_sha256": ""}
                error = type(exc).__name__ + ": " + str(exc)[:300]
            record = {
                "run_id": result["run_id"],
                "page": page_no,
                "labels": labels,
                "candidate_sha256": {
                    label: sha(dump(candidates[name].get("prediction", {}).get("pages", [])[page_no - 1]))
                    if page_no <= len(candidates[name].get("prediction", {}).get("pages", []))
                    else ""
                    for label, name in labels.items()
                },
                "image_sha256": sha(image),
                "prompt_sha256": sha(prompt.encode()),
                "config_fingerprint": fingerprint(engine),
                "elapsed": time.time() - started,
                "result": parsed,
                "error": error,
                "raw": audit.get("response", {}),
                "request_sha256": audit.get("request_sha256", ""),
            }
            atomic(target, json.dumps(record, ensure_ascii=False, indent=2).encode())
            records.append(record)
    # A partial-page retry must not erase the summary for pages that were
    # already judged. Rebuild it from the complete page record set.
    records = []
    for page_path in sorted(judge_dir.glob("page-????.json")):
        if not (page_path.name.startswith("page-") and page_path.name.endswith(".json") and len(page_path.stem) == 9):
            continue
        try:
            records.append(json.loads(page_path.read_text()))
        except (OSError, json.JSONDecodeError):
            # Leave a missing/invalid page out of the operational summary so
            # valid<pages forces the next retry instead of crashing recovery.
            continue
    summary = {
        "run_id": result["run_id"],
        "pages": len(records),
        "valid": sum(bool(r["result"].get("valid")) for r in records),
        "review": sum(r["result"].get("choice") == "REVIEW" for r in records),
        "errors": sum(bool(r.get("error")) for r in records),
        "model": engine["params"]["model"],
        "engine_id": engine_id,
        "config_fingerprint": fingerprint(engine),
        "records": [r["page"] for r in records],
        "record_policy": "latest page files for operational summary; offline scoring uses first valid attempt per page",
    }
    atomic(judge_dir / "summary.json", json.dumps(summary, ensure_ascii=False, indent=2).encode())
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--force-valid", action="store_true")
    parser.add_argument("--engine", default="magpie_qwen4")
    parser.add_argument("--pages", nargs="*", type=int)
    args = parser.parse_args()
    print(
        json.dumps(
            judge_run(args.run_dir, force=args.force, force_valid=args.force_valid, pages=args.pages, engine_id=args.engine),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
