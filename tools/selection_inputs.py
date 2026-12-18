"""Create answer-free inputs for local OCR. Never forward the extension to a hosted service."""

from __future__ import annotations

import argparse
from io import BytesIO
from pathlib import Path

from PIL import Image

from lab.core import atomic, catalog, checked, hashfile, paths, require, save, sha
from lab.jobs import plan_for
from lab.media import render

from .selection_study import BASE


def enlarge_tables(out):
    """Separate paired diagnostic. No sharpening, new source data, or changes to the original pack."""
    out.mkdir(parents=True, exist_ok=False)
    manifest = []
    for uid, i in catalog("complex300")[1].items():
        if i["scope"] != "tables":
            continue
        source = checked(paths(i)[0], i["sha256"])
        with Image.open(BytesIO(source)) as im:
            require(max(im.size) <= 700 and i["pages"] == 1, "复核小图范围")
            buf = BytesIO()
            im.convert("RGB").resize((im.width * 3, im.height * 3), Image.Resampling.BICUBIC).save(
                buf, "PNG"
            )
        data = buf.getvalue()
        name = sha(data) + ".png"
        atomic(out / name, data)
        manifest.append(dict(pack=i["pack"], id=uid, input_sha256=i["sha256"], images=[name]))
    require(len(manifest) == 64, "表格清单变化")
    save(out / "all.json", manifest)
    return manifest


def prepare(out, extension=False):
    out.mkdir(parents=True, exist_ok=False)
    items = {}
    for run in BASE:
        for i in plan_for(run)["items"]:
            items[i["id"]] = i
    require(len(items) == 15 and sum(x["pages"] for x in items.values()) == 29, "请核对共同集")
    if extension:
        for uid, item in catalog("complex300")[1].items():
            require(uid not in items or items[uid] == item, "同名样本冲突")
            items[uid] = item
    manifest = []
    for uid, i in items.items():
        raw = checked(paths(i)[0], i["sha256"])
        images = []
        # Two poster-sized PDFs would exceed the renderer's pixel limit at 160 DPI.
        dpi = 120 if uid in {"ol-dd803668073629fa", "ol-f71cfb0920073f27"} else 160
        for n in range(1, i["pages"] + 1):
            data = render(raw, i["ext"], n, dpi, False)
            name = sha(data) + ".png"
            if not (out / name).exists():
                atomic(out / name, data)
            require(hashfile(out / name) == sha(data), "渲染输入不符")
            images.append(name)
        manifest.append(
            dict(
                pack=i["pack"],
                id=uid,
                input_sha256=i["sha256"],
                images=images,
                dpi=dpi if i["ext"] == "pdf" else None,
            )
        )
    save(out / "all.json", manifest)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--extension", action="store_true")
    group.add_argument("--upscale-tables", action="store_true")
    args = parser.parse_args()
    print(len(enlarge_tables(args.out) if args.upscale_tables else prepare(args.out, args.extension)))
