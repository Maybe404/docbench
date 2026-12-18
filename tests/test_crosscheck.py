import pytest

from lab import config, core
from lab.crosscheck import decide, judge
from tools.judge_audit import controls


def page(s):
    return dict(text=s, tables=[])


def ledger(a, b, c):
    return page(f"sheet lists {a} units. signed adjustment of {b} applies. final amount is {c}.")


def test_majority_can_be_wrong():
    wrong = ledger("101.00", "-9.00", "100.00")
    right = ledger("101.00", "-1.00", "100.00")
    t = decide([wrong, wrong, right])
    assert t["adjustment/0"]["source"] == 2
    assert t["total/0"]["action"] == "keep"
    t = decide([right, wrong, wrong])
    assert t["adjustment/0"]["action"] == "review"
    assert t["adjustment/0"]["source"] == 0


def test_abstain_for_conflicting_valid_totals():
    p = decide([ledger("10", "-1", "8"), ledger("10", "-1", "9"), ledger("10", "-2", "8")])
    assert {v["action"] for v in p.values()} == {"review"}


def test_date_without_overwriting_time():
    a = page("2024-02-30 at 01:05:00")
    b = page("2024-02-29 at 07:05:00")
    p = decide([a, a, b])
    assert p["date/0"]["action"] == "replace"
    assert p["time/0"]["action"] == "review"
    assert decide([a, b, page("2024-02-28")])["date/0"]["action"] == "review"


def test_unanimous_error_and_correct_control():
    a = page("SC-0001-O0I1 SC-0001-0011")
    b = page("SC-0001-0011 SC-0001-0011")
    d = judge([[a], [b], [b]])
    assert d["pages"][0]["code/1"]["action"] == "keep"
    counts = controls(d, [page("SC-0001-O0I1 SC-0001-O0I1")])
    assert (counts["vote_harm"], counts["wrong"], counts["corrupted"]) == (1, 1, 0)


def test_magpie_credential_only_on_loopback(home, monkeypatch):
    monkeypatch.delenv("DOCBENCH_MAGPIE_TOKEN", raising=False)
    p = home / "private" / "magpie.token"
    p.parent.mkdir(exist_ok=True)
    p.write_text("dummy")
    p.chmod(0o600)
    e = config.configure("magpie_qwen4")
    assert config.credential(e) == "dummy"
    with pytest.raises(core.Invalid):
        config.credential(dict(e, url="https://example.org/v1/chat/completions"))
