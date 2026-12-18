"""Export flat, auditable tables from one local selection study. Never copy raw service responses."""

from __future__ import annotations

import argparse
import csv
import statistics
from collections import Counter
from pathlib import Path

from lab.core import read, require
from lab.score import rates

from .selection_checks import disjoint_pairs, evaluate, sensitivity
from .selection_study import LOCAL, NUMERIC, TITLES

ORDER = (
    "qwen",
    "magpie_qwen38_flash_next",
    "magpie_qwen38_27b",
    "magpie_deepseek_v41_flash",
    "vlm",
    "auto",
    "native",
    "upgrade",
    "wps_json",
    "wps_docx",
    "paddle",
    "pipe",
    "apple",
    "PP-OCRv6_medium",
    "PP-OCRv5_mobile",
    *LOCAL,
)
BLANK_ID = "s00026-mixed"
RATES = (
    "content",
    "content_cer",
    "strict",
    "strict_cer",
    "numbers",
    "shape",
    "cell",
    "numeric_cell",
    "full",
)


def case_state(x, e):
    row = e["cases"][str(x["id"])]
    doc = e["docs"][x["uid"]]
    if x["num"] in doc["failed_pages"]:
        return "页失败"
    if doc.get("diagnostic_pages"):
        return "整份失败"
    if doc["status"] == "empty":
        return "空输出"
    if row["value"] is None:
        return "未定位"
    return "相符" if row["ok"] else "不同"


def counts_for(rows, kind):
    return Counter(f["status"] for r in rows for f in r["fields"] if f["kind"] in kind)


def summary(study, key):
    e = study["engines"][key]
    docs = e["docs"]
    full = [d for d in docs.values() if "counts" in d]
    c = Counter(e["counts"])
    numeric = counts_for(full, NUMERIC)
    by_location = Counter(
        ("prose" if f["key"].startswith("text/") else "table", f["status"])
        for row in full
        for f in row["fields"]
        if f["kind"] in NUMERIC
    )
    require(sum(n for (part, _), n in by_location.items() if part == "prose") == 234, "正文字段变化")
    header = counts_for(full, {"表头归属"})
    rowids = counts_for(full, {"行标识"})
    require(
        len(full) == 10 and c["content_n"] == 8272 and c["cells"] == 686 and c["numbers_n"] == 742,
        "全文分母变化",
    )
    require(numeric.total() == 572 and header.total() == 69 and rowids.total() == 91, "业务字段分母变化")
    forms = Counter(x["auto"] for x in e["forms"])
    require(forms.total() == 11 and len(docs) == 15, "页或文件丢失")
    sensitivity = Counter()
    for uid, d in docs.items():
        if uid != BLANK_ID:
            sensitivity.update(d.get("counts", {}))
    require(sensitivity["full"] == 9 and sensitivity["content_n"] == 7409, "敏感性分母变化")
    ordered = sorted([(d["rates"]["content"], uid) for uid, d in docs.items() if "counts" in d])
    probes = Counter((x["group"] == "正确对照", case_state(x, e)) for x in study["cases"])
    require(probes.total() == 103, "复核项数量变化")
    usage = [page for d in docs.values() for page in (d.get("usage") or []) if isinstance(page, dict)]
    status = Counter(d["status"] for d in docs.values())
    timings = e["timing"]
    return dict(
        engine=key,
        name=e["name"],
        **{k: e["rates"][k] for k in RATES},
        content_edits=c["content_edits"],
        reference_chars=c["content_n"],
        numbers_edits=c["numbers_edits"],
        verified=c["verified_full"],
        strict_pass=c["verified_strict"],
        macro=e["macro_content"],
        median=statistics.median(x[0] for x in ordered),
        worst_doc=ordered[0][1],
        worst=ordered[0][0],
        sensitivity_9=rates(sensitivity)["content"],
        white_sim_content=e.get("blank_simulation", {}).get("rates", {}).get("content"),
        numeric_exact=numeric["一致"],
        prose_exact=by_location["prose", "一致"],
        table_field_exact=by_location["table", "一致"],
        numeric_critical=numeric["关键"],
        numeric_review=numeric["需复核"],
        numeric_style=numeric["仅格式"],
        numeric_unlocated=numeric["未定位"],
        header_exact=header["一致"],
        rowid_exact=rowids["一致"],
        cells_ok=c["cells_ok"],
        cells=c["cells"],
        pred_cells=c["pred_cells"],
        tables_ok=c["tables_ok"],
        tables=c["tables"],
        pred_tables=c["pred_tables"],
        scoped_pass=forms["保留"],
        scoped_error=forms["错误"],
        scoped_misplaced=forms["错页"],
        scoped_missing=forms["缺证"],
        scoped_failed=forms["失败"],
        challenge_hits=probes[(False, "相符")],
        control_hits=probes[(True, "相符")],
        failed_files=status["failed"],
        failed_fraction=status["failed"] / len(docs),
        empty_files=status["empty"],
        recovered_files=sum(d["retry"] for d in docs.values()),
        failed_pages=sum(len(d["failed_pages"]) for d in docs.values()),
        followup_attempts=sum(len(d.get("tail", [])) for d in docs.values()),
        followup_usable=sum(len(d.get("supplement", {})) for d in docs.values()),
        latency_n=timings["n"],
        p50_s=timings["p50"],
        p95_s=timings["p95"],
        sum_s=timings["total"],
        usage_pages=len(usage) if usage else None,
        prompt_tokens=sum(v["prompt_tokens"] for v in usage)
        if usage and all("prompt_tokens" in v for v in usage)
        else None,
        completion_tokens=sum(v["completion_tokens"] for v in usage)
        if usage and all("completion_tokens" in v for v in usage)
        else None,
        list_estimate_cny=0.1 * sum(i["pages"] for i in study["items"] if docs[i["id"]]["status"] == "ok")
        if key.startswith("wps_")
        else None,
        actual_fee_cny=None,
    )


