from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

import httpx
import pytest

from lab import wps
from lab.adapters import map_payload
from lab.config import configure
from lab.core import Invalid, dump, read, save, sha
from lab.jobs import create, execute
from lab.service import replay
from tools import wps as convert


def docx(xml, head=""):
    buf = BytesIO()
    with ZipFile(buf, "w") as file:
        file.writestr(
            "word/document.xml",
            head + f'<w:document xmlns:w="{wps.W[1:-1]}"><w:body>{xml}</w:body></w:document>',
        )
    return buf.getvalue()


def page(n, text=None):
    return dict(
        number=n,
        status=0,
        lines=[] if text is None else [{"text": text, "position": [5, 2, 35, 4]}],
        width=40,
        height=80,
        clockwise_rotation=0,
    )


def test_json_order_blanks_geometry():
    pred = wps.project(dump([page(1), page(0, "金额 10.50")]), "json", 2)
    assert [p["text"] for p in pred["pages"]] == ["金额 10.50", ""]
    assert not pred["pages"][0]["tables"]
    meta = pred["wps_coordinates"][0]
    p = SimpleNamespace(cropbox=1, mediabox=1, rotation=90, rect=SimpleNamespace(width=400, height=800))
    assert wps.pdf_box(meta, 0, p) == (50, 20, 350, 40)
    assert wps.pdf_box(dict(meta, clockwise_rotation=90), 0, p) is None
    assert wps.pdf_box(dict(meta, width=60), 0, p) is None
    assert wps.pdf_box(dict(meta, lines=[{"position": [1, 1, 99, 99]}]), 0, p) is None
    p.cropbox = 2
    assert wps.pdf_box(meta, 0, p) is None


@pytest.mark.parametrize(
    "pages",
    [
        [page(0)],
        [page(0), page(0)],
        [page(0), page(2)],
        [page(False), page(1)],
        [page(0), dict(page(1), status=1)],
    ],
)
def test_json_rejects_truncation_duplicate_or_failed(pages):
    with pytest.raises(Invalid):
        wps.project(dump(pages), "json", 2)


def test_docx_merged_blank_and_sections():
    xml = """<w:p><w:pPr><w:sectPr/></w:pPr><w:r><w:t>A</w:t></w:r></w:p>
      <w:sdt><w:sdtContent><w:tbl>
       <w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/><w:vMerge w:val="restart"/>
       <w:shd w:fill="BEBEBE" w:val="clear"/></w:tcPr><w:p><w:r><w:t>合计</w:t></w:r></w:p></w:tc>
       <w:tc><w:p/></w:tc></w:tr>
       <w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/><w:vMerge/></w:tcPr><w:p/></w:tc>
       <w:tc><w:p><w:r><w:t>-3</w:t></w:r></w:p></w:tc></w:tr>
      </w:tbl></w:sdtContent></w:sdt>
      <w:p><w:pPr><w:sectPr/></w:pPr><w:r><w:t>B</w:t></w:r></w:p>
      <w:p><w:r><w:br w:type="column"/><w:t>C</w:t></w:r></w:p>
      <w:sectPr><w:type w:val="continuous"/></w:sectPr>"""
    pred = wps.project(docx(xml), "docx", 2)
    assert pred["paginated"] and pred["section_count"] == 3
    a, b = pred["pages"]
    assert a["text"] == "A" and b["text"].endswith("B\n\nC")
    one, two, three = b["tables"][0]
    assert (one["rs"], one["cs"], one["background_class"]) == (2, 2, "灰底")
    assert two["text"] == "" and three["c"] == 3 and three["text"] == "-3"
    other = wps.project(docx(xml), "docx", 3)
    assert not other["paginated"] and other["pages"][0]["number"] is None
    assert other["pages"][0]["tables"] == b["tables"]
    with pytest.raises(Invalid):
        wps.project(docx(xml.replace('w:val="restart"', 'w:val="continue"')), "docx", 2)


def test_docx_rejects_dtd_and_nested():
    with pytest.raises(Invalid):
        wps.project(docx("<w:p/>", "<!DOCTYPE x>"), "docx", 1)
    with pytest.raises(Invalid):
        wps.project(docx("<w:tbl><w:tr><w:tc><w:tbl/></w:tc></w:tr></w:tbl>"), "docx", 1)


def test_envelope_replays_original(home):
    uid = "s00000-native"
    digest = read(home / "datasets/starter/truth" / (uid + ".json"))["input_sha256"]
    raw = dump([page(0, "123.45")])
    obj = wps.envelope(uid, digest, raw, "json", 1)
    dest = home / "predictions/wps_json/starter" / (uid + ".json")
    save(dest, obj)
    run = create("starter", "wps_json", ids=[uid])
    assert execute(run)["summary"]["status"] == {"ok": 1}
    dest.unlink()
    assert replay(run) == 1
    for change in (
        dict(pages=[]),
        dict(truth="x"),
        dict(input_sha256="wrong"),
        dict(id="other"),
        dict(raw_sha256="wrong"),
        dict(wps_format="docx"),
    ):
        with pytest.raises(Invalid):
            map_payload(dump(dict(obj, **change)), configure("wps_json"), 1, uid, digest)


