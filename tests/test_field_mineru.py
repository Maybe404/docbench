"""The service response stays intact. No sample identifiers or answers drive table selection."""

from copy import deepcopy
from zipfile import ZipFile

import pytest

from lab.core import Invalid, dump, hashfile, read, save, sha
from tools.field_mineru import PARAMS, document, original_tables


def block(x, value):
    def part(kind, **span):
        return dict(type=kind, lines=[dict(spans=[span])])

    return dict(
        type="table",
        bbox=[x, 10, x + 40, 60],
        blocks=[
            part("table_caption", type="text", content="续页"),
            part("table_body", type="table", html=f"<table><tr><td>{value}</td></tr></table>"),
            part("table_footnote", type="text", content="单位元"),
        ],
    )


def test_original_table_binding_uses_page_and_box_not_list_order():
    entries = [
        dict(type="table", bbox=[500, 100, 900, 600], table_body="merged", table_caption=["汇总"]),
        dict(type="table", bbox=[0, 100, 400, 600], table_body=""),
    ]
    layout = dict(pdf_info=[dict(page_size=[100, 100], preproc_blocks=[block(0, "甲"), block(50, "乙")])])
    before = deepcopy(entries)
    bodies = original_tables(layout, [entries])[0]
    assert "乙" in bodies[0]["table_body"] and "甲" in bodies[1]["table_body"]
    assert bodies[0]["table_caption"] == ["汇总"]
    complete = original_tables(layout, [entries], captions=True)[0]
    assert complete[0]["table_caption"] == ["续页"] and complete[1]["table_footnote"] == ["单位元"]
    assert entries == before
    with pytest.raises(Invalid, match="未匹配"):
        original_tables(layout, [entries[:1]])
    layout["pdf_info"][0]["preproc_blocks"].append(block(50, "丙"))
    with pytest.raises(Invalid, match="歧义"):
        original_tables(layout, [entries])


def fixture(folder, count):
    md = b"full \x1f original"
    row = dict(id="sample", pack="samplepack", sha256="a" * 64, truth_sha256="b" * 64, pages=count)
    path = folder / "sample.zip"
    pages = [
        dict(page_idx=i, page_size=[100, 100], preproc_blocks=[block(0, str(i))]) for i in range(count)
    ]
    entries = [
        dict(page_idx=i, type="table", bbox=[0, 100, 400, 600], table_body="merged" if i == 0 else "")
        for i in range(count)
    ]
    with ZipFile(path, "w") as z:
        z.writestr("full.md", md)
        z.writestr("layout.json", dump(dict(pdf_info=pages, _version_name="v1")))
        z.writestr("doc_content_list.json", dump(entries))
    receipt = dict(
        state="verified",
        pack=row["pack"],
        id=row["id"],
        input_sha256=row["sha256"],
        pages=count,
        params=PARAMS,
        batch_id="batch",
        seconds=2.5,
        size=path.stat().st_size,
        zip_sha256=hashfile(path),
        markdown_sha256=sha(md),
        version="v1",
        blocks=[1] * count,
    )
    save(folder / "sample.json", receipt)
    return row


def test_single_page_uses_actual_markdown_and_rejects_wrong_receipt(tmp_path):
    row = fixture(tmp_path, 1)
    result = document(tmp_path, row)
    assert result["pages"][0]["markdown"] == "full \x1f original"
    assert result["document_seconds"] == 2.5
    path = tmp_path / "sample.json"
    meta = read(path)
    with pytest.raises(Invalid, match="回执"):
        document(tmp_path, dict(row, sha256="c" * 64))
    save(path, dict(meta, params=dict(PARAMS, model_version="pipeline")))
    with pytest.raises(Invalid, match="回执"):
        document(tmp_path, row)
    save(path, meta)
    (tmp_path / "sample.zip").write_bytes(b"unexpected")
    with pytest.raises(Invalid):
        document(tmp_path, row)


def test_original_pages_are_separate_from_default_delivery(tmp_path):
    row = fixture(tmp_path, 2)
    default = document(tmp_path, row)
    assert [p["markdown"] for p in default["pages"]] == ["merged", ""]
    assert default["pages"][1]["warnings"]
    body = document(tmp_path, row, original_pages=True)
    full = document(tmp_path, row, captions=True)
    assert "续页" not in body["pages"][1]["markdown"]
    assert "续页\n<table><tr><td>1</td></tr></table>\n单位元" == full["pages"][1]["markdown"]
    assert body["zip_sha256"] == full["zip_sha256"] == default["zip_sha256"]
    assert default == document(tmp_path, row)
