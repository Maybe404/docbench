import random

import pytest

from lab.core import Invalid, grid, validate_truth
from lab.formats import canonical, cell, html_table, project
from lab.score import differences, rates, score, summarize


def truth(*texts):
    return dict(scope="full", pages=[dict(number=i, text=s, blank=not s) for i, s in enumerate(texts, 1)])


def grade(a, b):
    return score(truth(a), canonical([b]))["counts"]


def reference_distance(a, b):
    prev = list(range(len(b) + 1))
    for i, c in enumerate(a, 1):
        row = [i]
        for j, d in enumerate(b, 1):
            row.append(min(row[-1] + 1, prev[j] + 1, prev[j - 1] + int(c != d)))
        prev = row
    return prev[-1]


def test_random_unicode_oracle():
    rng = random.Random(71)
    for _ in range(600):
        a, b = ("".join(rng.choices("abc中９0é𝄞✎\n\t", k=rng.randint(0, 26))) for i in range(2))
        assert grade(a, b)["strict_edits"] == reference_distance(a, b)
        segments = differences(a, b)
        rebuilt = ""
        prev = 0
        for op in segments["items"]:
            x, y = op["ref"]
            i, j = op["pred"]
            assert a[x:y] == op["expected"] and b[i:j] == op["actual"]
            rebuilt += a[prev:x] + op["actual"]
            prev = y
        assert rebuilt + a[prev:] == b


@pytest.mark.parametrize(
    "a,b",
    [
        ("合同 1,250.00 元", "合同 1,250.80 元"),
        ("5%", "5"),
        ("-9", "9"),
        ("−2", "2"),
        ("001", "1"),
        ("1.20", "1.2"),
        ("A10 B11", "A11 B10"),
        ("05/07", "07/05"),
        ("1", "1000000000"),
    ],
)
def test_critical_numbers(a, b):
    c = grade(a, b)
    assert c["numbers_edits"] > 0 and not c["verified_full"]


def test_format_and_negative():
    assert grade("a\r\n", "a\n")["strict_edits"] == 0
    assert grade("é l", "e\u0301\nl")["strict_edits"] > 0
    assert grade("é l", "e\u0301\nl")["content_edits"] == 0
    assert rates(grade("a", "aaaaaaaaaa"))["content"] == -8
    assert rates(grade("a", "a"))["numbers"] is None
    assert grade("1 2", "12")["content_edits"] == 0 and grade("1 2", "12")["verified_full"] == 0


@pytest.mark.parametrize("units", [["A", "B"], ["A", "", "B", ""], ["A", "B", ""], ["A", "B", "B"]])
def test_blank_and_page_shift(units):
    c = score(truth("A", "", "B"), canonical(units))["counts"]
    assert c["verified_full"] == 0


def test_unpaged_no_inference():
    a = score(truth("A", "B"), canonical(["A\nB"], paginated=False))
    assert a["counts"]["content_exact"] == 1 and not a["counts"]["verified_full"]
    assert a["warnings"] and not a["counts"].get("paired_pages")


def test_macro_is_not_micro():
    cases = [grade("a", "b"), grade("a" * 99, "a" * 99)]
    d = summarize([dict(counts=c, status="ok", group="g", elapsed=1) for c in cases])
    assert d["groups"] == 1 and d["rates"]["content"] == 0.99 and d["rates"]["full"] == 0.5


