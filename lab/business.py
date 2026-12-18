"""Field-level checks for the synthetic release. Preserve the original CER alongside them."""

import re
from decimal import Decimal

from rapidfuzz.distance import Levenshtein

from .core import grid
from .score import compact

CRITICAL = "关键"
REVIEW = "需复核"
STYLE = "仅格式"
UNKNOWN = "缺证"
PASS = "一致"

# Keep identifiers opaque, including leading zeroes. The decimal grammar is intentionally conservative.
TOKEN = re.compile(
    r"(?P<日期>\d{4}-\d{2}-\d{2})|(?P<时间>\d{2}:\d{2}:\d{2})|"
    r"(?P<编号>F\d{5}-[\w]{3}-[A-Za-z0-9]{2}-\d{2}|SC-\d{4}-[A-Za-z0-9]+|X-\d{3}B)|"
    r"(?P<数字>[±+−-]?\d+(?:,\d{3})*(?:\.\d+)?[%‰]?)"
)
DECIMAL = re.compile(r"([±+−-]?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?([%‰]?)")


def display_equivalent(s):
    s = s.translate(str.maketrans("（）：，", "():,"))
    return re.sub(r"\$([+-]?\d+(?:\.\d+)?)\^\{\\circ\}C\$", r"\1℃", s)


def compare(kind, a, b):
    if a == b:
        return kind, PASS
    if kind in ("金额", "数字"):
        m, n = DECIMAL.fullmatch(a), DECIMAL.fullmatch(b)
        if m and n:
            if m[1].replace("−", "-") != n[1].replace("−", "-"):
                return "正负号", CRITICAL
            if (
                m[4] == n[4]
                and Decimal(m[2].replace(",", "") + (m[3] or ""))
                == Decimal(n[2].replace(",", "") + (n[3] or ""))
                and m[2].replace(",", "") == n[2].replace(",", "")
                and m[3] == n[3]
            ):
                return "数字格式", STYLE
    if kind == "正文":
        if display_equivalent(a) == display_equivalent(b):
            return "表示格式", STYLE
        if not b and len(a.strip("。，.、")) >= 2:
            return "整行遗漏", CRITICAL
        if a.rstrip("。") == b.rstrip("。"):
            return "标点", REVIEW
        return kind, REVIEW
    return kind, CRITICAL


def projection(a, b):
    """Project reference boundaries through one ordered edit alignment, including insertions."""
    index = [0] * (len(a) + 1)
    for tag, x, y, u, v in Levenshtein.opcodes(a, b):
        for j in range(x, y + 1):
            index[j] = u + min(j - x, v - u)
        index[y] = v
    index[0] = 0
    return lambda x, y: b[index[x] : index[y]]


def fields(text, output):
    """Key by source line and span, never by matching value alone."""
    a, b = compact(text), compact(output)
    project = projection(a, b)
    offset = 0
    # Align whole missing lines first when the renderer preserved all other line breaks.
    lines = [compact(x) for x in text.splitlines()]
    outputs = [compact(x) for x in output.splitlines()]
    intact = {}
    if len(outputs) < len(lines):
        for tag, x, y, u, v in Levenshtein.opcodes(lines, outputs):
            if tag in ("delete", "equal"):
                for i in range(x, y):
                    intact[i + 1] = "" if tag == "delete" else lines[i]
            else:
                intact = {}
                break
    for line, raw in enumerate(text.splitlines(), 1):
        s = compact(raw)
        if not s:
            continue
        end = offset + len(s)
        got = project(offset, end)
        # A shared terminal punctuation mark may align to the end of a missing final line.
        if got == "。" and len(s) > 4 and not b.endswith(s):
            got = ""
        if len(s) > 4 and s.endswith("。") and got == s[:-1] and b.endswith(s) and end < len(a):
            got = s
        # A deleted numbered line can share its initial digit with the next line.
        if len(got) <= 2 and len(s) > 8 and got.isdigit() and s[2:] not in got:
            got = ""
        if got and len(got) < len(s) and s.endswith(got) and b.count(s) >= a.count(s) and len(got) > 8:
            got = s
        if intact and all(len(x) > 1 for x in lines):
            got = intact[line]
        values = []
        for m in TOKEN.finditer(raw):
            left = len(compact(raw[: m.start()]))
            right = left + len(m[0])
            kind = m.lastgroup
            if kind == "数字":
                if re.search(r"(?:编号|档号|单号|前缀为)$", s[:left]):
                    kind = "编号"
                elif re.search(r"(?:人民币|调减|核对金额|adjustmentof|finalamountis)$", s[:left]) or s[
                    right:
                ].startswith("元"):
                    kind = "金额"
            values.append((left, right, kind, m[0]))
        yield line, s, got, values, project, offset
        offset = end


