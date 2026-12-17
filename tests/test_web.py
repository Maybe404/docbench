import time

from fastapi.testclient import TestClient

from lab.core import sha
from lab.service import replay
from lab.web import app, token


def test_web_safety(home):
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    assert c.get("/", headers={"host": "untrusted.test"}).status_code == 403
    assert c.post("/api/select", json={"pack": "starter"}).status_code == 403
    assert (
        c.post(
            "/api/select",
            json={"pack": "starter"},
            headers={"origin": "https://other.site", "x-docbench": token},
        ).status_code
        == 403
    )
    assert "no-store" in c.get("/").headers["cache-control"]
    assert c.get("/api/file/starter/not-here").status_code == 400
    assert c.get("/api/preview/starter/s00000-native/99").status_code == 400
    assert c.get("/api/runs/..%5C..").status_code == 400


def test_web_scenarios(home):
    c = TestClient(app, base_url="http://localhost:8787", headers={"x-docbench": token})
    info = c.get("/api/init").json()
    assert info["packs"][0]["pack"] == "starter"
    engine = next(x for x in info["engines"] if x["id"] == "mupdf")
    r = c.post("/api/select", json={"pack": "starter", "limit": 1})
    assert r.status_code == 200
    request = dict(
        pack="starter",
        engine="mupdf",
        params=engine["params"],
        revision=engine["revision"],
        timeout=5,
        limit=1,
        expected_selection=r.json()["selection"],
    )
    assert c.post("/api/runs", json={**request, "extra": "unsafe"}).status_code == 422
    assert c.post("/api/runs", json={**request, "revision": "old"}).status_code == 400
    run = c.post("/api/runs", json=request).json()["run"]
    path = "/api/runs/" + run
    for _ in range(150):
        st = c.get(path).json()
        if st["status"] == "completed":
            break
        time.sleep(0.04)
    assert st["status"] == "completed"
    assert c.get(path + "/report").json()["summary"]["files"] == 1
    assert c.get(path + "/export/results.csv").content.startswith(b"\xef\xbb\xbf")
    uid = c.get(path + "/items").json()["rows"][0]["id"]
    assert uid == r.json()["sample"][0]["id"]
    info = c.get(path + "/sample/" + uid).json()
    assert (
        info["truth"]["id"] == uid
        and sha(c.get(path + "/raw/" + uid + "/1").content) == info["record"]["raw"][0]["sha256"]
    )
    assert c.get(path + "/diff/" + uid + "?mode=literal").status_code == 200
    assert replay(run) == 1
    assert c.post(path + "/replay", json={}).json() == {"files": 1}
    assert (
        c.post("/api/runs", json={**request, "params": '{"sort":true,"sort":false}'}).status_code == 400
    )
    for renderer in ("pdfium", "mupdf"):
        a = c.get(f"/api/preview/starter/{uid}/1?renderer={renderer}")
        assert (
            a.content.startswith(b"\x89PNG")
            and a.headers["x-page"] == "1"
            and a.headers["x-input-sha256"] == info["sample"]["sha256"]
        )
    src = c.get("/api/file/starter/" + uid)
    assert "attachment" in src.headers["content-disposition"]
    assert sha(src.content) == info["sample"]["sha256"]
    file = {"file": ("clip.pdf", src.content, "application/pdf")}
    up = c.post("/api/upload", files=file)
    assert up.status_code == 200 and up.json()["pack"].startswith("user-")
    assert c.post("/api/upload", files={**file, "answer": ("gt.txt", b"GT")}).status_code == 400
    assert (
        c.post(
            "/api/upload",
            files={
                **file,
                "answer": ("gt.json", c.get("/api/file/starter/" + uid + "?truth=true").content),
            },
            data={"reviewed": "true"},
        ).status_code
        == 200
    )