def test_merged_table_layout():
    t = html_table(
        '<table><tr><th rowspan="2">A</th><th colspan="2">B</th></tr><tr><td>1</td><td>2</td></tr></table>',
        True,
    )
    assert t == [cell(1, 1, "A", 2), cell(1, 2, "B", 1, 2), cell(2, 2, "1"), cell(2, 3, "2")]
    ref = dict(scope="tables", pages=[dict(number=1, tables=[t])])
    for data, expect in [(t, 1), ([t[0], t[1], cell(2, 2, "2"), cell(2, 3, "1")], 0.5), (t[:-1], 6 / 7)]:
        res = score(ref, canonical([{"text": "test", "tables": [data]}]))
        assert rates(res["counts"])["cell"] == expect
        assert len(res["errors"]) == {1: 0, 0.5: 2, 6 / 7: 1}[expect]
    c = score(ref, canonical(["A B 1 2"]))["counts"]
    assert rates(c)["cell"] == 0 and rates(c)["content"] is None
    p = canonical([dict(text="x", tables=[t, t])])
    assert rates(score(ref, p)["counts"])["table"] == 2 / 3


def test_swap_same_words():
    t = [cell(1, 1, "A"), cell(1, 2, "B"), cell(2, 1, "25"), cell(2, 2, "27")]
    ref = truth("A B 25 27")
    ref["pages"][0]["tables"] = [t]
    pred = canonical([dict(text="A B 25 27", tables=[[t[0], t[1], cell(2, 1, "27"), cell(2, 2, "25")]])])
    r = score(ref, pred)
    assert r["counts"]["content_exact"] == 1 and not r["counts"]["verified_full"]
    assert r["errors"][0]["r"] == 2 and r["errors"][0]["c"] == 1


@pytest.mark.parametrize(
    "cells",
    [
        [cell(0, 1, "")],
        [cell(1, 1, "", 1, 2), cell(1, 2, "")],
        [cell(2, 1, "")],
        [cell(1, 1, "", 1, 100001)],
    ],
)
def test_invalid_cells(cells):
    with pytest.raises(Invalid):
        grid(cells, True)


def test_checks_and_blank():
    q = [
        dict(id="a", type="absent", text="abc", first_n=3),
        dict(id="b", type="present", text="abc", case_sensitive=False),
        dict(id="c", type="order", before="中", after="abc"),
        dict(id="d", type="math", math="A^2"),
        dict(id="e", type="present", text="abx", max_diffs=1),
        dict(id="f", type="baseline"),
        dict(id="g", type="table", cell="35", left_heading="Q", top_heading="B"),
    ]
    ref = dict(scope="checks", pages=[dict(number=1, checks=q)])
    pred = canonical(["中 123 abc A^2\n\n|A|B|\n|---|---|\n|Q|35|"], "markdown")
    ev = score(ref, pred)
    assert ev["counts"]["hits"] == 6 and ev["counts"]["unsupported"] == 1
    assert not score(ref, canonical([""]))["counts"].get("hits")
    assert not score(ref, canonical(["abc 中"]))["checks"][2]["ok"]


def test_projection_does_not_run_markup():
    a = canonical(["123 &amp; <b>456</b><script>admin</script>"], "html")
    assert a["pages"][0]["text"] == "123 & 456"
    metric = score(truth("123 & 456"), a)["counts"]
    assert metric["literal_edits"] and not metric["strict_edits"]
    assert "1." in project("1. 记录\n2. 标点", "markdown")["text"]
    assert project("1. 记录\n\n2. 标点", "text")["text"] == "1. 记录\n\n2. 标点"
    assert project("a < b & b > c", "text")["text"] == "a < b & b > c"
    assert project('<table><tr><td>错误</td><td colspan="-1">!</td></tr></table>', "html")["warnings"]
    assert project("x\n\n|列A|列B|\n|---|---|\n|甲|3.00|", "markdown")["tables"][0][3]["text"] == "3.00"


@pytest.mark.parametrize("fmt", ["html", "markdown"])
def test_projection_flags_corrupt_glyphs_and_keeps_original(fmt):
    # A PDF ligature was emitted as a control character in a returned Markdown file.
    raw = "<div>标题</div>non\x1fuorescent<br>high-a\x1enity"
    pred = canonical([raw], fmt)
    page = pred["pages"][0]
    assert page["literal"] == raw
    assert "non\ufffduorescent" in page["text"] and "high-a\ufffdnity" in page["text"]
    assert any("2 个" in s and "U+FFFD" in s for s in page["warnings"])
    assert not score(truth("标题\nnonfluorescent\nhigh-affinity"), pred)["counts"]["verified_full"]
    assert project(raw, "text")["text"] == raw
    assert not project("标题\t1\r\n2", fmt)["warnings"]
    with pytest.raises(Invalid, match="NUL"):
        project("a\x00b", "html")


