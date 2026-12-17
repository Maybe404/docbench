"""One isolated process per engine, with a hard deadline imposed by its parent."""

import sys
import time
from pathlib import Path

import httpx

from .adapters import MAX_REPLY, parse
from .core import Invalid, atomic, checked, dump, loads, require, save, sha


def run(job):
    raw = []
    total = 0
    folder = Path(job["folder"])

    def keep(b):
        nonlocal total
        total += len(b)
        require(total <= 256 * 1024 * 1024 and len(b) <= MAX_REPLY, "原始响应过大")
        name = f"raw-{len(raw) + 1:04}.bin"
        atomic(folder / name, b)
        raw.append(dict(name=name, sha256=sha(b), size=len(b)))

    data = checked(Path(job["path"]), job["sha256"])
    engine = job["engine"]
    start = time.perf_counter()
    try:
        value = parse(data, job["ext"], job["pages"], engine, keep, job["uid"], job["pack"])
        require(len(dump(value)) < 64_000_000, "解析结果过大")
        save(folder / "prediction.json", value)
        result = {"ok": True}
    except httpx.TimeoutException:
        result = {"ok": False, "error": "接口超时", "timeout": True}
    except httpx.HTTPError as e:
        result = {"ok": False, "error": "接口连接或传输失败 " + type(e).__name__}
    except Invalid as e:
        result = {"ok": False, "error": str(e)[:500]}
    except Exception as e:
        result = {
            "ok": False,
            "error": f"解析或响应映射异常 {type(e).__name__}，请核对原始响应与字段路径",
        }
    return dict(result, raw=raw, elapsed=time.perf_counter() - start)


def main():
    channel = sys.stdout.buffer
    sys.stdout = sys.stderr
    for line in sys.stdin.buffer:
        try:
            result = run(loads(line))
        except Exception as e:
            result = dict(ok=False, invalid=True, error="工作进程输入校验失败 " + type(e).__name__)
        channel.write(dump(result) + b"\n")
        channel.flush()


if __name__ == "__main__":
    main()
