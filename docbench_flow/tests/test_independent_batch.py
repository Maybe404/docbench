import json

from docbench_flow.independent_batch import _cost_for_run


def test_cost_summary_reads_nested_raw_usage_without_prices(tmp_path):
    run_dir = tmp_path / "run"
    raw_dir = run_dir / "engines" / "magpie_qwen4" / "page-0001"
    raw_dir.mkdir(parents=True)
    payload = {
        "usage": {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14},
        "choices": [],
    }
    raw_path = raw_dir / "raw-0001.bin"
    raw_path.write_text(json.dumps(payload), encoding="utf-8")
    judge_dir = run_dir / "judge"
    judge_dir.mkdir()
    (judge_dir / "page-0001.json").write_text(
        json.dumps({"elapsed": 0.5, "raw": payload}), encoding="utf-8"
    )
    result = {
        "candidates": {
            "magpie_qwen4": {
                "elapsed": 1.25,
                "raw": [{"name": "raw-0001.bin", "size": raw_path.stat().st_size}],
            }
        }
    }
    summary = _cost_for_run(run_dir, result)
    assert summary["requests"]["magpie_qwen4"] == 1
    assert summary["tokens"]["magpie_qwen4"]["total_tokens"] == 14
    assert summary["requests"]["qwen4_judge"] == 1
    assert summary["elapsed_seconds"]["qwen4_judge"] == 0.5
    assert summary["price_status"] == "unknown"
