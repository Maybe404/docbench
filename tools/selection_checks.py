"""Retrospective agreement experiment. Keep predictions separate from reference-based evaluation."""

from collections import Counter

from lab.core import require
from lab.crosscheck import FIELDS, slots

PRIMARY = "vlm"
V5 = "PP-OCRv5_mobile"
V6 = "PP-OCRv6_medium"
RULES = {
    "v6": (V6,),
    "v5_v6": (V5, V6),
    "qwen_v6": ("qwen", V6),
    "notify": ("qwen", V6),
}


def propose(texts):
    """Only needs page transcripts, without answers or the list of errors and controls."""
    choices = {}
    for (uid, n), pages in texts.items():
        values = {k: slots(s) for k, s in pages.items()}
        for kind, sequence in values[PRIMARY].items():
            for j, v in enumerate(sequence):
                candidates = {
                    k: row[kind][j] if len(row[kind]) == len(sequence) else None
                    for k, row in values.items()
                }
                result = {}
                for rule, voters in RULES.items():
                    observed = {candidates[k] for k in voters}
                    if observed == {v}:
                        result[rule] = ("保留", v)
                    elif rule == "notify" or None in observed or len(observed) > 1:
                        result[rule] = ("复核", v)
                    else:
                        result[rule] = ("替换", next(iter(observed)))
                choices[uid, n, kind + "/" + str(j)] = (candidates, result)
    return choices


def evaluate(study):
    engines = study["engines"]
    texts = {
        (u, n): {k: engines[k]["docs"][u]["pages"][n - 1]["text"] for k in (PRIMARY, V5, V6, "qwen")}
        for u, d in engines[PRIMARY]["docs"].items()
        for n in range(1, len(d["pages"]) + 1)
    }
    choices = propose(texts)
    labels = {(x["uid"], x["num"], x["key"]): x for x in study["cases"] if x["kind"] in FIELDS}
    require(set(labels) == set(choices) and len(labels) == 95, "预测提取与复核清单不对应")
    rows = []
    for k, (cand, decisions) in choices.items():
        x = labels[k]
        correct = cand[PRIMARY] == x["gold"]
        require(
            cand[PRIMARY] == x["previous"] and correct == (x["group"] == "正确对照"),
            "主输出或对照标签变化",
        )
        for rule, (action, new) in decisions.items():
            rows.append(
                dict(
                    case=x["id"], rule=rule, action=action, baseline_ok=correct, after_ok=new == x["gold"]
                )
            )
    return sorted(rows, key=lambda x: (x["case"], x["rule"]))


def analyze(rows):
    stats = {}
    for rule in RULES:
        subset = [r for r in rows if r["rule"] == rule]
        c = Counter(r["action"] for r in subset)
        require(len(subset) == 95 and sum(r["baseline_ok"] for r in subset) == 76, "字段分母不一致")
        stats[rule] = dict(
            keep=c["保留"],
            review=c["复核"],
            replace=c["替换"],
            fixed=sum(not r["baseline_ok"] and r["after_ok"] for r in subset),
            spoiled=sum(r["baseline_ok"] and not r["after_ok"] for r in subset),
            escalated_error=sum(not r["baseline_ok"] and r["action"] == "复核" for r in subset),
            escalated_good=sum(r["baseline_ok"] and r["action"] == "复核" for r in subset),
        )
    return stats


PAIRS = ((V5, V6), (V6, "apple"), ("mupdf_flow", "pdfium"), (V6, "mupdf_flow"))


def joint_counts(ref, a, b):
    """Score separately located, same-cardinality slots. Preserve all unmatched and surplus counts."""
    expected, left, right = map(slots, (ref, a, b))
    c = Counter(
        total=0,
        paired=0,
        agree=0,
        same_wrong=0,
        agree_correct=0,
        unpaired=0,
        differ=0,
        extra_agreed=0,
        extra_left=0,
        extra_right=0,
    )
    for k, gold in expected.items():
        n = len(gold)
        x, y = left[k], right[k]
        c["total"] += n
        c["extra_left"] += max(len(x) - n, 0)
        c["extra_right"] += max(len(y) - n, 0)
        if len(x) != n or len(y) != n:
            c["unpaired"] += n
            if len(x) == len(y) > n and x == y:
                c["extra_agreed"] += len(x) - n
            continue
        c["paired"] += n
        for target, first, second in zip(gold, x, y, strict=True):
            if first != second:
                c["differ"] += 1
            else:
                c["agree"] += 1
                c["agree_correct" if first == target else "same_wrong"] += 1
    return c


