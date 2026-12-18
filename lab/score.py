"""Deterministic local metrics. Unsupported evidence is never a passing check."""

from __future__ import annotations

import re
import unicodedata as ud
from collections import Counter, defaultdict
from itertools import zip_longest

from fuzzysearch import find_near_matches
from rapidfuzz.distance import Levenshtein as edit

from .core import grid, require
from .formats import normalize_space

POLICY = "db-1.1"
NUMBER = re.compile(r"[+\-−]?\d+(?:[,，]\d{3})*(?:[.．]\d+)?[%％‰]?")


def strict(s):
    return s.replace("\r\n", "\n").replace("\r", "\n")


def compact(s):
    return "".join(ud.normalize("NFC", s).split())


def folded(s):
    return normalize_space(ud.normalize("NFC", s))


def differences(a, b, limit=400):
    """Edit operations in original codepoint offsets. Huge pairs: no approximate alignment."""
    if a == b:
        return {"items": [], "truncated": False}
    if len(a) * len(b) > 65_000_000 or max(len(a), len(b)) > 30000:
        return {"items": [], "truncated": True, "reason": "此页较长，仍按精确距离计分。请下载全文核对。"}
    segments = []
    for tag, x, y, u, v in edit.opcodes(a, b):
        if tag == "equal":
            continue
        if len(segments) >= limit:
            return {"items": segments, "truncated": True}
        segments.append(dict(op=tag, ref=[x, y], pred=[u, v], expected=a[x:y], actual=b[u:v]))
    return {"items": segments, "truncated": False}


def cell_map(t):
    return {(x["r"], x["c"]): (x.get("rs", 1), x.get("cs", 1), folded(x["text"])) for x in t}


def tables(ref, pred, c, errors, page):
    for no, (t, u) in enumerate(zip_longest(ref, pred), 1):
        a, b = cell_map(t or []), cell_map(u or [])
        c["tables"] += int(t is not None)
        c["pred_tables"] += int(u is not None)
        c["tables_ok"] += int(t is not None and a == b)
        c["cells"] += len(a)
        c["pred_cells"] += len(b)
        for key in sorted(a.keys() | b.keys()):
            expected, actual = a.get(key), b.get(key)
            if actual and expected and expected[:2] == actual[:2]:
                c["shape_ok"] += 1
            for group, predicate in (("nonempty", bool), ("numeric", NUMBER.search)):
                if expected and predicate(expected[2]):
                    c[group + "_cells"] += 1
                    c[group + "_cells_ok"] += int(actual == expected)
                if actual and predicate(actual[2]):
                    c["pred_" + group + "_cells"] += 1
            if expected == actual:
                c["cells_ok"] += 1
            else:
                errors.append(
                    dict(page=page, table=no, r=key[0], c=key[1], expected=expected, actual=actual)
                )


def neighbors(t, q):
    def match(x, y):
        a, b = folded(x), folded(y)
        return bool(a and b) and edit.distance(a, b) <= min(q.get("max_diffs", 0), len(b) - 1)

    pos = grid(t) if t else {}
    for x in t:
        if not match(x["text"], q["cell"]):
            continue
        r, k = x["r"], x["c"]
        h = x.get("rs", 1)
        w = x.get("cs", 1)
        rel = {
            "up": [(r - 1, k)],
            "down": [(r + h, k)],
            "left": [(r, k - 1)],
            "right": [(r, k + w)],
            "top_heading": [(i, k) for i in range(1, r)],
            "left_heading": [(r, j) for j in range(1, k)],
        }
        clauses = [
            any(p in pos and match(t[pos[p]]["text"], q[field]) for p in coords)
            for field, coords in rel.items()
            if q.get(field) is not None
        ]
        if clauses and all(clauses):
            return True
    return False


def locations(term, hay, dist):
    if not term:
        return []
    if dist <= 0:
        return [(m.start(), m.end()) for m in re.finditer(re.escape(term), hay)]
    return [(m.start, m.end) for m in find_near_matches(term, hay, max_l_dist=min(dist, len(term) - 1))]


