"""Validate saved page and block responses for the fixed pdf100 and ledger30 studies. No network."""

from __future__ import annotations

import argparse
import base64
from collections import Counter, defaultdict

from lab.adapters import vision_page
from lab.core import HOME, catalog, checked, dump, hashfile, loads, pair, read, require, save, sha

ROOT = HOME / "private/field100"
SEALS = {
    "pdf100": (
        "ca9811395b207d7f16f8eae405c9f92b015524c0fc44097b3ee070e2e5eea419",
        "74dc078ca88096d5275f708ea29ef3be4e1cfd4cb9ba83ffb176c51d41807d6b",
    ),
    "ledger30": (
        "983a8d64880fb2f803a3e077bae6315568cee85de143b52be13d9b0acc704173",
        "e47e5c7a0b463fe604bfc4840d830a5b977b1b4ee5299490a649761e3bb67306",
    ),
}
QWEN = "ea9daba95e9cbaa192946868c2e94846c882a6659426a38518b82f284d4b125f"
PADDLE = "6f7372b83635ce8e30d5c3db6e9c91b61faa9e4a7f6a88243b00ddf4777b3b77"


def immutable(path, obj):
    if path.exists():
        checked(path, sha(dump(obj)))
    else:
        save(path, obj)


def verify_answer(payload, meta):
    obj = loads(payload)
    (choice,) = obj["choices"]
    finish = choice["finish_reason"]
    require(
        meta["http"] == 200 and finish == meta["finish"] and finish in ("stop", "length"),
        "响应结束状态不一致",
    )
    if finish == "stop":
        text, _, _ = vision_page(payload)
    else:
        text = choice["message"]["content"]
        require(isinstance(text, str), "截断记录不完整")
    if "chars" in meta:
        require(meta["chars"] == len(text), "输出长度不符")
    return text, finish


def qwen(folder, task, config, mode="qwen"):
    uid = task["id"]
    n = task["page"]
    image = task["images"]["160"]
    data = checked(HOME / image["path"], image["sha256"])
    p = folder / mode / uid / f"{n:03}.json"
    meta = read(p)
    require(
        meta["uid"] == uid
        and meta["n"] == n
        and meta["settings"] == sha(dump(config))
        and meta["image"] == image["sha256"]
        and meta["pdf"] == task["input_sha256"]
        and meta["dpi"] == image["dpi"],
        "Qwen 页面绑定失败",
    )
    args = config["params"].copy()
    require(args.pop("dpi") == 160, "默认 DPI 变化")
    content = [
        dict(type="text", text=args.pop("prompt")),
        dict(
            type="image_url",
            image_url={"url": "data:image/png;base64," + base64.b64encode(data).decode()},
        ),
    ]
    params = dict(**args, messages=[dict(role="user", content=content)])
    require(sha(dump(params)) == meta["request"], "Qwen 请求不符")
    raw = checked(p.with_suffix(".raw"), meta["sha256"])
    text, finish = verify_answer(raw, meta)
    complete = finish == "stop"
    require(
        meta["status"] == ("ok" if text.strip() else "empty") if complete else meta["status"] == "failed",
        "Qwen 状态不符",
    )
    return dict(
        number=n,
        markdown=text,
        complete=complete,
        finish={finish: 1},
        start=meta["start"],
        seconds=meta["seconds"],
        raw=[meta["sha256"]],
        source=hashfile(p),
        dpi=image["dpi"],
    )


