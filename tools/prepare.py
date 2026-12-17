"""Convert upstream records. Identities come from upstream keys, not sorted filenames."""

import argparse
import re
import warnings
from collections import Counter, defaultdict
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pymupdf as fitz
from PIL import Image

from lab.core import (
    DATA,
    ROOT,
    Invalid,
    build,
    grid,
    hashfile,
    loads,
    read,
    require,
    save,
    sha,
)
from lab.formats import html_table


def source(rel):
    path = ROOT / "sources" / rel
    h = read(ROOT / "config/sources.json")[f"sources/{rel}"][1]
    require(hashfile(path) == h, "源文件校验失败 " + rel)
    return path


def image(b):
    with warnings.catch_warnings():
        # Only accepts hash-pinned upstream packs. Cap enormous known newspaper scans.
        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
        with Image.open(BytesIO(b)) as im:
            w, h = im.size
            require(w * h <= 150_000_000, "图像过大")
            im.load()
            return {"JPEG": "jpg", "PNG": "png"}[im.format], w, h


def indexed(pack):
    d = read(ROOT / (pack + ".blobs"))
    path = ROOT / pack
    files = {}
    import hashlib

    for i in d["siblings"]:
        p = path / i["rfilename"]
        if "lfs" in i:
            require(hashfile(p) == i["lfs"]["sha256"], "上游哈希不符 " + p.name)
        else:
            b = p.read_bytes()
            require(
                hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest() == i["blobId"],
                "Git 哈希不符 " + p.name,
            )
        files[i["rfilename"]] = p
    return d["sha"], files


def omnichecks(x):
    blocks = sorted(
        x["layout_dets"], key=lambda b: b.get("order") if type(b.get("order")) is int else 10**6
    )
    p = {"number": 1, "checks": [], "tables": [], "skipped": []}
    for i, b in enumerate(blocks):
        kind = b["category_type"]
        s = b.get("text", "")
        if b.get("ignore"):
            continue
        if kind == "table":
            try:
                p["tables"].append(html_table(b["html"]))
            except Exception as e:
                p["skipped"].append({"kind": kind, "reason": str(e)[:120]})
        elif (
            kind
            in (
                "text_block",
                "title",
                "table_caption",
                "figure_caption",
                "code_txt",
                "reference",
                "page_footnote",
                "table_footnote",
                "figure_footnote",
            )
            and s.strip()
        ):
            p["checks"].append(
                dict(
                    id=f"b{i}", type="block", text=s, kind=kind, order=b.get("order"), poly=b.get("poly")
                )
            )
        elif kind == "equation_isolated" and b.get("latex", "").strip():
            p["checks"].append(dict(id=f"e{i}", type="math", math=b["latex"], poly=b.get("poly")))
    if p["skipped"]:
        # A skipped table shifts ordinal positions. Exclude all tables on this page.
        p["tables"] = []
    return p


def omni(root):
    rev, files = indexed("OmniDocBench")
    d = read(files["OmniDocBench.json"])
    seen = set()
    with build(
        "omni",
        "OmniDocBench · 页面局部检查",
        {"rev": rev, "coverage": "图片与上游原始标注。正文片段、LaTeX 字符串和表格检查，非官方综合分。"},
        root,
    ) as b:
        for i, x in enumerate(d):
            pi = x["page_info"]
            at = pi["page_attribute"]
            n = pi["image_path"]
            data = files["images/" + n].read_bytes()
            ext, w, h = image(data)
            require(n not in seen and (w, h) == (pi["width"], pi["height"]), "重复图片或尺寸不符")
            seen.add(n)
            p = omnichecks(x)
            scope = "partial" if p["tables"] or p["checks"] else "none"
            tags = [at["language"], at["layout"], *(a for a in at["special_issue"] if a != "None")]
            if p["tables"]:
                tags.append("table")
            uid = f"om-{i:04}"
            if sha(data) in b.inputs:
                print("repeat", n)
                continue
            b.add(
                uid,
                data,
                ext,
                dict(scope=scope, pages=[p], original=x),
                track=at["data_source"],
                tags=tags,
                group=re.sub(r"(_page)?_\d+\.\w+$", "", n),
                source=n,
                n=1,
            )
        require(len(seen) == sum(f.startswith("images/") for f in files), "漏图")
        print("OMNI", len(b.rows), Counter(x["scope"] for x in b.rows))


