"""Freeze anonymous decisions before opening the local answer key."""

import base64
import json
import re
from collections import Counter

from lab.core import HOME, catalog, checked, dump, pair, read, require, save, sha
from lab.crosscheck import compact, slots

from .blind_crops import ROOT


def decision(response, options):
    try:
        c = response["choices"][0]
        if c["finish_reason"] != "stop" or c["message"].get("refusal"):
            raise ValueError()
        raw = c["message"]["content"].strip()
        result = json.loads(re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", raw))
        choice, value, evidence = (result[k] for k in ("choice", "value", "evidence"))
        if not all(isinstance(x, str) for x in (choice, value, evidence)):
            raise ValueError()
        if choice == "UNSURE":
            return dict(choice=choice, value="", evidence=evidence)
        if choice not in options and choice != "NEW" or not compact(value):
            raise ValueError()
        if choice in options and compact(value) != compact(options[choice]):
            return dict(choice="冲突", value="", evidence=f"{choice} / {value} · {evidence}")
        return dict(choice=choice, value=value, evidence=evidence)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return dict(choice="无效", value="", evidence="无有效判断")


def freeze():
    qs = read(ROOT / "requests.json")
    require(len(qs) == 103, "scope")
    decisions = []
    for i, q in enumerate(qs):
        path = ROOT / "votes" / f"{i}.json"
        r = read(path)
        require(r["question"] == sha(dump(q)), "wrong binding")
        checked(ROOT / (q["image"] + ".png"), q["image"])
        decisions.append(dict(raw=sha(path.read_bytes()), **decision(r.get("response"), q["options"])))
    data = dump(
        dict(
            requests=sha((ROOT / "requests.json").read_bytes()),
            mapping=sha((ROOT / "mapping.json").read_bytes()),
            decisions=decisions,
        )
    )
    path = ROOT / "frozen.json"
    if not path.exists():
        with path.open("xb") as f:
            f.write(data)
    require(path.read_bytes() == data, "frozen votes changed")
    print(sha(data), Counter(x["choice"] for x in decisions))
    return decisions


def score():
    decisions = freeze()
    from .forms_reference import facts

    rows = []
    cases = read(HOME / "private/judge-report.json")["cases"]
    for i, (q, m, v) in enumerate(
        zip(read(ROOT / "requests.json"), read(ROOT / "mapping.json"), decisions, strict=True)
    ):
        uid, n, k = m["uid"], m["num"], m["kind"]
        actual = m["values"][0]
        require(set(q["options"].values()) == set(filter(None, m["values"])), "candidate mismatch")
        page = n
        if uid.startswith(("health", "labor")):
            page = catalog("cnforms11")[1][uid]["source_pages"][n - 1]
        if k == "page":
            gold = str(n)
        elif k == "options":
            gold = "".join(facts(15)["guidance"])
        elif k == "blank":
            gold = str(len(facts(8)["periods"]))
        elif k == "tail":
            gold = "以上两部分应同时留存。"
        else:
            truth = pair(catalog("complex300")[1][uid])[1]
            gold = slots(truth["pages"][n - 1]["text"])[k][int(m["key"].split("/")[1])]
        group = "正确对照"
        old = None
        if actual != gold:
            for j, c in enumerate(cases):
                if (uid, n) == (c["uid"], c["num"]) and (
                    c["kind"]
                    == dict(page="跨页归属", options="整行遗漏", blank="空白行丢失", tail="整行遗漏").get(
                        k
                    )
                    or (c["original"], c["expected"]) == (actual, gold)
                ):
                    old = cases.pop(j)
                    break
            require(old is not None, f"unmatched {m} {gold}")
            group = "规则已修" if old["fixed"] else "剩余18"
        status = (
            "待复核"
            if not v["value"]
            else "正确"
            if compact(v["value"]) == compact(gold)
            else "误改"
            if not old
            else "仍错"
        )
        rows.append(
            dict(
                **q,
                **m,
                **v,
                id=i + 1,
                page=page,
                gold=gold,
                group=group,
                status=status,
                previous=old["original"] if old else actual,
                prior=old["qok"] if old else None,
            )
        )
    require(
        not cases and Counter(x["group"] for x in rows) == {"正确对照": 76, "规则已修": 9, "剩余18": 18},
        "cohort changed",
    )
    print(Counter((x["group"], x["status"], len(x["options"]) > 1) for x in rows))
    for x in rows:
        if x["status"] != "正确" or x["group"] == "剩余18":
            print(x["id"], x["kind"], x["gold"], x["choice"], x["value"], x["prior"])
    images = {
        r["image"]: base64.b64encode(checked(ROOT / (r["image"] + ".png"), r["image"])).decode()
        for r in rows
    }
    from .blind_paddle import paddle

    report = dict(rows=rows, images=images, paddle=paddle())
    save(ROOT / "report.json", report)
    static = HOME / "lab/static"
    js = (static / "workbench.js").read_text().split("// Anonymous review")[-1]
    css = (static / "workbench.css").read_text().split("/* Anonymous review */")[-1]
    payload = json.dumps(report, ensure_ascii=False).replace("<", r"\u003c")
    html = (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DocBench · 103 项匿名复核</title><style>body{background:#fafbfe;margin:20px}'
        + css
        + "</style><main></main><script>"
        + js
        + ';paintBlind(document.querySelector("main"),'
        + payload
        + ")</script></html>"
    )
    (ROOT / "review.html").write_text(html)


if __name__ == "__main__":
    score()
