"""Loopback FastAPI service for the multi-engine workflow."""

from __future__ import annotations

import json
import hashlib
import fcntl
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import HTMLResponse

from .pipeline import DEFAULT_ENGINES, Pipeline, public_result
from .tasks import TaskStore

pipeline = Pipeline()
MAX_ACTIVE_TASKS = 100
RUN_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

INDEX = """<!doctype html><meta charset=utf-8><title>DocBench Flow</title>
<style>body{font:15px -apple-system,BlinkMacSystemFont,sans-serif;max-width:960px;margin:40px auto;padding:0 20px;color:#202124}button{padding:10px 18px;border:0;background:#222;color:#fff;border-radius:6px}pre{background:#f6f7f8;padding:16px;white-space:pre-wrap}section{border:1px solid #ddd;padding:20px;border-radius:10px;margin:16px 0}</style>
<h1>DocBench Flow</h1><p>三路并行解析、结构校验、冲突保留。任何不确定结果都进入复核，不静默改写原文。</p>
<section><input id=f type=file accept="application/pdf,image/jpeg,image/png"><label><input id=e type=text value="paddle_vl_18,mineru_cloud_vlm,magpie_qwen4" size=56></label><button onclick=go()>开始解析</button><pre id=o>请选择 PDF、JPG 或 PNG。</pre></section>
<script>async function go(){let f=document.querySelector('#f').files[0];if(!f)return;let d=new FormData();d.append('file',f);d.append('engines',document.querySelector('#e').value);o.textContent='已提交，正在运行解析…';let r=await fetch('/v1/documents',{method:'POST',body:d});let j=await r.json();if(!r.ok){o.textContent=JSON.stringify(j,null,2);return}let id=j.run_id;for(;;){await new Promise(x=>setTimeout(x,1500));let s=await (await fetch('/v1/runs/'+id)).json();o.textContent=JSON.stringify(s,null,2);if(['completed','failed'].includes(s.status))break}}</script>"""


class TaskManager:
    """Small persistent queue with restart recovery.

    The executor is intentionally bounded.  SQLite is the source of truth for
    task status, so a process restart can requeue work without relying on a
    daemon thread that no longer exists.
    """

    def __init__(self, parser: Pipeline, max_workers: int = 2):
        self.pipeline = parser
        self.store = TaskStore(parser.run_root)
        self._lock_path = self.store.root / ".manager.lock"
        self._lock_file = self._lock_path.open("a+")
        try:
            fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self._lock_file.close()
            self.store.close()
            raise RuntimeError("DocBench Flow 已有实例占用同一运行目录") from exc
        self.executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="docbench-flow")
        self._lock = threading.RLock()
        self.recover()

    def _archive_partial(self, run_id: str) -> None:
        folder = self.pipeline.run_root / run_id
        if not folder.exists() or (folder / "result.json").is_file():
            return
        # Keep page-level and per-engine artifacts in place. Pipeline.run can
        # resume from them without repeating successful provider calls.
        marker = folder / ".resume"
        marker.write_text(f"recovered_at={time.time()}\n", encoding="utf-8")

    def recover(self) -> None:
        for task in self.store.active():
            is_judge = task.get("task_type") == "judge"
            source_run = task.get("metadata", {}).get("source_run_id") if is_judge else task["run_id"]
            result_name = "summary.json" if is_judge else "result.json"
            result_path = self.pipeline.run_root / str(source_run) / "judge" / result_name if is_judge else self.pipeline.run_root / task["run_id"] / result_name
            # A judge summary can exist while invalid pages are still waiting
            # for retry. Do not turn that partial summary into a terminal task
            # on restart.
            partial_judge = is_judge and _judge_needs_retry(str(source_run))
            if result_path.is_file() and not partial_judge:
                self.store.update(
                    task["run_id"],
                    status="completed",
                    result_path=str(result_path),
                    finished_at=time.time(),
                )
                continue
            self._archive_partial(task["run_id"])
            if task.get("status") == "running":
                self.store.update(task["run_id"], status="queued", error="进程重启后重新排队")
            self._submit(task["run_id"])

    def _submit(self, run_id: str) -> None:
        self.executor.submit(self._work, run_id)

    def enqueue(self, run_id: str) -> None:
        self._submit(run_id)

    def _work(self, run_id: str) -> None:
        task = self.store.get(run_id)
        if not task or task["status"] != "queued" or not self.store.claim(run_id):
            return
        task = self.store.get(run_id) or task
        self.store.update(run_id, error="")
        try:
            if task.get("task_type") == "judge":
                from .judge import judge_run

                source_run = task["metadata"]["source_run_id"]
                # Valid decisions, including REVIEW, are preserved by judge_run
                # while invalid or failed pages are retried.
                summary = judge_run(self.pipeline.run_root / source_run, force=True)
                result = {"flow_version": "0.1.0", "judge": summary}
                result_path = self.pipeline.run_root / source_run / "judge" / "summary.json"
            else:
                result = self.pipeline.run(
                    Path(task["input_path"]), engines=tuple(task["engines"]), run_id=run_id
                )
                result_path = self.pipeline.run_root / run_id / "result.json"
            current = self.store.get(run_id) or {}
            metadata = dict(current.get("metadata") or {})
            metadata["flow_version"] = result.get("flow_version", "")
            self.store.update(
                run_id,
                status="completed",
                result_path=str(result_path),
                finished_at=time.time(),
                metadata=metadata,
            )
        except Exception as exc:
            self.store.update(
                run_id,
                status="failed",
                finished_at=time.time(),
                error=type(exc).__name__ + ": " + str(exc)[:500],
            )

    def close(self) -> None:
        self.executor.shutdown(wait=True, cancel_futures=False)
        try:
            fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_UN)
        finally:
            self._lock_file.close()
        self.store.close()

    def status(self, run_id: str) -> dict:
        task = self.store.get(run_id)
        if not task:
            return {"run_id": run_id, "status": "missing"}
        out = {
            "run_id": run_id,
            "status": task["status"],
            "filename": task["filename"],
            "engines": task["engines"],
            "attempts": task["attempts"],
            "created_at": task["created_at"],
            "updated_at": task["updated_at"],
            "error": task.get("error") or "",
        }
        if task["status"] == "completed":
            path = Path(task["result_path"] or "")
            if path.is_file():
                try:
                    result = json.loads(path.read_text())
                except (OSError, json.JSONDecodeError) as exc:
                    out["status"] = "failed"
                    out["error"] = "结果文件损坏: " + type(exc).__name__
                    return out
                # Keep provider payloads and page predictions on disk for
                # audit, while the status endpoint exposes the same redacted
                # contract as the rest of the HTTP API.
                out["result"] = result if task.get("task_type") == "judge" else public_result(result)
        return out


