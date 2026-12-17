"""Run a fixed selection through multiple named profiles, then replay and export all counters."""

import argparse
import csv
import io
from pathlib import Path

from lab.config import configure, fingerprint
from lab.core import atomic, dump, require, save, sha
from lab.jobs import create, execute, gate, plan_for
from lab.service import compare, replay, selection

LOCAL_BASELINES = ["pdfium", "pypdf", "pypdf_layout", "mupdf", "mupdf_flow", "mupdf_grid"]


def evaluate(pack, engines, out, *, allow=False, **filters):
    require(engines and len(set(engines)) == len(engines), "引擎配置名不能重复")
    sample = selection(pack, **filters)
    profiles = [configure(k) for k in engines]
    for e in profiles:
        gate(e, allow)
    out.mkdir(exist_ok=False, parents=True)
    progress = dict(
        pack=pack,
        selection=sample["selection"],
        groups=sample["groups"],
        files=sample["count"],
        pages=sample["pages"],
        filters=filters,
        runs=[],
    )
    print(
        f"{pack}   {sample['count']} files / {sample['pages']} pages, {sample['groups']} groups",
        flush=True,
    )
    save(out / "index.json", progress)
    rows = []
    for e in profiles:
        run = create(
            pack,
            e["id"],
            allow=allow,
            revision=fingerprint(e),
            expected_selection=sample["selection"],
            **filters,
        )
        print(e["id"], run, flush=True)
        progress["runs"].append(dict(id=run, engine=e["id"], engine_sha256=sha(dump(e)), validated=False))
        save(out / "index.json", progress)
        report = execute(run, allow)
        require(report["status"] == "completed", "任务未完成，已停止。请检查运行记录 " + run)
        require(replay(run) == sample["count"], "复核条数不符")
        if len(progress["runs"]) > 1:
            compare(progress["runs"][0]["id"], run)
        plan = plan_for(run)
        progress["runs"][-1]["validated"] = True
        save(out / "index.json", progress)
        save(out / (e["id"] + ".json"), dict(report=report, engine=e, runtime=plan["runtime"]))
        for dimension in ("summary", "track", "scope", "split", "tags"):
            subsets = report[dimension] if dimension != "summary" else {"all": report["summary"]}
            for name, m in subsets.items():
                values = dict(
                    engine=e["id"],
                    run=run,
                    pack=pack,
                    dimension=dimension,
                    subset=name,
                    files=m["files"],
                    groups=m["groups"],
                    p95_seconds=m["p95"],
                    elapsed=m["elapsed"],
                )
                for prefix, obj in [
                    ("status", m["status"]),
                    ("rate", m["rates"]),
                    ("count", m["counts"]),
                ]:
                    values.update({prefix + "_" + k: v for k, v in obj.items()})
                rows.append(values)
        summary = report["summary"]
        print(
            "verified",
            summary["status"],
            {
                k: round(v, 6)
                for k, v in summary["rates"].items()
                if v is not None and k in ("content", "full", "cell", "checks")
            },
            flush=True,
        )
        buf = io.StringIO(newline="")
        cols = list(dict.fromkeys(k for row in rows for k in row))
        file = csv.DictWriter(buf, fieldnames=cols)
        file.writeheader()
        for row in rows:
            file.writerow(
                {
                    k: (
                        "'" + v
                        if isinstance(v, str) and v.lstrip().startswith(("=", "@", "-", "+"))
                        else v
                    )
                    for k, v in row.items()
                }
            )
        atomic(out / "comparison.csv", buf.getvalue().encode("utf-8-sig"))
    return progress


def main():
    p = argparse.ArgumentParser(description="同样本、同顺序评测多种配置，每个批次独立保留和离线核验")
    p.add_argument("pack")
    p.add_argument("--out", type=Path, required=True, help="新的汇总输出目录")
    p.add_argument("--engines", nargs="+", default=LOCAL_BASELINES)
    p.add_argument("--allow-external", action="store_true", dest="allow")
    for key in ("track", "tag", "split"):
        p.add_argument("--" + key, default="")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--seed", type=int, default=42)
    evaluate(**vars(p.parse_args()))


if __name__ == "__main__":
    main()
