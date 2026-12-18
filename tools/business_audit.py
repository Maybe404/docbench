"""Join offline checks by original evidence, never by similarity across documents."""

import json
from collections import Counter, defaultdict

from lab import service
from lab.business import CRITICAL, PASS, REVIEW, UNKNOWN, prose, table_checks
from lab.core import dump, read, require, save, sha

from .forms_audit import BASE, DIR, ENGINES, verify
from .forms_audit import main as forms_main

VLM = "MinerU VLM"
AUTO = "scantext 自动"
VL = "原生 PaddleOCR-VL"
ORDER = [VLM, AUTO, VL, "MinerU Pipeline"]


def form_checks(r):
    groups = defaultdict(list)
    for t in r["tests"]:
        kind = t["kind"]
        if kind in ("可填", "禁填") and t["status"] == "缺证":
            kind = "底色证据"
        if kind == "空白" and t["status"] == "缺证":
            kind = "空格缺证"
        groups[kind].append(t)
    for kind, tests in groups.items():
        if kind in ("页归属", "底色证据", "空格缺证", "指导选项"):
            parts = [(kind, tests)]
        else:
            parts = [(kind + "/" + t["label"], [t]) for t in tests]
        for key, items in parts:
            bad = [t for t in items if t["status"] != "通过"]
            level = PASS
            if bad:
                level = (
                    UNKNOWN
                    if all(t["status"] == "缺证" for t in bad)
                    else REVIEW
                    if kind in ("续表标识", "图题", "重复异常", "表头起点")
                    else CRITICAL
                )
            label = items[0]["label"]
            category = {
                "空白结构": "空白行丢失",
                "页归属": "跨页归属",
                "指导选项": "整行遗漏",
                "合并": "合并单元格",
                "分值归属": "数字",
                "序号与空白": "数字与空白",
                "定位": "结构行缺失",
                "分表": "表头归属",
                "列数": "表头归属",
                "空白": "空白与占位",
            }.get(kind, kind)

            def fmt(value):
                if isinstance(value, str):
                    return value or "空白"
                return json.dumps(value, ensure_ascii=False)

            want = fmt(items[0]["expected"])
            got = fmt(items[0]["actual"])
            if kind == "页归属":
                label = "原件页码与结构行"

                def pretty(x):
                    if isinstance(x, list):
                        return "、".join(pretty(i) for i in x)
                    return str(r["page"] - r["num"] + x)

                want = "第 " + str(r["page"]) + " 页 · " + items[0]["label"]
                got = (
                    "；".join(
                        dict.fromkeys(
                            "第 " + pretty(t["actual"]) + " 页"
                            for t in (bad or items)
                            if isinstance(t["actual"], int)
                        )
                    )
                    or "请核对跨页衔接"
                )
                if bad:
                    got += " · " + str(len(bad)) + " 项偏移"
                elif any(t["kind"] == "定位" and t["status"] == "错误" for t in r["tests"]):
                    level = UNKNOWN
                    got += " · 部分结构未定位"
            if kind == "指导选项":
                label = "健康指导 · 左栏"
                want = "；".join(t["label"] for t in items[:-1])
                got = "；".join(t["label"] for t in items[:-1] if t["actual"]) or "未找到"
                if any(
                    t["kind"] == "页归属" and t["label"] == "健康指导" and t["status"] == "错页"
                    for t in r["tests"]
                ):
                    got += "（错页）"
                if items[-1]["actual"] is False:
                    got += " · 右栏缺失"
            if kind in ("底色证据", "空格缺证"):
                want = "保留各格底色" if kind == "底色证据" else "空格可独立定位"
                got = f"{len(items)} 项缺少证据"
                label = "可填与禁填" if kind == "底色证据" else "空白格"
            if kind == "续表标识":
                want = "续表"
                got = want if items[0]["actual"] else "未找到续表标识"
            if kind in ("流程关系", "曲线绑定") and level == UNKNOWN:
                got = "只有图像或图题，无可验证的关系"
            yield dict(
                key=key, kind=category, level=level, label=label, expected=want, actual=got, context=kind
            )


