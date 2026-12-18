"""Build 10 deterministic, filled Chinese two-page reports and their paired raster versions."""

from __future__ import annotations

import argparse
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pymupdf as fitz
import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageFilter
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen.canvas import Canvas

from lab.core import DATA, build, grid, require, sha
from lab.formats import cell, table_text
from lab.score import compact
from tools.synth import FONT, fonts

# All departments, identifiers and amounts are fictitious.
SPECS = [
    ("工资发放明细表", "基本工资 绩效津贴 夜班补助 交通补贴", "应发", "补扣", "实发"),
    ("项目预算调整表", "设备采购 培训服务 办公租赁 软件维护", "原预算", "调增减", "调整后"),
    ("工程结算核对表", "土建工程 排水工程 道路工程 安装工程", "送审", "核增减", "审定"),
    ("资产盘点差异表", "运输工具 电子设备 工具器具 测量仪器", "账面", "盘盈亏", "实存"),
    ("医疗费用清算表", "诊疗费 护理费 材料费 检验费", "申报", "修正", "核定"),
    ("采购对账明细表", "办公用品 消耗材料 劳保用品 维修配件", "入库", "退补", "应付"),
    ("专项资金拨付表", "产业扶持 教育资助 道路养护 环境整治", "计划", "变动", "拨付"),
    ("分部营收调节表", "技术服务 设备销售 软件许可 售后维保", "原值", "调整", "净额"),
    ("应收账款核销表", "咨询合同 研发合同 服务合同 施工合同", "发生", "冲销", "余额"),
    ("仓储物流结费表", "分拣作业 干线运输 末端配送 仓储保管", "计费", "增减", "结算"),
]
W, H = 842, 595
WIDTHS = [61, 69, 68, 75, 73, 65, 73, 73, 65, 73, 47]
X = (W - sum(WIDTHS)) / 2
PERIODS = ("上期", "本期")


def money(cents):
    return f"{Decimal(cents) / 100:,.2f}"


def number(s):
    value = Decimal(s.replace(",", "")) * 100
    require(value.is_finite() and value == int(value), "金额精度异常")
    return int(value)


def amounts(k, seq, p):
    seed = 7919 * k + seq * 2971 + 5323 * p
    base = (seed * 1733) % 8540123 + 50000
    adj = seed * 367 % 43011 + 1
    if k == 9 or (seq + p) % 3:
        adj = -adj
    if (seq + p) % 7 == 0:
        adj = 0
    if (seq + p) % 13 == 0:
        adj = -base
    if seq == 1 and p == 1:
        base, adj = 201, -609
    return base, adj, base + adj


def ledger(k):
    require(1 <= k <= len(SPECS), "未知底稿")
    title, items, *names = SPECS[k - 1]
    count = 3 + (k % 2)
    groups = 2 if k % 3 == 0 else 3
    depth = 2 if k % 3 == 1 else 3
    carry = [0] * 6
    pages = []
    for page in (1, 2):
        order = (1, 0) if (k % 2 == 0 and page == 2) else (0, 1)
        perm = [3 * i + j for i in order for j in range(3)]
        table = [
            cell(1, c, v, depth) for c, v in enumerate(["核算组", "项目", "凭证编号", "入账日期"], 1)
        ]
        table.append(cell(1, 11, "复核", depth))
        for col, pi in zip((5, 8), order):
            table.append(cell(1, col, PERIODS[pi], 1, 3))
            if depth == 3:
                table.extend([cell(2, col, "计量明细", 1, 2), cell(2, col + 2, names[2], 2)])
            table.extend(
                cell(depth, col + j, n) for j, n in enumerate(names[:2] if depth == 3 else names)
            )
        bands = {}
        forbidden = []
        details = []
        row = depth + 1

        def summary(label, values):
            bands[label] = row
            table.append(cell(row, 1, label, 1, 4))
            table.extend(cell(row, 5 + i, money(values[j])) for i, j in enumerate(perm))
            table.append(cell(row, 11, ""))
            forbidden.append([row, 11])

        if page == 2:
            summary("承前页", carry)
            row += 1
        totals = [0] * 6
        for group in range(groups):
            label = ["华东", "华北", "华南", "西南", "东北", "西北"][(page - 1) * 3 + group] + "分部"
            table.append(cell(row, 1, label, count))
            for idx, item in enumerate(items.split()[:count]):
                seq = (page - 1) * count * groups + group * count + idx + 1
                details.append(row)
                code = f"{k:02d}{seq:05d}"
                day = date(2026, k, seq).isoformat()
                table.extend([cell(row, 2, item), cell(row, 3, code), cell(row, 4, day)])
                nums = amounts(k, seq, 0) + amounts(k, seq, 1)
                totals = [a + b for a, b in zip(totals, nums)]
                table.extend(cell(row, 5 + i, money(nums[j])) for i, j in enumerate(perm))
                table.append(cell(row, 11, "已核" if seq % 4 == 0 else ""))
                if seq % 4 == 2:
                    forbidden.append([row, 11])
                row += 1
        summary("本页小计", totals)
        if page == 1:
            carry = totals
        else:
            row += 1
            summary("两页合计", [a + b for a, b in zip(carry, totals)])
        table.sort(key=lambda c: (c["r"], c["c"]))
        header = [
            title + ("（续）" if page == 2 else ""),
            f"星河示例集团    记账期间  2026年{k:02d}月    报表编号  R-{k:02d}    单位  元",
        ]
        foot = [
            "灰格禁填，白色空格表示待核。负数以减号标示。" + ("本页两期列序已调整。" if perm[0] else ""),
            f"内部演示数据    第 {page} 页    共 2 页",
        ]
        pages.append(
            dict(
                number=page,
                text="\n".join(header + [table_text(table)] + foot),
                tables=[table],
                ledger=dict(
                    depth=depth,
                    details=details,
                    bands=bands,
                    forbidden=forbidden,
                    header=header,
                    foot=foot,
                ),
            )
        )
    truth = dict(scope="full", pages=pages)
    audit(truth)
    return truth


