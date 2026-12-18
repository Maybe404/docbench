"""Offline, scoped form assertions. No dependency on engine IDs or manual verdicts."""

import re
import unicodedata

from .core import grid


def clean(v):
    return "".join(unicodedata.normalize("NFKC", v).split())


def rows_of(t):
    rows = {}
    for x in sorted(t, key=lambda x: (x["r"], x["c"])):
        rows.setdefault(x["r"], []).append(clean(x["text"]))
    return rows


def wage_checks(f, p, check):
    tables = p["tables"]
    check("分表", "上表、续表", 2, len(tables))
    check("续表标识", f["marker"], True, f["marker"] in clean(p["text"]))
    for k, ref in enumerate(f["tables"]):
        t = tables[k] if k < len(tables) else []
        pos = grid(t) if t else {}
        width = max((c for r, c in pos), default=0)
        start = 1 if k else 2
        name = "续表" if k else "上表"
        check("列数", name, len(ref["codes"]) + start - 1, width)
        rows = rows_of(t)
        hits = [r for r, vs in rows.items() if len(set(vs) & set(ref["codes"])) >= 3]
        if len(hits) != 1 or width != len(ref["codes"]) + start - 1:
            check(
                "表头归属",
                name,
                ref["codes"],
                [vs for vs in rows.values() if set(vs) & set(ref["codes"])][:4],
            )
            check("空白", name, "逐格可定位", None)
            check("禁填", name, "可识别灰底范围", None)
            continue
        line = hits[0]

        def cell(r, c):
            return t[pos[r, c]] if (r, c) in pos else {}

        for c, (code, path) in enumerate(zip(ref["codes"], ref["paths"]), start):
            a = cell(line, c)
            heads = [
                x
                for x in sorted(t, key=lambda x: x["r"])
                if x["r"] < line and x["c"] <= c < x["c"] + x["cs"] and clean(x["text"])
            ]
            actual = "/".join(clean(x["text"]) for x in heads)
            check(
                "表头归属", f"{name} 第{c}列", code + " " + path, clean(a.get("text", "")) + " " + actual
            )
            spans = ([9 if c <= 10 else 4] if not k else []) + ([3] if "分组" in path else []) + [1]
            check("合并", code, spans, [x["cs"] for x in heads])
        for j, zones in enumerate(f["zones"][k], 1):
            r = line + j
            if not k:
                check("期间", f"行组{j}", f["periods"][j - 1], clean(cell(r, 1).get("text", "")))
            body = [cell(r, c) for c in range(start, start + len(zones))]
            if any(not a or a["cs"] != 1 or a["rs"] != 1 for a in body):
                check(
                    "空白结构",
                    f"{name} 行组{j}",
                    f"{len(zones)} 个独立空格",
                    [(a["c"], a["cs"], a["text"][:48]) for a in t if a["r"] == r],
                )
            for c, zone in enumerate(zones, start):
                a = cell(r, c)
                label = f"{name} 行组{j} 栏号{ref['codes'][c - start]} {zone}"
                valid = a and a["cs"] == a["rs"] == 1
                check("空白", label, "", clean(a["text"]) if valid else None)
                check(
                    "禁填" if zone == "灰底" else "可填",
                    label,
                    zone,
                    a.get("background_class") if valid else None,
                )


