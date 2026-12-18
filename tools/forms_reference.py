"""P0 reference transcribed from physical pages. No reads from predictions or review notes."""

from lab.core import DATA, catalog, hashfile, pair, require

SOURCES = {
    "CN01": "d51b137303d88f37d913432fe27429d80b73aa1b2510118fcae7212b02f5e843",
    "CN02": "d40382705c227da74a99843840654fe6a536562a17195bee22625237c9b18aed",
}
PAGES = {
    "labor08": [8, 9],
    "health05": [5],
    "health12": [12, 13, 14, 15],
    "health44": [44],
    "health86": [86, 87, 88],
}


def wage(n):
    people = ["按人员类型分组/" + s for s in "在岗职工 劳务派遣人员 其他从业人员".split()]
    pay = ["按工资类型分组/" + s for s in "正常工资 不定期奖金 其他".split()]
    paths = [
        "从业人员期末人数(人)",
        "其中,女性",
        *people,
        "从业人员平均人数(人)",
        *people,
        "从业人员工资总额(千元)",
        *people,
    ]
    upper = [("人员情况/" if j < 9 else "工资情况/") + s for j, s in enumerate(paths)]
    lower = [*pay, "从业人员平均工资(元)", *people, *pay]
    groups = ["".join(f"{m}月" for m in range(k, k + 3)) for k in range(1, 13 if n == 8 else 10, 3)]
    groups += ["全年" if n == 8 else "本季1-本季"]
    return dict(
        marker="续表",
        periods=groups,
        tables=[
            dict(codes="01 02 04 05 06 08 09 10 11 12 13 18 19".split(), paths=upper),
            dict(codes="14 15 16 20 21 22 23 24 25 26".split(), paths=lower),
        ],
        zones=[
            [
                [
                    ("灰底" if i == len(groups) - 1 or (k == 1 and c >= 3) else "白底")
                    for c in range(width)
                ]
                for i in range(len(groups))
            ]
            for k, width in enumerate([13, 10])
        ],
    )


def survey(n):
    labels = "精力充沛 疲乏 气短 声音低弱 闷闷不乐 精神紧张 孤独 害怕 身体超重 眼睛干涩 手脚发凉 胃脘部 寒冷 感冒 鼻塞 口粘 过敏 荨麻疹 青紫瘀斑 一抓就红 口唇 肢体麻木 油腻 面色 湿疹 口干 口苦 腹部肥大 不舒服 大便黏滞 大便干燥 舌苔厚腻 舌下静脉".split()
    special = {
        9: ["BMI<24", "24≤BMI<25", "25≤BMI<26", "26≤BMI<28", "BMI≥28"],
        14: ["一年<2次", "一年感冒2-4次", "一年感冒5-6次", "一年8次以上", "几乎每月"],
        17: ["从来没有", "一年1、2次", "一年3、4次", "一年5、6次", "每次遇到上述原因都过敏"],
        28: [
            "腹围<80cm,相当于2.4尺",
            "腹围80-85cm,2.4-2.55尺",
            "腹围86-90cm,2.56-2.7尺",
            "腹围1-105cm,2.71-3.15尺",
            "腹围>105cm或3.15尺",
        ],
    }
    lo, hi = {86: (1, 13), 87: (14, 28), 88: (29, 33)}[n]
    return dict(
        scale="没有 很少 有时 经常 总是".split(),
        questions=[
            dict(
                number=i,
                key=labels[i - 1],
                values=[str(j) + s for j, s in enumerate(special.get(i, [""] * 5), 1)],
            )
            for i in range(lo, hi + 1)
        ],
        types="体质类型 气虚质 阳虚质 阴虚质 痰湿质 湿热质 血瘀质 气郁质 特禀质 平和质".split()
        if n == 88
        else [],
    )


def facts(n):
    if n in (8, 9):
        return wage(n)
    if n >= 86:
        return survey(n)
    return {
        5: dict(
            title="确定建档对象流程图",
            edges=[
                ["您是在本辖区常住么", "否", "终止"],
                ["您建立过健康档案吗", "已经建档", "您的健康档案信息卡"],
                ["您愿意建立健康档案吗", "还不想建立", "终止"],
                ["同意建立", "预约建档", "建立健康档案"],
                ["同意建立", "即时建档", "建立健康档案"],
            ],
        ),
        44: dict(
            title="男童生长发育监测图",
            months=[0, 36],
            units=["身长/身高(cm)", "体重(kg)"],
            percentiles=[3, 15, 50, 85, 97],
        ),
        12: dict(parent="血压", children=["左侧", "右侧"], placeholder="/mmHg"),
        13: dict(
            parent="妇科*",
            children="外阴 阴道 宫颈 宫体 附件".split(),
            continued=["辅助检查", "心电图*", "尿微量白蛋白*"],
        ),
        14: dict(
            parent="住院治疗情况",
            groups=[["住院史", "入/出院日期"], ["家庭病床史", "建/撤床日期"]],
            fields=["原因", "医疗机构名称", "病案号"],
            records=[["/", "", "", ""]] * 2,
        ),
        15: dict(
            groups=[
                [
                    "主要用药情况",
                    6,
                    ["药物名称", "用法", "用量", "用药时间", "服药依从性1规律2间断3不服药"],
                ],
                ["非免疫规划预防接种史", 3, ["名称", "接种日期", "接种机构"]],
            ],
            guidance=["1纳入慢性病患者健康管理", "2建议复查", "3建议转诊"],
            right="危险因素控制",
        ),
    }[n]


def build():
    import pymupdf

    rows = catalog("cnforms11")[1]
    require(set(rows) == set(PAGES), "切片清单变化")
    result = {}
    for uid, nums in PAGES.items():
        row = rows[uid]
        source = row["original_id"]
        path = DATA / "pdf100" / "input" / (source + ".pdf")
        require(hashfile(path) == SOURCES[source] and row["source_pages"] == nums, "原件或页序变化")
        data, _ = pair(row)
        with pymupdf.open(path) as doc, pymupdf.open(stream=data, filetype="pdf") as sub:
            require(len(sub) == len(nums), "页数变化")
            for j, n in enumerate(nums):
                p = doc[n - 1]
                require(p.get_pixmap().digest == sub[j].get_pixmap().digest, "切片与原页不一致")
                ref = facts(n)
                if uid == "health12":
                    # A deliberately conservative upper bound even after a four-page merge.
                    ref["slice_boxes"] = sum(doc[number - 1].get_text().count("□") for number in nums)
                    require(ref["slice_boxes"] == 137, "原表方框数量变化")
                if source == "CN01":
                    boxes = [
                        list(d["rect"])
                        for d in p.get_drawings()
                        if d["fill"] and 0.74 < d["fill"][0] < 0.75 and d["rect"].height > 4
                    ]
                    require(len(boxes) == (108 if n == 8 else 111), "灰底范围变化")
                    ref["gray_rects_pt"] = boxes
                result[n] = dict(uid=uid, num=j + 1, page=n, source=source, sha256=row["sha256"], ref=ref)
    return dict(version="forms-p0.1", sources=SOURCES, pages=list(result.values()))