def audit(truth):
    """Recompute totals by *printed* period labels and check signed accounting identities."""
    require(len(truth["pages"]) == 2, "页数错误")
    prev = {}
    codes = set()
    for i, page in enumerate(truth["pages"], 1):
        (tab,) = page["tables"]
        cells = {rc: tab[j]["text"] for rc, j in grid(tab, True).items()}
        meta = page["ledger"]
        bands = meta["bands"]
        require(
            set(bands) == ({"本页小计"} if i == 1 else {"承前页", "本页小计", "两页合计"}), "小计缺失"
        )
        require({cells[1, 5], cells[1, 8]} == set(PERIODS), "期间表头错误")
        require(all(cells[r, c] == "" for r, c in meta["forbidden"]), "禁填区有值")
        detail = meta["details"]
        require(
            sorted(detail + list(bands.values()))
            == list(range(meta["depth"] + 1, max(r for r, c in cells) + 1)),
            "明细缺行",
        )
        for r in detail:
            code = cells[r, 3]
            require(len(code) == 7 and code.isdigit() and code not in codes, "凭证不唯一")
            codes.add(code)
            require(date.fromisoformat(cells[r, 4]).month == int(code[:2]), "凭证期间不符")
        for c in (5, 8):
            for r in detail + list(bands.values()):
                a, b, total = (number(cells[r, k]) for k in range(c, c + 3))
                require(a + b == total, "勾稽失败")
            for k in range(c, c + 3):
                key = (cells[1, c], k - c)
                total = sum(number(cells[r, k]) for r in detail)
                require(number(cells[bands["本页小计"], k]) == total, "小计不等")
                if i == 1:
                    prev[key] = total
                else:
                    require(number(cells[bands["承前页"], k]) == prev[key], "承接不等")
                    require(number(cells[bands["两页合计"], k]) == prev[key] + total, "合计不等")


def verify_grids(data, truth):
    """Use PDFium at cell coordinates. Whole-page reading order can move a row-spanning header."""
    with pdfium.PdfDocument(data) as doc:
        require(len(doc) == len(truth["pages"]), "PDFium 页数不符")
        for i, ref in enumerate(truth["pages"]):
            page = doc[i]
            text = page.get_textpage()
            bitmap = page.render(scale=1.0)
            try:
                image = bitmap.to_pil().convert("L")
                (table,) = ref["tables"]
                height = 405 / max(c["r"] for c in table)
                for c in table:
                    r, k = c["r"], c["c"]
                    left = X + sum(WIDTHS[: k - 1])
                    top = 80 + (r - 1) * height
                    right = left + sum(WIDTHS[k - 1 : k - 1 + c["cs"]])
                    bottom = top + height * c["rs"]
                    observed = text.get_text_bounded(
                        left + 0.7, H - bottom + 0.7, right - 0.7, H - top - 0.7
                    )
                    require(compact(c["text"]) == compact(observed), f"PDFium 格位不符 {i + 1}/{r}/{k}")
                    if not c["text"]:
                        gray = image.getpixel((int((left + right) / 2), int((top + bottom) / 2))) < 209
                        require(gray == ([r, k] in ref["ledger"]["forbidden"]), "PDFium 灰底不符")
            finally:
                bitmap.close()
                text.close()
                page.close()