@pytest.mark.parametrize("scenario", ["ok", "interrupted", "error", "ambiguous", "denied"])
def test_tasks_bound_to_input_and_no_duplicate_submit(tmp_path, scenario):
    data = b"%PDF-test"
    row = dict(pack="demo", id="example", input_sha256=sha(data), pages=1)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.host != "openapi.wps.cn":
            assert "Authorization" not in request.headers
            if request.url.host == "input.test":
                return httpx.Response(200, content=data)
            return httpx.Response(200, content=dump([page(0, "output")]))
        assert request.headers["Authorization"] == "Bearer private"
        if request.method == "POST":
            if scenario == "ambiguous":
                raise httpx.ReadTimeout("unknown submit status")
            if scenario == "denied":
                return httpx.Response(
                    403, json={"code": 403000002, "msg": "https://hidden.invalid/secret-path"}
                )
            return httpx.Response(200, json={"code": 0, "data": {"task_id": "test-id"}})
        params = dict(
            status=dict(error=4, interrupted=3).get(scenario, 1),
            progress=100,
            download_url="https://cdn.wps.cn/result?private=value",
        )
        return httpx.Response(200, json={"code": 0, "data": params})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        api = convert.WPS(client, {"WPS_ACCESS_TOKEN": "private"})
        link = "https://input.test/secret-path"
        if scenario == "ok":
            with pytest.raises(Invalid, match="超时"):
                api.collect(tmp_path, row, "json", link, timeout=0)
            result = api.collect(tmp_path, row, "json")
            assert result["state"] == "downloaded" and result["actual_fee"] is None
            assert api.collect(tmp_path, row, "json") == result
            obj = convert.export(tmp_path, row, "json", tmp_path / "predictions")
            assert obj["pages"][0]["text"] == "output"
        else:
            with pytest.raises((Invalid, httpx.ReadTimeout)):
                api.collect(tmp_path, row, "json", link)
            with pytest.raises(Invalid):
                api.collect(tmp_path, row, "json", link)
            assert "/result" not in calls
        assert calls.count("/v7/developer/weboffice/pdf/convert/to/json") == 1
        state = convert.paths(tmp_path, row, "json")[0].read_text()
        assert not any(s in state for s in ("secret-path", "?private", "Bearer"))


def test_only_preverified_files_and_trusted_downloads(tmp_path):
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"changed"))
    ) as client:
        api = convert.WPS(client, {})
        with pytest.raises(Invalid, match="哈希"):
            api.collect(tmp_path, dict(input_sha256="0" * 64, pages=1), "json", "https://origin.test/p")
    for url in ("http://127.0.0.1/test", "https://wps.cn.other.example/", "https://user@dl.wps.cn/x"):
        with pytest.raises(Invalid):
            convert._result_url(url)
    with pytest.raises(Invalid):
        convert.poll_state(dict(status=1, progress=100))


@pytest.mark.parametrize("code", ["403000002", "-123"])
def test_refused_has_no_prediction_or_signed_url(home, code):
    uid = "s00000-native"
    truth = read(home / "datasets/starter/truth" / (uid + ".json"))
    row = dict(pack="starter", id=uid, input_sha256=truth["input_sha256"], pages=1)
    meta, _ = convert.paths(home / "cache", row, "json")
    save(
        meta,
        dict(
            state="rejected",
            format="json",
            input_sha256=row["input_sha256"],
            pages=1,
            error=f"WPS HTTP 403 code={code} https://private.test/id",
        ),
    )
    with pytest.raises(Invalid):
        convert.export(home / "cache", row, "json", out=home / "predictions")
    marker = home / "predictions/wps_json/starter" / (uid + ".failed.json")
    assert "private.test" not in marker.read_text()
    assert read(marker)["code"] == code
    run = create("starter", "wps_json", ids=[uid])
    report = execute(run)
    r = read(home / "runs" / run / "rows.json")[0]
    assert report["summary"]["status"] == {"failed": 1}
    assert code in r["error"] and not r["rates"]["content"]
    assert replay(run) == 1


def test_non_object_http_rejection_keeps_only_status():
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(403, json=["private"]))
    ) as c:
        api = convert.WPS(c, {"WPS_ACCESS_TOKEN": "private"})
        with pytest.raises(convert.Rejected, match=r"^WPS HTTP 403 code=unknown\s*$"):
            api._api("POST", "/test")
