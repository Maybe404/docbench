"""Build a local, self-contained case reader from the replayed study and authorized PDF excerpts."""

from __future__ import annotations

import argparse
import base64
import csv
import gzip
import json
from collections import Counter
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from markdown_it import MarkdownIt

from lab.core import catalog, checked, dump, hashfile, pair, read, require, sha
from lab.score import compact, differences, tables

from .selection_checks import analyze, evaluate
from .selection_export import ORDER, case_state, export, summary
from .selection_study import PRIVATE, WORK, page_shape

VIEW = Path(__file__).with_name("selection_view")
# The reader embeds a written analysis of one specific release. Other runs can
# still use selection_export, without inheriting these manually reviewed claims.
STUDY_SHA256 = "ac8fa9906152634b6d27dcb6fc0f583b5fd479208e47cd97c092e8bf8953f944"
PRINT_SHA256 = "66560c3b54a46355b2d0cd4eb52ec3f6ed0281a8234b6f317385c122ee3c7e34"
TABLES_SHA256 = "d725b02a36958b9912963830231939028b0b82dccd0258c7d79ce65082495adc"
SAMPLES = {
    "s00020-mixed": "林地样方复查 · 混合页",
    "s00049-wrong-ocr": "物资交接 · 错误文字层",
    "s00076-tilt": "物资交接 · 倾斜扫描",
    "office-014-weasyprint-mapping": "办公用品 · 错误字符映射",
    "s00056-wrong-ocr": "河流水质 · 错误文字层",
    "s00025-alternating": "物资交接 · 交替页面",
    "s00026-mixed": "机房能耗 · 内有空白页",
    "s00047-row": "项目经费 · 双栏",
    "s00118-low": "物资交接 · 低分辨率双表",
    "s00087-photo": "物资交接 · 拍照无线框",
    "labor08": "工资统计 · 月报与季报",
    "health12": "卫生规范 · 健康体检表",
    "health86": "卫生规范 · 体质辨识",
    "health05": "卫生规范 · 流程图",
    "health44": "卫生规范 · 生长曲线",
}


def encoded(binary):
    return base64.b64encode(binary).decode("ascii")


def article():
    """Render the published analysis in place, without fetching any external images."""
    docs = VIEW.parents[1] / "docs"
    text = (docs / "SELECTION.md").read_text(encoding="utf-8")
    body = text.split("\n## 1 · ", 1)[1].split("\n[逐份指标]", 1)[0]
    source = "1 · " + body
    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    allowed = {"selection/" + n + ".png" for n in ("handover", "word", "columns", "mapping")}
    parts = []
    for section in source.strip().split("\n## "):
        title, rest = section.split("\n", 1)
        tokens = md.parse(rest)
        for token in tokens:
            for child in token.children or []:
                if child.type == "image":
                    src = child.attrGet("src")
                    require(src in allowed, "只内嵌已确认的合成样本裁图")
                    child.attrSet("src", "data:image/png;base64," + encoded((docs / src).read_bytes()))
                if child.type == "link_open":
                    require(str(child.attrGet("href")).startswith("https://"), "请核对引用地址")
                    child.attrSet("target", "_blank")
                    child.attrSet("rel", "noopener noreferrer")
        html = md.renderer.render(tokens, md.options, {})
        html = html.replace("<table>", '<div class="scroll"><table>').replace(
            "</table>", "</table></div>"
        )
        parts.append(f"<details><summary>{escape(title)}</summary>{html}</details>")
    require(len(parts) == 11, "请核对正文分节")
    return "\n".join(parts)


