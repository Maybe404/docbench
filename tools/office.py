"""Office fixture source. Rebuilding needs Writer, WeasyPrint, Poppler and CJK fonts.
The frozen PDF bytes remain authoritative because exporters embed build-specific metadata.
"""

import argparse
import re
import subprocess
import tempfile
from decimal import Decimal
from html import escape
from pathlib import Path

import pymupdf as mu
import pypdfium2 as pdfium
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
from weasyprint import HTML

from lab.core import DATA, build, require, sha
from lab.score import compact

TITLES = [
    "应付账款差异说明",
    "计量设备复校记录",
    "进出口货物交接单",
    "资料验收补充约定",
    "月度用电核对单",
    "施工现场巡检记录",
    "Office supplies reconciliation",
    "Final quality verification",
]


def source(i, j, total):
    k = i % len(TITLES)
    identifier = f"F0{i:04d}-I1l-O0-{j:02d}"
    day = f"202{(i + j) % 6}-0{1 + i % 9}-{(i * 7 + j) % 28 + 1:02d}"
    a = Decimal((i + 41) * 124387 + j * 4777) / 100
    b = Decimal((i + 1) * 791 + j * 531) / 100
    loc = ["金华", "嘉兴", "宁波", "台州", "衢州", "丽水", "湖州"][i % 7]
    if k >= 6:
        lines = [
            TITLES[k],
            f"Original reference {identifier} / office {i * 17 + 300:04d}",
            f"Recorded on {day} at 07:05:30 UTC.",
            "Please keep identifiers, decimal places and leading zeros intact.",
            "1. Notes from the first inspection",
            f"The original sheet lists {a:,.2f} units for batch X-0{j:02d}B.",
            f"The signed adjustment of -{b:,.2f} applies to this batch only.",
            f"After adjustment the final amount is {a - b:,.2f}.",
            "The fields for O and 0 differ. The suffix for I1l is case sensitive.",
            "2. Notification and sign-off",
            "Office efficiency was unaffected by the different allocation.",
            "The official confirmation must be filed within five working days.",
            f"Printed copy {j:02d} of {total:02d} / Do not distribute",
        ]
    else:
        extra = [
            [
                f"原入账金额为人民币 {a:,.2f} 元。",
                f"其中退回 {-b:,.2f} 元，由往来单位单独冲销。",
                f"本期确认数为 {a - b:,.2f} 元；留存两位小数。",
            ],
            [
                f"机身号 JQ-0{i + 7:03d}，上次读数 {a:,.2f} mm。",
                f"零位调整量为 -{b:,.2f} mm，复核时温度 21.5 ℃。",
                f"本次抄表 {a - b:,.2f} mm，最大允许偏差 ±0.05 mm。",
            ],
            [
                f"装运批号 YD-{i * 10 + j:06d}，箱号 O0-I1l-89。",
                f"毛重 {a:,.2f} kg，外包装重 {b:,.2f} kg。",
                f"实际净重 {a - b:,.2f} kg，发往 {loc} 仓。",
            ],
            [
                f"第 {i + 2} 条，本次交付包含附件 01、02、10。",
                f"甲方按约支付 {a:,.2f} 元，留存质保金 {b:,.2f} 元。",
                f"扣除留存后应付 {a - b:,.2f} 元，税率按 6.00% 核算。",
            ],
            [
                f"上期示数 {b:,.2f} kWh，本期示数 {a:,.2f} kWh。",
                f"用电量 {a - b:,.2f} kWh，倍率 1.00。",
                f"表号 00{i:04d}，低谷计量时间为 22:00 至次日 08:00。",
            ],
            [
                f"区段 {i + 2:02d}，标高 -1.25 m，现场湿度 72.0%。",
                f"实测纵向间距 {a:,.2f} mm，参考值 {a - b:,.2f} mm。",
                f"偏差量 +{b:,.2f} mm。签章栏未填写，待复核。",
            ],
        ][k]
        lines = [
            TITLES[k],
            f"归档编号 {identifier}    日期 {day}",
            f"责任单位　{loc}业务中心第 {1 + i % 5} 分部",
            "一、原始记录",
            *extra,
            "二、核对事项",
            "保留小数末尾的零、负号及单位，不得按显示精度四舍五入。",
            "编号含大写字母 O、数字 0、大写字母 I、小写字母 l。",
            "以交接时双方确认的有效版本为准。空白项应查原始记录。",
            f"校验码 01-{i * 503 + 87 * j:06d}　下次核对时间 17:30",
            f"第 {j} 页 / 共 {total} 页　内部核对稿",
        ]
    return lines


