from copy import deepcopy

import pytest

from lab.formats import canonical, cell
from tools.selection_export import case_state
from tools.selection_report import page_data
from tools.selection_study import fixed_fields, timings


def test_business_slots_use_answer_not_prediction():
    text = "时间 07:05:30  日期 2023-06-16  金额 -123.96 元"
    truth = dict(pages=[dict(text=text)])
    exact = fixed_fields(truth, canonical([text]))
    incorrect = fixed_fields(truth, canonical([text.replace("-123", "-723")]))
    absent = fixed_fields(truth, None)
    assert [x["status"] for x in exact] == ["一致"] * 3
    assert [x["status"] for x in absent] == ["未定位"] * 3
    assert [x["status"] for x in incorrect] == ["一致", "一致", "关键"]
    assert (
        [x["expected"] for x in absent]
        == [x["expected"] for x in incorrect]
        == ["07:05:30", "2023-06-16", "-123.96"]
    )


def test_presentation_does_not_turn_unlocated_cells_into_matches():
    ref = dict(text="本页合计 80", tables=[[cell(1, 1, "本页合计", cs=2), cell(1, 3, "80")]])
    page = canonical(["本页合计 80"])["pages"][0] | dict(shapes=[])
    before = deepcopy((ref, page))
    view = page_data(ref, page)
    assert view["hits"] == 0 and view["total"] == 2 and view["predicted"] == 0
    assert view["changes"]["items"] == []
    assert view["miss"] == [(1, 1, 1), (1, 1, 3)]
    assert (ref, page) == before
    page.update(tables=[[cell(1, 1, "本页合计"), cell(1, 3, "80")]], shapes=[[1, 3]])
    view = page_data(ref, page)
    assert view["hits"] == 1 and view["miss"] == [(1, 1, 1)]


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("normal", "相符"),
        ("wrong", "不同"),
        ("undetected", "未定位"),
        ("failed", "页失败"),
        ("partial", "整份失败"),
        ("empty", "空输出"),
    ],
)
def test_independent_result_states(mode, expected):
    doc = dict(status="empty" if mode == "empty" else "ok", failed_pages=[1] if mode == "failed" else [])
    if mode == "partial":
        doc.update(status="failed", failed_pages=[2], diagnostic_pages=[{}, {}])
    e = {
        "cases": {"1": {"value": None if mode == "undetected" else "0", "ok": mode != "wrong"}},
        "docs": {"a": doc},
    }
    assert case_state(dict(id=1, uid="a", num=1), e) == expected


def test_timings_keep_zero_exclude_unknown():
    assert timings([None, None]) == dict(n=0, p50=None, p95=None, total=None)
    assert timings([None, 0, 10, 1, 2]) == dict(n=4, p50=1.5, p95=10, total=13)


def test_scantext_timings_are_bound_to_original_attempts(tmp_path, monkeypatch):
    from lab.core import Invalid, sha
    from tools import selection_study as study

    log = tmp_path / "scan18" / "run.log"
    log.parent.mkdir()
    log.write_bytes(b"sample 1 4.8 []\nsample 1 1.2 []\n")
    monkeypatch.setattr(study, "PRIVATE", tmp_path)
    monkeypatch.setattr(study, "SCAN18_TIMING", sha(log.read_bytes()))
    assert study._scan_times() == {"sample": [4.8, 1.2]}
    log.write_bytes(b"sample 1 1.2 []\n")
    with pytest.raises(Invalid, match="run.log"):
        study._scan_times()


def test_agreement_does_not_hide_missing_values_or_allied_errors():
    from tools.selection_checks import joint_counts

    c = joint_counts("2025-06-18 SC-1234-X", "2025-06-78", "2025-06-78")
    assert c["same_wrong"] == 1 and c["unpaired"] == 1 and c["agree_correct"] == 0
    c = joint_counts("SC-1234-X", "SC-1234-X SC-1234-Y", "SC-1234-X SC-1234-Y")
    assert c["paired"] == 0 and c["extra_agreed"] == 1


