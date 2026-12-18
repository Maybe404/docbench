"""Independent, read-only arithmetic check of DocBench 1.0 full-text and olm baselines.

Run with Python 3.11+ and no external libraries:
  python DocBench-Audit.py /path/to/DocBench
  python DocBench-Audit.py /path/to/DocBench --run RUN_ID

Uses saved projections. Does not validate visual truth or API projection.
Also checks local olm conditions for single-page text-only predictions.
Run the main offline replay separately. Use within trusted local project folders.
"""

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path


def check(ok, msg):
    if not ok:
        raise ValueError(str(msg))


def read(path, digest=None):
    b = path.read_bytes()
    if digest is not None:
        check(hashlib.sha256(b).hexdigest() == digest, f"Digest mismatch: {path}")
    return json.loads(b)


@lru_cache(maxsize=512)
def distance(a, b):
    """Unit-cost Levenshtein distance (Myers 1999 bit vectors using Python integers)."""
    if a == b:
        return 0
    if len(a) > len(b):
        a, b = b, a
    if not a:
        return len(b)
    # A subsequence gives an insertion-only path reaching the lower bound.
    if len(a) < len(b):
        remaining = iter(b)
        if all(c in remaining for c in a):
            return len(b) - len(a)
    eq = {}
    for j, x in enumerate(a):
        eq[x] = eq.get(x, 0) | (1 << j)
    size = len(a)
    top = 1 << (size - 1)
    mask = (1 << size) - 1
    up, down, cost = mask, 0, size
    for x in b:
        mv = eq.get(x, 0) | down
        diag = (((mv & up) + up) ^ up) | mv
        hp = down | ~(diag | up)
        hn = up & diag
        cost += bool(hp & top) - bool(hn & top)
        hp = (hp << 1) | 1
        up, down = ((hn << 1) | ~(hp | mv)) & mask, hp & mv
    return cost