manager: TaskManager | None = None


def get_manager() -> TaskManager:
    global manager
    if manager is None:
        manager = TaskManager(pipeline)
    return manager


def _judge_needs_retry(source_run_id: str) -> bool:
    summary_path = pipeline.run_root / source_run_id / "judge" / "summary.json"
    if not summary_path.is_file():
        return True
    try:
        summary = json.loads(summary_path.read_text())
    except (OSError, json.JSONDecodeError):
        return True
    return int(summary.get("valid", 0)) < int(summary.get("pages", 0)) or int(summary.get("errors", 0)) > 0


@asynccontextmanager
async def lifespan(_app):
    global manager
    current = get_manager()
    try:
        yield
    finally:
        current.close()
        manager = None


app = FastAPI(
    title="DocBench Flow",
    version="0.1.0",
    docs_url="/docs",
    redoc_url=None,
    lifespan=lifespan,
)


@app.get("/", response_class=HTMLResponse)
def index():
    return INDEX


@app.get("/health")
def health():
    return {"ok": True, "service": "docbench-flow", "engines": list(DEFAULT_ENGINES)}


@app.post("/v1/documents")
async def submit(
    file: UploadFile = File(...),
    engines: str = Form(",".join(DEFAULT_ENGINES)),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    current = get_manager()
    if not file.filename or Path(file.filename).suffix.lower() not in {".pdf", ".jpg", ".jpeg", ".png"}:
        raise HTTPException(status_code=400, detail="当前版本只接受 PDF、JPG/JPEG 或 PNG")
    requested = tuple(dict.fromkeys(x.strip() for x in engines.split(",") if x.strip()))
    if not requested or any(x not in DEFAULT_ENGINES for x in requested):
        raise HTTPException(status_code=400, detail="仅支持 PaddleOCR-VL-1.8、MinerU VLM 和 Qwen4")
    if idempotency_key and len(idempotency_key) > 128:
        raise HTTPException(status_code=400, detail="Idempotency-Key 过长")
    if current.store.count_active() >= MAX_ACTIVE_TASKS:
        raise HTTPException(status_code=429, detail="待处理任务过多，请稍后重试")
    run_id = uuid.uuid4().hex[:16]
    path = pipeline.run_root / (run_id + ".input.pdf")
    try:
        data = await file.read(200 * 1024 * 1024 + 1)
        if len(data) > 200 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="PDF 超过 200 MiB")
        path.write_bytes(data)
    except BaseException:
        raise
    try:
        digest = hashlib.sha256(data).hexdigest()
        created = current.store.create(
            run_id,
            filename=file.filename,
            input_path=path,
            engines=requested,
            idempotency_key=idempotency_key,
            metadata={"input_sha256": digest, "engines": list(requested)},
        )
    except Exception:
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail="任务已存在或无法写入任务队列")
    if created["run_id"] != run_id:
        path.unlink(missing_ok=True)
        existing_meta = created.get("metadata") or {}
        if existing_meta.get("input_sha256") != digest or tuple(existing_meta.get("engines", [])) != requested:
            raise HTTPException(status_code=409, detail="Idempotency-Key 已绑定其他输入或引擎集合")
        return {"run_id": created["run_id"], "status": created["status"], "reused": True}
    try:
        current.enqueue(run_id)
    except Exception:
        current.store.update(run_id, status="failed", error="无法启动解析任务", finished_at=time.time())
        raise HTTPException(status_code=503, detail="无法启动解析任务")
    return {"run_id": run_id, "status": "queued"}


