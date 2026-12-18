# 选型实测的证据与复核方法

这份附录对应[文档解析选型实测](SELECTION.md)。想看结论和案例，请从正文开始。想核对一条结果，先用下表定位配置、样本和原页，具备本机快照时再离线回放。

## 不运行服务也能查什么

| 文件 | 一行代表什么 | 核对重点 |
|---|---|---|
| [summary.csv](../reports/paired/selection-20261218/summary.csv) | 1 种配置，共 21 行 | 文字、表格、数字、局部关系、失败、费用及耗时 |
| [documents.csv](../reports/paired/selection-20261218/documents.csv) | 1 个配置的 1 份文件，共 315 行 | 输入与参考摘要、批次、页数、状态、耗时和全文分母 |
| [forms.csv](../reports/paired/selection-20261218/forms.csv) | 1 个配置的 1 个公开原页，共 231 行 | 原页、切片页、局部检查结果及争议标记 |
| [cases.csv](../reports/paired/selection-20261218/cases.csv) | 1 个盲审检查点，共 103 行 | 原分组、盲审结论和 21 路独立转录的状态 |
| [agreement.csv](../reports/paired/selection-20261218/agreement.csv) | 1 个字段的 1 种模拟决策，共 380 行 | 95 × 4，保留、复核或替换，以及替换前后的对错 |
| [sensitivity.csv](../reports/paired/selection-20261218/sensitivity.csv) | 一对配置和一个指标 | 差值和按来源配对的重采样区间，原始值乘 100 为百分点 |
| [extension.csv](../reports/paired/selection-20261218/extension.csv) | 1 个本机配置在一个分组的结果 | 标注范围、来源、场景、独立的 86 份全文 PDF。不同维度包含相同文件，不能累加 |
| [pairs.csv](../reports/paired/selection-20261218/pairs.csv) | 两路在另 86 份上的可比字段统计 | 能配对、相同且错、无法配对、额外识别数 |

比例按原始小数保存，页面显示两位百分数。空值表示没有可靠记录或不适用。表里 0 个结构命中包含未提供表格的服务。数字序列、字符编辑、字段命中和整份通过的分母各不相同。表格 F1 用两倍完全匹配数除以参考和预测锚点数之和。

例如，`wps_docx` 与 `s00076-tilt` 的记录能和 `vlm` 的同名记录按两个 SHA-256 对齐。前者文字内容分为 1，格位对齐 1 个，后者格位对齐 82 个。回查原件和返回表格才能看出 Word 的合计为什么不在表内。原始文件和所有完整接口响应仅留本机。

## 怎么选的样本

- 全文组来自 `complex300`，先固定十份文件，再跨配置复用。包含混合、无字页、错误 OCR 层、错误字符映射、倾斜、低分辨率、交替原生与扫描、双栏和无线框拍照。共 18 页、8,272 个去空白参考字符、742 个有序数字片段和 11 张表，含 686 个锚点。原生文件的低严格分另用 26 份 `starter` 回查，不混入主表。
- 公开组是 `cnforms11`。工资报表第 8–9 页为一份，卫生规范第 12–15、86–88 页各为一份，第 5、44 页各一份。标注范围是指定条目，清单里的 `scope=none` 表示不参与通用全文评分。按现有局部核查程序逐页判断，不能把 7 页通过写成全文准确率。切片内页码从 1 起。工资表两页的期间分组和空白行有歧义，原判据与第 44 题均保留。
- 另用 `complex300` 的 300 份、372 页做本地对照。96 份全文内含上述 10 份。另 86 份已核验没有与主组重叠的 `group`，仍可能使用相似的模板。44 份条件测试、96 份局部标注和 64 份表格分别统计。没有把这批扩展数据上传给供应商。
- 公开资料与合成难例用于定位故障。真实七页 WPS 返回仅做本机适配，未进入对比、图例、下载表或对外请求。没有用报告里的分数推算全部商业服务或真实流量的成功率。

## 如何读同一份输出

