"""Prediction-only conflict detector. No access to datasets, result paths, or scoring code."""

import re
from datetime import date
from decimal import Decimal

NUM = r"[-+−]?\d+(?:,\d{3})*(?:\.\d+)?"
FIELDS = {
    "date": r"\d{4}-\d{2}-\d{2}",
    "time": r"\d{2}:\d{2}:\d{2}",
    "reference": r"(?<=reference)[A-Z0-9]+(?:-[a-zA-Z0-9]+)+",
    "batch": r"(?<=batch)[A-Z]-[A-Z0-9]+",
    "code": r"SC-\d+-(?:(?!SC-)[a-zA-Z0-9])+",
    "initial": rf"(?<=lists){NUM}",
    "adjustment": rf"(?<=adjustmentof){NUM}",
    "total": rf"(?<=amountis){NUM}",
    "budget": rf"(?<=人民币){NUM}",
    "delta": rf"(?<=调减){NUM}",
    "count": rf"(?<=总数为){NUM}",
    "receipt": r"(?<=交接单号)[A-Za-z0-9]+",
    "record": r"(?<=记录编号)[A-Za-z0-9]+",
}
LEDGER = ("initial", "adjustment", "total")


def compact(text):
    return "".join(text.split())


def slots(text):
    s = compact(text)
    return {k: [m.group() for m in re.finditer(pattern, s)] for k, pattern in FIELDS.items()}


def balanced(d):
    if any(len(d[k]) != 1 for k in LEDGER):
        return False
    a, b, c = (Decimal(d[k][0].replace(",", "").replace("−", "-")) for k in LEDGER)
    return a + b == c


def valid_date(value):
    try:
        date.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    return True


def decide(pages):
    """Input in baseline, automatic, visual order. Return suggestions, never rewrite the source."""
    texts = [compact(p["text"]) for p in pages]
    parsed = [slots(t) for t in texts]
    events = {}

    def emit(key, values, reason="", pick=None):
        events[key] = {
            "values": values,
            "reason": reason,
            "action": "replace" if pick is not None else "review" if reason else "keep",
            "source": pick if pick is not None else 0,
        }

    for key in FIELDS:
        series = [s[key] for s in parsed]
        for index in range(len(series[0])):
            v = [seq[index] if len(seq) == len(series[0]) else None for seq in series]
            reason = "不同路径冲突或缺项" if len(set(v)) > 1 else ""
            pick = None
            if key == "date" and not valid_date(v[0]):
                options = [i for i, x in enumerate(v) if valid_date(x)]
                reason = "日期无效"
                if len(series[0]) == 1 and len({v[i] for i in options}) == 1:
                    pick = options[0]
            if key in LEDGER and all(len(parsed[0][k]) == 1 for k in LEDGER) and not balanced(parsed[0]):
                options = [i for i, d in enumerate(parsed) if balanced(d)]
                # Keep each whole reconciliation together. Do not synthesize a value by subtraction.
                if len({tuple(parsed[i][k][0] for k in LEDGER) for i in options}) == 1:
                    if v[options[0]] != v[0]:
                        pick = options[0]
                        reason = "原三项不平，另一组原始数值唯一满足期初加调整等于期末"
                else:
                    reason = "账目不平，缺少唯一候选"
            emit(f"{key}/{index}", v, reason, pick)
    # A common final sentence is evidence for review, not authority to append a legal clause.
    lines = [re.findall(r"[^。！？]{6,100}[。！？]", s) for s in texts]
    tails = [ls[-1] if ls else None for ls in lines]
    if any(tails):
        emit("tail", tails, "末句不一致" if len(set(tails)) > 1 else "")
    counts = [sum(len(t) for t in p["tables"]) for p in pages]
    if any(counts):
        displaced = not counts[0] and max(counts) >= 6
        emit("page", counts, "本页缺表，其他路径有结构行" if displaced else "")
    for k, t in enumerate(pages[0]["tables"]):
        if not t:
            continue
        last = max(x["r"] for x in t)
        final = [x for x in t if x["r"] == last]
        prior = [x for x in t if x["r"] == last - 1]
        suspicious = (
            len(final) == 1
            and final[0]["cs"] >= 4
            and len(prior) >= 4
            and not any(compact(x["text"]) for x in prior)
            and bool(compact(final[0]["text"]))
        )
        emit(
            f"footer/{k}",
            [final[0]["text"], None, None],
            "空白网格后出现跨整行文字，人工核对行界" if suspicious else "",
        )
    return events


def option_rows(pages):
    """Compare numbered alternatives in like-labelled rows even if a parser joined pages."""
    out = {}
    for page in pages:
        for t in page["tables"]:
            for cell in t:
                if cell["c"] != 1:
                    continue
                label = compact(cell["text"])
                if not re.fullmatch(r"[\u4e00-\u9fff]{2,14}", label):
                    continue
                right = [x for x in t if x["r"] == cell["r"] and x["c"] > 1]
                if not right:
                    continue
                text = compact(min(right, key=lambda x: x["c"])["text"])
                ids = re.findall(r"(?<!\d)(\d)(?=[\u4e00-\u9fff])", text)
                if ids and ids[0] == "1":
                    out.setdefault(label, []).append(ids)
    return {k: v[0] for k, v in out.items() if len(v) == 1}


def judge(doc):
    decisions = [decide(p) for p in zip(*doc, strict=True)]
    opts = [option_rows(p) for p in doc]
    groups = {}
    for k in set().union(*opts):
        values = [x.get(k) for x in opts]
        conflict = values[1] and values[1] == values[2] and values[0] != values[1]
        groups[k] = dict(
            values=values,
            action="review" if conflict else "keep",
            source=0,
            reason="两路存在额外编号选项" if conflict else "",
        )
    return dict(pages=decisions, groups=groups)
