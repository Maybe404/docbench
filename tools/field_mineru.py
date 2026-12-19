"""Offline replay of the official MinerU VLM ZIPs for pdf100 and ledger30.

Use full.md for the single-page benchmark and the content list for documents.
The optional diagnostics replay *all* multi-page documents with either
the original table bodies or complete table blocks (including captions
and footnotes) before merging. Neither relies on scores or answers.
"""

from __future__ import annotations

import argparse
import math
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

from lab.adapters import MAX_REPLY
from lab.core import catalog, checked, dump, loads, pair, read, require, sha
from lab.providers import page_prediction, zip_evidence
from tools.field_replay import ROOT, SEALS, immutable
from tools.field_study import analyze

PARAMS = dict(model_version="vlm", language="ch", is_ocr=False, enable_table=True, enable_formula=True)


def member(z, name):
    matches = [i for i in z.infolist() if i.filename.split("/")[-1] == name]
    require(len(matches) == 1 and matches[0].file_size <= MAX_REPLY, f"缺失、重复或过大的 {name}")
    return z.read(matches[0])


def original_tables(layout, groups, *, captions=False):
    """Bind each content-list table to one pre-merge HTML span on its own page."""
    out = deepcopy(groups)
    for page, group in zip(layout["pdf_info"], out, strict=True):
        width, height = page["page_size"]
        require(width > 0 and height > 0, "MinerU 页面尺寸异常")
        tables = [b for b in page["preproc_blocks"] if b["type"] == "table"]
        for entry in group:
            if entry["type"] != "table":
                continue
            # Content-list coordinates are quantized to units of 1/1000 page.
            matches = [
                block
                for block in tables
                if all(
                    abs(x * 1000 / scale - y) < 1
                    for x, scale, y in zip(
                        block["bbox"], (width, height, width, height), entry["bbox"], strict=True
                    )
                )
            ]
            require(len(matches) == 1, "MinerU 表格位置缺失或存在歧义")
            block = matches[0]
            tables.remove(block)
            bodies = [
                span["html"]
                for part in block["blocks"]
                if part["type"] == "table_body"
                for line in part["lines"]
                for span in line["spans"]
                if span.get("html")
            ]
            require(len(bodies) == 1, "MinerU 原页表格内容不唯一")
            entry["table_body"] = bodies[0]
            if captions:
                for kind in ("table_caption", "table_footnote"):
                    lines = [line for b in block["blocks"] if b["type"] == kind for line in b["lines"]]
                    require(
                        all(s["type"] == "text" for line in lines for s in line["spans"]),
                        "MinerU 表题或表注含未支持的非文本元素",
                    )
                    entry[kind] = ["".join(s["content"] for s in line["spans"]) for line in lines]
        require(not tables, "MinerU 原页表格未匹配")
    return out


def document(folder, row, *, original_pages=False, captions=False):
    uid = row["id"]
    receipt = read(folder / (uid + ".json"))
    n = row["pages"]
    require(
        receipt["state"] == "verified"
        and receipt["pack"] == row["pack"]
        and receipt["id"] == uid
        and receipt["input_sha256"] == row["sha256"]
        and receipt["pages"] == n
        and dump(receipt["params"]) == dump(PARAMS)
        and receipt["batch_id"]
        and 0 < receipt["seconds"] < math.inf,
        "MinerU 回执与任务不一致",
    )
    data = checked(folder / (uid + ".zip"), receipt["zip_sha256"])
    with ZipFile(BytesIO(data)) as z:
        require(
            len(data) == receipt["size"]
            and sum(i.file_size for i in z.infolist()) <= 512 * 1024 * 1024
            and z.testzip() is None,
            "MinerU 存档大小或 CRC 异常",
        )
        md = member(z, "full.md")
        layout = loads(member(z, "layout.json"))
        groups = zip_evidence(z, n, MAX_REPLY)["page_blocks"]
        require(
            sha(md) == receipt["markdown_sha256"]
            and layout["_version_name"] == receipt["version"]
            and [len(g) for g in groups] == receipt["blocks"],
            "MinerU 导出与采集记录不一致",
        )
    # 'done' and verified pagination are observable. There is no per-block
    # finish_reason in this API. An empty page stays empty, with its original index.
    if n == 1:
        pages = [dict(number=1, markdown=md.decode("utf-8-sig"), complete=True)]
    else:
        if original_pages or captions:
            groups = original_tables(layout, groups, captions=captions)
        pages = [
            dict(number=p["number"], markdown=p["literal"], complete=True, warnings=p["warnings"])
            for p in page_prediction(groups, n)["pages"]
        ]
    return dict(
        id=uid,
        sha256=row["sha256"],
        truth_sha256=row["truth_sha256"],
        pages=pages,
        document_seconds=receipt["seconds"],
        source=sha(dump(receipt)),
        zip_sha256=receipt["zip_sha256"],
        backend=layout.get("_backend"),
        effort=layout.get("_effort"),
        ocr=layout.get("_ocr_enable"),
        version=receipt["version"],
    )


def compile_mineru(pack, root=ROOT, *, original_pages=False, captions=False):
    seal, rows = catalog(pack)
    digest = SEALS[pack][0]
    require(seal["sha256"] == digest, "样本清单已变")
    folder = root / pack
    name = "mineru_blocks" if captions else "mineru_pages" if original_pages else "mineru"
    items = {}
    for uid, row in rows.items():
        if (original_pages or captions) and row["pages"] == 1:
            continue
        pair(row)
        items[uid] = document(folder / "mineru", row, original_pages=original_pages, captions=captions)
    require(len({v["zip_sha256"] for v in items.values()}) == len(items), "MinerU 响应重复")
    obj = dict(pack=pack, seal=digest, methods={name: items}, config={name: sha(dump(PARAMS))})
    immutable(folder / (name + "-evidence.json"), obj)
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", choices=list(SEALS))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--original-pages", action="store_true", help="pre-merge table bodies")
    mode.add_argument("--with-captions", action="store_true", help="pre-merge bodies, captions and notes")
    parser.add_argument("--record", action="store_true", help="publish a local offline run and verify it")
    args = parser.parse_args()
    source = compile_mineru(args.pack, original_pages=args.original_pages, captions=args.with_captions)
    results = analyze(source, publish=args.record)
    (name,) = source["methods"]
    immutable(ROOT / args.pack / (name + "-study.json"), results)
    print(args.pack, sha(dump(results)))


if __name__ == "__main__":
    main()