def write_csv(path, rows):
    it = iter(rows)
    first = next(it)
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(first), lineterminator="\n")
        w.writeheader()
        w.writerow(first)
        w.writerows(it)


def documents(study):
    for key in ORDER:
        e = study["engines"][key]
        for i in study["items"]:
            uid = i["id"]
            d = e["docs"][uid]
            c = d.get("counts", {})
            yield dict(
                engine=key,
                sample=uid,
                scope=i["scope"],
                pages=i["pages"],
                sha256=i["sha256"],
                truth_sha256=i["truth_sha256"],
                status=d["status"],
                failed_pages=" ".join(map(str, d["failed_pages"])),
                followup_attempts=" ".join(str(z["n"]) for z in d.get("tail", [])),
                followup_usable=" ".join(d.get("supplement", {})),
                recovered=int(d["retry"]),
                prior_attempt_s=d.get("initial_error_s"),
                run=d["run"] or "",
                elapsed_s=d["seconds"],
                **{k: d.get("rates", {}).get(k) for k in RATES},
                **{
                    k: c.get(k)
                    for k in (
                        "content_n",
                        "content_edits",
                        "strict_n",
                        "strict_edits",
                        "numbers_n",
                        "numbers_edits",
                        "cells",
                        "pred_cells",
                        "cells_ok",
                        "shape_ok",
                        "tables",
                        "tables_ok",
                        "pred_tables",
                    )
                },
            )


def forms(study):
    for key in ORDER:
        for f in study["engines"][key]["forms"]:
            yield dict(
                engine=key,
                sample=f["uid"],
                original_page=f["page"],
                slice_page=f["num"],
                verdict=f["auto"],
                followup_usable=int(
                    str(f["num"]) in study["engines"][key]["docs"][f["uid"]].get("supplement", {})
                ),
                assigned="wage"
                if f["page"] in (8, 9)
                else "diagram"
                if f["page"] in (5, 44)
                else "health",
                flags="group_or_row_ambiguous" if f["page"] in (8, 9) else "",
            )


def matrix(study):
    for x in study["cases"]:
        yield dict(
            case=x["id"],
            sample=x["uid"],
            original_page=x["page"],
            slice_page=x["num"],
            group=x["group"],
            flagged=int(x["id"] == 44),
            judge=x["status"],
            **{key: case_state(x, study["engines"][key]) for key in ORDER},
        )


def expanded(ext):
    for key in (*LOCAL, "apple", "apple_3x", "PP-OCRv5_mobile", "PP-OCRv6_medium"):
        s = read(ext / (key + ".json"))
        for dimension in ("scope", "source", "scenario", "extra_full"):
            if dimension not in s:
                continue
            groups = {"disjoint_86": s[dimension]} if dimension == "extra_full" else s[dimension]
            for value, x in groups.items():
                c = x["counts"]
                yield dict(
                    engine=key,
                    dimension=dimension,
                    group=value,
                    files=x["files"],
                    pages=x["pages"],
                    failed=x["status"].get("failed", 0),
                    empty=x["status"].get("empty", 0),
                    **{k: x["rates"].get(k) for k in (*RATES, "checks")},
                    **{
                        k: c.get(k, 0)
                        for k in (
                            "cells_ok",
                            "cells",
                            "pred_cells",
                            "pred_tables",
                            "tables_ok",
                            "hits",
                            "unsupported",
                        )
                    },
                    conditions=c.get("checks", 0),
                    p50_s=x["timing"]["p50"],
                    p95_s=x["timing"]["p95"],
                )


def export(study, output, ext=None):
    require(set(ORDER) == set(TITLES) == set(study["engines"]) and len(ORDER) == 21, "缺少候选")
    output.mkdir(parents=True, exist_ok=False)
    write_csv(output / "summary.csv", (summary(study, k) for k in ORDER))
    write_csv(output / "documents.csv", documents(study))
    write_csv(output / "forms.csv", forms(study))
    write_csv(output / "cases.csv", matrix(study))
    write_csv(output / "agreement.csv", evaluate(study))
    write_csv(output / "sensitivity.csv", sensitivity(study, ext))
    if ext:
        write_csv(output / "extension.csv", expanded(ext))
        write_csv(output / "pairs.csv", disjoint_pairs(ext))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--extension", type=Path)
    args = parser.parse_args()
    export(read(args.snapshot), args.output, args.extension)
