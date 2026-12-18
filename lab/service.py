"""Read-only views share the same artifacts and score policy as the CLI."""

from __future__ import annotations

import subprocess
import sys
import unicodedata
import uuid
from collections import Counter
from functools import lru_cache
from pathlib import Path

from filelock import FileLock, Timeout

from .config import runtime
from .core import (
    DATA,
    ROOT,
    RUNS,
    Invalid,
    build,
    catalog,
    checked,
    dump,
    loads,
    pack_path,
    pair,
    read,
    require,
    sha,
    slug,
)
from .jobs import location, plan_for, select
from .score import NUMBER, compact, differences, rates, score, strict


def isolated(mode, data, ext, num=1, dpi=144, renderer="mupdf", diagnostics=False):
    require(
        mode in ("inspect", "render", "model")
        and ext in ("pdf", "png", "jpg")
        and renderer in ("mupdf", "pdfium"),
        "文件类型或预览模式错误",
    )
    try:
        p = subprocess.run(
            [sys.executable, "-m", "lab.preview", mode, ext, str(num), str(dpi), renderer],
            cwd=ROOT,
            input=data,
            timeout=40,
            capture_output=True,
        )
    except subprocess.TimeoutExpired as e:
        raise Invalid("预览超时，请下载原件检查") from e
    if p.returncode:
        raise Invalid("无法安全读取此页或文件，未替换为其他页面。请下载原件核对。")
    if mode == "inspect":
        return int(p.stdout)
    require(p.stdout.startswith(b"\x89PNG"), "渲染失败")
    return (p.stdout, bool(p.stderr.strip())) if diagnostics else p.stdout


def _document(data, name, reference, reviewed, truth_name, track):
    require(0 < len(data) <= 64 * 1024 * 1024, "原件须在 64 MiB 以内")
    ext = Path(name).suffix.lower().lstrip(".")
    if ext == "jpeg":
        ext = "jpg"
    require(ext in ("pdf", "png", "jpg"), "仅接收 PDF / JPG / PNG")
    require(track in ("upload", "native", "scan", "mixed"), "类别错误")
    n = isolated("inspect", data, ext)
    if reference is not None:
        require(reviewed, "需确认答案已经逐页核对")
        require(0 < len(reference) <= 8 * 1024 * 1024, "答案为空或超出 8 MiB")
        if truth_name.lower().endswith(".txt"):
            pages = reference.decode("utf-8-sig").split("\f")
            require(len(pages) == n, "TXT 请用换页符 U+000C 分隔，与真实页数一致")
            truth = {
                "scope": "full",
                "pages": [dict(number=i, text=s, blank=not s.strip()) for i, s in enumerate(pages, 1)],
            }
        else:
            truth = loads(reference)
            require(truth.get("input_sha256") == sha(data), "答案中的 input_sha256 与上传文件不匹配")
            require(truth.get("scope") in ("full", "tables"), "上传答案仅接受 full 或 tables")
            require(not any("checks" in p for p in truth["pages"]), "自定义全文答案不可混入局部检查")
        state = "用户确认，未独立审校"
    else:
        truth = dict(scope="none", pages=[{"number": i} for i in range(1, n + 1)])
        state = "无答案，仅用于解析"
    return ext, n, truth, state


def upload(data, name, reference=None, *, reviewed=False, truth_name="", track="upload"):
    return upload_pack([(name, data, truth_name, reference)], reviewed, track)


def filename(name):
    return unicodedata.normalize("NFC", Path((name or "").replace(chr(92), "/")).name)


