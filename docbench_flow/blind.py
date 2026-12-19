"""Freeze, run, and score an unseen complex-document blind batch.

The manifest is frozen before provider calls.  The answer key is kept in a
separate local file and is never sent to any provider or the Qwen judge.
"""

from __future__ import annotations

import argparse
import json
import random
import time
from collections import Counter
from pathlib import Path
from typing import Any

from lab.core import catalog, pair, sha
from tools.field_study import measure

from .judge import judge_run
from .pipeline import DEFAULT_ENGINES, Pipeline


ROOT = Path(__file__).resolve().parents[1]
BLIND_ROOT = ROOT / "docbench_flow" / "blind" / "v1"
MANIFEST = BLIND_ROOT / "manifest.json"
ANSWER_KEY = BLIND_ROOT / "answer-key.json"


def _previous_ids() -> set[str]:
    values = set()
    for folder in (ROOT / "datasets" / "complex300" / "input", ROOT / "datasets" / "pdf100" / "input", ROOT / "datasets" / "ledger30" / "input"):
        values.update(p.stem for p in folder.glob("*"))
    return values


def select_manifest(*, seed: int = 20261219, count: int = 24) -> dict[str, Any]:
    """Choose unseen, truth-bound documents with diverse difficult tags."""

    seal, rows = catalog("extended")
    excluded = _previous_ids()
    candidates = [
        row
        for row in rows.values()
        if row["id"] not in excluded and row["pages"] <= 3 and row["scope"] in ("full", "tables", "partial")
    ]
    rng = random.Random(seed)
    rng.shuffle(candidates)
    targets = [
        "table",
        "grid",
        "columns",
        "wrong-ocr",
        "photo",
        "tilt",
        "mixed",
        "low",
        "multipage",
        "native",
    ]
    picked: list[dict[str, Any]] = []
    groups: set[str] = set()
    # Pick one row per source group, cycling through tags so the test does not
    # become a variant test of one generated template.
    for target in targets:
        for row in candidates:
            if len(picked) >= count or row["group"] in groups or target not in row["tags"]:
                continue
            picked.append(row)
            groups.add(row["group"])
            break
    for row in candidates:
        if len(picked) >= count:
            break
        if row["group"] not in groups:
            picked.append(row)
            groups.add(row["group"])
    if len(picked) < count:
        raise RuntimeError(f"无法选择 {count} 份独立样本，只找到 {len(picked)} 份")
    picked.sort(key=lambda x: x["id"])
    records = []
    answers = {}
    for row in picked:
        source, truth = pair(row)
        records.append(
            {
                "id": row["id"],
                "pack": "extended",
                "input": str(ROOT / "datasets" / "extended" / "input" / f"{row['id']}.pdf"),
                "input_sha256": row["sha256"],
                "truth_sha256": row["truth_sha256"],
                "pages": row["pages"],
                "scope": row["scope"],
                "group": row["group"],
                "track": row["track"],
                "variant": row["variant"],
                "tags": row["tags"],
            }
        )
        answers[row["id"]] = truth
    BLIND_ROOT.mkdir(parents=True, exist_ok=True)
    manifest = {
        "version": 1,
        "name": "extended-unseen-complex-v1",
        "seed": seed,
        "selection_policy": "extended rows excluding complex300, pdf100 and ledger30, max 3 pages, unique source group",
        "frozen_at": time.time(),
        "dataset_seal": seal["sha256"],
        "documents": records,
    }
    # Refuse accidental mutation once the blind cohort has been frozen.
    encoded = json.dumps(manifest, ensure_ascii=False, indent=2)
    if MANIFEST.exists() and MANIFEST.read_text() != encoded:
        raise RuntimeError("盲测清单已冻结，禁止覆盖")
    MANIFEST.write_text(encoded)
    answer_text = json.dumps(
        {"manifest_sha256": sha(encoded.encode()), "answers": answers}, ensure_ascii=False, indent=2
    )
    if ANSWER_KEY.exists() and ANSWER_KEY.read_text() != answer_text:
        raise RuntimeError("盲测答案已冻结，禁止覆盖")
    ANSWER_KEY.write_text(answer_text)
    return manifest


def _page_item(page: dict[str, Any], number: int, seconds: float = 0, *, failed: bool = False) -> dict[str, Any]:
    literal = page.get("literal", page.get("text", "")) if isinstance(page, dict) else ""
    warnings = list(page.get("warnings", [])) if isinstance(page, dict) else ["页对象无效"]
    return {
        "number": number,
        "markdown": literal if isinstance(literal, str) else str(literal),
        "single": literal if isinstance(literal, str) else str(literal),
        "complete": not failed and not any("incomplete" in str(x) or "失败" in str(x) for x in warnings),
        "warnings": warnings,
        "seconds": seconds,
    }