1. `db-1.1` 规则见[评分说明](SCORING.md)与 [lab/score.py](../lab/score.py)。正文分为 `1 − 总编辑次数 / 总参考长度`，同时给逐份平均、中位和最差一份。严格文本保留空白，额外插入可能产生负分。表格要求同页、同表序、同锚点、同跨度、同内容。结构 F1 去掉内容要求。没有制作人为加权总分。
2. [业务检查](../lab/business.py)先用参考自测冻结正文 234 处、表内 338 处、表头路径 69 条和行标识 91 个。合成表格的表头取前两行，按首列行标识和物理列号查值。表内还包括 9 个应为空白的位置。正文跨行编号可能拆成多个片段。报警、未定位与确定的业务损失要分开理解。公开件采用[另一组限定检查](../lab/forms.py)。
3. 一份全文任务中断，文件仍计入全文分母。局部核查按页，只有主任务整页可用的结果才参与对应检查。未交付页包含中断后没发出的页。另行补取的回执只用于诊断。完整文件重试成功后按最终交付统计，保留重试标记与累计时间。费用缺失记未知。用量只汇总主任务实际取得的回执。逐份表内的补取列为切片页码列表，汇总表为页数。
4. 四路 Magpie 采用相同的图像渲染、提示和输出上限。服务版本、输入参数和 WPS 缓存约定见[解析服务配置](ENGINES.md)。纯白页实验只按像素判断，保留原页号。DeepSeek 单页加长输出上限另列。均不改主表。模型名是请求的路由，无法从客户端验证实际权重。
5. 103 道题源于 MinerU VLM 已知差异，27 个疑点和 76 个正确对照。Qwen4 盲审只看局部图与匿名选项。各路独立转录比较时，按题型、所在页和出现次序提取。未定位、整份失败、页失败、空输出分别保留。95 个数字相关位置的复核模拟只读预测提出建议，再查标签。规则为回看后设计，不能当作封存测试。
6. 另 86 份用 [lab/crosscheck.py](../lab/crosscheck.py) 的既有模式。按页、类型和出现次序匹配，两路和参考同类型数量必须相同，否则该类参考位置都记无法配对。额外输出单列。分组及计数见 [tools/selection_checks.py](../tools/selection_checks.py)。它只能回答所列字段的情况，不能判断任意表头语义。


## 在保留原始记录的本机复核

本次为 macOS 27.2.1、arm64、Python 3.12.13，DocBench 依赖按 `requirements.txt` 固定。主集使用的两个选择摘要如下。

| 分组 | selection SHA-256 |
|---|---|
| 10 份合成 | `b0d09469c81a124936e4f7c42295b53f85a651c10fe0a55f0c01cf2f2f3f5ea1` |
| 5 份公开切片 | `df75bcc83e2af8a9b082693980b3aead89963b40efbc74ec209e5c99e90c42e0` |

本机证据文件 `private/selection/study2.json` 的 SHA-256 为 `ac8fa9906152634b6d27dcb6fc0f583b5fd479208e47cd97c092e8bf8953f944`。其中含原始样本对应的逐页投影和证据摘要。按下列命令可复核单批次，均无网络提交。

```sh
.venv/bin/python -m lab replay 20261218T094025-41dacca970
.venv/bin/python -m lab replay 20261218T094026-9c710cca79
.venv/bin/python -m lab replay 20261218T095826-d6b7f3df37
.venv/bin/python -m lab replay 20261218T095826-491ef212da
.venv/bin/python DocBench-Audit.py . --run 20261218T094025-41dacca970 --run 20261218T094026-9c710cca79
```

以上四个回放按顺序是 JSON 合成、Word 合成、JSON 公开件、Word 公开件。最后一个命令独立核对两批全文数据。通用 `replay` 校验保存的响应到预测、得分、JSON 与 CSV。不同运行环境产生的两个已完成批次，只有样本及顺序、包和封印、评分策略相同，且两批均在当前环境完整复核一致，工作台才允许跨环境对比。当前环境的代码摘要与离线转换标记显示在对比页。

### 复核整篇报告

需保留本次 `datasets/`、`runs/`、`private/selection/`、`private/blind/`、`private/scan18/`、`private/wps/cache/` 和生成局部参考的本机资料。`tools/selection_study.py` 中的 `BASE` 和 `PREVIOUS` 连同 `private/selection/` 中的批次索引绑定这次实验。目录中的 `tails/` 是停止后尚未请求页的单独回执，`control-ds09/` 是单页参数对照，`lo-render/` 为原始 Word 的本机打印预览。仅从 Git 克隆可查正文、图例与统计表，不能凭空还原上述原件和回执。

以下命令从项目根目录运行。每次使用新目录，避免覆盖旧快照。

```sh
OUT=$(mktemp -d private/selection/replay.XXXXXX)
.venv/bin/python -m tools.selection_study "$OUT/study.json"
cmp private/selection/study2.json "$OUT/study.json"
.venv/bin/python -m tools.selection_extension "$OUT/extension" \
  mupdf mupdf_flow mupdf_grid pypdf pypdf_layout pdfium apple apple_3x PP-OCRv5_mobile PP-OCRv6_medium
.venv/bin/python -m tools.selection_export "$OUT/study.json" "$OUT/paired" --extension "$OUT/extension"
diff -r reports/paired/selection-20261218 "$OUT/paired"
.venv/bin/python -m tools.selection_report "$OUT/study.json" "$OUT/extension" "$OUT/DocBench.html"
```