def native(truth):
    dest = BytesIO()
    sheet = Canvas(dest, pagesize=(W, H), invariant=1, pageCompression=1)
    face = pdfmetrics.getFont(FONT)

    def draw(text, x, y, w, pt=10, align="left"):
        if not text:
            return
        size = min(pt, (w - 7) / face.stringWidth(text, 1))
        require(
            size >= 7 and all(face.face.charToGlyph.get(ord(ch)) for ch in text), "文字溢出或缺字 " + text
        )
        off = {"left": x + 3.5, "right": x + w - 3.5, "center": x + w / 2}[align]
        sheet.setFont(FONT, size)
        sheet.setFillColorRGB(0.08, 0.11, 0.16)
        method = {
            "left": sheet.drawString,
            "right": sheet.drawRightString,
            "center": sheet.drawCentredString,
        }[align]
        method(off, H - y - size * 0.33, text)

    for p in truth["pages"]:
        meta = p["ledger"]
        (tab,) = p["tables"]
        height = 405 / max(c["r"] for c in tab)
        draw(meta["header"][0], X, 32, sum(WIDTHS), 18, "center")
        draw(meta["header"][1], X, 62, sum(WIDTHS), 10)
        sheet.setLineWidth(0.45)
        sheet.setStrokeColorRGB(0.22, 0.26, 0.32)
        for item in tab:
            r, c = item["r"], item["c"]
            x = X + sum(WIDTHS[: c - 1])
            y = 80 + (r - 1) * height
            w = sum(WIDTHS[c - 1 : c - 1 + item["cs"]])
            h = item["rs"] * height
            tint = (1, 1, 1)
            if r <= meta["depth"]:
                tint = (0.87, 0.91, 0.97)
            if r in meta["bands"].values():
                tint = (0.93, 0.94, 0.96)
            if [r, c] in meta["forbidden"]:
                tint = (0.70, 0.70, 0.70)
            sheet.setFillColorRGB(*tint)
            sheet.rect(x, H - y - h, w, h, fill=1)
            numeric = r > meta["depth"] and 5 <= c <= 10
            draw(item["text"], x, y + h / 2, w, 9.5 if numeric else 10, "right" if numeric else "center")
        draw(meta["foot"][0], X, 510, sum(WIDTHS), 10)
        draw(meta["foot"][1], X, 554, sum(WIDTHS), 10, "right")
        sheet.showPage()
    sheet.save()
    data = dest.getvalue()
    with fitz.open(stream=data, filetype="pdf") as doc:
        require(len(doc) == 2, "原生页数不符")
        for page, ref in zip(doc, truth["pages"]):
            require(compact(page.get_text()) == compact(ref["text"]), "原生文字核验失败")
    verify_grids(data, truth)
    return data


def raster(data, photo):
    out = BytesIO()
    sheet = Canvas(out, pagesize=(W, H), invariant=1, pageCompression=1)
    with fitz.open(stream=data, filetype="pdf") as doc:
        for page in doc:
            pix = page.get_pixmap(colorspace=fitz.csGRAY, dpi=138 if photo else 186)
            im = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            if photo:
                w, h = im.size
                corners = (-18, 4, 9, h + 9, w + 16, h - 16, w - 12, -13)
                im = im.transform(
                    im.size, Image.Transform.QUAD, corners, Image.Resampling.BICUBIC, fillcolor=255
                )
                im = im.rotate(0.7 if page.number else -0.8, Image.Resampling.BICUBIC, fillcolor=255)
                shade = Image.new("L", (2, 2))
                shade.putdata([195, 245, 233, 254])
                im = ImageChops.multiply(im, shade.resize(im.size, Image.Resampling.BILINEAR))
                im = im.filter(ImageFilter.GaussianBlur(0.55))
            jpeg = BytesIO()
            im.save(jpeg, "JPEG", quality=63 if photo else 85)
            jpeg.seek(0)
            sheet.drawImage(ImageReader(jpeg), 0, 0, W, H)
            sheet.showPage()
    sheet.save()
    result = out.getvalue()
    with fitz.open(stream=result, filetype="pdf") as doc:
        require(
            len(doc) == 2 and all(not pg.get_text().strip() and pg.get_images() for pg in doc),
            "栅格版存在文字或缺图",
        )
    return result


def generate(root=DATA):
    fonts()
    info = "虚构中文带值报表。每组原生、灰度扫描、模拟拍照各一份，共十组。组内答案相同。"
    with build("ledger30", "中文带值报表与跨页核对", info, root) as b:
        for k in range(1, 11):
            truth = ledger(k)
            data = native(truth)
            group = f"R{k:02d}"
            for track in ("native", "scan", "photo"):
                meta = truth["pages"][0]["ledger"]
                tags = [SPECS[k - 1][0], f"{meta['depth']}层表头", "灰格禁填", "跨页结转"]
                if k % 2 == 0:
                    tags.append("两期换列")
                b.add(
                    f"{group}-{track}",
                    data if track == "native" else raster(data, track == "photo"),
                    "pdf",
                    truth,
                    track=track,
                    tags=tags,
                    group=group,
                    source="synthetic-ledger-v1",
                    n=2,
                    split="stress",
                    **({} if track == "native" else {"base_sha256": sha(data)}),
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DATA)
    generate(parser.parse_args().root)
