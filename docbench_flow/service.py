"""Loopback FastAPI service for the multi-engine workflow."""

from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse

from .pipeline import DEFAULT_ENGINES, Pipeline, public_result

app = FastAPI(title="DocBench Flow", version="0.1.0", docs_url="/docs", redoc_url=None)
pipeline = Pipeline()
jobs: dict[str, dict] = {}
lock = threading.Lock()
active = threading.BoundedSemaphore(2)
RUN_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

INDEX = """<!doctype html><meta charset=utf-8><title>DocBench Flow</title>
<style>body{font:15px -apple-system,BlinkMacSystemFont,sans-serif;max-width:960px;margin:40px auto;padding:0 20px;color:#202124}button{padding:10px 18px;border:0;background:#222;color:#fff;border-radius:6px}pre{background:#f6f7f8;padding:16px;white-space:pre-wrap}section{border:1px solid #ddd;padding:20px;border-radius:10px;margin:16px 0}</style>
<h1>DocBench Flow</h1><p>三路并行解析、结构校验、冲突保留。任何不确定结果都进入复核，不静默改写原文。</p>
<section><input id=f type=file accept="application/pdf"><label><input id=e type=text value="paddle_vl_18,mineru_cloud_vlm,magpie_qwen4" size=56></label><button onclick=go()>开始解析</button><pre id=o>请选择 PDF。</pre></section>
<script>async function go(){let f=document.querySelector('#f').files[0];if(!f)return;let d=new FormData();d.append('file',f);d.append('engines',document.querySelector('#e').value);o.textContent='已提交，正在运行解析…';let r=await fetch('/v1/documents',{method:'POST',body:d});let j=await r.json();if(!r.ok){o.textContent=JSON.stringify(j,null,2);return}let id=j.run_id;for(;;){await new Promise(x=>setTimeout(x,1500));let s=await (await fetch('/v1/runs/'+id)).json();o.textContent=JSON.stringify(s,null,2);if(['completed','failed'].includes(s.status))break}}</script>"""


def _work(run_id: str, path: Path, engines: tuple[str, ...]) -> None:
    try:
        with lock:
            jobs[run_id] = {"status": "running"}
        result = pipeline.run(path, engines=engines, run_id=run_id)
        with lock:
            jobs[run_id] = {"status": "completed", "result": public_result(result)}
    except Exception as exc:
        with lock:
            jobs[run_id] = {"status": "failed", "error": type(exc).__name__ + ": " + str(exc)[:300]}
    finally:
        active.release()


@app.get("/", response_class=HTMLResponse)
def index():
    return INDEX


@app.get("/health")
def health():
    return {"ok": True, "service": "docbench-flow", "engines": list(DEFAULT_ENGINES)}


@app.post("/v1/documents")
async def submit(file: UploadFile = File(...), engines: str = Form(",".join(DEFAULT_ENGINES))):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="当前版本只接受 PDF")
    if not active.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="当前已有两个批次运行，请稍后重试")
    run_id = uuid.uuid4().hex[:16]
    requested = tuple(dict.fromkeys(x.strip() for x in engines.split(",") if x.strip()))
    if not requested or any(x not in DEFAULT_ENGINES for x in requested):
        active.release()
        raise HTTPException(status_code=400, detail="仅支持 PaddleOCR-VL-1.8、MinerU VLM 和 Qwen4")
    path = pipeline.run_root / (run_id + ".input.pdf")
    try:
        data = await file.read(200 * 1024 * 1024 + 1)
        if len(data) > 200 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="PDF 超过 200 MiB")
        path.write_bytes(data)
    except BaseException:
        active.release()
        raise
    jobs[run_id] = {"status": "queued", "filename": file.filename, "engines": list(requested)}
    try:
        threading.Thread(target=_work, args=(run_id, path, requested), daemon=True).start()
    except Exception:
        active.release()
        jobs.pop(run_id, None)
        raise HTTPException(status_code=503, detail="无法启动解析任务")
    return {"run_id": run_id, "status": "queued"}


@app.get("/v1/runs/{run_id}")
def get_run(run_id: str):
    if not RUN_ID.fullmatch(run_id):
        raise HTTPException(status_code=400, detail="批次 ID 格式错误")
    if run_id in jobs:
        return {"run_id": run_id, **jobs[run_id]}
    path = pipeline.run_root / run_id / "result.json"
    if path.is_file():
        return {"run_id": run_id, "status": "completed", "result": public_result(__import__("json").loads(path.read_text()))}
    return {"run_id": run_id, "status": "missing"}


@app.get("/v1/runs/{run_id}/review")
def review(run_id: str):
    if not RUN_ID.fullmatch(run_id):
        raise HTTPException(status_code=400, detail="批次 ID 格式错误")
    item = jobs.get(run_id, {})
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
