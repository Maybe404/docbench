"""Diagnostics for the position, header path, amount and carry on the synthetic ledger30 forms."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from decimal import Decimal

from lab.core import grid, require


def norm(value):
    return "".join(unicodedata.normalize("NFKC", value).split())


def cents(value):
    # Refuse malformed thousands groups, currency guesses, bare dashes and implicit zeros.
    s = unicodedata.normalize("NFKC", value).strip().replace("−", "-")
    if re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?", s):
        return int(Decimal(s.replace(",", "")) * 100)
    return None


def slots(table):
    return {pos: table[n] for pos, n in grid(table).items()} if table else {}


def value(positions, r, c):
    return norm(positions.get((r, c), {}).get("text", ""))


def column(positions, depth, c):
    seen = set()
    path = []
    for r in range(1, depth + 1):
        cell = positions.get((r, c))
        if not cell or not norm(cell["text"]):
            return ()
        k = cell["r"], cell["c"]
        if k not in seen:
            path.append(norm(cell["text"]))
            seen.add(k)
    return tuple(path)


def standalone(pos, r, c):
    cell = pos.get((r, c))
    return cell is not None and (cell["r"], cell["c"], cell.get("rs", 1), cell.get("cs", 1)) == (
        r,
        c,
        1,
        1,
    )


def diagnose(truth, pred):
    """Keep unresolved structure separate from incorrect digits, and retention separate from shading."""
    require(truth["scope"] == "full" and len(truth["pages"]) == 2, "需要两页续表答案")
    counts = Counter()
    gaps = []
    subtotal = {}
    for n, gold in enumerate(truth["pages"], 1):
        (table,) = gold["tables"]
        page = pred["pages"][n - 1] if pred["paginated"] and n <= len(pred["pages"]) else {}
        tables = page.get("tables", [])
        ref = slots(table)
        actual = slots(tables[0]) if len(tables) == 1 else {}
        meta = gold["ledger"]
        depth = meta["depth"]
        paths = {c: column(ref, depth, c) for c in range(5, 11)}
        got = {c: column(actual, depth, c) for c in paths}
        require(len(set(paths.values())) == 6 and all(paths.values()), "金额表头不唯一")
        for c in paths:
            counts["head"] += 1
            counts["head_ok"] += int(paths[c] == got[c])
        for r in meta["details"]:
            counts["rows"] += 1
            code = value(ref, r, 3)
            counts["id_ok"] += int(standalone(actual, r, 3) and value(actual, r, 3) == code)
            counts["id_text"] += int(code in norm(page.get("text", "")))
            counts["date_ok"] += int(standalone(actual, r, 4) and value(actual, r, 4) == value(ref, r, 4))
        for r in meta["details"] + list(meta["bands"].values()):
            detail = r in meta["details"]
            label = "detail" if detail else "summary"
            keys = (1, 2, 3, 4) if detail else (1,)
            expected = tuple(value(ref, r, c) for c in keys)
            observed = tuple(value(actual, r, c) for c in keys)
            aligned = expected == observed
            for c, header in paths.items():
                wanted = ref[r, c]["text"]
                a = cents(wanted)
                require(a is not None, "非金额答案")
                key = actual.get((r, c), {}) if standalone(actual, r, c) else {}
                b = cents(key.get("text", ""))
                bound = aligned and header == got[c] and a == b
                counts[label] += 1
                counts[label + "_value"] += int(a == b)
                counts[label + "_bound"] += int(bound)
                counts["amount"] += 1
                counts["amount_ok"] += int(a == b)
                counts["amount_bound"] += int(bound)
                if a < 0 or a == 0:
                    k = "negative" if a < 0 else "zero"
                    counts[k] += 1
                    counts[k + "_ok"] += int(a == b)
                    counts[k + "_bound"] += int(bound)
                if not bound:
                    reason = (
                        "格位缺失"
                        if not key
                        else "金额缺失或格式不明"
                        if b is None
                        else "符号反转"
                        if a != b and a == -b
                        else "金额不同"
                        if a != b
                        else "行归属不符"
                        if not aligned
                        else "表头归属不符"
                    )
                    counts[reason] += 1
                    gaps.append(
                        dict(
                            page=n,
                            r=r,
                            c=c,
                            ref=expected,
                            actual=observed,
                            header=header,
                            observed_header=got[c],
                            wanted=wanted,
                            found=key.get("text"),
                            issue=reason,
                        )
                    )
                if n == 1 and r == meta["bands"]["本页小计"]:
                    subtotal[header] = (a, b, bound)
                if n == 2 and r == meta["bands"]["承前页"]:
                    prev, prev_out, valid = subtotal[header]
                    require(prev == a, "底稿跨页金额不符")
                    counts["carry"] += 1
                    counts["carry_ok"] += int(valid and bound and prev_out == b)
        for cell in table:
            if cell["text"]:
                continue
            r, c = cell["r"], cell["c"]
            forbid = [r, c] in meta["forbidden"]
            k = "forbidden" if forbid else "blank"
            counts[k] += 1
            intact = standalone(actual, r, c)
            counts[k + "_empty"] += int(intact and not value(actual, r, c))
            counts[k + "_filled"] += int(intact and bool(value(actual, r, c)))
            counts[k + "_unlocated"] += int(not intact)
            color = actual.get((r, c), {}).get("background_class")
            counts[k + "_color"] += int(intact and color == ("灰底" if forbid else "白底"))
            counts[k + "_color_known"] += int(intact and color in ("灰底", "白底"))
    require(counts["carry"] == 6, "承接项数异常")
    return dict(counts=dict(counts), issues=gaps)
