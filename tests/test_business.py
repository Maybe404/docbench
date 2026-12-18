import pytest

from lab.business import CRITICAL, PASS, REVIEW, STYLE, compare, prose, table_checks


@pytest.mark.parametrize(
    "source,out,kind",
    [
        ("金额-123.96元", "金额123.96元", "正负号"),
        ("金额100元", "金额-100元", "正负号"),
        ("人民币-123.96元", "人民币-723.96元", "金额"),
        ("数量42件", "数量24件", "数字"),
        ("时间07:05:30", "时间01:05:30", "时间"),
        ("日期2024-06-17", "日期2024-06-71", "日期"),
        ("编号00123", "编号123", "编号"),
        ("甲方签字\n乙方签字\n日期", "甲方签字\n日期", "整行遗漏"),
        ("第一行\n第二行\n第三行", "第一行\n第三行", "整行遗漏"),
        ("上一页相连。\n以上两部分应同时留存。", "上一页相连。", "整行遗漏"),
    ],
)
def test_critical(source, out, kind):
    issues = list(prose({"text": source}, {"text": out}))
    assert [x["kind"] for x in issues if x["level"] == CRITICAL] == [kind]


def test_style_is_narrow():
    assert compare("正文", "（续表）", "(续表)")[1] == STYLE
    assert compare("正文", "温度24.6℃", r"温度$24.6^{\circ}C$")[1] == STYLE
    assert compare("数字", "1,000.00", "1000.00")[1] == STYLE
    assert compare("数字", "1,000.00", "1000.0")[1] == CRITICAL
    assert compare("编号", "0012", "12")[1] == CRITICAL
    assert compare("正文", "未", "末")[1] == REVIEW
    assert compare("数字", "12%", "12")[1] == CRITICAL
    assert compare("数字", "±12", "-12")[1] == CRITICAL


def test_table_parent_sign_and_shifted_row():
    def cell(r, c, text, cs=1, rs=1):
        return dict(r=r, c=c, text=text, cs=cs, rs=rs)

    headers = [
        cell(1, 1, "序号", rs=2),
        cell(1, 2, "货品信息"),
        cell(1, 3, "结算信息"),
        cell(2, 2, "批号"),
        cell(2, 3, "金额"),
    ]

    def line(r, key, v):
        return [cell(r, 1, key), cell(r, 2, "0001"), cell(r, 3, v)]

    original = headers + line(3, "1", "-20") + line(4, "2", "-30")
    assert all(t["level"] == PASS for t in table_checks([original], [original]))
    changed = [headers[0], cell(1, 2, "结算信息"), cell(1, 3, "货品信息"), *headers[3:]] + line(
        3, "2", "30"
    )
    failed = [t["kind"] for t in table_checks([original], [changed]) if t["level"] == CRITICAL]
    assert failed == ["表头归属", "表头归属", "整行遗漏", "正负号"]