def olm(root):
    rev, files = indexed("olmOCR-bench")
    entries = defaultdict(list)
    seen = set()
    for k, f in sorted(files.items()):
        if not k.endswith(".jsonl"):
            continue
        for num, line in enumerate(f.read_bytes().splitlines(), 1):
            if not line.strip():
                continue
            x = loads(line)
            require(x["page"] == 1 and x["id"] not in seen, "重复或超界测试")
            seen.add(x["id"])
            x["_row"] = f"{f.name}:{num}"
            entries[x["pdf"]].append(x)
    prefix = "bench_data/pdfs/"
    require(
        set(entries) == {p[len(prefix) :] for p in files if p.endswith(".pdf")}, "PDF 与条件未完全关联"
    )
    with build(
        "olm",
        "olmOCR-Bench · PDF 条件检查",
        {"rev": rev, "coverage": "局部条件，非官方分数。公式只检查字面，baseline 仅存档。"},
        root,
    ) as b:
        for name, checks in sorted(entries.items()):
            data = files[prefix + name].read_bytes()
            with fitz.open(stream=data, filetype="pdf") as doc:
                require(len(doc) == 1, "预期单页 PDF")
                p = doc[0]
                kind = "has_text" if p.get_text().strip() else "no_text"
                if p.get_images():
                    kind += "_image"
            uid = "ol-" + sha(name.encode())[:16]
            b.add(
                uid,
                data,
                "pdf",
                dict(scope="checks", pages=[dict(number=1, checks=checks)]),
                track=name.split("/")[0],
                tags=[kind] + [x["type"] for x in checks],
                group=re.sub(r"_pg\d+(?:_pg\d+)?\.pdf$", "", name),
                source=name,
                n=1,
            )
        print("OLM", len(b.rows), len(seen))


def xfund(root):
    d = read(source("xfund/zh.val.json"))["documents"]
    with (
        ZipFile(source("xfund/zh.val.zip")) as archive,
        build(
            "xfund",
            "XFUND · 中文表单",
            {"rev": "v1.0 zh.val", "coverage": "CC BY-NC-SA 4.0。局部实体文本召回，不核验键值关系。"},
            root,
        ) as b,
    ):
        require(len(d) == len(set(archive.namelist())) == len(archive.namelist()), "图片数量不匹配")
        for x in d:
            n = x["img"]["fname"]
            data = archive.read(n)
            ext, w, h = image(data)
            require(
                (w, h) == (x["img"]["width"], x["img"]["height"]) and Path(n).stem == x["id"],
                "表单尺寸或 ID 不匹配",
            )
            checks = [
                dict(id=str(t["id"]), type="entity", text=t["text"], kind=t["label"], box=t["box"])
                for t in x["document"]
                if t["text"].strip()
            ]
            b.add(
                x["id"],
                data,
                ext,
                dict(scope="partial", pages=[dict(number=1, checks=checks)], original=x),
                track="form",
                tags=["chinese"],
                group=x["uid"],
                source=n,
                n=1,
                split="val",
            )
        print("XFUND", len(b.rows))


