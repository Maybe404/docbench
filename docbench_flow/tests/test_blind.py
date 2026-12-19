from docbench_flow.blind import _compare_checks, _page_item, _page_quality, _safe_measure
from docbench_flow.judge import _parse


def test_blind_measure_handles_one_page_non_ledger_truth():
    from lab.core import catalog, pair

    _, rows = catalog("starter")
    row = rows["s00000-native"]
    _, truth = pair(row)
    item = {"pages": [_page_item({"text": ""}, 1, failed=True)], "post_seconds": 0}
    result = _safe_measure(item, truth)
    assert result["status"] == "failed"
    assert result["counts"]["evaluated"] == 1


def test_rescue_and_damage_counts_are_separate():
    assert _compare_checks(
        {"checks": [{"page": 1, "id": "a", "ok": False}, {"page": 1, "id": "b", "ok": True}]},
        {"checks": [{"page": 1, "id": "a", "ok": True}, {"page": 1, "id": "b", "ok": False}]},
    ) == {"evaluated": 2, "rescued": 1, "damaged": 1, "unchanged_correct": 0, "unchanged_wrong": 0}


def test_judge_invalid_output_is_review():
    result = _parse("I cannot decide")
    assert result["choice"] == "REVIEW" and not result["valid"]


def test_judge_rejects_labels_not_present_in_prompt():
    result = _parse('{"choice":"C","confidence":0.9}', {"A", "B"})
    assert result["choice"] == "REVIEW" and not result["valid"]


def test_page_quality_projects_html_before_number_comparison():
    truth = {"scope": "full", "pages": [{"text": "金额 12"}]}
    item = {"pages": [_page_item({"literal": '<span rowspan="2">金额 12</span>'}, 1)]}
    measured = _safe_measure(item, truth)
    assert _page_quality(item, measured, 1, truth) is True
