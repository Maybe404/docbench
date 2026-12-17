"""Optional, independently versioned challenge packs. Never merge their scores with production data."""

from __future__ import annotations

import argparse
from collections import defaultdict
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from lab.core import DATA, ROOT, build, hashfile, loads, read, require, sha
from lab.formats import cell, table_text
from tools.prepare import image, omnichecks, source


@lru_cache(maxsize=1)
def pinned():
    return read(ROOT / "config/sources.json")


def asset(key):
    f = ROOT / key
    require(hashfile(f) == pinned()[key][1], "哈希不符 " + key)
    return f.read_bytes()


def physical(root):
    data = read(source("real5/OmniDocBench.json"))
    lookup = {Path(x["page_info"]["image_path"]).stem: (i, x) for i, x in enumerate(data)}
    require(len(lookup) == len(data) == 1355, "上游文件标识重复")
    counts = defaultdict(set)
    info = {
        "coverage": "Real5 五种实拍环境抽样。同组重复，参考 OmniDocBench v1.5。原版坐标不适用于变形图。",
        "gt_rev": "91fe284bbfacfa687959ae3eb00846ca852aa907",
    }
    with build("real5", "Real5 · 实拍压力集", info, root) as b:
        for name in sorted(pinned()):
            if not name.startswith("sources/real5/Real5-"):
                continue
            kind = Path(name).parent.name.removeprefix("Real5-OmniDocBench-").lower()
            key = Path(name).stem
            index, x = lookup[key]
            require(Path(name).name == x["page_info"]["image_path"], "上游扩展名不一致")
            require(kind not in counts[key], "同场景重复")
            counts[key].add(kind)
            content = asset(name)
            ext, w, h = image(content)
            p = omnichecks(x)
            for c in p["checks"]:
                c.pop("poly", None)
            scope = "partial" if p["tables"] or p["checks"] else "none"
            attr = x["page_info"]["page_attribute"]
            b.add(
                f"r5-{index:04}-{kind}",
                content,
                ext,
                dict(scope=scope, pages=[p]),
                track=kind,
                tags=[attr["data_source"], attr["language"]] + (["table"] if p["tables"] else []),
                group=key,
                source=Path(name).name,
                n=1,
                width=w,
                height=h,
                split="stress",
            )
        require(len(counts) == 42 and all(len(v) == 5 for v in counts.values()), "缺少配对场景")
        print("real5", len(b.rows))


def simulated(root):
    d = source("hforms/metadata.jsonl")
    with build(
        "hforms",
        "模拟手填 · 英文表单",
        {"coverage": "Hyperbots，CC BY 4.0。只核对非空字段值是否出现，未测签名、勾选和字段归属。"},
        root,
    ) as b:
        for line in d.read_bytes().splitlines():
            x = loads(line)
            name = x["file_name"]
            require(Path(name).stem == x["id"], "表单 ID 不符")
            data = asset("sources/hforms/" + name)
            ext, w, h = image(data)
            checks = []
            for i, item in enumerate(x["fields"]):
                if not item["value"].strip():
                    continue
                checks.append(
                    dict(id=str(i), type="entity", kind=item["key"], text=item["value"], box=item["bbox"])
                )
            require(checks, "缺少答案")
            b.add(
                x["id"],
                data,
                ext,
                dict(scope="partial", pages=[dict(number=1, checks=checks)], original=x),
                track=x["doc_type"],
                tags=[x["ink"], "simulated"],
                group=x["writer_font"],
                source=name,
                n=1,
                width=w,
                height=h,
            )
        require(len(b.rows) == 100, "缺少英文表单")
        print("hforms", len(b.rows))


def chinese(root):
    import pyarrow.parquet as pq

    f = source("hand/test.parquet")
    meta = dict(
        coverage="Teklia / CASIA-HWDB2-line 测试行，中文手写。保留上游转写和标点，同文行归同组。使用前核查原始授权。"
    )
    with build("hand", "中文手写 · 单行", meta, root) as b:
        i = 0
        for batch in pq.ParquetFile(f).iter_batches(batch_size=128):
            for row in batch.to_pylist():
                data = row["image"]["bytes"]
                s = row["text"]
                ext, w, h = image(data)
                b.add(
                    f"line-{i:05}",
                    data,
                    ext,
                    dict(scope="full", pages=[dict(number=1, text=s)]),
                    track="handwritten",
                    tags=["chinese", "short" if len(s) <= 15 else "long-line"],
                    group=sha(s.encode()),
                    source=f"test.parquet#{i}",
                    n=1,
                    width=w,
                    height=h,
                )
                i += 1
        require(len(b.rows) == 10441, "缺少中文手写样本")
        print("hand", len(b.rows))


