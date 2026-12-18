"""Adapters receive only the input, opaque identity and settings. No truth or adjacent samples."""

from __future__ import annotations

import subprocess
import tempfile
from base64 import b64encode
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import httpx

from .config import credential
from .core import HOME, loads, require, save, sha, slug
from .formats import canonical
from .media import render

MIME = {"pdf": "application/pdf", "jpg": "image/jpeg", "png": "image/png"}
MAX_REPLY = 32 * 1024 * 1024


def at(obj, path):
    for k in path.split(".") if path else []:
        if isinstance(obj, list) and k.isdigit():
            obj = obj[int(k)]
        else:
            obj = obj[k]
    return obj


def response(value, fmt, total, engine):
    if isinstance(value, str):
        return canonical([value], fmt, paginated=total == 1)
    if isinstance(value, dict) and "pages" in value:
        value = value["pages"]
    require(isinstance(value, list) and value, "预期为全文字符串或页面数组")
    if engine.get("page_number_path"):
        for i, item in enumerate(value, engine.get("page_base", 1)):
            index = at(item, engine["page_number_path"])
            require(type(index) is int and index == i, "接口页码缺失、重复或顺序不符")
    if engine.get("page_path"):
        for i, item in enumerate(value, 1):
            if not engine.get("page_number_path") and isinstance(item, dict) and "number" in item:
                require(
                    type(item["number"]) is int and item["number"] == i, "接口页码缺失、重复或顺序不符"
                )
        value = [at(item, engine["page_path"]) for item in value]
    return canonical(value, fmt)


def mupdf_cells(raw):
    from .core import grid
    from .formats import cell

    boxes = [rect for row in raw["boxes"] for rect in row if rect is not None]
    require(boxes, "未取得单元格坐标")

    def boundaries(axis):
        values = []
        for v in sorted(x[i] for x in boxes for i in (axis, axis + 2)):
            if not values or abs(v - values[-1]) > 0.1:
                values.append(v)
        return values

    xs, ys = boundaries(0), boundaries(1)

    def idx(axis, v):
        return min(range(len(axis)), key=lambda j: abs(axis[j] - v))

    cells = []
    for rr, row in enumerate(raw["boxes"]):
        for cc, box in enumerate(row):
            if box is None:
                continue
            x, y, u, v = box
            r, c = idx(ys, y), idx(xs, x)
            cells.append(cell(r + 1, c + 1, raw["extract"][rr][cc] or "", idx(ys, v) - r, idx(xs, u) - c))
    grid(cells)
    return cells


def native(data, ext, e, keep):
    require(ext == "pdf", "文字层引擎仅接收 PDF。图片请使用 OCR、视觉模型或离线结果。")
    k = e["kind"]
    pages = []
    boxes = []
    if k == "pymupdf":
        import pymupdf as mu

        mu.TOOLS.mupdf_display_errors(False)
        mu.TOOLS.mupdf_warnings(reset=True)
        with mu.open(stream=data, filetype="pdf") as doc:
            for p in doc:
                pages.append(p.get_text("text", sort=e["params"]["sort"]))
                if e["params"].get("tables"):
                    found = p.find_tables(strategy=e["params"].get("strategy", "lines"))
                    boxes.append(
                        [
                            {"extract": t.extract(), "boxes": [r.cells for r in t.rows]}
                            for t in found.tables
                        ]
                    )
        notes = mu.TOOLS.mupdf_warnings(reset=True)
    elif k == "pypdf":
        from pypdf import PdfReader

        pdf = PdfReader(BytesIO(data))
        pages = [p.extract_text(**e["params"]) for p in pdf.pages]
        notes = ""
    else:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(data)
        try:
            for page in doc:
                text = page.get_textpage()
                try:
                    pages.append(text.get_text_bounded())
                finally:
                    text.close()
                    page.close()
        finally:
            doc.close()
        notes = ""
    from .core import dump

    payload = dump({"pages": pages, "detected": boxes, "diagnostics": notes})
    keep(payload)
    return native_result(payload)


