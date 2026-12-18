"""Document-level scantext-pp and MinerU v4. Replay never needs network access."""

import re
import time
from io import BytesIO
from zipfile import ZipFile

import httpx

from .config import credential
from .core import dump, grid, loads, require, sha
from .formats import canonical, cell

STORAGE = {
    "mineru.oss-cn-shanghai.aliyuncs.com",
    "oss-mineru.openxlab.org.cn",
    "cdn-mineru.openxlab.org.cn",
}


def storage_url(value):
    url = httpx.URL(value)
    require(
        url.scheme == "https"
        and url.host in STORAGE
        and not url.userinfo
        and not url.port
        and not url.fragment,
        "MinerU 存储地址不在许可范围",
    )
    return url


def read(client, method, url, limit, **kwargs):
    with client.stream(method, url, **kwargs) as r:
        require(r.status_code == 200, f"解析服务 HTTP {r.status_code}")
        body = bytearray()
        for chunk in r.iter_bytes(65536):
            require(len(body) + len(chunk) <= limit, "接口响应过大")
            body.extend(chunk)
        return bytes(body)


def api(client, method, url, auth, **kwargs):
    obj = loads(read(client, method, url, 1024 * 1024, headers=auth, **kwargs))
    code = obj.get("code")
    require(
        type(code) is int and code == 0, "MinerU API 错误 " + (str(code) if type(code) is int else "未知")
    )
    return obj["data"]


def request_document(data, ext, n, e, limit):
    token = credential(e)
    require(token, "缺少解析服务凭证")
    auth = {"Authorization": "Bearer " + token}
    name = "input." + ext
    params = e["params"]
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=e["timeout"]) as client:
        if e["kind"] == "scantext":
            require(n <= 10, "同步解析最多 10 页")
            raw = read(
                client, "POST", e["url"], limit, headers=auth, files={"file": (name, data)}, data=params
            )
            require(token.encode() not in raw, "服务回显密钥，已拒绝保存")
            return raw
        require(n <= 200 and len(data) <= 200_000_000, "超出 MinerU 官方文件限制")
        identity = sha(data)
        opts = dict(params)
        opts["files"] = [dict(name=name, data_id=identity, is_ocr=opts.pop("is_ocr"))]
        batch = api(client, "POST", e["url"], auth, json=opts)
        bid = batch["batch_id"]
        require(
            re.fullmatch(r"[A-Za-z0-9_-]{1,128}", bid) and len(batch["file_urls"]) == 1,
            "MinerU 上传批次异常",
        )
        # No API headers, redirects or multipart encoding on the signed PUT.
        read(client, "PUT", storage_url(batch["file_urls"][0]), 65536, content=data)
        url = "https://mineru.net/api/v4/extract-results/batch/" + bid
        deadline = time.monotonic() + e["timeout"]
        while True:
            result = api(client, "GET", url, auth)
            require(result["batch_id"] == bid and len(result["extract_result"]) == 1, "MinerU 批次不匹配")
            item = result["extract_result"][0]
            require(
                item.get("data_id") == identity and item["file_name"] == name,
                "MinerU 返回的文件身份不匹配",
            )
            if item["state"] == "done":
                break
            require(
                item["state"] in ("waiting-file", "pending", "running", "converting"),
                "MinerU 解析失败或状态异常，批次 " + bid,
            )
            require(time.monotonic() + 2 < deadline, "MinerU 轮询超时，批次 " + bid)
            time.sleep(2)
        raw = read(client, "GET", storage_url(item["full_zip_url"]), limit)
        # Archive the precise scoring source, never the signed URLs or embedded assets.
        with ZipFile(BytesIO(raw)) as z:
            matches = [i for i in z.infolist() if i.filename.split("/")[-1] == "full.md"]
            require(
                len(matches) == 1 and matches[0].file_size <= limit, "MinerU 需要唯一且大小合规的 full.md"
            )
            md = z.read(matches[0]).decode("utf-8-sig")
            evidence = zip_evidence(z, n, limit)
        return dump(
            dict(input_sha256=identity, batch_id=bid, zip_sha256=sha(raw), markdown=md, **evidence)
        )


def page_evidence(layout, content, n):
    """Keep source blocks and explicit blank pages, never infer pagination from answers."""
    pages = layout["pdf_info"]
    require(
        isinstance(content, list)
        and len(pages) == n
        and all(type(p.get("page_idx")) is int and p["page_idx"] == i for i, p in enumerate(pages)),
        "MinerU layout 页码或页数异常",
    )
    groups = [[] for _ in pages]
    for block in content:
        index = block.get("page_idx")
        require(type(index) is int and 0 <= index < n, "MinerU 内容页码越界")
        groups[index].append(block)
    for page, group in zip(pages, groups, strict=True):
        require(group or page.get("para_blocks") == [], "MinerU 非空页缺失内容列表")
    return groups


