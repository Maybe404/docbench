# DocBench 工作台与评测 API

用同一组样本比较多个解析服务，查看每份输出与标注的具体差异，再把需要判断的结果分给人工复核。网页和 API 共用后端保存的 `db-1.0` 分数。复核规则 `review-1` 单独记录。

## 跑第一次对照

在项目根目录启动 `sh start.sh`，打开[工作台](http://127.0.0.1:8787/)。停止时先暂停正在执行的评测，等待界面显示暂停或完成，再在启动终端按 Ctrl+C。重启用同一命令。

1. 打开「数据集」，在 `starter` 勾选 `s00000-native`、`s00000-scan`、`s00000-wrong-ocr` 和 `s00001-native`，点「测试已选 4 份」。只选一条即可单份运行。也可以在「新建评测」按类别、标签、划分和上限取样，0 表示不限制。
2. 保留 PyMuPDF，添加「PyMuPDF · 表格线检测」和 PDFium。核对文件数、页数、服务和参数，点「开始评测」。一组支持 1 至 16 项服务配置。同一服务可对照不同参数，完全重复的配置会被拒绝。JSON 参数整体替换默认值。
3. 「服务对照」上方按服务汇总。下方每行一份文件，可切换自动判定、内容、严格文本、数字、单元格 F1 等适用指标。点服务名称看单项报告、分母、离线复核和导出。只有一项服务的网页任务直接进入报告。
4. 点一个结果查看原件、标准答案、差异和原始返回。切换服务可继续看同一页。两路文字相同仍可能都读错隐藏的文字层。核对表格时注意行列位置、跨度和数字归属。
5. 在「人工复核」中查看证据，记录结论及依据。侧栏数字按最新有报告的任务统计，包含同一对照组的各服务。切换到「所有运行」可查历史未处理项。每个服务对每个样本计一条。

**小样本先核对解析协议。** 上述四份专门包含难例。扫描 PDF 在文字层解析器下可能为空，普通文本输出也可能遗漏表格结构。此组适合检查接口和判定，不能据此估计生产准确率。

## 上传原件与答案

点「上传文件」或使用 `POST /api/uploads`。每次建立一个新的 `user-*` 数据集，保留原名和内容摘要。上传本身不会调用解析服务。一次可提交 1 至 50 份 PDF、JPG 或 PNG，每个原件不超过 64 MiB，每份答案不超过 8 MiB，含 multipart 开销的整个请求不超过 75 MiB。

| 组合 | 处理方式 |
|---|---|
| `A.pdf` 和 `A.json` | JSON 的 `input_sha256` 必须等于原件 SHA-256，接受 `full` 或 `tables`。参见[带合并格的样例](../examples/paired/s00001-native.json) |
| `B.pdf` 和 `B.txt` | UTF-8 全文，分页符为 U+000C，页数须与原件相等。TXT 无原件摘要，请逐页核对 |
| 只有 `C.png` | 可解析、对照和人工复核，无标准答案时不计算准确率。文字层 PDF 引擎不接受图片 |

批量按去掉扩展名后的文件名配对，统一 Unicode NFC 并忽略大小写，不能靠选择顺序配对。仅一份原件和一份答案时允许文件名不同。允许部分文件没有答案。重复主文件名、同批重复内容、孤立答案、哈希错误或格式无效会使本次导入整体失败。附答案时需明确确认已核对。系统能核对文件绑定与格式，无法证明人工准备的文本或表头语义都正确。

## 登记解析服务

在本机「解析服务 → 添加自定义接口」填写名称、版本、同步 POST 地址和响应路径。登记不会探测地址。远程用 HTTPS，本机回环地址可用 HTTP。网址中不要带凭证、查询参数或片段。

| 服务约定 | 界面填写 |
|---|---|
| multipart 文件上传，返回 `{"data":{"text":"正文"}}` | 文件字段 `file`，结果路径 `data.text`，内容格式 `text` |
| JSON 包含 `data.pages`，每页形如 `{"number":1,"content":"正文"}` | 结果路径 `data.pages`，页内文字路径 `content` |
| JSON 包含 `data.pages`，每页有 `number`、`text`、`tables` | 保留结构，页内文字路径留空。表格格式见[标注指南](ANNOTATION.md) |
| 直接返回 UTF-8 文本 | 响应格式选纯文本。多页文件只有一段文本时，无法核验逐页对应 |

也可用 Base64 JSON 或二进制原件。默认不附凭证。选 Bearer 或 X-API-Key 后，系统生成专属环境变量名，在「解析服务」可见。由启动进程的环境注入对应值并重启。服务密钥与 DocBench 工作区令牌是两种不同的凭证，切勿填入页面、参数、代码或网址。接口参数和网址会留在任务快照中。

高级映射、按页发送 PNG、MinerU、PaddleOCR、视觉模型、命令行及离线预测见[引擎接入指南](ENGINES.md)。仅返回同步 HTTP 200 且符合映射的响应可解析。对只有网页的产品，可先[导出输入并导回离线预测](ENGINES.md#示例二离线推理)，需要先把厂商结果转换成项目接受的格式。工作台不会自动代操作第三方网站。

## 如何解读提醒

自动判定读取后端的原始计数和警告，界面显示的百分数只做格式化。只有存在相应标注的项目才参与计算，参见[计分与验收](SCORING.md)。

| 自动判定 | 何时出现 | 如何处理 |
|---|---|---|
| 标注符合 `matched` | 已标范围内的可执行检查通过，未发现相关警告。全文还要求逐页严格文本和已标结构均符合 | 可在「全部」中抽检 |
| 不匹配 `mismatch` | 数字、正文、顺序、页、表格或检查条件有明确差异 | 查原件、答案、接口原串和投影，定位差异来自哪一环 |
| 存疑 `uncertain` | 主要检查通过但严格文本不同、分页无法确认、有投影告警或仅部分条件可执行 | 看严格差异，核实空白、版式和原始返回 |
| 执行异常 `failed` | 空结果、超时或解析失败 | 区分无文字层和真正报错。适用的标注仍按空预测参与评分 |
| 未计分 `unscored` | 成功取得结果，但无答案或没有可执行条件 | 比较输出或人工查看，不能从多路一致推断正确 |

后四类默认进入待复核。执行状态优先，无答案的空结果仍提示空结果，且不会产生可用的准确率。表格以页、表序、行列锚点、跨度和文字匹配。表头语义、跨页归属、坐标、嵌套关系等没有标注的部分不能据此验收。局部或条件通过也只适用于已检查项。

人工选择「确认可接受」或「确认有误」会移入已复核。「仍存疑」和「重新打开」保留在待复核。记录存在 `review/<run>.json`，带原评分记录摘要、时间、规则版本和递增修订号，保留历次意见。提交时若有人先保存了新的意见，重新打开样本再核对。人工意见不改写答案、自动分数、历史报告或 CSV。离线复核 `replay` 则从已存原始输出重新映射并复算，不发起模型请求。

## 从程序调用

项目内运行 `.venv/bin/python -m lab api-key` 可一次性创建 `private/docbench-api.key`。命令只显示路径，重复执行不覆盖。Unix 上文件不得对组和其他用户开放读取。也可由运行环境提供 `DOCBENCH_API_TOKEN`，设定后优先使用该值。客户端通过 `Authorization: Bearer <token>` 调用，网页源码、OpenAPI、示例和 URL 均不含实际令牌。切勿将令牌放入查询串或提交到 Git。

[示例客户端](../examples/workbench_api.py) 只需要 `httpx`，默认读取本机工作区的令牌。其它计算机应设置工作区令牌环境变量并指定可信的 `--url https://...`。在工作台「API 接入」可复制短版 Python 示例或下载 [OpenAPI JSON](http://127.0.0.1:8787/api/openapi.json)。

```sh
.venv/bin/python examples/workbench_api.py --pack starter --ids s00001-native --engines mupdf_grid
.venv/bin/python examples/workbench_api.py --pack starter --limit 5 --engines mupdf mupdf_grid pdfium
```

### 调用顺序

1. `GET /api/init` 读取 `packs`、`engines` 和 `history`。仅从已开放的引擎中取 `id`、`revision`、`params` 和 `timeout`。服务配置发生变化时重新读取并核对。
2. 选已有数据集，或用 `POST /api/uploads` 先创建一套。上传采用 `multipart/form-data`，每个原件重复字段 `files`，每份可选答案重复 `answers`。确认过答案时附 `reviewed=true`，可传 `title` 和 `track`。返回 `{"pack":"user-…"}`。
3. `POST /api/select` 预检，确认数量、格式、页数和 `selection` 摘要。传 `{"pack":"starter","ids":["s00001-native"]}` 可以单测。或使用 `{"pack":"starter","track":"native","limit":5,"seed":42}` 抽样，可选 `tag` 和 `split`。明确指定 `ids` 时不得再按类别、标签、划分或上限筛选。
4. `POST /api/batches` 重复相同选择条件，附上 `expected_selection` 和 `targets`。以下占位值须替换为上述接口的实际返回。`timeout` 单位为秒。允许同一配置改参数做对照。所有服务先校验配置及样本摘要，再依次执行。
5. 记录回包中的 `batch` 和 `runs`。`GET /api/batches/{batch}` 轮询状态，`queued`、`validating`、`running` 为执行中。全部为 `completed` 后再比较完整报告。`paused` 只覆盖已提交部分，`interrupted` 为中断或尚未执行，`invalid` 需查明原因后新建。可以直接打开 `/#batch/{batch}`。
6. `GET /api/batches/{batch}/samples?page=1` 查看逐份对照，`GET /api/review?batch={batch}` 读取待复核记录。两者都支持 `query` 和从 1 开始的 `page`，每页 25 条。复核列表可按 `stage=pending|resolved|all`、`verdict` 和 `run` 筛选。`overview=true` 仅要汇总。

```json
{
  "pack": "starter",
  "ids": ["s00001-native"],
  "expected_selection": "<selection>",
  "targets": [
    {"engine": "mupdf", "revision": "<mupdf.revision>", "params": {"sort": true}, "timeout": 120},
    {"engine": "pdfium", "revision": "<pdfium.revision>", "params": {}, "timeout": 120}
  ],
  "allow": false
}
```

### 查看、复核与导出

| 接口 | 含义 |
|---|---|
| `GET /api/runs/{run}/report` | 返回分组结果、分子、分母和分数。无适用分母的指标为 `null` |
| `GET /api/runs/{run}/sample/{uid}` | 取预测、答案、评测证据、`review.revision` 和同组可切换的 `peers` |
| `POST /api/runs/{run}/review/{uid}` | 例 `{"action":"reject","note":"合计少负号","revision":0}`。提交当前修订号。动作可选 `accept`、`reject`、`unsure`、`reopen` |
| `GET /api/runs/{run}/export/{filename}` | 文件名可用 `report.json`、`rows.json`、`results.csv` 或 `plan.json`。原始分数以 JSON 和 CSV 为准 |
| `POST /api/runs/{run}/replay` | 请求体 `{}`，从既有结果复算，成功返回核对的文件数 |
| `POST /api/runs/{run}/pause` | 请求体 `{}`。向正在执行的任务请求暂停，同一组后续项也停止排队 |
| `POST /api/batches/{batch}/resume` | 仅继续未完成项，须核对当前环境、目标和费用，再提交 `{"allow":true}` 或纯本地的 `{"allow":false}` |

单实例同一时刻执行一个任务组或回放。提交冲突、选择变化、配置变化和过期修订返回 400，参数结构有误返回 422，认证或访问被拒绝返回 401 或 403。POST 必须携带 Content-Length，缺失或超过限制返回 413。遇到超时或网络断开，先查历史运行和服务商记录。创建任务不是幂等操作，不要自动重发。外部服务连续三份失败、超时或空结果且该服务尚有剩余输入时，任务暂停。恢复不会自动重测已提交记录。

## 可信团队共享

默认进程仅监听 `127.0.0.1`。本机无认证的浏览器是操作员，可查看文件、在页面登记服务和启动配置好的任务。本机凭证面向脚本调用，不能把同机不同进程隔离开。**不要把默认本机模式直接代理出去。**

若团队成员可以互相查看原件、答案、接口响应和历史报告，并可共同启动评测、暂停任务和提交意见，管理员可按以下方式准备独立实例。当前没有按账号隔离数据、个人权限或作者身份认证。

1. 用单独的 `DOCBENCH_HOME` 存放可分享的数据和运行记录。不要让团队实例直接指向个人历史目录。仅放入确认可共享的样本。需要的 HTTP 服务可先本机登记，或通过 `DOCBENCH_CONFIG` 指向独立 TOML。
2. 给服务进程设置 `DOCBENCH_SHARED_ORIGIN`，值为外部访问的完整 HTTPS 源，如 `https://docbench.example.org`，带非默认端口时必须写端口。设置独立、随机的 `DOCBENCH_API_TOKEN`，32 至 256 个不含空格的可打印 ASCII 字符。共享模式不会使用本机令牌文件。重启进程。
3. 只让可信网络中的 HTTPS 反向代理连接本机端口。代理须保留外部 Host（含非默认端口）、Origin、Authorization、X-DocBench 和请求长度，禁止缓存原件及响应。使用单个服务进程，保持路径在站点根目录。客户端访问配置的 HTTPS 域名。浏览器 Basic 用户名为 `docbench`，密码为工作区令牌。API 使用同一令牌做 Bearer 认证。
4. 共享页面及 Bearer 默认可用本地 PDF 解析器。额外的 HTTP 服务须由管理员通过 `DOCBENCH_SHARED_ENGINES` 逐个列明 ID，用逗号分隔，并在每次启动或恢复时明确 `allow=true`。限制的是可运行服务，不会隐藏工作区内已经产生的报告。共享方无权登记 URL、执行命令或运行离线文件适配器。
5. 先用合成样本验证未登录时页面和文件均被拒绝，已登录时只见获准服务，提交和下载能完成。需要互相隔离时使用不同进程、工作目录、域名及令牌。未部署身份管理、配额和不可信文件隔离前，不宜用作公共上传服务。

备份时将 `datasets/`、`runs/` 和 `review/` 一起保存。`private/` 含本机服务配置和可能存在的工作区凭证，应单独保护。以上目录默认由项目 Git 忽略。

## 错误案例

在本机进入 `#cases`，按渠道、原文件、场景、判定或关键词筛选。同页可以切换服务，左侧保留原页，右侧允许切到合并后的输出页。悬停单元格查看行、列和跨度。页码为 PDF 物理页，输出页码为本次提交片段内的相对页码。

仅本机操作员可读取 `private/cases.json`。每项记录包含 `run, pack, uid, sha256, num, page, engine, file, type, level, expected, note`。其中 num 是片段中的页号，page 是原文件中的页号。切换渠道时要求同一个输入 ID，展示结果前检查输入摘要。记录、原件和评测结果均保留在工作区，未同步到公共仓库。案例来自定向检查，不代表各服务总体错误率。