def match_files(files, answers):
    """Never silently associate answers by upload position, including partial batches."""
    require(1 <= len(files) <= 50, "一次可导入 1–50 份文档")
    if len(files) == len(answers) == 1:
        name, data = files[0]
        answer, ref = answers[0]
        require(Path(filename(answer)).suffix.lower() in (".txt", ".json"), "答案仅支持 TXT 或 JSON")
        return [(name, data, answer, ref)]
    refs = {}
    for name, data in answers:
        path = Path(filename(name))
        require(path.suffix.lower() in (".txt", ".json"), "答案仅支持 TXT 或 JSON")
        key = path.stem.casefold()
        require(key not in refs, "同一个原件只能有一份答案")
        refs[key] = (path.name, data)
    seen = set()
    items = []
    for name, data in files:
        name = filename(name)
        key = Path(name).stem.casefold()
        require(name and key not in seen, "原件主文件名重复，无法唯一对应答案")
        seen.add(key)
        answer, ref = refs.pop(key, ("", None))
        items.append((name, data, answer, ref))
    require(not refs, "存在未匹配的答案，请确保批量上传时原件与答案主文件名相同")
    return items


def upload_pack(items, reviewed=False, track="upload", title=""):
    pack = "user-" + uuid.uuid4().hex[:12]
    require(1 <= len(items) <= 50, "一次可导入 1–50 份文档")
    title = title.strip() or filename(items[0][0])[:100]
    require(0 < len(title) <= 120, "数据集名称须为 1–120 字")
    labeled = sum(ref is not None for _, _, _, ref in items)
    info = {}
    with build(pack, title, info) as builder:
        for name, data, truth_name, ref in items:
            label = filename(name)
            try:
                ext, n, truth, state = _document(data, label, ref, reviewed, truth_name, track)
                digest = sha(data)
                builder.add(
                    "file-" + digest[:16],
                    data,
                    ext,
                    truth,
                    track=track,
                    tags=["user"],
                    group=digest,
                    source=label,
                    n=n,
                    split="user",
                )
            except Invalid as e:
                raise Invalid(f"{label} · {e}") from e
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
                raise Invalid(f"{label} · 答案格式、字段或编码错误") from e
        info["coverage"] = (
            state
            if len(items) == 1
            else f"{labeled} 份有答案（用户确认，未独立审校），{len(items) - labeled} 份无答案，仅解析"
        )
    return pack


def packs():
    out = []
    for path in sorted(DATA.glob("*/seal.json")):
        if path.parent.name.startswith("."):
            continue
        slug(path.parent.name)
        out.append(read(path))
    return sorted(
        out,
        key=lambda a: (
            not a["pack"].startswith("user-"),
            a["pack"] != "starter",
            a["pack"] != "extended",
            a["pack"],
        ),
    )


@lru_cache(maxsize=6)
def _cached(pack, seal_stat, manifest_stat):
    return catalog(pack)


def dataset(pack):
    p = pack_path(pack)
    return _cached(pack, (p / "seal.json").stat().st_mtime_ns, (p / "manifest.jsonl").stat().st_mtime_ns)


def selection(pack, **filters):
    seal, rows = dataset(pack)
    chosen = select(rows, **filters)
    return {
        "selection": sha(dump(chosen)),
        "count": len(chosen),
        "pages": sum(r["pages"] for r in chosen),
        "formats": Counter(r["ext"] for r in chosen),
        "sample": chosen[:30],
        "groups": len({x["group"] for x in chosen}),
        "seal": seal,
        "tags": Counter(t for r in rows.values() for t in r["tags"]),
        "splits": Counter(r["split"] for r in rows.values()),
    }


def sample(pack, uid):
    rows = dataset(pack)[1]
    require(slug(uid) in rows, "样本不存在")
    return rows[uid]


def status(run):
    d = location(run)
    s = read(d / "status.json")
    require(s["id"] == run, "任务状态文件异常")
    if s["status"] in ("running", "validating", "queued"):
        try:
            with FileLock(str(d / "job.lock"), timeout=0):
                s = read(d / "status.json")
                if s["status"] in ("running", "validating", "queued"):
                    s["status"] = "interrupted"
        except Timeout:
            pass
    return s


