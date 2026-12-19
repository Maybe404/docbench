from pathlib import Path

from docbench_flow.tasks import TaskStore


def test_task_store_is_idempotent_and_recovers_active(tmp_path):
    store = TaskStore(tmp_path / "runs")
    first = store.create(
        "run-12345678",
        filename="a.pdf",
        input_path=tmp_path / "a.pdf",
        engines=("paddle_vl_18",),
        idempotency_key="same-request",
    )
    assert first["status"] == "queued"
    assert store.by_idempotency("same-request")["run_id"] == "run-12345678"
    store.update("run-12345678", status="running", attempts=1)
    assert [x["run_id"] for x in store.active()] == ["run-12345678"]
    assert store.count_active() == 1
    store.close()

    reopened = TaskStore(tmp_path / "runs")
    task = reopened.get("run-12345678")
    assert task["status"] == "running"
    assert task["engines"] == ["paddle_vl_18"]
    reopened.update("run-12345678", status="completed", result_path=str(Path("result.json")))
    assert reopened.count_active() == 0
    reopened.close()


def test_task_store_claim_is_atomic(tmp_path):
    store = TaskStore(tmp_path / "runs")
    store.create(
        "run-claim01",
        filename="a.pdf",
        input_path=tmp_path / "a.pdf",
        engines=("paddle_vl_18",),
    )
    assert store.claim("run-claim01") is True
    assert store.claim("run-claim01") is False
    assert store.get("run-claim01")["attempts"] == 1
    store.close()
