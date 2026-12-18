"""Invariants of the filled-table study and its strict offline delivery profile."""

from copy import deepcopy

import pytest

from lab.adapters import map_payload
from lab.core import Invalid, dump
from lab.score import score
from tools.field_replay import immutable, verify_answer
from tools.ledger30 import audit, ledger
from tools.ledger_checks import cents, diagnose


def prediction(truth):
    return dict(paginated=True, pages=deepcopy(truth["pages"]))


def find(page, r, c):
    return next(x for x in page["tables"][0] if (x["r"], x["c"]) == (r, c))


def test_ledger_controls():
    cells = 0
    for k in range(1, 11):
        truth = ledger(k)
        pred = prediction(truth)
        cells += sum(len(p["tables"][0]) for p in truth["pages"])
        good = diagnose(truth, pred)["counts"]
        assert good["detail"] == good["detail_bound"]
        assert good["carry_ok"] == 6
        assert good["forbidden_empty"] == good["forbidden"]
        assert good["forbidden_color_known"] == 0
        assert good["negative_ok"] > 0 and good["zero_ok"] > 0
        assert score(truth, pred)["counts"]["verified_full"] == 1
        empty = diagnose(truth, {"paginated": True, "pages": []})["counts"]
        assert empty["amount_bound"] == empty["carry_ok"] == empty["forbidden_empty"] == 0
        assert empty["forbidden_unlocated"] == good["forbidden"]
    assert cells == 2538


def test_header_shift_without_changing_any_text():
    truth = ledger(3)
    pred = prediction(truth)
    page = pred["pages"][0]
    find(page, 1, 5)["cs"] = 4
    other = find(page, 1, 8)
    other.update(c=9, cs=2)
    result = score(truth, pred)["counts"]
    assert result["content_exact"] == 1 and result["numbers_exact"] == 1
    assert result["verified_full"] == 0
    actual = diagnose(truth, pred)
    assert actual["counts"]["amount_ok"] == actual["counts"]["amount"]
    assert actual["counts"]["amount_bound"] < actual["counts"]["amount"]
    first = actual["issues"][0]
    assert first["wanted"] == first["found"] == "2.01"
    assert first["header"][0] == "本期" and first["observed_header"][0] == "上期"


def test_signed_amount_and_zero_blank_shading_are_different():
    truth = ledger(2)
    pred = prediction(truth)
    page = pred["pages"][0]
    r = page["ledger"]["details"][0]
    adj = find(page, r, 9)
    assert adj["text"] == "-6.09"
    adj["text"] = "6.09"
    grey = find(page, *page["ledger"]["forbidden"][0])
    grey.update(text="0.00", background_class="灰底")
    c = diagnose(truth, pred)["counts"]
    assert c["符号反转"] == 1 and c["forbidden_filled"] == 1
    assert c["forbidden_color_known"] == c["forbidden_color"] == 1
    assert cents("−1,024.30") == -102430 and cents("0") == 0
    assert all(cents(s) is None for s in ("", "—", "12,34.5", "5.005", "1 2", "零"))


def test_carry_follows_original_header_even_when_columns_switch():
    t = ledger(2)
    p, q = t["pages"]
    start = p["ledger"]["bands"]["本页小计"]
    end = q["ledger"]["bands"]["承前页"]
    assert find(p, start, 8)["text"] == find(q, end, 5)["text"]
    assert find(p, start, 5)["text"] != find(q, end, 5)["text"]
    for c in range(5, 8):
        find(q, end, c)["text"] = find(p, start, c)["text"]
    with pytest.raises(Invalid, match="承接不等"):
        audit(t)


def test_flat_text_does_not_prove_cells():
    t = ledger(6)
    p = prediction(t)
    p["pages"][0]["tables"] = []
    m = diagnose(t, p)["counts"]
    assert m["id_text"] == m["rows"] and m["id_ok"] < m["rows"]
    assert m["carry_ok"] == 0 and m["格位缺失"] > 0
    assert score(t, p)["counts"]["verified_full"] == 0


def test_offline_status_must_match_page_count_and_type():
    e = {"kind": "offline", "require_complete_pages": True, "format": "markdown"}
    obj = {"id": "case1", "input_sha256": "1" * 64, "pages": ["one", "two"]}

    def parse(flags, engine=e):
        return map_payload(
            dump(dict(obj, page_complete=flags)), engine, 2, obj["id"], obj["input_sha256"]
        )

    for flags in (None, [True], [True, 1], [False, "true"], [True, True, True]):
        with pytest.raises(Invalid, match="完成状态"):
            parse(flags)
    with pytest.raises(Invalid, match="截断，涉及原页 2"):
        parse([True, False])
    assert len(parse([True, True])["pages"]) == 2
    assert len(parse(None, {"kind": "offline"})["pages"]) == 2


def test_finish_and_replay_immutability(tmp_path):
    f = tmp_path / "first.json"
    payload = {"choices": [dict(finish_reason="length", message={"content": "partial"})]}
    immutable(f, payload)
    immutable(f, payload)
    with pytest.raises(Invalid):
        immutable(f, {"rewritten": True})
    assert f.read_bytes() == dump(payload)
    meta = {"http": 200, "finish": "length", "chars": 7}
    assert verify_answer(f.read_bytes(), meta) == ("partial", "length")
    with pytest.raises(Invalid):
        verify_answer(f.read_bytes(), dict(meta, finish="stop"))


def test_pairs_resample_pages_and_exclude_baseline():
    from tools.field_olm import paired

    def row(uid, a, b, kind="table"):
        return dict(uid=uid, kind=kind, results={"a": {"ok": a}, "b": {"ok": b}})

    items = [
        row("one", True, False),
        row("one", True, False),
        row("one", False, True),
        row("two", False, False),
        row("two", True, True),
        row("two", False, True, "baseline"),
    ]
    r = paired(items, "a", "b")
    assert r["cases"] == dict(first=2, second=1, both=1, neither=1)
    assert (r["wins"], r["losses"], r["ties"]) == (1, 0, 1)
    assert r["interval"] == [0, 100 / 3]