def history():
    return [
        status(p.parent.name)
        for p in sorted(RUNS.glob("*/status.json"), reverse=True)
        if not p.parent.name.startswith(".")
    ]


def pause(run):
    d = location(run)
    require(status(run)["status"] in ("running", "validating", "queued"), "当前任务未运行")
    (d / "STOP").touch()


def artifact(run, filename):
    d = location(run)
    digests = read(d / "digests.json")
    require(
        filename in ("report.json", "rows.json", "results.csv", "plan.json") and filename in digests,
        "没有该报告",
    )
    return checked(d / filename, digests[filename])


def load_report(run):
    require(status(run)["status"] in ("completed", "paused"), "评测未完成或无效")
    obj = loads(artifact(run, "report.json"))
    require(obj["id"] == run, "批次不符")
    return obj


@lru_cache(maxsize=4)
def _results(run, digest, observed):
    return {r["id"]: r for r in loads(checked(location(run) / "rows.json", digest))}


def results(run):
    root = location(run)
    info = (root / "rows.json").stat()
    return _results(
        run, read(root / "digests.json")["rows.json"], (info.st_size, info.st_mtime_ns, info.st_ino)
    )


def record_for(run, uid):
    d = location(run)
    uid = slug(uid)
    require(status(run)["status"] in ("completed", "paused"), "任务尚未生成报告")
    r = results(run).get(uid)
    require(r is not None, "这份文件尚未测试")
    item = d / "items" / uid
    require(read(item / "record.json") == r, "记录与报告不符")
    return r, item / slug(r["attempt"])


def bound(run, uid):
    r, path = record_for(run, uid)
    s = sample(status(run)["pack"], uid)
    require(
        s["sha256"] == r["sha256"] and s["truth_sha256"] == r["truth_sha256"], "数据集与运行快照不一致"
    )
    return s, r, path


def detail(run, uid):
    s, r, d = bound(run, uid)
    _, t = pair(s)
    pred, ev = prediction(d, r)
    return {"sample": s, "record": r, "truth": t, "prediction": pred, "evaluation": ev}


def prediction(d, r):
    def load(n):
        return loads(checked(d / n, r["files"][n]))

    pred = load("prediction.json") if "prediction.json" in r["files"] else None
    return pred, load("evaluation.json")


def raw_result(run, uid, index):
    r, d = record_for(run, uid)
    require(1 <= index <= len(r["raw"]), "无此响应")
    meta = r["raw"][index - 1]
    name = f"raw-{index:04}.bin"
    require(name == meta["name"], "响应序号不符")
    return checked(d / name, meta["sha256"])


def sent_image(run, uid, num):
    s, r, folder = bound(run, uid)
    data, _ = pair(s)
    pred, _ = prediction(folder, r)
    require(
        pred and 1 <= num <= len(pred.get("sent_png_sha256", [])),
        "该次请求不是逐页图片输入，或未完整提交",
    )
    e = plan_for(run)["engine"]
    dpi = e["params"]["dpi" if e["kind"] == "vision" else "docbench_page_dpi"]
    image = isolated("model", data, s["ext"], num, dpi)
    require(sha(image) == pred["sent_png_sha256"][num - 1], "当前渲染字节与原请求不一致，拒绝显示")
    return image


def diff_view(run, uid, num, mode):
    require(mode in ("content", "strict", "numbers", "literal"), "未知比对模式")
    details = detail(run, uid)
    require(details["sample"]["scope"] == "full", "仅全文答案可逐字比对")
    a = details["truth"]["pages"]
    pred = details["prediction"]
    b = pred["pages"] if pred and details["record"]["status"] == "ok" else []
    if num:
        require(not pred or pred["paginated"] or len(a) == 1, "当前输出仅有整份全文，无法可靠对齐到页面")
        require(1 <= num <= max(len(a), len(b)), "页码越界")
        a = a[num - 1 : num]
        b = b[num - 1 : num]
    norm = {"content": compact, "strict": strict, "numbers": NUMBER.findall, "literal": strict}[mode]
    if mode == "literal":
        b = [{"text": p.get("literal", p["text"])} for p in b]
    sa, sb = (norm("\n".join(p["text"] for p in seq)) for seq in (a, b))
    return dict(reference=sa, predicted=sb, **differences(sa, sb))