def conditions(p, u, failed):
    """Local diagnostic only. Distinguish exact snippets from bounded edit-distance checks."""
    s = folded(u.get("text", ""))
    raw = u.get("literal", u.get("text", ""))
    counted = Counter()
    for q in p.get("checks", []):
        k = q["type"]
        n = q.get("max_diffs", 0) or 0
        if k == "baseline":
            yield q, None, "baseline 规则未执行"
            continue
        if failed or not s and not (k == "table" and u.get("tables")):
            yield q, False, "无可用输出"
            continue
        if k in ("block", "entity"):
            a = compact(q["text"])
            seq = compact(s)
            counted[a] += 1
            if re.fullmatch(r"[+−\-]?\d+(?:[,.]\d+)?%?", a):
                total = len(re.findall(r"(?<!\d)" + re.escape(a) + r"(?!\d)", s))
            else:
                total = seq.count(a)
            ok = bool(a) and total >= counted[a]
            reason = "忽略空白的片段计数"
        elif k == "math":
            ok = bool(compact(q["math"])) and compact(q["math"]) in compact(raw)
            reason = "仅比较公式字面，不验证等价性"
        elif k == "table":
            ok = any(neighbors(t, q) for t in u.get("tables", []))
            reason = "按相邻格及上方/左方表头候选检查" if u.get("tables") else "无结构化表格"
        elif k == "order":
            a = locations(folded(q["before"]), s, n)
            b = locations(folded(q["after"]), s, n)
            ok = bool(a and b and min(y for x, y in a) <= max(x for x, y in b))
            reason = f"顺序与非重叠，容差 {n}"
        else:
            term = folded(q["text"])
            hay = s
            if not q.get("case_sensitive", True):
                term = term.lower()
                hay = hay.lower()
            first, last = q.get("first_n"), q.get("last_n")
            parts = ([hay[:first]] if first else []) + ([hay[-last:]] if last else [])
            match = any(locations(term, part, n) for part in parts or [hay])
            ok = match if k == "present" else not match
            reason = f"片段编辑距离容差 {n}"
        yield q, bool(ok), reason


def text_counts(a, b, c):
    for key, ref, hyp in (
        ("strict", strict(a), strict(b)),
        ("content", compact(a), compact(b)),
        ("numbers", NUMBER.findall(a), NUMBER.findall(b)),
    ):
        require(
            len(ref) + len(hyp) <= 2000000 and len(ref) * len(hyp) < 160_000_000_000,
            "全文比较超过精确评分上限，需分卷处理",
        )
        c[key + "_n"] += len(ref)
        c[key + "_edits"] += edit.distance(ref, hyp)
    c["texts"] += 1
    c["strict_exact"] += int(strict(a) == strict(b))
    c["content_exact"] += int(compact(a) == compact(b))
    if NUMBER.search(a) or NUMBER.search(b):
        c["numeric_docs"] += 1
        c["numbers_exact"] += int(NUMBER.findall(a) == NUMBER.findall(b))


def score(truth, pred, failed=False, *, policy=POLICY):
    """Score full text globally and *also* page-by-page; never infer page boundaries."""
    scope = truth["scope"]
    refs = truth["pages"]
    units = pred["pages"]
    paginated = pred["paginated"] or len(refs) == 1 and len(units) == 1
    c = Counter()
    checks = []
    errors = []
    warnings = []
    page_stats = []
    if scope == "none":
        return dict(counts={}, pages=[], checks=[], errors=[], warnings=["无标准答案，仅供查看"])
    c["evaluated"] = 1
    if failed:
        units = []
    if scope == "full":
        a = "\n".join(p["text"] for p in refs)
        b = "\n".join(p["text"] for p in units)
        text_counts(a, b, c)
        literal = "\n".join(p.get("literal", p["text"]) for p in units)
        require(
            len(a) + len(literal) <= 2_000_000 and len(a) * len(literal) < 160_000_000_000,
            "原文比较超过上限",
        )
        c["literal_n"] = len(strict(a))
        c["literal_exact"] = int(strict(a) == strict(literal))
        c["literal_edits"] = (
            edit.distance(strict(a), strict(literal)) if literal != b else c["strict_edits"]
        )

        # Preserve ASCII word boundaries that a whitespace-free comparison could hide.
        def words(s):
            return re.findall(r"[a-zA-Z]+", s)

        c["word_sequence_ok"] = int(words(a) == words(b))
        c["full"] = 1
        c["ref_pages"] = len(refs)
        if not paginated:
            warnings.append("接口未提供分页。全文仍计分，无法验证页级对应。")
        elif len(units) != len(refs):
            warnings.append(f"页数不符：预期 {len(refs)}，得到 {len(units)}")
        if paginated:
            c["output_pages"] = len(units)
    for i, (p, u) in enumerate(zip_longest(refs, units, fillvalue={}), 1):
        stat = {"page": i}
        if scope == "full" and paginated:
            a = compact(p.get("text", ""))
            b = compact(u.get("text", ""))
            complete = bool(p and u and a == b)
            if p and u:
                c["paired_pages"] += 1
            c["page_ok"] += int(complete)
            stat.update(
                chars=len(a), edits=edit.distance(a, b), exact=complete, missing=not u, extra=not p
            )
        if scope in ("full", "tables") or p.get("tables"):
            tables(p.get("tables", []), u.get("tables", []) if paginated else [], c, errors, i)
            if not paginated and u.get("tables"):
                # Unlocated tables cannot match a page. Count extras as false positives.
                tables([], u["tables"], c, errors, None)
        if p.get("skipped"):
            warnings.append(f"第 {i} 页的表格标注无法展开，结构项未计分")
        for q, ok, why in conditions(p, u, failed):
            k = q["type"]
            if ok is None:
                c["unsupported"] += 1
            else:
                c["checks"] += 1
                c["hits"] += int(ok)
                c["q_" + k] += 1
                c["hit_" + k] += int(ok)
            checks.append(dict(page=i, id=q["id"], kind=k, ok=ok, detail=why))
        page_stats.append(stat)
    if scope == "full":
        if not c["word_sequence_ok"] and c["content_exact"]:
            warnings.append("忽略空白后内容相同，但英文字母词边界发生变化")
        matched = int(
            not failed
            and paginated
            and len(refs) == len(units)
            and c["page_ok"] == len(refs)
            and c["word_sequence_ok"]
            and c["tables_ok"] == c["tables"] == c["pred_tables"]
            and c["numbers_exact"] == c["numeric_docs"]
        )
        c["verified_full"] = int(matched and not any(p.get("warnings") for p in units))
        if policy == POLICY:
            c["matched_full"] = matched
            c["unlocated_full"] = int(not paginated)
            # A diagnostic only. Never repair order or merge adjacent numbers for acceptance.
            seqs = [
                NUMBER.findall(re.sub(r"(?<=\d)[ \u00a0]*([,，])[ \u00a0]*(?=\d{3}(?!\d))", r"\1", s))
                for s in ("\n".join(p["text"] for p in seq) for seq in (refs, units))
            ]
            c["grouped_n"] = len(seqs[0])
            c["grouped_edits"] = edit.distance(*seqs)
        c["verified_strict"] = int(
            c["verified_full"]
            and all(strict(p["text"]) == strict(u["text"]) for p, u in zip(refs, units))
        )
    if not (c["checks"] or c["tables"] or c["full"]):
        c["evaluated"] = 0
    return dict(counts=dict(c), pages=page_stats, checks=checks, errors=errors, warnings=warnings)


