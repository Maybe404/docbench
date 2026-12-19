import json
import time

from docbench_flow.service import TaskManager
from docbench_flow.tasks import TaskStore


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
    manager.executor.shutdown(wait=True)
    manager.store.close()

    reopened = TaskManager(parser, max_workers=1)
    assert reopened.store.get("run-abcdefgh")["status"] == "completed"
    reopened.executor.shutdown(wait=True)
    reopened.store.close()