def compare(run, other):
    a, b = plan_for(run), plan_for(other)
    require(
        run != other and status(run)["status"] == status(other)["status"] == "completed",
        "需选择两个不同的已完成批次",
    )
    require(
        a["policy"] == b["policy"]
        and a["selection"] == b["selection"]
        and a["pack"] == b["pack"]
        and a["seal"] == b["seal"],
        "样本、顺序、数据版本或评分策略不一致，不可直接比较",
    )
    # A change in unrelated modules also changes runtime.code. Require both complete
    # raw-to-CSV replays to agree with their snapshots before comparing across builds.
    rechecked = any(
        a["runtime"][k] != b["runtime"][k] for k in ("code", "packages", "python", "platform")
    )
    if rechecked:
        for name, plan in ((run, a), (other, b)):
            require(replay(name) == len(plan["items"]), "跨版本离线复核不完整")
    left = load_report(run)
    right = load_report(other)
    require(
        left["selection"] == right["selection"] == a["selection"]
        and left["status"] == right["status"] == "completed",
        "报告样本或状态不符",
    )
    offline = [plan["id"] for plan in (a, b) if plan["engine"]["kind"] == "offline"]
    return {
        "a": left,
        "b": right,
        "rechecked": rechecked,
        "offline": offline,
        "replay_code_sha256": sha(dump(runtime()["code"])) if rechecked else None,
    }


def replay(run):
    from .adapters import reconstruct
    from .jobs import committed, csv_report, report_values
    from .score import POLICY

    plan = plan_for(run)
    require(plan["policy"] in ("db-1.0", POLICY), "评分策略版本不同")
    seal, rows = catalog(plan["pack"])
    require(plan["seal"] == seal and sha(dump(plan["items"])) == plan["selection"], "数据集版本不符")
    require(artifact(run, "plan.json") == dump(plan), "任务清单发生变化")
    expected = load_report(run)
    rs = loads(artifact(run, "rows.json"))
    require(
        len(rs) <= len(plan["items"]) and expected["status"] == status(run)["status"],
        "快照与运行状态不符",
    )
    for row, r in zip(plan["items"], rs):
        require(r["id"] == row["id"], "输出样本错位")
        require(rows[row["id"]] == row, "样本绑定不符")
        data, t = pair(row)
        saved, path = record_for(run, r["id"])
        require(committed(location(run), row, verify=True) == r, "结果记录不一致")
        pred, ev = prediction(path, saved)
        if r["status"] in ("ok", "empty"):
            payloads = (checked(path / raw["name"], raw["sha256"]) for raw in saved["raw"])
            reconstructed = reconstruct(payloads, plan["engine"], row, data)
            require(dump(reconstructed) == dump(pred), "原始响应映射回放不一致 " + r["id"])
            nonempty = any(p["text"].strip() or p["tables"] for p in reconstructed["pages"])
            require(nonempty == (r["status"] == "ok"), "空输出判定不符")
        result = score(
            t, pred or {"paginated": True, "pages": []}, r["status"] != "ok", policy=plan["policy"]
        )
        for k in ["counts", "checks", "errors", "pages"]:
            require(dump(result[k]) == dump(ev[k]), "回放不一致 " + k + " " + r["id"])
        require(result["counts"] == r["counts"] and rates(r["counts"]) == r["rates"], "指标不符")
    require(
        report_values(plan, rs, expected["status"]) == expected
        and (len(rs) == len(plan["items"]) or expected["status"] == "paused"),
        "汇总不一致",
    )
    require(artifact(run, "results.csv") == csv_report(rs), "CSV 与序列化分数不符")
    return len(rs)
