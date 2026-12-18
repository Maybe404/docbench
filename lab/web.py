"""Loopback-only console. Browser never computes grades or renders model HTML."""

from __future__ import annotations

import secrets
import threading
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from . import access, batches, config, core, review
from . import service as svc
from .batches import current, schedule, slot
from .core import Invalid, dump, pair, require
from .jobs import create, gate, plan_for

STATIC = Path(__file__).resolve().parent / "static"
app = FastAPI(title="DocBench", version="1.1", openapi_url=None, docs_url=None, redoc_url=None)
token = secrets.token_hex(24)
render_slots = threading.BoundedSemaphore(2)


@app.get("/api/openapi.json", include_in_schema=False)
def schema():
    if app.openapi_schema is None:
        result = get_openapi(
            title=app.title,
            version=app.version,
            routes=[r for r in app.routes if r.path.startswith("/api/")],
            description="选择已登记的服务并对同一批输入运行评测。接口调用需要工作区 Bearer 令牌。",
        )
        result["components"]["securitySchemes"] = {"DocBench": {"type": "http", "scheme": "bearer"}}
        result["security"] = [{"DocBench": []}]
        app.openapi_schema = result
    return app.openapi_schema


@app.middleware("http")
async def local(req: Request, call_next):
    denied = access.authorize(req, token)
    if denied is not None:
        return denied
    r = await call_next(req)
    r.headers["Cache-Control"] = "no-store"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; connect-src 'self'"
    )
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


@app.exception_handler(RequestValidationError)
def invalid_request(request, exc):
    # Never echo request values. A misconfigured client may send credentials.
    return JSONResponse(
        {"detail": [{"loc": e["loc"], "type": e["type"], "msg": e["msg"]} for e in exc.errors()]},
        422,
    )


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


@app.get("/workbench.js", include_in_schema=False)
def workspace_script():
    return Response((STATIC / "workbench.js").read_bytes(), media_type="text/javascript")


@app.get("/workbench.css", include_in_schema=False)
def workspace_css():
    return Response((STATIC / "workbench.css").read_bytes(), media_type="text/css")


def history():
    states = (batches.visible(s) for s in svc.history())
    return sorted(states, key=lambda s: s["created"], reverse=True)


@app.get("/api/blind-report", include_in_schema=False)
def blind_report(req: Request):
    path = core.HOME / "private" / "blind" / "report.json"
    if not req.state.operator or not path.is_file() or path.is_symlink() or path.parent.is_symlink():
        return {}
    return core.read(path)


@app.get("/api/judge-report", include_in_schema=False)
def judge_report(req: Request):
    path = core.HOME / "private" / "judge-report.json"
    if not req.state.operator or not path.is_file() or path.is_symlink():
        return {}
    return core.read(path)


@app.get("/api/forms-audit", include_in_schema=False)
def forms_audit(req: Request):
    path = core.HOME / "private" / "forms-audit.json"
    if not req.state.operator or not path.is_file() or path.is_symlink():
        return {}
    return core.read(path)


@app.get("/api/cases", include_in_schema=False)
def cases(req: Request):
    path = core.HOME / "private" / "cases.json"
    if not req.state.operator or not path.is_file() or path.is_symlink():
        return []
    return core.read(path)


@app.get("/api/init")
def init(req: Request):
    return {
        "packs": svc.packs(),
        "engines": [e for e in config.options() if req.state.operator or access.allowed(e)],
        "history": history(),
        "operator": req.state.operator,
        "api_enabled": bool(access.api_key()),
        "shared": bool(access.team_origin()),
    }


class CustomProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=80)
    version: str = Field(min_length=1, max_length=80)
    url: str = Field(max_length=2048)
    transport: Literal["multipart", "base64", "binary"] = "multipart"
    auth: Literal["none", "bearer", "api_key"] = "none"
    file_field: str = Field(default="file", pattern=r"^[a-zA-Z0-9_./-]{1,80}$")
    format: Literal["text", "html", "markdown"] = "text"
    plain_response: bool = False
    result_path: str = Field(default="", max_length=200)
    page_path: str = Field(default="", max_length=200)


@app.post("/api/operator/services", include_in_schema=False)
def add_service(req: Request, profile: CustomProfile):
    if not req.state.operator or not req.client or req.client.host not in ("127.0.0.1", "::1"):
        return JSONResponse({"message": "仅本机操作员可以登记服务"}, 403)
    name = config.add_custom(profile.model_dump())
    return next(e for e in config.options() if e["id"] == name)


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


@app.post("/api/uploads")
def upload_many(
    files: list[UploadFile] = File(),
    answers: list[UploadFile] | None = File(None),
    reviewed: bool = Form(False),
    track: str = Form("upload"),
    title: str = Form(""),
):
    items = svc.match_files(
        [(f.filename, f.file.read()) for f in files],
        [(f.filename, f.file.read()) for f in (answers or [])],
    )
    return {"pack": svc.upload_pack(items, reviewed, track, title)}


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


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    engine: str
    revision: str
    params: dict | str
    timeout: int = Field(ge=1, le=86400)


