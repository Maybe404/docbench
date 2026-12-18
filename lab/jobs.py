"""Local job journal. Atomically commit only fully scored items; never implicitly retry an API request."""

from __future__ import annotations

import csv
import io
import os
import queue
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone

from filelock import FileLock, Timeout

from .config import LOCAL, configure, credential, runtime
from .core import (
    ROOT,
    RUNS,
    Invalid,
    atomic,
    catalog,
    checked,
    dump,
    hashfile,
    loads,
    now,
    pair,
    paths,
    read,
    require,
    save,
    sha,
    slug,
)
from .score import POLICY, breakdown, rates, score, summarize


def select(rows, track="", tag="", limit=0, seed=42, ids=None, split=""):
    require(
        type(limit) is int and 0 <= limit <= 100000 and type(seed) is int and 0 <= seed < 2**31,
        "选择参数越界",
    )
    if ids is not None:
        require(
            isinstance(ids, list) and ids and len(ids) == len(set(ids)) and all(k in rows for k in ids),
            "选择包含重复或未知样本",
        )
        require(not (limit or track or tag or split), "指定 ID 时不可同时筛选")
        return [rows[k] for k in ids]
    eligible = [
        r
        for r in rows.values()
        if (not track or r["track"] == track)
        and (not tag or tag in r["tags"])
        and (not split or r["split"] == split)
    ]
    require(eligible, "没有符合条件的样本")
    return sorted(eligible, key=lambda r: sha(f"{seed}/{r['id']}".encode()))[: limit or None]


def location(run):
    p = RUNS / slug(run)
    require(p.is_dir() and not p.is_symlink(), "找不到任务")
    return p


def plan_for(run):
    d = location(run)
    m = loads(checked(d / "plan.json", (d / "plan.sha256").read_text().strip()))
    require(m["id"] == run, "任务 ID 不符")
    return m


def gate(engine, allow):
    require(engine["kind"] in LOCAL or allow, "请确认本次接口传输或命令执行")
    if engine.get("key_env"):
        require(credential(engine), "请先设置环境变量 " + engine["key_env"])


def write_state(d, plan, status, done, message="", current=""):
    save(
        d / "status.json",
        dict(
            id=plan["id"],
            status=status,
            done=done,
            total=len(plan["items"]),
            engine=plan["engine"]["id"],
            label=plan["engine"]["label"],
            pack=plan["pack"],
            created=plan["created"],
            selection=plan["selection"],
            message=message,
            current=current,
            updated=now(),
            **({"batch": plan["batch"][0]} if "batch" in plan else {}),
        ),
    )


def prepare(
    pack,
    engine,
    *,
    allow=False,
    params=None,
    timeout=None,
    revision=None,
    expected_selection=None,
    **filters,
):
    config = configure(engine, params, timeout, revision)
    gate(config, allow)
    seal, rows = catalog(pack)
    selected = select(rows, **filters)
    require(len(selected) <= 100000, "样本太多")
    if config["kind"] in ("pymupdf", "pdfium", "pypdf"):
        require(
            all(r["ext"] == "pdf" for r in selected),
            "该基线仅读 PDF 文字层，请选择 PDF 测试集或使用 OCR/视觉接口",
        )
    if config["kind"] in ("scantext", "mineru_cloud"):
        limit = 10 if config["kind"] == "scantext" else 200
        require(
            all(r["pages"] <= limit for r in selected), f"当前接口每份最多 {limit} 页，请调整样本范围"
        )
    selection = sha(dump(selected))
    if expected_selection:
        require(expected_selection == selection, "样本选择已变动，请重新确认")
    run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:10]
    return dict(
        id=run,
        created=now(),
        pack=pack,
        seal=seal,
        selection=selection,
        items=selected,
        engine=config,
        filters=filters,
        runtime=runtime(),
        policy=POLICY,
    )


def publish(plan):
    run = plan["id"]
    d = RUNS / run
    d.mkdir(exist_ok=False, parents=True)
    save(d / "plan.json", plan)
    atomic(d / "plan.sha256", sha(dump(plan)).encode())
    write_state(d, plan, "queued", 0)
    return run


def create(pack, engine, **kwargs):
    return publish(prepare(pack, engine, **kwargs))