def test_replacement_requires_filled_independent_fields():
    from tools.selection_checks import propose

    d = {
        "vlm": "2025-06-78",
        "qwen": "2025-06-18",
        "PP-OCRv5_mobile": "2025-06-18",
        "PP-OCRv6_medium": "2025-06-18",
    }
    decision = propose({("x", 1): d})["x", 1, "date/0"][1]
    assert decision["qwen_v6"] == ("替换", "2025-06-18")
    assert decision["notify"] == ("复核", "2025-06-78")
    d["qwen"] = ""
    assert propose({("x", 1): d})["x", 1, "date/0"][1]["qwen_v6"] == ("复核", "2025-06-78")


@pytest.mark.parametrize("pack", ["cnforms11", "complex300"])
def test_later_page_is_diagnostic_even_if_first_attempt_stored_nothing(monkeypatch, tmp_path, pack):
    from lab.core import save, sha
    from tools import selection_study as study

    batch = "stopped"
    name = "magpie_testing"
    uid = "sample"
    item = dict(id=uid, pack=pack, pages=1, sha256="a", truth_sha256="b")
    failed = dict(sha256="a", truth_sha256="b", elapsed=1.0, status="failed", raw=[], error="stopped")
    reference = dict(sent_png_sha256=["pnG"])
    monkeypatch.setattr(study, "WORK", tmp_path)
    monkeypatch.setattr(study, "_raw", lambda r, u: (None, failed) if r == batch else (reference, {}))
    monkeypatch.setattr(study, "vision_page", lambda raw: ("另外取得的文本", {}, None))
    folder = tmp_path / "tails" / name
    folder.mkdir(parents=True)
    (folder / "sample-1.raw").write_bytes(b"only after stop")
    save(
        folder / "sample-1.json",
        dict(run=batch, uid=uid, n=1, input="pnG", http=200, sha256=sha(b"only after stop")),
    )
    pred, meta = study.source(name, item, {pack: batch}, {}, {})
    assert meta["status"] == "failed" and meta["failed_pages"] == [1]
    assert meta["supplement"]["1"]["text"] == "另外取得的文本"
    assert meta["usage"] == []
    if pack == "cnforms11":
        assert pred["pages"][0]["text"] == ""
    else:
        assert pred is None and meta["diagnostic_pages"][0]["text"] == ""


def test_async_wps_failure_does_not_require_http_error():
    from tools.selection_study import _wps_error

    assert _wps_error({"state": "rejected", "error": "WPS HTTP 403"}) == "WPS HTTP 403"
    assert "timeout" in _wps_error({"state": "failed", "errors": ["timeout"]})
    assert "未提供错误码" in _wps_error({"state": "failed", "errors": []})


def test_report_contains_all_sections_and_only_embedded_images():
    from tools.selection_report import article

    html = article()
    assert html.count("<details>") == 11
    assert html.count("<img ") == html.count("data:image/png;base64,") == 4
    assert "<script" not in html and "<iframe" not in html


def test_source_bootstrap_is_paired_and_keeps_input_lengths():
    from lab.core import Invalid
    from tools.selection_checks import paired_delta

    left = [
        dict(id="one", group="a", counts={"content_n": 3, "content_edits": 0}),
        dict(id="two", group="b", counts={"content_n": 7, "content_edits": 3}),
    ]
    right = [dict(x, counts={"content_n": x["counts"]["content_n"]}) for x in left]
    out = paired_delta(left, list(reversed(right)), "content", rounds=200)
    assert out["delta"] == pytest.approx(-0.3)
    assert out["high"] == 0.0 and out["low"] == pytest.approx(-3 / 7)
    with pytest.raises(Invalid, match="配对文件"):
        paired_delta(left, right[:-1], "content")
    with pytest.raises(Invalid, match="来源组"):
        paired_delta(left + left, right + right, "content")
