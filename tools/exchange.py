"""Offline exchange. Export anonymized input basenames without reference answers, not redacted document content."""

import argparse
import os
import tempfile
from pathlib import Path

from lab.core import (
    build,
    catalog,
    hashfile,
    loads,
    pair,
    read,
    require,
    save,
    sha,
    slug,
)
from lab.jobs import plan_for, select
from lab.service import isolated, prediction, record_for, replay, results, status


def export_inputs(pack, out, **filters):
    _, allrows = catalog(pack)
    rows = select(allrows, **filters)
    out.mkdir(parents=True, exist_ok=False)
    manifest = []
    for row in rows:
        data, _ = pair(row)
        name = row["id"] + "." + row["ext"]
        (out / name).write_bytes(data)
        manifest.append(dict(id=row["id"], input=name, input_sha256=row["sha256"], pages=row["pages"]))
    save(out / "inputs.json", manifest)
    return len(rows)


def safe_path(folder, rel):
    require(isinstance(rel, str) and rel and not Path(rel).is_absolute(), "需使用相对路径")
    p = (folder / rel).resolve()
    require(p.is_relative_to(folder.resolve()) and p.is_file(), "路径越界或文件不存在")
    return p


def batch(pack, manifest):
    """No implicit filename matching. User-reviewed rows carry two independent file digests."""
    groups = {}
    with build(slug(pack), pack, dict(coverage="本地显式配对，人工审核声明见样本来源。")) as b:
        for line in manifest.read_bytes().splitlines():
            if not line.strip():
                continue
            d = loads(line)
            source = safe_path(manifest.parent, d["input"])
            ext = source.suffix.lower()[1:]
            ext = "jpg" if ext == "jpeg" else ext
            require(
                source.stat().st_size <= 64 * 1024 * 1024 and ext in ("jpg", "png", "pdf"),
                "只支持不超过 64 MiB 的 PDF、JPG 和 PNG",
            )
            data = source.read_bytes()
            require(sha(data) == d["input_sha256"], "输入哈希不符")
            pages = isolated("inspect", data, ext)
            if d.get("truth"):
                p = safe_path(manifest.parent, d["truth"])
                require(
                    p.stat().st_size <= 8 * 1024 * 1024
                    and hashfile(p) == d["truth_sha256"]
                    and d.get("reviewed") is True,
                    "答案未审核、过大或哈希不符",
                )
                t = read(p)
                require(
                    t["input_sha256"] == d["input_sha256"] and t["id"] == d["id"], "标准答案与原件不匹配"
                )
                require(
                    t["scope"] in ("tables", "full") and not any("checks" in x for x in t["pages"]),
                    "仅支持逐页全文或表格标注",
                )
            else:
                t = dict(scope="none", pages=[dict(number=i) for i in range(1, pages + 1)])
            split = d.get("split", "user")
            group = d.get("group", d["id"])
            require(
                all(isinstance(x, str) and x for x in [group, *d.get("tags", [])])
                and isinstance(d.get("tags", []), list),
                "分组和标签格式错误",
            )
            require(groups.setdefault(group, split) == split, "同一组跨越开发与验证划分")
            b.add(
                d["id"],
                data,
                ext,
                t,
                track=d.get("track", "upload"),
                tags=d.get("tags", []),
                group=group,
                source=source.name,
                n=pages,
                split=split,
                reviewed=d.get("reviewed", False),
            )
    return len(b.rows)


def export_markdown(run, out):
    """Strict, full-split only. Never invent output for failed calls."""
    plan = plan_for(run)
    pack = plan["pack"]
    require(
        pack in ("olm", "omni", "real5") and status(run)["status"] == "completed",
        "仅支持已完成的 olm、omni 和 real5 运行",
    )
    require(len(plan["items"]) == plan["seal"]["count"], "仅导出完整划分，禁止用抽样分数冒充官方成绩")
    require(
        all(r["status"] in ("ok", "empty") for r in results(run).values()),
        "含失败/超时响应，拒绝伪造空白文件",
    )
    replay(run)
    require(not out.exists(), "输出目录已存在")
    out.parent.mkdir(exist_ok=True, parents=True)
    names = set()
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        target = Path(tmp) / "predictions"
        target.mkdir()
        for row in plan["items"]:
            saved, folder = record_for(run, row["id"])
            pred, _ = prediction(folder, saved)
            require(len(pred["pages"]) == 1, "页数不符，拒绝拼接")
            src = Path(row["source"])
            require(not src.is_absolute() and ".." not in src.parts, "上游文件名不安全")
            name = (
                src.with_suffix("").as_posix() + "_pg1_repeat1.md" if pack == "olm" else src.stem + ".md"
            )
            if pack == "real5":
                name = slug(row["track"]) + "/" + name
            require(name.lower() not in names, "文件名冲突")
            names.add(name.lower())
            p = target / name
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(pred["pages"][0]["literal"].encode())
        os.rename(target, out)
    return len(names)


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="name", required=True)
    export = commands.add_parser("inputs")
    export.add_argument("pack")
    export.add_argument("out", type=Path)
    export.add_argument("--track", default="")
    export.add_argument("--tag", default="")
    export.add_argument("--seed", type=int, default=42)
    export.add_argument("--limit", type=int, default=0)
    export.add_argument("--split", default="")
    add = commands.add_parser("import-pack")
    add.add_argument("pack")
    add.add_argument("manifest", type=Path)
    md = commands.add_parser("markdown")
    md.add_argument("run")
    md.add_argument("out", type=Path)
    kw = vars(parser.parse_args())
    cmd = kw.pop("name")
    print({"inputs": export_inputs, "import-pack": batch, "markdown": export_markdown}[cmd](**kw))


if __name__ == "__main__":
    main()