@app.post("/v1/runs/{run_id}/judge")
def submit_judge(run_id: str):
    current = get_manager()
    if not RUN_ID.fullmatch(run_id):
        raise HTTPException(status_code=400, detail="批次 ID 格式错误")
    source = current.store.get(run_id)
    if not source or source.get("status") != "completed":
        raise HTTPException(status_code=409, detail="原解析批次尚未完成")
    if not (pipeline.run_root / run_id / "result.json").is_file():
        raise HTTPException(status_code=404, detail="原解析结果不存在")
    judge_key = "judge:" + run_id
    # Serialize lookup, retry and creation so concurrent POSTs cannot both
    # change a completed/failed task back to queued or enqueue two workers.
    with current._lock:
        existing_judge = current.store.by_idempotency(judge_key) or current.store.by_metadata("source_run_id", run_id, task_type="judge")
        if existing_judge and existing_judge.get("status") in ("queued", "running", "completed", "failed"):
            retry = existing_judge.get("status") == "failed" or (
                existing_judge.get("status") == "completed" and _judge_needs_retry(run_id)
            )
            if retry:
                current.store.update(
                    existing_judge["run_id"], status="queued", error="", finished_at=None
                )
                current.enqueue(existing_judge["run_id"])
                return {"run_id": existing_judge["run_id"], "source_run_id": run_id, "status": "queued", "retried": True}
            return {"run_id": existing_judge["run_id"], "source_run_id": run_id, "status": existing_judge["status"], "reused": True}
        if current.store.count_active() >= MAX_ACTIVE_TASKS:
            raise HTTPException(status_code=429, detail="待处理任务过多，请稍后重试")
        judge_id = "judge-" + uuid.uuid4().hex[:16]
        created = current.store.create(
            judge_id,
            filename=source["filename"],
            input_path=Path(source["input_path"]),
            engines=("magpie_qwen4",),
            task_type="judge",
            idempotency_key=judge_key,
            metadata={"source_run_id": run_id},
        )
        if created["run_id"] != judge_id:
            return {"run_id": created["run_id"], "source_run_id": run_id, "status": created["status"], "reused": True}
        current.enqueue(judge_id)
        return {"run_id": judge_id, "source_run_id": run_id, "status": "queued"}


@app.get("/v1/runs/{run_id}")
def get_run(run_id: str):
    if not RUN_ID.fullmatch(run_id):
        raise HTTPException(status_code=400, detail="批次 ID 格式错误")
    return get_manager().status(run_id)


@app.get("/v1/runs/{run_id}/review")
def review(run_id: str):
    if not RUN_ID.fullmatch(run_id):
        raise HTTPException(status_code=400, detail="批次 ID 格式错误")
    item = get_manager().status(run_id)
    if item.get("result"):
        return {"run_id": run_id, "review": item["result"].get("decision", {}).get("reviews", [])}
    path = pipeline.run_root / run_id / "result.json"
    if not path.is_file():
        return {"run_id": run_id, "review": []}
    import json
    result = json.loads(path.read_text())
    return {"run_id": run_id, "review": result.get("decision", {}).get("reviews", [])}


def _stored_result(run_id: str) -> dict:
    if not RUN_ID.fullmatch(run_id):
        raise HTTPException(status_code=400, detail="批次 ID 格式错误")
    path = pipeline.run_root / run_id / "result.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="批次不存在")
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail="批次结果损坏") from exc


@app.get("/v1/runs/{run_id}/prediction")
def prediction(run_id: str):
    """Return the selected prediction only. Raw provider responses stay on disk."""
    result = _stored_result(run_id)
    path = pipeline.run_root / run_id / "final_prediction.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="最终结果尚未生成")
    return {"run_id": run_id, "selected": result.get("decision", {}).get("selected", []), "prediction": json.loads(path.read_text())}


@app.get("/v1/runs/{run_id}/candidates/{engine}")
def candidate(run_id: str, engine: str):
    """Return one immutable candidate for an audit UI, without provider raw bytes."""
    result = _stored_result(run_id)
    item = result.get("candidates", {}).get(engine)
    if not item:
        raise HTTPException(status_code=404, detail="候选引擎不存在")
    return {"run_id": run_id, "engine": engine, "status": item.get("status"), "elapsed": item.get("elapsed"), "error": item.get("error", ""), "prediction": item.get("prediction", {})}
