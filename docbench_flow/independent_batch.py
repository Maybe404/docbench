"""Freeze, run, and score a source-independent blind batch.

This module deliberately keeps the v2 cohort separate from the historical v1
manifest.  It only selects full-scope PDFs from dataset families that were not
used as the v1 cohort and records the provenance exclusion proof in the
manifest.  The answer key is written locally and is never sent to an engine or
the judge.
"""

from __future__ import annotations

import json
import random
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from lab.core import catalog, pair, sha
from lab.formats import canonical
from lab.score import NUMBER, rates, score

from .blind import (
    _add_flow_auto_stats,
    _add_judge_auto_stats,
    _candidate_item,
    _flow_item,
    _judge_records,
    _page_item,
    _page_quality,
    _rescue_stats,
    _safe_measure,
)
from .judge import judge_run
from .pipeline import DEFAULT_ENGINES, Pipeline


ROOT = Path(__file__).resolve().parents[1]
BATCH_ROOT = ROOT / "docbench_flow" / "blind" / "v2"
MANIFEST = BATCH_ROOT / "manifest.json"
ANSWER_KEY = BATCH_ROOT / "answer-key.json"
RUN_INDEX = BATCH_ROOT / "runs"


def _load_pack(pack: str) -> dict[str, dict[str, Any]]:
    _seal, rows = catalog(pack)
    return rows


def _prior_provenance() -> tuple[set[str], set[str], set[str], set[str]]:
    """Return IDs, groups, truth hashes and source families already used."""

    ids: set[str] = set()
    groups: set[str] = set()
    truths: set[str] = set()
    families: set[str] = set()
    for pack in ("complex300", "pdf100", "ledger30"):
        rows = _load_pack(pack)
        ids.update(rows)
        groups.update(row["group"] for row in rows.values())
        truths.update(row["truth_sha256"] for row in rows.values())
        families.add(pack)
    if (ROOT / "docbench_flow" / "blind" / "v1" / "manifest.json").is_file():
        old = json.loads((ROOT / "docbench_flow" / "blind" / "v1" / "manifest.json").read_text())
        for row in old.get("documents", []):
            ids.add(row["id"])
            groups.add(row["group"])
            truths.add(row["truth_sha256"])
            families.add(row["pack"])
    return ids, groups, truths, families


def _pick_one_per_group(rows: list[dict[str, Any]], wanted: int, rng: random.Random) -> list[dict[str, Any]]:
    rng.shuffle(rows)
    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_group[row["group"]].append(row)
    groups = list(by_group)
    rng.shuffle(groups)
    picked: list[dict[str, Any]] = []
    used: set[str] = set()
    # Prefer difficult categories before filling the remaining quota.
    targets = ("wrong-cmap", "table", "columns", "photo", "scan", "low", "mixed", "wrong-ocr", "multipage")
    for target in targets:
        for group in groups:
            if len(picked) >= wanted or group in used:
                continue
            candidates = [row for row in by_group[group] if target in row.get("tags", [])]
            if candidates:
                picked.append(candidates[0])
                used.add(group)
                break
    for group in groups:
        if len(picked) >= wanted:
            break
        if group in used:
            continue
        picked.append(by_group[group][0])
        used.add(group)
    return picked