def native_result(payload):
    value = loads(payload)
    pages, boxes, notes = value["pages"], value["detected"], value["diagnostics"]
    require(not boxes or len(boxes) == len(pages), "表格结果缺页")
    out = canonical(pages)
    for page, raw in zip(out["pages"], boxes):
        for t in raw:
            try:
                page["tables"].append(mupdf_cells(t))
            except (ValueError, IndexError, TypeError):
                page["tables"].append([])
                page["warnings"].append("检测到表格但格位不完整，请查原始坐标")
    if notes:
        out["diagnostics"] = notes[:2000]
    return out


def encode_form(obj):
    return {
        k: (
            str(v).lower()
            if isinstance(v, bool)
            else str(v)
            if isinstance(v, (float, int, str))
            else __import__("json").dumps(v, ensure_ascii=False)
        )
        for k, v in obj.items()
    }


def remote(data, ext, n, e, keep):
    kind = e["kind"]
    params = dict(e["params"])
    fmt = e.get("format", "text")
    h = {}
    key = credential(e)
    if e.get("key_env"):
        require(key, "请设置密钥环境变量 " + e["key_env"])
        h[e.get("key_header", "Authorization")] = e.get("key_prefix", "Bearer ") + key

    def call(**kwargs):
        with httpx.stream(
            "POST",
            e["url"],
            headers=h,
            timeout=e["timeout"],
            follow_redirects=False,
            trust_env=False,
            **kwargs,
        ) as resp:
            chunks = bytearray()
            for part in resp.iter_bytes(65536):
                require(len(chunks) + len(part) <= MAX_REPLY, "单次响应超过 32 MiB")
                chunks.extend(part)
            payload = bytes(chunks)
            # Avoid persistence of a literal credential echoed in error responses.
            require(not key or key.encode() not in payload, "接口回显密钥，响应未保存")
            keep(payload)
            require(
                resp.status_code == 200,
                "HTTP "
                + str(resp.status_code)
                + (
                    "：接口仍在处理，请先查询服务端状态，避免重复计费"
                    if resp.status_code == 202
                    else "，未将错误响应计作解析结果"
                ),
            )
            return payload

    file = ("input." + ext, data, MIME[ext])
    if kind == "vision":
        dpi = params.pop("dpi")
        prompt = params.pop("prompt")
        replies = []
        sent = []
        for num in range(1, n + 1):
            png = render(data, ext, num, dpi)
            sent.append(sha(png))
            url = "data:image/png;base64," + b64encode(png).decode()
            content = [dict(type="text", text=prompt), dict(type="image_url", image_url={"url": url})]
            payload = call(json={**params, "messages": [dict(role="user", content=content)]})
            replies.append(vision_page(payload))
        return vision_result(replies, fmt, sent)
    if kind in ("ppocr", "pplayout"):
        payload = call(
            json={**params, "file": b64encode(data).decode(), "fileType": 0 if ext == "pdf" else 1}
        )
    elif kind == "mineru":
        form = encode_form(dict(params, return_md=True, return_images=False, response_format_zip=False))
        payload = call(files={"files": file}, data=form)
    elif kind == "mineru_zip":
        payload = call(files={"file": file}, data=encode_form(dict(params, output_formats="default")))
    else:
        field = e.get("file_field", "file")
        if e["transport"] == "multipart":
            payload = call(files={field: file}, data=encode_form(params))
        elif e["transport"] == "base64":
            payload = call(json={**params, field: b64encode(data).decode()})
        else:
            h["Content-Type"] = MIME[ext]
            payload = call(content=data)
    return map_payload(payload, e, n, uid=None, digest=None)


