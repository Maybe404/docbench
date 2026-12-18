import io
import json
from zipfile import ZipFile

import httpx
import pytest

from lab import adapters, config, core, jobs, providers


def fake(monkeypatch, handler):
    client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handler), **kw)
    )


@pytest.mark.parametrize("model", ["vlm", "pipeline"])
@pytest.mark.parametrize("ocr", [True, False])
def test_cloud(home, monkeypatch, model, ocr):
    monkeypatch.setenv("MINERU_API_TOKEN", "only-for-api")
    e = config.configure("mineru_cloud_" + model + ("_ocr" if ocr else ""))
    content = b"example"
    digest = core.sha(content)
    zipfile = io.BytesIO()
    with ZipFile(zipfile, "w") as z:
        z.writestr("dir/full.md", "标题\n\n<table><tr><td colspan='2'>合计</td></tr></table>")
    seen = []

    def handle(r):
        seen.append(r.method)
        if r.url.host != "mineru.net":
            assert "authorization" not in r.headers
            if r.method == "PUT":
                assert "content-type" not in r.headers and r.content == content
                return httpx.Response(200)
            return httpx.Response(200, content=zipfile.getvalue())
        assert r.headers["Authorization"] == "Bearer only-for-api"
        if r.method == "POST":
            body = json.loads(r.content)
            assert body["model_version"] == model and body["enable_table"] and body["enable_formula"]
            assert body["files"] == [dict(data_id=digest, name="input.pdf", is_ocr=ocr)]
            return httpx.Response(
                200,
                json=dict(
                    code=0,
                    data=dict(
                        batch_id="batch",
                        file_urls=["https://mineru.oss-cn-shanghai.aliyuncs.com/input?signature=private"],
                    ),
                ),
            )
        assert r.url.path == "/api/v4/extract-results/batch/batch"
        item = dict(
            data_id=digest,
            file_name="input.pdf",
            state="running" if len(seen) == 3 else "done",
            full_zip_url="https://cdn-mineru.openxlab.org.cn/output?signature=private",
        )
        return httpx.Response(200, json=dict(code=0, data=dict(batch_id="batch", extract_result=[item])))

    fake(monkeypatch, handle)
    monkeypatch.setattr(providers.time, "sleep", lambda _: None)
    raw = []
    out = adapters.parse(content, "pdf", 2, e, raw.append, "id", "pack")
    assert not out["paginated"] and out["pages"][0]["tables"][0][0]["cs"] == 2
    assert b"signature" not in raw[0] and b"only-for-api" not in raw[0]
    assert adapters.reconstruct(raw, e, dict(id="id", sha256=digest, pages=2), content) == out
    assert seen == ["POST", "PUT", "GET", "GET", "GET"]
    with pytest.raises(core.Invalid):
        providers.prediction(raw[0], e, 2, "another")


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/x",
        "http://cdn-mineru.openxlab.org.cn/z",
        "https://user@mineru.oss-cn-shanghai.aliyuncs.com/z",
        "https://127.0.0.1",
    ],
)
def test_storage(url):
    with pytest.raises(core.Invalid):
        providers.storage_url(url)


def test_private(home, monkeypatch):
    monkeypatch.delenv("MINERU_API_TOKEN", raising=False)
    path = home / "private" / "mineru.token"
    path.parent.mkdir(exist_ok=True)
    path.write_text("hidden-test-credential")
    path.chmod(0o600)
    e = config.configure("mineru_cloud_vlm")
    assert config.credential(e) == "hidden-test-credential"
    assert "hidden-test-credential" not in str(config.options())
    with pytest.raises(core.Invalid):
        jobs.gate(e, False)
    with pytest.raises(core.Invalid):
        config.credential(dict(e, url="https://elsewhere.example"))
    with pytest.raises(core.Invalid):
        config.configure(e["id"], dict(e["params"], is_ocr=True))
    with pytest.raises(core.Invalid):
        config.configure("scantext_auto", dict(mode="auto", file_url="https://example.com"))


def test_scantext(home, monkeypatch):
    monkeypatch.setenv("SCANTEXT_API_KEY", "scan-test-key")
    e = config.configure("scantext_auto")
    table = dict(
        rows=1,
        cols=2,
        cells=[dict(row=0, col=0, colspan=2, text="合计"), dict(row=0, col=1, merged=True, text="")],
    )
    page = dict(
        route="ocr",
        page_num=1,
        degraded_from="vl",
        blocks=[
            dict(order=1, type="table", text="合计", table=table),
            dict(order=0, type="title", text="报告"),
        ],
    )

    def handle(r):
        assert r.headers["authorization"] == "Bearer scan-test-key"
        assert b'name="file"' in r.content and b'name="mode"' in r.content
        return httpx.Response(200, json=dict(file=dict(pages=1), pages=[page]))

    fake(monkeypatch, handle)
    raw = []
    out = adapters.parse(b"doc", "pdf", 1, e, raw.append, "id", "pack")
    p = out["pages"][0]
    assert p["text"] == "报告\n合计" and p["route"] == "ocr" and p["warnings"]
    assert p["tables"] == [[dict(r=1, c=1, cs=2, rs=1, text="合计")]]
    assert adapters.reconstruct(raw, e, dict(id="id", pages=1, sha256="abc"), b"doc") == out
    with pytest.raises(core.Invalid):
        providers.prediction(raw[0], e, 2, "abc")
    vl = config.configure("scantext_vl")
    payload = core.dump(
        dict(
            file=dict(pages=1),
            mode="vl_native",
            raw=dict(result=dict(layoutParsingResults=[dict(markdown=dict(text="报告"))])),
        )
    )
    assert providers.prediction(payload, vl, 1, "abc")["pages"][0]["text"] == "报告"


def test_page_evidence_keeps_blank_and_table():
    layout = {"pdf_info": [{"page_idx": i, "para_blocks": []} for i in range(3)]}
    data = [
        dict(type="text", page_idx=0, text="甲"),
        dict(type="table", page_idx=2, table_body="<table><tr><td colspan='2'>金额</td></tr></table>"),
    ]
    buf = io.BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr("layout.json", json.dumps(layout))
        z.writestr("doc_content_list.json", json.dumps(data))
    with ZipFile(buf) as z:
        obj = providers.zip_evidence(z, 3, 8192)
    e = {"kind": "mineru_cloud"}
    obj.update(input_sha256="sample", markdown="不应覆盖分页结果")
    pred = providers.prediction(core.dump(obj), e, 3, "sample")
    assert pred["paginated"] and [p["text"] for p in pred["pages"]] == ["甲", "", "金额"]
    assert pred["pages"][2]["tables"][0][0]["cs"] == 2
    with pytest.raises(core.Invalid):
        providers.page_evidence(layout, [dict(data[0], page_idx=-1)], 3)
    layout["pdf_info"][1]["para_blocks"] = [{"type": "text"}]
    with pytest.raises(core.Invalid):
        providers.page_evidence(layout, data, 3)
    layout["pdf_info"][1]["page_idx"] = 0
    with pytest.raises(core.Invalid):
        providers.page_evidence(layout, data, 3)


def test_unresolved_table_does_not_duplicate_or_fill_body():
    pred = providers.page_prediction([[{"type": "table", "page_idx": 0, "table_body": ""}]], 1)
    assert pred["pages"][0]["warnings"] and not pred["pages"][0]["tables"]
