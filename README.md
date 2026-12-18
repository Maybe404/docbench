# DocBench · 文档解析评测工作台

用同一批原件、同一份标准答案和同一种计分规则对比 PDF 文字层、OCR、版面模型、多模态模型及商业接口。网页、命令行和 CSV 使用同一份后端评分记录。没有答案的文件只展示解析结果。

**先用随包的两组样本确定评测流程。** 在 `office` 看印刷画面不变、金额却被读错的情况。在 `starter` 看双栏、错序、隐藏 OCR、扫描件和复杂表格。[预跑结果](docs/BASELINES.md)列出了实际成绩、使用范围和复现方式。

[多服务评测与 API 接入](docs/WORKBENCH.md) · [配置解析器](docs/ENGINES.md) · [双栏错序](docs/diff.png) · [数字错误](docs/digits.png) · [格位错误](docs/cells.png)

[选型实测 · 文字全对，82 个单元格只对了 1 个](docs/SELECTION.md)记录了同批合成文件与公开报表在 21 种配置下的表现，附[逐份数据](reports/paired/selection-20261218/documents.csv)和[复核说明](docs/SELECTION-REPLAY.md)。

## 从 GitHub 安装

仓库包含程序、三个合成示例和汇总报告。完整数据与运行记录单独分发。准备 64 位 Python 3.12 和 Git，将 DocBench-1.0-full.zip 保存到下载目录。在已克隆的项目根目录运行以下命令。

```sh
python3 tools/import_release.py "$HOME/Downloads/DocBench-1.0-full.zip"
sh start.sh
```

导入器核验完整 ZIP 的 SHA-256，再把 12 套测试集放入 `datasets/`，32 批结果放入 `runs/`。这两个目录均由 Git 忽略。重复导入会核对已有文件，发现冲突会停止。请在导入后运行依赖样本的自动化测试。

在 Mac 上也可直接运行 `bash setup-mac.sh`，自动克隆或快进更新 `$HOME/code/github.com/Maybe404/docbench` 并导入数据。可传入 ZIP 路径作为第一个参数。请保留原 ZIP 以备查阅上游索引。

## 本地启动

如下载的是 Git 离线包，可先用 `git clone DocBench-1.0.bundle DocBench`，再进入 DocBench 目录。它与基础 ZIP 的代码和演示数据相同，不需要 GitHub 账号。

准备 64 位 CPython 3.12。代码最低需要 Python 3.11。先解压到可写目录，建议路径简短。基础包内含程序、248 份 PDF、对应答案和可重放的本机解析结果。完整版含 12 套数据、32,569 份输入和 33,801 页。数据分包可在项目根目录解压，保留 `datasets/<包名>/` 等子目录。已安装完整版无需再装分包。

| 环境 | 项目目录内执行 |
|---|---|
| Windows | 双击 `start.cmd` 或运行 `py -3.12 start.py` |
| macOS / Linux | `sh start.sh` 或 `python3.12 start.py` |
| 自选端口 | `python start.py --port 8790` |

