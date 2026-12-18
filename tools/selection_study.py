"""Offline evidence for the 29-page case study. No service calls and no changes to saved runs."""

from __future__ import annotations

import argparse
import re
import statistics
from collections import Counter
from io import BytesIO
from math import ceil
from pathlib import Path

import pymupdf
from PIL import Image

from lab import service
from lab.adapters import vision_page
from lab.business import PASS, prose, table_checks
from lab.core import (
    HOME,
    Invalid,
    checked,
    dump,
    grid,
    hashfile,
    loads,
    pair,
    paths,
    read,
    require,
    save,
    sha,
)
from lab.crosscheck import compact as slot_text
from lab.crosscheck import decide, slots
from lab.formats import canonical
from lab.forms import grade
from lab.jobs import plan_for
from lab.media import render
from lab.providers import prediction as scantext
from lab.score import POLICY, compact, rates, score
from lab.wps import pdf_box

from .blind_crops import blank, guidance, where
from .forms_reference import build
from .wps import paths as wps_paths

PRIVATE = HOME / "private"
WORK = PRIVATE / "selection"
BASE = ("rescore-25057909bd45", "20261218T054937-d4ddd34192")
TITLES = {
    "vlm": "MinerU VLM",
    "pipe": "MinerU Pipeline",
    "auto": "scantext-pp 自动",
    "native": "scantext-pp 原生 VL",
    "upgrade": "scantext-pp 自动 + VL 1.8",
    "qwen": "Qwen4-35B-A3B",
    "magpie_deepseek_v41_flash": "DeepSeek-V4.1-Flash-1017",
    "magpie_qwen38_flash_next": "Qwen3.8-Flash-Next-FP8",
    "magpie_qwen38_27b": "Qwen3.8-27B H100 weekly",
    "paddle": "PaddleOCR-VL-1.8 逐页",
    "wps_json": "WPS JSON",
    "wps_docx": "WPS Word",
    "apple": "Apple Vision 文档识别",
    "PP-OCRv5_mobile": "PP-OCRv5 mobile",
    "PP-OCRv6_medium": "PP-OCRv6 medium",
    "mupdf": "PyMuPDF sort=true",
    "mupdf_flow": "PyMuPDF sort=false",
    "mupdf_grid": "PyMuPDF + 表格",
    "pypdf": "pypdf",
    "pypdf_layout": "pypdf layout",
    "pdfium": "PDFium",
}
PREVIOUS = {
    "vlm": ("rescore-8c585110aa55", "20261218T054937-913a746679"),
    "pipe": ("rescore-5980c1e76795", "20261218T054937-43be1fa87d"),
    "auto": BASE,
    "native": ("rescore-11a3e9d67286", "20261218T054937-1405c99bc8"),
    "qwen": ("20261218T064444-190d1c9632", "20261218T064444-611cbcbca3"),
    "paddle": ("20261218T074917-72565805b4", "20261218T074917-d1fad24f3d"),
}
LOCAL = ("mupdf", "mupdf_flow", "mupdf_grid", "pypdf", "pypdf_layout", "pdfium")
PIXEL = ("apple", "PP-OCRv5_mobile", "PP-OCRv6_medium")
NUMERIC = {"日期", "时间", "编号", "金额", "数字"}
SCAN18_RAW = "729c563fe06f274b702f9d85b693a09378ab708dcab9bc3ba6b7be9b61eff983"
SCAN18_TIMING = "cc2e608df6ac410bdce98979dc3cc638c0dabbef2e4a15bae97c6cb5e54c1d60"


def timings(seconds):
    values = sorted(t for t in seconds if t is not None)
    return dict(
        n=len(values),
        p50=statistics.median(values) if values else None,
        p95=values[ceil(0.95 * len(values)) - 1] if values else None,
        total=sum(values) if values else None,
    )


def business(refs, pages):
    result = {}
    for n, (ref, p) in enumerate(zip(refs, pages, strict=True), 1):
        for row in [*prose(ref, p), *table_checks(ref.get("tables", []), p["tables"])]:
            key = (n, row["key"])
            require(key not in result, "业务检查点重复")
            result[key] = row
    return result