class Worker:
    def __init__(self):
        self.process = None
        self.calls = 0

    def start(self):
        p = subprocess.Popen(
            [sys.executable, "-m", "lab.worker"],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
        )
        self.process = p
        self.calls = 0
        replies = queue.Queue()
        self.replies = replies

        def reader():
            try:
                for line in p.stdout:
                    replies.put(line)
            finally:
                replies.put(b"")

        threading.Thread(target=reader, daemon=True).start()

    def close(self):
        p = self.process
        if not p:
            return
        if p.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, check=False
                )
            else:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if p.poll() is None:
                p.kill()
        p.wait()
        try:
            p.stdin.close()
        except BrokenPipeError:
            pass
        p.stdout.close()
        self.process = None

    def call(self, r, e, folder):
        if not self.process or self.calls >= 250:
            self.close()
            self.start()
        p = self.process
        msg = dict(
            path=str(paths(r)[0]),
            sha256=r["sha256"],
            pages=r["pages"],
            uid=r["id"],
            pack=r["pack"],
            ext=r["ext"],
            engine=e,
            folder=str(folder),
        )
        started = time.monotonic()
        try:
            p.stdin.write(dump(msg) + b"\n")
            p.stdin.flush()
            self.calls += 1
            line = self.replies.get(timeout=e["timeout"])
            if not line:
                raise BrokenPipeError
            res = loads(line)
        except (BrokenPipeError, queue.Empty) as exc:
            self.close()
            timed = isinstance(exc, queue.Empty)
            res = dict(
                ok=False,
                error="文档总超时" if timed else "解析进程意外退出",
                timeout=timed,
                elapsed=time.monotonic() - started,
            )
        require(not res.get("invalid"), res.get("error", "校验失败"))
        return res


def result_row(r, folder, res, truth):
    status = "ok" if res["ok"] else "timeout" if res.get("timeout") else "failed"
    pred = read(folder / "prediction.json") if res["ok"] else {"paginated": True, "pages": []}
    if res["ok"] and not any(p["text"].strip() or p["tables"] for p in pred["pages"]):
        status = "empty"
    evaluation = score(truth, pred, failed=status != "ok")
    notes = evaluation["warnings"]
    for i, p in enumerate(pred["pages"], 1):
        notes.extend("第 " + str(i) + " 段 " + s for s in p["warnings"])
    if pred.get("diagnostics"):
        notes.append("解析器报告诊断信息，详见原始结果")
    if pred["paginated"] and len(pred["pages"]) != r["pages"] and res["ok"] and r["scope"] != "full":
        notes.append("返回页数与输入不符")
    save(folder / "evaluation.json", evaluation)
    c = evaluation["counts"]
    issue = bool(
        status != "ok"
        or notes
        or evaluation["errors"]
        or c.get("hits", 0) < c.get("checks", 0)
        or (c.get("full") and not c.get("verified_full"))
    )
    raw = []
    for p in sorted(folder.glob("raw-*.bin")):
        raw.append({"name": p.name, "sha256": hashfile(p), "size": p.stat().st_size})
    if "raw" in res:
        require(res["raw"] == raw, "原始输出写入校验失败")
    files = {"evaluation.json": hashfile(folder / "evaluation.json")}
    if res["ok"]:
        files["prediction.json"] = hashfile(folder / "prediction.json")
    return dict(
        id=r["id"],
        track=r["track"],
        scope=r["scope"],
        group=r["group"],
        tags=r["tags"],
        split=r["split"],
        sha256=r["sha256"],
        truth_sha256=r["truth_sha256"],
        status=status,
        error=res.get("error", ""),
        raw=raw,
        files=files,
        attempt=folder.name,
        counts=c,
        rates=rates(c),
        elapsed=res["elapsed"],
        warnings=notes,
        issue=issue,
    )


def csv_report(records):
    cols = [
        "id",
        "scope",
        "track",
        "group",
        "split",
        "status",
        "issue",
        "elapsed",
        "sha256",
        "truth_sha256",
    ]
    keys = sorted({k for x in records for k in x["rates"]})
    counts = sorted({k for x in records for k in x["counts"]})
    s = io.StringIO(newline="")
    w = csv.writer(s)
    w.writerow(cols + ["rate_" + k for k in keys] + ["count_" + k for k in counts] + ["error"])

    def safe(v):
        return "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "@", "+", "-")) else v

    for r in records:
        w.writerow(
            [safe(r[k]) for k in cols]
            + [r["rates"].get(k) for k in keys]
            + [r["counts"].get(k, 0) for k in counts]
            + [safe(r["error"])]
        )
    return s.getvalue().encode("utf-8-sig")


