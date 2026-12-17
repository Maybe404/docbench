"""Hash-checked upstream restoration. Source-only; does not run downloaded scripts."""

import argparse
import hashlib
import os
import time
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

from lab.core import ROOT, read, require


def sources(groups):
    for rel, (url, expected) in read(ROOT / "config/sources.json").items():
        if rel.split("/")[1] in groups:
            yield rel, url, expected, None
    for name, key in [("olmOCR-bench", "olm"), ("OmniDocBench", "omni")]:
        if key not in groups:
            continue
        d = read(ROOT / (name + ".blobs"))
        for a in d["siblings"]:
            rel = a["rfilename"]
            url = (
                "https://huggingface.co/datasets/"
                + d["id"]
                + "/resolve/"
                + d["sha"]
                + "/"
                + urllib.parse.quote(rel)
            )
            yield name + "/" + rel, url, a.get("lfs", {}).get("sha256"), a


def fetch(record):
    rel, url, h, git = record
    p = ROOT / rel
    require(p.resolve().is_relative_to(ROOT) and url.startswith("https://"), "无效下载路径")

    def digest(f):
        with f.open("rb") as src:
            if h:
                return hashlib.file_digest(src, "sha256").hexdigest() == h
            hasher = hashlib.sha1(b"blob %d\0" % f.stat().st_size)
            for block in iter(lambda: src.read(1048576), b""):
                hasher.update(block)
            return hasher.hexdigest() == git["blobId"]

    if p.exists():
        require(digest(p), "现有文件校验失败，请先单独保留或移走 " + rel)
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(uuid.uuid4().hex + ".part")
    for trial in range(3):
        try:
            with urllib.request.urlopen(url, timeout=120) as r, tmp.open("wb") as f:
                for chunk in iter(lambda: r.read(1024 * 1024), b""):
                    f.write(chunk)
            require(digest(tmp), "上游哈希异常 " + rel)
            os.replace(tmp, p)
            return
        except Exception:
            if trial == 2:
                raise
            time.sleep(1 + trial * 2)
        finally:
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "groups",
        nargs="+",
        choices=["fonts", "hand", "real5", "hforms", "olm", "omni", "xfund", "fin", "pubtab"],
    )
    args = parser.parse_args()
    with ThreadPoolExecutor(5) as pool:
        for i, _ in enumerate(pool.map(fetch, sources(args.groups)), 1):
            if i % 100 == 0:
                print(i, flush=True)
    print("来源文件已校验")
