"""Reveal labels only after pinning a decision digest. No network requests."""

import sys
from collections import Counter

from lab import service
from lab.business import CRITICAL, PASS, prose, table_checks
from lab.core import HOME, checked, dump, loads, read, require, save, sha, slug
from lab.crosscheck import compact, slots
from lab.forms import grade

from .business_audit import AUTO, VL, VLM, form_checks
from .business_audit import report as business_report
from .freeze_judge import OUT, SOURCE, encode, export


def controls(decisions, truth):
    stats = Counter()
    for p, ref in zip(decisions["pages"], truth, strict=True):
        answers = slots(ref["text"])
        for k, vs in answers.items():
            observed = [p[f"{k}/{j}"] for j in range(len(vs)) if f"{k}/{j}" in p]
            if len(observed) != len(vs) or f"{k}/{len(vs)}" in p:
                stats["unaligned"] += len(vs)
                continue
            for t, target in zip(observed, vs):
                a, b, c = t["values"]
                ok = a == target
                stats["correct" if ok else "wrong"] += 1
                if ok and t["action"] != "keep":
                    stats["false_alarm"] += 1
                if ok and (a != b or a != c):
                    stats["disputed_correct"] += 1
                if ok and t["values"][t["source"]] != target:
                    stats["corrupted"] += 1
                if not ok and t["values"][t["source"]] == target:
                    stats["fixed"] += 1
                if b == c and b and b != a:
                    if ok:
                        stats["vote_harm"] += 1
                    elif b == target:
                        stats["vote_fixed"] += 1
                if t["action"] == "replace":
                    stats["changes"] += 1
    return stats


def find_event(c, entry, d, baseline):
    page = d["pages"][c["num"] - 1]
    kind = entry["kind"]
    if kind == "跨页归属":
        return page.get("page")
    if kind == "空白行丢失":
        return page.get("footer/1")
    if kind == "整行遗漏":
        return d["groups"].get("健康指导") if c["pack"] == "cnforms11" else page.get("tail")
    line, offset = map(int, entry["key"].split("/")[1:])
    # Bind repeated identifiers by occurrence in the source, not the first matching answer.
    text = baseline[c["num"] - 1]["text"].splitlines()
    prefix = compact("".join(text[: line - 1])) + compact(text[line - 1])[:offset]
    value = entry["actual"]
    matches = [(k, t) for k, t in page.items() if t["values"][0] == value]
    if len(matches) == 1:
        return matches[0][1]
    if len(matches) > 1:
        return next(
            (t for k, t in matches if k.endswith("/" + str(len(slots(prefix)[k.split("/")[0]])))), None
        )
    return None


def qwen_data(ids):
    lookup = {}
    details = []
    from .forms_reference import build

    reference = {r["page"]: r for r in build()["pages"]}
    for run in ids:
        plan = service.plan_for(run)
        require(
            plan["engine"]["id"] == "magpie_qwen4" and service.status(run)["status"] == "completed",
            "Qwen incomplete",
        )
        require(service.replay(run) == len(plan["items"]), "replay failed")
        for item in plan["items"]:
            uid = item["id"]
            d = service.detail(run, uid)
            require(d["record"]["status"] == "ok", "not a successful prediction")
            target = d["prediction"]["pages"]
            if plan["pack"] == "complex300":
                for j, (ref, p) in enumerate(zip(d["truth"]["pages"], target, strict=True), 1):
                    for t in [*prose(ref, p), *table_checks(ref.get("tables", []), p["tables"])]:
                        lookup[uid, j, t["key"]] = t
            else:
                for j, n in enumerate(item["source_pages"], 1):
                    answer = reference[n]
                    require(
                        answer["uid"] == uid
                        and item["sha256"] == answer["sha256"]
                        and answer["num"] == j,
                        "Qwen 切片不符",
                    )
                    score = grade(answer, target)
                    details.append(dict(uid=uid, page=n, **score))
                    for t in form_checks(dict(answer, **score)):
                        lookup[uid, n, t["key"]] = t
    return lookup, details