def fixed_fields(truth, pred):
    """Reference self-check defines the slots. Missing rows stay in the denominator."""
    refs = truth["pages"]
    gold = business(refs, canonical(refs)["pages"])
    pred_rows = business(refs, pred["pages"]) if pred and pred["paginated"] else {}
    fields = []
    for (n, key), expected in gold.items():
        if expected["kind"] not in NUMERIC | {"表头归属", "行标识"}:
            continue
        require(expected["level"] == PASS, "业务自检失败")
        got = pred_rows.get((n, key))
        require(
            not got or got["expected"] == expected["expected"] or expected["kind"] == "行标识",
            "业务预期随预测变化",
        )
        status = got["level"] if got else "未定位"
        fields.append(
            dict(
                page=n,
                key=key,
                kind=expected["kind"],
                expected=expected["expected"],
                label=expected["label"],
                actual=got["actual"] if got else None,
                status=status,
            )
        )
    return fields


def _raw(run, uid):
    record, folder = service.record_for(run, uid)
    pred, _ = service.prediction(folder, record)
    return pred, record


def _supplement(meta, n, text):
    """An independently acquired page is viewable but never part of a failed job."""
    require(n in meta["failed_pages"], "禁止替换已交付的页面")
    page = canonical([text], "markdown")["pages"][0]
    page["number"] = n
    page["shapes"] = [page_shape(t) for t in page["tables"]]
    meta.setdefault("supplement", {})[str(n)] = page


def _paddle(refs, run):
    # The original worker paused after three document failures. The remaining page
    # responses are independent snapshots. Keep failed pages empty and explicitly flagged.
    rows = read(PRIVATE / "blind/report.json")["paddle"]["forms"]
    out = {}
    for item, row in zip(refs, rows, strict=True):
        uid, n = item["uid"], item["num"]
        require((uid, item["page"]) == (row["uid"], row["page"]), "逐页清单变化")
        path = PRIVATE / "blind" / f"p-{uid}-{n}.json"
        if n == 1 and uid in ("labor08", "health12", "health86"):
            record, folder = service.record_for(run, uid)
            path = folder / record["raw"][0]["name"]
        raw = checked(path, row["sha"])
        end = read(path)["choices"][0]["finish_reason"]
        require(end == row["finish"], "逐页停止标志变化")
        text = vision_page(raw)[0] if end == "stop" else ""
        pages, info = out.setdefault(uid, ([], dict(raw=[], failed_pages=[])))
        require(len(pages) + 1 == n, "逐页样本错位")
        if n == 1:
            # Two single-page inputs were never started by the paused batch.
            # Each had a separate first attempt, without a batch record.
            if uid not in ("labor08", "health12", "health86"):
                info["run"] = None
            pages.append(text)
            info["raw"].append(row["sha"])
            if end != "stop":
                info["failed_pages"].append(n)
        else:
            require(1 in info["failed_pages"], "补取前应有最初的停机页")
            pages.append("")
            info["failed_pages"].append(n)
            info.setdefault("tail", []).append(dict(n=n, sha256=row["sha"], finish=end))
            if end == "stop":
                _supplement(info, n, text)
    return {u: (canonical(v, "markdown"), info) for u, (v, info) in out.items()}


def local_ocr(name, item):
    p = WORK / name / (item["id"] + ".json")
    obj = read(p)
    pages = obj["pages"] if name.startswith("apple") else obj["raw"]
    require(
        obj["id"] == item["id"]
        and obj["pack"] == item["pack"]
        and obj["input_sha256"] == item["sha256"]
        and len(pages) == item["pages"],
        "本地 OCR 输入不符",
    )
    pred = canonical(
        pages if name.startswith("apple") else ["\n".join(page["rec_texts"]) for page in pages]
    )
    return pred, obj["elapsed"], hashfile(p)


