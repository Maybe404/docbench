"""Paired synthetic cases. The transcript is the typesetting input, never extracted from predictions."""

from __future__ import annotations

import argparse
import random
import re
import subprocess
from dataclasses import dataclass, field
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pymupdf as fitz
from fontTools.ttLib import TTFont as OpenType
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image, ImageFilter
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from lab.core import DATA, build, grid, require, sha
from lab.formats import cell, table_text
from tools.prepare import source

W, H = 600, 820
FONT = "SourceCN"
SCRIPT = "ScriptCN"


def fonts():
    tt = OpenType(source("fonts/NotoSansSC.ttf"), recalcTimestamp=False)
    instantiateVariableFont(tt, {"wght": 400}, inplace=True)
    out = BytesIO()
    tt.save(out, reorderTables=False)
    out.seek(0)
    pdfmetrics.registerFont(TTFont(FONT, out))
    pdfmetrics.registerFont(TTFont(SCRIPT, str(source("fonts/MaShanZheng-Regular.ttf"))))


@dataclass
class Page:
    parts: list = field(default_factory=list)
    tables: list = field(default_factory=list)
    glyphs: list = field(default_factory=list)
    rules: list = field(default_factory=list)

    def place(self, x, y, value, size=12, width=None, font=FONT):
        if not value:
            return
        face = pdfmetrics.getFont(font)
        missing = {c for c in value if not face.face.charToGlyph.get(ord(c))}
        require(not missing, f"字体缺字 {font} {missing}")
        width = width or W - x - 33
        size = min(size, size * width / face.stringWidth(value, size))
        require(size >= 7.0 and 20 <= x < W - 20 and 12 < y < H - 10, f"字形溢出 {value} {size}")
        right = x + face.stringWidth(value, size)
        require(right <= W - 20, "文字越过右边界")
        for px, py, ps, _, _, pr in self.glyphs:
            require(abs(y - py) >= max(size, ps) * 1.04 or px >= right or x >= pr, f"文字重叠 {value}")
        self.glyphs.append((x, y, size, font, value, right))

    def line(self, y, value, size=12, x=42, width=None):
        self.place(x, y, value, size, width)
        self.parts.append(value)

    def rule(self, x, y, u, v):
        self.rules.append((x, y, u, v))

    def table(self, top, cells, widths, row_height=32, lines="grid", brush=False):
        pos = grid(cells, True)
        nr = max(k[0] for k in pos)
        require(
            sum(widths) == 516
            and len(widths) == max(k[1] for k in pos)
            and top + nr * row_height < H - 24,
            "表格越界",
        )
        for t in cells:
            r, c, h, w = t["r"], t["c"], t["rs"], t["cs"]
            x = 42 + sum(widths[: c - 1])
            y = top + (r - 1) * row_height
            right = x + sum(widths[c - 1 : c - 1 + w])
            bottom = y + h * row_height
            if lines == "grid":
                self.rule(x, y, x, bottom)
                self.rule(x, y, right, y)
                if right == 558:
                    self.rule(right, y, right, bottom)
                if r + h - 1 == nr:
                    self.rule(x, bottom, right, bottom)
            if lines == "partial" and (r in (1, 3) or (r > 3 and r % 3 == 0)):
                self.rule(x, y, right, y)
            self.place(
                x + 4,
                (y + bottom) / 2 + 4,
                t["text"],
                13 if brush else 10.5,
                right - x - 8,
                SCRIPT if brush and r >= 3 else FONT,
            )
        self.tables.append(cells)
        self.parts.append(table_text(cells))

    def truth(self, num):
        return dict(number=num, text="\n".join(self.parts), tables=self.tables, blank=not self.parts)

    def paint(self, c, mode="all", order="normal", wrong=False):
        c.setLineWidth(0.6)
        c.setStrokeColorRGB(0.24, 0.32, 0.40)
        if mode != "top" and not wrong:
            for x, y, u, v in self.rules:
                c.line(x, H - y, u, H - v)
        draw = list(self.glyphs)
        if order == "reverse":
            draw.reverse()
        if order == "row":
            draw.sort(key=lambda i: (i[1], i[0]))
        for x, y, size, font, value, right in draw:
            if mode == "top" and y >= 151 or mode == "bottom" and y < 151:
                continue
            obj = c.beginText(x, H - y)
            obj.setFont(font, size)
            if wrong:
                obj.setTextRenderMode(3)
                value = value.translate(str.maketrans("0123456789", "1234567890"))
            elif size >= 16:
                obj.setFillColorRGB(0.06, 0.20, 0.35)
            else:
                obj.setFillColorRGB(0.09, 0.11, 0.13)
            obj.textOut(value)
            c.drawText(obj)


