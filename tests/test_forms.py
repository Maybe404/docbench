from lab.forms import grade
from tools.forms_reference import PAGES, facts


def cell(r, c, v, rs=1, cs=1, **kw):
    return dict(r=r, c=c, text=v, rs=rs, cs=cs, **kw)


def page(t):
    return dict(text="续表", tables=[t])


def result(n, pages, num=1):
    return grade(dict(page=n, num=num, ref=facts(n)), pages)


def test_reference_coverage():
    assert sum(len(x) for x in PAGES.values()) == 11
    assert [q["number"] for n in (86, 87, 88) for q in facts(n)["questions"]] == list(range(1, 34))
    assert facts(87)["questions"][-1]["values"][3] == "4腹围1-105cm,2.71-3.15尺"


def test_pressure():
    t = [
        cell(1, 1, "血压", 2),
        cell(1, 2, "左侧"),
        cell(1, 3, "/ mmHg"),
        cell(2, 2, "右侧"),
        cell(2, 3, "/"),
        cell(2, 4, "mmHg"),
    ]
    assert result(12, [page(t)])["auto"] == "保留"
    t[2]["text"] = "1 mmHg"
    assert result(12, [page(t)])["auto"] == "错误"
    t[2]["text"] = "/mmHg"
    t[0]["rs"] = 1
    assert result(12, [page(t)])["auto"] == "错误"


def test_hospital():
    t = [cell(1, 1, "住院治疗情况", 6)]
    for r, name, date in [(1, "住院史", "入/出院日期"), (4, "家庭病床史", "建/撤床日期")]:
        t.append(cell(r, 2, name, 3))
        for j, v in enumerate([date, "原因", "医疗机构名称", "病案号"], 3):
            t.extend(
                [
                    cell(r, j, v),
                    cell(r + 1, j, "/" if j == 3 else ""),
                    cell(r + 2, j, "/" if j == 3 else ""),
                ]
            )
    assert result(14, [page(t)])["auto"] == "保留"
    assert result(14, [page(t), page([])], 2)["auto"] == "错页"
    assert result(14, [page(t), page(t)], 2)["auto"] == "错误"
    t[2]["text"], t[15]["text"] = t[15]["text"], t[2]["text"]
    assert result(14, [page(t)])["auto"] == "错误"


def test_grid_parent_and_gray():
    f = facts(8)
    tabs = []
    for k, table in enumerate(f["tables"]):
        t = []
        tabs.append(t)
        start = 1 if k else 2
        for c, (code, path) in enumerate(zip(table["codes"], table["paths"]), start):
            parts = path.split("/")
            if not k and c in (2, 11):
                t.append(cell(1, c, parts[0], 1, 9 if c == 2 else 4))
            if "分组" in path and c in ([1, 5, 8] if k else [4, 8, 12]):
                t.append(cell(2, c, parts[-2], 1, 3))
            t.extend([cell(3, c, parts[-1]), cell(4, c, code)])
            for r, z in enumerate(f["zones"][k], 5):
                t.append(cell(r, c, "", background_class=z[c - start]))
        if not k:
            t.extend(cell(i, 1, v) for i, v in enumerate(f["periods"], 5))
    p = dict(text="续表", tables=tabs)
    assert result(8, [p])["auto"] == "保留"
    a = next(x for x in tabs[1] if x["r"] == 5 and x["c"] == 4)
    a.pop("background_class")
    assert result(8, [p])["auto"] == "缺证"
    a["background_class"] = "白底"
    assert result(8, [p])["auto"] == "错误"
    a["background_class"] = "灰底"
    a["text"] = "0"
    assert result(8, [p])["auto"] == "错误"
    a["text"] = ""
    heads = [x for x in tabs[1] if x["r"] == 2]
    heads[0]["text"], heads[1]["text"] = heads[1]["text"], heads[0]["text"]
    assert result(8, [p])["auto"] == "错误"


def test_missing_graph_evidence():
    p = dict(text=facts(5)["title"], tables=[])
    assert result(5, [p])["auto"] == "缺证"
    p["edges"] = facts(5)["edges"]
    assert result(5, [p])["auto"] == "保留"
    assert result(5, [])["auto"] == "错误"


def test_survey_page_break_and_score():
    ref = facts(87)
    rows = []
    for i, q in enumerate(ref["questions"], 1):
        rows.append(cell(i, 1, f"({q['number']})" + q["key"]))
        rows.extend(cell(i, j, v) for j, v in enumerate(q["values"], 2))
    previous = page([cell(1, 1, "(13)寒冷")])
    assert result(87, [previous, page(rows)], 2)["auto"] == "保留"
    previous["tables"].append(rows)
    assert result(87, [previous, page([])], 2)["auto"] == "错页"
    rows[-2]["text"] = rows[-2]["text"].replace("1-105", "91-105")
    assert result(87, [previous, page([])], 2)["auto"] == "错误"


def test_private_report(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from lab import core, web

    monkeypatch.setattr(core, "HOME", tmp_path)
    core.save(tmp_path / "private/forms-audit.json", {"results": [1]})
    for operator in (False, True):
        req = SimpleNamespace(state=SimpleNamespace(operator=operator))
        assert web.forms_audit(req) == ({"results": [1]} if operator else {})