def _loaded(name, plans, forms):
    if name in PIXEL or name == "upgrade":
        return {}, {}
    runs = PREVIOUS.get(name)
    if name.startswith("magpie_"):
        runs = read(WORK / "magpie.json")[name]
    if not runs:
        ids = read(WORK / (name + ".json"))
        runs = (ids["synth"], ids["forms"])
    for plan, run in zip(plans, runs, strict=True):
        other = plan_for(run)
        if name.startswith("magpie_"):
            engine = other["engine"]
            require(
                engine["id"] == name and engine["params"]["model"] == engine["version"], "模型路由不符"
            )
            reference = plan_for(PREVIOUS["qwen"][int(plan["pack"] == "cnforms11")])["engine"]
            require(
                all(engine[k] == reference[k] for k in ("format", "kind", "url", "timeout"))
                and {k: v for k, v in engine["params"].items() if k != "model"}
                == {k: v for k, v in reference["params"].items() if k != "model"},
                "四路推理参数不一致",
            )
        require(
            other["policy"] == POLICY
            and other["selection"] == plan["selection"]
            and other["seal"] == plan["seal"]
            and other["items"] == plan["items"],
            "清单、顺序或评分版本变化",
        )
        count = service.replay(run)
        require(
            count == len(plan["items"]) or (name == "paddle" and run == runs[1] and count == 3),
            "回放数量不符",
        )
    if name == "native":
        require(service.replay("20261218T055227-7965abb0ef") == 1, "补测快照失效")
    return dict(zip(("complex300", "cnforms11"), runs)), _paddle(
        forms, runs[1]
    ) if name == "paddle" else {}


def _scan_times():
    data = {}
    log = checked(PRIVATE / "scan18/run.log", SCAN18_TIMING)
    for line in log.decode("utf-8").splitlines():
        if match := re.match(r"^([A-Za-z0-9_-]+) \d+ ([0-9.]+) \[", line):
            data.setdefault(match[1], []).append(float(match[2]))
    return data


def _missing_tail(meta, parts, start, item, name):
    """Only diagnose pages *after* a stopped request. Never turn a failed job into a success."""
    uid = item["id"]
    original, _ = _raw(PREVIOUS["qwen"][int(item["pack"] == "cnforms11")], uid)
    for n in range(start, len(parts) + 1):
        path = WORK / "tails" / name / f"{uid}-{n}.json"
        info = read(path)
        require(
            (info["run"], info["uid"], info["n"], info["input"])
            == (meta["run"], uid, n, original["sent_png_sha256"][n - 1]),
            "诊断页绑定错误",
        )
        raw = checked(path.with_suffix(".raw"), info["sha256"])
        meta.setdefault("tail", []).append(info)
        if info["http"] != 200:
            meta["page_notes"][n] = dict(http=info["http"])
            continue
        try:
            text, usage, _ = vision_page(raw)
        except (Invalid, ValueError, KeyError, IndexError, TypeError, AttributeError):
            meta["page_notes"][n] = dict(invalid=True)
            continue
        _supplement(meta, n, text)
        meta.setdefault("supplement_usage", []).append(usage)


def _wps_error(state):
    if state.get("error"):
        return state["error"]
    return "WPS 转换失败 " + ",".join(state.get("errors") or ["未提供错误码"])


