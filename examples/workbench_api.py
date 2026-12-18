"""Submit one evaluation via HTTP. No DocBench imports, no automatic POST retries."""

import argparse
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx


def main():
    parser = argparse.ArgumentParser(description="通过 DocBench API 对照一组服务")
    parser.add_argument("--url", default="http://127.0.0.1:8787")
    parser.add_argument("--pack", default="starter")
    parser.add_argument("--engines", nargs="+", default=["mupdf", "pdfium"])
    parser.add_argument("--ids", nargs="+", help="按顺序使用指定样本，优先于抽样")
    parser.add_argument("--limit", type=int, default=2)
    parser.add_argument("--allow-external", action="store_true", help="确认已核对传输范围、地址及费用")
    args = parser.parse_args()

    url = args.url.rstrip("/")
    dest = urlsplit(url)
    local = dest.hostname in ("127.0.0.1", "localhost") and dest.scheme == "http"
    if (
        (not local and dest.scheme != "https")
        or not dest.hostname
        or dest.username is not None
        or (dest.query or dest.fragment or dest.path)
    ):
        parser.error("请提供不含凭证和路径的本机地址或可信 HTTPS 域名")
    key = os.getenv("DOCBENCH_API_TOKEN")
    if not key and local:
        path = Path(os.getenv("DOCBENCH_HOME", ".")).expanduser() / "private/docbench-api.key"
        if path.is_file() and not path.is_symlink():
            key = path.read_text(encoding="ascii").strip()
    if not key:
        parser.error("请设置 DOCBENCH_API_TOKEN，或先在本机工作区运行 python -m lab api-key")

    with httpx.Client(
        base_url=url,
        headers={"Authorization": "Bearer " + key},
        timeout=90,
        trust_env=False,
    ) as client:

        def api(path, body=None):
            result = client.get(path) if body is None else client.post(path, json=body)
            result.raise_for_status()
            return result.json()

        profiles = {e["id"]: e for e in api("/api/init")["engines"]}
        choice = {"pack": args.pack}
        if args.ids:
            choice["ids"] = args.ids
        else:
            choice["limit"] = args.limit
        selection = api("/api/select", choice)
        print(f"{selection['count']} 份文件，{selection['pages']} 页，摘要 {selection['selection']}")
        targets = []
        for name in args.engines:
            if name not in profiles:
                parser.error(f"未开放服务 {name}，可选 {', '.join(profiles)}")
            engine = profiles[name]
            if engine["external"]:
                print(name, engine["url"])
                if not args.allow_external:
                    parser.error("外部接口需单独确认 --allow-external")
            targets.append({"engine": name, **{k: engine[k] for k in ("revision", "params", "timeout")}})
        group = api(
            "/api/batches",
            {
                **choice,
                "expected_selection": selection["selection"],
                "targets": targets,
                "allow": args.allow_external,
            },
        )
        batch = group["batch"]
        print(f"{url}/#batch/{batch}", flush=True)
        while True:
            runs = api("/api/batches/" + batch)["runs"]
            if not any(r["status"] in ("queued", "validating", "running") for r in runs):
                break
            time.sleep(2)
        for run in runs:
            print(run["engine"], run["id"], run["status"], run.get("summary", {}).get("rates", {}))
        print("待复核", api("/api/review?batch=" + batch)["total"])
        if not all(r["status"] == "completed" for r in runs):
            raise SystemExit("评测未全部完成，请打开对照组查看原因。")


if __name__ == "__main__":
    main()