def grade(item, pages):
    n = item["page"]
    target = item["num"]
    f = item["ref"]
    tests = []

    def check(kind, label, want, got):
        status = (
            "缺证"
            if got is None
            else "通过"
            if got == want
            else "错页"
            if kind == "页归属" and got
            else "错误"
        )
        tests.append(dict(kind=kind, label=label, expected=want, actual=got, status=status))

    p = pages[target - 1] if target <= len(pages) else {"tables": [], "text": ""}
    if not p["tables"] and not clean(p["text"]) and n in (5, 44):
        check("本页输出", "切片页 " + str(target), "非空", "空页")
    if n in (8, 9):
        wage_checks(f, p, check)
    elif n in (5, 44):
        title = f["title"]
        count = clean(p["text"]).count(title)
        check("图题", title, 1, count)
        key = "edges" if n == 5 else "series"
        want = f.get("edges") or [[unit, f["months"], q] for unit in f["units"] for q in f["percentiles"]]
        check("流程关系" if n == 5 else "曲线绑定", title, want, p.get(key))
    else:
        tables = [(i, t, rows_of(t)) for i, page in enumerate(pages, 1) for t in page["tables"] if t]

        def find(label, match):
            hits = [(i, t, rows, r) for i, t, rows in tables for r, v in rows.items() if match(v)]
            if len(hits) != 1:
                check("定位", label, "唯一结构行", len(hits))
                return None
            i, t, rows, r = hits[0]
            check("页归属", label, target, i)
            return t, rows, r

        def group(label):
            found = find(label, lambda v: label in v)
            if not found:
                return None
            t, rows, r = found
            parent = next(x for x in t if x["r"] == r and clean(x["text"]) == label)
            return parent, rows, r, t

        def children(parent, names):
            hit = group(parent)
            if not hit:
                return
            a, rows, r, t = hit
            check("合并", parent, len(names), a["rs"])
            for j, key in enumerate(names):
                cells = sorted(
                    (x for x in t if x["r"] == r + j and x["c"] >= a["c"] + a["cs"]), key=lambda x: x["c"]
                )
                v = [clean(x["text"]) for x in cells]
                check("表头归属", parent + f" 第{j + 1}行", key, v[0] if v else "缺格")
                if "placeholder" in f:
                    check("空白", key, f["placeholder"], "".join(v[1:] if v and v[0] == key else v))

        if n in (12, 13):
            children(f["parent"], f["children"])
        if n == 13:
            parent, end, begin = f["continued"]
            boundaries = []
            for i, t, rows in tables:
                for a in t:
                    if clean(a["text"]) == parent:
                        boundaries.append((i, a["r"], rows[a["r"]], rows.get(a["r"] + a["rs"] - 1, [])))
            boundaries.sort()
            check(
                "跨页",
                "辅助检查 · 前段结束 → 后段起始",
                True,
                len(boundaries) == 2 and end in boundaries[0][3] and begin in boundaries[1][2],
            )
            check("页归属", "辅助检查 · 两段所在切片页", [target, target + 1], [b[0] for b in boundaries])
        if n == 14:
            hit = group(f["parent"])
            if hit:
                parent, rows, r, t = hit
                check("合并", f["parent"], 6, parent["rs"])
                for j, (name, date) in enumerate(f["groups"]):
                    top = r + 3 * j
                    header = rows.get(top, [])[0 if j else 1 :]
                    check("表头归属", name, [name, date, *f["fields"]], header)
                    sub = [x["rs"] for x in t if x["r"] == top and clean(x["text"]) == name]
                    check("合并", name, [3], sub)
                    for k, expected in enumerate(f["records"], 1):
                        check("空白", name + str(k), expected, rows.get(top + k, []))
        if n == 15:
            for name, size, headers in f["groups"]:
                hit = group(name)
                if hit:
                    a, rows, r, t = hit
                    check("合并", name, size + 1, a["rs"])
                    check("表头归属", name, headers, rows[r][1:])
                    for j in range(1, size + 1):
                        check(
                            "序号与空白",
                            name + str(j),
                            [str(j)] + [""] * (len(headers) - 1),
                            rows.get(r + j, []),
                        )
            hit = group("健康指导")
            if hit:
                _, rows, r, _ = hit
                v = rows[r]
                for phrase in f["guidance"]:
                    check("指导选项", phrase, True, len(v) > 1 and phrase in v[1])
                check("指导选项", "右栏", True, len(v) > 2 and v[2].startswith(f["right"]))
        if n >= 86:
            scale = find("五档表头", lambda v: any(x.startswith("没有(") for x in v)) if n == 86 else None
            if scale:
                _, rows, r = scale
                check("表头起点", "五档表头是表内首行", 1, r)
                check("表头归属", "五档", f["scale"], [x.split("(")[0] for x in rows[r][1:]])
            chain = []
            for q in f["questions"]:
                label = f"({q['number']})"
                hit = find(label, lambda v: v[0].startswith(label))
                if hit:
                    t, rows, r = hit
                    v = rows[r]
                    anchors = sorted((a for a in t if a["r"] == r), key=lambda a: a["c"])
                    check(
                        "合并",
                        label + " 五个独立分值列",
                        True,
                        len(anchors) == 6
                        and anchors[0]["c"] == 1
                        and all(
                            x["cs"] == x["rs"] == 1 and x["c"] == anchors[0]["cs"] + j
                            for j, x in enumerate(anchors[1:], 1)
                        ),
                    )
                    chain.append((next(k for k, (_, tb, _) in enumerate(tables) if tb is t), r))
                    check("题干", label + q["key"], True, q["key"] in v[0])
                    check(
                        "分值归属",
                        label,
                        q["values"],
                        [x.replace("(", "").replace(")", "") for x in v[1:]],
                    )
            check("顺序", "题号递增", True, len(chain) == len(f["questions"]) and chain == sorted(chain))
            if n > 86:
                first = f["questions"][0]["number"]
                chain_rows = [
                    (i, v) for i, t, rows in tables for v in rows.values() if re.match(r"^\(\d+\)", v[0])
                ]
                pair = [
                    (v[0].split(")")[0] + ")", i)
                    for i, v in chain_rows
                    if v[0].startswith((f"({first - 1})", f"({first})"))
                ]
                check("跨页", "相邻题号顺序", [f"({first - 1})", f"({first})"], [a for a, b in pair])
                check("页归属", "相邻题号所在切片页", [target - 1, target], [b for a, b in pair])
            if f["types"]:
                hit = group(f["types"][0])
                if hit:
                    _, rows, r, _ = hit
                    check("表头归属", "切换到体质表", f["types"], rows[r])
                    scores = rows.get(r + 1, [])
                    check(
                        "空白",
                        "九列得分",
                        9,
                        sum(bool(re.match(r"^1\.得分_*(?:2\.|$)", x)) for x in scores),
                    )
    if "slice_boxes" in f:
        count = sum(p["text"].count(mark) for mark in ("☐", "□"))
        if count > f["slice_boxes"]:
            check("重复异常", "单页超过原四页的方框总数", f"≤{f['slice_boxes']}", count)
    statuses = {x["status"] for x in tests}
    verdict = next((s for s in ("错误", "错页", "缺证") if s in statuses), "保留")
    return dict(auto=verdict, tests=tests)
