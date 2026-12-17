"""Loopback-only console. Browser never computes grades or renders model HTML."""

from __future__ import annotations

import secrets
import threading
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict

from . import service as svc
from .config import options
from .core import Invalid, dump, loads, pair, read, require
from .jobs import create, execute, gate, location, plan_for, write_state

STATIC = Path(__file__).resolve().parent / "static"
app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
token = secrets.token_hex(24)
slot = threading.Lock()
active = set()
render_slots = threading.BoundedSemaphore(2)


@app.middleware("http")
async def local(req: Request, call_next):
    host = req.headers.get("host", "")
    if host.split(":")[0] not in ("localhost", "127.0.0.1") or "@" in host:
        return JSONResponse({"message": "仅允许本机访问"}, 403)
    origin = req.headers.get("origin")
    if origin and origin != "http://" + host:
        return JSONResponse({"message": "禁止跨站访问"}, 403)
    if req.headers.get("sec-fetch-site") == "cross-site":
        return Response(status_code=403)
    if req.method != "GET":
        if req.method != "POST" or not secrets.compare_digest(req.headers.get("x-docbench", ""), token):
            return JSONResponse({"message": "请刷新本地页面"}, 403)
        size = req.headers.get("content-length", "")
        if not size.isdigit() or int(size) > 75 * 1024 * 1024:
            return JSONResponse({"message": "请求超过上限"}, 413)
    r = await call_next(req)
    r.headers["Cache-Control"] = "no-store"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; connect-src 'self'"
    )
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


@app.exception_handler(ValueError)
def fail(request, exc):
    return JSONResponse(
        {
            "message": str(exc)[:500]
            if isinstance(exc, Invalid)
            else "无效输入。请检查文件、JSON 或参数类型。"
        },
        400,
    )


@app.exception_handler(FileNotFoundError)
def missing(request, exc):
    return JSONResponse({"message": "缺少文件或运行记录，请检查数据包"}, 404)


@app.exception_handler(Exception)
def error(request, exc):
    return JSONResponse({"message": "操作失败，请查看本地终端。" + type(exc).__name__}, 500)


@app.get("/")
def index():
    return Response(
        (STATIC / "index.html").read_text(encoding="utf8").replace("@@TOKEN@@", token),
        media_type="text/html",
    )


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


@app.get("/app.js")
def script():
    return Response((STATIC / "app.js").read_bytes(), media_type="text/javascript")


@app.get("/style.css")
def css():
    return Response((STATIC / "style.css").read_bytes(), media_type="text/css")


def current(run):
    s = svc.status(run)
    if run in active and s["status"] == "interrupted":
        s["status"] = "queued"
    return s


@app.get("/api/init")
def init():
    return {
        "packs": svc.packs(),
        "engines": options(),
        "history": [current(s["id"]) for s in svc.history()],
    }


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    pack: str
    track: str = ""
    tag: str = ""
    split: str = ""
    ids: list[str] | None = None
    seed: int = 42
    limit: int = 0


@app.post("/api/select")
def select(q: Choice):
    return svc.selection(**q.model_dump())


@app.get("/api/pack/{pack}")
def pack_rows(pack: str):
    seal, rows = svc.dataset(pack)
    return Response(dump({"seal": seal, "rows": list(rows.values())}), media_type="application/json")


@app.post("/api/upload")
def upload(
    file: UploadFile = File(),
    answer: UploadFile | None = File(None),
    reviewed: bool = Form(False),
    track: str = Form("upload"),
):
    name = svc.upload(
        file.file.read(),
        file.filename,
        answer.file.read() if answer else None,
        reviewed=reviewed,
        truth_name=answer.filename if answer else "",
        track=track,
    )
    return {"pack": name}


@app.get("/api/truth/{pack}/{uid}")
def truth(pack: str, uid: str):
    s = svc.sample(pack, uid)
    return {"sample": s, "truth": pair(s)[1]}


