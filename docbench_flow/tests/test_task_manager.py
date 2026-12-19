import json
import time

import pytest

from docbench_flow.service import TaskManager
from docbench_flow.tasks import TaskStore
from docbench_flow.pipeline import public_result


class FakePipeline:
    def __init__(self, root):
        self.run_root = root
        root.mkdir()

    def run(self, source, engines, run_id):
        folder = self.run_root / run_id
        folder.mkdir()
        (folder / "result.json").write_text(json.dumps({"run_id": run_id, "engines": list(engines)}))
        return {"flow_version": "test"}


def test_manager_completes_and_reopens_persisted_queue(tmp_path):
    parser = FakePipeline(tmp_path / "runs")
    manager = TaskManager(parser, max_workers=1)
    source = tmp_path / "input.pdf"
    source.write_bytes(b"%PDF-1.7")
    manager.store.create(
        "run-abcdefgh",
        filename="input.pdf",
        input_path=source,
        engines=("paddle_vl_18",),
    )
    manager.enqueue("run-abcdefgh")
    for _ in range(50):
        if manager.store.get("run-abcdefgh")["status"] == "completed":
            break
        time.sleep(0.01)
    assert manager.store.get("run-abcdefgh")["status"] == "completed"
    manager.close()

    reopened = TaskManager(parser, max_workers=1)
    assert reopened.store.get("run-abcdefgh")["status"] == "completed"
    reopened.close()


def test_public_result_drops_raw_provider_payloads():
    result = {
        "candidates": {
            "engine": {"status": "ok", "prediction": {"pages": []}, "raw": [{"secret": "x"}]}
        },
        "decision": {"selected": ["engine"]},
    }
    safe = public_result(result)
    assert "prediction" not in safe["candidates"]["engine"]
    assert "raw" not in safe["candidates"]["engine"]
    assert result["candidates"]["engine"]["raw"]


def test_manager_uses_single_instance_lock(tmp_path):
    parser = FakePipeline(tmp_path / "runs")
    first = TaskManager(parser, max_workers=1)
    with pytest.raises(RuntimeError, match="已有实例"):
        TaskManager(parser, max_workers=1)
    first.close()


def test_manager_requeues_partial_judge_after_restart(tmp_path, monkeypatch):
    parser = FakePipeline(tmp_path / "runs")
    source = tmp_path / "input.pdf"
    source.write_bytes(b"%PDF-1.7")
    source_run = parser.run_root / "source-abcdefgh"
    source_run.mkdir()
    (source_run / "input.pdf").write_bytes(source.read_bytes())
    (source_run / "result.json").write_text(json.dumps({"run_id": "source-abcdefgh"}))
    judge_dir = source_run / "judge"
    judge_dir.mkdir()
    (judge_dir / "summary.json").write_text(json.dumps({"pages": 2, "valid": 1, "errors": 1}))

    manager = TaskManager(parser, max_workers=1)
    manager.store.create(
        "judge-abcdefgh",
        filename="input.pdf",
        input_path=source,
        engines=("magpie_qwen4",),
        task_type="judge",
        metadata={"source_run_id": "source-abcdefgh"},
        idempotency_key="judge:source-abcdefgh",
    )
    manager.store.update("judge-abcdefgh", status="running")
    manager.close()

    calls = []

    def fake_judge_run(run_dir, force=False):
        calls.append((run_dir, force))
        return {"pages": 2, "valid": 2, "errors": 0}

    import docbench_flow.judge as judge_module

    monkeypatch.setattr(judge_module, "judge_run", fake_judge_run)
    reopened = TaskManager(parser, max_workers=1)
    for _ in range(100):
        if reopened.store.get("judge-abcdefgh")["status"] == "completed":
            break
        time.sleep(0.01)
    assert calls and calls[0][1] is True
    assert reopened.store.get("judge-abcdefgh")["status"] == "completed"
    reopened.close()
