"""Deterministic projections of WPS v7 exports. No network or access to reference answers."""

from __future__ import annotations

import base64
import math
import re
from io import BytesIO
from zipfile import ZipFile

from lxml import etree

from .core import Invalid, dump, grid, loads, require, sha
from .formats import canonical, cell, table_text

MAX_BYTES = 32 * 1024 * 1024
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
REVISION = "wps-v7-projection-1"


def failed(obj, fmt, uid, digest):
    require(
        set(obj) == {"wps_format", "id", "input_sha256", "state", "http", "code"}
        and obj["wps_format"] == fmt
        and obj["id"] == uid
        and obj["input_sha256"] == digest
        and obj["state"] in ("failed", "rejected"),
        "WPS 失败记录不符",
    )
    reason = "WPS 拒绝请求" if obj["state"] == "rejected" else "WPS 转换失败"
    for key, label in (("http", "HTTP"), ("code", "业务码")):
        value = obj[key]
        if value is not None:
            pattern = r"[0-9]{3}" if key == "http" else r"-?[0-9]{1,12}"
            require(isinstance(value, str) and re.fullmatch(pattern, value), "WPS 错误码无效")
            reason += f" · {label} {value}"
    raise Invalid(reason)


def _finite(v):
    return type(v) in (int, float) and math.isfinite(v)


def json_pages(raw, total):
    data = loads(raw)
    require(isinstance(data, list) and len(data) == total, "WPS JSON 页数不符，可能截断")
    require(all(isinstance(p, dict) and type(p.get("number")) is int for p in data), "WPS 页码类型错误")
    pages, coordinates = [], []
    for i, p in enumerate(sorted(data, key=lambda x: x["number"])):
        require(p["number"] == i, "WPS 页码重复或缺失")
        require(type(p.get("status")) is int and p["status"] == 0, "WPS 单页失败")
        require(isinstance(p.get("lines"), list), "WPS 缺少行数组")
        texts, boxes = [], []
        for line in p["lines"]:
            require(isinstance(line, dict) and isinstance(line.get("text"), str), "WPS 缺少行文字")
            texts.append(line["text"])
            boxes.append(
                {k: line[k] for k in ("position", "box", "ori_box", "angle", "orientation") if k in line}
            )
        pages.append("\n".join(texts))
        coordinates.append(
            {k: p.get(k) for k in ("width", "height", "clockwise_rotation")} | {"lines": boxes}
        )
    return dict(canonical(pages), wps_coordinates=coordinates, page_source="wps_number")


def pdf_box(meta, index, page):
    """Display points (page.rect, after PDF /Rotate). Do not also rotate WPS upright output."""
    w, h = meta.get("width"), meta.get("height")
    if (
        not all(_finite(x) and x > 0 for x in (w, h))
        or meta.get("clockwise_rotation") != 0
        or page.cropbox != page.mediabox
        or abs((w / h) / (page.rect.width / page.rect.height) - 1) > 0.005
    ):
        return None
    xy = meta["lines"][index].get("position")
    if not isinstance(xy, list) or len(xy) != 4 or not all(map(_finite, xy)):
        return None
    a, b, c, d = xy
    if not (0 <= a < c <= w and 0 <= b < d <= h):
        return None
    return (
        a * page.rect.width / w,
        b * page.rect.height / h,
        c * page.rect.width / w,
        d * page.rect.height / h,
    )


def _paragraph(p):
    parts = []
    for node in p.iter():
        if node.tag == W + "t":
            parts.append(node.text or "")
        elif node.tag == W + "tab":
            parts.append("\t")
        elif node.tag in (W + "br", W + "cr"):
            parts.append("\n")
        elif node.tag == W + "noBreakHyphen":
            parts.append("\u2011")
    return "".join(parts)


def _blocks(parent):
    for node in parent:
        if node.tag in (W + "sdt", W + "sdtContent", W + "customXml", W + "ins"):
            yield from _blocks(node)
        else:
            yield node


def _value(node, path, default):
    child = node.find(path)
    return default if child is None else int(child.get(W + "val"))