def paddle(folder, task):
    uid = task["id"]
    n = task["page"]
    image = task["images"]["200"]
    checked(HOME / image["path"], image["sha256"])
    p = folder / "paddle" / uid / f"{n:03}.json"
    meta = read(p)
    require(
        meta["id"] == uid
        and meta["page"] == n
        and meta["config"] == PADDLE
        and meta["image"] == image["sha256"]
        and meta["pdf"] == task["input_sha256"]
        and meta["dpi"] == image["dpi"]
        and meta["status"] == "ok",
        "Paddle 页面绑定失败",
    )
    finish = Counter()
    raw = []
    truncated = []
    for key in meta["blocks"]:
        require(len(key) == 64 and all(k in "0123456789abcdef" for k in key), "请求摘要错误")
        prefix = folder / "paddle/raw" / key
        info = read(prefix.with_suffix(".json"))
        require(
            info["status"] == "ok"
            and info["request"] == key
            and info["trial"] == 1
            and info == read(prefix.with_suffix(".attempt-1.json")),
            "Paddle 分块回放不一致",
        )
        _, end = verify_answer(checked(prefix.with_suffix(".bin"), info["sha256"]), info)
        finish[end] += 1
        raw.append(info["sha256"])
        if end != "stop":
            truncated.append(info["label"])
    require(dict(finish) == meta["finish"], "分块结束状态不符")
    return dict(
        number=n,
        markdown=meta["markdown"],
        complete=not truncated,
        finish=dict(finish),
        truncated=truncated,
        start=meta["start"],
        seconds=meta["seconds"],
        raw=raw,
        source=hashfile(p),
        dpi=image["dpi"],
    )


CONTROL = "bbe132800951978ee0e9d04dad29a8e6d5134dcf40f3bc0cfb209ccd25d8cfb3"


def compile_pack(pack, root=ROOT, *, control=False):
    folder = root / pack
    seal, rows = catalog(pack)
    digest, index = SEALS[pack]
    require(seal["sha256"] == digest, "清单摘要已变")
    config = loads(checked(folder / "qwen/engine.json", QWEN))
    if control:
        require(pack == "pdf100", "提示词对照只覆盖 98 份条件样本")
        alternate = loads(checked(folder / "qwen_olm/engine.json", CONTROL))
        fixed = dict(config, params=dict(config["params"], prompt=alternate["params"]["prompt"]))
        require(alternate == fixed, "对照组修改了提示词以外的参数")
    checked(folder / "paddle/pipeline.json", PADDLE)
    by_id = defaultdict(list)
    for task in loads(checked(folder / "pages.json", index)):
        uid = task["id"]
        require(task["pack"] == pack and task["input_sha256"] == rows[uid]["sha256"], "页面与原件错位")
        by_id[uid].append(task)
    require(set(rows) == set(by_id), "原件缺失")
    methods = {"qwen": {}, "pp18": {}}
    for uid, row in rows.items():
        pair(row)
        tasks = by_id[uid]
        require([t["page"] for t in tasks] == list(range(1, row["pages"] + 1)), "页序错误")
        qp = [qwen(folder, t, config) for t in tasks]
        if control and row["scope"] == "checks":
            pages = [qwen(folder, t, alternate, mode="qwen_olm") for t in tasks]
            methods.setdefault("qwen_olm", {})[uid] = dict(
                id=uid,
                sha256=row["sha256"],
                truth_sha256=row["truth_sha256"],
                pages=pages,
                post_seconds=0,
            )
        pp = [paddle(folder, t) for t in tasks]
        extra = 0
        if len(pp) > 1:
            post = read(folder / "post" / (uid + ".json"))
            require(
                post["id"] == uid and post["pdf"] == row["sha256"] and len(post["pages"]) == len(pp),
                "文档后处理页数不符",
            )
            extra = post["seconds"]
            for i, (page, res) in enumerate(zip(pp, post["pages"])):
                require(
                    res["source"] == page["source"] and res["result"]["page_index"] == i,
                    "后处理与原页错位",
                )
                page["single"] = page["markdown"]
                page["markdown"] = res["markdown"]
        for name, pages in (("qwen", qp), ("pp18", pp)):
            methods[name][uid] = dict(
                id=uid,
                sha256=row["sha256"],
                truth_sha256=row["truth_sha256"],
                pages=pages,
                post_seconds=extra if name == "pp18" else 0,
            )
    obj = dict(pack=pack, seal=digest, methods=methods, config=dict(qwen=QWEN, pp18=PADDLE))
    if control:
        require(len(methods["qwen_olm"]) == 98, "提示词对照范围有误")
        obj["config"]["qwen_olm"] = CONTROL
    immutable(folder / ("control.json" if control else "evidence.json"), obj)
    return obj


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", choices=list(SEALS))
    parser.add_argument("--control", action="store_true")
    args = parser.parse_args()
    result = compile_pack(args.pack, control=args.control)
    print(args.pack, len(result["methods"]["qwen"]), sha(dump(result)))