def disjoint_pairs(folder):
    """Use only the other 86 labeled PDFs. No calls, implicit imputation or synthetic votes."""
    from lab import service
    from lab.core import catalog, pair, read
    from lab.jobs import plan_for

    from .selection_study import BASE, WORK, local_ocr

    core = plan_for(BASE[0])["items"]
    samples = [x for x in catalog("complex300")[1].values() if x["scope"] == "full" and x not in core]
    require(
        len(samples) == 86 and not {x["group"] for x in samples}.intersection(x["group"] for x in core),
        "全文补查存在同源泄漏",
    )
    names = sorted({k for ab in PAIRS for k in ab})
    index = {k: {r["id"]: r for r in read(folder / (k + ".json"))["rows"]} for k in names}
    totals = {(a, b): Counter() for a, b in PAIRS}
    for i in samples:
        uid = i["id"]
        _raw, ref = pair(i)
        pages = {}
        for k in names:
            if k in ("mupdf_flow", "pdfium"):
                run = read(WORK / (k + ".json"))["extension"]
                row, path = service.record_for(run, uid)
                require(row["sha256"] == i["sha256"], "输入不符")
                pred = service.prediction(path, row)[0]
                digest = row["files"]["prediction.json"]
            else:
                pred, _, digest = local_ocr(k, i)
            require(
                digest == index[k][uid]["digest"] and len(pred["pages"]) == i["pages"], "补查证据变化"
            )
            pages[k] = [p["text"] for p in pred["pages"]]
        for (a, b), counts in totals.items():
            doc = Counter()
            for p, x, y in zip(ref["pages"], pages[a], pages[b], strict=True):
                doc.update(joint_counts(p["text"], x, y))
            counts.update(doc)
            counts.update(
                files=1,
                with_slots=int(doc["total"] > 0),
                with_agreement=int(doc["agree"] > 0),
                with_same_error=int(doc["same_wrong"] > 0),
            )
    results = []
    for (a, b), c in totals.items():
        require(
            c["total"] == c["unpaired"] + c["paired"]
            and c["paired"] == c["differ"] + c["agree"]
            and c["agree"] == c["same_wrong"] + c["agree_correct"],
            "联合计数不符",
        )
        results.append(dict(left=a, right=b, **c))
    return results


def paired_delta(left, right, metric, rounds=10000, seed=42):
    """Reuse the existing paired bootstrap for this descriptive sample, with one row per source."""
    from .paired import bootstrap, ratio_pair

    def grouped(rows):
        result = {}
        for row in rows:
            g = row["group"]
            require(g not in result, "本轮配对要求每个来源组恰好一个文件")
            result[g] = (row["id"], *ratio_pair(row["counts"], metric))
        return result

    a, b = grouped(left), grouped(right)
    require(a and a.keys() == b.keys() and all(a[g][0] == b[g][0] for g in a), "配对文件不一致")
    samples = [(*a[g][1:], *b[g][1:]) for g in sorted(a)]
    x, n, y, m = map(sum, zip(*samples, strict=True))
    require(n and m, "缺少配对分母")
    interval, valid = bootstrap(samples, rounds, seed)
    require(interval and valid == rounds, "重采样含空分母")
    return dict(
        groups=len(a),
        metric=metric,
        left_value=x / n,
        right_value=y / m,
        delta=x / n - y / m,
        low=interval[0],
        high=interval[1],
        draws=valid,
        seed=seed,
    )


def sensitivity(study, ext=None):
    from lab.core import read

    def main(k):
        return [
            dict(id=i["id"], group=i["group"], counts=study["engines"][k]["docs"][i["id"]]["counts"])
            for i in study["items"]
            if i["scope"] == "full"
        ]

    for a, b in [
        ("qwen", "magpie_qwen38_flash_next"),
        ("qwen", "magpie_qwen38_27b"),
        ("qwen", "magpie_deepseek_v41_flash"),
        ("vlm", "auto"),
        ("native", "auto"),
        ("upgrade", "auto"),
        ("wps_docx", "wps_json"),
    ]:
        for metric in ("content", "numbers" if b == "wps_json" else "cell"):
            yield dict(cohort="main", left=a, right=b, **paired_delta(main(a), main(b), metric))
    if ext is None:
        return

    def local(k, scope):
        return [r for r in read(ext / (k + ".json"))["rows"] if not r["shared"] and r["scope"] == scope]

    for a, b in [(V6, V5), ("apple", V6)]:
        for metric in ("content", "numbers"):
            yield dict(
                cohort="disjoint_86",
                left=a,
                right=b,
                **paired_delta(local(a, "full"), local(b, "full"), metric),
            )
    for metric in ("cell", "shape"):
        yield dict(
            cohort="tables_64",
            left="apple_3x",
            right="apple",
            **paired_delta(local("apple_3x", "tables"), local("apple", "tables"), metric),
        )
