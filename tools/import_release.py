"""Install frozen data and runs from a known distribution. No network or third-party imports."""
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
RELEASE = "9c856005d11ad081699f056126488f473d7cff84e14490309539a5a443ae1e14"


def digest(stream):
    result = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        result.update(chunk)
    return result.hexdigest()


def install(archive):
    print("正在校验完整版 SHA-256 …", flush=True)
    with archive.open("rb") as source:
        if digest(source) != RELEASE:
            raise SystemExit("文件校验失败，请使用原始 DocBench-1.0-full.zip。")
        with ZipFile(source) as z, tempfile.TemporaryDirectory(prefix=".import-", dir=ROOT) as temp:
            groups = {}
            for info in z.infolist():
                path = Path(info.filename)
                if path.parts[:2] not in (("DocBench", "datasets"), ("DocBench", "runs")):
                    continue
                key = Path(*path.parts[1:3])
                groups.setdefault(key, []).append(info)
            packs = json.loads((ROOT / "config/packs.json").read_bytes())
            if {p.name for p in groups if p.parent.name == "datasets"} != set(packs):
                raise SystemExit("当前项目与数据版本不符。")
            pending = []
            for key, members in sorted(groups.items()):
                dst = ROOT / key
                if dst.is_symlink() or dst.parent.is_symlink():
                    raise SystemExit(f"拒绝写入符号链接 {dst}")
                exists = dst.exists()
                if not exists:
                    pending.append(key)
                print("核对" if exists else "导入", key, flush=True)
                for info in members:
                    rel = Path(*Path(info.filename).parts[1:])
                    with z.open(info) as fp:
                        if exists:
                            old = ROOT / rel
                            if not old.is_file() or old.resolve() != old:
                                raise SystemExit(f"已有目录不完整或含链接，保留原状 {old}")
                            with old.open("rb") as current:
                                if digest(current) != digest(fp):
                                    raise SystemExit(f"已有文件不同，未覆盖 {old}")
                        else:
                            out = Path(temp) / rel
                            out.parent.mkdir(exist_ok=True, parents=True)
                            with out.open("xb") as target:
                                shutil.copyfileobj(fp, target)
            for key in pending:
                dest = ROOT / key
                dest.parent.mkdir(exist_ok=True, parents=True)
                if dest.exists() or dest.is_symlink():
                    raise SystemExit(f"目标发生变化 {dest}")
                (Path(temp) / key).rename(dest)
            print(f"完整包已核验，共 {len(packs)} 套测试集和 {len(groups)-len(packs)} 个历史批次。")


if __name__ == "__main__":
    install(Path(sys.argv[1]))