def _candidate_item(candidate: dict[str, Any], expected_pages: int) -> dict[str, Any]:
    pages = candidate.get("prediction", {}).get("pages", [])
    return {
        "id": candidate.get("engine", "candidate"),
        "pages": [
            _page_item(
                page,
                i + 1,
                candidate.get("elapsed", 0) / max(len(pages), 1),
                failed=i >= len(pages) or candidate.get("status") == "failed",
            )
            for i, page in enumerate(pages)
        ]
        + [
            _page_item({}, i + 1, failed=True)
            for i in range(len(pages), expected_pages)
        ],
        "post_seconds": 0,
    }


def _flow_item(result: dict[str, Any]) -> dict[str, Any]:
    pages = result.get("final_prediction", {}).get("pages", [])
    return {
        "id": result.get("run_id", "flow"),
        "pages": [_page_item(page, i + 1, failed=not isinstance(page, dict)) for i, page in enumerate(pages)],
        "post_seconds": 0,
    }


def _page_quality(item: dict[str, Any], measure_result: dict[str, Any], page: int) -> bool:
    stats = measure_result.get("pages", [])
    if page <= len(stats) and "exact" in stats[page - 1]:
        return bool(stats[page - 1]["exact"]) and not any(x[0] == page for x in measure_result.get("warnings", []))
    if measure_result.get("checks"):
        checks = [x for x in measure_result["checks"] if x["page"] == page and x["ok"] is not None]
        return bool(checks) and all(x["ok"] for x in checks)
    errors = [x for x in measure_result.get("errors", []) if x.get("page") == page]
    return not errors and bool(item.get("pages", [])[page - 1].get("complete", False))


def _compare_checks(primary: dict[str, Any], flow: dict[str, Any]) -> dict[str, int]:
    a = {(x["page"], x["id"]): x["ok"] for x in primary.get("checks", []) if x["ok"] is not None}
    b = {(x["page"], x["id"]): x["ok"] for x in flow.get("checks", []) if x["ok"] is not None}
    keys = sorted(a.keys() | b.keys())
    return {
        "evaluated": len(keys),
        "rescued": sum(a.get(k) is False and b.get(k) is True for k in keys),
        "damaged": sum(a.get(k) is True and b.get(k) is False for k in keys),
        "unchanged_correct": sum(a.get(k) is True and b.get(k) is True for k in keys),
        "unchanged_wrong": sum(a.get(k) is False and b.get(k) is False for k in keys),
    }


def _rescue_stats(primary_item: dict[str, Any], flow_item: dict[str, Any], truth: dict[str, Any]) -> dict[str, Any]:
    primary = measure(primary_item, truth, [])
    flow = measure(flow_item, truth, [])
    pages = max(len(truth.get("pages", [])), len(primary_item.get("pages", [])), len(flow_item.get("pages", [])))
    page_pairs = []
    for page in range(1, pages + 1):
        a = _page_quality(primary_item, primary, page)
        b = _page_quality(flow_item, flow, page)
        page_pairs.append({"page": page, "primary": a, "flow": b})
    return {
        "primary": primary,
        "flow": flow,
        "page_rescued": sum(not x["primary"] and x["flow"] for x in page_pairs),
        "page_damaged": sum(x["primary"] and not x["flow"] for x in page_pairs),
        "page_unchanged_correct": sum(x["primary"] and x["flow"] for x in page_pairs),
        "page_unchanged_wrong": sum(not x["primary"] and not x["flow"] for x in page_pairs),
        "page_pairs": page_pairs,
        "checks": _compare_checks(primary, flow),
    }