def font(i):
    return "Noto " + ("Serif" if (i // 8) % 2 else "Sans") + " CJK SC"


def render_docx(path, pages, face):
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin, section.right_margin = Mm(20), Mm(20)
    section.top_margin, section.bottom_margin = Mm(20), Mm(20)
    for page, lines in enumerate(pages):
        for row, line in enumerate(lines):
            p = doc.add_paragraph()
            p.paragraph_format.page_break_before = bool(page and not row)
            p.paragraph_format.line_spacing = Pt(28)
            p.paragraph_format.space_after = Pt(8)
            r = p.add_run(line)
            r.font.name = face
            r._element.rPr.rFonts.set(qn("w:eastAsia"), face)
            r.font.size = Pt(18 if not row else 11)
    doc.save(str(path))


def render_html(pages, face):
    doc = (
        '<style>@page{size:A4;margin:20mm}body{margin:0;font:11pt "'
        + face
        + '"}section{break-before:page}p{white-space:pre;margin:0 0 8pt;line-height:28pt}p:first-child{font-size:18pt}</style>'
    )
    for lines in pages:
        doc += "<section>" + "".join("<p>" + escape(line) + "</p>" for line in lines) + "</section>"
    return HTML(string=doc).write_pdf()


def corrupt(data):
    """Change only numeric destinations of ToUnicode bfchar entries. Preserve glyph ids."""
    hits = 0

    def sub(m):
        nonlocal hits
        hits += 1
        return m[1] + b"<003" + (b"7" if m[2] == b"1" else b"1") + b">"

    with mu.open(stream=data, filetype="pdf") as d:
        refs = {t[0] for p in d for t in p.get_fonts()}
        cmaps = {
            int(muval.split()[0])
            for obj in refs
            for typ, muval in [d.xref_get_key(obj, "ToUnicode")]
            if typ == "xref"
        }
        for obj in cmaps:
            old = d.xref_stream(obj)
            new = re.sub(rb"(?m)^(\s*<[\da-fA-F]+>\s*)<003([17])>(?=\s*$)", sub, old)
            if new != old:
                d.update_stream(obj, new)
        require(hits > 0, "找不到可替换的 ToUnicode 映射")
        return d.tobytes(no_new_id=True)


def raster_hashes(b):
    doc = pdfium.PdfDocument(b)
    try:
        ret = []
        for p in doc:
            bitmap = p.render(scale=1.6)
            ret.append(sha(bitmap.to_pil().tobytes()))
            bitmap.close()
            p.close()
        return ret
    finally:
        doc.close()


def verify(pages, base, damaged):
    # No parser output is used to produce ground truth. Stop on any difference.
    require(raster_hashes(base) == raster_hashes(damaged), "独立渲染结果发生变化")
    poppler = subprocess.check_output(["pdftotext", "-raw", "-", "-"], input=base).decode().split("\f")
    require(len(poppler) == len(pages) + 1 and not poppler[-1].strip(), "Poppler 页数异常")
    with mu.open(stream=base, filetype="pdf") as a, mu.open(stream=damaged, filetype="pdf") as b:
        require(len(a) == len(b) == len(pages), "Office 分页异常")
        for i, lines in enumerate(pages):
            x, y = a[i], b[i]
            t = compact("".join(lines))
            require(
                x.get_text().splitlines() == lines and compact(poppler[i]) == t,
                "源文与导出的字符、空白或行数不同",
            )
            require(compact(y.get_text()) != t, "错误映射未生效")
            require(x.get_pixmap().samples == y.get_pixmap().samples, "PDF 显示发生变化")
            require(
                all(char[1] != 0 for span in x.get_texttrace() for char in span["chars"]),
                "PDF 存在缺失字形",
            )
            require(
                all(x.rect.contains(mu.Rect(block[:4])) for block in x.get_text("blocks")), "存在越界文字"
            )


def generate(root, n):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        cases = []
        for i in range(n):
            total = [1, 1, 2, 3][(i + i // 8) % 4]
            pages = [source(i, j + 1, total) for j in range(total)]
            path = folder / f"case-{i:03}.docx"
            render_docx(path, pages, font(i))
            cases.append((i, path, pages))
        subprocess.run(
            [
                "soffice",
                "-env:UserInstallation=" + (folder / "profile").as_uri(),
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                tmp,
                *map(str, sorted(folder.glob("*.docx"))),
            ],
            check=True,
            timeout=240,
            stdout=subprocess.DEVNULL,
        )
        with build(
            "office",
            "办公导出 · 字符映射",
            dict(
                coverage="同一文字源经 Writer 和 WeasyPrint 导出。每份有一版只更改字符映射，双引擎验证画面一致。分组内四件不可当作独立样本。"
            ),
            root,
        ) as builder:
            for i, path, pages in cases:
                group = f"office-{i:03}"
                truth = dict(
                    scope="full",
                    pages=[dict(number=j, text="\n".join(lines)) for j, lines in enumerate(pages, 1)],
                )
                for producer, data in [
                    ("writer", path.with_suffix(".pdf").read_bytes()),
                    ("weasyprint", render_html(pages, font(i))),
                ]:
                    damaged = corrupt(data)
                    verify(pages, data, damaged)
                    for track, b in [("native", data), ("mapping", damaged)]:
                        tags = [
                            producer,
                            "text-only",
                            "english" if i % 8 >= 6 else "chinese",
                            "serif" if "Serif" in font(i) else "sans",
                        ]
                        if len(pages) > 1:
                            tags.append("multipage")
                        if track == "mapping":
                            tags.append("wrong-cmap")
                        builder.add(
                            f"{group}-{producer}-{track}",
                            b,
                            "pdf",
                            truth,
                            track=track,
                            tags=tags,
                            group=group,
                            source=f"{producer}/{i}",
                            n=len(pages),
                            split="stress",
                            base_sha256=sha(data),
                        )
                print(group, len(builder.rows), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=DATA)
    parser.add_argument("--count", type=int, default=32)
    a = parser.parse_args()
    generate(a.root, a.count)
