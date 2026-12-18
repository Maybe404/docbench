"""Summarize complex300 by annotation scope. Keep document-level rows and source groups."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import pymupdf

from lab import service
from lab.core import RUNS, Invalid, catalog, hashfile, pair, read, require, save
from lab.jobs import plan_for
from lab.score import rates, score

from .selection_study import BASE, LOCAL, PIXEL, WORK, local_ocr, timings


def summarize(rows):
    total = Counter()
    for r in rows:
        total.update(r["counts"])
    return dict(
        files=len(rows),
        pages=sum(r["pages"] for r in rows),
        status=Counter(x["status"] for x in rows),
        any_table=sum(bool(r["counts"].get("pred_tables")) for r in rows),
        counts=total,
        rates=rates(total),
        timing=timings(x["seconds"] for x in rows),
    )


def extension(engine):
    _, items = catalog("complex300")
    core = {r["id"] for r in plan_for(BASE[0])["items"]}
    zoom = engine == "apple_3x"
    if zoom:
        items = {k: v for k, v in items.items() if v["scope"] == "tables"}
    where = WORK / ("large" if zoom else "inputs")
    manifest = {r["id"]: r for r in read(where / "all.json") if r["pack"] == "complex300"}
    require(set(manifest) == set(items) and len(items) == (64 if zoom else 300), "扩展清单变化")
    records = {}
    if engine in LOCAL:
        run = read(WORK / (engine + ".json"))["extension"]
        require(service.replay(run) == 140 and plan_for(run)["engine"]["id"] == engine, "本地批次不一致")
        records = {r["id"]: r for r in read(RUNS / run / "rows.json")}
        require(set(records) == {uid for uid, i in items.items() if i["ext"] == "pdf"}, "PDF 选择变化")
    entries = []
    for uid, i in items.items():
        if engine in LOCAL and uid not in records:
            continue
        data, truth = pair(i)
        error = None
        if engine in LOCAL:
            r = records[uid]
            status, tm, counts = r["status"], r["elapsed"], r["counts"]
            digest = r["files"].get("prediction.json")
        else:
            source = read(WORK / engine / (uid + ".json"))
            images = manifest[uid]["images"]
            require(source["images"] == images and len(images) == i["pages"], "渲染清单不一致")
            require(
                manifest[uid]["input_sha256"] == i["sha256"]
                and all(hashfile(where / key) + ".png" == key for key in images),
                "渲染文件损坏",
            )
            try:
                p, tm, digest = local_ocr(engine, i)
            except Invalid as exc:
                if str(exc) != "单元格重叠":
                    raise
                error = str(exc)
                p = {"pages": [], "paginated": True}
                tm = source["elapsed"]
                digest = hashfile(WORK / engine / (uid + ".json"))
            empty = not any(x["text"].strip() or x["tables"] for x in p["pages"])
            status = "failed" if error else "empty" if empty else "ok"
            counts = score(truth, p, empty)["counts"]
        no_layer = None
        if i["ext"] == "pdf":
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                no_layer = sum(not p.get_text().strip() for p in doc)
        entries.append(
            dict(
                id=uid,
                source=i["original_pack"],
                scenario=i["scenario"],
                scope=i["scope"],
                group=i["group"],
                pages=i["pages"],
                no_layer=no_layer,
                shared=uid in core,
                status=status,
                counts=counts,
                seconds=tm,
                digest=digest,
                error=error,
            )
        )
    require(len(entries) == (140 if engine in LOCAL else len(items)), "扩展测试不完整")
    stats = {}
    for key in ("scope", "source", "scenario"):
        stats[key] = {
            v: summarize([x for x in entries if x[key] == v]) for v in sorted({r[key] for r in entries})
        }
    if not zoom:
        stats["extra_full"] = summarize([r for r in entries if not r["shared"] and r["scope"] == "full"])
    return dict(rows=entries, **stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("engines", nargs="+", choices=LOCAL + PIXEL + ("apple_3x",))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for name in args.engines:
        path = args.out / (name + ".json")
        require(not path.exists(), "拒绝覆盖已有汇总")
        result = extension(name)
        save(path, result)
        print(name, len(result["rows"]), result["scope"].keys(), flush=True)
