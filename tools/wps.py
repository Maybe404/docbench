"""WPS v7 conversion and offline import. Only use a temporary URL publisher for authorized inputs."""

from __future__ import annotations

import argparse
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from filelock import FileLock

from lab.core import HOME, Invalid, atomic, checked, dump, loads, now, read, require, save, sha, slug
from lab.wps import MAX_BYTES, envelope

API = "https://openapi.wps.cn"
BASE = API + "/v7/developer/weboffice"
FORMATS = ("json", "docx")


class Rejected(Invalid):
    """The service refused a request, without issuing a conversion task."""


def inputs(manifest, pack=None):
    rows = read(manifest)
    seen = set()
    for row in rows:
        row.setdefault("pack", pack)
        key = slug(row["pack"]), slug(row["id"])
        require(key not in seen, "重复样本")
        seen.add(key)
        p = (manifest.parent / row["input"]).resolve()
        require(
            p.parent == manifest.parent.resolve()
            and p.suffix.lower() == ".pdf"
            and type(row["pages"]) is int
            and row["pages"] > 0,
            "导出文件路径、页数或格式错误",
        )
        require(checked(p, row["input_sha256"]).startswith(b"%PDF-"), "输入不是 PDF")
    return rows


def paths(root, row, fmt):
    digest = row["input_sha256"]
    require(fmt in FORMATS and re.fullmatch("[a-f0-9]{64}", digest), "非法缓存键")
    # v7, URL only, no additional conversion options.
    base = root / "v7-default" / digest / fmt
    return base / "task.json", base / ("raw." + fmt)


def export(root, row, fmt, out=HOME / "predictions"):
    meta, raw = paths(root, row, fmt)
    state = read(meta)
    path = out / ("wps_" + fmt) / slug(row["pack"]) / (slug(row["id"]) + ".json")
    require(
        state["format"] == fmt
        and state["input_sha256"] == row["input_sha256"]
        and state["pages"] == row["pages"],
        "无已完成的匹配任务",
    )
    if state["state"] in ("rejected", "failed"):
        # Keep status separate from predictions. Do not export server text, credentials or task IDs.
        status = re.search(
            r"\bHTTP ([0-9]{3})\b(?: code=(-?[0-9]{1,12})(?=\s|$))?", state.get("error", "")
        )
        failure = dict(
            id=row["id"],
            input_sha256=row["input_sha256"],
            wps_format=fmt,
            state=state["state"],
            http=status[1] if status else None,
            code=status[2] if status else None,
        )
        sidecar = path.with_suffix(".failed.json")
        require(not path.exists(), "已有成功预测，拒绝用失败结果覆盖")
        if sidecar.exists():
            require(read(sidecar) == failure, "已记录过不同失败，请使用新目录")
        else:
            save(sidecar, failure)
        raise Invalid("已记录 WPS 请求拒绝或任务失败")
    require(state["state"] == "downloaded", "无已完成的匹配任务")
    obj = envelope(row["id"], row["input_sha256"], checked(raw, state["raw_sha256"]), fmt, row["pages"])
    data = dump(obj)
    require(len(data) <= MAX_BYTES, "WPS 离线文件过大")
    if path.exists():
        require(path.read_bytes() == data, "已有不同投影，请在新目录核验")
    else:
        atomic(path, data)
    return obj


def _error(data):
    # No verbatim server messages, task URLs, or credentials in diagnostics.
    msg = str(data.get("errMsgs", "")) + str(data.get("msg", ""))
    labels = (
        "dns",
        "timeout",
        "resolve",
        "download",
        "invalid_scope",
        "capability",
        "token",
        "limit",
        "频繁",
        "权限",
        "下载",
        "超时",
        "失败",
        "格式",
        "过期",
        "配额",
        "额度",
        "余额",
        "不足",
        "次数",
        "超出",
        "用尽",
        "上限",
        "quota",
        "balance",
        "forbidden",
        "payment",
        "permission",
        "scope",
        "exceed",
        "insufficient",
        "no privilege for ocr_pdf",
    )
    return [s for s in labels if s in msg.lower()]


def _code(value):
    return str(value) if re.fullmatch(r"-?[0-9]{1,12}", str(value)) else "unknown"


def poll_state(data):
    status, progress = int(data["status"]), int(data.get("progress") or 0)
    if status == 1 and progress == 100 and data.get("download_url"):
        return "ready"
    if status in (2, 5):
        return "waiting"
    if status in (3, 4):
        return "failed"
    raise Invalid("WPS 未返回完整成功结果")


def _get(client, url, limit):
    with client.stream("GET", url) as response:
        require(response.status_code == 200, "下载 HTTP " + str(response.status_code))
        data = bytearray()
        for chunk in response.iter_bytes():
            require(len(data) + len(chunk) <= limit, "下载文件超过限制")
            data.extend(chunk)
    return bytes(data)


def _result_url(url):
    u = urlsplit(url)
    require(
        u.scheme in ("http", "https")
        and u.hostname
        and not u.username
        and not u.password
        and u.port in (None, 443)
        and u.hostname.endswith(
            (
                ".wps.cn",
                ".kdocs.cn",
                ".wpscdn.cn",
                ".wps.com",
                ".ksyun.com",
                ".ks3-cn-beijing.ksyuncs.com",
            )
        ),
        "未知 WPS 下载域，需人工核验主机",
    )
    return u._replace(scheme="https").geturl()


