import pytest

from lab.core import Invalid, catalog, dump, read, sha
from tools.exchange import batch, export_inputs


def test_exchange(home):
    folder = home / "sealed"
    assert export_inputs("starter", folder, limit=2) == 2
    assert len(list(folder.iterdir())) == 3
    records = read(folder / "inputs.json")
    for record in records:
        assert (
            "truth" not in record
            and sha((folder / record["input"]).read_bytes()) == record["input_sha256"]
        )
        record["truth"] = record["id"] + ".json"
        data = (home / "datasets/starter/truth" / record["truth"]).read_bytes()
        (folder / record["truth"]).write_bytes(data)
        record.update(reviewed=True, truth_sha256=sha(data))
    m = folder / "manifest.jsonl"
    m.write_bytes(b"\n".join(map(dump, records)))
    assert batch("roundtrip", m) == 2
    assert catalog("roundtrip")[0]["count"] == 2
    records[0]["truth"] = records[1]["truth"]
    records[0]["truth_sha256"] = records[1]["truth_sha256"]
    m.write_bytes(b"\n".join(map(dump, records)))
    with pytest.raises(Invalid):
        batch("wrong", m)
    assert not (home / "datasets/wrong").exists()


def test_local_review_adjudication(home):
    from lab.core import pair, save
    from tools.review import freeze, project

    files = home / "private"
    files.mkdir()
    f = files / "test.pdf"
    f.write_bytes((home / "datasets/starter/input/s00000-native.pdf").read_bytes())
    review = home / "review"
    assert project(files, review) == 1
    item = read(review / "documents.json")[0]
    p = item["id"] + ".json"
    with pytest.raises(Invalid):
        freeze(review, "myset")
    a = read(review / "a" / p)
    a["reviewed"] = True
    a["pages"][0]["text"] = "原文 100"
    save(review / "a" / p, a)
    b = read(review / "b" / p)
    b["reviewed"] = True
    b["pages"][0]["text"] = "原文 101"
    save(review / "b" / p, b)
    with pytest.raises(Invalid):
        freeze(review, "myset")
    conflict = read(review / "conflicts.json")[0]
    assert conflict["pages"] == [1]
    save(review / "decisions" / p, dict(a, a=conflict["a"], b=conflict["b"], reason="原件末尾为 100"))
    b["pages"][0]["text"] = "修改"
    save(review / "b" / p, b)
    with pytest.raises(Invalid):
        freeze(review, "myset")
    b["pages"][0]["text"] = "原文 101"
    save(review / "b" / p, b)
    assert freeze(review, "myset") == 1
    r = next(iter(catalog("myset")[1].values()))
    assert pair(r)[1]["review"]["mode"] == "adjudicated"


def test_matrix_and_group_bootstrap(home):
    from tools.matrix import evaluate
    from tools.paired import analyze

    jobs = evaluate("starter", ["mupdf", "mupdf_flow"], home / "cmp", track="native", tag="text-only")
    assert jobs["files"] == 11
    left, right = [x["id"] for x in jobs["runs"]]
    summary, rows = analyze(left, right, "full", rounds=250)
    assert len(rows) == 11 and summary["groups"] < len(rows)
    assert summary["bootstrap_95"] and summary["score_a"] > summary["score_b"]
    assert analyze(left, right, "full", rounds=250) == (summary, rows)
    assert analyze(left, right, "content", rounds=200, tag="columns")[0]["included"] == 4
    with pytest.raises(Invalid):
        analyze(left, right, "cell")