def attachment(b, name):
    return Response(
        b,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@app.get("/api/file/{pack}/{uid}")
def file(pack: str, uid: str, truth: bool = False):
    s = svc.sample(pack, uid)
    b, t = pair(s)
    return attachment(dump(t) if truth else b, uid + (".json" if truth else "." + s["ext"]))


@app.get("/api/preview/{pack}/{uid}/{num}")
def preview(pack: str, uid: str, num: int, dpi: int = 144, renderer: str = "mupdf"):
    s = svc.sample(pack, uid)
    require(1 <= num <= s["pages"], "页码越界")
    with render_slots:
        b = pair(s)[0]
        image, warning = svc.isolated("render", b, s["ext"], num, dpi, renderer, diagnostics=True)
    return Response(
        image,
        media_type="image/png",
        headers={
            "X-Input-Sha256": s["sha256"],
            "X-Page": str(num),
            "X-Renderer": renderer,
            "X-Render-Warnings": "1" if warning else "0",
        },
    )


class Launch(Choice):
    engine: str
    params: dict | str
    timeout: int
    allow: bool = False
    revision: str
    expected_selection: str


class Approval(BaseModel):
    allow: bool = False


def schedule(fn, allow, resume=False):
    require(slot.acquire(blocking=False), "已有测试在运行，请等待或先暂停")
    try:
        run = fn()
        active.add(run)

        def task():
            try:
                execute(run, allow, resume)
            except Exception as exc:
                if isinstance(exc, Invalid) and "任务已在运行" in str(exc):
                    return
                try:
                    d = location(run)
                    s = read(d / "status.json")
                    write_state(
                        d,
                        plan_for(run),
                        "invalid",
                        s["done"],
                        str(exc)[:300] if isinstance(exc, Invalid) else "任务异常，请检查终端",
                    )
                finally:
                    import traceback

                    traceback.print_exc()
            finally:
                active.discard(run)
                slot.release()

        threading.Thread(target=task, daemon=False).start()
        return {"run": run}
    except Exception:
        slot.release()
        raise


@app.post("/api/runs")
def launch(q: Launch):
    require(q.revision and q.expected_selection, "请刷新引擎或样本")
    args = q.model_dump()
    if isinstance(q.params, str):
        args["params"] = loads(q.params)
        require(isinstance(args["params"], dict), "参数须是 JSON 对象")
    return schedule(lambda: create(**args), q.allow)


@app.get("/api/runs/{run}")
def get(run: str):
    return current(run)


@app.get("/api/runs/{run}/plan")
def plan(run: str):
    p = plan_for(run)
    return {k: v for k, v in p.items() if k != "items"}


@app.post("/api/runs/{run}/pause")
def pause(run: str):
    if run in active:
        (location(run) / "STOP").touch()
    else:
        svc.pause(run)
    return {"ok": True}


@app.post("/api/runs/{run}/resume")
def resume(run: str, a: Approval):
    require(current(run)["status"] in ("paused", "interrupted"), "当前状态不允许恢复")
    gate(plan_for(run)["engine"], a.allow)
    return schedule(lambda: run, a.allow, True)


@app.get("/api/runs/{run}/report")
def report(run: str):
    return svc.load_report(run)


@app.get("/api/runs/{run}/items")
def items(run: str, page: int = 1, filter: str = "", query: str = "", track: str = "", tag: str = ""):
    require(page > 0, "页码错误")
    require(svc.status(run)["status"] in ("completed", "paused"), "报告尚未就绪")
    rows = svc.results(run)

    def matches(r):
        return (
            (not query or query.lower() in (r["id"] + " " + " ".join(r["tags"])).lower())
            and (
                not filter
                or filter == "issue"
                and r["issue"]
                or filter == "clean"
                and not r["issue"]
                and r["counts"].get("evaluated")
                or filter in ("numbers", "strict", "content", "shape", "cell", "table", "checks", "full")
                and r["rates"].get(filter) is not None
                and r["rates"][filter] < 1
                or filter == "unlabeled"
                and not r["counts"].get("evaluated")
                or filter == r["status"]
            )
            and (not track or r["track"] == track)
            and (not tag or tag in r["tags"])
        )

    selected = [x for x in rows.values() if matches(x)]
    values = [
        {k: v for k, v in r.items() if k not in ("files", "raw", "warnings")}
        for r in selected[(page - 1) * 25 : page * 25]
    ]
    return {"rows": values, "total": len(selected)}


@app.get("/api/runs/{run}/sample/{uid}")
def detail(run: str, uid: str):
    return svc.detail(run, uid)


@app.get("/api/runs/{run}/diff/{uid}")
def diff(run: str, uid: str, num: int = 0, mode: str = "content"):
    return svc.diff_view(run, uid, num, mode)


@app.get("/api/runs/{run}/sent/{uid}/{num}")
def model_page(run: str, uid: str, num: int):
    with render_slots:
        return attachment(svc.sent_image(run, uid, num), f"{uid}-sent-{num}.png")


@app.get("/api/runs/{run}/raw/{uid}/{index}")
def raw(run: str, uid: str, index: int):
    return attachment(svc.raw_result(run, uid, index), f"{uid}-{index}.bin")


@app.get("/api/runs/{run}/export/{filename}")
def export(run: str, filename: str):
    return attachment(svc.artifact(run, filename), run + "-" + filename)


@app.post("/api/runs/{run}/replay")
def replay(run: str):
    require(slot.acquire(blocking=False), "已有任务在运行，稍后再复核")
    try:
        return {"files": svc.replay(run)}
    finally:
        slot.release()


@app.get("/api/compare/{run}/{other}")
def compare(run: str, other: str):
    return svc.compare(run, other)