def source(name, item, runs, paddle, times):
    uid, pack = item["id"], item["pack"]
    n = item["pages"]
    meta = dict(run=runs.get(pack), failed_pages=[], retry=False, seconds=None, raw=[], fee=None)
    failed = False
    if name in PIXEL:
        pred, meta["seconds"], digest = local_ocr(name, item)
        reference, _ = _raw(PREVIOUS["qwen"][int(pack == "cnforms11")], uid)
        images = read(WORK / name / (uid + ".json"))["images"]
        require(images == [v + ".png" for v in reference["sent_png_sha256"]], "本机 OCR 页面图像不符")
        meta["raw"] = [digest]
    elif name == "upgrade":
        path = PRIVATE / "scan18" / uid
        require(hashfile(Path(str(path) + ".pdf")) == item["sha256"], "本地 scantext 输入不符")
        raw = Path(str(path) + ".raw").read_bytes()
        pred = scantext(raw, dict(kind="scantext", params=dict(mode="auto")), n, item["sha256"])
        attempts = times.get(uid, [])
        meta.update(raw=[sha(raw)], seconds=sum(attempts) if attempts else None, retry=len(attempts) > 1)
        if len(attempts) > 1:
            meta["initial_error_s"] = sum(attempts[:-1])
    elif name == "paddle" and pack == "cnforms11":
        pred, info = paddle[uid]
        meta.update(info)
    else:
        pred, record = _raw(runs[pack], uid)
        if name == "native" and record["status"] != "ok":
            require(uid == "health05", "未知重试")
            meta.update(run="20261218T055227-7965abb0ef", retry=True, initial_error_s=record["elapsed"])
            pred, record = _raw(meta["run"], uid)
        require(
            record["sha256"] == item["sha256"] and record["truth_sha256"] == item["truth_sha256"],
            "文件绑定变化",
        )
        meta.update(
            seconds=record["elapsed"] + meta.get("initial_error_s", 0),
            raw=[q["sha256"] for q in record["raw"]],
        )
        if record["status"] in ("failed", "timeout"):
            failed = True
            meta["failed_pages"] = list(range(1, n + 1))
            meta["error"] = record["error"]
            if name.startswith("magpie_"):
                # Whole-file status stays failed. Expose usable page responses only for case diagnosis.
                parts = [""] * n
                meta["usage"] = []
                meta["finish"] = []
                meta["page_notes"] = {}
                for j, rx in enumerate(record["raw"], 1):
                    raw = service.raw_result(meta["run"], uid, j)
                    try:
                        obj = loads(raw)
                        meta["usage"].append(obj.get("usage"))
                        candidate = obj["choices"][0]
                        meta["finish"].append(candidate.get("finish_reason"))
                        parts[j - 1] = vision_page(raw)[0]
                        meta["failed_pages"].remove(j)
                    except (Invalid, ValueError, KeyError, IndexError, TypeError, AttributeError):
                        # Never turn a partial token stream into scored text.
                        if len(meta["finish"]) == j and meta["finish"][-1] == "length":
                            snippet = candidate["message"].get("content") or ""
                            meta["page_notes"][j] = dict(
                                length=len(snippet), nbsp=snippet.count("&nbsp;")
                            )
                _missing_tail(meta, parts, len(record["raw"]) + 1, item, name)
                diagnostic = canonical(parts, "markdown")
                if pack == "cnforms11":
                    pred = diagnostic
                else:
                    meta["diagnostic_pages"] = diagnostic["pages"]
        if name.startswith("wps_"):
            info, f = wps_paths(PRIVATE / "wps/cache", {"input_sha256": item["sha256"]}, name[4:])
            state = read(info)
            require((state["state"] == "downloaded") == bool(pred), "WPS 任务与预测不一致")
            meta.update(seconds=state.get("elapsed_s") if pred else None, fee=state["actual_fee"])
            if pred:
                envelope = loads(service.raw_result(meta["run"], uid, 1))
                require(
                    hashfile(f) == state["raw_sha256"] == envelope["raw_sha256"],
                    "WPS 缓存与离线批次不匹配",
                )
                meta.update(raw=[state["raw_sha256"]], page_source=pred["page_source"])
            else:
                meta["error"] = _wps_error(state)
    if pred:
        require(pred["paginated"] and len(pred["pages"]) == n, "当前研究要求核验全部页码")
        if (name == "qwen" or name.startswith("magpie_")) and not failed:
            meta.update(png=pred["sent_png_sha256"], usage=pred.get("usage"))
        if name.startswith("magpie_") and not failed:
            original, _ = _raw(PREVIOUS["qwen"][int(pack == "cnforms11")], uid)
            require(meta["png"] == original["sent_png_sha256"], "Magpie 图像不一致")
    else:
        require(len(meta["failed_pages"]) == n or meta.get("diagnostic_pages"), "缺少响应")
    meta["status"] = (
        "failed"
        if failed or meta["failed_pages"]
        else ("ok" if any(p["text"].strip() or p["tables"] for p in pred["pages"]) else "empty")
    )
    return pred, meta


def box_audit(data, pred):
    """Only unique, exact, same-page line matches. Not coordinates of all words."""
    details = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for n, (page, p, meta) in enumerate(
            zip(doc, pred["pages"], pred["wps_coordinates"], strict=True), 1
        ):
            lines = p["text"].split("\n") if meta["lines"] else []
            require(len(lines) == len(meta["lines"]), "WPS 行内换行，需按原元数据核对")
            for j, s in enumerate(lines):
                box = pdf_box(meta, j, page)
                row = dict(n=n, index=j, box=box, center=None, iou=None)
                details.append(row)
                if box is None or len(s.strip()) < 3:
                    continue
                hits = page.search_for(s.strip())
                if len(hits) != 1:
                    continue
                ref = hits[0] * page.rotation_matrix
                if compact(page.get_textbox(hits[0])) != compact(s):
                    continue
                query = pymupdf.Rect(box)
                area = abs(ref & query)
                row.update(
                    center=abs((ref.tl + ref.br - query.tl - query.br) / 2),
                    iou=area / (abs(ref) + abs(query) - area),
                )
    return details