def test_tampered_page_labels():
    with pytest.raises(Invalid):
        canonical([{"text": "a", "number": 2}])
    with pytest.raises(Invalid):
        validate_truth(
            {"scope": "full", "pages": [dict(text="B", number=1), dict(text="A", number=1)]}, 2, "full"
        )
    with pytest.raises(Invalid):
        validate_truth(truth(""), 1, "full")


def test_repeated_evidence():
    ref = dict(
        scope="partial",
        pages=[dict(number=1, checks=[dict(id=str(i), type="block", text="重要") for i in range(2)])],
    )
    c = score(ref, canonical(["重要"]))["counts"]
    assert c["hits"] == 1 and c["checks"] == 2


def test_word_boundary_and_markdown_silent_loss():
    assert not grade("no where", "nowhere")["verified_full"]
    for text in ["|A|B|\n|-|-|\n|x|y|z|", "|A|B|\n|-|-|\n|x|", "<table><tr><td>1</td></tr>"]:
        p = project(text, "markdown")
        assert p["warnings"] and not p["tables"] and p["text"] == text


def test_strict_page_versus_whitespace():
    c = grade("一 二", "一二")
    assert c["verified_full"] and not c["verified_strict"]
    c = score(truth("a\n", "b"), canonical(["a", "\nb"]))["counts"]
    assert c["strict_exact"] and not c["verified_strict"]
    assert score(truth("a\n", "b"), canonical(["a\n", "b"]))["counts"]["verified_strict"]


def test_hallucinated_extra_table_page():
    t = [cell(1, 1, "x")]
    p = dict(text="x", tables=[t])
    ref = dict(scope="tables", pages=[dict(number=1, tables=[t])])
    r = score(ref, canonical([p, p]))
    assert r["counts"]["pred_tables"] == 2
    assert rates(r["counts"])["cell"] == 2 / 3
    ref = dict(scope="full", pages=[dict(number=1, text="x", tables=[t]), dict(number=2, text="y")])
    r = score(ref, canonical([p], paginated=False))
    assert r["counts"]["pred_tables"] == 1 and rates(r["counts"])["cell"] == 0


def test_blank_cells_do_not_boost_subsets():
    a = [cell(1, 1, ""), cell(1, 2, "01"), cell(1, 3, "x")]
    b = [cell(1, 1, ""), cell(1, 2, "1"), cell(1, 3, "x")]
    ref = dict(scope="tables", pages=[dict(number=1, tables=[a])])
    m = rates(score(ref, canonical([dict(text="1 x", tables=[b])]))["counts"])
    assert m["shape"] == 1 and m["cell"] == 2 / 3 and m["numeric_cell"] == 0 and m["nonempty_cell"] == 0.5


def test_diagnostics_are_not_acceptance():
    from lab.score import rates, score

    ref = {"scope": "full", "pages": [{"text": "1,234.50"}]}
    pred = {"paginated": True, "pages": [{"text": "1 , 234.50", "warnings": ["warn"]}]}
    r = rates(score(ref, pred)["counts"])
    assert r["grouped"] == 1 and r["numbers"] < 1 and not r["full"]
    pred["pages"][0]["text"] = "1,234.50"
    c = score(ref, pred)["counts"]
    assert c["matched_full"] and not c["verified_full"]
    assert "matched_full" not in score(ref, pred, policy="db-1.0")["counts"]
    assert not grade("1 234", "1234")["verified_full"]