def norm(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", s).strip())


def first_end(a, b, t):
    """Shortest prefix containing a match within t edits. Free unmatched prefix."""
    if not a:
        return None
    if not t:
        i = b.find(a)
        return i + len(a) if i >= 0 else None
    t = min(len(a) - 1, t)
    mask = (1 << len(a)) - 1
    last = 1 << (len(a) - 1)
    pos = {}
    for i, c in enumerate(a):
        pos[c] = pos.get(c, 0) | (1 << i)
    U, D, cost = mask, 0, len(a)
    for j, c in enumerate(b):
        v = pos.get(c, 0) | D
        d = (((v & U) + U) ^ U) | v
        neg = d & U
        plus = D | ~(d | U)
        cost += int(bool(plus & last)) - int(bool(neg & last))
        if cost <= t:
            return j + 1
        U, D = ((neg << 1) | ~((plus << 1) | v)) & mask, (plus << 1) & v
    return None


def eval_test(test, s, raw):
    k = test["type"]
    if k == "baseline":
        return None
    if not s or k == "table":
        return False
    if k == "math":
        return no_ws(test["math"]) in no_ws(raw)
    t = test.get("max_diffs", 0)
    if k == "order":
        pre = first_end(norm(test["before"]), s, t)
        if pre is None:
            return False
        return first_end(norm(test["after"]), s[pre:], t) is not None
    check(k in ("present", "absent"), k)
    term = norm(test["text"])
    if not test.get("case_sensitive", True):
        s, term = s.lower(), term.lower()
    first, last = test.get("first_n"), test.get("last_n")
    areas = ([s[:first]] if first else []) + ([s[-last:]] if last else [])
    found = any(first_end(term, a, t) is not None for a in areas or [s])
    return found if k == "present" else not found


def conditions(ref, pred, status, record):
    check(len(ref["pages"]) == 1, "Only single-page olm inputs")
    pages = pred["pages"] if status == "ok" else []
    check(
        len(pages) <= 1 and not any(p.get("tables") for p in pages),
        "Only plain-text olm predictions, no structural tables",
    )
    page = pages[0] if pages else {"text": ""}
    text = norm(page["text"])
    c = Counter(checks=0, hits=0, unsupported=0)
    for rule, result in zip(ref["pages"][0]["checks"], record["checks"], strict=True):
        ok = eval_test(rule, text, page.get("literal", page["text"]))
        check(rule["id"] == result["id"] and result["ok"] is ok, (rule["id"], ok, result))
        if ok is None:
            c["unsupported"] += 1
        else:
            c["checks"] += 1
            c["hits"] += int(ok)
            c["q_" + rule["type"]] += 1
            c["hit_" + rule["type"]] += int(ok)
    return c


long_distance = lru_cache(maxsize=48)(distance)


def sanity():
    import random

    rng = random.Random(101)
    for _ in range(800):
        a, b = (rng.choices("aab+中１２𝄞\n", k=rng.randrange(41)) for _ in range(2))
        row = list(range(len(b) + 1))
        for i, x in enumerate(a):
            prev, row = row, [i + 1]
            for j, y in enumerate(b):
                row.append(min(row[j] + 1, prev[j + 1] + 1, prev[j] + (x != y)))
        check(distance(tuple(a), tuple(b)) == row[-1], "Edit distance self-test failed")
        if a:
            t = min(rng.randrange(4), len(a) - 1)
            # Match a against a suffix ending at any character of b.
            prev = [0] * (len(b) + 1)
            for i, x in enumerate(a):
                nxt = [i + 1]
                for j, y in enumerate(b):
                    nxt.append(min(nxt[-1] + 1, prev[j + 1] + 1, prev[j] + (x != y)))
                prev = nxt
            found = next((j for j, cost in enumerate(prev) if cost <= t), None)
            check(first_end("".join(a), "".join(b), t) == found, "Substring search self-test failed")


def no_ws(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", text))


def nl(text):
    return re.sub(r"\r\n?", "\n", text)


def digits(text):
    return tuple(re.findall(r"[-+−]?\d+(?:[，,]\d{3})*(?:[．.]\d+)?[％%‰]?", text))


def structure(pages):
    cells = set()
    tables = set()
    for i, page in enumerate(pages):
        for j, table in enumerate(page.get("tables", [])):
            group = set()
            for c in table:
                s = unicodedata.normalize("NFC", c["text"])
                text = re.sub(r"\s+", " ", s.strip())
                cell = (i, j, c["r"], c["c"], c.get("rs", 1), c.get("cs", 1), text)
                cells.add(cell)
                group.add(cell)
            check(len(group) == len(table) and group, "Invalid or duplicate cell")
            tables.add((i, j, frozenset(group)))
    return {
        "cells": cells,
        "tables": tables,
        "shape": {x[:-1] for x in cells},
        "nonempty_cells": {x for x in cells if x[-1]},
        "numeric_cells": {x for x in cells if digits(x[-1])},
    }


def measure(ref, pred, status, policy="db-1.0"):
    ok = status == "ok"
    a = ref["pages"]
    b = pred["pages"] if ok else []
    located = pred.get("paginated", True) or len(a) == len(b) == 1
    exp = "\n".join(p["text"] for p in a)
    hyp = "\n".join(p["text"] for p in b)
    literal = "\n".join(p.get("literal", p["text"]) for p in b)
    d = Counter(full=1, texts=1, ref_pages=len(a))
    for key, x, y in [
        ("content", no_ws(exp), no_ws(hyp)),
        ("strict", nl(exp), nl(hyp)),
        ("literal", nl(exp), nl(literal)),
        ("numbers", digits(exp), digits(hyp)),
    ]:
        d[key + "_n"] = len(x)
        d[key + "_edits"] = (long_distance if len(x) > 3000 else distance)(x, y)
        if key == "numbers":
            d["numeric_docs"] = int(bool(x or y))
            d["numbers_exact"] = int(bool(x or y) and x == y)
        else:
            d[key + "_exact"] = int(x == y)
    d["page_ok"] = sum(no_ws(x["text"]) == no_ws(y["text"]) for x, y in zip(a, b)) if located else 0
    left, right = structure(a), structure(b)
    for key in left:
        if key != "shape":
            d[key], d["pred_" + key] = len(left[key]), len(right[key])
        d[key + "_ok"] = len(left[key] & right[key]) if located else 0
    letters = r"[A-Za-z]+"
    d["verified_full"] = int(
        ok
        and located
        and len(a) == len(b) == d["page_ok"]
        and re.findall(letters, exp) == re.findall(letters, hyp)
        and digits(exp) == digits(hyp)
        and left["tables"] == right["tables"]
    )
    if policy == "db-1.1":
        d["matched_full"] = d["verified_full"]
        d["unlocated_full"] = int(not located)
        x, y = [
            digits(re.sub(r"(?<=\d)[ \xa0]*([,，])[ \xa0]*(?=\d{3}\b|\d{3}[^\d])", r"\1", v))
            for v in [exp, hyp]
        ]
        d["grouped_n"] = len(x)
        d["grouped_edits"] = distance(x, y)
    d["verified_full"] = int(d["verified_full"] and all(not page.get("warnings") for page in b))
    d["verified_strict"] = int(
        d["verified_full"] and all(nl(x["text"]) == nl(y["text"]) for x, y in zip(a, b))
    )
    return d


def metrics(c):
    def ratio(a, b):
        return a / b if b else None

    if "unsupported" in c:
        return {
            "checks": ratio(c["hits"], c["checks"]),
            **{name: ratio(c["hit_" + name[2:]], n) for name, n in c.items() if name.startswith("q_")},
        }
    rates = dict(
        full=ratio(c["verified_full"], c["full"]),
        strict_full=ratio(c["verified_strict"], c["full"]),
        page=ratio(c["page_ok"], c["ref_pages"]),
        numeric_docs=ratio(c["numbers_exact"], c["numeric_docs"]),
    )
    for field in ("content", "literal", "numbers", "strict"):
        errors = ratio(c[field + "_edits"], c[field + "_n"])
        rates[field] = 1 - errors if errors is not None else None
        if field != "numbers":
            rates[field + "_exact"] = ratio(c[field + "_exact"], c["texts"])
    for name, group in (
        ("cell", "cells"),
        ("table", "tables"),
        ("shape", "shape"),
        ("nonempty_cell", "nonempty_cells"),
        ("numeric_cell", "numeric_cells"),
    ):
        span = group if group != "shape" else "cells"
        rates[name] = ratio(2 * c[group + "_ok"], c[span] + c["pred_" + span])
    if "matched_full" in c:
        rates.update(
            matched_full=ratio(c["matched_full"], c["full"]),
            unlocated_full=ratio(c["unlocated_full"], c["full"]),
            grouped=1 - c["grouped_edits"] / c["grouped_n"] if c["grouped_n"] else None,
        )
    return rates


def compare(loc, c, counts, values):
    for name, value in c.items():
        check(value == counts.get(name, 0), (loc, name, value, counts.get(name)))
    for name, value in metrics(c).items():
        check(name in values and value == values[name], (loc, name, value, values.get(name)))


def audit(root, run):
    check(re.fullmatch(r"[A-Za-z0-9_-]+", run), "Invalid run ID")
    folder = root / "runs" / run
    lock = read(folder / "digests.json")
    plan = read(folder / "plan.json", lock["plan.json"])
    check(plan["policy"] in ("db-1.0", "db-1.1") and plan["id"] == run, "Unsupported plan")
    report = read(folder / "report.json", lock["report.json"])
    rows = read(folder / "rows.json", lock["rows.json"])
    pack = plan["pack"]
    check(report["status"] == "completed" and len(plan["items"]) == len(rows), "Incomplete report")
    scope = "checks" if pack == "olm" else "full"
    check(all(r["scope"] == scope for r in rows), "Only full-text runs or plain-text olm runs supported")
    total, status = Counter(), Counter()
    export = folder / "results.csv"
    check(hashlib.sha256(export.read_bytes()).hexdigest() == lock["results.csv"], "CSV digest mismatch")
    with export.open(encoding="utf-8-sig", newline="") as stream:
        for item, row, line in zip(plan["items"], rows, csv.DictReader(stream), strict=True):
            uid = item["id"]
            context = (run, uid)
            check(uid == row["id"] == line["id"], context)
            check(
                row["sha256"] == item["sha256"] and row["truth_sha256"] == item["truth_sha256"], context
            )
            truth = read(root / "datasets" / pack / "truth" / (uid + ".json"), item["truth_sha256"])
            check(
                truth["id"] == uid
                and truth["input_sha256"] == item["sha256"]
                and truth["scope"] == scope,
                context,
            )
            f = folder / "items" / uid / row["attempt"]
            if row["status"] in {"ok", "empty"}:
                pred = read(f / "prediction.json", row["files"]["prediction.json"])
                nonempty = any(p["text"].strip() or p.get("tables") for p in pred["pages"])
                check(nonempty == (row["status"] == "ok"), context)
            else:
                check(row["status"] in {"failed", "timeout"}, context)
                pred = {}
            status[row["status"]] += 1
            if scope == "checks":
                details = read(f / "evaluation.json", row["files"]["evaluation.json"])
                counts = conditions(truth, pred, row["status"], details)
            else:
                counts = measure(truth, pred, row["status"], plan["policy"])
            compare(context, counts, row["counts"], row["rates"])
            check(line["status"] == row["status"], context)
            for k, v in counts.items():
                check(int(line.get("count_" + k, 0)) == v, (context, k))
            for k, v in metrics(counts).items():
                actual = line["rate_" + k]
                check((float(actual) if actual else None) == v, (context, k))
            total.update(counts)
    summary = report["summary"]
    check(status == summary["status"] and len(rows) == summary["files"], run)
    compare(run, total, summary["counts"], summary["rates"])
    return {
        "run": run,
        "pack": pack,
        "engine": plan["engine"]["id"],
        "files": len(rows),
        "status": dict(status),
        "rates": metrics(total),
        "reference_cells": total["cells"],
        "conditions": total["checks"],
        "hits": total["hits"],
        "unsupported": total["unsupported"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path.cwd())
    parser.add_argument(
        "--run", action="append", help="Run ID, repeatable. Full-text or plain-text olm runs."
    )
    args = parser.parse_args()
    sanity()
    root = args.root.resolve()
    todo = list(args.run or [])
    skipped = {}
    if not todo:
        for f in sorted(root.glob("reports/baselines/*/index.json")):
            spec = read(f)
            data = root / "datasets" / spec["pack"]
            if not data.is_dir():
                skipped[f.parent.name] = "pack not installed"
            elif spec["pack"] != "olm" and set(read(data / "seal.json")["scopes"]) != {"full"}:
                skipped[f.parent.name] = "not full text"
            else:
                todo.extend(r["id"] for r in spec["runs"])
    check(todo and len(set(todo)) == len(todo), "No runs or duplicate run IDs")
    out = []
    for idx, run in enumerate(todo, 1):
        print(f"[{idx}/{len(todo)}] {run}", file=sys.stderr, flush=True)
        out.append(audit(root, run))
    result = {
        "algorithm_tests": 800,
        "runs": len(out),
        "files": sum(r["files"] for r in out),
        "reference_cells": sum(r["reference_cells"] for r in out),
        "conditions": sum(r["conditions"] for r in out),
        "unsupported": sum(r["unsupported"] for r in out),
        "skipped": skipped,
        "results": out,
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
