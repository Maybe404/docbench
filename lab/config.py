"""Service profiles. Only the operator TOML can define commands and arbitrary credential bindings."""

from __future__ import annotations

import ipaddress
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
HTTP = ("scantext", "mineru_cloud", "vision", "custom", "mineru", "mineru_zip", "pplayout", "ppocr")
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


MINERU_URL = "https://mineru.net/api/v4/file-urls/batch"


def _private_ip(host):
    try:
        addr = ipaddress.ip_address(host)
        return any(
            addr in ipaddress.ip_network(cidr)
            for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        )
    except ValueError:
        return False


def scantext_url():
    path = core.HOME / "private" / "scantext.url"
    return path.read_text().strip() if path.is_file() else ""


def credential(e):
    name = e.get("key_env")
    if not name:
        return ""
    kind = e["kind"]
    if name == "DOCBENCH_MAGPIE_TOKEN":
        require(
            kind == "vision" and e["url"] == "http://127.0.0.1:3425/v1/chat/completions",
            "Magpie 仅限指定本机地址",
        )
    elif kind == "mineru_cloud":
        require(e["url"] == MINERU_URL and name == "MINERU_API_TOKEN", "MinerU 官方地址或凭证配置有误")
    elif kind == "scantext":
        require(
            name == "SCANTEXT_API_KEY"
            and e["url"] == (scantext_url() or "http://127.0.0.1:12911/api/v1/parse/sync"),
            "scantext-pp 地址变化，请重新配置",
        )
    elif name == "DOCBENCH_PADDLE_VL_KEY":
        require(
            kind == "vision" and e["url"] == "https://modelrouter.syncotechai.com/v1/chat/completions",
            "PaddleOCR-VL 网关地址或凭证配置有误",
        )
    else:
        return os.getenv(name, "")
    if name in os.environ:
        return os.environ[name].strip()
    path = (
        core.HOME
        / "private"
        / (
            "paddle_vl.token"
            if name == "DOCBENCH_PADDLE_VL_KEY"
            else {"vision": "magpie.token", "mineru_cloud": "mineru.token", "scantext": "scantext.token"}[kind]
        )
    )
    try:
        if (
            path.is_file()
            and not path.is_symlink()
            and path.stat().st_size <= 8192
            and (os.name == "nt" or not path.stat().st_mode & 0o077)
        ):
            return path.read_text(encoding="ascii").strip()
    except (UnicodeError, OSError):
        pass
    return ""


def profiles():
    with CONF.open("rb") as f:
        items = tomllib.load(f)["engines"]
    require(items, "未配置引擎")
    if _services().is_file():
        for name, obj in core.read(_services()).items():
            require(name not in items and obj["kind"] == "custom", "本地服务 ID 冲突或协议有误")
            items[name] = obj
    for name, obj in items.items():
        if obj["kind"] == "scantext" and scantext_url():
            obj["url"] = scantext_url()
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
            or (
                kind == "scantext"
                and obj["url"] == scantext_url()
                and url.path == "/api/v1/parse/sync"
                and _private_ip(url.hostname)
            )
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
            "credential_ready": not e.get("key_env") or bool(credential(e)),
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
        if e["kind"] in ("mineru_cloud", "scantext"):
            for key in ("model_version", "is_ocr", "mode"):
                if key in e["params"]:
                    require(params.get(key) == e["params"][key], "切换模式请直接选用对应服务")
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
    if k == "mineru_cloud":
        require(
            set(args) == {"model_version", "is_ocr", "enable_table", "enable_formula", "language"}
            and args["model_version"] in ("vlm", "pipeline")
            and all(type(args[x]) is bool for x in ("enable_table", "enable_formula", "is_ocr"))
            and isinstance(args["language"], str)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", args["language"]),
            "MinerU 官方参数有误",
        )
    if k == "scantext":
        require(args.get("mode") in ("auto", "vl_native"), "scantext-pp 模式有误")
        for key, value in args.items():
            if key in ("ocr_dpi", "hybrid_dpi"):
                require(type(value) is int and 72 <= value <= 600, "DPI 范围 72–600")
            elif key != "mode":
                require(
                    key
                    in (
                        "include_chars",
                        "vl_enabled",
                        "ppocr_enabled",
                        "use_layout_detection",
                        "use_chart_recognition",
                        "use_seal_recognition",
                        "use_ocr_for_image_block",
                        "use_doc_orientation_classify",
                        "use_doc_unwarping",
                    )
                    and type(value) is bool,
                    "scantext-pp 参数有误",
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
