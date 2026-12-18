"""python -m lab --help"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import service as svc
from .config import profiles
from .core import Invalid, loads
from .jobs import create, execute


def print_json(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main():
    p = argparse.ArgumentParser(description="DocBench 本地文档解析评测")
    cmd = p.add_subparsers(dest="cmd", required=True)
    web = cmd.add_parser("web")
    web.add_argument("--port", type=int, default=8787)
    cmd.add_parser("api-key", help="为本机 API 创建私有令牌文件，不打印令牌")
    cmd.add_parser("list")
    up = cmd.add_parser("add")
    up.add_argument("file", type=Path)
    up.add_argument("--answer", type=Path)
    up.add_argument("--reviewed", action="store_true")
    up.add_argument("--track", default="upload")
    r = cmd.add_parser("run")
    r.add_argument("pack")
    r.add_argument("engine")
    for opt in ["track", "tag", "split"]:
        r.add_argument("--" + opt, default="")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--seed", type=int, default=42)
    r.add_argument("--ids", nargs="+")
    r.add_argument("--timeout", type=int)
    r.add_argument("--params", help="JSON 对象，整体替换默认参数")
    r.add_argument("--allow-external", action="store_true", dest="allow")
    for n in ["pause", "resume", "report", "replay", "compare"]:
        c = cmd.add_parser(n)
        c.add_argument("run")
        if n == "resume":
            c.add_argument("--allow-external", action="store_true", dest="allow")
        if n == "compare":
            c.add_argument("other")
    v = cmd.add_parser("verify")
    v.add_argument("packs", nargs="*")
    v.add_argument("--deep", action="store_true")
    args = p.parse_args()
    if args.cmd == "web":
        import uvicorn

        uvicorn.run(
            "lab.web:app", host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False
        )
    elif args.cmd == "api-key":
        from .access import create_key

        print("已生成本机令牌文件", create_key())
    elif args.cmd == "list":
        for pack in svc.packs():
            print(pack["pack"], pack["title"], pack["count"], pack["tracks"])
        for k, v in profiles().items():
            print(k, v["label"])
    elif args.cmd == "add":
        f, a = args.file, args.answer
        print(
            svc.upload(
                f.read_bytes(),
                f.name,
                a.read_bytes() if a else None,
                reviewed=args.reviewed,
                truth_name=a.name if a else "",
                track=args.track,
            )
        )
    elif args.cmd == "verify":
        from tools.verify import validate

        for pack in args.packs or [s["pack"] for s in svc.packs()]:
            print(pack, validate(pack, deep=args.deep)["stats"], flush=True)
    elif args.cmd == "pause":
        svc.pause(args.run)
    elif args.cmd == "compare":
        print_json(svc.compare(args.run, args.other))
    elif args.cmd == "report":
        print_json(svc.load_report(args.run))
    elif args.cmd == "replay":
        print("已离线回放", svc.replay(args.run), "份")
    else:
        if args.cmd == "run":
            kw = vars(args).copy()
            kw.pop("cmd")
            if args.params:
                kw["params"] = loads(args.params)
            run = create(**kw)
        else:
            run = args.run
        print(run, flush=True)
        result = execute(run, args.allow, args.cmd == "resume")
        print_json(result["summary"])
        state = svc.status(run)
        print(state["status"], state["message"])
        if state["status"] != "completed":
            return 2
        if set(result["summary"]["status"]) & {"failed", "timeout"}:
            return 3
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Invalid, FileNotFoundError, KeyError, ValueError) as exc:
        print(f"错误 {exc}", file=sys.stderr)
        sys.exit(1)
