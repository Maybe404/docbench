"""Compare matching runs. Resample whole source groups, keeping each A/B pair together."""

import argparse
import csv
import io
import json
from collections import Counter
from math import ceil, isclose
from pathlib import Path
from random import Random

from lab.core import atomic, require, save
from lab.jobs import plan_for
from lab.service import compare, replay, results

RATIOS = {
    "full": ("verified_full", "full"),
    "strict_full": ("verified_strict", "full"),
    "page": ("page_ok", "ref_pages"),
    "checks": ("hits", "checks"),
    "numeric_docs": ("numbers_exact", "numeric_docs"),
    "strict_exact": ("strict_exact", "texts"),
    "content_exact": ("content_exact", "texts"),
}
TEXT = ("content", "strict", "literal", "numbers")
F1 = {
    "cell": ("cells_ok", "cells"),
    "shape": ("shape_ok", "cells"),
    "table": ("tables_ok", "tables"),
    "nonempty_cell": ("nonempty_cells_ok", "nonempty_cells"),
    "numeric_cell": ("numeric_cells_ok", "numeric_cells"),
}
METRICS = sorted([*RATIOS, *TEXT, *F1])


def ratio_pair(counts, metric):
    c = Counter(counts)
    if metric in TEXT:
        n = c[metric + "_n"]
        return n - c[metric + "_edits"], n
    if metric in F1:
        yes, n = F1[metric]
        return 2 * c[yes], c[n] + c["pred_" + n]
    yes, n = RATIOS[metric]
    return c[yes], c[n]


def bootstrap(groups, rounds, seed):
    # Numerators and denominators must be resampled together, not averages of percentages.
    require(100 <= rounds <= 50000 and len(groups) * rounds <= 100_000_000, "重采样超出范围或轮数太少")
    rng = Random(seed)
    sims = []
    if len(groups) > 1:
        for i in range(rounds):
            a = b = c = d = 0
            for _ in range(len(groups)):
                x, y, u, v = groups[rng.randrange(len(groups))]
                a += x
                b += y
                c += u
                d += v
            if b and d:
                sims.append(a / b - c / d)
    sims.sort()
    if len(sims) < rounds * 0.95:
        return None, len(sims)
    return [sims[ceil(len(sims) * q) - 1] for q in (0.025, 0.975)], len(sims)


def analyze(left, right, metric, rounds=2000, seed=42, track="", tag="", split=""):
    data = compare(left, right)
    require(metric in METRICS, "未知指标")
    for run in (left, right):
        replay(run)
    a, b = results(left), results(right)
    require(list(a) == list(b), "两次样本键或顺序不一致")
    groups = {}
    individual = []
    for k, ra in a.items():
        rb = b[k]
        if (
            (track and ra["track"] != track)
            or (tag and tag not in ra["tags"])
            or (split and ra["split"] != split)
        ):
            continue
        require(
            ra["group"] == rb["group"]
            and ra["truth_sha256"] == rb["truth_sha256"]
            and ra["sha256"] == rb["sha256"],
            "样本错配",
        )
        aa, na = ratio_pair(ra["counts"], metric)
        bb, nb = ratio_pair(rb["counts"], metric)
        if not any((aa, na, bb, nb)):
            continue
        ga = groups.setdefault(ra["group"], [0, 0, 0, 0])
        ga[0] += aa
        ga[1] += na
        ga[2] += bb
        ga[3] += nb
        va, vb = ra["rates"].get(metric), rb["rates"].get(metric)
        delta = va - vb if va is not None and vb is not None else None
        individual.append(
            dict(
                id=k,
                track=ra["track"],
                group=ra["group"],
                status_a=ra["status"],
                status_b=rb["status"],
                a=va,
                b=vb,
                a_minus_b=delta,
                num_a=aa,
                den_a=na,
                num_b=bb,
                den_b=nb,
            )
        )
    require(groups, "该筛选条件下没有这个指标")
    samples = list(groups.values())
    aa, na, bb, nb = map(sum, zip(*samples))
    require(na and nb, "至少一批没有分母")
    left_score, right_score = aa / na, bb / nb
    if not (track or tag or split):
        require(
            all(
                isclose(x, data[name]["summary"]["rates"][metric], abs_tol=1e-12)
                for name, x in [("a", left_score), ("b", right_score)]
            ),
            "复算与报告不一致",
        )
    ci, n = bootstrap(samples, rounds, seed)
    individual.sort(
        key=lambda item: (item["a_minus_b"] is None, -abs(item["a_minus_b"] or 0), item["id"])
    )
    summary = dict(
        metric=metric,
        a=left,
        b=right,
        engine_a=plan_for(left)["engine"]["id"],
        engine_b=plan_for(right)["engine"]["id"],
        score_a=left_score,
        score_b=right_score,
        a_minus_b=left_score - right_score,
        bootstrap_95=ci,
        valid_draws=n,
        groups=len(samples),
        included=len(individual),
        selected=len(a),
        filters=dict(track=track, tag=tag, split=split),
        seed=seed,
        rounds=rounds,
        selection=data["a"]["selection"],
        note="A 减 B，按来源组配对重采样的百分位区间。每组所有变体一同抽取。仅供样本内敏感性分析，不能证明业务正确率。分母不足时不展示区间。",
    )
    return summary, individual


def main():
    p = argparse.ArgumentParser()
    p.add_argument("left")
    p.add_argument("right")
    p.add_argument("--metric", choices=METRICS, default="content")
    p.add_argument("--rounds", type=int, default=2000)
    p.add_argument("--seed", type=int, default=42)
    for k in ("track", "tag", "split"):
        p.add_argument("--" + k, default="")
    p.add_argument("--out", type=Path)
    kw = vars(p.parse_args())
    out = kw.pop("out")
    summary, rows = analyze(**kw)
    if out:
        out.mkdir(parents=True, exist_ok=False)
        save(out / "paired.json", summary)
        buf = io.StringIO(newline="")
        w = csv.DictWriter(buf, fieldnames=list(rows[0]))
        w.writeheader()
        for item in rows:
            w.writerow(
                {
                    k: "'" + v
                    if isinstance(v, str) and v.lstrip().startswith(("+", "-", "=", "@"))
                    else v
                    for k, v in item.items()
                }
            )
        atomic(out / "paired.csv", buf.getvalue().encode("utf-8-sig"))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
