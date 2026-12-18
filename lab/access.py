"""The optional team endpoint represents one trusted workspace, never public multi-tenancy."""

import base64
import os
import re
import secrets

from fastapi.responses import JSONResponse

from . import config, core
from .core import require


def key_path():
    return core.HOME / "private" / "docbench-api.key"


def create_key():
    path = key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    require(not team_origin() and not os.getenv("DOCBENCH_API_TOKEN"), "此实例已使用环境变量管理令牌")
    require(not path.exists(), "令牌文件已存在，未覆盖")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(secrets.token_urlsafe(36) + "\n")
    return path


def api_key():
    key = os.getenv("DOCBENCH_API_TOKEN", "")
    if not team_origin() and "DOCBENCH_API_TOKEN" not in os.environ:
        path = key_path()
        try:
            if (
                path.is_file()
                and not path.is_symlink()
                and (os.name == "nt" or not path.stat().st_mode & 0o077)
                and path.stat().st_size <= 258
            ):
                key = path.read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            return ""
    return key if re.fullmatch(r"[!-~]{32,256}", key) else ""


def team_origin():
    value = os.getenv("DOCBENCH_SHARED_ORIGIN", "")
    return value.rstrip("/") or value


def allowed(engine):
    if engine["kind"] in ("pdfium", "pymupdf", "pypdf"):
        return True
    enabled = os.getenv("DOCBENCH_SHARED_ENGINES", "").split(",")
    return engine["kind"] in config.HTTP and engine["id"] in {s.strip() for s in enabled}


def check_profiles(req, targets):
    if not req.state.operator:
        profiles = config.profiles()
        for target in targets:
            e = profiles.get(target["engine"])
            require(e and allowed(e), "接口调用或共享模式未开放此服务")
            require(target["revision"] == config.fingerprint(e), "配置已变更，请刷新页面")


def check_resume(req, profile):
    if not req.state.operator:
        require(allowed(profile), "共享模式下不允许恢复此服务")
        original = config.profiles().get(profile["id"])
        require(
            original
            and profile == {**original, "params": profile["params"], "timeout": profile["timeout"]},
            "原服务配置已变化，请重新创建任务",
        )


def authorize(req, page_token):
    host = req.headers.get("host", "")
    shared = team_origin()
    if shared:
        if (
            not api_key()
            or not re.fullmatch(r"[A-Za-z0-9.-]+(:[0-9]{1,5})?", host)
            or shared != "https://" + host
        ):
            return JSONResponse({"message": "请检查共享域名或访问令牌"}, 403)
    elif not re.fullmatch(r"(localhost|127\.0\.0\.1)(:\d{1,5})?", host):
        return JSONResponse({"message": "仅允许本机访问"}, 403)
    origin = req.headers.get("origin")
    if (origin and origin != (shared or "http://" + host)) or req.headers.get(
        "sec-fetch-site"
    ) == "cross-site":
        return JSONResponse({"message": "禁止跨站访问"}, 403)

    auth = req.headers.get("authorization", "").encode("latin1")
    key = api_key().encode()
    bearer = bool(key and secrets.compare_digest(auth, b"Bearer " + key))
    if shared or auth:
        browser = shared and secrets.compare_digest(
            auth, b"Basic " + base64.b64encode(b"docbench:" + key)
        )
        if not (bearer or browser):
            return JSONResponse(
                {"message": "需要工作区凭证"},
                401,
                {"WWW-Authenticate": 'Basic realm="DocBench"' if shared else "Bearer"},
            )
    req.state.operator = not shared and not bearer
    if req.method != "GET":
        proof = req.headers.get("x-docbench", "").encode("latin1")
        if req.method != "POST" or not (bearer or secrets.compare_digest(proof, page_token.encode())):
            return JSONResponse({"message": "请刷新工作台或提供 Bearer 令牌"}, 403)
        size = req.headers.get("content-length", "")
        if not re.fullmatch(r"[0-9]{1,10}", size) or int(size) > 75 * 1024 * 1024:
            return JSONResponse({"message": "单次请求不得超过 75 MiB"}, 413)
    return None
