"""Project text from explicitly declared formats only; never execute provider markup."""

from __future__ import annotations

import re

from lxml import etree, html
from markdown_it import MarkdownIt

from .core import Invalid, grid, require


def cell(r, c, text, rs=1, cs=1):
    return dict(r=r, c=c, rs=rs, cs=cs, text=text)


def normalize_space(s):
    return " ".join(s.split())


def from_element(el, rect=False):
    if el.xpath(".//table"):
        raise Invalid("嵌套表格不支持自动比对")
    result = []
    occupied = set()
    for row, tr in enumerate(el.xpath("./tr|./thead/tr|./tbody/tr|./tfoot/tr"), 1):
        col = 1
        for td in tr.xpath("./td|./th"):
            while (row, col) in occupied:
                col += 1
            rs = int(td.get("rowspan", "1"))
            cs = int(td.get("colspan", "1"))
            require(
                0 < rs <= 1000 and 0 < cs <= 1000 and rs * cs + len(occupied) <= 100000, "无效表格跨度"
            )
            for br in td.xpath(".//br"):
                br.tail = " " + (br.tail or "")
            value = normalize_space(td.text_content())
            result.append(cell(row, col, value, rs, cs))
            occupied.update((r, c) for r in range(row, row + rs) for c in range(col, col + cs))
            col += cs
    grid(result, rect)
    return result


def html_table(s, rect=False):
    doc = html.fragment_fromstring(s, create_parent="div")
    tables = doc.xpath(".//table")
    require(len(tables) == 1, "需要一张表格")
    return from_element(tables[0], rect)


def table_text(t):
    rows = {}
    for x in sorted(t, key=lambda c: (c["r"], c["c"])):
        rows.setdefault(x["r"], []).append(x["text"])
    return "\n".join("\t".join(v) for v in rows.values())


def project(s, fmt):
    require(isinstance(s, str), "返回结果必须是字符串")
    require(fmt in ("text", "markdown", "html"), "未知返回格式")
    if fmt == "text":
        return {"text": s, "tables": [], "warnings": []}
    warnings = []
    original = s
    # lxml can read invalid XML controls in HTML but raises when a block's
    # tail is reassigned. Mark each damaged glyph in the projection only.
    s, damaged = re.subn(r"[\x01-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "\ufffd", s)
    if damaged:
        warnings.append(f"原文含 {damaged} 个 XML 非法字符，文本投影以 U+FFFD 标记，请复核原串")
    if fmt == "markdown":
        # Strip a single document wrapper, not arbitrary code blocks.
        m = re.fullmatch(r"\s*```(markdown|md|html)\s*\n(.*)\n```\s*", s, re.S | re.I)
        if m:
            s = m.group(2)
            warnings.append("已移除文档最外层代码围栏")
        # markdown-it follows GFM and silently drops surplus cells/pads missing ones.
        # Never let that turn malformed predictions into perfect tables.
        from markdown_it.rules_block.table import escapedSplit

        parser = (
            MarkdownIt("commonmark", {"html": True, "maxNesting": 40})
            .disable(["list", "hr", "lheading"])
            .enable("table")
        )
        tokens = parser.parse(s)
        lines = s.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        for token in tokens:
            if token.type == "table_open":
                width = None
            if token.type == "tr_open":
                cols = escapedSplit(lines[token.map[0]].strip())
                if cols and not cols[0]:
                    cols.pop(0)
                if cols and not cols[-1]:
                    cols.pop()
                if width is None:
                    width = len(cols)
                if len(cols) != width:
                    return {
                        "text": original,
                        "tables": [],
                        "warnings": ["Markdown 表格列数与表头不符，保留原串且不推断格位"],
                    }
        s = parser.renderer.render(tokens, parser.options, {})
    require("\x00" not in s, "标记含 NUL，拒绝截断")
    if not s.strip():
        return {"text": "", "tables": [], "warnings": warnings}
    try:
        parser = html.HTMLParser(no_network=True, remove_comments=True)
        doc = html.fragment_fromstring(s, create_parent="div", parser=parser)
        require(not any(i.level_name == "FATAL" for i in parser.error_log), "HTML 解析失败")
        if parser.error_log:
            warnings.append("HTML 标记存在异常，请检查原始响应")
        if len(re.findall(r"<table[\s>]", s, re.I)) != len(re.findall(r"</table\s*>", s, re.I)):
            return {"text": original, "tables": [], "warnings": ["HTML 表格未闭合，保留原串且不推断格位"]}
        hidden = doc.xpath(".//script|.//style|.//template|.//noscript")
        if hidden or "<!--" in s:
            warnings.append("标记中存在非正文节点，投影已排除，请复核原始文本")
        for el in hidden:
            el.drop_tree()
        tables = []
        for el in doc.xpath(".//table[not(ancestor::table)]"):
            try:
                t = from_element(el)
                tables.append(t)
                projected = table_text(t)
            except (ValueError, TypeError) as e:
                tables.append([])
                warnings.append("表格投影失败，第 %d 张：%s" % (len(tables), str(e)[:120]))
                projected = el.text_content()
            replacement = html.Element("pre")
            replacement.text = projected
            replacement.tail = el.tail
            el.getparent().replace(el, replacement)
        for el in doc.iterdescendants():
            if el.tag in (
                "br",
                "p",
                "pre",
                "div",
                "tr",
                "li",
                "h1",
                "h2",
                "h3",
                "h4",
                "h5",
                "h6",
                "section",
                "article",
                "blockquote",
            ):
                el.tail = "\n" + (el.tail or "").lstrip("\n")
        text = doc.text_content().rstrip("\n")
    except (etree.LxmlError, RecursionError, UnicodeError) as e:
        raise Invalid("无法投影标记文本") from e
    if not text.strip() and original.strip():
        warnings.append("标记投影未提取到文字")
    return {"text": text, "tables": tables, "warnings": warnings}


def canonical(units, fmt="text", *, paginated=True):
    require(isinstance(units, list) and 0 < len(units) <= 2000, "解析结果缺失或页数越界")
    require(paginated or len(units) == 1, "非分页结果应包含一份全文")
    pages = []
    for i, u in enumerate(units, 1):
        if isinstance(u, str):
            p = project(u, fmt)
        else:
            require(
                isinstance(u, dict) and type(u.get("number", i)) is int and u.get("number", i) == i,
                "输出页码重复、缺失或乱序",
            )
            p = project(u["text"], fmt)
            if "tables" in u:
                require(isinstance(u["tables"], list), "tables 类型错误")
                for t in u["tables"]:
                    grid(t)
                p["tables"] = u["tables"]
        p["literal"] = u if isinstance(u, str) else u["text"]
        p["number"] = i if paginated else None
        pages.append(p)
    return {"paginated": paginated, "pages": pages}