def committed(d, r, verify=False):
    item = d / "items" / slug(r["id"])
    record = loads(checked(item / "record.json", (item / "record.sha256").read_text().strip()))
    require(all(record[k] == r[k] for k in ("id", "sha256", "truth_sha256")), "结果不属于此样本")
    if verify:
        folder = item / slug(record["attempt"])
        require(
            set(record["files"]) <= {"prediction.json", "evaluation.json"}
            and "evaluation.json" in record["files"],
            "缺少评分文件",
        )
        require(
            [x["name"] for x in record["raw"]]
            == [f"raw-{i:04}.bin" for i in range(1, len(record["raw"]) + 1)],
            "原始输出路径异常",
        )
        for name, digest in record["files"].items():
            require(hashfile(folder / name) == digest, "结果文件发生变化")
        for raw in record["raw"]:
            require(hashfile(folder / raw["name"]) == raw["sha256"], "原始响应已变化")
    return record


def report_values(plan, rows, status):
    return dict(
        id=plan["id"],
        policy=plan["policy"],
        selection=plan["selection"],
        total=len(plan["items"]),
        status=status,
        summary=summarize(rows),
        **{k: breakdown(rows, k) for k in ("track", "tags", "scope", "split")},
    )


def report(d, plan, rows, status):
    obj = report_values(plan, rows, status)
    atomic(d / "results.csv", csv_report(rows))
    save(d / "report.json", obj)
    save(d / "rows.json", rows)
    save(
        d / "digests.json",
        {name: hashfile(d / name) for name in ["results.csv", "rows.json", "report.json", "plan.json"]},
    )
    return obj


def execute(run, allow=False, resume=False):
    d = location(run)
    try:
        with FileLock(str(d / "job.lock"), timeout=0):
            plan = plan_for(run)
            e = plan["engine"]
            gate(e, allow)
            state = read(d / "status.json")["status"]
            require(state != "completed" and (state == "queued" or resume), "请显式恢复已中断的任务")
            require(plan["runtime"] == runtime(), "代码、依赖或运行环境已变化，请新建批次")
            records = []
            worker = Worker()
            bad = 0
            reason = ""
            state = "invalid"
            try:
                write_state(d, plan, "validating", 0, "逐一验证输入与答案")
                seal, rows = catalog(plan["pack"])
                require(
                    seal == plan["seal"] and sha(dump(plan["items"])) == plan["selection"],
                    "计划与当前数据版本冲突",
                )
                for r in plan["items"]:
                    if (d / "STOP").exists():
                        break
                    require(r == rows[r["id"]], "清单不符")
                    pair(r)
                for r in plan["items"]:
                    folder = d / "items" / slug(r["id"])
                    if (folder / "record.json").exists():
                        records.append(committed(d, r, True))
                        continue
                    if (d / "STOP").exists():
                        state = "paused"
                        reason = "已暂停，不自动重试"
                        break
                    write_state(d, plan, "running", len(records), current=r["id"])
                    _, truth = pair(r)
                    attempt = folder / uuid.uuid4().hex
                    attempt.mkdir(parents=True)
                    res = worker.call(r, e, attempt)
                    record = result_row(r, attempt, res, truth)
                    atomic(folder / "record.sha256", sha(dump(record)).encode())
                    save(folder / "record.json", record)
                    records.append(record)
                    bad = bad + 1 if record["status"] in ("failed", "timeout", "empty") else 0
                    if bad >= 3 and len(records) < len(plan["items"]) and e["kind"] not in LOCAL:
                        state = "paused"
                        reason = "连续三次调用失败或空结果，已暂停以防重复费用"
                        break
                else:
                    state = "completed"
            except KeyboardInterrupt:
                state = "paused"
                reason = "用户中断"
            except Exception as e1:
                state = "invalid"
                reason = (
                    str(e1)
                    if isinstance(e1, Invalid)
                    else type(e1).__name__ + "：检查数据、输出及本地权限"
                )[:500]
                import traceback

                traceback.print_exc()
            finally:
                worker.close()
                (d / "STOP").unlink(missing_ok=True)
            result = report(d, plan, records, state)
            write_state(d, plan, state, len(records), reason)
            return result
    except Timeout as exc:
        raise Invalid("任务已在运行") from exc