CSV 导出器也可省略 `--extension`，只导出主表等六份文件。重采样采用 [tools/paired.py](../tools/paired.py)，随机种子 42、10,000 轮，按来源配对。主集十份、扩展全文另 86 份、表格 64 份各自在组内比较。本次每个来源组恰有一份文件。不能根据有意挑选的样本推算线上准确率。

HTML 生成时会核对本次证据和 13 份本机打印预览的摘要，避免把手记套到另一批数据。要评估另一批服务，请重建自己的批次并核对新结论。HTML 包含 29 页授权原件预览、Word 排版、盲审裁图和逐页输出，适合本人查证。对外分享建议用经过脱敏的 Markdown 和 CSV。

### 独立计算检查

对有标准批次的全文结果，可使用 `DocBench-Audit.py` 逐份核对。直接读本机 OCR 或独立回执的配置没有相同形态的通用批次。以下用同一独立实现核对全部 21 组的全文指标和汇总。它复算标准化后的文字、页、表格等指标，无法证明上游投影、原始参考或公开件业务判据正确。

```sh
.venv/bin/python - <<'PY'
import runpy
from collections import Counter
from pathlib import Path
from lab.core import pair, read
audit = runpy.run_path("DocBench-Audit.py")
study = read(Path("private/selection/study2.json"))
assert len(study["engines"]) == 21
for name, engine in study["engines"].items():
    total = Counter()
    for item in study["items"]:
        if item["scope"] != "full":
            continue
        row = engine["docs"][item["id"]]
        pred = {"pages": row["pages"], "paginated": True}
        check = audit["measure"](pair(item)[1], pred, row["status"], study["policy"])
        audit["compare"]((name, item["id"]), check, row["counts"], row["rates"])
        total.update(check)
    assert total["full"] == 10
    audit["compare"](name, total, engine["counts"], engine["rates"])
print("210 files and 21 summaries verified")
PY
```

## 本地 OCR 与原件排版

- Apple Vision 在本机通过 Swift 的 `RecognizeDocumentsRequest` 执行，语言为简体中文和美式英语。Word 预览通过 LibreOfficeDev 26.8.0.0.alpha0 以独立配置目录转换成 PDF。DOCX 评分来自 XML，渲染图片只供比对。字体或版本改变时物理分页会变。
- PP-OCRv5 mobile 与 PP-OCRv6 medium 使用独立环境的 `paddleocr 3.7.0`、`paddlepaddle 3.3.1` 和 `paddlex 3.7.2`，均为 CPU 3 线程，关闭方向、展平和 MKL-DNN。检测与识别权重的摘要、参数和初始化时间存于各自的 `meta.json`。按返回行次序拼接，不额外重排或建表。它们和 PaddleOCR-VL-1.8 是不同候选。
- PDF 通常渲染为 160 DPI。两份超大条件测试 PDF 在扩展对照中使用 120 DPI，具体 ID 见 `tools/selection_inputs.py`。图片直接使用原图像素。PP-OCR 可能再按模型限制将长边缩到 4,000 像素。额外的三倍图仅用于 Apple Vision 的小图对照。
- 以下仅展示如何从已有的项目材料重做本地 OCR。准备好 Swift、相应 macOS 版本、独立 Paddle 环境和本地权重后，在新目录操作。它不会替换选型文章使用的任何输出。

```sh
OUT=$(mktemp -d private/selection/local.XXXXXX)
.venv/bin/python -m tools.selection_inputs "$OUT/inputs" --extension
.venv/bin/python -m tools.selection_inputs "$OUT/large" --upscale-tables
swiftc -parse-as-library -O tools/vision_mac.swift -o "$OUT/vision_mac"
"$OUT/vision_mac" "$OUT/inputs/all.json" "$OUT/apple"
"$OUT/vision_mac" "$OUT/large/all.json" "$OUT/apple_3x"
for name in PP-OCRv5_mobile PP-OCRv6_medium; do
  private/scan18/venv/bin/python -m tools.selection_paddle "$name" "$OUT/inputs/all.json" "$OUT/$name"
done
```

输入清单合并了两套材料，因十份重复，实际是 305 份共 383 页。脚本只处理本地文件。WPS 采集与本地导入分开，未提供 `--submit-urls` 时不提交。此次 WPS 的临时下载链接已全部关闭，不可复用。
