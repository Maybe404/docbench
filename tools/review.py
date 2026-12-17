"""Prepare local blinded answer drafts. Save all decisions and SHA-256s prior to importing a frozen pack."""

import argparse
import json
import os
import tempfile
from pathlib import Path

from lab.core import atomic, checked, dump, read, require, save, sha, slug, validate_truth
from lab.service import isolated
from tools.exchange import batch


def save_editable(path, value):
    atomic(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def project(folder, dest, track="upload"):
    slug(track)
    require(folder.is_dir() and not dest.exists(), "输入须为目录，输出须是新目录")
    require(not dest.resolve().is_relative_to(folder.resolve()), "输出请放在输入目录之外")
    inputs = sorted(
        p
        for p in folder.rglob("*")
        if p.is_file() and p.suffix.lower() in (".pdf", ".jpg", ".jpeg", ".png")
    )
    require(inputs, "目录中未发现 PDF 或图片")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        root = Path(temp) / "review"
        records = {}
        for p in inputs:
            require(
                not p.is_symlink()
                and p.resolve().is_relative_to(folder.resolve())
                and 0 < p.stat().st_size <= 64 * 1024**2,
                "路径无效或文件超限",
            )
            ext = p.suffix.lower()[1:]
            ext = "jpg" if ext == "jpeg" else ext
            data = p.read_bytes()
            digest = sha(data)
            uid = "doc-" + digest[:24]
            require(uid not in records, "完全重复的原件，请先确认 " + p.name)
            n = isolated("inspect", data, ext)
            name = f"input/{uid}.{ext}"
            raw = root / name
            raw.parent.mkdir(parents=True, exist_ok=True)
            raw.write_bytes(data)
            records[uid] = {
                "id": uid,
                "name": p.relative_to(folder).as_posix(),
                "input": name,
                "input_sha256": digest,
                "pages": n,
                "track": track,
                "split": "user",
                "group": uid,
                "tags": [],
            }
            draft = {
                "id": uid,
                "input_sha256": digest,
                "scope": "full",
                "reviewed": False,
                "pages": [{"number": i, "text": None, "tables": []} for i in range(1, n + 1)],
            }
            for reviewer in ("a", "b"):
                save_editable(root / reviewer / (uid + ".json"), draft)
        # Keep identity separate from editable group/split assignments.
        save_editable(root / "documents.json", list(records.values()))
        (root / "decisions").mkdir()
        os.rename(root, dest)
    return len(records)


def answer(path, item):
    require(path.is_file() and path.stat().st_size <= 8388608, "缺少标注或标注文件过大")
    data = read(path)
    require(
        data.get("id") == item["id"] and data.get("input_sha256") == item["input_sha256"],
        "标注与原件不对应",
    )
    require(data.get("reviewed") is True, "标注人尚未确认 " + item["id"])
    require(
        data.get("scope") in ("full", "tables") and not any("checks" in p for p in data["pages"]),
        "只接受逐页全文或逐格表格",
    )
    validate_truth(data, item["pages"], data["scope"])
    return {k: data[k] for k in ("id", "input_sha256", "scope", "pages")}


def freeze(root, pack, single=False):
    """Disagreements need a third, explicit decision tied to both earlier answers."""
    slug(pack)
    items = read(root / "documents.json")
    require(items and len({x["id"] for x in items}) == len(items), "标注清单为空或重复")
    expected = {slug(x["id"]) + ".json" for x in items}
    for folder in ["a"] if single else ["a", "b"]:
        require({p.name for p in (root / folder).glob("*.json")} == expected, "标注文件与清单不完全对应")
    require({p.name for p in (root / "decisions").glob("*.json")} <= expected, "存在无法关联的裁决")
    entries = []
    conflicts = []
    for item in items:
        uid = slug(item["id"])
        name = uid + ".json"
        path = Path(item["input"])
        require(
            path.as_posix() == f"input/{uid}{path.suffix}"
            and (root / path).resolve().is_relative_to(root.resolve()),
            "原件路径不符",
        )
        checked(root / path, item["input_sha256"])
        try:
            a = answer(root / "a" / name, item)
            a_digest = sha(dump(a))
            selected = a
            audit = {"mode": "single" if single else "consensus", "a": a_digest}
            decision = root / "decisions" / name
            if not single:
                b = answer(root / "b" / name, item)
                audit["b"] = sha(dump(b))
                if dump(a) != dump(b):
                    if not decision.exists():
                        conflicts.append(
                            dict(
                                id=uid,
                                reason="两份标注不同",
                                a=a_digest,
                                b=audit["b"],
                                pages=[
                                    j
                                    for j, (x, y) in enumerate(zip(a["pages"], b["pages"]), 1)
                                    if dump(x) != dump(y)
                                ],
                            )
                        )
                        continue
                    selected = answer(decision, item)
                    obj = read(decision)
                    require(
                        obj.get("a") == a_digest
                        and obj.get("b") == audit["b"]
                        and isinstance(obj.get("reason"), str)
                        and obj["reason"].strip(),
                        "裁决缺少依据或两份原标注已变化",
                    )
                    audit.update(mode="adjudicated", reason=obj["reason"])
                else:
                    require(not decision.exists(), "原标注已一致，请先核实过期的裁决")
            else:
                require(not decision.exists(), "存在裁决，不可按单人模式封存")
            selected["review"] = audit
            entries.append((item, selected))
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            conflicts.append(dict(id=uid, reason=str(e)[:300]))
    save_editable(root / "conflicts.json", conflicts)
    require(not conflicts, f"{len(conflicts)} 份尚未通过，请查看 conflicts.json")
    manifest = []
    for item, t in entries:
        name = f"approved/{item['id']}.json"
        save(root / name, t)
        manifest.append(dict(item, reviewed=True, truth=name, truth_sha256=sha(dump(t))))
    path = root / "approved.jsonl"

    atomic(path, b"".join(dump(item) + b"\n" for item in manifest))
    return batch(pack, path)


def main():
    p = argparse.ArgumentParser()
    cmd = p.add_subparsers(dest="action", required=True)
    make = cmd.add_parser("prepare")
    make.add_argument("folder", type=Path)
    make.add_argument("dest", type=Path)
    make.add_argument("--track", default="upload")
    approve = cmd.add_parser("freeze")
    approve.add_argument("root", type=Path)
    approve.add_argument("pack")
    approve.add_argument("--single", action="store_true", help="只采用 a 的人工核验，标记为单人审核")
    kwargs = vars(p.parse_args())
    print({"prepare": project, "freeze": freeze}[kwargs.pop("action")](**kwargs))


if __name__ == "__main__":
    main()
