"""Replay unmodified olmOCR-bench test classes on the 98 selected, locally saved Markdown outputs.

Run with the pinned olmocr checkout on PYTHONPATH. No candidate model is called.
Raw test outcomes and delivery-gated results are kept separately. This is a subset, not a leaderboard score.
"""

from __future__ import annotations

import argparse
import random
import subprocess
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lab.core import catalog, checked, dump, pair, read, require, save, sha

REVISION = "f7cfe4c22098b154c76b6ec950d1c0a464eecf8d"


def upstream():
    from olmocr.bench import tests

    path = Path(tests.__file__).resolve().parents[2]
    cmd = ["git", "-C", str(path), "-c", "core.fsmonitor=false"]
    require(
        subprocess.check_output(cmd + ["rev-parse", "HEAD"], text=True).strip() == REVISION,
        "上游版本变化",
    )
    require(
        not subprocess.check_output(
            cmd + ["status", "--porcelain", "--", "olmocr/bench", "olmocr/repeatdetect.py"]
        ),
        "上游源码有改动",
    )
    return tests


def paired(records, first, second):
    """Resample whole source pages. Never treat conditions on one page as independent draws."""
    pages = defaultdict(list)
    cases = Counter()
    for t in records:
        if t["kind"] == "baseline":
            continue
        a, b = (t["results"][name]["ok"] for name in (first, second))
        cases[("both" if a and b else "first" if a else "second" if b else "neither")] += 1
        pages[t["uid"]].append(int(a) - int(b))
    require(pages, "没有可配对的页面")
    arr = [(sum(v), len(v)) for v in pages.values()]
    rng = random.Random(20261218)
    samples = []
    for _ in range(10000):
        draw = rng.choices(arr, k=len(arr))
        samples.append(100 * sum(n for n, d in draw) / sum(d for n, d in draw))
    samples.sort()
    return dict(
        cases=dict(cases),
        wins=sum(n > 0 for n, d in arr),
        losses=sum(n < 0 for n, d in arr),
        ties=sum(n == 0 for n, d in arr),
        interval=[samples[249], samples[9749]],
    )


def replay(evidence, out, sensitivity=False):
    tests = upstream()
    seal, rows = catalog("pdf100")
    require(
        seal["sha256"] == "ca9811395b207d7f16f8eae405c9f92b015524c0fc44097b3ee070e2e5eea419",
        "选样发生变化",
    )
    sources = read(evidence)
    require(sources["seal"] == seal["sha256"], "结果未绑定当前选样")
    tasks = []
    for uid, r in rows.items():
        if r["scope"] != "checks":
            continue
        _, truth = pair(r)
        checks = truth["pages"][0]["checks"]
        qs = [{k: v for k, v in q.items() if k != "_row"} for q in checks]
        require(all(q["pdf"] == r["source"] and q["page"] == 1 for q in qs), "上游题目与原件不符")
        if not any(q["type"] == "baseline" for q in qs):
            qs.append(dict(id=r["source"] + "_baseline", pdf=r["source"], page=1, type="baseline"))
        candidates = {}
        for method, items in sources["methods"].items():
            it = items[uid]
            require(
                it["id"] == uid
                and it["sha256"] == r["sha256"]
                and it["truth_sha256"] == r["truth_sha256"]
                and len(it["pages"]) == 1,
                "输出与原件不符",
            )
            page = it["pages"][0]
            require(page["number"] == 1 and type(page["complete"]) is bool, "页面状态异常")
            candidates[method] = (page["markdown"], page["complete"])
        tasks.append((uid, qs, candidates))

    def evaluate(task):
        uid, qs, candidates = task
        results = []
        changed = []
        for q in qs:
            test = tests.load_single_test(q)
            ref_error = getattr(getattr(test, "reference_render", None), "error", None)
            record = dict(uid=uid, id=test.id, kind=test.type, ref_error=ref_error, results={})
            for name, (md, complete) in candidates.items():
                ok, reason = test.run(md)
                record["results"][name] = dict(
                    raw=bool(ok),
                    complete=complete,
                    ok=bool(ok and complete and md.strip()),
                    reason=reason,
                )
                if sensitivity and test.type == "table" and complete:
                    alternative = md.replace(r"\(\pm\)", "±")
                    amended, _ = test.run(alternative)
                    if bool(amended) != bool(ok):
                        changed.append((name, uid, test.id, bool(ok), bool(amended)))
            results.append(record)
        print(uid, len(qs), flush=True)
        return results, changed

    with ThreadPoolExecutor(max_workers=4) as pool:
        groups = list(pool.map(evaluate, tasks))
    output = [r for group, _ in groups for r in group]
    require(
        len(tasks) == 98 and len(output) == 595 and len({x["id"] for x in output}) == 595, "判题数量不符"
    )
    info = dict(revision=REVISION, source=sha(dump(sources)), tests=output)
    if out.exists():
        checked(out, sha(dump(info)))
    else:
        save(out, info)
    print(
        "tests",
        Counter(t["kind"] for t in output),
        "render errors",
        sum(bool(t["ref_error"]) for t in output),
    )
    for method in sources["methods"]:
        print(method, Counter(t["kind"] for t in output if t["results"][method]["ok"]))
    if sensitivity:
        print(
            "± representation only",
            Counter((m, u, a, b) for _, changes in groups for m, u, _, a, b in changes),
        )
        if "qwen_olm" in sources["methods"]:
            print("Paddle vs Qwen (upstream prompt)", paired(output, "pp18", "qwen_olm"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--sensitivity", action="store_true", help="separate diagnostics, no score changes"
    )
    replay(**vars(parser.parse_args()))
