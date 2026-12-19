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
from lab.formats import canonical
from lab.score import NUMBER, rates, score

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


def _previous_signatures() -> tuple[set[str], set[str]]:
    groups: set[str] = set()
    truths: set[str] = set()
    for pack in ("complex300", "pdf100", "ledger30"):
        try:
            _seal, rows = catalog(pack)
        except (FileNotFoundError, KeyError):
            continue
        groups.update(row["group"] for row in rows.values())
        truths.update(row["truth_sha256"] for row in rows.values())
    return groups, truths


def select_manifest(*, seed: int = 20261219, count: int = 24) -> dict[str, Any]:
    """Choose unseen, truth-bound documents with diverse difficult tags."""

    seal, rows = catalog("extended")
    excluded = _previous_ids()
    excluded_groups, excluded_truths = _previous_signatures()
    candidates = [
        row
        for row in rows.values()
        if row["id"] not in excluded
        and row["group"] not in excluded_groups
        and row["truth_sha256"] not in excluded_truths
        and row["pages"] <= 3
        and row["scope"] in ("full", "tables", "partial")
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
        "selection_policy": "extended rows excluding prior IDs, source groups and truth hashes from complex300/pdf100/ledger30, max 3 pages, unique source group",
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


def _safe_measure(item: dict[str, Any], truth: dict[str, Any]) -> dict[str, Any]:
    """Run the official scorer without applying the ledger30-only diagnostic."""

    pages = item.get("pages", [])
    failed = [p["number"] for p in pages if not p.get("complete", False)]
    pred = canonical([p.get("markdown", "") for p in pages], "markdown") if pages else {"paginated": True, "pages": []}
    has_output = any(p["text"].strip() or p["tables"] for p in pred["pages"])
    status = "failed" if failed and not has_output else "partial" if failed else "empty" if not has_output else "ok"
    assessment = score(truth, pred, status == "failed")
    return {
        "status": status,
        "counts": assessment["counts"],
        "checks": assessment["checks"],
        "errors": assessment["errors"],
        "pages": assessment["pages"],
        "cut": failed,
        "seconds": item.get("post_seconds", 0) + sum(p.get("seconds", 0) for p in pages),
        "warnings": [(p["number"], p.get("warnings", [])) for p in pred["pages"] if p.get("warnings")],
    }


def _candidate_item(candidate: dict[str, Any], expected_pages: int) -> dict[str, Any]:
    pages = candidate.get("prediction", {}).get("pages", [])
    def failed_page(index: int, page: Any) -> bool:
        if index >= len(pages):
            return True
        if candidate.get("status") != "failed":
            return False
        return not isinstance(page, dict) or not (page.get("text", "").strip() or page.get("tables"))

    return {
        "id": candidate.get("engine", "candidate"),
        "pages": [
            _page_item(
                page,
                i + 1,
                candidate.get("elapsed", 0) / max(len(pages), 1),
                failed=failed_page(i, page),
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


def _page_quality(item: dict[str, Any], measure_result: dict[str, Any], page: int, truth: dict[str, Any]) -> bool:
    pages = item.get("pages", [])
    if page < 1 or page > len(pages):
        return False
    if not pages[page - 1].get("complete", False):
        return False
    stats = measure_result.get("pages", [])
    if page <= len(stats) and "exact" in stats[page - 1]:
        if not stats[page - 1]["exact"] or any(x[0] == page for x in measure_result.get("warnings", [])):
            return False
        expected = truth.get("pages", [])[page - 1] if page <= len(truth.get("pages", [])) else {}
        actual = pages[page - 1].get("single", pages[page - 1].get("markdown", ""))
        projected = canonical([actual], "markdown")["pages"][0].get("text", "")
        if NUMBER.findall(expected.get("text", "")) != NUMBER.findall(projected):
            return False
        return not any(x.get("page") == page for x in measure_result.get("errors", []))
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


def _judge_records(run_dir: Path, page_count: int) -> list[dict[str, Any]]:
    """Use the first valid judgment per page and keep invalid attempts auditable."""
    judge_dir = run_dir / "judge"
    records: list[dict[str, Any]] = []
    for page in range(1, page_count + 1):
        attempts = sorted((judge_dir / "attempts").glob(f"page-{page:04}.attempt-*.json"))
        target = judge_dir / f"page-{page:04}.json"
        candidates = attempts + ([target] if target.is_file() else [])
        loaded = [json.loads(path.read_text()) for path in candidates]
        chosen = next((record for record in loaded if record.get("result", {}).get("valid")), None)
        if chosen is None and loaded:
            chosen = loaded[-1]
        if chosen is not None:
            records.append(chosen)
    return records


def _rescue_stats(primary_item: dict[str, Any], flow_item: dict[str, Any], truth: dict[str, Any]) -> dict[str, Any]:
    primary = _safe_measure(primary_item, truth)
    flow = _safe_measure(flow_item, truth)
    pages = max(len(truth.get("pages", [])), len(primary_item.get("pages", [])), len(flow_item.get("pages", [])))
    page_pairs = []
    for page in range(1, pages + 1):
        a = _page_quality(primary_item, primary, page, truth)
        b = _page_quality(flow_item, flow, page, truth)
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


def _add_flow_auto_stats(stats: dict[str, Any], review_pages: set[int]) -> dict[str, Any]:
    """Separate provisional selections on review pages from automatic output."""
    pairs = [x for x in stats.get("page_pairs", []) if x["page"] not in review_pages]
    stats["flow_review_pages"] = len(review_pages)
    stats["auto_page_rescued"] = sum(not x["primary"] and x["flow"] for x in pairs)
    stats["auto_page_damaged"] = sum(x["primary"] and not x["flow"] for x in pairs)
    stats["auto_page_ok"] = sum(x["flow"] for x in pairs)
    stats["provisional_page_rescued"] = stats.get("page_rescued", 0)
    stats["provisional_page_damaged"] = stats.get("page_damaged", 0)
    return stats


def _add_judge_auto_stats(stats: dict[str, Any], review_pages: set[int]) -> dict[str, Any]:
    pairs = [x for x in stats.get("page_pairs", []) if x["page"] not in review_pages]
    stats["auto_page_rescued"] = sum(not x["primary"] and x["flow"] for x in pairs)
    stats["auto_page_damaged"] = sum(x["primary"] and not x["flow"] for x in pairs)
    stats["auto_page_ok"] = sum(x["flow"] for x in pairs)
    return stats


def score_blind(
    manifest: dict[str, Any],
    run_map: dict[str, str],
    *,
    judge: bool = True,
    output_path: Path | None = None,
) -> dict[str, Any]:
    answers = json.loads(ANSWER_KEY.read_text())["answers"]
    output: dict[str, Any] = {"manifest": manifest, "runs": run_map, "documents": {}, "aggregate": {}, "summary": {}}
    totals = Counter()
    aggregate: dict[str, Counter] = {}
    for row in manifest["documents"]:
        run_id = run_map[row["id"]]
        run_dir = ROOT / "docbench_flow" / "runs" / run_id
        result = json.loads((run_dir / "result.json").read_text())
        truth = answers[row["id"]]
        candidate_scores = {}
        for name, candidate in result["candidates"].items():
            item = _candidate_item(candidate, row["pages"])
            candidate_scores[name] = _safe_measure(item, truth)
            aggregate.setdefault(name, Counter()).update(candidate_scores[name]["counts"])
        flow_item = _flow_item(result)
        flow_score = _safe_measure(flow_item, truth)
        aggregate.setdefault("flow", Counter()).update(flow_score["counts"])
        primary_name = result.get("decision", {}).get("primary", "paddle_vl_18")
        primary_candidate = result["candidates"].get(primary_name) or next(iter(result["candidates"].values()))
        review_pages = {int(x["page"]) for x in result.get("decision", {}).get("reviews", []) if x.get("page")}
        rescue = _add_flow_auto_stats(
            _rescue_stats(_candidate_item(primary_candidate, row["pages"]), flow_item, truth), review_pages
        )
        per_engine_rescue = {
            name: _add_flow_auto_stats(
                _rescue_stats(_candidate_item(candidate, row["pages"]), flow_item, truth), review_pages
            )
            for name, candidate in result["candidates"].items()
        }
        entry = {
            "run_id": run_id,
            "id": row["id"],
            "tags": row["tags"],
            "candidates": {k: {"status": v["status"], "counts": v["counts"], "rates": rates(v["counts"])} for k, v in candidate_scores.items()},
            "flow": {"counts": flow_score["counts"], "rates": rates(flow_score["counts"])},
            "rescue": {k: v for k, v in rescue.items() if k not in ("primary", "flow", "page_pairs")},
            "rescue_by_engine": {
                name: {k: v for k, v in stats.items() if k not in ("primary", "flow", "page_pairs")}
                for name, stats in per_engine_rescue.items()
            },
            "decision": result.get("decision", {}),
        }
        cached_judge_records = _judge_records(run_dir, row["pages"])
        if judge:
            judge_summary = judge_run(run_dir)
            records = _judge_records(run_dir, row["pages"])
        else:
            records = cached_judge_records
            summary_path = run_dir / "judge" / "summary.json"
            if records and summary_path.is_file():
                try:
                    judge_summary = json.loads(summary_path.read_text()) | {"offline_cached": True}
                except json.JSONDecodeError:
                    judge_summary = {"offline_cached": True, "pages": len(records)}
            else:
                judge_summary = {"offline_cached": True, "pages": len(records)}
        if records:
            judge_item = {"pages": []}
            for record in records:
                choice = record["result"].get("choice")
                engine = record["labels"].get(choice)
                page_list = result["candidates"].get(engine, {}).get("prediction", {}).get("pages", []) if engine else []
                page = page_list[record["page"] - 1] if engine and record["page"] <= len(page_list) else {}
                judge_item["pages"].append(_page_item(page, record["page"], failed=engine is None))
            judge_item["pages"].sort(key=lambda x: x["number"])
            judge_score = _safe_measure(judge_item, truth)
            aggregate.setdefault("judge", Counter()).update(judge_score["counts"])
            primary_item = _candidate_item(primary_candidate, row["pages"])
            primary_score = _safe_measure(primary_item, truth)
            pairs = []
            for page in range(1, row["pages"] + 1):
                p_ok = _page_quality(primary_item, primary_score, page, truth)
                j_ok = _page_quality(judge_item, judge_score, page, truth)
                record = next((r for r in records if r["page"] == page), None)
                pairs.append({"page": page, "primary": p_ok, "judge": j_ok, "automatic": bool(record and record["result"].get("choice") != "REVIEW")})
            judge_review_pages = {r["page"] for r in records if r["result"].get("choice") == "REVIEW"}
            judge_vs = {}
            for name, candidate in result["candidates"].items():
                base_item = _candidate_item(candidate, row["pages"])
                judge_vs[name] = _add_judge_auto_stats(
                    _rescue_stats(base_item, judge_item, truth), judge_review_pages
                )
            entry["judge"] = {
                "summary": judge_summary,
                "counts": judge_score["counts"],
                "rates": rates(judge_score["counts"]),
                "rescued": sum(not x["primary"] and x["judge"] and x["automatic"] for x in pairs),
                "damaged": sum(x["primary"] and not x["judge"] and x["automatic"] for x in pairs),
                "review": sum(r["result"].get("choice") == "REVIEW" for r in records),
                "page_ok": sum(x["judge"] and x["automatic"] for x in pairs),
                "page_total": len(pairs),
                "engine_counts": dict(Counter(record["labels"].get(record["result"].get("choice"), "REVIEW") for record in records)),
                "rescue_by_engine": {
                    name: {k: v for k, v in stats.items() if k not in ("primary", "flow", "page_pairs")}
                    for name, stats in judge_vs.items()
                },
            }
        output["documents"][row["id"]] = entry
        totals.update(
            {
                "documents": 1,
                "flow_page_rescued": rescue["auto_page_rescued"],
                "flow_page_damaged": rescue["auto_page_damaged"],
                "flow_check_rescued": rescue["checks"]["rescued"],
                "flow_check_damaged": rescue["checks"]["damaged"],
                "flow_check_evaluated": rescue["checks"]["evaluated"],
                "flow_page_ok": rescue["auto_page_ok"],
                "primary_page_ok": sum(x["primary"] for x in rescue["page_pairs"] if x["page"] not in review_pages),
                "flow_review_pages": len(review_pages),
                "page_total": len(rescue["page_pairs"]),
            }
        )
        if "judge" in entry:
            totals["judge_page_rescued"] += entry["judge"]["rescued"]
            totals["judge_page_damaged"] += entry["judge"]["damaged"]
            totals["judge_review_pages"] += entry["judge"]["review"]
            totals["judge_page_ok"] += entry["judge"]["page_ok"]
            totals["judge_page_total"] += entry["judge"]["page_total"]
            totals["judge_auto_selected_pages"] += entry["judge"]["page_total"] - entry["judge"]["review"]
            totals["judge_vs_flow_same"] += sum(
                result["decision"]["selected"][record["page"] - 1] == record["labels"].get(record["result"].get("choice"))
                for record in records
                if record["result"].get("choice") != "REVIEW"
                and 0 < record["page"] <= len(result["decision"]["selected"])
            )
    output["scope_counts"] = dict(Counter(row["scope"] for row in manifest["documents"]))
    output["checks_applicable"] = bool(totals["flow_check_evaluated"])
    output["summary"] = dict(totals)
    output["summary"]["flow_auto_pages"] = (
        output["summary"].get("page_total", 0) - output["summary"].get("flow_review_pages", 0)
    )
    flow_by_engine: dict[str, Counter] = {}
    judge_by_engine: dict[str, Counter] = {}
    for entry in output["documents"].values():
        for name, stats in entry.get("rescue_by_engine", {}).items():
            flow_by_engine.setdefault(name, Counter()).update(
                {k: stats.get(k, 0) for k in ("auto_page_rescued", "auto_page_damaged", "flow_review_pages")}
            )
        for name, stats in entry.get("judge", {}).get("rescue_by_engine", {}).items():
            judge_by_engine.setdefault(name, Counter()).update(
                {k: stats.get(k, 0) for k in ("auto_page_rescued", "auto_page_damaged")}
            )
    output["summary"]["flow_rescue_by_engine"] = {name: dict(c) for name, c in flow_by_engine.items()}
    output["summary"]["judge_rescue_by_engine"] = {name: dict(c) for name, c in judge_by_engine.items()}
    output["aggregate"] = {
        name: {"counts": dict(counter), "rates": rates(counter)} for name, counter in aggregate.items()
    }
    (output_path or (BLIND_ROOT / "report.json")).write_text(json.dumps(output, ensure_ascii=False, indent=2))
    return output


def run_blind(manifest: dict[str, Any], *, engines: tuple[str, ...] = DEFAULT_ENGINES, with_judge: bool = True) -> dict[str, Any]:
    pipeline = Pipeline()
    run_map: dict[str, str] = {}
    for row in manifest["documents"]:
        run_record = BLIND_ROOT / "runs" / f"{row['id']}.json"
        run_record.parent.mkdir(parents=True, exist_ok=True)
        if run_record.is_file():
            saved = json.loads(run_record.read_text())
            existing_result = ROOT / "docbench_flow" / "runs" / saved.get("run_id", "") / "result.json"
            if existing_result.is_file():
                existing = json.loads(existing_result.read_text())
                statuses = [v.get("status") for v in existing.get("candidates", {}).values()]
                if statuses and not all(status == "failed" for status in statuses):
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
    parser.add_argument("--with-judge", action="store_true", help="score 时显式允许调用已配置的判官接口")
    args = parser.parse_args()
    manifest = select_manifest() if args.command == "freeze" else json.loads(MANIFEST.read_text())
    if args.command == "freeze":
        print(json.dumps({"documents": len(manifest["documents"]), "manifest": str(MANIFEST)}, ensure_ascii=False, indent=2))
    elif args.command == "run":
        report = run_blind(manifest, with_judge=not args.no_judge)
        print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    else:
        run_map = {p.stem: json.loads(p.read_text())["run_id"] for p in (BLIND_ROOT / "runs").glob("*.json")}
        report = score_blind(manifest, run_map, judge=args.with_judge and not args.no_judge)
        print(json.dumps(report["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