def pdf(pages, order="normal", mode="all"):
    b = BytesIO()
    c = canvas.Canvas(b, pagesize=(W, H), invariant=True, pageCompression=1)
    c.setTitle("Sample")
    for p in pages:
        p.paint(c, mode, order)
        c.showPage()
    c.save()
    return b.getvalue()


def render(d, i, dpi):
    pix = d[i].get_pixmap(dpi=dpi, alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def transform(im, kind, seed):
    if kind == "tilt":
        return im.rotate((-1) ** seed * 1.35, Image.Resampling.BICUBIC, fillcolor="white")
    if kind == "photo":
        # Inverse sampling. Displacement <2.5%, bounded within the page margins.
        w, h = im.size
        im = im.transform(
            im.size,
            Image.Transform.QUAD,
            (0.01 * w, -0.01 * h, -0.014 * w, h, 1.02 * w, 1.01 * h, w, 0.012 * h),
            Image.Resampling.BICUBIC,
            fillcolor="white",
        )
        from PIL import ImageChops

        shade = Image.linear_gradient("L").resize((w, h)).point(lambda p: 185 + int(p * 0.26))
        im = ImageChops.multiply(im, shade.convert("RGB"))
        return im.filter(ImageFilter.GaussianBlur(0.45))
    return im


def variant(pages, base, kind, seed):
    b = BytesIO()
    c = canvas.Canvas(b, pagesize=(W, H), invariant=True, pageCompression=1)
    c.setTitle("Sample")
    dpi = {"low": 86, "scan": 180, "photo": 132, "tilt": 128}.get(kind, 144)
    with fitz.open(stream=pdf(pages, mode="bottom") if kind == "mixed" else base, filetype="pdf") as doc:
        for i, p in enumerate(pages):
            if kind == "alternating" and i % 2 == 0:
                p.paint(c)
                c.showPage()
                continue
            im = transform(render(doc, i, dpi), kind, seed + i)
            if kind in ("low", "photo", "tilt"):
                f = BytesIO()
                im.convert("L").save(f, format="JPEG", quality=40 if kind == "low" else 60)
                f.seek(0)
                im = ImageReader(f)
            else:
                im = ImageReader(im)
            c.drawImage(im, 0, 0, W, H)
            if kind == "mixed":
                p.paint(c, "top")
            if kind == "wrong-ocr":
                p.paint(c, wrong=True)
            c.showPage()
    c.save()
    return b.getvalue()


def body(i):
    rng = random.Random(3209 + i)
    title, site, unit = [
        ("河流水质观测记录", "白石滩", "流域观测组"),
        ("馆藏修复交接说明", "文献室", "档案保护组"),
        ("机房能耗月报", "滨江站", "运维中心"),
        ("材料验收意见", "二号库", "质量管理部"),
        ("林地样方复查记录", "青松岭", "生态组"),
        ("临时交通组织说明", "和平路", "交通协调组"),
        ("设备维护工单", "北区泵站", "检修组"),
        ("项目经费决算说明", "南湖园区", "审计组"),
    ][i % 8]
    date = f"202{2 + i % 5}-{1 + i % 12:02d}-{1 + i % 27:02d}"
    num = rng.randrange(50, 9000)
    a = Decimal(rng.randrange(10000, 30000000)) / 100
    code = f"{i * 1327 % 1000000:08d}"
    return (
        title,
        site,
        unit,
        date,
        code,
        [
            f"本次工作由{unit}组织，于{date}完成现场复查。地点为{site}。",
            f"按编号 {code} 逐项核验。未填写的栏目保持空白，不得用零代替。",
            f"清点总数为 {num:,}，其中 {num // 2:,} 项已归档，其余 {num - num // 2:,} 项待移交。",
            f"修订前预算为人民币 {a:,.2f} 元，本期调减 -{a / 10:,.2f} 元。",
            "第二次抽查采用独立记录，结果须与纸质原件交叉核对。",
            "需要复核的事项以签收单为准。任何口头变更均须补充书面说明。",
            f"读数为 {num / 1000:.3f}，偏差限 ±0.05%，环境温度 {18 + i % 10}.6 ℃。",
            f"对照样本 ID: SC-{i:04d}-O0I1，批次前缀为 000{num}，保留前导零。",
            "原件附有两份补充材料。空白签字栏应由现场负责人补签。",
            f"验收状态：待确认；复核进度 {i % 81 + 10}.5%。请逐行检查金额及单位。",
            "注意区分中文全角标点、半角符号以及相近字形，如“未”和“末”。",
            "后续记录按发生顺序排列，前一页末尾的续记与下一页首段相连。",
        ],
    )


def narrative(i, style, num=1):
    title, site, unit, date, code, lines = body(i)
    p = Page()
    if style == "english":
        p.line(69, "Review of archived records", 21)
        p.line(112, f"Batch {code}   /   {date}   /   page {num}", 12)
        for j, v in enumerate(
            [
                "The first three rows were checked twice. Empty cells mean unknown, not zero.",
                f"Version 1.{i % 13} was compared with record {code}. Keep the leading zeros.",
                f"Net change: -{i * 809.45 + 720.5:,.2f} CNY; variance: +0.75%.",
                "The office received two letters, one in May and another in August.",
                "Case-sensitive strings: Il1, O0, nN, rn, m, S5 and B8.",
                "A re-entry at 14:05:09 is valid only if the previous reading is retained.",
                "Line breaks, tabs and spaces have different effects on exact matching.",
                "For audit purposes, retain the original order of the appendices.",
                f"Ticket: T-{i:06d}/{num:02d}. Total items: {i * 8 + 23}.",
                "End of record.",
            ]
        ):
            p.line(181 + j * 42, v, 11.5)
    elif style == "columns":
        p.line(71, title + "  双栏校对稿", 20)
        p.line(116, f"档号 {code}    {date}    先左栏，后右栏", 12)
        for col in range(2):
            xx = 42 + col * 270
            p.line(184, ["一、抽样情况", "二、核对结果"][col], 15, xx)
            y = 221
            for line in lines[col * 6 : col * 6 + 6]:
                for part in re.findall(".{1,20}", line):
                    p.line(y, part, 10.7, xx, 242)
                    y += 23
                y += 14
        p.line(778, "以上两部分应同时留存。", 11)
    else:
        p.line(72, title, 22)
        p.line(119, f"记录编号 {code}    第 {num} 页    {unit}", 12)
        if style == "dense":
            for j in range(35):
                p.line(168 + j * 17, f"{j + 1:02d}  " + lines[j % len(lines)], 8.8)
        else:
            p.line(177, "一、范围与依据", 16)
            for j, line in enumerate(lines[:6]):
                p.line(218 + 33 * j, line, 12)
            p.line(430, "二、记录与复核", 16)
            for j, line in enumerate(lines[6:]):
                p.line(476 + 33 * j, line, 12)
        p.line(780, f"{date}    {site}    文档结束", 10)
    return p


def ledger(i, style, num=1, continuation=False):
    title, site, unit, date, code, lines = body(i)
    p = Page()
    p.line(67, "物资交接清单" + ("（续表）" if continuation else ""), 21)
    p.line(114, f"交接单号 {code}    所在地 {site}    第 {num} 页", 12)
    p.line(175, f"复核部门：{unit}    交接日期：{date}", 11)
    brush = style in ("brush", "hand-grid")
    borders = {"borderless": "none", "brush": "partial", "partial": "partial"}.get(style, "grid")
    simple = style == "simple"
    widths = [55, 104, 57, 55, 75, 88, 82]
    t = (
        [
            cell(1, k + 1, v)
            for k, v in enumerate(["序号", "品名", "批号", "数量", "单价", "金额", "状态"])
        ]
        if simple
        else [
            cell(1, 1, "序号", 2),
            cell(1, 2, "货品信息", 1, 2),
            cell(1, 4, "结算信息", 1, 3),
            cell(1, 7, "状态", 2),
            cell(2, 2, "品名"),
            cell(2, 3, "批号"),
            cell(2, 4, "数量"),
            cell(2, 5, "单价"),
            cell(2, 6, "金额"),
        ]
    )
    total = Decimal(0)
    rng = random.Random(i * 767 + num)
    n = 5 if style == "double" else 10
    items = [
        "蓝色文件夹",
        "铅笔",
        "档案袋",
        "订书机",
        "记录纸",
        "夹子",
        "胶带",
        "装订线",
        "黑色墨水",
        "记号笔",
    ]
    rng.shuffle(items)
    for j in range(n):
        row = (2 if simple else 3) + j
        q = rng.randint(1, 96) * (-1 if j % 7 == 3 else 1)
        price = Decimal(rng.randint(50, 38000)) / 100
        total += price * q
        values = [
            str(j + 1 + (num - 1) * n),
            items[j],
            f"{rng.randint(1, 9999):06d}",
            str(q),
            f"{price:.2f}",
            f"{q * price:,.2f}",
            (["已收", "待查", "", "退回", "已收", "复核", "已收", "待查", "", "已收"])[j],
        ]
        t.extend(cell(row, k, v) for k, v in enumerate(values, 1))
    if not simple:
        t.extend([cell(n + 3, 1, "本页合计", 1, 5), cell(n + 3, 6, f"{total:,.2f}"), cell(n + 3, 7, "")])
    p.table(205, t, widths, 32, borders, brush)
    if style == "double":
        p.line(510, "复核备注", 15)
        t2 = [
            cell(1, 1, "环节"),
            cell(1, 2, "经办人"),
            cell(1, 3, "完成时间"),
            cell(2, 1, "交接"),
            cell(2, 2, "王宁"),
            cell(2, 3, date + " 09:07"),
            cell(3, 1, "复核"),
            cell(3, 2, "陈明"),
            cell(3, 3, date + " 16:30"),
        ]
        p.table(537, t2, [128, 160, 228])
    p.line(692, "空白栏表示未登记。数量为负数时，按当日退回处理。", 11)
    p.line(731, f"档案号 SC-{i:04d}-{num:02d}    核对金额 {total:,.2f} 元", 11)
    return p


STYLES = [
    "prose",
    "grid",
    "columns",
    "english",
    "dense",
    "brush",
    "double",
    "borderless",
    "serial",
    "continuation",
    "blank-page",
    "simple",
    "partial",
    "hand-grid",
    "prose",
    "columns",
]


def fixture(i):
    s = STYLES[i % len(STYLES)]
    if s == "blank-page":
        ps = [narrative(i, "prose"), Page(), ledger(i, "grid", 3)]
    elif s == "serial":
        ps = [narrative(i, "prose"), narrative(i + 30000, "columns", 2), ledger(i, "double", 3)]
    elif s == "continuation":
        ps = [ledger(i, "grid", j + 1, j > 0) for j in range(3)]
    elif s in ("prose", "english", "columns", "dense"):
        ps = [narrative(i, s)]
    else:
        ps = [ledger(i, s)]
    return s, ps


def compact(t):
    return "".join(t.split())


def check_base(ps, b):
    # Compare two independent readers to the content used for typesetting.
    plain = subprocess.check_output(["pdftotext", "-raw", "-", "-"], input=b).decode("utf-8").split("\f")
    require(len(plain) == len(ps) + 1, "Poppler 页数错误")
    with fitz.open(stream=b, filetype="pdf") as doc:
        require(doc.page_count == len(ps), "页数错误")
        for i, p in enumerate(ps):
            expected = compact("".join(p.parts))
            require(compact(plain[i]) == expected, f"Poppler 文本不符，页 {i + 1}")
            require(compact(doc[i].get_text()) == expected, f"MuPDF 文本不符，页 {i + 1}")


def validate_view(base, b, kind, n):
    with fitz.open(stream=b, filetype="pdf") as doc, fitz.open(stream=base, filetype="pdf") as original:
        require(len(doc) == n, "缺少页面")
        for i, p in enumerate(doc):
            text = p.get_text().strip()
            if kind in ("scan", "tilt", "low", "photo"):
                require(not text, "扫描件不应有文字层")
            if kind in ("mixed", "wrong-ocr") and original[i].get_text().strip():
                require(text and text != original[i].get_text().strip(), "隐藏层或混排错误")
            if kind in ("wrong-ocr", "scan", "mixed", "alternating", "row", "reverse"):
                dpi = 180 if kind == "scan" else 144
                expect = original[i].get_pixmap(dpi=dpi)
                view = p.get_pixmap(dpi=dpi)
                require(view.samples == expect.samples, f"同源视觉不一致 {kind} {i + 1}")


def family(builder, i):
    s, ps = fixture(i)
    base = pdf(ps)
    check_base(ps, base)
    truth = dict(scope="full", pages=[p.truth(j) for j, p in enumerate(ps, 1)])
    kinds = ["native", "scan", "mixed", "wrong-ocr", "tilt", "low", "photo"]
    if s == "columns":
        kinds.append("row")
    if s in ("prose", "english"):
        kinds.append("reverse")
    if len(ps) > 1:
        kinds.append("alternating")
    for k in kinds:
        data = (
            base
            if k == "native"
            else (pdf(ps, k) if k in ("row", "reverse") else variant(ps, base, k, i))
        )
        if k != "native":
            validate_view(base, data, k, len(ps))
        track = (
            "native"
            if k in ("native", "row", "reverse")
            else ("scan" if k in ("scan", "tilt", "low", "photo") else "mixed")
        )
        tags = [s, k]
        if any(p.tables for p in ps):
            tags.append("table")
        elif track == "native":
            tags.append("text-only")
        if len(ps) > 1:
            tags.append("multipage")
        if s in ("brush", "hand-grid"):
            tags.append("simulated-brush")
        uid = f"s{i:05d}-{k}"
        builder.add(
            uid,
            data,
            "pdf",
            truth,
            track=track,
            tags=tags,
            group=f"g{i:05d}",
            source=f"program/{i}/{k}",
            n=len(ps),
            split="dev" if i < 16 else "test",
            base_sha256=sha(base),
            variant=k,
        )


def long_case(b, n):
    ps = []
    for i in range(n):
        p = Page()
        p.line(78, "分页抽查记录", 21)
        p.line(128, f"记录页 {i + 1:04d} / {n:04d}    批号 {n:04d}-{i * 17 + 9:06d}")
        for j in range(12):
            p.line(
                180 + 41 * j,
                f"样本 {i * 12 + j + 1:06d}    金额 {(i * 2931 + j * 735 - 1578) / 100:,.2f} 元    校对码 {((i + 1) * 71 + j * 17) % 10007:05d}",
            )
        p.line(747, f"本页结束 {i + 1:04d}")
        ps.append(p)
    data = pdf(ps)
    check_base(ps, data)
    b.add(
        "long-" + str(n),
        data,
        "pdf",
        dict(scope="full", pages=[p.truth(j) for j, p in enumerate(ps, 1)]),
        track="native",
        tags=["multipage", "long", "text-only"],
        group="long-" + str(n),
        source=f"program/long/{n}",
        n=n,
        split="stress",
        variant="long",
    )


def generate(root, pack, start, end, longs=()):
    fonts()
    with build(
        pack,
        "配对 PDF · " + ("入门" if pack == "starter" else "扩展"),
        dict(
            start=start, end=end, coverage="程序源全文及表格，按同源组划分。毛笔字体为仿写，非真人手写。"
        ),
        root,
    ) as b:
        for i in range(start, end):
            family(b, i)
            if i % 4 == 0:
                print(i, len(b.rows), flush=True)
        for n in longs:
            long_case(b, n)
        print("total", len(b.rows))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=DATA)
    p.add_argument("--pack", default="starter")
    p.add_argument("--start", type=int, default=0)
    p.add_argument("--end", type=int, default=16)
    p.add_argument("--long", type=int, nargs="*", default=[])
    a = p.parse_args()
    generate(a.root, a.pack, a.start, a.end, a.long)