首次启动会在项目下创建 `.venv` 并从 pip 源安装固定版本的依赖，需要联网。之后依赖文件未变就跳过安装。浏览器打开 [本机工作台](http://127.0.0.1:8787)，关停用 Ctrl+C。若依赖损坏可用 `python start.py --install`。没有捆绑 GPU 模型，页面不引用远程脚本或字体。默认仅本机访问，勿直接代理到公网。可信团队共用同一数据区时请先查看[共享模式的权限与限制](docs/WORKBENCH.md#可信团队共享)。

如需手动安装，在项目目录执行以下命令。Windows PowerShell 可用 `.\.venv\Scripts\python.exe` 代替激活后的 `python`。

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m lab list
python -m lab verify starter office --deep
python -m lab web
```

## 第一轮建议

1. 在「运行记录」打开两批相同样本的结果，点「对比批次」。用标签切换到双栏、逆序写入或错误字符映射。点「离线复核」从已保存的原始返回重新投影、计分和核对 CSV。复核不会发起解析请求。
2. 点「新建评测」，选 `starter`、原生 PDF、纯文字 PDF、上限 0。选 PyMuPDF，保留 `sort=true`。点「添加对照服务」，选「PyMuPDF · 内容流顺序」和 PDFium。启动后各服务使用相同样本和顺序。点任一结果可切换服务核对同一页。
3. 在「逐份核对」按数字有误、内容有误或表格差异筛选。在原件区可切换 MuPDF、PDFium，在分析区分别核对逐字差异、单元格、检查条件、预测原串及答案 JSON。预览有疑问就下载原件。带图像输入的接口可按页核验实际发送的 PNG。
4. 使用 `examples/paired/` 中的 PDF 和同名 JSON 试批量上传，逐页核对后再勾选确认。也可以只传原件。上传后仍需主动选择引擎和启动任务。在「人工复核」筛选不匹配、存疑、执行异常或未计分的结果并记录判断，原分数不变。
5. 启动本地 OCR 或配好已购买的服务后，先选一张单页、一个多页文件核对原始返回、分页和字段路径，再测试完整数据。原件直传和逐页图片分别报告。详见[接入指南](docs/ENGINES.md)。

## 常用命令

以下命令在已激活的项目环境中运行。批量对比的输出必须是新目录。每份原件的原始返回、预测、误差和校验信息都保存在 `runs/`，命令行完成的任务也能在网页中查看。

```sh
# 入门集的纯文字 PDF，六种本地配置
python -m tools.matrix starter --track native --tag text-only --out reports/my-first

# 办公文档的正常版和相同画面的错误字符映射版
python -m tools.matrix office --engines mupdf mupdf_flow pdfium --out reports/office-local

# 需要扩展包。固定 99 份纯文字难例，排除专门测长文档的四份
python -m tools.matrix extended --track native --tag text-only --split test --out reports/pure-local

# 手动选择文件。ID 不可和类别筛选混用
python -m lab run starter mupdf_grid --ids s00001-native s00008-native
python -m lab run starter mupdf --track scan --seed 42 --limit 3
```

下文的 RUN_A 和 RUN_B 需替换成「运行记录」中的批次 ID。中断后先检查供应商是否已计费，恢复操作会重新处理尚未提交的原件。

```sh
python -m lab report RUN_A
python -m lab replay RUN_A
python -m lab compare RUN_A RUN_B
python -m tools.paired RUN_A RUN_B --metric full --out reports/paired-local
python -m lab pause RUN_A
python -m lab resume RUN_A
```

## 如何判断一个结果可用

- 先看输入覆盖、失败数和空输出。内容分为 `1 − CER`，会忽略空白，不能代替数字或整份通过率。严格分保留空白。表格另报格位、内容、非空格和含数字格的 F1。无分母显示「—」。
- 公开数据里的局部片段和条件不能推算全文准确率。通用解析器的表格、公式、跨页关联和阅读顺序都要单独验证。历史报告保留原始响应，核对后端映射和界面不会修改分数。
- 业务验收需另建授权、保密且独立的真实文件集。现有手写表格混合了真人手写行与程序布局。真实整页手写、涂改、印章遮挡及跨页合并仍需要补样。程序校验无法保证每一条公共转写都正确。

| 资料 | 内容 |
|---|---|
| [工作台和 API](docs/WORKBENCH.md) | 批量上传、服务对照、自动判定、人工复核、令牌和可信共享 |
| [样本清单与授权](docs/DATASETS.md) | 下载范围、输入与答案的配对、剔除记录、生成与恢复 |
| [解析器接入](docs/ENGINES.md) | MinerU、PaddleOCR、视觉模型、自定义 HTTP、命令行、离线结果 |
| [标注与质检](docs/ANNOTATION.md) | 单份上传、批量模板、双人复核、争议处理 |
| [计分与验收](docs/SCORING.md) | 分母、局部指标、容差、失败处理、配对比较、上线抽检 |
| [本地基线与已知边界](docs/BASELINES.md) | 六种真实运行配置的成绩和反例 |
| [测试与维护](docs/MAINTENANCE.md) | 目录结构、离线复核、测试、升级、排错 |
| [原始需求](REQUIREMENTS.md) · [补样计划](plan.md) | 业务目标和仍需收集的原件 |

可用 `DOCBENCH_HOME` 指向一个独立目录，数据集从其中的 `datasets/` 加载，结果写入其中的 `runs/`。可用 `DOCBENCH_CONFIG` 指向自己的 TOML 文件。建议使用绝对路径。轻量解析器只读取 PDF 文字层。模型和外部命令都需显式确认，密钥通过环境变量传入，scantext-pp 和 MinerU 官方云也支持[本机受限文件](docs/ENGINES.md#专用服务)。原件、模型返回和报告可能包含敏感信息，请限制本机目录访问权限并核查数据授权。
