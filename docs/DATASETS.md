# 评测集清单与来源

本版冻结于 2026-12-17。所有数量以 [coverage.json](../reports/coverage.json)、[包校验清单](../config/packs.json) 和每包 `manifest.jsonl` 为准。共 32,569 个不同的输入文件哈希，33,801 页。2,863 份 PDF 共 4,095 页，其余 29,706 份为图片。表格格子、图片裁剪、同源变体不能按独立整份文档计算业务通过率。

| 包名 | 输入 | 页数 | 可验证的内容 |
|---|---:|---:|---|
| `starter` | 120 | 168 | 16 个程序生成的同源组，开发调试用。原生 21，混合 35，扫描 64 |
| `office` | 128 | 224 | 32 组办公文稿，Writer 和 WeasyPrint 导出。正常与数字字符映射错误各 64 |
| `extended` | 1,084 | 2,172 | 配对 PDF 扩展集，原生 193，混合 315，扫描 576。含 10 / 50 / 100 / 500 页长文档各一份 |
| `handgrid` | 128 | 128 | 512 张真人手写行裁剪，排成 64 组含跨行跨列表头和完整或局部框线的表。混排版、纯图版一一配对 |
| `hand` | 10,441 | 10,441 | CASIA-HWDB2 行裁剪，逐行中文转写。无法据此判断整页阅读顺序 |
| `fin` | 10,317 | 10,317 | Docling 的 FinTabNet 测试划分，财报表格裁剪、每格文字和跨度 |
| `pubtab` | 6,937 | 6,937 | Docling 的 PubTabNet 验证划分，科研表格裁剪、每格文字和跨度 |
| `omni` | 1,651 | 1,651 | OmniDocBench 完整页面图片及原始标注。本地检查有效文字块、部分公式和可展开表格。有 3 页只保留原件和原始标注 |
| `olm` | 1,403 | 1,403 | olmOCR-Bench 的全部单页 PDF 和 7,019 项条件，7,010 项本地可执行，9 项 baseline 仅归档 |
| `real5` | 210 | 210 | 42 个原型的五种实拍压力环境抽样。光照、扫描、屏摄、倾斜、弯曲。205 张有局部检查，5 张只读 |
| `xfund` | 50 | 50 | XFUND 中文验证集，非空实体片段召回，原始关联标注保留 |
| `hforms` | 100 | 100 | Hyperbots 模拟手填英文表单测试集。检查字段值出现次数，不确认字段所属、勾选或签名 |

按计分范围划分，11,901 份全文，其中 1,460 份 PDF、10,441 张手写单行图。17,254 张表格裁剪只计表格。2,003 份局部标注及 1,403 份条件测试分别计分。8 份没有可执行条件。2,863 份 PDF 中有 1,403 份仅提供局部条件。

## 如何定位原件和答案

任取一行 `datasets/<pack>/manifest.jsonl`。按 `id` 和 `ext` 取 `input/<id>.<ext>`，按同一 `id` 取 `truth/<id>.json`。清单记录输入和答案的 SHA-256、来源、页数、分组与划分，答案也写入输入哈希和 ID。每包 `seal.json` 固定清单的哈希，发行包再由 `config/packs.json` 固定封存文件。相同原件可以在不同批次重复评测，包内重复 ID、重复内容、跨划分同组均拒绝。

例如 [表格 PDF](../examples/paired/s00001-native.pdf) 与[可读版答案](../examples/paired/s00001-native.json) 中的页码、格位都从 1 开始。示例 JSON 为阅读方便重排了缩进，字节哈希按[示例清单](../examples/paired/manifest.jsonl)单独记录。不要直接改发行包中的文件。

- OmniDocBench 用 `page_info.image_path` 关联原始图片并核对尺寸，`truth.original` 保留上游记录。34 个扩展名与编码不符的文件按真实编码命名，图片字节不变。忽略标记为 ignore 的区域，若有表格结构无法展开，该页整组表格不计位置分，防止后面的表错位。
- olmOCR-Bench 的所有条件保留原始 `pdf`、页码、条件 ID 和 `_row` 来源行。文件清单与所有被引用 PDF 的集合必须完全一致。历史索引在 pages.csv（完整版 ZIP 内的 `pages.csv`）、pdf_pages.csv（完整版 ZIP 内的 `pdf_pages.csv`） 和 checks.csv（完整版 ZIP 内的 `checks.csv`）。
- Real5 使用对应版本的原型标注，不能把原版坐标套用到变形图。手写行被 `handgrid` 复用，每格记录原行 ID 和 SHA-256。两包同时安装时深度校验会交叉检查 1,024 个手写格。严禁把两包当成独立来源合并统计。
- 对 17,339 条财报及科研表格候选，用上游 HTML 和 OTSL 两种表达交叉核对每个格子的锚点、跨度、空值以及矩形覆盖。剔除 50 条重复、28 条两侧冲突、7 条无效记录，具体原因保存在各包 `excluded.json`。HTML 与 OTSL 一致仍不能证明原图转写逐字正确。
- 配对 PDF 先从业务形态的程序数据生成文字、表格和阅读顺序，再排版。检查缺字、越界、重叠、跨格、同源答案和原生字符的一致性。双栏指定先左后右，表格采用行优先、合并格只读一次。对扫描、混排和错误文字层做配对渲染检查。低清、斜拍等压力样本以退化前的内容为目标，无法判读处需单独复审。
- 办公 PDF 从同一组原文分别导出。先逐行检查含空白的源文，再用 Poppler 交叉检查非空白字符。仅更改数字 1 和 7 的 ToUnicode 映射后，用 MuPDF 和 PDFium 各自比较同一对页面的像素以及复制出的文字。每对画面相同、抽取内容不同。
- 发行版已对 4,095 个 PDF 页用两套引擎独立打开并低分辨率渲染。344 份 olm PDF 的 MuPDF 渲染有诊断，见 `reports/verify-olm.json`。早期 render_warnings.csv（完整版 ZIP 内的 `render_warnings.csv`） 还含抽字过程的诊断，口径不同。双引擎能渲染也不能保证每一页视觉完全正确。

