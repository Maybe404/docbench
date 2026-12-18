"""Real workers and frozen artifacts. All writes use a disposable workspace."""

import base64
import time

import pytest
from fastapi.testclient import TestClient

from lab import batches, config, review, service
from lab.core import ROOT, dump, read, sha
from lab.jobs import plan_for
from lab.score import score
from lab.web import app, token

PAIR = ROOT / "examples/paired"


@pytest.fixture()
def client(home, monkeypatch):
    for key in ("DOCBENCH_API_TOKEN", "DOCBENCH_SHARED_ORIGIN", "DOCBENCH_SHARED_ENGINES"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(
        app, client=("127.0.0.1", 52000), base_url="http://127.0.0.1:8787", headers={"x-docbench": token}
    ) as c:
        yield c
    assert batches.slot.acquire(timeout=15)
    batches.slot.release()


def wait(client, bid):
    for _ in range(300):
        obj = client.get("/api/batches/" + bid).raise_for_status().json()
        if not batches.slot.locked():
            return client.get("/api/batches/" + bid).raise_for_status().json()
        time.sleep(0.04)
    pytest.fail(str(obj["runs"]))


def body(client, *names, **kwargs):
    q = {**{"pack": "starter", "limit": 2}, **kwargs}
    s = client.post("/api/select", json=q).raise_for_status().json()
    engines = {e["id"]: e for e in client.get("/api/init").json()["engines"]}
    targets = [
        {"engine": name, **{k: engines[name][k] for k in ("revision", "params", "timeout")}}
        for name in names
    ]
    return dict(**q, targets=targets, expected_selection=s["selection"])


def test_group_preflight_is_all_or_none(client, home):
    q = body(client, "mupdf", "pypdf")
    url = "/api/batches"
    t1, t2 = q["targets"]
    for bad in [
        {**q, "targets": [t1, t1]},
        {**q, "targets": []},
        {**q, "targets": [t1, {**t2, "revision": ""}]},
        {**q, "targets": [t1, {**t2, "revision": "stale"}]},
        {**q, "targets": [t1, {**t2, "params": '{"foo":1,"foo":2}'}]},
        {**q, "expected_selection": "stale"},
        {**q, "targets": [t1, {**t2, "params": {"api_key": "never-log"}}]},
        body(client, "pdfium", "custom"),
    ]:
        assert client.post(url, json=bad).status_code in (400, 422)
        assert not batches.slot.locked()
        assert not list((home / "runs").glob("*/plan.json"))
    # Changing parameters on an existing service is a legitimate comparison.
    q["targets"] = [t1, {**t1, "params": {"sort": False}}]
    bid = client.post(url, json=q).raise_for_status().json()["batch"]
    assert [s["params"]["sort"] for s in wait(client, bid)["runs"]] == [True, False]


def test_api_scopes_queue_and_immutable_scores(client, home):
    examples = ["s00000-native", "s00000-wrong-ocr", "s00000-scan", "s00001-native"]
    q = body(client, "mupdf", "mupdf_grid", "pdfium", limit=0, ids=examples)
    result = client.post("/api/batches", json=q).raise_for_status().json()
    bid = result["batch"]
    finished = wait(client, bid)
    assert [h["id"] for h in finished["runs"]] == result["runs"]
    assert len(finished["runs"]) == 3
    for state in finished["runs"]:
        rid = state["id"]
        assert state["batch"] == bid and state["status"] == "completed"
        assert [r["id"] for r in plan_for(rid)["items"]] == examples
        assert state["selection"] == q["expected_selection"]
        assert state["summary"] == service.load_report(rid)["summary"]
        assert state["summary"]["status"] == {"ok": 3, "empty": 1}
        assert state["summary"]["counts"]["full"] == 4
    left, right, _ = result["runs"]
    assert service.compare(left, right)["a"]["selection"] == q["expected_selection"]
    assert client.post(f"/api/batches/{bid}/resume", json={}).status_code == 400
    data = client.get(f"/api/batches/{bid}/samples").raise_for_status().json()
    assert [r["id"] for r in data["rows"]] == examples
    cells = data["rows"][3]["results"]
    assert cells[left]["rates"]["cell"] == 0 and cells[right]["rates"]["cell"] == 1
    assert client.get(f"/api/batches/{bid}/samples?query=scan").json()["total"] == 1
    verdicts = [r["results"][left]["review"] for r in data["rows"]]
    assert verdicts[0]["verdict"] == "uncertain"
    assert verdicts[1]["verdict"] == "mismatch" and "数字序列不同" in verdicts[1]["reasons"]
    assert verdicts[2]["verdict"] == "failed" and verdicts[2]["reasons"] == ["空结果"]
    assert verdicts[3]["verdict"] == "mismatch"
    queue = f"/api/review?batch={bid}"
    pending = client.get(queue).json()
    assert pending["stages"]["all"] == 12 and pending["counts"]["failed"] == 3
    assert client.get(queue + "&verdict=failed&query=scan").json()["total"] == 3
    assert client.get(queue + "&page=0").status_code == 400
    assert client.get(queue + "&stage=garbage").status_code == 400
    assert client.get(queue + "&run=other").status_code == 400
    uid = examples[1]
    path = f"/api/runs/{left}"
    snapshot = {
        n: service.artifact(left, n) for n in ["plan.json", "rows.json", "results.csv", "report.json"]
    }
    payload = {"revision": 0, "action": "reject", "note": "数字错位"}
    assert client.post(f"{path}/review/{uid}", json=payload).json()["revision"] == 1
    assert client.post(f"{path}/review/{uid}", json=payload).status_code == 400
    assert client.get(queue).json()["total"] == pending["total"] - 1
    assert client.get(queue + "&stage=resolved").json()["rows"][0]["decision"] == "reject"
    assert client.get(f"/api/runs/{right}/sample/{uid}").json()["review"]["revision"] == 0
    assert (
        client.post(f"{path}/review/{uid}", json=dict(action="unsure", revision=1)).json()["revision"]
        == 2
    )
    assert client.get(queue).json()["total"] == pending["total"]
    d = client.get(f"{path}/sample/{uid}").json()["review"]
    assert [e["action"] for e in d["events"]] == ["reject", "unsure"] and d["verdict"] == "mismatch"
    assert all(service.artifact(left, n) == value for n, value in snapshot.items())
    assert service.replay(left) == 4
    journal = home / "review" / (left + ".json")
    forged = read(journal)
    forged[uid][0]["record"] = "wrong"
    journal.write_bytes(dump(forged))
    assert client.get(queue).status_code == 400


def test_review_uses_evidence_not_rounding():
    def check(scope, ref, pred, *, paginated=True):
        result = score({"scope": scope, "pages": ref}, {"pages": pred, "paginated": paginated})
        return review.classify(dict(scope=scope, status="ok", **result))[0]

    p = {"text": "Sales 12"}
    assert check("full", [p], [p]) == "matched"
    assert check("full", [p], [{"text": "Sales   12"}]) == "uncertain"
    assert check("full", [p, p], [{"text": "Sales 12 Sales 12"}], paginated=False) == "uncertain"
    assert check("full", [p], [p, {"text": ""}]) == "mismatch"
    assert check("full", [p], [{"text": "Sales -12"}]) == "mismatch"
    assert check("full", [p], [{"text": "Sales 12", "warnings": ["projection"]}]) == "uncertain"
    assert check("none", [p], [p]) == "unscored"
    test = dict(id="a", type="present", text="12")
    assert check("checks", [{"checks": [test]}], [p]) == "matched"
    assert check("checks", [{"checks": [test]}], [{"text": "13"}]) == "mismatch"
    baseline = dict(id="b", type="baseline")
    assert check("checks", [{"checks": [baseline]}], [p]) == "unscored"
    assert check("checks", [{"checks": [test, baseline]}], [p]) == "uncertain"
    cell = {"r": 1, "c": 1, "text": "42", "cs": 2}
    table = {"tables": [[cell]]}
    assert check("tables", [table], [table]) == "matched"
    assert check("tables", [table], [{"tables": [[dict(cell, cs=1)]]}]) == "mismatch"
    assert check("tables", [table], [{"tables": [[dict(cell, text="24")]]}]) == "mismatch"
    assert check("partial", [{"skipped": True, "checks": [test]}], [p]) == "uncertain"
    for status in ["empty", "timeout", "failed"]:
        assert review.classify(dict(scope="none", counts={}, status=status))[0] == "failed"


def test_uploads_bind_by_name_and_hash_with_partial_labels(client, home):
    a, b, c = "s00000-native", "s00001-native", "s00008-native"

    def file(name, ext="pdf"):
        return (name + "." + ext, (PAIR / (name + "." + ext)).read_bytes())

    files = [("files", file(k)) for k in [a, b, c]]
    refs = [("answers", file(k, "json")) for k in [c, a]]

    def post(parts, reviewed=True):
        return client.post(
            "/api/uploads", files=parts, data={"reviewed": str(reviewed).lower(), "title": "上传验证"}
        )

    assert post(files + refs, False).status_code == 400
    assert post(files + [("answers", ("bad.txt", b"wrong"))]).status_code == 400
    assert post(files + [("answers", (a + ".json", file(b, "json")[1]))]).status_code == 400
    assert post(files + [("answers", (c + ".txt", b"one-page"))]).status_code == 400
    assert post(files + files).status_code == 400
    assert post(files + refs + refs).status_code == 400
    assert post(files + [("files", ("other.pdf", file(a)[1]))]).status_code == 400
    assert post(files + [("files", ("broken.pdf", b"broken"))]).status_code == 400
    assert not list((home / "datasets").glob("user-*"))
    pack = post(files + refs).raise_for_status().json()["pack"]
    seal, rows = service.dataset(pack)
    assert seal["scopes"] == {"full": 2, "none": 1}
    assert all(r["sha256"] == sha((PAIR / r["source"]).read_bytes()) for r in rows.values())
    q = body(client, "mupdf", "pdfium", pack=pack, limit=0)
    bid = client.post("/api/batches", json=q).raise_for_status().json()["batch"]
    done = wait(client, bid)
    assert done["review"]["summary"]["unscored"] == 2
    assert all(s["summary"]["counts"]["evaluated"] == 2 for s in done["runs"])
    result = client.get("/api/review", params=dict(batch=bid, query=b)).json()
    assert result["total"] == 2 and all(r["source"] == b + ".pdf" for r in result["rows"])


def test_service_registration_and_api_restrictions(client, home, monkeypatch):
    endpoint = "/api/operator/services"
    profile = {
        "label": "测试接口",
        "version": "1",
        "url": "http://127.0.0.1:1234/parse",
        "result_path": "data.text",
    }
    for url in [
        "http://outer.test",
        "file:///etc/x",
        "https://x.test?a=b",
        "http://user:pass@localhost/a",
        "http://127.0.0.1:99999/",
        "https://localhost/#token",
        "https://example.test/sk-1234567890123456",
    ]:
        assert client.post(endpoint, json=dict(profile, url=url)).status_code == 400
    for field in ["argv", "key_env", "kind", "password", "key_header", "allow_insecure_lan"]:
        error = client.post(endpoint, json={**profile, field: "never-echo-credentials"})
        assert error.status_code == 422 and "never-echo-credentials" not in error.text
    assert not (home / "private/docbench-services.json").exists()
    e = client.post(endpoint, json=dict(profile, auth="bearer")).raise_for_status().json()
    assert e["id"].startswith("svc-") and not e["credential_ready"]
    assert e["key_env"] == "DOCBENCH_KEY_" + e["id"][4:].upper()
    assert client.post(endpoint, json=profile).status_code == 400
    assert config.configure(e["id"])["result_path"] == "data.text"
    secret = "personal-credential-test"
    monkeypatch.setenv(e["key_env"], secret)
    assert secret not in client.get("/api/init").text
    assert secret not in (home / "private/docbench-services.json").read_text()
    key = "private-test-bearer-key-" + "1" * 32
    bearer = {"Authorization": "Bearer " + key}
    assert client.get("/api/init", headers=bearer).status_code == 401
    monkeypatch.setenv("DOCBENCH_API_TOKEN", key)
    info = client.get("/api/init", headers=bearer).raise_for_status().json()
    assert not info["operator"] and not any(x["external"] for x in info["engines"])
    assert client.post(endpoint, headers=bearer, json=profile).status_code == 403
    q = body(client, e["id"], "pdfium")
    assert client.post("/api/batches", headers=bearer, json={**q, "allow": True}).status_code == 400
    monkeypatch.setenv("DOCBENCH_SHARED_ENGINES", e["id"])
    assert client.post("/api/batches", headers=bearer, json=q).status_code == 400
    assert (
        client.post(
            "/api/select", headers={**bearer, "Origin": "http://other.test"}, json={"pack": "starter"}
        ).status_code
        == 403
    )


def test_team_mode_requires_auth_for_every_resource(client, monkeypatch):
    origin = "https://team.example.test"
    key = "abcdef1234567890" * 3
    monkeypatch.setenv("DOCBENCH_SHARED_ORIGIN", origin)
    with TestClient(app, base_url=origin) as team:
        assert team.get("/").status_code == 403
        monkeypatch.setenv("DOCBENCH_API_TOKEN", key)
        assert client.get("/").status_code == 403
        for path in ["/", "/api/init", "/api/file/starter/s00000-native", "/app.js", "/api/openapi.json"]:
            assert team.get(path).status_code == 401
        assert (
            team.post("/api/select", json={"pack": "starter"}, headers={"x-docbench": token}).status_code
            == 401
        )
        basic = {"Authorization": "Basic " + base64.b64encode(("docbench:" + key).encode()).decode()}
        assert team.get("/", headers=basic).status_code == 200
        assert team.post("/api/select", json={"pack": "starter"}, headers=basic).status_code == 403
        assert (
            team.post(
                "/api/select",
                json={"pack": "starter"},
                headers={**basic, "x-docbench": token, "Origin": origin},
            ).status_code
            == 200
        )
        team.headers["Authorization"] = "Bearer " + key
        assert not team.get("/api/init").json()["operator"]
        assert "/api/batches" in team.get("/api/openapi.json").json()["paths"]
        q = body(team, "mupdf", "pypdf")
        bid = team.post("/api/batches", json=q).raise_for_status().json()["batch"]
        assert all(r["status"] == "completed" for r in wait(team, bid)["runs"])


def test_local_api_key_separate_from_team_and_ui(client, home, monkeypatch):
    import os

    from lab.access import create_key
    from lab.core import Invalid

    path = create_key()
    secret = path.read_text().strip()
    assert path == home / "private/docbench-api.key" and len(secret) >= 32
    with pytest.raises(Invalid):
        create_key()
    auth = {"Authorization": "Bearer " + secret}
    result = client.get("/api/init", headers=auth)
    assert result.json()["api_enabled"] and secret not in result.text
    schema = client.get("/api/openapi.json", headers=auth).json()
    assert schema["security"] == [{"DocBench": []}]
    assert not any("/operator/" in path for path in schema["paths"])
    assert "/api/uploads" in schema["paths"]
    if os.name != "nt":
        assert path.stat().st_mode & 0o077 == 0
        path.chmod(0o644)
        assert client.get("/api/init", headers=auth).status_code == 401
        path.chmod(0o600)
    path.write_bytes(b"\xff")
    assert client.get("/api/init", headers=auth).status_code == 401
    assert not client.get("/api/init").json()["api_enabled"]
    path.write_text(secret)
    monkeypatch.setenv("DOCBENCH_SHARED_ORIGIN", "https://team.example.test")
    assert client.get("/api/init", headers={**auth, "Host": "team.example.test"}).status_code == 403


def test_case_notes_are_local_only(client, home, monkeypatch):
    path = home / "private" / "cases.json"
    assert client.get("/api/cases").json() == []
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(dump([dict(note="only here")]))
    assert client.get("/api/cases").json() == [dict(note="only here")]
    monkeypatch.setenv("DOCBENCH_API_TOKEN", "a" * 40)
    assert client.get("/api/cases", headers={"Authorization": "Bearer " + "a" * 40}).json() == []
