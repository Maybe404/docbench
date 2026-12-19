from __future__ import annotations

import argparse
import json
from pathlib import Path

from .pipeline import DEFAULT_ENGINES, Pipeline, public_result


def main() -> int:
    parser = argparse.ArgumentParser(description="DocBench 三路协同解析服务")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8899)
    run = sub.add_parser("run")
    run.add_argument("pdf", type=Path)
    run.add_argument("--engines", nargs="+", default=list(DEFAULT_ENGINES))
    args = parser.parse_args()
    if args.command == "serve":
        import uvicorn
        uvicorn.run("docbench_flow.service:app", host="127.0.0.1", port=args.port, reload=False)
        return 0
    result = Pipeline().run(args.pdf, tuple(args.engines))
    print(json.dumps(public_result(result), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