def rates(d):
    c = Counter(d)

    def ratio(k, n):
        return c[k] / c[n] if c[n] else None

    def accuracy(key):
        a = ratio(key + "_edits", key + "_n")
        return 1 - a if a is not None else None

    def f1(k, n):
        denom = c[n] + c["pred_" + n]
        return 2 * c[k] / denom if denom else None

    return dict(
        literal=accuracy("literal"),
        content=accuracy("content"),
        **(
            dict(
                matched_full=ratio("matched_full", "full"),
                grouped=accuracy("grouped"),
                unlocated_full=ratio("unlocated_full", "full"),
            )
            if "matched_full" in c
            else {}
        ),
        strict=accuracy("strict"),
        numbers=accuracy("numbers"),
        content_cer=ratio("content_edits", "content_n"),
        strict_cer=ratio("strict_edits", "strict_n"),
        strict_exact=ratio("strict_exact", "texts"),
        literal_exact=ratio("literal_exact", "texts"),
        strict_full=ratio("verified_strict", "full"),
        content_exact=ratio("content_exact", "texts"),
        full=ratio("verified_full", "full"),
        page=ratio("page_ok", "ref_pages"),
        numeric_docs=ratio("numbers_exact", "numeric_docs"),
        table=f1("tables_ok", "tables"),
        cell=f1("cells_ok", "cells"),
        shape=f1("shape_ok", "cells"),
        nonempty_cell=f1("nonempty_cells_ok", "nonempty_cells"),
        numeric_cell=f1("numeric_cells_ok", "numeric_cells"),
        checks=ratio("hits", "checks"),
        **{k: ratio("hit_" + k[2:], k) for k in c if k.startswith("q_")},
    )


def summarize(rows):
    """Keep denominators and per-scope breakdown visible. Empty metrics are null."""
    import math

    c = Counter()
    dur = []
    status = Counter()
    groups = set()
    for r in rows:
        c.update(r["counts"])
        status[r["status"]] += 1
        groups.add(r["group"])
        dur.append(r["elapsed"])
    dur.sort()
    return dict(
        counts=dict(c),
        rates=rates(c),
        status=dict(status),
        files=sum(status.values()),
        groups=len(groups),
        elapsed=sum(dur),
        p95=dur[math.ceil(0.95 * len(dur)) - 1] if dur else None,
    )


def breakdown(rows, key):
    groups = defaultdict(list)
    for r in rows:
        for name in r["tags"] if key == "tags" else [r[key]]:
            groups[name].append(r)
    return {k: summarize(v) for k, v in sorted(groups.items())}
