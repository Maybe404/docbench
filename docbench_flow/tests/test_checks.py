from docbench_flow.checks import decide, inspect_prediction, table_integrity


def page(text, tables=None, warnings=None):
    return {"text": text, "tables": tables or [], "warnings": warnings or []}


def test_table_overlap_and_hole_are_not_silent():
    result = table_integrity([
        {"r": 1, "c": 1, "rs": 1, "cs": 2, "text": "a"},
        {"r": 1, "c": 2, "rs": 1, "cs": 1, "text": "b"},
    ])
    assert not result["valid"]
    assert any("重叠" in error for error in result["errors"])


def test_page_count_and_control_character_are_risks():
    result = inspect_prediction({"pages": [page("A\x1f1")]}, 2)
    assert result["page_count_ok"] is False
    assert result["control_chars"] == 1
    assert result["clean"] is False


def test_numeric_conflict_routes_to_review_without_rewriting():
    candidates = {
        "paddle_vl_18": {"prediction": {"paginated": True, "pages": [page("金额 2.01")] }},
        "mineru_cloud_vlm": {"prediction": {"paginated": True, "pages": [page("金额 2.02")] }},
        "magpie_qwen4": {"prediction": {"paginated": True, "pages": [page("金额 2.01")] }},
    }
    result = decide(candidates, 1)
    assert result["status"] == "review"
    assert result["reviews"][0]["severity"] == "review"
    assert result["selected"] == ["paddle_vl_18"]


def test_bad_coordinates_are_reported_without_crashing():
    from docbench_flow.checks import table_integrity

    result = table_integrity([{"r": "bad", "c": 1, "text": "x"}, {"r": 10001, "c": 1, "text": "y"}])
    assert not result["valid"]
    assert result["errors"]


def test_empty_table_is_not_usable():
    from docbench_flow.checks import usable_table

    assert not usable_table([])


def test_control_character_and_page_count_force_review():
    from docbench_flow.checks import decide

    page = {"text": "金额 2.01\x1f", "tables": [], "warnings": []}
    result = decide(
        {"paddle_vl_18": {"status": "ok", "prediction": {"paginated": True, "pages": [page]}}},
        expected_pages=2,
    )
    assert result["status"] == "review"
    assert result["reviews"]
    assert result["reviews"][0]["severity"] == "critical"