class Batch(Choice):
    targets: list[Target] = Field(min_length=1, max_length=16)
    expected_selection: str
    allow: bool = False


@app.post("/api/batches")
def launch_batch(req: Request, q: Batch):
    targets = [t.model_dump() for t in q.targets]
    access.check_profiles(req, targets)
    choice = q.model_dump(exclude={"targets", "expected_selection", "allow"})
    runs = schedule(lambda: batches.create(choice, targets, q.expected_selection, q.allow), q.allow)
    return {"batch": runs[0], "runs": runs}


@app.get("/api/batches/{batch}")
def batch_view(batch: str):
    states = [current(r) for r in batches.members(batch)]
    for state in states:
        run = state["id"]
        engine = plan_for(run)["engine"]
        state["params"] = engine["params"]
        state["version"] = engine["version"]
        state["external"] = engine["kind"] not in config.LOCAL
        state["url"] = engine.get("url", "")
        if state["status"] in ("completed", "paused"):
            report = svc.load_report(run)
            require(
                report["selection"] == state["selection"]
                and report["status"] == state["status"]
                and report["summary"]["files"] == state["done"],
                "任务状态或样本不符",
            )
            state["summary"] = report["summary"]
    return {"batch": batch, "runs": states, "review": review.queue(states, overview=True)}


@app.post("/api/batches/{batch}/resume")
def resume_batch(req: Request, batch: str, a: Approval):
    for rid in batches.members(batch):
        if current(rid)["status"] != "completed":
            access.check_resume(req, plan_for(rid)["engine"])
    return {"runs": schedule(lambda: batches.pending(batch, a.allow), a.allow, True)}


@app.get("/api/batches/{batch}/samples")
def batch_samples(batch: str, page: int = 1, query: str = ""):
    require(page > 0, "页码错误")
    ids = batches.members(batch)
    chosen = plan_for(batch)["items"]
    query = query.casefold()
    matches = [r for r in chosen if query in (r["id"] + " " + r["source"]).casefold()]
    samples = matches[(page - 1) * 25 : page * 25]
    rows = [dict(id=r["id"], scope=r["scope"], source=r["source"], results={}) for r in samples]
    for run in ids:
        if current(run)["status"] not in ("completed", "paused"):
            continue
        records = svc.results(run)
        history = review.log(run)
        for sample, item in zip(samples, rows):
            if record := records.get(sample["id"]):
                require(
                    all(record[k] == sample[k] for k in ("sha256", "truth_sha256", "scope")),
                    "对照样本绑定不一致",
                )
                item["results"][run] = dict(
                    rates=record["rates"], status=record["status"], review=review.detail(record, history)
                )
    return {"rows": rows, "total": len(matches)}


@app.post("/api/runs")
def launch(req: Request, q: Launch):
    require(q.revision and q.expected_selection, "请刷新引擎或样本")
    args = q.model_dump()
    access.check_profiles(req, [args])
    args["params"] = batches.parameters(q.params)
    return {"run": schedule(lambda: [create(**args)], q.allow)[0]}


@app.get("/api/review")
def review_list(
    run: str = "",
    batch: str = "",
    verdict: str = "",
    stage: str = "pending",
    query: str = "",
    page: int = 1,
    overview: bool = False,
):
    if batch:
        states = [current(r) for r in batches.members(batch)]
    elif run:
        states = [current(run)]
    else:
        states = history()
    return review.queue(
        states, run=run, verdict=verdict, stage=stage, query=query, page=page, overview=overview
    )


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["accept", "reject", "unsure", "reopen"]
    note: str = Field(default="", max_length=1000)
    revision: int = Field(ge=0)


@app.post("/api/runs/{run}/review/{uid}")
def review_one(run: str, uid: str, q: Decision):
    return review.decision(run, uid, **q.model_dump())


@app.get("/api/runs/{run}")
def get(run: str):
    return current(run)


@app.get("/api/runs/{run}/plan")
def plan(run: str):
    p = plan_for(run)
    return {k: v for k, v in p.items() if k != "items"}


@app.post("/api/runs/{run}/pause")
def pause(run: str):
    batches.pause(run)
    return {"ok": True}


@app.post("/api/runs/{run}/resume")
def resume(req: Request, run: str, a: Approval):
    require(current(run)["status"] in ("paused", "interrupted"), "当前状态不允许恢复")
    engine = plan_for(run)["engine"]
    access.check_resume(req, engine)
    gate(engine, a.allow)
    return {"run": schedule(lambda: [run], a.allow, True)[0]}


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
    history = review.log(run)
    for value in values:
        value["review"] = review.detail(rows[value["id"]], history)
    return {"rows": values, "total": len(selected)}


@app.get("/api/runs/{run}/sample/{uid}")
def detail(run: str, uid: str):
    d = svc.detail(run, uid)
    d["review"] = review.detail(d["record"], review.log(run))
    if batch := current(run).get("batch"):
        d["peers"] = batches.peers(batch, d["sample"])
    return d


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
