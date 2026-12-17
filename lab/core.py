"""Fail-closed, filesystem-backed sample packs. No matching by basename or array position."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("DOCBENCH_HOME", ROOT)).expanduser().resolve()
DATA = HOME / "datasets"
RUNS = HOME / "runs"
CONF = Path(os.environ.get("DOCBENCH_CONFIG", ROOT / "config" / "engines.toml")).resolve()
SCOPES = ("full", "checks", "tables", "partial", "none")
TYPES = ("pdf", "jpg", "png")
VERSION = "1.0"


class Invalid(ValueError):
    pass


def require(cond, msg):
    if not cond:
        raise Invalid(msg)


def slug(s):
    require(
        isinstance(s, str)
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", s)
        and s.upper()
        not in {"CON", "PRN", "AUX", "NUL", *(f"{t}{n}" for t in ("COM", "LPT") for n in range(1, 10))},
        "非法标识符",
    )
    return s


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def unique(pairs):
    d = {}
    for k, v in pairs:
        require(k not in d, "JSON 中的键不能重复")
        d[k] = v
    return d


def loads(data):
    return json.loads(data, object_pairs_hook=unique, parse_constant=lambda v: require(False, "无效数值"))


def read(path):
    return loads(path.read_bytes())


def dump(o):
    return json.dumps(
        o, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def hashfile(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def atomic(path, b):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + "." + uuid.uuid4().hex)
    try:
        with tmp.open("xb") as f:
            f.write(b)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def save(path, obj):
    atomic(path, dump(obj))


def grid(table, rect=False):
    """Cells use one-based coordinates and explicit spans. Reject overlaps and pathological expansion."""
    require(isinstance(table, list) and table, "空表格")
    positions = {}
    for i, c in enumerate(table):
        require(isinstance(c, dict) and isinstance(c.get("text"), str), "单元格缺少 text")
        r, k, h, w = c["r"], c["c"], c.get("rs", 1), c.get("cs", 1)
        require(
            all(type(v) is int and 0 < v <= 10000 for v in (r, k, h, w))
            and h * w + len(positions) <= 100000,
            "单元格坐标或跨度越界",
        )
        for row in range(r, r + h):
            for col in range(k, k + w):
                require((row, col) not in positions, "单元格重叠")
                positions[row, col] = i
    if rect:
        require(
            len(positions) == max(r for r, c in positions) * max(c for r, c in positions),
            "表格有未标注的格子",
        )
    return positions


def validate_truth(truth, n, scope):
    require(isinstance(truth, dict) and truth.get("scope") == scope and scope in SCOPES, "评分范围错误")
    pages = truth["pages"]
    require(
        type(n) is int and n > 0 and isinstance(pages, list) and len(pages) == n, "原件和答案页数不相等"
    )
    ids = set()
    for num, p in enumerate(pages, 1):
        require(
            isinstance(p, dict) and p.get("number") == num and type(p.get("number")) is int,
            "答案页码缺失、重复或乱序",
        )
        if scope == "full":
            require(isinstance(p.get("text"), str), "全文答案必须逐页提供 text")
            require("blank" not in p or type(p["blank"]) is bool, "blank 必须为布尔值")
            require(
                (not p["text"].strip()) == p.get("blank", False), "空白页须显式标记 blank=true 且无文字"
            )
        tables = p.get("tables", [])
        require(isinstance(tables, list), "表格列表错误")
        for t in tables:
            grid(t, rect=scope in ("tables", "full"))
        if scope == "tables":
            require(tables, "无表格答案")
        if scope == "checks":
            require(p.get("checks"), "没有可检查的条件")
        for a in p.get("checks", []):
            require(isinstance(a["id"], str) and a["id"] and a["id"] not in ids, "条件 ID 重复")
            ids.add(a["id"])
            require(
                a["type"]
                in ("present", "absent", "order", "math", "baseline", "table", "block", "entity"),
                "未知测试类型",
            )
            for k in {
                "math": ["math"],
                "order": ["before", "after"],
                "table": ["cell"],
                "baseline": [],
            }.get(a["type"], ["text"]):
                require(isinstance(a[k], str) and a[k].strip(), "条件内容为空")
    if scope == "full":
        require(any(p["text"].strip() for p in pages), "全空白文档无法计算 CER")


class Builder:
    def __init__(self, folder, pack, title, info):
        self.path = folder
        self.pack = pack
        self.title = title
        self.info = info
        self.rows = []
        self.seen = set()
        self.inputs = {}
        for name in ("input", "truth"):
            (folder / name).mkdir()

    def add(self, uid, data, ext, truth, *, track, tags, group, source, n, split="test", **metadata):
        slug(uid)
        slug(track)
        slug(split)
        require(ext in TYPES and uid.lower() not in self.seen, "重复 ID 或错误文件类型")
        require(
            data.startswith({"pdf": b"%PDF", "png": b"\x89PNG\r\n\x1a\n", "jpg": b"\xff\xd8"}[ext]),
            "文件内容与类型不符",
        )
        h = sha(data)
        require(h not in self.inputs, "重复文件 " + self.inputs.get(h, ""))
        scope = truth["scope"]
        validate_truth(truth, n, scope)
        obj = dict(truth, id=uid, input_sha256=h)
        ref = dump(obj)
        row = dict(
            id=uid,
            pack=self.pack,
            sha256=h,
            ext=ext,
            truth_sha256=sha(ref),
            pages=n,
            scope=scope,
            track=track,
            tags=sorted(set(tags)),
            group=group,
            source=source,
            split=split,
            **metadata,
        )
        (self.path / "input" / f"{uid}.{ext}").write_bytes(data)
        (self.path / "truth" / f"{uid}.json").write_bytes(ref)
        self.seen.add(uid.lower())
        self.inputs[h] = uid
        self.rows.append(row)
        return row

    def finish(self):
        require(self.rows, "评测集为空")
        rows = sorted(self.rows, key=lambda x: x["id"])
        manifest = b"".join(dump(r) + b"\n" for r in rows)
        (self.path / "manifest.jsonl").write_bytes(manifest)
        save(
            self.path / "seal.json",
            dict(
                version=1,
                pack=self.pack,
                title=self.title,
                info=self.info,
                count=len(rows),
                sha256=sha(manifest),
                tracks=Counter(x["track"] for x in rows),
                groups=len(set(r["group"] for r in rows)),
                scopes=Counter(x["scope"] for x in rows),
                pages=sum(x["pages"] for x in rows),
            ),
        )


@contextmanager
def build(pack, title, info, root=None):
    root = root or DATA
    root.mkdir(parents=True, exist_ok=True)
    target = root / slug(pack)
    require(not target.exists(), f"{target} 已存在。请保留已冻结版本并指定新目录。")
    with tempfile.TemporaryDirectory(dir=root, prefix=".building-") as tmp:
        folder = Path(tmp) / pack
        folder.mkdir()
        b = Builder(folder, pack, title, info)
        yield b
        b.finish()
        os.rename(folder, target)


def pack_path(pack, root=None):
    path = (root or DATA) / slug(pack)
    require(path.is_dir() and not path.is_symlink(), "数据集未安装")
    return path


def catalog(pack, root=None):
    path = pack_path(pack, root)
    seal = read(path / "seal.json")
    data = (path / "manifest.jsonl").read_bytes()
    require(
        seal["version"] == 1 and seal["pack"] == pack and sha(data) == seal["sha256"],
        "评测集清单校验失败，请重新解压",
    )
    lock = ROOT / "config" / "packs.json"
    require(lock.is_file(), "缺少 config/packs.json，无法核对发行版本")
    if expected := read(lock).get(pack):
        require(expected == hashfile(path / "seal.json"), "数据集与发行版不符，请勿覆盖冻结样本")
    rows = {}
    seen = set()
    ids = set()
    groups = {}
    for line in data.splitlines():
        r = loads(line)
        uid = slug(r["id"])
        require(
            r["pack"] == pack
            and r["ext"] in TYPES
            and r["scope"] in SCOPES
            and uid.lower() not in ids
            and r["sha256"] not in seen,
            "清单有重复或非法记录",
        )
        require(groups.setdefault(r["group"], r["split"]) == r["split"], "同一来源跨越不同划分")
        ids.add(uid.lower())
        seen.add(r["sha256"])
        rows[uid] = r
    require(
        len(rows) == seal["count"] > 0
        and seal["pages"] == sum(r["pages"] for r in rows.values())
        and seal["groups"] == len(groups)
        and seal["tracks"] == Counter(r["track"] for r in rows.values())
        and seal["scopes"] == Counter(r["scope"] for r in rows.values()),
        "清单统计不一致",
    )
    return seal, rows


def paths(row, root=None):
    d = pack_path(row["pack"], root)
    uid = slug(row["id"])
    require(row["ext"] in TYPES, "不支持该格式")
    return d / "input" / (uid + "." + row["ext"]), d / "truth" / (uid + ".json")


def checked(path, digest):
    data = path.read_bytes()
    require(sha(data) == digest, "文件校验失败 " + path.name)
    return data


def pair(r, root=None):
    src, t = paths(r, root)
    data = checked(src, r["sha256"])
    truth = loads(checked(t, r["truth_sha256"]))
    require(truth["id"] == r["id"] and truth["input_sha256"] == r["sha256"], "答案绑定的文件不匹配")
    validate_truth(truth, r["pages"], r["scope"])
    return data, truth