def vision_page(payload):
    obj = loads(payload)
    items = obj["choices"]
    require(len(items) == 1, "模型未返回唯一结果")
    choice = items[0]
    require(
        choice.get("finish_reason") == "stop" and not choice["message"].get("refusal"),
        "模型截断、拒答或缺少正常停止标识",
    )
    text = choice["message"]["content"]
    require(isinstance(text, str), "视觉模型未返回字符串")
    return text, obj.get("usage"), obj.get("model")


def vision_result(replies, fmt, sent):
    require(replies and len(replies) == len(sent), "模型响应缺页")
    pages, usage, model = map(list, zip(*replies))
    return dict(canonical(pages, fmt), usage=usage, model=model, sent_png_sha256=sent)


def by_page(data, ext, n, engine, *, keep=None, payloads=None):
    """Use the same page raster as vision models. No calls are possible during replay."""
    params = dict(engine["params"])
    dpi = params.pop("docbench_page_dpi")
    single = dict(engine, params=params)
    pages = []
    sent = []
    for i in range(1, n + 1):
        image = render(data, ext, i, dpi)
        sent.append(sha(image))
        if payloads is None:
            item = remote(image, "png", 1, single, keep)
        else:
            payload = next(payloads, None)
            require(payload is not None, "原始响应缺页")
            item = map_payload(payload, single, 1, None, None)
        require(len(item["pages"]) == 1, "单页接口应恰好返回一页")
        pages.append(dict(item["pages"][0], number=i))
    require(payloads is None or next(payloads, None) is None, "接口响应数量超出页数")
    return dict(paginated=True, pages=pages, sent_png_sha256=sent)


def reconstruct(payloads, engine, row, data):
    """Pure replay: deterministic mapping with no HTTP client or executable dispatch."""
    if engine["kind"] == "vision":
        sent = [
            sha(render(data, row["ext"], i, engine["params"]["dpi"])) for i in range(1, row["pages"] + 1)
        ]
        return vision_result([vision_page(b) for b in payloads], engine.get("format", "text"), sent)
    if (
        engine["kind"] in ("custom", "mineru", "mineru_zip", "ppocr", "pplayout")
        and "docbench_page_dpi" in engine["params"]
    ):
        return by_page(data, row["ext"], row["pages"], engine, payloads=iter(payloads))
    values = iter(payloads)
    payload = next(values, None)
    require(payload is not None and next(values, None) is None, "原始结果数量不符")
    return map_payload(payload, engine, row["pages"], row["id"], row["sha256"])


