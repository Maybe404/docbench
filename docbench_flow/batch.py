"""Run a deliberately selected, auditable sample through the three-way flow.

The default sample contains the two public complex reports, representative
single-page table/figure/formula cases, and four synthetic multi-page ledgers.
Only the requested pages of the two large reports are submitted. The original
PDFs are never modified.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

import pymupdf

from .pipeline import DEFAULT_ENGINES, Pipeline, public_result

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SAMPLE = {
    "CN01-report-pages": ("pdf100", "CN01", [6, *range(8, 12), *range(12, 17)]),
    "CN02-report-pages": ("pdf100", "CN02", [5, *range(12, 16), 44, *range(86, 89)]),
    "wide-table": ("pdf100", "ol-007ee8b8f093d54f", None),
    "figure-grid": ("pdf100", "ol-0ae3557db389bb23", None),
    "formula-table": ("pdf100", "ol-14bcadf91b93fe7d", None),
    "R01-photo": ("ledger30", "R01-photo", None),
    "R02-photo": ("ledger30", "R02-photo", None),
    "R03-photo": ("ledger30", "R03-photo", None),
    "R04-photo": ("ledger30", "R04-photo", None),
}


def input_path(pack: str, uid: str) -> Path:
    path = ROOT / "datasets" / pack / "input" / (uid + ".pdf")
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def subset(source: Path, pages: list[int] | None, folder: Path) -> tuple[Path, list[int]]:
    with pymupdf.open(source) as doc:
        selected = pages or list(range(1, len(doc) + 1))
        if any(n < 1 or n > len(doc) for n in selected):
            raise ValueError(f"页码越界 {source.name}: {selected}")
        out = pymupdf.open()
        for n in selected:
            out.insert_pdf(doc, from_page=n - 1, to_page=n - 1)
        dest = folder / source.name
        out.save(dest)
        out.close()
    return dest, selected


def run(sample=DEFAULT_SAMPLE, engines=DEFAULT_ENGINES):
    pipeline = Pipeline()
    results = {}
    with tempfile.TemporaryDirectory(prefix="docbench-flow-sample-") as temp:
        temp_path = Path(temp)
        for label, (pack, uid, pages) in sample.items():
            source, selected_pages = subset(input_path(pack, uid), pages, temp_path)
            result = pipeline.run(source, engines=tuple(engines))
            result["sample"] = {"label": label, "pack": pack, "uid": uid, "source_pages": selected_pages}
            result_dir = pipeline.run_root / result["run_id"]
            (result_dir / "sample.json").write_text(json.dumps(result["sample"], ensure_ascii=False, indent=2))
            results[label] = public_result(result)
            print(json.dumps({"label": label, "run_id": result["run_id"], "pages": result["pages"], "decision": result["decision"]["summary"], "selected": result["decision"]["selected"]}, ensure_ascii=False))
    destination = pipeline.run_root / "sample-summary.json"
    destination.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    return destination


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engines", nargs="+", default=list(DEFAULT_ENGINES))
    args = parser.parse_args()
    print("summary", run(engines=args.engines))


if __name__ == "__main__":
    main()