def preview(page):
    scale = min(2.3, 1570 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    return dict(w=page.rect.width, h=page.rect.height, jpg=encoded(pix.tobytes("jpg", jpg_quality=83)))


def materials(study):
    items = study["items"]
    require(set(i["id"] for i in items) == set(SAMPLES) and len(items) == 15, "核对允许嵌入的原件")
    result = {}
    prints = {}
    for i in items:
        uid = i["id"]
        data, truth = pair(i)
        pages = []
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            for n, page in enumerate(pdf):
                p = preview(page)
                if i["scope"] == "full":
                    ref = truth["pages"][n]
                    p.update(
                        text=ref["text"],
                        tables=ref.get("tables", []),
                        shapes=[page_shape(t) for t in ref.get("tables", [])],
                    )
                pages.append(p)
        word = []
        path = WORK / "lo-render" / uid / "raw.pdf"
        success = study["engines"]["wps_docx"]["docs"][uid]["status"] == "ok"
        require(path.exists() == success, "Word 打印预览与回放状态不一致")
        if success:
            printed = path.read_bytes()
            prints[uid] = sha(printed)
            with pymupdf.open(stream=printed, filetype="pdf") as pdf:
                word = [preview(p) for p in pdf]
        require(len(pages) == i["pages"], "原件缺页")
        result[uid] = dict(
            title=SAMPLES[uid],
            source=i["source"] if i["scope"] == "none" else i["original_pack"],
            numbers=i.get("source_pages", list(range(1, len(pages) + 1))),
            digest=i["sha256"],
            scope=i["scope"],
            pages=pages,
            word=word,
        )
    require(sha(dump(prints)) == PRINT_SHA256, "打印预览变化，需复核分页及图例")
    images = {}
    for x in study["cases"]:
        digest = x["image"]
        require(
            x["uid"] in result and len(digest) == 64 and all(ch in "0123456789abcdef" for ch in digest),
            "裁图范围错误",
        )
        images[digest] = encoded(checked(PRIVATE / "blind" / (digest + ".png"), digest))
    return dict(originals=result, images=images)


def page_data(ref, p):
    out = dict(text=p["text"], tables=p["tables"], warnings=p["warnings"], shapes=p["shapes"])
    if p["literal"] != p["text"]:
        out["literal"] = p["literal"]
    if "text" not in ref:
        return out
    counts = Counter()
    errors = []
    tables(ref["tables"], p["tables"], counts, errors, 1)
    out["hits"] = counts["cells_ok"]
    out["total"] = counts["cells"]
    out["predicted"] = counts["pred_cells"]
    out["miss"] = [(z["table"], z["r"], z["c"]) for z in errors]
    out["changes"] = differences(compact(ref["text"]), compact(p["text"]), limit=3000)
    return out


def extract(study, key, originals):
    e = study["engines"][key]
    docs = {}
    for uid, d in e["docs"].items():
        meta = {
            k: d[k]
            for k in (
                "status",
                "seconds",
                "failed_pages",
                "retry",
                "run",
                "error",
                "page_source",
                "page_notes",
            )
            if k in d
        }
        if key.startswith("wps_") and "error" in meta:
            error = meta["error"]
            meta["error"] = "WPS 转换失败"
            if "HTTP 403" in error:
                meta["error"] = "WPS 拒绝请求 · HTTP 403" + (
                    " · 403000002" if "403000002" in error else ""
                )
        meta["diagnostic"] = bool(d.get("diagnostic_pages"))
        meta["raw"] = d["raw"] + [t["sha256"] for t in d.get("tail", [])]
        meta["pages"] = []
        sources = d["pages"] or d.get("diagnostic_pages", [])
        for n, ref in enumerate(originals[uid]["pages"], 1):
            view = {}
            if sources and n not in d["failed_pages"]:
                view = page_data(ref, sources[n - 1])
            elif str(n) in d.get("supplement", {}):
                view = page_data({}, d["supplement"][str(n)])
                view["supplement"] = True
            if "page_scores" in d:
                view["score"] = d["page_scores"][n - 1]
                view["fields"] = [
                    {k: f[k] for k in ("kind", "label", "expected", "actual", "status")}
                    for f in d["fields"]
                    if f["page"] == n
                ]
            if "coordinates" in d:
                view["coords"] = [x for x in d["coordinates"] if x["n"] == n]
            meta["pages"].append(view)
        docs[uid] = meta
    for f in e["forms"]:
        v = docs[f["uid"]]["pages"][f["num"] - 1]
        v["verdict"] = f["auto"]
        v["tests"] = f["tests"]
    cases = {
        x["id"]: dict(value=e["cases"][str(x["id"])]["value"], state=case_state(x, e))
        for x in study["cases"]
    }
    return dict(
        docs=docs,
        cases=cases,
        s=summary(study, key),
        files={
            u: {k: d["rates"][k] for k in ("content", "numbers", "cell", "full")}
            for u, d in e["docs"].items()
            if "rates" in d
        },
    )


def scenarios():
    """Use only shared category labels. Do not embed raw images from the extension."""
    groups = {}
    for i in catalog("complex300")[1].values():
        groups.setdefault(i["scenario"], []).append(i)
    result = {}
    for key, rows in sorted(groups.items()):
        tags = set.intersection(*(set(i["tags"]) for i in rows))
        tags = [
            s
            for s in tags
            if not s.isascii()
            and s != "条件测试"
            and all(t not in s for t in ("原集", "标注", "程序生成"))
        ]
        scopes = {i["scope"] for i in rows}
        require(len(scopes) == len(tags) == 1, "核对扩展场景口径")
        result[key] = dict(title=tags[0], files=len(rows), scope=rows[0]["scope"])
    require(len(result) == 36 and sum(x["files"] for x in result.values()) == 300, "扩展场景变化")
    return result


def build(snapshot, extension, target):
    study = read(snapshot)
    require(sha(dump(study)) == STUDY_SHA256, "证据快照变化，需更新手记及示例")
    require(not target.exists(), "拒绝覆盖已有报告")
    data = materials(study)
    data.update(
        policy=study["policy"],
        scenarios=scenarios(),
        agreement=analyze(evaluate(study)),
        cases=study["cases"],
        sha256=hashfile(snapshot),
        order=ORDER,
        engines={k: extract(study, k, data["originals"]) for k in ORDER},
    )
    control = study["token_control"]
    page = control["page"]
    data["control"] = {k: control[k] for k in ("requests", "elapsed", "image")}
    data["control"].update(
        tables=page["tables"],
        shapes=[page_shape(t) for t in page["tables"]],
        tests=control["grade"]["tests"],
    )
    with TemporaryDirectory() as folder:
        path = Path(folder) / "csv"
        export(study, path, extension)
        require(
            sha(dump({p.name: hashfile(p) for p in path.glob("*.csv")})) == TABLES_SHA256,
            "统计表与手记版本不一致，请重新核对",
        )
        data["csv"] = {p.name: encoded(p.read_bytes()) for p in sorted(path.glob("*.csv"))}
        for key in ("pairs", "sensitivity"):
            with (path / (key + ".csv")).open(encoding="utf-8-sig") as f:
                data[key] = list(csv.DictReader(f))
    data["extension"] = {}
    for p in sorted(extension.glob("*.json")):
        if p.stem not in (*ORDER, "apple_3x"):
            continue
        e = read(p)
        data["extension"][p.stem] = dict(
            scope=e["scope"],
            extra=e.get("extra_full"),
            scenario={k: v["rates"] for k, v in e["scenario"].items()},
        )
    require(len(data["extension"]) == 10, "缺少扩展结果")
    target.parent.mkdir(parents=True, exist_ok=True)
    # The base64 alphabet also keeps markup from raw model output inert.
    serialized = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    payload = encoded(gzip.compress(serialized.encode("utf-8"), compresslevel=6, mtime=0))
    html = (VIEW / "index.html").read_text(encoding="utf-8")
    require(html.count("__ARTICLE__") == 1, "报告模板缺少正文位置")
    html = html.replace("__ARTICLE__", article())
    html = html.replace("/*STYLE*/", (VIEW / "style.css").read_text(encoding="utf-8"))
    html = html.replace("/*SCRIPT*/", (VIEW / "view.js").read_text(encoding="utf-8"))
    require(html.count("__DATA__") == 1, "报告模板缺少数据位置")
    with target.open("x", encoding="utf-8") as f:
        f.write(html.replace("__DATA__", payload))
    print(target, target.stat().st_size, hashfile(target))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("extension", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    build(args.snapshot, args.extension, args.target)