def map_payload(payload, e, n, uid, digest):
    kind = e["kind"]
    fmt = e.get("format", "text")
    if kind in ("pymupdf", "pdfium", "pypdf"):
        return native_result(payload)
    if kind in ("scantext", "mineru_cloud"):
        from .providers import prediction

        return prediction(payload, e, n, digest)
    if kind == "offline":
        obj = loads(payload)
        require(
            obj.get("input_sha256") == digest and obj.get("id") == uid, "离线结果的输入哈希或 ID 不匹配"
        )
        require(
            not set(obj) & {"scope", "original", "truth", "answer", "ground_truth"}
            and (("pages" in obj) != ("text" in obj)),
            "请单独提供预测字段，不可导入答案或同时提交 pages 和 text",
        )
        if e.get("wps_format"):
            from .wps import replay

            return replay(obj, e["wps_format"], n)
        if e.get("require_complete_pages"):
            flags = obj.get("page_complete")
            require(
                isinstance(flags, list)
                and isinstance(obj.get("pages"), list)
                and len(flags) == len(obj["pages"]) == n
                and all(type(flag) is bool for flag in flags),
                "离线页完成状态与原件不符",
            )
            interrupted = [str(i) for i, flag in enumerate(flags, 1) if not flag]
            require(not interrupted, "输出截断，涉及原页 " + ", ".join(interrupted))
        return response(obj.get("pages", obj.get("text")), fmt, n, e)
    if kind == "command":
        return response(loads(payload), fmt, n, e)
    if kind in ("ppocr", "pplayout"):
        ret = loads(payload)
        require(
            type(ret.get("errorCode", 0)) is int and ret.get("errorCode", 0) == 0, "Paddle 服务报告未成功"
        )
        if kind == "ppocr":
            pages = []
            for p in ret["result"]["ocrResults"]:
                lines = p["prunedResult"]["rec_texts"]
                require(
                    isinstance(lines, list) and all(isinstance(v, str) for v in lines),
                    "rec_texts 预期文字数组",
                )
                pages.append("\n".join(lines))
            return canonical(pages)
        return canonical(
            [p["markdown"]["text"] for p in ret["result"]["layoutParsingResults"]], "markdown"
        )
    if kind == "mineru":
        resp = loads(payload)
        require(len(resp["results"]) == 1, "MinerU 文档数量不匹配")
        value = next(iter(resp["results"].values()))["md_content"]
        require(isinstance(value, str), "MinerU 未返回 md_content 字符串")
        return response(value, "markdown", n, e)
    if kind == "mineru_zip":
        with ZipFile(BytesIO(payload)) as z:
            matches = [m for m in z.infolist() if m.filename == "markdown.md"]
            require(
                len(matches) == 1 and matches[0].file_size <= MAX_REPLY,
                "没有唯一且可安全读取的 markdown.md",
            )
            return response(z.read(matches[0]).decode("utf8"), "markdown", n, e)
    require(kind == "custom", "不支持的返回格式")
    if e.get("plain_response"):
        value = payload.decode("utf-8-sig")
    else:
        obj = loads(payload)
        if "success_path" in e:
            status = at(obj, e["success_path"])
            require(
                type(status) is type(e["success_value"]) and status == e["success_value"],
                "业务状态码不成功",
            )
        elif isinstance(obj, dict):
            require(not obj.get("error") and obj.get("success") is not False, "接口返回业务错误")
        value = at(obj, e.get("result_path", ""))
    return response(value, fmt, n, e)


def parse(data, ext, n, e, keep, uid, pack):
    k = e["kind"]
    if k in ("pymupdf", "pdfium", "pypdf"):
        return native(data, ext, e, keep)
    if k in ("scantext", "mineru_cloud"):
        from .providers import request_document

        payload = request_document(data, ext, n, e, MAX_REPLY)
        keep(payload)
        return map_payload(payload, e, n, uid, sha(data))
    if k == "offline":
        path = HOME / e["folder"] / slug(pack) / (slug(uid) + ".json")
        if e.get("wps_format") and not path.exists() and path.with_suffix(".failed.json").is_file():
            from .wps import failed

            path = path.with_suffix(".failed.json")
            require(path.stat().st_size <= 1024, "WPS 失败记录过大")
            raw = path.read_bytes()
            keep(raw)
            failed(loads(raw), e["wps_format"], uid, sha(data))
        require(path.is_file() and path.stat().st_size <= MAX_REPLY, "离线文件缺失或过大")
        payload = path.read_bytes()
        keep(payload)
        return map_payload(payload, e, n, uid, sha(data))
    if k == "command":
        with tempfile.TemporaryDirectory() as folder:
            inp = Path(folder) / ("input." + ext)
            inp.write_bytes(data)
            out = Path(folder) / "output.json"
            args = Path(folder) / "params.json"
            save(args, e["params"])
            files = {"{input}": str(inp), "{output}": str(out), "{params}": str(args)}
            result = subprocess.run(
                [files.get(a, a) for a in e["argv"]],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=folder,
                shell=False,
            )
            require(
                result.returncode == 0 and out.is_file() and out.stat().st_size <= MAX_REPLY,
                "命令执行失败或没有生成有效 output.json",
            )
            payload = out.read_bytes()
            keep(payload)
            return map_payload(payload, e, n, uid, sha(data))
    if k != "vision" and "docbench_page_dpi" in e["params"]:
        return by_page(data, ext, n, e, keep=keep)
    return remote(data, ext, n, e, keep)