def _table(tbl):
    # Vertical continuation must touch the exact preceding grid interval, not just any cell above.
    require(tbl.find(".//" + W + "tbl") is None, "WPS 嵌套表格需单独核对，不能压成一张表")
    active, cells = {}, []
    for r, tr in enumerate((v for v in _blocks(tbl) if v.tag == W + "tr"), 1):
        c = 1 + _value(tr, W + "trPr/" + W + "gridBefore", 0)
        following = {}
        for tc in (v for v in _blocks(tr) if v.tag == W + "tc"):
            span = _value(tc, W + "tcPr/" + W + "gridSpan", 1)
            require(tc.find(W + "tcPr/" + W + "hMerge") is None, "需先转换旧版横向合并标记")
            merge = tc.find(W + "tcPr/" + W + "vMerge")
            kind = None if merge is None else merge.get(W + "val", "continue")
            require(kind in (None, "continue", "restart"), "未知纵向合并类型")
            value = "\n".join(_paragraph(p) for p in _blocks(tc) if p.tag == W + "p")
            key = (c, span)
            if kind == "continue":
                require(key in active, "WPS 纵向合并没有对应起点或跨度不一致")
                anchor = active[key]
                anchor["rs"] += 1
                if value.strip():
                    anchor["text"] += "\n" + value
            else:
                anchor = cell(r, c, value, cs=span)
                shade = tc.find(W + "tcPr/" + W + "shd")
                if (
                    shade is not None
                    and shade.get(W + "val") == "clear"
                    and not shade.get(W + "themeFill")
                ):
                    rgb = shade.get(W + "fill", "").upper()
                    if re.fullmatch(r"[0-9A-F]{6}", rgb):
                        anchor["background_rgb"] = rgb
                        if rgb == "FFFFFF":
                            anchor["background_class"] = "白底"
                        elif rgb[:2] == rgb[2:4] == rgb[4:] and rgb != "000000":
                            anchor["background_class"] = "灰底"
                cells.append(anchor)
            if kind:
                following[key] = anchor
            c += span
        active = following
    grid(cells)
    return cells


def docx_pages(raw, total):
    with ZipFile(BytesIO(raw)) as z:
        entries = [i for i in z.infolist() if i.filename == "word/document.xml"]
        require(
            len(entries) == 1 and 0 < entries[0].file_size <= MAX_BYTES, "WPS DOCX 主文档缺失、重复或过大"
        )
        xml = z.read(entries[0])
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    doc = etree.fromstring(xml, parser)
    require(not doc.getroottree().docinfo.doctype and doc.tag == W + "document", "不支持的 Word XML")
    body = doc.find(W + "body")
    require(body is not None, "WPS DOCX 缺少正文")
    sections, lines, tables = [], [], []
    ambiguous = any(node.get(W + "type") == "page" for node in body.iter(W + "br")) or any(
        node.get(W + "val", "1") not in ("0", "false", "off") for node in body.iter(W + "pageBreakBefore")
    )
    for block in _blocks(body):
        if block.tag == W + "tbl":
            t = _table(block)
            tables.append(t)
            lines.append(table_text(t))
        elif block.tag == W + "p":
            lines.append(_paragraph(block))
        section = block if block.tag == W + "sectPr" else block.find(W + "pPr/" + W + "sectPr")
        if section is not None:
            kind = section.find(W + "type")
            # sectPr at the END describes how this section STARTS relative to its predecessor.
            start = kind.get(W + "val") if kind is not None else "nextPage"
            sections.append((start, lines, tables))
            lines, tables = [], []
    if lines or tables or not sections:
        sections.append(("nextPage", lines, tables))
    pages = []
    for start, lines, tables in sections:
        if not pages or start == "nextPage":
            pages.append({"lines": [], "tables": []})
        elif start != "continuous":
            ambiguous = True
        pages[-1]["lines"].extend(lines)
        pages[-1]["tables"].extend(tables)
    # Word can reflow. Keep unresolved tables for inspection without guessing a physical page.
    source = "wps_sections"
    if total == 1 or ambiguous or len(pages) != total:
        pages = [
            {
                "lines": [line for p in pages for line in p["lines"]],
                "tables": [t for p in pages for t in p["tables"]],
            }
        ]
        source = "single_input" if total == 1 else "unlocated"
    for page in pages:
        page["text"] = "\n".join(page.pop("lines"))
    return dict(
        canonical(pages, paginated=source != "unlocated"), page_source=source, section_count=len(sections)
    )


def project(raw, fmt, total):
    require(0 < len(raw) <= MAX_BYTES and fmt in ("json", "docx"), "WPS 原始结果格式或大小错误")
    return (json_pages if fmt == "json" else docx_pages)(raw, total)


def _visible(pred):
    if not pred["paginated"]:
        return {"text": pred["pages"][0]["text"]}
    return {"pages": [{k: p[k] for k in ("number", "text", "tables")} for p in pred["pages"]]}


def envelope(uid, digest, raw, fmt, total):
    pred = project(raw, fmt, total)
    return dict(
        id=uid,
        input_sha256=digest,
        projection=REVISION,
        wps_format=fmt,
        raw_sha256=sha(raw),
        raw_b64=base64.b64encode(raw).decode(),
        **_visible(pred),
    )


def replay(obj, fmt, total):
    require(obj.get("projection") == REVISION and obj.get("wps_format") == fmt, "WPS 投影或格式不一致")
    raw = base64.b64decode(obj["raw_b64"], validate=True)
    require(sha(raw) == obj.get("raw_sha256"), "WPS 原始结果哈希不一致")
    pred = project(raw, fmt, total)
    expected = _visible(pred)
    require(
        set(obj)
        == set(expected) | {"id", "input_sha256", "projection", "wps_format", "raw_sha256", "raw_b64"}
        and all(dump(obj[k]) == dump(v) for k, v in expected.items()),
        "WPS 原始结果与离线投影不一致",
    )
    return pred