def challenge(x, pages, reference):
    kind, n = x["kind"], x["num"]
    p = pages[n - 1]
    if kind == "blank":
        return blank(pages)
    if kind == "options":
        return guidance(pages)
    if kind == "page":
        return where(pages, re.search("「(.+?)」", x["question"])[1])
    if kind == "tail":
        return decide([p] * 3).get("tail", {}).get("values", [None])[0]
    values = slots(p["text"])[kind]
    j = int(x["key"].split("/")[1])
    expected = slots(reference["pages"][n - 1]["text"])[kind]
    return values[j] if len(values) == len(expected) else None


def page_shape(t):
    coords = grid(t) if t else {}
    return [max((r for r, c in coords), default=0), max((c for r, c in coords), default=0)]


def white_pages(items):
    """Detect *exact* white pixels before reading any reference labels. Keep the page index."""
    white = []
    for item in items:
        reference, _ = _raw(PREVIOUS["qwen"][int(item["pack"] == "cnforms11")], item["id"])
        data = checked(paths(item)[0], item["sha256"])
        for n, digest in enumerate(reference["sent_png_sha256"], 1):
            image = render(data, "pdf", n, 160)
            require(sha(image) == digest, "空白页实验图像变化")
            with Image.open(BytesIO(image)) as im:
                if all(lo == hi == 255 for lo, hi in im.convert("RGB").getextrema()):
                    white.append((item["id"], n))
    require(white == [("s00026-mixed", 2)], "请复核全白页集合")
    return white


def simulate_white(stats, item, num):
    """Secondary analysis only. Never feed its output to the official score or case table."""
    row = stats["docs"][item["id"]]
    pages = list(row.get("diagnostic_pages") or row["pages"])
    supplemental = row.get("supplement", {})
    for n, page in supplemental.items():
        pages[int(n) - 1] = page
    remaining = set(row["failed_pages"]) - set(map(int, supplemental))
    require(len(pages) == item["pages"] and remaining <= {num}, "缺少非空白页")
    pages[num - 1] = canonical([""])["pages"][0] | {"number": num}
    _, truth = pair(item)
    ev = score(truth, dict(paginated=True, pages=pages))
    alt = Counter(stats["counts"])
    alt.subtract(row["counts"])
    alt.update(ev["counts"])
    require(
        alt["full"] == 10 and alt["content_n"] == stats["counts"]["content_n"], "空白页实验改变了分母"
    )
    return dict(
        id=item["id"],
        page=num,
        counts=alt,
        rates=rates(alt),
        sample=ev["counts"],
        reference=truth["pages"][num - 1]["text"] == "",
    )


def token_control(forms):
    """Verify the separate one-page token-budget comparison from both stored responses."""
    root = WORK / "control-ds09"
    info = read(root / "start")
    meta = read(root / "meta.json")
    uid, n = "labor08", 2
    run = read(WORK / "magpie.json")["magpie_deepseek_v41_flash"][1]
    params = dict(plan_for(run)["engine"]["params"])
    dpi = params.pop("dpi")
    prompt = params.pop("prompt")
    require(
        info["run"] == run
        and info["uid"] == uid
        and info["page"] == n
        and dpi == 160
        and info["prompt"] == sha(prompt.encode())
        and params["max_tokens"] == 8192
        and info["params"] == params | {"max_tokens": 16384},
        "参数对照配置变化",
    )
    original, _ = _raw(PREVIOUS["qwen"][1], uid)
    require(
        info["sha256"] == original["sent_png_sha256"][n - 1] and meta["http"] == 200, "参数对照输入不一致"
    )
    old = service.raw_result(run, uid, n)
    new = checked(root / "raw", meta["sha"])
    text = vision_page(new)[0]
    p = canonical(["", text], "markdown")
    prev, result = loads(old), loads(new)
    require(prev["choices"][0]["finish_reason"] == "length", "对照基线变化")
    f = next(x for x in forms if x["uid"] == uid and x["num"] == n)
    grade9 = grade(f, p["pages"])
    require(
        grade9 == read(root / "grade.json") and p == read(root / "prediction.json"), "参数对照回放不符"
    )
    rows = []
    for limit, obj in [(8192, prev), (16384, result)]:
        usage = obj["usage"]
        rows.append(
            dict(
                limit=limit,
                finish=obj["choices"][0]["finish_reason"],
                completion=usage["completion_tokens"],
                reasoning=usage["completion_tokens_details"]["reasoning_tokens"],
            )
        )
    return dict(
        requests=rows,
        page=p["pages"][1],
        grade=grade9,
        elapsed=meta["elapsed"],
        raw=[sha(old), sha(new)],
        image=info["sha256"],
    )


