"""Bind field responses to DocBench offline runs. Keep diagnostic scopes and timings separate."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from lab import jobs, service
from lab.core import HOME, catalog, dump, pair, read, require, save, sha
from lab.formats import canonical
from lab.forms import grade
from lab.score import rates, score
from tools.field_replay import ROOT, compile_pack, immutable
from tools.forms_reference import PAGES, build
from tools.ledger_checks import diagnose

LABELS = {
    "qwen": "Qwen4-35B-A3B · 完整转录",
    "qwen_olm": "Qwen4-35B-A3B · olmOCR 官方提示词",
    "pp18": "PaddleOCR-VL-1.8 · 官方流程，含整本后处理",
    "mineru": "MinerU 官方 API v4 · VLM",
    "mineru_pages": "MinerU 官方 API v4 · VLM · 仅还原原页表体",
    "mineru_blocks": "MinerU 官方 API v4 · VLM · 原页表体、表题与表注",
}


def envelope(item):
    return dict(
        id=item["id"],
        input_sha256=item["sha256"],
        pages=[p["markdown"] for p in item["pages"]],
        page_complete=[p["complete"] for p in item["pages"]],
        source_summary=sha(dump(item)),
    )


def publish_run(evidence, method, folder):
    pack = evidence["pack"]
    items = evidence["methods"][method]
    name = "field_" + method
    relative = Path("predictions") / name
    for uid, v in items.items():
        immutable(HOME / relative / pack / (uid + ".json"), envelope(v))
    receipt = folder / (name + ".run.json")
    stamp = sha(dump(items))
    if receipt.is_file():
        record = read(receipt)
        require(record["source"] == stamp, "已存在不同的结果")
        run = record["run"]
    else:
        plan = jobs.prepare(pack, "offline", ids=sorted(items))
        plan["engine"].update(
            id=name,
            label=LABELS[method] + " · 离线",
            version=evidence["config"][method],
            folder=str(relative),
            format="markdown",
            require_complete_pages=True,
        )
        plan["response_digest"] = stamp
        run = jobs.publish(plan)
        save(receipt, {"run": run, "source": stamp})
        result = jobs.execute(run)
        require(result["status"] == "completed", "离线评测中断")
    require(
        jobs.plan_for(run)["response_digest"] == stamp and service.replay(run) == len(items), "重放失败"
    )
    return run


def forms_check(pages, source, forms):
    result = []
    for item in forms:
        if item["source"] != source:
            continue
        nums = PAGES[item["uid"]]
        section = [pages[n - 1] for n in nums]
        result.append(dict(page=item["page"], **grade(item, section)))
    return result


def measure(v, truth, forms, *, single=False):
    pages = v["pages"]
    pred = canonical(
        [p.get("single", p["markdown"]) if single else p["markdown"] for p in pages], "markdown"
    )
    failed = [p["number"] for p in pages if not p["complete"]]
    empty = not any(p["text"].strip() or p["tables"] for p in pred["pages"])
    status = "failed" if failed else "empty" if empty else "ok"
    assessment = score(truth, pred, status != "ok")
    result = dict(
        status=status,
        counts=assessment["counts"],
        checks=assessment["checks"],
        cut=failed,
        seconds=(
            v["document_seconds"]
            if "document_seconds" in v
            else sum(p["seconds"] for p in pages) + (0 if single else v["post_seconds"])
        ),
        warnings=[(p["number"], p["warnings"]) for p in pred["pages"] if p["warnings"]],
    )
    if truth["scope"] == "none":
        # A partial book remains a failed delivery. Check the individual received pages for diagnosis.
        result["forms"] = forms_check(pred["pages"], v["id"], forms)
    elif truth["scope"] == "full":
        blank = {"paginated": True, "pages": []}
        result["ledger"] = diagnose(truth, pred if status == "ok" else blank)
    return result


def analyze(evidence, *, publish=False):
    pack = evidence["pack"]
    seal, rows = catalog(pack)
    folder = ROOT / pack
    require(seal["sha256"] == evidence["seal"], "样本版本发生变化")
    forms = build()["pages"] if pack == "pdf100" else []
    results = {}
    for name, items in evidence["methods"].items():
        result = {}
        total = Counter()
        business = Counter()
        for uid, v in items.items():
            row = rows[uid]
            require(
                uid == v["id"]
                and row["sha256"] == v["sha256"]
                and row["truth_sha256"] == v["truth_sha256"]
                and len(v["pages"]) == row["pages"],
                "响应与原件或答案不一致",
            )
            _, truth = pair(row)
            item = measure(v, truth, forms)
            total.update(item["counts"])
            if "ledger" in item:
                business.update(item["ledger"]["counts"])
            if name == "pp18" and len(v["pages"]) > 1:
                item["single"] = measure(v, truth, forms, single=True)
            result[uid] = item
        if publish:
            run = publish_run(evidence, name, folder)
            output = read(jobs.location(run) / "rows.json")
            require(len(output) == len(result), "离线结果缺失")
            for entry in output:
                expected = result[entry["id"]]
                require(
                    entry["counts"] == expected["counts"] and entry["status"] == expected["status"],
                    "离线重放差异",
                )
            print(name, run, len(output), Counter(r["status"] for r in output))
        results[name] = dict(total=dict(total), rates=rates(total), business=dict(business), docs=result)
    return dict(input_sha256=sha(dump(evidence)), methods=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", choices=["pdf100", "ledger30"])
    parser.add_argument(
        "--control", action="store_true", help="include the separate 98-page prompt study"
    )
    parser.add_argument("--record", action="store_true", help="save offline runs and verify by replay")
    args = parser.parse_args()
    evidence = compile_pack(args.pack, control=args.control)
    data = analyze(evidence, publish=args.record)
    dest = ROOT / args.pack / ("study-control.json" if args.control else "study.json")
    immutable(dest, data)
    print(args.pack, sha(dump(data)))


if __name__ == "__main__":
    main()