def freeze(*, seed: int = 20261220, per_pack: int = 15) -> dict[str, Any]:
    """Freeze a 30-document, two-family, group-disjoint cohort."""

    prior_ids, prior_groups, prior_truths, prior_families = _prior_provenance()
    rng = random.Random(seed)
    selected: list[dict[str, Any]] = []
    provenance: dict[str, Any] = {
        "candidate_families": ["starter", "office"],
        "excluded_families": sorted(prior_families),
        "excluded_id_count": len(prior_ids),
        "excluded_group_count": len(prior_groups),
        "excluded_truth_count": len(prior_truths),
    }
    for pack in ("starter", "office"):
        rows = []
        for row in _load_pack(pack).values():
            if row.get("scope") != "full" or row.get("ext") != "pdf":
                continue
            if row["id"] in prior_ids or row["group"] in prior_groups or row["truth_sha256"] in prior_truths:
                continue
            rows.append(row)
        picked = _pick_one_per_group(rows, per_pack, rng)
        if len(picked) != per_pack:
            raise RuntimeError(f"{pack} 只找到 {len(picked)} 份独立 full PDF，目标 {per_pack}")
        selected.extend(picked)
    selected.sort(key=lambda row: (row["pack"], row["id"]))

    records: list[dict[str, Any]] = []
    answers: dict[str, Any] = {}
    for row in selected:
        _source, truth = pair(row)
        records.append(
            {
                "id": row["id"],
                "pack": row["pack"],
                "input": str(ROOT / "datasets" / row["pack"] / "input" / f"{row['id']}.pdf"),
                "input_sha256": row["sha256"],
                "truth_sha256": row["truth_sha256"],
                "pages": row["pages"],
                "scope": row["scope"],
                "group": row["group"],
                "source": row["source"],
                "track": row["track"],
                "variant": row.get("variant"),
                "tags": row["tags"],
            }
        )
        answers[row["id"]] = truth
    manifest = {
        "version": 2,
        "name": "source-independent-v2",
        "seed": seed,
        "selection_policy": "two unseen dataset families (starter, office), full-scope PDF only, one file per source group, excluding all complex300/pdf100/ledger30 provenance and v1 IDs/groups/truth hashes",
        "frozen_at": time.time(),
        "provenance": provenance,
        "documents": records,
    }
    encoded = json.dumps(manifest, ensure_ascii=False, indent=2)
    BATCH_ROOT.mkdir(parents=True, exist_ok=True)
    if MANIFEST.exists() and MANIFEST.read_text() != encoded:
        raise RuntimeError("v2 盲测清单已冻结，禁止覆盖")
    MANIFEST.write_text(encoded)
    answer_text = json.dumps({"manifest_sha256": sha(encoded.encode()), "answers": answers}, ensure_ascii=False, indent=2)
    if ANSWER_KEY.exists() and ANSWER_KEY.read_text() != answer_text:
        raise RuntimeError("v2 盲测答案已冻结，禁止覆盖")
    ANSWER_KEY.write_text(answer_text)
    return manifest