def mix(root):
    """Use complete lines as visual cells; no OCR or crop-to-character approximations."""
    import pymupdf as mu
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    from lab.core import catalog, pair
    from tools.synth import FONT, fonts

    fonts()
    _, rows = catalog("hand", root)
    seen = set()
    pool = []
    for r in rows.values():
        if r["group"] in seen or "short" not in r["tags"]:
            continue
        seen.add(r["group"])
        pool.append(r)
    require(len(pool) >= 512, "手写短行不足")
    meta = dict(
        coverage="真实手写行 + 程序编排列格。每格记录原图哈希和来源。非真人整表，勿与 hand 合并统计。"
    )
    with build("handgrid", "中文手写行 · 合成复杂表格 PDF", meta, root) as b:
        for i in range(64):
            items = pool[8 * i : 8 * i + 8]
            buf = BytesIO()
            c = canvas.Canvas(buf, pagesize=(880, 528), invariant=True)
            # Record rows first; use the same cell objects to lay out printed labels.
            t = [
                cell(1, 1, "组别", 2),
                cell(1, 2, "手写摘录", 1, 2),
                cell(2, 2, "左栏"),
                cell(2, 3, "右栏"),
            ]
            sources = {}
            for j, r in enumerate(items):
                row = 3 + j // 2
                col = 2 + j % 2
                if j % 4 == 0:
                    t.append(cell(row, 1, ["甲", "乙"][j // 4], 2))
                data, ref = pair(r, root)
                t.append(cell(row, col, ref["pages"][0]["text"]))
                sources[row, col] = (data, r)
            x = [20, 100, 480, 860]
            y = [24, 62, 100, 201, 302, 403, 504]
            for item in t:
                r, k = item["r"], item["c"]
                left = x[k - 1]
                bottom = 528 - y[r - 1 + item["rs"]]
                w = x[k - 1 + item["cs"]] - left
                h = y[r - 1 + item["rs"]] - y[r - 1]
                c.setLineWidth(0.7)
                if i % 2 == 0 or r < 3 or k == 1:
                    c.rect(left, bottom, w, h, stroke=1, fill=0)
                if (r, k) in sources:
                    data, a = sources[r, k]
                    scale = min((w - 14) / a["width"], (h - 16) / a["height"])
                    ww = a["width"] * scale
                    hh = a["height"] * scale
                    require(hh >= 18, "手写行高度过小")
                    c.drawImage(
                        ImageReader(BytesIO(data)), left + (w - ww) / 2, bottom + (h - hh) / 2, ww, hh
                    )
                    item["origin"] = a["id"]
                    item["origin_sha256"] = a["sha256"]
                else:
                    c.setFont(FONT, 16)
                    c.drawCentredString(left + w / 2, bottom + h / 2 - 5, item["text"])
            c.showPage()
            c.save()
            mixed = buf.getvalue()
            with mu.open(stream=mixed, filetype="pdf") as doc:
                require(len(doc[0].get_images()) == 8, "手写行缺失")
                raster = doc[0].get_pixmap(dpi=180)
                scan = mu.open()
                page = scan.new_page(width=880, height=528)
                page.insert_image(page.rect, stream=raster.tobytes("png"))
                require(
                    not page.get_text() and page.get_pixmap(dpi=180).samples == raster.samples,
                    "扫描图不一致",
                )
                scanned = scan.tobytes(deflate=True, no_new_id=True)
                scan.close()
            for mode, data in [("mixed", mixed), ("scan", scanned)]:
                b.add(
                    f"hg-{i:03}-{mode}",
                    data,
                    "pdf",
                    dict(scope="full", pages=[dict(number=1, text=table_text(t), tables=[t])]),
                    track=mode,
                    tags=["handwritten", "synthetic-grid", "partial-borders" if i % 2 else "grid"],
                    group=f"hg-{i}",
                    n=1,
                    source="program/hand-grid",
                    split="stress",
                )
        print("handgrid", len(b.rows))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("packs", nargs="+")
    p.add_argument("--root", type=Path, default=DATA)
    a = p.parse_args()
    for k in a.packs:
        {"real5": physical, "hand": chinese, "hforms": simulated, "handgrid": mix}[k](a.root)