def results():
    plans = [plan_for(run) for run in BASE]
    items = [x for p in plans for x in p["items"]]
    require(len({i["sha256"] for i in items}) == 15 and sum(i["pages"] for i in items) == 29, "样本变化")
    forms = build()["pages"]
    require(len(forms) == 11, "公开件范围变化")
    cases = read(PRIVATE / "blind/report.json")["rows"]
    require(len(cases) == len({x["id"] for x in cases}) == 103, "复查样本变化")
    result = dict(
        policy=POLICY,
        selection=[p["selection"] for p in plans],
        engines={},
        items=items,
        cases=[
            {
                k: x[k]
                for k in (
                    "id",
                    "uid",
                    "num",
                    "page",
                    "kind",
                    "key",
                    "group",
                    "gold",
                    "question",
                    "previous",
                    "value",
                    "status",
                    "image",
                )
            }
            for x in cases
        ],
    )
    times = _scan_times()
    require(
        sha(dump({i["id"]: hashfile(PRIVATE / "scan18" / (i["id"] + ".raw")) for i in items}))
        == SCAN18_RAW,
        "本机 scantext-pp 1.8 回执有变化",
    )
    white = white_pages(items)
    result["token_control"] = token_control(forms)
    for name, label in TITLES.items():
        runs, paddle = _loaded(name, plans, forms)
        stats = dict(name=label, docs={}, forms=[], cases={})
        result["engines"][name] = stats
        grand = Counter()
        for i in items:
            uid = i["id"]
            raw, ref = pair(i)
            pred, entry = source(name, i, runs, paddle, times)
            stats["docs"][uid] = entry
            entry["pages"] = pred["pages"] if pred else []
            for p in entry["pages"] or entry.get("diagnostic_pages", []):
                p["shapes"] = [page_shape(t) for t in p["tables"]]
            if pred and name == "wps_json":
                entry["coordinates"] = box_audit(raw, pred)
            if i["scope"] == "full":
                ev = score(ref, pred or {"paginated": True, "pages": []}, entry["status"] != "ok")
                if entry["run"]:
                    record, _ = service.record_for(entry["run"], uid)
                    require(ev["counts"] == record["counts"], "指标重算不一致 " + name + " " + uid)
                grand.update(ev["counts"])
                entry.update(
                    counts=ev["counts"],
                    rates=rates(ev["counts"]),
                    page_scores=ev["pages"],
                    fields=fixed_fields(ref, pred),
                    errors=ev["errors"],
                )
            for f in forms:
                if f["uid"] != uid:
                    continue
                if f["num"] in entry["failed_pages"]:
                    g = dict(auto="失败", tests=[])
                else:
                    g = grade(f, entry["pages"])
                stats["forms"].append(dict(uid=uid, page=f["page"], num=f["num"], **g))
            for x in cases:
                if x["uid"] != uid:
                    continue
                val = (
                    challenge(x, entry["pages"], ref)
                    if pred and x["num"] not in entry["failed_pages"]
                    else None
                )
                stats["cases"][str(x["id"])] = dict(
                    value=val, ok=val is not None and slot_text(val) == slot_text(x["gold"])
                )
        docs = list(stats["docs"].values())
        require(len(stats["cases"]) == 103, "复查项丢失")
        stats.update(
            counts=grand,
            rates=rates(grand),
            status=Counter(e["status"] for e in docs),
            timing=timings(e["seconds"] for e in docs if e["status"] != "failed"),
            macro_content=statistics.mean(e["rates"]["content"] for e in docs if "rates" in e),
        )
        if name == "qwen" or name.startswith("magpie_"):
            uid, n = white[0]
            stats["blank_simulation"] = simulate_white(stats, next(i for i in items if i["id"] == uid), n)
        print(
            name,
            round(100 * stats["rates"]["content"], 2),
            stats["status"],
            Counter(f["auto"] for f in stats["forms"]),
            flush=True,
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="新建本机 JSON 证据文件，包含逐页输出")
    args = parser.parse_args()
    require(not args.out.exists(), "保留之前的快照，请指定新文件")
    result = results()
    save(args.out, result)
    print(sha(dump(result)))


if __name__ == "__main__":
    main()
