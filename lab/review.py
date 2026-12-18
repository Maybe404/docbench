"""Human triage sits outside the immutable scoring artifacts, including for v1 runs."""

from __future__ import annotations

from collections import Counter
from functools import lru_cache

from filelock import FileLock

from . import core, service
from .core import dump, now, read, require, save, sha, slug
from .jobs import location

POLICY = "review-1"
VERDICTS = ("mismatch", "uncertain", "failed", "unscored", "matched")
DECISIONS = ("accept", "reject", "unsure", "reopen")


def classify(row):
    """Match only within the declared scope. Never infer grades from rounded rates."""
    c = Counter(row["counts"])
    status = row["status"]
    if status != "ok":
        return "failed", [{"empty": "空结果", "timeout": "解析超时"}.get(status, "解析失败")]
    if not c["evaluated"]:
        return "unscored", ["无标准答案" if row["scope"] == "none" else "无可执行评分条件"]

    errors = []
    if c["numbers_edits"]:
        errors.append("数字序列不同")
    if c["tables_ok"] != c["tables"] or c["tables"] != c["pred_tables"]:
        if c["tables"] and not c["pred_tables"]:
            errors.append("缺少结构化表格")
        elif not c["shape_ok"] == c["cells"] == c["pred_cells"]:
            errors.append("表格格位或跨度不同")
        else:
            errors.append("表格内容不同")
    if c["hits"] < c["checks"]:
        errors.append(f"{c['checks'] - c['hits']} 项检查未通过")
    if c["full"]:
        if c["content_edits"]:
            errors.append("正文内容或顺序不同")
        if not c["word_sequence_ok"]:
            errors.append("英文单词序列不同")
        if "output_pages" in c and not c["ref_pages"] == c["page_ok"] == c["output_pages"]:
            errors.append("页数或逐页内容不同")
    warnings = list(row.get("warnings", []))
    if errors:
        return "mismatch", errors + warnings
    if c["unsupported"]:
        warnings.append("有未执行的检查条件")
    if c["full"] and not c["verified_full"]:
        warnings.append("未能验证逐页内容或结构")
    elif c["full"] and not c["verified_strict"]:
        warnings.append("内容与结构通过，严格文本有差异")
    if warnings or row.get("issue"):
        return "uncertain", warnings or ["有待核实的解析提示"]
    return "matched", [
        dict(
            full="逐页严格文本与标注结构一致",
            tables="已标表格一致",
            partial="已标局部符合",
            checks="已执行条件通过",
        )[row["scope"]]
    ]


def _path(run):
    return core.HOME / "review" / (slug(run) + ".json")


def log(run):
    path = _path(run)
    return read(path) if path.exists() else {}


def _events(history, uid, digest):
    events = history.get(uid, [])
    require(all(x["record"] == digest for x in events), "复核记录与原始结果不匹配")
    return events


def decision(run, uid, action, note, revision):
    require(action in DECISIONS and len(note) <= 1000, "无效复核选项或备注过长")
    path = _path(run)
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + ".lock"):
        _, row, _ = service.bound(run, uid)
        digest = sha(dump(row))
        history = log(run)
        events = _events(history, uid, digest)
        require(revision == len(events), "复核记录已更新，请重新打开样本")
        events.append(dict(record=digest, at=now(), action=action, note=note.strip(), policy=POLICY))
        history[uid] = events
        save(path, history)
        return detail(row, history)


def detail(row, history):
    verdict, reasons = classify(row)
    events = _events(history, row["id"], sha(dump(row)))
    return dict(policy=POLICY, verdict=verdict, reasons=reasons, events=events, revision=len(events))


@lru_cache(maxsize=96)
def _index(root, digest, stat):
    # Retain only routing data across batches, not every raw result or page.
    return tuple(
        (r["id"], r["scope"], r["status"], *classify(r), sha(dump(r)))
        for r in service.results(root.name).values()
    )


def rows(run):
    root = location(run)
    info = (root / "rows.json").stat()
    digest = read(root / "digests.json")["rows.json"]
    return _index(root, digest, (info.st_size, info.st_mtime_ns, info.st_ino))


def queue(states, *, run="", verdict="", stage="pending", query="", page=1, overview=False):
    require(stage in ("pending", "resolved", "all") and page > 0, "无效的复核筛选")
    require(not verdict or verdict in VERDICTS, "无效的判定")
    require(not run or any(h["id"] == run for h in states), "找不到批次")
    states = [h for h in states if h["status"] in ("completed", "paused") and (not run or h["id"] == run)]
    summary, counts, stage_counts = Counter(), Counter(), Counter()
    selected, per_run = [], {}
    search = query.casefold().strip()
    offset = (page - 1) * 25
    total = 0
    catalogs = {}
    for h in states:
        rid = h["id"]
        history = log(rid)
        stats = Counter()
        # Upload IDs are content hashes. Include the source name for people finding their files.
        sources = {}
        if not overview and h["pack"].startswith("user-"):
            if h["pack"] not in catalogs:
                catalogs[h["pack"]] = service.dataset(h["pack"])[1]
            sources = catalogs[h["pack"]]
        records = rows(rid)
        require(len(records) == h["done"], "复核列表与报告数量不符，请刷新")
        for uid, scope, status, kind, reasons, digest in records:
            events = _events(history, uid, digest)
            last = events[-1]["action"] if events else ""
            resolved = last in ("accept", "reject")
            pending = not resolved and (kind != "matched" or last in ("unsure", "reopen"))
            stats[kind] += 1
            stats["pending"] += int(pending)
            stats["resolved"] += int(resolved)
            if overview:
                continue
            name = sources.get(uid, {}).get("source", "")
            if (
                search
                and search not in " ".join([name, uid, rid, h["label"], h["pack"], *reasons]).casefold()
            ):
                continue
            stage_counts["all"] += 1
            stage_counts["pending"] += int(pending)
            stage_counts["resolved"] += int(resolved)
            if (stage == "pending" and not pending) or (stage == "resolved" and not resolved):
                continue
            counts[kind] += 1
            if verdict and kind != verdict:
                continue
            if offset <= total < offset + 25:
                selected.append(
                    dict(
                        id=uid,
                        source=name,
                        scope=scope,
                        status=status,
                        run=rid,
                        label=h["label"],
                        pack=h["pack"],
                        verdict=kind,
                        reasons=reasons,
                        decision=last,
                        pending=pending,
                    )
                )
            total += 1
        per_run[rid] = dict(stats)
        summary.update(stats)
    return dict(
        policy=POLICY,
        rows=selected,
        total=total,
        counts=counts,
        stages=stage_counts,
        summary=summary,
        by_run=per_run,
    )
