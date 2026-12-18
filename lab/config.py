"""Service profiles. Only the operator TOML can define commands and arbitrary credential bindings."""

from __future__ import annotations

import os
import platform
import re
import sys
import tomllib
import uuid
from importlib.metadata import version
from urllib.parse import urlsplit

from filelock import FileLock

from . import core
from .core import CONF, ROOT, VERSION, dump, hashfile, require, sha, slug

LOCAL = ("pymupdf", "pypdf", "pdfium", "offline")
HTTP = ("vision", "custom", "mineru", "mineru_zip", "pplayout", "ppocr")
KINDS = LOCAL + HTTP + ("command",)


def no_credentials(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            require(
                not re.search(
                    r"(?i)(authorization|password|secret|cookie|api[-_]?key|^token$|access[-_]?token|bearer)",
                    k,
                ),
                "凭证仅允许通过环境变量传递",
            )
            no_credentials(v)
    elif isinstance(obj, list):
        for v in obj:
            no_credentials(v)
    elif isinstance(obj, str):
        require(
            not re.search(r"(?i)\bbearer\s+[A-Za-z0-9-]{10,}|\bsk-[a-zA-Z0-9_-]{16,}", obj),
            "请勿把密钥填到参数中",
        )


def _services():
    return core.HOME / "private" / "docbench-services.json"


def add_custom(profile):
    """The local operator can register a new URL, never rebind an existing credential."""
    path = _services()
    path.parent.mkdir(parents=True, exist_ok=True)
    name = "svc-" + uuid.uuid4().hex[:12]
    obj = {**profile, "kind": "custom"}
    auth = obj.pop("auth")
    if auth != "none":
        obj["key_env"] = "DOCBENCH_KEY_" + name[4:].upper()
        if auth == "api_key":
            obj.update(key_header="X-API-Key", key_prefix="")
    require(obj["label"].strip() and obj["version"].strip(), "请填写服务名称和版本")
    require(not re.search(r"[\s\\?#@]", obj["url"]), "接口地址不能包含空白、凭证、参数或片段")
    url = urlsplit(obj["url"])
    require(url.hostname and url.port != 0, "接口地址无效")
    for field in ("result_path", "page_path"):
        if not obj.get(field):
            obj.pop(field, None)
    require(not obj.get("plain_response") or obj["format"] == "text", "纯文本响应请选择 text 格式")
    # Do not accept key names, URLs with credentials, or command fields from API clients.
    no_credentials(profile)
    _defaults(name, obj)
    _validate(obj)
    with FileLock(str(path) + ".lock"):
        require(
            all(e["label"] != obj["label"] for e in profiles().values()), "服务名称已使用，请另取名称"
        )
        services = core.read(path) if path.exists() else {}
        services[name] = obj
        core.save(path, services)
    return name


def profiles():
    with CONF.open("rb") as f:
        items = tomllib.load(f)["engines"]
    require(items, "未配置引擎")
    if _services().is_file():
        for name, obj in core.read(_services()).items():
            require(name not in items and obj["kind"] == "custom", "本地服务 ID 冲突或协议有误")
            items[name] = obj
    for name, obj in items.items():
        _defaults(name, obj)
    return items


def _defaults(name, obj):
    slug(name)
    kind = obj["kind"]
    require(kind in KINDS, "不支持的适配器 " + name)
    require(obj.get("format", "text") in ("text", "markdown", "html"), "不支持的结果格式")
    if kind in HTTP:
        url = urlsplit(obj["url"])
        require(
            url.scheme in ("https", "http")
            and url.hostname
            and not url.username
            and not url.password
            and not url.query
            and not url.fragment,
            "接口 URL 不能为空或携带参数、密码",
        )
        require(
            url.scheme == "https"
            or url.hostname in ("localhost", "127.0.0.1", "::1")
            or (obj.get("allow_insecure_lan") is True and not obj.get("key_env")),
            "远程接口应使用 HTTPS。无凭证内网服务可在配置中显式启用 allow_insecure_lan",
        )
    obj.setdefault("timeout", 120)
    obj.setdefault("params", {})
    obj.setdefault("label", name)
    obj.setdefault("version", "unversioned")
    require(type(obj["timeout"]) is int and 1 <= obj["timeout"] <= 86400, "超时范围 1–86400 秒")
    no_credentials(obj["params"])
    obj["id"] = name


def fingerprint(eng):
    return sha(dump(eng))


def options():
    return [
        {
            **{k: e[k] for k in ("id", "kind", "label", "version", "timeout", "params")},
            "url": e.get("url", ""),
            "external": e["kind"] not in LOCAL,
            "revision": fingerprint(e),
            "key_env": e.get("key_env", ""),
            "credential_ready": not e.get("key_env") or bool(os.getenv(e["key_env"])),
            "transport": e.get("transport", ""),
            "format": e.get("format", "text"),
            "result_path": e.get("result_path", ""),
        }
        for e in profiles().values()
    ]


def configure(name, params=None, timeout=None, revision=None):
    p = profiles()
    require(name in p, "未知引擎")
    e = p[name]
    if revision:
        require(revision == fingerprint(e), "配置已变更，请刷新页面")
    if timeout is not None:
        require(type(timeout) is int and 1 <= timeout <= 86400, "文档超时范围 1–86400 秒")
        e["timeout"] = timeout
    if params is not None:
        require(type(params) is dict and len(dump(params)) <= 32768, "参数须为 JSON 对象，最多 32 KB")
        no_credentials(params)
        e["params"] = params
    return _validate(e)


def _validate(e):
    args = e["params"]
    k = e["kind"]
    if k == "pymupdf":
        require(
            set(args) <= {"sort", "tables", "strategy"}
            and type(args.get("sort")) is bool
            and type(args.get("tables", False)) is bool,
            "sort 和 tables 需为布尔值",
        )
        require(
            args.get("strategy", "lines") in ("lines", "lines_strict", "text")
            and ("strategy" not in args or args.get("tables")),
            "strategy 需配合 tables=true",
        )
    if k == "pypdf":
        require(
            set(args) == {"extraction_mode"} and args["extraction_mode"] in ("plain", "layout"),
            "仅支持 plain / layout",
        )
    if k in ("pdfium", "offline"):
        require(not args, "这个引擎没有可调参数")
    if k == "vision":
        require(
            type(args.get("dpi")) is int
            and 72 <= args["dpi"] <= 400
            and args.get("model")
            and isinstance(args.get("prompt"), str),
            "需要 model、prompt 以及 72–400 之间的 dpi",
        )
        require(
            not set(args) & {"stream", "messages", "tools", "functions", "n"}, "请使用单结果非流式模式"
        )
    if k in HTTP:
        require(
            not set(args)
            & {
                "file",
                "files",
                "fileType",
                e.get("file_field", "file"),
                "return_md",
                "response_format_zip",
                "return_images",
                "output_formats",
            },
            "不能覆盖文件、返回控制参数",
        )
        if "docbench_page_dpi" in args:
            dpi = args["docbench_page_dpi"]
            require(
                k != "vision" and type(dpi) is int and 72 <= dpi <= 400,
                "docbench_page_dpi 仅用于原件类 HTTP 接口，范围 72 至 400",
            )
        if k == "custom":
            require(e.get("transport") in ("multipart", "base64", "binary"), "错误 transport")
            require(
                e["transport"] != "binary" or not (set(args) - {"docbench_page_dpi"}),
                "binary 仅发送文件本身",
            )
            require(
                ("success_path" in e) == ("success_value" in e),
                "需同时配置 success_path 和 success_value",
            )
            require(
                not e.get("plain_response")
                or not any(
                    k in e for k in ("success_path", "result_path", "page_path", "page_number_path")
                ),
                "纯文本模式不能配置 JSON 字段路径",
            )
            require(
                "page_base" not in e
                or (
                    e.get("page_number_path") and type(e["page_base"]) is int and e["page_base"] in (0, 1)
                ),
                "page_base 须为 0 或 1 并配置 page_number_path",
            )
    if k == "command":
        require(
            isinstance(e.get("argv"), list) and all(isinstance(x, str) for x in e["argv"]),
            "需配置 argv 数组",
        )
    return e


def runtime():
    return {
        "app": VERSION,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "code": {p.name: hashfile(p) for p in sorted((ROOT / "lab").glob("*.py"))},
        "packages": {
            n: version(n)
            for n in [
                "PyMuPDF",
                "pypdf",
                "pypdfium2",
                "Pillow",
                "rapidfuzz",
                "fuzzysearch",
                "markdown-it-py",
                "lxml",
                "httpx",
            ]
        },
    }
