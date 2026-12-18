import shutil

import pytest

from lab import service as svc
from lab.core import Invalid, build, catalog, dump, read, save, sha
from lab.jobs import create, execute, location, select
from lab.media import render
from tools.verify import validate


@pytest.mark.parametrize("engine", ["mupdf", "mupdf_grid", "pypdf", "pdfium"])
def test_real_docs(home, engine):
    r = create(
        "starter", engine, ids=["s00000-native", "s00001-native", "s00000-scan", "s00000-wrong-ocr"]
    )
    o = execute(r)
    assert o["status"] == "completed"
    assert o["summary"]["files"] == 4 and o["summary"]["groups"] == 2
    assert o["summary"]["status"] == {"ok": 3, "empty": 1}
    assert svc.replay(r) == 4
    for k in ("content", "numbers", "strict", "literal"):
        ref = svc.diff_view(r, "s00000-native", 1, k)
        if k in ("content", "numbers"):
            assert ref["items"] == []
    assert svc.results(r)["s00000-wrong-ocr"]["rates"]["numbers"] < 1
    if engine == "mupdf_grid":
        assert svc.results(r)["s00001-native"]["rates"]["cell"] == 1
    assert b"input_sha256" not in svc.raw_result(r, "s00000-native", 1)
    assert b"s00000-scan" in svc.artifact(r, "results.csv")
    assert "s00001-native" in svc.results(r)
    with pytest.raises(Invalid):
        execute(r, True, True)


def test_recover_without_repeating(home):
    r = create("starter", "mupdf", limit=2)
    (location(r) / "STOP").touch()
    o = execute(r)
    assert o["status"] == "paused" and not o["summary"]["files"]
    assert execute(r, resume=True)["status"] == "completed"
    assert svc.replay(r) == 2


def test_unknown_data_without_reference(home):
    data = (home / "datasets/starter/input/s00000-native.pdf").read_bytes()
    pack = svc.upload(data, "../my file.pdf")
    assert validate(pack, home / "datasets")["checked"] == 1
    x = execute(create(pack, "pdfium"))["summary"]
    assert x["files"] == 1 and not x["counts"] and all(v is None for v in x["rates"].values())
    with pytest.raises(Invalid):
        svc.upload(data, "x.pdf", b"abc")
    with pytest.raises(Invalid):
        svc.upload(data, "x.pdf", b"a\fb", reviewed=True, truth_name="f.txt")
    with pytest.raises(Invalid):
        svc.upload(
            data, "x.pdf", b'{"scope":"full","input_sha256":"XXX"}', reviewed=True, truth_name="f.json"
        )
    with pytest.raises(Invalid):
        svc.upload(b"garbage", "x.pdf")
    truth = read(home / "datasets/starter/truth/s00000-native.json")
    pack = svc.upload(data, "x.pdf", dump(truth), reviewed=True, truth_name="f.json")
    assert execute(create(pack, "mupdf"))["summary"]["rates"]["content"] == 1


def test_manifest_and_order(home):
    seal, rows = catalog("starter")
    a = select(rows, track="native", tag="text-only", limit=4, seed=101)
    assert a == select(
        dict(reversed(list(rows.items()))), track="native", tag="text-only", limit=4, seed=101
    )
    assert all(r["track"] == "native" and "table" not in r["tags"] for r in a)
    with pytest.raises(Invalid):
        select(rows, ids=[a[0]["id"]] * 2)
    with pytest.raises(Invalid):
        create("starter", "pdfium", limit=1, expected_selection="bad")
    with pytest.raises(Invalid):
        create("starter", "pdfium", limit=1, revision="bad")
    with pytest.raises(Invalid):
        catalog("../starter")
    path = home / "datasets/starter/manifest.jsonl"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(Invalid):
        catalog("starter")


