"""Replay the single PaddleOCR-VL-1.8 cohort including interrupted form runs."""

from collections import defaultdict

from lab.adapters import vision_page
from lab.core import RUNS, read, require, sha
from lab.formats import canonical
from lab.forms import grade
from lab.service import replay

from .blind_crops import ROOT
from .forms_reference import build


def paddle():
    synthetic = "20261218T074917-72565805b4"
    public = "20261218T074917-d1fad24f3d"
    require(replay(synthetic) == 10, "synthetic replay")
    rates = read(RUNS / synthetic / "report.json")["summary"]["rates"]
    items = build()["pages"]
    pages = defaultdict(list)
    results = []
    for item in items:
        uid, n = item["uid"], item["num"]
        if uid in ("labor08", "health12", "health86") and n == 1:
            (path,) = (RUNS / public / "items" / uid).glob("*/raw-0001.bin")
        else:
            path = ROOT / f"p-{uid}-{n}.json"
        raw = path.read_bytes()
        end = read(path)["choices"][0]["finish_reason"]
        text = vision_page(raw)[0] if end == "stop" else ""
        page = canonical([text], "markdown")["pages"][0]
        require(n == len(pages[uid]) + 1, "page order")
        pages[uid].append(page)
        results.append(
            dict(
                uid=uid,
                page=item["page"],
                finish=end,
                sha=sha(raw),
                tables=len(page["tables"]),
                chars=len(text),
            )
        )
    for item, row in zip(items, results, strict=True):
        row["result"] = grade(item, pages[row["uid"]])["auto"] if row["finish"] == "stop" else "截断失败"
    return dict(
        synthetic=synthetic,
        rates={k: rates[k] for k in ("content", "strict", "numbers", "cell", "full")},
        forms=results,
    )