def _cost_for_run(run_dir: Path, result: dict[str, Any], *, judge_name: str = "qwen4_judge") -> dict[str, Any]:
    """Collect auditable usage, without inventing provider prices."""

    summary: dict[str, Any] = {"requests": {}, "elapsed_seconds": {}, "tokens": {}, "raw_bytes": {}, "price_status": "unknown"}
    for name, candidate in result.get("candidates", {}).items():
        entries = candidate.get("raw", []) or []
        tokens = Counter()
        request_count = len(entries)
        raw_bytes = 0
        for entry in entries:
            raw_bytes += int(entry.get("size", 0))
            path = run_dir / "engines" / name / entry.get("name", "")
            if not path.is_file():
                matches = list((run_dir / "engines" / name).rglob(entry.get("name", "")))
                path = matches[0] if matches else path
            try:
                payload = json.loads(path.read_bytes())
            except (OSError, json.JSONDecodeError, TypeError):
                continue
            usage = payload.get("usage", {}) if isinstance(payload, dict) else {}
            if isinstance(usage, list):
                for item in usage:
                    if isinstance(item, dict):
                        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                            if isinstance(item.get(key), (int, float)):
                                tokens[key] += item[key]
            elif isinstance(usage, dict):
                for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    if isinstance(usage.get(key), (int, float)):
                        tokens[key] += usage[key]
        summary["requests"][name] = request_count
        summary["elapsed_seconds"][name] = candidate.get("elapsed", 0)
        summary["tokens"][name] = dict(tokens)
        summary["raw_bytes"][name] = raw_bytes
    judge_tokens = Counter()
    judge_requests = 0
    judge_bytes = 0
    judge_elapsed = 0.0
    for page_path in sorted((run_dir / "judge").glob("page-????.json")):
        try:
            record = json.loads(page_path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        judge_requests += 1
        judge_elapsed += float(record.get("elapsed", 0) or 0)
        raw = record.get("raw", {})
        usage = raw.get("usage", {}) if isinstance(raw, dict) else {}
        if isinstance(usage, dict):
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                if isinstance(usage.get(key), (int, float)):
                    judge_tokens[key] += usage[key]
        judge_bytes += len(json.dumps(raw, ensure_ascii=False).encode()) if raw else 0
    if judge_requests:
        summary["requests"][judge_name] = judge_requests
        summary["elapsed_seconds"][judge_name] = judge_elapsed
        summary["tokens"][judge_name] = dict(judge_tokens)
        summary["raw_bytes"][judge_name] = judge_bytes
    return summary


def run(manifest: dict[str, Any], *, with_judge: bool = True, judge_engine: str = "magpie_qwen4") -> dict[str, Any]:
    pipeline = Pipeline()
    run_map: dict[str, str] = {}
    RUN_INDEX.mkdir(parents=True, exist_ok=True)
    for row in manifest["documents"]:
        index_path = RUN_INDEX / f"{row['id']}.json"
        batch_label = BATCH_ROOT.name
        next_run_id = f"blind-{batch_label}-{row['id']}"
        next_attempt = 1
        if index_path.is_file():
            saved = json.loads(index_path.read_text())
            result_path = ROOT / "docbench_flow" / "runs" / saved.get("run_id", "") / "result.json"
            if result_path.is_file():
                result = json.loads(result_path.read_text())
                statuses = [c.get("status") for c in result.get("candidates", {}).values()]
                if statuses and all(status == "ok" for status in statuses):
                    run_map[row["id"]] = saved["run_id"]
                    continue
                # Preserve a failed attempt and use a fresh run directory on
                # retry. Pipeline.run intentionally returns an existing
                # result.json for idempotency, so reusing the same run_id
                # would silently keep a sandbox/network failure forever.
                attempt = int(saved.get("attempt", 1)) + 1
                next_run_id = f"blind-{batch_label}-{row['id']}-retry{attempt}"
                next_attempt = attempt
        result = pipeline.run(Path(row["input"]), engines=DEFAULT_ENGINES, run_id=next_run_id)
        run_map[row["id"]] = result["run_id"]
        index_path.write_text(json.dumps({"id": row["id"], "run_id": result["run_id"], "attempt": next_attempt, "engines": list(DEFAULT_ENGINES)}, ensure_ascii=False, indent=2))
        print(row["id"], result["run_id"], result.get("decision", {}).get("summary", {}), flush=True)
    return score_batch(manifest, run_map, judge=with_judge, judge_engine=judge_engine)


def _score_one(row: dict[str, Any], result: dict[str, Any], truth: dict[str, Any], run_dir: Path, *, judge_name: str = "qwen4_judge") -> tuple[dict[str, Any], dict[str, Counter]]:
    candidate_scores: dict[str, Any] = {}
    aggregates: dict[str, Counter] = {}
    for name, candidate in result["candidates"].items():
        measured = _safe_measure(_candidate_item(candidate, row["pages"]), truth)
        candidate_scores[name] = measured
        aggregates[name] = Counter(measured["counts"])
    flow_item = _flow_item(result)
    flow_score = _safe_measure(flow_item, truth)
    aggregates["flow"] = Counter(flow_score["counts"])
    primary_name = result.get("decision", {}).get("primary", "paddle_vl_18")
    primary = result["candidates"].get(primary_name) or next(iter(result["candidates"].values()))
    review_pages = {int(item["page"]) for item in result.get("decision", {}).get("reviews", []) if item.get("page")}
    primary_item = _candidate_item(primary, row["pages"])
    flow_rescue = _add_flow_auto_stats(_rescue_stats(primary_item, flow_item, truth), review_pages)
    by_engine = {
        name: _add_flow_auto_stats(_rescue_stats(_candidate_item(candidate, row["pages"]), flow_item, truth), review_pages)
        for name, candidate in result["candidates"].items()
    }
    entry: dict[str, Any] = {
        "id": row["id"],
        "pack": row["pack"],
        "track": row["track"],
        "tags": row["tags"],
        "candidates": {name: {"status": value["status"], "counts": value["counts"], "rates": rates(value["counts"])} for name, value in candidate_scores.items()},
        "flow": {"counts": flow_score["counts"], "rates": rates(flow_score["counts"])},
        "flow_rescue": {key: value for key, value in flow_rescue.items() if key not in ("primary", "flow", "page_pairs")},
        "flow_rescue_by_engine": {name: {key: value for key, value in value.items() if key not in ("primary", "flow", "page_pairs")} for name, value in by_engine.items()},
        "decision": result.get("decision", {}),
        "cost": _cost_for_run(run_dir, result, judge_name=judge_name),
    }
    records = _judge_records(run_dir, row["pages"])
    judge_entry = None
    if records:
        judge_item = {"pages": []}
        for record in records:
            choice = record["result"].get("choice")
            engine = record["labels"].get(choice)
            pages = result["candidates"].get(engine, {}).get("prediction", {}).get("pages", []) if engine else []
            page = pages[record["page"] - 1] if engine and record["page"] <= len(pages) else {}
            judge_item["pages"].append(_page_item(page if isinstance(page, dict) else {}, record["page"]))
        judge_item["pages"].sort(key=lambda item: item["number"])
        judge_score = _safe_measure(judge_item, truth)
        aggregates["judge"] = Counter(judge_score["counts"])
        judge_review_pages = {r["page"] for r in records if r["result"].get("choice") == "REVIEW"}
        primary_score = _safe_measure(primary_item, truth)
        pairs = []
        for page in range(1, row["pages"] + 1):
            record = next((item for item in records if item["page"] == page), None)
            judge_ok = _page_quality(judge_item, judge_score, page, truth)
            primary_ok = _page_quality(primary_item, primary_score, page, truth)
            pairs.append({"page": page, "primary": primary_ok, "judge": judge_ok, "automatic": bool(record and record["result"].get("choice") != "REVIEW")})
        judge_entry = {
            "counts": judge_score["counts"],
            "rates": rates(judge_score["counts"]),
            "review": len(judge_review_pages),
            "page_total": len(pairs),
            "page_ok": sum(p["judge"] and p["automatic"] for p in pairs),
            "rescued": sum(not p["primary"] and p["judge"] and p["automatic"] for p in pairs),
            "damaged": sum(p["primary"] and not p["judge"] and p["automatic"] for p in pairs),
            "pairs": pairs,
            "summary": json.loads((run_dir / "judge" / "summary.json").read_text()) if (run_dir / "judge" / "summary.json").is_file() else {},
        }
        judge_by_engine = {}
        for name, candidate in result["candidates"].items():
            stats = _add_judge_auto_stats(_rescue_stats(_candidate_item(candidate, row["pages"]), judge_item, truth), judge_review_pages)
            judge_by_engine[name] = {key: value for key, value in stats.items() if key not in ("primary", "flow", "page_pairs")}
        judge_entry["rescue_by_engine"] = judge_by_engine
    if judge_entry:
        entry["judge"] = judge_entry
    return entry, aggregates


def score_batch(manifest: dict[str, Any], run_map: dict[str, str], *, judge: bool = False, output_path: Path | None = None, judge_engine: str = "magpie_qwen4") -> dict[str, Any]:
    answers = json.loads(ANSWER_KEY.read_text())["answers"]
    aggregate: dict[str, Counter] = {}
    summary = Counter()
    output: dict[str, Any] = {"manifest": manifest, "runs": run_map, "documents": {}, "aggregate": {}, "summary": {}}
    cost: dict[str, Any] = {"requests": Counter(), "elapsed_seconds": Counter(), "tokens": Counter(), "raw_bytes": Counter(), "price_status": "unknown"}
    for row in manifest["documents"]:
        run_id = run_map[row["id"]]
        run_dir = ROOT / "docbench_flow" / "runs" / run_id
        if judge:
            judge_run(run_dir, engine_id=judge_engine, force=True)
        result = json.loads((run_dir / "result.json").read_text())
        judge_name = "qwen4_judge" if judge_engine == "magpie_qwen4" else judge_engine + "_judge"
        entry, aggregates = _score_one(row, result, answers[row["id"]], run_dir, judge_name=judge_name)
        output["documents"][row["id"]] = entry
        for name, counts in aggregates.items():
            aggregate.setdefault(name, Counter()).update(counts)
        pages = row["pages"]
        review = len(result.get("decision", {}).get("reviews", []))
        auto = pages - review
        flow_ok = entry["flow_rescue"].get("auto_page_ok", 0)
        summary.update({"documents": 1, "pages": pages, "flow_review_pages": review, "flow_auto_pages": auto, "flow_auto_ok_pages": flow_ok, "flow_auto_residual_pages": auto - flow_ok, "flow_page_rescued": entry["flow_rescue"].get("auto_page_rescued", 0), "flow_page_damaged": entry["flow_rescue"].get("auto_page_damaged", 0)})
        if "judge" in entry:
            j = entry["judge"]
            summary.update({"judge_review_pages": j["review"], "judge_auto_pages": j["page_total"] - j["review"], "judge_auto_ok_pages": j["page_ok"], "judge_auto_residual_pages": j["page_total"] - j["review"] - j["page_ok"], "judge_page_rescued": j["rescued"], "judge_page_damaged": j["damaged"]})
        for name, value in entry["cost"]["requests"].items(): cost["requests"][name] += value
        for name, value in entry["cost"]["elapsed_seconds"].items(): cost["elapsed_seconds"][name] += value
        for name, values in entry["cost"]["tokens"].items():
            for key, value in values.items(): cost["tokens"].setdefault(name, Counter())[key] += value
        for name, value in entry["cost"]["raw_bytes"].items(): cost["raw_bytes"][name] += value
    output["scope_counts"] = dict(Counter(row["scope"] for row in manifest["documents"]))
    output["summary"] = dict(summary)
    output["summary"]["flow_review_rate"] = summary["flow_review_pages"] / max(summary["pages"], 1)
    output["summary"]["flow_post_release_residual_rate"] = summary["flow_auto_residual_pages"] / max(summary["flow_auto_pages"], 1)
    output["summary"]["judge_review_rate"] = summary["judge_review_pages"] / max(summary["pages"], 1)
    output["summary"]["judge_post_release_residual_rate"] = summary["judge_auto_residual_pages"] / max(summary["judge_auto_pages"], 1)
    output["aggregate"] = {name: {"counts": dict(value), "rates": rates(value)} for name, value in aggregate.items()}
    output["cost"] = {"requests": dict(cost["requests"]), "elapsed_seconds": dict(cost["elapsed_seconds"]), "tokens": {name: dict(value) for name, value in cost["tokens"].items()}, "raw_bytes": dict(cost["raw_bytes"]), "price_status": cost["price_status"], "price_note": "未配置可核验的官方价格，未臆造金额；报告使用请求数、耗时、token 和原始响应大小作为成本代理。"}
    output_path = output_path or (BATCH_ROOT / "report.json")
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2))
    return output


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("freeze", "run", "score"))
    parser.add_argument("--no-judge", action="store_true")
    args = parser.parse_args()
    if args.command == "freeze":
        manifest = freeze()
        print(json.dumps({"documents": len(manifest["documents"]), "pages": sum(row["pages"] for row in manifest["documents"]), "manifest": str(MANIFEST)}, ensure_ascii=False, indent=2))
    else:
        manifest = json.loads(MANIFEST.read_text())
        run_map = {p.stem: json.loads(p.read_text())["run_id"] for p in RUN_INDEX.glob("*.json")}
        report = run(manifest, with_judge=not args.no_judge) if args.command == "run" else score_batch(manifest, run_map, judge=not args.no_judge)
        print(json.dumps(report["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
