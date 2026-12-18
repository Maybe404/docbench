"""Reproduce the field11 audit from verified local artifacts only."""

from collections import Counter

from lab import service
from lab.core import HOME, RUNS, dump, read, require, save, sha
from lab.forms import grade

from .forms_reference import build

BASE = HOME / "private"
DIR = BASE / "field11"
ENGINES = {
    "scantext_auto": "scantext 自动",
    "scantext_vl": "原生 PaddleOCR-VL",
    "mineru_cloud_vlm": "MinerU VLM",
    "mineru_cloud_pipeline": "MinerU Pipeline",
}


def verify(run, pack):
    plan = service.plan_for(run)
    require(plan["pack"] == pack and service.replay(run) == len(plan["items"]), "批次未完整回放")
    return plan["engine"]["id"]


def content(run):
    require(verify(run, "complex300") == "mineru_cloud_vlm", "合成批次错误")
    docs = []
    for row in read(RUNS / run / "rows.json"):
        uid = row["id"]
        d = service.diff_view(run, uid, 0, "content")
        a = d["reference"]
        ops = d["items"]
        edits = sum(max(len(x["expected"]), len(x["actual"])) for x in ops)
        require(
            edits == row["counts"]["content_edits"] and len(a) == row["counts"]["content_n"], "差异不完整"
        )
        for x in ops:
            left, r = x["ref"]
            x["before"] = a[max(0, left - 13) : left]
            x["after"] = a[r : r + 13]
        docs.append(dict(uid=uid, edits=edits, size=len(a), ops=ops))
    total = sum(x["size"] for x in docs)
    edits = sum(x["edits"] for x in docs)
    require((len(docs), total, edits) == (10, 8272, 95), "不是目标快照")
    return dict(run=run, docs=sorted(docs, key=lambda x: -x["edits"]), total=total, edits=edits)


def main(*, publish=True):
    ref = build()
    digest = sha(dump(ref))
    target = DIR / ("reference-" + digest + ".json")
    if target.exists():
        require(read(target) == ref, "答案已变化")
    else:
        save(target, ref)
    live = read(DIR / "live.json")
    (retry,) = read(DIR / "retry.json")
    require(verify(retry, "cnforms11") == "scantext_vl", "重试来源错误")
    results = []
    for run in live:
        engine = verify(run, "cnforms11")
        for item in ref["pages"]:
            uid = item["uid"]
            actual = run
            d = service.detail(run, uid)
            if engine == "scantext_vl" and uid == "health05" and d["record"]["status"] != "ok":
                actual = retry
                d = service.detail(actual, uid)
            require(
                d["sample"]["sha256"] == item["sha256"] and d["record"]["status"] == "ok",
                "缺少已绑定的成功结果",
            )
            prediction = d["prediction"]
            require(prediction["paginated"], "缺少分页证据")
            score = grade(item, prediction["pages"])
            results.append(
                dict(
                    engine=ENGINES[engine],
                    run=actual,
                    original=run,
                    uid=uid,
                    num=item["num"],
                    page=item["page"],
                    sha256=item["sha256"],
                    prediction_sha256=sha(dump(prediction)),
                    **score,
                )
            )
    require(len(results) == len({(r["engine"], r["page"]) for r in results}) == 44, "缺失或重复")
    # Join the frozen manual notes only after all four predictions are scored.
    manual = [x for x in read(BASE / "cases.json") if x["pack"] == "cnforms11"]
    require(len(manual) == 44, "目审数量变化")
    for r in results:
        (m,) = [
            x
            for x in manual
            if all(r[k] == x[k] for k in ("engine", "run", "uid", "num", "page", "sha256"))
        ]
        r.update(
            manual=m["level"],
            note=m["note"],
            file=m["file"],
            counts=Counter(x["status"] for x in r["tests"]),
        )
    synth = content(read(DIR / "rescore.json")[2])
    report = dict(
        reference=digest,
        version=ref["version"],
        manual_sha256=sha(dump(manual)),
        results=results,
        content=synth,
    )
    save(DIR / ("audit-" + sha(dump(report)) + ".json"), report)
    if publish:
        save(BASE / "forms-audit.json", report)
    print(digest, sha(dump(report)))
    for engine in ENGINES.values():
        rows = [r for r in results if r["engine"] == engine]
        print(
            engine,
            Counter(r["auto"] for r in rows),
            [(r["page"], r["manual"], r["auto"]) for r in rows if r["manual"] != r["auto"]],
        )
        print(sum((r["counts"] for r in rows), Counter()))
    return report


if __name__ == "__main__":
    main()