def upstream_table(d):
    """Rebuild the HTML skeleton and independently check every slot against OTSL."""
    t = html_table("<table>" + "".join(d["html"]) + "</table>", rect=True)
    pos = grid(t, rect=True)
    require(len(d["cells"]) == 1 and len(t) == len(d["cells"][0]), "cell_count")
    h, w = d["rows"], d["cols"]
    require(len(pos) == h * w and len(d["otsl"]) == h * (w + 1), "grid_size")
    for x, c in zip(t, d["cells"][0]):
        x["text"] = "".join(
            s for s in c["tokens"] if not re.fullmatch(r"</?(?:sup|sub|b|i|underline)>", s)
        )
    for r in range(1, h + 1):
        line = d["otsl"][(r - 1) * (w + 1) : r * (w + 1)]
        require(line[-1] == "nl", "line_break")
        for k, s in enumerate(line[:-1], 1):
            x = t[pos[r, k]]
            if x["r"] == r and x["c"] == k:
                require(s in ("fcel", "ecel"), "anchor")
                require((s == "ecel") == (not x["text"].strip()), "empty_text")
            else:
                expected = "xcel" if x["r"] != r and x["c"] != k else ("ucel" if x["r"] != r else "lcel")
                require(s == expected, "span")
    return t


def tables(root, pack):
    import pyarrow.parquet as pq

    split = "test" if pack == "fin" else "val"
    title = "FinTabNet · 财报表格" if pack == "fin" else "PubTabNet · 科研表格"
    info = {
        "split": split,
        "coverage": "Docling OTSL 转换版，图片裁剪。按位置、跨度和文字比较。",
        "files": [],
    }
    issues = []
    seen = set()
    dups = defaultdict(list)
    count = 0
    with build(pack, title, info, root) as b:
        for rel in sorted(read(ROOT / "config/sources.json")):
            if not rel.startswith(f"sources/{pack}/"):
                continue
            path = source(rel[8:])
            info["files"].append(rel)
            for batch in pq.ParquetFile(path).iter_batches(batch_size=64):
                for d in batch.to_pylist():
                    count += 1
                    name = d["filename"]
                    uid = pack + "-" + str(d["imgid"])
                    require(d["split"] == split and uid not in seen, "split/id")
                    seen.add(uid)
                    data = d["image"]["bytes"]
                    digest = sha(data)
                    try:
                        ext, w, h = image(data)
                        t = upstream_table(d)
                        require(any(c["text"].strip() for c in t), "empty_table")
                    except (Invalid, ValueError, KeyError) as e:
                        issues.append([uid, name, "invalid:" + str(e)])
                        continue
                    if digest in b.inputs:
                        other = b.inputs[digest]
                        dup = (
                            "duplicate"
                            if read(b.path / "truth" / (other + ".json"))["pages"][0]["tables"][0] == t
                            else "conflict"
                        )
                        issues.append([uid, name, dup + ":" + other])
                        if dup == "conflict":
                            dups[other].append(uid)
                        continue
                    tags = ["merged" if any(c["rs"] > 1 or c["cs"] > 1 for c in t) else "simple"]
                    if len(t) >= 100:
                        tags.append("dense")
                    b.add(
                        uid,
                        data,
                        ext,
                        dict(scope="tables", pages=[dict(number=1, tables=[t])]),
                        track="table",
                        tags=tags,
                        group=name.split(".pdf")[0] if pack == "fin" else name.split("_")[0],
                        source=name,
                        n=1,
                        split=split,
                        width=w,
                        height=h,
                    )
        for r in b.rows:
            if r["id"] in dups:
                issues.append([r["id"], r["source"], "conflicting_source"])
        # Never use either side of a conflicting duplicate.
        b.rows = [r for r in b.rows if r["id"] not in dups]
        for uid in dups:
            (b.path / "truth" / (uid + ".json")).unlink()
            (b.path / "input" / (uid + ".png")).unlink()
        save(b.path / "excluded.json", issues)
        info.update(
            total=count, excluded=len(issues), reasons=Counter(i[2].split(":")[0] for i in issues)
        )
        require(len(b.rows) + len(issues) == count, "分组计数错误")
        print(pack, count, len(b.rows), Counter(i[2].split(":")[-1] for i in issues).most_common(12))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("packs", nargs="+", choices=["fin", "pubtab", "xfund", "olm", "omni"])
    p.add_argument("--root", type=Path, default=DATA)
    a = p.parse_args()
    for k in a.packs:
        if k in ("fin", "pubtab"):
            tables(a.root, k)
        else:
            globals()[k](a.root)