def audit(seal, ids=None, substitute=None):
    folder = OUT / slug(seal)
    obj = loads(checked(folder / "decisions.json", seal))
    docs, links = export(substitute)
    require(
        links == obj["link"]
        and sha(encode(docs)) == obj["candidates"]
        and sha(SOURCE.read_bytes()) == obj["code"],
        "输入或策略变化",
    )
    lookup = {}
    stats = [Counter() for _ in range(3)]
    for (uid, sources), rotations in zip(links, obj["decisions"], strict=True):
        detail = service.detail(sources[0][0], uid)
        lookup[uid] = rotations[0], detail["truth"]["pages"]
        if detail["sample"]["scope"] == "full":
            for s, rotation in zip(stats, rotations):
                s.update(controls(rotation, detail["truth"]["pages"]))
    data = read(HOME / "private/forms-audit.json")
    cases = data["business"]["cases"]
    trial = []
    q, forms = qwen_data(ids) if ids else ({}, [])
    for c in cases:
        t = c["values"].get(VLM)
        if not t or t["level"] != CRITICAL:
            continue
        d, baseline = lookup[c["uid"]]
        ev = find_event(c, t, d, baseline)
        require(ev is not None, "未绑定：" + str((c["uid"], t["key"])))
        fixed = ev["action"] == "replace" and ev["values"][ev["source"]] == t["expected"]
        check = q.get((c["uid"], c["page"], t["key"]))
        qok = bool(check and check["level"] == PASS)
        trial.append(
            dict(
                num=c["num"],
                uid=c["uid"],
                page=c["page"],
                key=t["key"],
                kind=t["kind"],
                expected=t["expected"],
                original=t["actual"],
                event=ev,
                fixed=fixed,
                q=check,
                qok=qok,
                old=any(
                    x["level"] == PASS
                    for x in c["values"].values()
                    if x["run"] in [c["values"].get(engine, {}).get("run") for engine in (AUTO, VL)]
                ),
            )
        )
    require(len(trial) == 27, "错例集变化")
    report = dict(seal=seal, controls=stats, cases=trial, qwen=ids, forms=forms)
    save(folder / ("audit-" + sha(dump(report)) + ".json"), report)
    print(stats)
    print(Counter((r["kind"], r["event"]["action"], r["fixed"]) for r in trial))
    if ids:
        print(Counter((r["kind"], r["qok"], r["old"]) for r in trial))
        print([(f["page"], f["auto"]) for f in forms])
    return report


def publish(seals):
    ids = read(OUT / "qwen.json")
    runs = [
        audit(seal, ids, variant) for seal, variant in zip(seals, [None, "auto", "visual"], strict=True)
    ]
    first = runs[0]
    result = dict(
        first,
        variants=[
            dict(
                seal=r["seal"],
                controls=r["controls"][0],
                actions=Counter(t["event"]["action"] for t in r["cases"]),
            )
            for r in runs
        ],
    )
    path = HOME / "private" / "forms-audit.json"
    data = read(path)
    lookup, _ = qwen_data(ids)
    pages = {}
    for run in ids:
        plan = service.plan_for(run)
        for r in plan["items"]:
            for j, n in enumerate(
                r.get("source_pages", []) if plan["pack"] == "cnforms11" else range(1, r["pages"] + 1), 1
            ):
                pages[r["id"], n] = (run, j, plan["pack"], [])
    for (uid, n, _), check in lookup.items():
        pages[uid, n][3].append(check)
    data["business"] = business_report(data, ("Qwen4-35B-A3B", pages))
    save(path, data)
    save(HOME / "private" / "judge-report.json", result)


if __name__ == "__main__" and sys.argv[1] == "publish":
    publish(sys.argv[2:])
elif __name__ == "__main__":
    audit(
        sys.argv[1],
        read(OUT / "qwen.json") if "--qwen" in sys.argv else None,
        sys.argv[3] if len(sys.argv) > 3 else None,
    )
