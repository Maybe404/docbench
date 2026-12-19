import json

import pymupdf

from docbench_flow import pipeline as flow_pipeline
from lab.config import fingerprint
from lab import core


def test_pipeline_reuses_completed_engine_artifact_after_interruption(tmp_path, monkeypatch):
    source = tmp_path / "input.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(source)
    doc.close()
    calls = []
    engine_cfg = {"kind": "text", "params": {}, "version": "test"}

    def fake_run_engine(path, digest, pages, engine_id, run_dir):
        calls.append(engine_id)
        return {
            "engine": engine_id,
            "status": "ok",
            "elapsed": 0,
            "prediction": {"paginated": True, "pages": [{"number": 1, "text": "x", "tables": []}]},
            "error": "",
            "raw": [],
            "config_fingerprint": fingerprint(engine_cfg),
            "config_version": "test",
        }

    monkeypatch.setattr(flow_pipeline, "_run_engine", fake_run_engine)
    monkeypatch.setattr(
        flow_pipeline,
        "_configured_engine",
        lambda _name: engine_cfg,
    )
    parser = flow_pipeline.Pipeline(tmp_path / "runs")
    first = parser.run(source, engines=("fake",), run_id="resume-abcdefgh")
    assert calls == ["fake"]
    (tmp_path / "runs" / "resume-abcdefgh" / "result.json").unlink()
    second = parser.run(source, engines=("fake",), run_id="resume-abcdefgh")
    assert calls == ["fake"]
    assert second["run_id"] == first["run_id"]
    assert json.loads((tmp_path / "runs" / "resume-abcdefgh" / "candidates" / "fake.json").read_text())["status"] == "ok"


def test_visual_page_cache_requires_matching_fingerprint(tmp_path, monkeypatch):
    source = tmp_path / "input.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.new_page()
    doc.save(source)
    doc.close()
    calls = []

    def fake_worker(path, digest, pages, engine, folder):
        calls.append(engine["params"].get("prompt"))
        folder.mkdir(parents=True, exist_ok=True)
        core.save(folder / "prediction.json", {"paginated": True, "pages": [{"number": 1, "text": calls[-1], "tables": []}]})
        return {"ok": True, "raw": []}

    monkeypatch.setattr(flow_pipeline, "_worker", fake_worker)
    data = source.read_bytes()
    run_dir = tmp_path / "run"
    engine_a = {"kind": "vision", "params": {"prompt": "A"}, "version": "test"}
    engine_b = {"kind": "vision", "params": {"prompt": "B"}, "version": "test"}
    flow_pipeline._run_vision_pages(source, core.sha(data), 2, engine_a, "fakevision", run_dir, reuse_cache=True)
    flow_pipeline._run_vision_pages(source, core.sha(data), 2, engine_b, "fakevision", run_dir, reuse_cache=True)
    assert calls == ["A", "A", "B", "B"]