class WPS:
    """Pass a clean httpx.Client with no default credentials and redirects disabled."""

    def __init__(self, client, credentials):
        self.client = client
        self.credentials = credentials
        self.token = None
        self.expires = 0

    def auth(self):
        if self.credentials.get("WPS_ACCESS_TOKEN"):
            return self.credentials["WPS_ACCESS_TOKEN"]
        if time.monotonic() >= self.expires:
            resp = self.client.post(
                API + "/oauth2/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.credentials["WPS_APP_ID"],
                    "client_secret": self.credentials["WPS_APP_SECRET"],
                },
            )
            require(resp.status_code == 200, "WPS 鉴权 HTTP " + str(resp.status_code))
            body = loads(resp.content)
            require(body.get("access_token"), "WPS 鉴权失败 " + _code(body.get("code")))
            self.token = body["access_token"]
            self.expires = time.monotonic() + max(0, int(body.get("expires_in", 7200)) - 90)
        return self.token

    def _api(self, method, path, **kwargs):
        resp = self.client.request(
            method, BASE + path, headers={"Authorization": "Bearer " + self.auth()}, **kwargs
        )
        if resp.status_code != 200:
            try:
                err = loads(resp.content)
            except ValueError:
                err = {}
            if not isinstance(err, dict):
                err = {}
            labels = _error({"msg": err})
            error = Rejected if resp.status_code in (400, 401, 403, 413, 415, 429) else Invalid
            raise error(f"WPS HTTP {resp.status_code} code={_code(err.get('code'))} " + ",".join(labels))
        body = loads(resp.content)
        require(
            _code(body.get("code")) == "0",
            "WPS 业务错误 " + _code(body.get("code")) + " " + ",".join(_error(body)),
        )
        return body["data"]

    def collect(self, root, row, fmt, url=None, timeout=480):
        meta, raw = paths(root, row, fmt)
        meta.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(str(meta) + ".lock", timeout=0):
            if meta.exists():
                info = read(meta)
                require(
                    info["format"] == fmt and info["input_sha256"] == row["input_sha256"], "缓存不匹配"
                )
                if info["state"] == "downloaded":
                    checked(raw, info["raw_sha256"])
                    return info
                require(info["state"] == "submitted", "已有失败或未确认提交，禁止自动重复付费")
            else:
                require(
                    url and urlsplit(url).scheme == "https" and not raw.exists(),
                    "缺少临时 HTTPS 链接或已有孤立结果",
                )
                require(
                    sha(_get(self.client, url, 64 * 1024 * 1024)) == row["input_sha256"],
                    "临时链接原件哈希不符",
                )
                self.auth()
                info = dict(
                    format=fmt,
                    input_sha256=row["input_sha256"],
                    pages=row["pages"],
                    state="submitting",
                    created=now(),
                    started=time.time(),
                    actual_fee=None,
                )
                save(meta, info)
                try:
                    data = self._api("POST", "/pdf/convert/to/" + fmt, json={"url": url})
                except Rejected as exc:
                    info.update(state="rejected", error=str(exc), elapsed_s=time.time() - info["started"])
                    save(meta, info)
                    raise
                task = str(data["task_id"])
                require(re.fullmatch("[A-Za-z0-9_-]{1,200}", task), "WPS 任务编号格式不符")
                info.update(state="submitted", task_id=task, submitted=now())
                save(meta, info)
            until = time.monotonic() + timeout
            while time.monotonic() < until:
                data = self._api("GET", "/tasks/convert/to/" + fmt + "/" + info["task_id"])
                state = poll_state(data)
                info.update(
                    status=int(data["status"]), progress=int(data.get("progress") or 0), checked=now()
                )
                if state == "failed":
                    info.update(
                        state="failed", errors=_error(data), elapsed_s=time.time() - info["started"]
                    )
                    save(meta, info)
                    raise Invalid("WPS 转换失败 " + ",".join(info["errors"]))
                if state == "ready":
                    info["ready"] = now()
                    save(meta, info)
                    result = _get(self.client, _result_url(data["download_url"]), MAX_BYTES)
                    require(not raw.exists() or raw.read_bytes() == result, "原始下载已存在且内容不同")
                    if not raw.exists():
                        atomic(raw, result)
                    info.update(
                        state="downloaded",
                        raw_sha256=sha(result),
                        downloaded=now(),
                        elapsed_s=time.time() - info["started"],
                    )
                    save(meta, info)
                    return info
                save(meta, info)
                time.sleep(2)
            raise Invalid("WPS 等待超时，可继续查询原任务")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--pack")
    parser.add_argument("--cache", type=Path, default=HOME / "private/wps/cache")
    parser.add_argument("--format", choices=FORMATS, action="append")
    parser.add_argument(
        "--submit-urls", type=Path, help="仅明确获准后使用，输入 SHA-256 到临时 HTTPS 链接的本地 JSON"
    )
    args = parser.parse_args()
    rows = inputs(args.manifest, args.pack)
    links = read(args.submit_urls) if args.submit_urls else None
    failures = 0
    with httpx.Client(timeout=60, trust_env=False, follow_redirects=False) as client:
        wps = WPS(client, os.environ)
        for row in rows:
            for fmt in args.format or FORMATS:
                try:
                    if links is not None:
                        try:
                            wps.collect(args.cache, row, fmt, links.get(row["input_sha256"]))
                        except Invalid:
                            meta, _ = paths(args.cache, row, fmt)
                            if not meta.exists() or read(meta)["state"] not in ("failed", "rejected"):
                                raise
                    export(args.cache, row, fmt)
                    print(row["id"], fmt, "ok")
                except Exception as exc:
                    failures += 1
                    print(
                        row["id"], fmt, type(exc).__name__, str(exc) if isinstance(exc, Invalid) else ""
                    )
    if failures:
        raise SystemExit(f"{failures} 项失败，保留分母并检查本地任务状态")


if __name__ == "__main__":
    main()