@pytest.mark.parametrize("part", ["input", "truth", "plan", "seal"])
def test_no_scoring_of_unbound_data(home, part):
    r = create("starter", "mupdf", ids=["s00000-native", "s00001-native"])
    if part == "plan":
        path = location(r) / "plan.json"
        path.write_bytes(path.read_bytes() + b" ")
        with pytest.raises(Invalid):
            execute(r)
        return
    if part == "seal":
        path = home / "datasets/starter/seal.json"
        path.write_bytes(path.read_bytes() + b" ")
    else:
        ext = "json" if part == "truth" else "pdf"
        path = home / "datasets/starter" / part
        shutil.copyfile(path / ("s00000-native." + ext), path / ("s00001-native." + ext))
    record = execute(r)
    assert record["status"] == "invalid" and not record["summary"]["files"]
    with pytest.raises(Invalid):
        svc.load_report(r)


@pytest.mark.parametrize(
    "part", ["raw-0001.bin", "evaluation.json", "prediction.json", "record.json", "rows.json"]
)
def test_artifact_corruption(home, part):
    run = create("starter", "mupdf", limit=1)
    execute(run)
    path = next(location(run).rglob(part))
    path.write_bytes(b"{}")
    with pytest.raises((Invalid, KeyError)):
        svc.replay(run)


def test_offline(home):
    dst = home / "predictions/starter"
    dst.mkdir(parents=True)
    uid = "s00000-native"
    t = read(home / "datasets/starter/truth" / f"{uid}.json")
    save(dst / f"{uid}.json", dict(pages=["wrong"], id="wrong", input_sha256=t["input_sha256"]))
    assert execute(create("starter", "offline", ids=[uid]))["summary"]["status"] == {"failed": 1}
    save(dst / f"{uid}.json", t)
    assert execute(create("starter", "offline", ids=[uid]))["summary"]["status"] == {"failed": 1}
    save(dst / f"{uid}.json", dict(pages=t["pages"], id=uid, input_sha256=t["input_sha256"]))
    assert execute(create("starter", "offline", ids=[uid]))["summary"]["rates"]["full"] == 1


def test_compare_requires_exact_selection(home):
    a = create("starter", "mupdf", limit=1)
    b = create("starter", "pypdf", limit=1)
    c = create("starter", "pdfium", limit=1, seed=3)
    for k in [a, b, c]:
        execute(k)
    assert svc.compare(a, b)["a"]["total"] == 1
    with pytest.raises(Invalid):
        svc.compare(a, c)


def test_compare_different_builds_requires_both_replays(home, monkeypatch):
    from lab import jobs

    a = create("starter", "mupdf", limit=1)
    execute(a)
    runtime = jobs.runtime()
    runtime["code"]["another_module.py"] = "1" * 64
    monkeypatch.setattr(jobs, "runtime", lambda: runtime)
    b = create("starter", "pypdf", limit=1)
    execute(b)
    comparison = svc.compare(a, b)
    assert comparison["rechecked"] and len(comparison["replay_code_sha256"]) == 64
    for changed in (a, b):
        record, folder = svc.record_for(changed, read(location(changed) / "rows.json")[0]["id"])
        raw = folder / record["raw"][0]["name"]
        original = raw.read_bytes()
        raw.write_bytes(b"corrupt")
        with pytest.raises(Invalid):
            svc.compare(a, b)
        raw.write_bytes(original)


def test_two_renderers_and_missing_page(home):
    b = (home / "datasets/starter/input/s00008-native.pdf").read_bytes()
    for engine in ("mupdf", "pdfium"):
        first = render(b, "pdf", 1, 72, True, engine)
        other = render(b, "pdf", 2, 72, True, engine)
        assert first.startswith(b"\x89PNG") and sha(first) != sha(other)
        with pytest.raises(Invalid):
            render(b, "pdf", 4, 72, True, engine)


def test_pack_no_dangling_refs(home):
    assert validate("starter", home / "datasets")["stats"]["self_test"] == 120
    with pytest.raises(Invalid):
        with build("duplicate", "test", {}) as builder:
            for uid in ("a", "b"):
                builder.add(
                    uid,
                    b"%PDF-same",
                    "pdf",
                    {"scope": "none", "pages": [{"number": 1}]},
                    track="native",
                    tags=[],
                    source="x",
                    n=1,
                    group="1",
                )
    assert not (home / "datasets/duplicate").exists()