def page_prediction(groups, n):
    require(len(groups) == n, "MinerU 页证据数量不符")
    texts = []
    warnings = []
    for i, blocks in enumerate(groups):
        parts = []
        notes = []
        for b in blocks:
            require(b["page_idx"] == i, "MinerU 内容顺序异常")
            kind = b["type"]
            if kind in ("table", "image", "chart"):
                parts.extend(b.get(kind + "_caption") or [])
                body = b.get(kind + "_body") or (b.get("content") if kind == "chart" else None)
                if isinstance(body, str) and body:
                    parts.append(body)
                else:
                    notes.append("未获得可计分的图表内容：" + kind)
                parts.extend(b.get(kind + "_footnote") or [])
            elif isinstance(b.get("text"), str):
                parts.append(b["text"])
            elif kind == "list" and isinstance(b.get("list_items"), list):
                parts.extend(b["list_items"])
            else:
                notes.append("未投影的 MinerU 块：" + kind[:40])
        texts.append("\n".join(parts))
        warnings.append(notes)
    result = canonical(texts, "markdown")
    for page, notes in zip(result["pages"], warnings, strict=True):
        page["warnings"].extend(notes)
    return result


def zip_evidence(z, n, limit):
    layout = [i for i in z.infolist() if i.filename.split("/")[-1] == "layout.json"]
    content = [i for i in z.infolist() if i.filename.endswith("_content_list.json")]
    if not layout and not content:
        return {}
    require(
        len(layout) == len(content) == 1 and layout[0].file_size + content[0].file_size <= limit,
        "MinerU 分页证据缺失、重复或过大",
    )
    groups = page_evidence(loads(z.read(layout[0])), loads(z.read(content[0])), n)
    return {"page_blocks": groups}


def scan_table(t):
    cells = []
    for c in t["cells"]:
        require(type(c["row"]) is int and type(c["col"]) is int, "scantext-pp 单元格坐标异常")
        if not c.get("merged", False):
            cells.append(
                cell(c["row"] + 1, c["col"] + 1, c["text"], c.get("rowspan", 1), c.get("colspan", 1))
            )
    pos = grid(cells, rect=True)
    require(
        max(r for r, c in pos) == t["rows"] and max(c for r, c in pos) == t["cols"],
        "scantext-pp 表格尺寸不符",
    )
    return cells


def prediction(payload, e, n, digest):
    obj = loads(payload)
    if e["kind"] == "mineru_cloud":
        require(obj["input_sha256"] == digest, "MinerU 原件不匹配")
        if "page_blocks" in obj:
            return page_prediction(obj["page_blocks"], n)
        return canonical([obj["markdown"]], "markdown", paginated=n == 1)
    mode = e["params"]["mode"]
    require(obj.get("mode", "auto") == mode and obj["file"]["pages"] == n, "scantext-pp 模式或页数不符")
    if mode == "vl_native":
        raw = obj["raw"]
        require(raw.get("errorCode", 0) == 0, "PaddleOCR-VL 返回错误")
        pages = raw["result"]["layoutParsingResults"]
        require(len(pages) == n, "PaddleOCR-VL 页数不符")
        out = canonical([p["markdown"]["text"] for p in pages], "markdown")
    else:
        pages = obj["pages"]
        require(len(pages) == n, "scantext-pp 页数不符")
        units = []
        for p in pages:
            blocks = sorted(p["blocks"], key=lambda b: b["order"])
            require([b["order"] for b in blocks] == list(range(len(blocks))), "块顺序重复或缺失")
            tables = [scan_table(b["table"]) for b in blocks if b.get("table")]
            units.append(
                dict(number=p["page_num"], text="\n".join(b["text"] for b in blocks), tables=tables)
            )
        out = canonical(units)
        for unit, p in zip(out["pages"], pages, strict=True):
            unit["route"] = p["route"]
            if p.get("degraded_from"):
                unit["warnings"].append("解析路径降级")
            unit["warnings"].extend(
                w for w in p.get("warnings") or [] if not w.startswith("route_reason:")
            )
            for b in p["blocks"]:
                unit["warnings"].extend(b.get("warnings") or [])
                if b["type"] == "table" and not b.get("table"):
                    unit["warnings"].append("表格缺少结构")
    out["pages"][0]["warnings"].extend(obj.get("warnings") or [])
    return out
