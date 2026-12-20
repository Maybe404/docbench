"""Source-independent multi-format blind batch.

v3 adds real image inputs and a different-model judge to the v2 PDF cohort:
real scans/photos, handwriting, OmniDoc pages, dense financial tables, public
tables, and simulated handwritten forms.  The common runner still keeps the
answer key local and stores every candidate before scoring.
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path
from typing import Any

from lab.core import catalog, pair, sha

from . import independent_batch as base


ROOT = base.ROOT
BATCH_ROOT = ROOT / "docbench_flow" / "blind" / "v3"
MANIFEST = BATCH_ROOT / "manifest.json"
ANSWER_KEY = BATCH_ROOT / "answer-key.json"
RUN_INDEX = BATCH_ROOT / "runs"
PACK_TARGETS = {"real5": 6, "hand": 6, "omni": 6, "pubtab": 6, "fin": 6, "hforms": 4}


def _previous_sets() -> tuple[set[str], set[str], set[str]]:
    ids, groups, truths, _families = base._prior_provenance()
    for path in (
        ROOT / "docbench_flow" / "blind" / "v2" / "manifest.json",
        MANIFEST,
    ):
        if not path.is_file():
            continue
        data = json.loads(path.read_text())
        for row in data.get("documents", []):
            ids.add(row["id"])
            groups.add(row["group"])
            truths.add(row["truth_sha256"])
    return ids, groups, truths


def _pick(rows: list[dict[str, Any]], target: int, rng: random.Random) -> list[dict[str, Any]]:
    rng.shuffle(rows)
    by_group: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_group.setdefault(row["group"], []).append(row)
    groups = list(by_group)
    rng.shuffle(groups)
    wanted_tags = ("dense", "merged", "table_span", "table_with_formula", "geometric_deformation", "fuzzy_scan", "handwriting", "screen-photography", "scanning", "warping", "skew", "illumination")
    chosen: list[dict[str, Any]] = []
    used: set[str] = set()
    for tag in wanted_tags:
        for group in groups:
            if len(chosen) >= target or group in used:
                continue
            matches = [row for row in by_group[group] if tag in row.get("tags", []) or tag == row.get("track")]
            if matches:
                chosen.append(matches[0])
                used.add(group)
                break
    for group in groups:
        if len(chosen) >= target:
            break
        if group not in used:
            chosen.append(by_group[group][0])
            used.add(group)
    return chosen[:target]


def freeze(*, seed: int = 20261220) -> dict[str, Any]:
    ids, groups, truths = _previous_sets()
    rng = random.Random(seed)
    selected: list[dict[str, Any]] = []
    availability: dict[str, int] = {}
    for pack, target in PACK_TARGETS.items():
        rows = []
        for row in catalog(pack)[1].values():
            if row.get("scope") not in {"full", "partial", "tables"}:
                continue
            if row["id"] in ids or row["group"] in groups or row["truth_sha256"] in truths:
                continue
            rows.append(row)
        availability[pack] = len(rows)
        picked = _pick(rows, target, rng)
        if len(picked) != target:
            raise RuntimeError(f"{pack} 只找到 {len(picked)} 份独立样本，目标 {target}")
        selected.extend(picked)

    records: list[dict[str, Any]] = []
    answers: dict[str, Any] = {}
    for row in sorted(selected, key=lambda item: (item["pack"], item["id"])):
        _source, truth = pair(row)
        records.append(
            {
                "id": row["id"],
                "pack": row["pack"],
                "input": str(ROOT / "datasets" / row["pack"] / "input" / f"{row['id']}.{row['ext']}"),
                "input_format": row["ext"],
                "input_sha256": row["sha256"],
                "truth_sha256": row["truth_sha256"],
                "pages": row["pages"],
                "scope": row["scope"],
                "group": row["group"],
                "source": row["source"],
                "track": row["track"],
                "tags": row["tags"],
            }
        )
        answers[row["id"]] = truth
    manifest = {
        "version": 3,
        "name": "source-independent-multiformat-v3",
        "seed": seed,
        "selection_policy": "real image and table families only, one source group per sample, excluding complex300/pdf100/ledger30 and v1/v2 IDs/groups/truth hashes",
        "frozen_at": time.time(),
        "pack_targets": PACK_TARGETS,
        "availability_after_exclusion": availability,
        "judge_engine": "magpie_deepseek_v41_flash",
        "documents": records,
    }
    encoded = json.dumps(manifest, ensure_ascii=False, indent=2)
    BATCH_ROOT.mkdir(parents=True, exist_ok=True)
    if MANIFEST.exists() and MANIFEST.read_text() != encoded:
        raise RuntimeError("v3 盲测清单已冻结，禁止覆盖")
    MANIFEST.write_text(encoded)
    answer_text = json.dumps({"manifest_sha256": sha(encoded.encode()), "answers": answers}, ensure_ascii=False, indent=2)
    if ANSWER_KEY.exists() and ANSWER_KEY.read_text() != answer_text:
        raise RuntimeError("v3 盲测答案已冻结，禁止覆盖")
    ANSWER_KEY.write_text(answer_text)
    return manifest


def _activate() -> None:
    """Point the shared runner at v3 for this process only."""

    base.BATCH_ROOT = BATCH_ROOT
    base.MANIFEST = MANIFEST
    base.ANSWER_KEY = ANSWER_KEY
    base.RUN_INDEX = RUN_INDEX


def run(manifest: dict[str, Any], *, with_judge: bool = False) -> dict[str, Any]:
    _activate()
    return base.run(manifest, with_judge=with_judge, judge_engine="magpie_deepseek_v41_flash")


def score(manifest: dict[str, Any], run_map: dict[str, str], *, with_judge: bool = True) -> dict[str, Any]:
    _activate()
    return base.score_batch(
        manifest,
        run_map,
        judge=with_judge,
        judge_engine="magpie_deepseek_v41_flash",
        output_path=BATCH_ROOT / "report.json",
    )


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("freeze", "run", "score"))
    parser.add_argument("--no-judge", action="store_true")
    args = parser.parse_args()
    if args.command == "freeze":
        manifest = freeze()
        print(json.dumps({"documents": len(manifest["documents"]), "pages": sum(row["pages"] for row in manifest["documents"]), "manifest": str(MANIFEST)}, ensure_ascii=False, indent=2))
        return
    manifest = json.loads(MANIFEST.read_text())
    run_map = {path.stem: json.loads(path.read_text())["run_id"] for path in RUN_INDEX.glob("*.json")}
    report = run(manifest, with_judge=not args.no_judge) if args.command == "run" else score(manifest, run_map, with_judge=not args.no_judge)
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
