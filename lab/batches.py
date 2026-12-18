"""One server-side queue per workbench. A batch is a list of bound, replayable v1 runs."""

from __future__ import annotations

import threading
import traceback

from . import jobs, service
from .config import fingerprint
from .core import Invalid, dump, loads, read, require, sha
from .score import cell_map, strict

slot = threading.Lock()
active = set()
_stopping = threading.Event()
_guard = threading.Lock()
_executing = None


def current(run):
    return visible(service.status(run))


def visible(s):
    if s["id"] in active and s["status"] == "interrupted":
        s["status"] = "queued"
    return s


def parameters(value):
    if isinstance(value, str):
        value = loads(value)
    require(type(value) is dict, "参数须是 JSON 对象")
    return value


def create(choice, targets, expected_selection, allow):
    plans, seen = [], set()
    require(expected_selection and 1 <= len(targets) <= 16, "请选择 1 到 16 项服务并核对样本")
    for target in targets:
        require(target["revision"], "请刷新服务配置")
        plan = jobs.prepare(
            **choice,
            **{**target, "params": parameters(target["params"])},
            expected_selection=expected_selection,
            allow=allow,
        )
        key = fingerprint(plan["engine"])
        require(key not in seen, "存在完全重复的服务及参数，请调整或移除")
        seen.add(key)
        if plans:
            require(
                plan["runtime"] == plans[0]["runtime"] and plan["seal"] == plans[0]["seal"],
                "数据或运行环境已变动，请刷新",
            )
        plans.append(plan)
    ids = [p["id"] for p in plans]
    for p in plans:
        p["batch"] = ids
        jobs.publish(p)
    return ids


def members(batch):
    plan = jobs.plan_for(batch)
    ids = plan.get("batch")
    require(ids and ids[0] == batch, "找不到对照任务")
    for run in ids[1:]:
        other = jobs.plan_for(run)
        require(
            all(other[k] == plan[k] for k in ("selection", "policy", "runtime", "pack", "seal"))
            and other.get("batch") == ids,
            "样本、顺序或运行版本不一致，不能并排对比",
        )
    return ids


def pending(batch, allow):
    runs = []
    for run in members(batch):
        state = current(run)["status"]
        if state == "completed":
            continue
        require(state in ("paused", "interrupted"), "该任务不能恢复，请检查各服务状态")
        jobs.gate(jobs.plan_for(run)["engine"], allow)
        runs.append(run)
    require(runs, "任务已完成")
    return runs


def peers(batch, sample):
    """Compare predictions without inferring truth, including for unlabeled uploads."""
    options, text, tables = [], set(), set()
    available, has_table = 0, False
    for index, run in enumerate(members(batch), 1):
        state = current(run)
        if state["status"] not in ("completed", "paused") or sample["id"] not in service.results(run):
            continue
        row, folder = service.record_for(run, sample["id"])
        require(all(row[k] == sample[k] for k in ("sha256", "truth_sha256")), "同组原件绑定不符")
        options.append(dict(run=run, label=state["label"], index=index, status=row["status"]))
        if row["status"] != "ok":
            continue
        pred, _ = service.prediction(folder, row)
        available += 1
        text.add(sha(dump([strict(p["text"]) for p in pred["pages"]])))
        has_table |= any(p["tables"] for p in pred["pages"])
        tables.add(sha(dump([[sorted(cell_map(t).items()) for t in p["tables"]] for p in pred["pages"]])))
    return dict(
        services=options,
        available=available,
        same_text=len(text) == 1 if available > 1 else None,
        same_tables=len(tables) == 1 if available > 1 and has_table else None,
    )


def _task(runs, allow, resume):
    global _executing
    try:
        for run in runs:
            with _guard:
                if _stopping.is_set():
                    break
                _executing = run
            try:
                report = jobs.execute(run, allow, resume)
                if report["status"] != "completed":
                    break
            except Exception as exc:
                if isinstance(exc, Invalid) and "任务已在运行" in str(exc):
                    break
                traceback.print_exc()
                d = jobs.location(run)
                s = read(d / "status.json")
                jobs.write_state(
                    d,
                    jobs.plan_for(run),
                    "invalid",
                    s["done"],
                    str(exc)[:300] if isinstance(exc, Invalid) else "任务异常，请检查终端",
                )
                break
            finally:
                with _guard:
                    _executing = None
                    active.discard(run)
    finally:
        active.difference_update(runs)
        slot.release()


def schedule(fn, allow, resume=False):
    require(slot.acquire(blocking=False), "已有测试在运行，请等待或先暂停")
    runs = []
    try:
        runs = fn()
        _stopping.clear()
        active.update(runs)
        threading.Thread(target=_task, args=(runs, allow, resume), daemon=False).start()
        return runs
    except Exception:
        active.difference_update(runs)
        slot.release()
        raise


def pause(run):
    with _guard:
        if run not in active:
            return service.pause(run)
        if _executing:
            (jobs.location(_executing) / "STOP").touch()
        _stopping.set()
