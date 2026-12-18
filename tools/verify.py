"""Execute offline data invariants without calling any engine or sending any document."""

import argparse
import warnings
from collections import Counter
from io import BytesIO

import pymupdf as fitz
import pypdfium2 as pdfium
from PIL import Image

from lab.core import DATA, catalog, dump, pair, require, save, sha
from lab.score import rates, score


def validate(pack, root=DATA, deep=False):
    seal, rows = catalog(pack, root)
    d = root / pack
    require(
        {p.name for p in (d / "truth").iterdir()} == {r["id"] + ".json" for r in rows.values()},
        "多余或缺失的答案文件",
    )
    require(
        {p.name for p in (d / "input").iterdir()} == {r["id"] + "." + r["ext"] for r in rows.values()},
        "多余或缺失的输入文件",
    )
    stats = Counter()
    sources = {r["sha256"]: r for r in rows.values()}
    groups = {}
    notes = {}
    linked = (
        catalog("hand", root)[1] if pack == "handgrid" and (root / "hand" / "seal.json").is_file() else {}
    )
    origins = set()
    conditions = set()
    require(
        seal["pages"] == sum(r["pages"] for r in rows.values())
        and seal["tracks"] == Counter(r["track"] for r in rows.values())
        and seal["scopes"] == Counter(r["scope"] for r in rows.values())
        and seal["groups"] == len({r["group"] for r in rows.values()}),
        "封存统计与明细不符",
    )
    if deep:
        fitz.TOOLS.mupdf_display_errors(False)
    for r in rows.values():
        b, t = pair(r, root)
        if r.get("base_sha256"):
            base = sources.get(r["base_sha256"])
            require(
                base and base["group"] == r["group"] and base["track"] == "native",
                "原版 PDF 不存在或同源关系不符",
            )
        if pack == "omni":
            require(t["original"]["page_info"]["image_path"] == r["source"], "上游图片路径不符")
        if pack == "xfund":
            require(
                t["original"]["img"]["fname"] == r["source"] and t["original"]["id"] == r["id"],
                "XFUND 路径不符",
            )
        if pack == "hforms":
            require(
                t["original"]["file_name"] == r["source"] and t["original"]["id"] == r["id"],
                "表单路径不符",
            )
        if pack == "olm":
            for condition in t["pages"][0]["checks"]:
                require(
                    condition["pdf"] == r["source"]
                    and condition["page"] == 1
                    and condition["id"] not in conditions,
                    "olm 原始条件引用错误",
                )
                conditions.add(condition["id"])
        if deep:
            if r["ext"] == "pdf":
                fitz.TOOLS.mupdf_warnings(reset=True)
                with fitz.open(stream=b, filetype="pdf") as doc:
                    require(not doc.needs_pass and len(doc) == r["pages"], "真实页数不符")
                    for p in doc:
                        require(
                            0 < p.rect.width < 40000
                            and 0 < p.rect.height < 40000
                            and p.rect.get_area() <= 600000000,
                            "页面尺寸异常",
                        )
                        p.get_pixmap(matrix=fitz.Matrix(0.25, 0.25))
                flags = fitz.TOOLS.mupdf_warnings(reset=True)
                if flags:
                    notes[r["id"]] = flags[:500]
                    stats["render_diagnostics"] += 1
                other = pdfium.PdfDocument(b)
                try:
                    require(len(other) == r["pages"], "PDFium 页数不符")
                    for page in other:
                        bitmap = page.render(scale=0.25)
                        require(bitmap.width > 0 and bitmap.height > 0, "PDFium 渲染失败")
                        bitmap.close()
                        page.close()
                        stats["cross_rendered"] += 1
                finally:
                    other.close()
            else:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", Image.DecompressionBombWarning)
                    with Image.open(BytesIO(b)) as im:
                        im.load()
                        require(im.format == {"jpg": "JPEG", "png": "PNG"}[r["ext"]], "图片编码不符")
                        if "width" in r:
                            require(im.size == (r["width"], r["height"]), "图片尺寸不符")
        for p in t["pages"]:
            stats["pages"] += 1
            stats["checks"] += len(p.get("checks", []))
            stats["tables"] += len(p.get("tables", []))
            for table in p.get("tables", []):
                stats["cells"] += len(table)
                if pack == "handgrid":
                    refs = [c for c in table if c.get("origin")]
                    require(len(refs) == 8, "手写行来源缺失")
                    for c in refs:
                        if linked:
                            row = linked[c["origin"]]
                            require(
                                row["sha256"] == c["origin_sha256"]
                                and pair(row, root)[1]["pages"][0]["text"] == c["text"],
                                "手写行与参考答案不符",
                            )
                            stats["linked_hand_cells"] += 1
                        origins.add(c["origin"])
        if r["scope"] == "full" and pack in ("starter", "extended", "office", "handgrid", "ledger30"):
            h = sha(dump(t["pages"]))
            require(groups.setdefault(r["group"], h) == h, "同源变体答案不一致")
        if r["scope"] in ("tables", "full"):
            oracle = {
                "paginated": True,
                "pages": [dict(text=p.get("text", ""), tables=p.get("tables", [])) for p in t["pages"]],
            }
            m = score(t, oracle)["counts"]
            values = rates(m)
            require(
                values["strict_full" if r["scope"] == "full" else "cell"] == 1,
                "标准答案自测失败 " + r["id"],
            )
            stats["self_test"] += 1
        if r["scope"] != "none":
            empty = score(t, {"paginated": True, "pages": []}, True)["counts"]
            require(not any(empty.get(k) for k in ["hits", "cells_ok", "verified_full"]), "空结果给分")
            stats["zero_test"] += 1
    if pack == "handgrid":
        require(len(origins) == 512, "手写行来源重复")
    return dict(seal=seal, checked=len(rows), deep=deep, stats=stats, render_warnings=notes)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("packs", nargs="*")
    p.add_argument("--deep", action="store_true")
    p.add_argument("--save", action="store_true")
    args = p.parse_args()
    for pack in args.packs or sorted(
        d.parent.name for d in DATA.glob("*/seal.json") if not d.parent.name.startswith(".")
    ):
        result = validate(pack, deep=args.deep)
        if args.save:
            save(DATA.parent / "reports" / f"verify-{pack}.json", result)
        print(pack, result["checked"], result["stats"], flush=True)