def band(uid, page, t):
    # Fractions of the source image. Highlight a region only for known layouts.
    line = t.get("where")
    if uid == "office-014-weasyprint-mapping" and line:
        y = [73, 107, 142, 179, 214, 251, 287, 324, 360, 396, 432, 469, 505][line - 1]
        return [0.075, (y - 13) / 842, 0.85, 25 / 842]
    if uid == "s00020-mixed" and line and 3 <= line <= 37:
        return [0.06, (164 + (line - 3) * 17 - 10) / 820, 0.86, 20 / 820]
    if uid in ("s00026-mixed", "s00056-wrong-ocr") and page == 1 and line in (12, 15):
        return [0.05, 0.6 if line == 12 else 0.72, 0.9, 0.045]
    if uid == "s00047-row" or uid == "s00056-wrong-ocr" and page == 2:
        return {
            31: [0.05, 0.91, 0.65, 0.055],
            12: [0.05, 0.50, 0.43, 0.06],
            19: [0.50, 0.258, 0.46, 0.05],
            28: [0.50, 0.617, 0.46, 0.055],
        }.get(line)
    if uid == "health12":
        return {
            12: [0.5, 0.275, 0.4, 0.065],
            13: [0.17, 0.625, 0.73, 0.13],
            14: [0.1, 0.76, 0.8, 0.16],
            15: [0.17, 0.55, 0.36, 0.24] if t["kind"] == "整行遗漏" else [0.1, 0.08, 0.8, 0.71],
        }[page]
    if uid == "health86" and t["kind"] == "跨页归属":
        return [0.05, 0.145, 0.90, 0.74]
    if uid == "labor08":
        if t["kind"] == "空白行丢失":
            return [0.095, 0.686, 0.81, 0.04]
        if t["kind"] == "续表标识":
            return [0.085, 0.433, 0.14, 0.035]
    if t["kind"] == "表示格式" and "续表" in t["expected"]:
        return [0.03, 0.018, 0.6, 0.08]
    return None


def report(forms, extra=None):
    records = defaultdict(dict)
    scores = defaultdict(Counter)
    sources = {}
    files = {}

    def add(engine, run, uid, page, num, pack, checks):
        doc = (uid, page)
        files[engine, doc] = run
        for t in checks:
            key = (uid, page, num, pack, t["key"])
            require(engine not in records[key], "检查项重复")
            records[key][engine] = t
            scores[engine][t["level"]] += 1

    runs = read(DIR / "rescore.json")
    selected = None
    for run in runs:
        engine = ENGINES[verify(run, "complex300")]
        plan = service.plan_for(run)
        if selected is None:
            selected = plan["selection"]
        require(selected == plan["selection"] and len(plan["items"]) == 10, "选样不一致")
        for sample in plan["items"]:
            uid = sample["id"]
            d = service.detail(run, uid)
            sources[uid] = sample["sha256"]
            require(d["record"]["status"] == "ok" and d["prediction"]["paginated"], "不可逐页对齐")
            for j, (ref, pred) in enumerate(
                zip(d["truth"]["pages"], d["prediction"]["pages"], strict=True), 1
            ):
                add(
                    engine,
                    run,
                    uid,
                    j,
                    j,
                    "complex300",
                    [*prose(ref, pred), *table_checks(ref.get("tables", []), pred["tables"])],
                )
    for r in forms["results"]:
        sources[r["uid"]] = r["sha256"]
        add(r["engine"], r["run"], r["uid"], r["page"], r["num"], "cnforms11", form_checks(r))
    engines = list(ORDER)
    if extra:
        name, by_page = extra
        engines.append(name)
        for (uid, page), (run, num, pack, checks) in by_page.items():
            require(
                uid in sources and service.detail(run, uid)["sample"]["sha256"] == sources[uid],
                "附加批次原件不一致",
            )
            add(name, run, uid, page, num, pack, checks)
    require(len(files) == len(engines) * 29, "页次不完整")
    cases = []
    for (uid, page, num, pack, key), entries in records.items():
        if all(v["level"] == PASS for v in entries.values()):
            continue
        values = {}
        for engine, t in entries.items():
            x = dict(t, run=files[engine, (uid, page)])
            x["band"] = band(uid, page, t)
            values[engine] = x
        cases.append(dict(uid=uid, page=page, num=num, pack=pack, values=values, sha256=sources[uid]))

    def priority(c):
        v = c["values"].get(VLM, {})
        return (
            v.get("level") != CRITICAL,
            {"金额": 0, "日期": 1, "整行遗漏": 2, "编号": 3}.get(v.get("kind"), 4),
            c["uid"],
            c["page"],
        )

    return dict(version="business-1", engines=engines, scores=scores, cases=sorted(cases, key=priority))


def main():
    data = forms_main(publish=False)
    business = report(data)
    for engine in ORDER:
        errors = [c for c in business["cases"] if c["values"].get(engine, {}).get("level") == CRITICAL]
        print(engine, len(errors), Counter(c["values"][engine]["kind"] for c in errors))
    save(DIR / ("business-" + sha(dump(business)) + ".json"), business)
    save(BASE / "forms-audit.json", dict(data, business=business))


if __name__ == "__main__":
    main()