## 分发与复建

基础包自带 starter 和 office。完整版内 12 个包均可直接读取。安装分包时先停止工作台，在已有项目根目录解压，确认出现 `datasets/<包名>/seal.json`。若已存在同名包，先核对版本和哈希，不要覆盖。用 `python -m lab list` 查看已安装包，`python -m lab verify --deep` 核对全部已安装包。完整包有大量小文件，请使用支持 ZIP64 的工具和本地磁盘。

恢复上游文件仅适用于研究原始数据或运行上游评测器。日常跑测试无需重新下载。下面的命令按需使用，依赖版本和下载地址见[来源校验表](../config/sources.json)、`OmniDocBench.blobs` 和 `olmOCR-bench.blobs`。上游停止提供旧版本时，工具将报错，不会自动更换快照。

```sh
python -m pip install -r requirements-build.txt
# 恢复两套完整原始目录，按 LFS 或 Git blob 哈希核验全部 3,080 个文件
python -m tools.fetch omni olm
# 其余包的数据源和字体
python -m tools.fetch fonts fin pubtab xfund hand hforms real5

# 重建到空目录 rebuilt/datasets，保留现有冻结数据
python -m tools.prepare --root rebuilt/datasets omni olm fin pubtab xfund
python -m tools.special --root rebuilt/datasets real5 hforms hand handgrid
python -m tools.synth --root rebuilt/datasets
python -m tools.synth --root rebuilt/datasets --pack extended --start 16 --end 160 --long 10 50 100 500
```

程序合成需要系统命令 `pdftotext`。办公软件导出另需 `pip install -r requirements-office.txt`、LibreOffice 的 `soffice`、WeasyPrint 系统库、Noto Sans / Serif CJK SC 字体，然后执行 `python -m tools.office --root rebuilt/datasets`。不同导出器、字体、PDF 元数据或库版本会改变字节。复建目录用于审查生成过程，正式对比使用发行包的固定字节。独立复建后若需改版，应另建数据版本、重新审核并生成独立封存记录。

## 来源与使用边界

以下为数据溯源和上游声明。资料供本地评测研究，下载可用性不代表具备商用、再分发、训练或向第三方传输的授权。尤其是手写、源文档和表格裁剪，正式业务使用前请核查原始许可。不要将数据包推送至公开仓库。

| 来源 | 范围与许可提示 |
|---|---|
| [OpenDataLab / OmniDocBench](https://huggingface.co/datasets/opendatalab/OmniDocBench/tree/aa1ee96d106dbe53d0ae59474d75c6e6d9b53fec) | 完整快照。标注、原图和评测代码权利分别核查 |
| [Allen Institute for AI / olmOCR-Bench](https://huggingface.co/datasets/allenai/olmOCR-bench/tree/54a96a6fb6a2bd3b297e59869491db4d3625b711) | 数据库 ODC-By 1.0，上游说明用于研究和教育。参照 [AI2 指引](https://allenai.org/responsible-use) |
| [PaddlePaddle / Real5](https://huggingface.co/datasets/PaddlePaddle/Real5-OmniDocBench/tree/a39bf7a7ddcb523732186a08f914f0199d33bd10) | 上游 Apache-2.0，取 42 组，使用 [OmniDocBench v1.5 标注](https://huggingface.co/datasets/opendatalab/OmniDocBench/tree/91fe284bbfacfa687959ae3eb00846ca852aa907) |
| [FinTabNet_OTSL](https://huggingface.co/datasets/docling-project/FinTabNet_OTSL) · [PubTabNet_OTSL](https://huggingface.co/datasets/docling-project/PubTabNet_OTSL) | Docling Project 转换版，数据卡 license 为 other。另核查原数据集条款 |
| [Teklia / CASIA-HWDB2-line](https://huggingface.co/datasets/Teklia/CASIA-HWDB2-line) | 转换版数据卡标 MIT。涉及[原 CASIA 数据](https://nlpr.ia.ac.cn/databases/handwriting/Home.html)，原始商业授权未确认。handgrid 为裁剪行与程序表格的组合 |
| [XFUND](https://github.com/doc-analysis/XFUND) | v1.0 中文验证集，CC BY-NC-SA 4.0，含非商业及相同方式共享限制。衍生实体索引沿用该条件 |
| [Hyperbots / synthetic-handwritten-forms](https://huggingface.co/datasets/hyperbots-inc/synthetic-handwritten-forms) | CC BY 4.0，取 100 个测试表单，派生非空字段检查 |
| [Noto Sans SC](https://github.com/google/fonts/tree/main/ofl/notosanssc) · [Ma Shan Zheng](https://github.com/google/fonts/tree/main/ofl/mashanzheng) · [Noto CJK](https://github.com/notofonts/noto-cjk) | 合成数据内嵌字体子集，字体声明及主要许可文本见 [licenses](../licenses/) |

`starter` 和 `extended` 同属一套模板族，按原型 ID 隔离，未按模板彻底隔离。不要在公开包上反复调参后将成绩当作盲测。真实手绘表格、多书写者涂改、印章遮挡、跨页拆行、公式语义、关键字段归属及保密随机验收集见[补样计划](../plan.md)。
