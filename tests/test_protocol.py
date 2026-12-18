"""Real socket tests, no third-party calls. Verify wire formats, returned bodies and fail-closed behavior."""

import http.server
import io
import sys
import threading
import time
import zipfile
from base64 import b64decode

import pytest

from lab import adapters
from lab.config import configure
from lab.core import Invalid, dump, loads, sha
from lab.jobs import create, execute, plan_for
from lab.service import detail, replay


@pytest.fixture()
def mocker():
    calls = []

    class Server(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            calls.append((self.path, self.headers, body))
            values = {
                "/mineru": {"results": {"input": {"md_content": "# 档案"}}},
                "/ppocr": {
                    "errorCode": 0,
                    "result": {"ocrResults": [{"prunedResult": {"rec_texts": ["A", "12"]}}]},
                },
                "/pplayout": {"result": {"layoutParsingResults": [{"markdown": {"text": "**A** B"}}]}},
                "/vision": {
                    "choices": [{"message": {"content": "**标题**"}, "finish_reason": "stop"}],
                    "usage": {"total_tokens": 122},
                },
                "/truncated": {"choices": [{"message": {"content": "一半"}, "finish_reason": "length"}]},
                "/custom": {"data": {"text": "上传结果"}},
                "/fields": {"data": {"records": [{"content": "甲"}, {"content": "乙"}]}},
                "/bad": {"success": False, "data": {"text": "不能当作正确输出"}},
                "/echo": {"error": self.headers.get("Authorization")},
                "/blank": {"data": {"text": ""}},
                "/pending": {"status": "pending"},
            }
            if self.path == "/slow":
                time.sleep(2)
            if self.path == "/zip":
                b = io.BytesIO()
                with zipfile.ZipFile(b, "w") as z:
                    z.writestr("markdown.md", "**测试结果**")
                result = b.getvalue()
            else:
                result = dump(values.get(self.path, {}))
            self.send_response({"/slow": 200, "/pending": 202, "/denied": 403}.get(self.path, 200))
            self.send_header("Content-Length", str(len(result)))
            self.end_headers()
            try:
                self.wfile.write(result)
            except BrokenPipeError:
                pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
    t = threading.Thread(target=server.serve_forever, args=(0.03,), daemon=True)
    t.start()
    try:
        yield "http://127.0.0.1:" + str(server.server_port), calls
    finally:
        server.shutdown()
        server.server_close()
        t.join()


@pytest.mark.parametrize(
    "name,path,expect",
    [
        ("mineru", "mineru", "档案"),
        ("mineru_zip", "zip", "测试结果"),
        ("ppocr", "ppocr", "A\n12"),
        ("structure", "pplayout", "A B"),
        ("paddle_vl", "pplayout", "A B"),
        ("vision", "vision", "标题"),
        ("custom", "custom", "上传结果"),
    ],
)
def test_post(home, mocker, name, path, expect):
    url, calls = mocker
    e = configure(name)
    e["url"] = url + "/" + path
    payload = (home / "datasets/starter/input/s00000-native.pdf").read_bytes()
    raw = []
    result = adapters.parse(payload, "pdf", 1, e, raw.append, "sample", "x")
    assert result["pages"][0]["text"] == expect
    assert len(calls) == len(raw) == 1
    _, headers, body = calls[0]
    if e["kind"] in ("ppocr", "pplayout"):
        j = loads(body)
        assert j["fileType"] == 0 and b64decode(j["file"]) == payload
    if name == "vision":
        j = loads(body)
        msg = j["messages"][0]["content"]
        assert msg[0]["text"] == e["params"]["prompt"] and msg[1]["image_url"]["url"].startswith(
            "data:image/png;base64,"
        )
        assert sha(b64decode(msg[1]["image_url"]["url"].split(",")[1])) == result["sent_png_sha256"][0]
    if name in ("custom", "mineru", "mineru_zip"):
        assert payload in body and (b'name="files"' if name == "mineru" else b'name="file"') in body
        assert "multipart/form-data" in headers["Content-Type"]


def test_custom_fields_and_binary(home, mocker):
    url, calls = mocker
    e = {
        **configure("custom"),
        "transport": "base64",
        "url": url + "/fields",
        "result_path": "data.records",
        "page_path": "content",
        "params": {"language": "zh"},
    }
    r = adapters.parse(b"\xff\xd8a", "jpg", 2, e, lambda x: None, "item", "pack")
    assert r["pages"][1]["text"] == "乙" and loads(calls[0][2]) == {"language": "zh", "file": "/9hh"}
    e.update(transport="binary", params={})
    adapters.parse(b"payload", "pdf", 2, e, lambda x: None, "item", "pack")
    assert calls[-1][2] == b"payload"


@pytest.mark.parametrize(
    "name,path",
    [("vision", "truncated"), ("custom", "bad"), ("custom", "denied"), ("mineru_zip", "pending")],
)
def test_no_credit_for_incomplete(home, mocker, name, path):
    url, calls = mocker
    raw = []
    e = {**configure(name), "url": url + "/" + path}
    with pytest.raises(Invalid):
        adapters.parse(
            (home / "datasets/starter/input/s00000-native.pdf").read_bytes(),
            "pdf",
            1,
            e,
            raw.append,
            "x",
            "p",
        )
    assert len(raw) == len(calls) == 1


def custom_profile(home, url):
    file = home / "engines.toml"
    file.write_text(
        file.read_text(encoding="utf8").replace("http://127.0.0.1:9000/parse", url), encoding="utf8"
    )


def test_safety_and_replay(home, mocker, monkeypatch):
    url, calls = mocker
    monkeypatch.setenv("MY_API_TOKEN", "house-secret-key")
    custom_profile(home, url + "/custom")
    f = home / "engines.toml"
    f.write_text(
        f.read_text(encoding="utf8").replace('# key_env = "MY_API_TOKEN"', 'key_env = "MY_API_TOKEN"'),
        encoding="utf8",
    )
    with pytest.raises(Invalid):
        create("starter", "custom", limit=1)
    with pytest.raises(Invalid):
        create("starter", "custom", allow=True, params={"apiKey": "secret"})
    assert not calls
    run = create("starter", "custom", allow=True, limit=1)
    with pytest.raises(Invalid):
        execute(run)
    obj = execute(run, True)
    assert obj["status"] == "completed" and obj["summary"]["status"] == {"ok": 1}
    assert calls[0][1]["Authorization"] == "Bearer house-secret-key"
    assert all(
        b"house-secret-key" not in p.read_bytes() for p in (home / "runs").rglob("*") if p.is_file()
    )
    assert replay(run) == 1 and len(calls) == 1
    with pytest.raises(Invalid):
        adapters.parse(
            b"b",
            "pdf",
            1,
            dict(configure("custom"), url=url + "/echo"),
            lambda x: pytest.fail(),
            "a",
            "b",
        )
    assert len(calls) == 2


def test_deadline(home, mocker):
    url, calls = mocker
    custom_profile(home, url + "/slow")
    run = create("starter", "custom", limit=1, timeout=1, allow=True)
    out = execute(run, allow=True)
    assert out["summary"]["status"] == {"timeout": 1} and out["summary"]["rates"]["content"] == 0
    assert replay(run) == 1


def test_failures_pause(home, mocker):
    url, calls = mocker
    custom_profile(home, url + "/denied")
    r = create("starter", "custom", limit=4, allow=True)
    a = execute(r, True)
    assert a["status"] == "paused" and len(calls) == 3 and a["summary"]["files"] == 3
    b = execute(r, True, True)
    assert len(calls) == 4 and b["status"] == "completed" and b["summary"]["rates"]["full"] == 0
    assert replay(r) == 4


def test_command_integration(home):
    f = home / "engines.toml"
    s = home / "toy.py"
    s.write_text(
        "import json,sys,pathlib\n_,inp,out,opt=sys.argv\nassert pathlib.Path(inp).read_bytes().startswith(b'%PDF')\npathlib.Path(out).write_text(json.dumps({'pages':[json.loads(pathlib.Path(opt).read_text())['sample']]}))",
        encoding="utf8",
    )
    with f.open("a", encoding="utf8") as cfg:
        cfg.write(
            "\n[engines.toy]\nkind='command'\nparams={sample='PASS'}\nargv=['"
            + sys.executable
            + "','"
            + str(s)
            + "','{input}','{output}','{params}']\n"
        )
    r = create("starter", "toy", limit=1, allow=True)
    execute(r, True)
    assert replay(r) == 1
    uid = plan_for(r)["items"][0]["id"]
    assert detail(r, uid)["prediction"]["pages"][0]["text"] == "PASS"


def test_forbidden_credential_url(home):
    custom_profile(home, "https://host.local/parse?key=donotuse")
    with pytest.raises(Invalid):
        configure("custom")


def test_page_mapping_requires_order_and_types():
    e = {"page_path": "text", "page_number_path": "index", "page_base": 0}
    assert (
        adapters.response([{"index": 0, "text": "first"}, {"index": 1, "text": "second"}], "text", 2, e)[
            "pages"
        ][1]["text"]
        == "second"
    )
    for number in (0, 2, True):
        with pytest.raises(Invalid):
            adapters.response([{"index": 0, "text": "A"}, {"index": number, "text": "B"}], "text", 2, e)
    with pytest.raises(Invalid):
        adapters.response([{"number": 2, "text": "A"}], "text", 1, {"page_path": "text"})
    with pytest.raises(Invalid):
        adapters.map_payload(
            dump({"status": False, "data": {"text": "oops"}}),
            dict(configure("custom"), success_path="status", success_value=0),
            1,
            None,
            None,
        )


@pytest.mark.parametrize(
    "key,endpoint",
    [
        ("mineru", "mineru"),
        ("mineru_zip", "zip"),
        ("ppocr", "ppocr"),
        ("paddle_vl", "pplayout"),
        ("vision", "vision"),
        ("custom", "custom"),
    ],
)
def test_rebuild_from_responses_only(home, mocker, key, endpoint, monkeypatch):
    url, calls = mocker
    data = (home / "datasets/starter/input/s00008-native.pdf").read_bytes()
    e = {**configure(key), "url": url + "/" + endpoint}
    raw = []
    parsed = adapters.parse(data, "pdf", 3, e, raw.append, "doc", "pack")
    monkeypatch.setattr(adapters.httpx, "stream", lambda *a, **kw: pytest.fail("replay touched HTTP"))
    monkeypatch.setattr(
        adapters.subprocess, "run", lambda *a, **kw: pytest.fail("replay launched command")
    )
    row = dict(ext="pdf", pages=3, id="doc", sha256=sha(data))
    assert adapters.reconstruct(iter(raw), e, row, data) == parsed
    with pytest.raises(Invalid):
        adapters.reconstruct(iter(raw[:-1]), e, row, data)
    assert len(calls) == (3 if key == "vision" else 1)


@pytest.mark.parametrize(
    "key,endpoint", [("ppocr_pages", "ppocr"), ("mineru_pages", "mineru"), ("custom", "custom")]
)
def test_same_png_for_all_models(home, mocker, key, endpoint):
    url, calls = mocker
    data = (home / "datasets/starter/input/s00008-native.pdf").read_bytes()
    e = {**configure(key), "url": url + "/" + endpoint}
    e["params"]["docbench_page_dpi"] = 96
    raw = []
    parsed = adapters.parse(data, "pdf", 3, e, raw.append, "doc", "pack")
    assert len(calls) == len(raw) == 3
    for i, (_, _, body) in enumerate(calls):
        png = adapters.render(data, "pdf", i + 1, 96)
        assert parsed["sent_png_sha256"][i] == sha(png)
        if key == "ppocr_pages":
            assert loads(body)["fileType"] == 1 and b64decode(loads(body)["file"]) == png
        else:
            assert png in body
        assert b"docbench_page_dpi" not in body
    assert [p["number"] for p in parsed["pages"]] == [1, 2, 3]
    row = dict(ext="pdf", pages=3, id="doc", sha256=sha(data))
    assert adapters.reconstruct(iter(raw), e, row, data) == parsed
    with pytest.raises(Invalid):
        adapters.reconstruct(iter(raw[:2]), e, row, data)
    assert len(calls) == 3


def test_saved_model_input(home, mocker):
    from lab.service import sent_image

    url, calls = mocker
    custom_profile(home, url + "/custom")
    run = create("starter", "custom", ids=["s00008-native"], params={"docbench_page_dpi": 96}, allow=True)
    result = execute(run, True)
    assert result["summary"]["status"] == {"ok": 1}
    assert sent_image(run, "s00008-native", 2) in calls[1][2]
    assert replay(run) == 1
    with pytest.raises(Invalid):
        sent_image(run, "s00008-native", 4)
    assert len(calls) == 3
    for bad in [72.9, 401, True]:
        with pytest.raises(Invalid):
            configure("custom", {"docbench_page_dpi": bad})


def test_custom_batch_pauses_and_requires_new_consent(home, mocker, monkeypatch):
    """Two real HTTP adapters. Empty responses must not trigger paid retries."""
    from fastapi.testclient import TestClient

    from lab import batches
    from lab.web import app, token

    base, calls = mocker
    key = "batch-local-test-token-01234567890123456789"
    monkeypatch.setenv("DOCBENCH_API_TOKEN", key)
    with TestClient(
        app, client=("127.0.0.1", 52000), base_url="http://127.0.0.1", headers={"x-docbench": token}
    ) as c:
        targets = []
        for path in ["blank", "custom"]:
            e = (
                c.post(
                    "/api/operator/services",
                    json=dict(label=path, version="test", url=base + "/" + path, result_path="data.text"),
                )
                .raise_for_status()
                .json()
            )
            targets.append(dict(engine=e["id"], revision=e["revision"], params={}, timeout=8))
        monkeypatch.setenv("DOCBENCH_SHARED_ENGINES", ",".join(t["engine"] for t in targets))
        c.headers.pop("x-docbench")
        c.headers["Authorization"] = "Bearer " + key
        choice = {"pack": "starter", "track": "native", "limit": 4}
        digest = c.post("/api/select", json=choice).raise_for_status().json()["selection"]
        q = dict(**choice, targets=targets, expected_selection=digest)
        assert c.post("/api/batches", json=q).status_code == 400
        assert not calls
        data = c.post("/api/batches", json=dict(q, allow=True)).raise_for_status().json()
        url = "/api/batches/" + data["batch"]
        assert batches.slot.acquire(timeout=15)
        batches.slot.release()
        states = c.get(url).raise_for_status().json()["runs"]
        assert [s["status"] for s in states] == ["paused", "interrupted"]
        assert [s["done"] for s in states] == [3, 0]
        assert c.post(url + "/resume", json={}).status_code == 400
        assert len(calls) == 3
        c.post(url + "/resume", json={"allow": True}).raise_for_status()
        assert batches.slot.acquire(timeout=15)
        batches.slot.release()
        states = c.get(url).raise_for_status().json()["runs"]
        assert [s["status"] for s in states] == ["completed", "completed"]
        assert [path for path, _, _ in calls] == ["/blank"] * 4 + ["/custom"] * 4
        assert all(
            b"truth_sha256" not in payload and b"input_sha256" not in payload for _, _, payload in calls
        )
        assert states[0]["summary"]["status"] == {"empty": 4}
        assert states[0]["summary"]["counts"]["full"] == 4
        assert all(replay(r) == 4 for r in data["runs"])
        assert len(calls) == 8


def test_image_batch_agreement_is_not_accuracy(home, mocker, monkeypatch):
    """Two services return the same unrelated text for a labeled and an unlabeled image."""
    from fastapi.testclient import TestClient

    from lab import batches
    from lab.core import ROOT
    from lab.media import render
    from lab.web import app, token

    url, calls = mocker
    fixture = ROOT / "examples/paired"
    files = [
        ("files", (name + ".png", render((fixture / (name + ".pdf")).read_bytes(), "pdf", 1, 96)))
        for name in ("s00000-native", "s00001-native")
    ]
    answer = (fixture / "s00000-native.txt").read_bytes()
    with TestClient(
        app, client=("127.0.0.1", 52000), base_url="http://127.0.0.1", headers={"x-docbench": token}
    ) as client:
        pack = (
            client.post(
                "/api/uploads",
                files=files + [("answers", ("s00000-native.txt", answer))],
                data={"reviewed": "true"},
            )
            .raise_for_status()
            .json()["pack"]
        )
        choice = {"pack": pack}
        selection = client.post("/api/select", json=choice).raise_for_status().json()
        assert selection["formats"] == {"png": 2}
        targets = []
        for transport, auth in [("base64", "api_key"), ("binary", "bearer")]:
            service = (
                client.post(
                    "/api/operator/services",
                    json={
                        "label": transport,
                        "version": "test",
                        "url": url + "/custom",
                        "transport": transport,
                        "auth": auth,
                        "result_path": "data.text",
                    },
                )
                .raise_for_status()
                .json()
            )
            monkeypatch.setenv(service["key_env"], "fake-" + transport)
            targets.append(
                dict(engine=service["id"], revision=service["revision"], params={}, timeout=10)
            )
        group = (
            client.post(
                "/api/batches",
                json={
                    **choice,
                    "targets": targets,
                    "allow": True,
                    "expected_selection": selection["selection"],
                },
            )
            .raise_for_status()
            .json()
        )
        assert batches.slot.acquire(timeout=20)
        batches.slot.release()
        left, right = group["runs"]
        review = client.get("/api/review", params={"batch": group["batch"]}).raise_for_status().json()
        assert review["total"] == 4 and review["counts"] == {"mismatch": 2, "unscored": 2}
        for row in selection["sample"]:
            detail = client.get(f"/api/runs/{left}/sample/{row['id']}").raise_for_status().json()
            assert detail["peers"]["same_text"] and detail["peers"]["available"] == 2
            assert detail["review"]["verdict"] == ("unscored" if row["scope"] == "none" else "mismatch")
        assert replay(left) == replay(right) == 2
        assert len(calls) == 4
        for i, (path, headers, payload) in enumerate(calls):
            assert path == "/custom" and answer not in payload
            if i < 2:
                assert headers["X-API-Key"] == "fake-base64"
                assert set(loads(payload)) == {"file"}
                payload = b64decode(loads(payload)["file"])
            else:
                assert headers["Authorization"] == "Bearer fake-binary"
            assert sha(payload) == selection["sample"][i % 2]["sha256"]