def row(key, kind, label, a, b, context="", where=None):
    category, level = compare(kind, a, b)
    return dict(
        key=key,
        kind=category,
        level=level,
        label=label,
        expected=a,
        actual=b,
        context=context,
        where=where,
    )


def prose(ref, pred):
    a = ref["text"]
    b = pred["text"]
    for line, s, got, values, project, base in fields(a, b):
        name = f"原文第 {line} 行"
        key = f"text/{line}"
        if "\t" in a.splitlines()[line - 1] and ref.get("tables"):
            continue
        # Only downgrade the explicitly recognized syntax; do not strip punctuation or signs.
        same = display_equivalent(s) == display_equivalent(got)
        if not got and len(s) > 3 and compact(b).count(s) >= compact(a).count(s):
            got = "位置改变，需核对顺序"
        if not got and s == "。":
            yield row(key, "正文", name, s, got, a.splitlines()[line - 2] + s, line)
            continue
        residual = got
        different = False
        for start, end, kind, value in values:
            actual = project(base + start, base + end)
            if start > 0 and value[:1].isdigit() and actual and got and not same:
                before = project(base, base + start)
                if before.endswith(("-", "−", "+", "±")) and not s[:start].endswith(("-", "−", "+", "±")):
                    actual = before[-1] + actual
            if same:
                actual = value
            if kind == "数字" and actual.startswith(value + "^{") and "circ" in actual:
                actual = value
            if not got or got.startswith("位置改变"):
                continue
            t = row(f"{key}/{start}", kind, name + " · " + kind, value, actual, s, line)
            if value != actual:
                different = True
                if actual:
                    residual = residual.replace(actual, value, 1)
                if kind == "数字" and (
                    s.endswith("页")
                    or s[start - 1 : start] == "第"
                    or "Printedcopy" in s
                    or "suffix" in s
                    or "fieldsfor" in s
                    or s[end : end + 1] == "."
                    or start == 0
                    and end == 2
                ):
                    t.update(level=REVIEW, kind="序号或示例")
                if ref.get("tables") and (
                    not actual or value in compact(b) and (value not in got or value in actual)
                ):
                    t.update(level=REVIEW, kind="位置待核", actual=got)
            yield t
        item = row(key, "正文", name, s, got, s, line)
        # A failed field is shown separately. Keep the complete aligned line for inspection.
        if different and residual == s:
            continue
        if different and got and not same:
            item["level"] = REVIEW
            item["kind"] = "行文差异"
        yield item


def table_checks(truth, predicted):
    for num, table in enumerate(truth, 1):
        other = predicted[num - 1] if len(predicted) >= num else []
        pos = grid(table)
        pred = grid(other) if other else {}

        def get(t, m, r, c):
            return compact(t[m[r, c]]["text"]) if (r, c) in m else ""

        def path(t, m, c):
            indexes = dict.fromkeys(m[r, c] for r in (1, 2) if (r, c) in m)
            return " / ".join(compact(t[i]["text"]) for i in indexes)

        prefix = f"表 {num}"
        width = max(c for _, c in pos)
        for c in range(1, width + 1):
            yield row(
                f"{num}/h/{c}",
                "表头归属",
                f"{prefix} · 第 {c} 列",
                path(table, pos, c),
                path(other, pred, c),
            )
        for r in sorted({r for r, c in pos if r > 2}):
            uid = get(table, pos, r, 1)
            matches = [j for j, c in pred if j > 2 and c == 1 and get(other, pred, j, 1) == uid]
            label = f"{prefix} · 行 {uid}"
            key = f"{num}/r/{r}"
            target = matches[0] if len(matches) == 1 else None
            expected = " | ".join(compact(x["text"]) for x in table if x["r"] == r)
            if target is None:
                actual = " | ".join(compact(x["text"]) for x in other if x["r"] == r)
                shifted = get(other, pred, r, 1) in {
                    get(table, pos, j, 1) for j, c in pos if j > 2 and c == 1
                }
                if shifted and not matches:
                    actual = ""
                if matches:
                    actual = "重复行号 " + uid
                yield row(
                    key,
                    "行标识" if actual else "整行遗漏",
                    label,
                    expected,
                    actual,
                )
                continue
            yield row(key, "行标识", label, uid, get(other, pred, target, 1), expected)
            for cell in table:
                c = cell["c"]
                if cell["r"] != r or c == 1:
                    continue
                head = path(table, pos, c)
                kind = (
                    "金额"
                    if "金额" in head or "单价" in head or "合计" in uid
                    else "编号"
                    if "批号" in head
                    else "数字"
                    if "数量" in head
                    else "单元格"
                )
                yield row(
                    f"{key}/{c}",
                    kind,
                    label + " · " + head,
                    compact(cell["text"]),
                    get(other, pred, target, c),
                    expected,
                )