def score_blind(manifest: dict[str, Any], run_map: dict[str, str], *, judge: bool = True) -> dict[str, Any]:
    answers = json.loads(ANSWER_KEY.read_text())["answers"]
    output: dict[str, Any] = {"manifest": manifest, "runs": run_map, "documents": {}, "summary": {}}
    totals = Counter()
    for row in manifest["documents"]:
        run_id = run_map[row["id"]]
        run_dir = ROOT / "docbench_flow" / "runs" / run_id
        result = json.loads((run_dir / "result.json").read_text())
        truth = answers[row["id"]]
        candidate_scores = {}
        for name, candidate in result["candidates"].items():
            item = _candidate_item(candidate, row["pages"])
            candidate_scores[name] = measure(item, truth, [])
        flow_item = _flow_item(result)
        flow_score = measure(flow_item, truth, [])
        rescue = _rescue_stats(_candidate_item(result["candidates"]["paddle_vl_18"], row["pages"]), flow_item, truth)
        entry = {
            "run_id": run_id,
            "id": row["id"],
            "tags": row["tags"],
            "candidates": {k: {"status": v["status"], "counts": v["counts"], "rates": __import__("lab.score", fromlist=["rates"]).rates(v["counts"])} for k, v in candidate_scores.items()},
            "flow": {"counts": flow_score["counts"], "rates": __import__("lab.score", fromlist=["rates"]).rates(flow_score["counts"])},
            "rescue": {k: v for k, v in rescue.items() if k not in ("primary", "flow", "page_pairs")},
            "decision": result.get("decision", {}),
        }
        if judge:
            judge_summary = judge_run(run_dir)
            records = [json.loads(p.read_text()) for p in sorted((run_dir / "judge").glob("page-*.json"))]
            judge_item = {"pages": []}
            for record in records:
                choice = record["result"].get("choice")
                engine = record["labels"].get(choice)
                page_list = result["candidates"].get(engine, {}).get("prediction", {}).get("pages", []) if engine else []
                page = page_list[record["page"] - 1] if engine and record["page"] <= len(page_list) else {}
                judge_item["pages"].append(_page_item(page, record["page"], failed=engine is None))
            judge_item["pages"].sort(key=lambda x: x["number"])
            judge_score = measure(judge_item, truth, [])
            primary_item = _candidate_item(result["candidates"]["paddle_vl_18"], row["pages"])
            primary_score = measure(primary_item, truth, [])
            pairs = []
            for page in range(1, row["pages"] + 1):
                p_ok = _page_quality(primary_item, primary_score, page)
                j_ok = _page_quality(judge_item, judge_score, page)
                pairs.append({"page": page, "primary": p_ok, "judge": j_ok})
            entry["judge"] = {
                "summary": judge_summary,
                "counts": judge_score["counts"],
                "rates": __import__("lab.score", fromlist=["rates"]).rates(judge_score["counts"]),
                "rescued": sum(not x["primary"] and x["judge"] for x in pairs),
                "damaged": sum(x["primary"] and not x["judge"] for x in pairs),
                "review": sum(r["result"].get("choice") == "REVIEW" for r in records),
            }
        output["documents"][row["id"]] = entry
        totals.update(
            {
                "documents": 1,
                "flow_page_rescued": rescue["page_rescued"],
                "flow_page_damaged": rescue["page_damaged"],
                "flow_check_rescued": rescue["checks"]["rescued"],
                "flow_check_damaged": rescue["checks"]["damaged"],
            }
        )
        if "judge" in entry:
            totals["judge_page_rescued"] += entry["judge"]["rescued"]
            totals["judge_page_damaged"] += entry["judge"]["damaged"]
            totals["judge_review_pages"] += entry["judge"]["review"]
    output["summary"] = dict(totals)
    (BLIND_ROOT / "report.json").write_text(json.dumps(output, ensure_ascii=False, indent=2))
    return output


def run_blind(manifest: dict[str, Any], *, engines: tuple[str, ...] = DEFAULT_ENGINES, with_judge: bool = True) -> dict[str, Any]:
    pipeline = Pipeline()
    run_map: dict[str, str] = {}
    for row in manifest["documents"]:
        run_record = BLIND_ROOT / "runs" / f"{row['id']}.json"
        run_record.parent.mkdir(parents=True, exist_ok=True)
        if run_record.is_file():
            saved = json.loads(run_record.read_text())
            if (ROOT / "docbench_flow" / "runs" / saved.get("run_id", "") / "result.json").is_file():
                run_map[row["id"]] = saved["run_id"]
                continue
        result = pipeline.run(Path(row["input"]), engines=engines)
        run_map[row["id"]] = result["run_id"]
        run_record.write_text(json.dumps({"id": row["id"], "run_id": result["run_id"], "engines": list(engines)}, ensure_ascii=False, indent=2))
        print(row["id"], result["run_id"], result["decision"]["summary"])
    return score_blind(manifest, run_map, judge=with_judge)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("freeze", "run", "score"))
    parser.add_argument("--no-judge", action="store_true")
    args = parser.parse_args()
    manifest = select_manifest() if args.command == "freeze" else json.loads(MANIFEST.read_text())
    if args.command == "freeze":
        print(json.dumps({"documents": len(manifest["documents"]), "manifest": str(MANIFEST)}, ensure_ascii=False, indent=2))
    elif args.command == "run":
        report = run_blind(manifest, with_judge=not args.no_judge)
        print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    else:
        run_map = {p.stem: json.loads(p.read_text())["run_id"] for p in (BLIND_ROOT / "runs").glob("*.json")}
        report = score_blind(manifest, run_map, judge=not args.no_judge)
        print(json.dumps(report["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
