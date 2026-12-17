# 本地基线实测和选型建议

2026-12-17 在 Linux x86-64、CPython 3.12 下运行。PyMuPDF 1.26.6、pypdf 6.21.4、pypdfium2 5.15.2。每个配置在同一实验中使用相同原件、顺序、种子 42 和评分版本 db-1.0。32 个保留批次共 10,243 次逐份评测，6,161 次返回有效内容，4,082 次空输出，0 次失败、0 次超时。每批已从原始输出离线重放并核对 CSV。这里多次使用了相同输入，不能把运行次数解释成独立样本量。

**建议先将 pypdf plain 与 PyMuPDF 的两种排序都保留。** 干净办公导出、双栏、逆序和错误映射需要分别选型。没有测试真实 MinerU、PaddleOCR、大语言模型或付费接口的识别质量。空结果是纯文字层解析器在相应场景中的对照。

## 纯文字 PDF

[扩展集的 99 份压力样本](../reports/baselines/extended-pure/comparison.csv)来自 54 个原文组，共 52,304 个非空白参考字符。筛选条件为 `track=native`、`tag=text-only`、`split=test`。不含表格和长文档。下表的整份通过要求逐页内容、数字序列、英文词边界及已有结构一致，严格文本分另外保留空白。

| 配置 | 内容 1−CER | 严格 1−CER | 整份通过 | 逆序写入通过 | 双栏通过 |
|---|---:|---:|---:|---:|---:|
| PyMuPDF sort=true | 79.08% | 65.00% | 63/99 | 27/27 | 0/36 |
| pypdf layout | 79.08% | 59.47% | 63/99 | 27/27 | 0/36 |
| PyMuPDF sort=false | 68.28% | 69.16% | 54/99 | 0/27 | 18/36 |
| PyMuPDF sort=false 加表格线检测 | 68.28% | 69.16% | 54/99 | 0/27 | 18/36 |
| pypdf plain | 68.28% | 69.25% | 54/99 | 0/27 | 18/36 |
| PDFium | 68.28% | 67.79% | 54/99 | 0/27 | 18/36 |

几何排序有利于乱序写入的段落，但可能把左右两栏按行交叉读取。保留写入顺序时，只有实际按栏写入的 18 份双栏通过。只有看过各版式的失败文件，才能判断能否制定分流规则。当前分布故意放大了排序问题，无法代表日常办公流量。

按整组抽取 5,000 次，比较 PyMuPDF sort=true 减 sort=false。内容分差 +10.80 个百分点，[配对重采样区间](../reports/paired/pure-content/paired.json)为 +2.19 至 +19.68 个百分点。整份通过率差 +9.09 个百分点，[对应区间](../reports/paired/pure-full/paired.json)为 −3.92 至 +22.00 个百分点。这个区间跨过 0。可查看[逐份变化](../reports/paired/pure-full/paired.csv)，两种配置各有优势。

## 画面相同，数字完全不同

[办公导出压力实验](../reports/baselines/office/comparison.csv)中，32 组文字各用 Writer 和 WeasyPrint 导出，再生成每份对应的错误 ToUnicode 映射版。

| 场景 | 配置 | 内容 1−CER | 数字序列全对 | 整份通过 |
|---|---|---:|---:|---:|
| 原版 PDF | 六种配置各自 | 100% | 64/64 | 64/64 |
| 只改字符映射，画面相同 | 六种配置各自 | 96.01% | 0/64 | 0/64 |

若要求严格保留空白，原版中 pypdf plain 为 64/64 逐页严格通过。PyMuPDF sort=true 的严格字符分为 96.35%，逐页严格通过 0/64，换行和间距足以改变这个指标。应根据业务是否要求原样空白选择验收规则。

**六种配置同时读错的样本表明，多套文字层解析器相互同意，也可能共同依赖错误映射。** 建议将 `office` 的 `mapping` 类别作为独立视觉模型的首轮数字核查项。对高风险金额和编号，再用授权业务记录交叉核对。

## 表格、扫描件和混合 PDF

- [入门集 21 份原生 PDF](../reports/baselines/starter-native/comparison.csv)包含 14 张表、927 个参考格。PyMuPDF 表格线检测返回 681 个格，全部与对应参考匹配，漏掉 246 个。单元格 F1 为 84.70%，整表命中 11/14。无线和断线表可能文字完全正确，结构仍漏报。六种配置全部重复运行，指标和选样摘要一致。
- [扩展集全部文件](../reports/baselines/extended-all/comparison.csv)含 193 份原生、315 份混合、576 份扫描。表格线检测的原生单元格 F1 为 84.70%，混合为 23.78%。全部六种配置在 576 份扫描件上均返回空值。长文档的内容分权重很大，原生类别含表格和长文档，不可和上面的 99 份直接比较。
- [手写格子](../reports/baselines/handgrid/comparison.csv)中，表格线检测在 64 份混合版的单元格 F1 为 40.82%，主要来自可读的印刷文字，整份通过 0。对应 64 份纯图版全部为空。真人手写行拼接的格子只能用作压力样本。
- [olmOCR-Bench 文字层对照](../reports/baselines/olm/comparison.csv)使用 PyMuPDF sort=true，1,225 份有内容，178 份空白。7,010 条可执行条件命中 426 项。大量条件要求 LaTeX、表格关系、删去页眉页脚等特定输出。**该值是本地条件命中数，不能称为 PDF 全文准确率或官方成绩。** 已验证可按上游目录约定导出 1,403 份 Markdown。

## 在本机复现

下面的输出目录必须事先不存在。基础包可先运行前两行。全量实验还需要 extended、handgrid 和 olm。

```sh
python -m tools.matrix starter --track native --out reports/repeat-native
python -m tools.matrix office --out reports/repeat-office
python -m tools.matrix extended --track native --tag text-only --split test --out reports/repeat-pure
python -m tools.matrix starter --out reports/repeat-starter
python -m tools.matrix extended --out reports/repeat-extended
python -m tools.matrix handgrid --engines mupdf_grid --out reports/repeat-hand
python -m tools.matrix olm --engines mupdf --out reports/repeat-olm
```

每个目录有 index.json、引擎汇总 JSON 和 comparison.csv。CSV 里 dimension=summary 是全批结果，track、split、tags、scope 各自有明细，不要再次相加。仅为核对功能而运行的云端耗时受 CPU、磁盘缓存和其他校验任务影响，不能当作服务容量或价格估算。
