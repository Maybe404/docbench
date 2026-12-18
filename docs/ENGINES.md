# 接入解析服务与调参

## 哪些可以直接运行

常见同步 HTTP 服务可在本机「解析服务 → 添加自定义接口」登记，见[工作台接入示例](WORKBENCH.md#登记解析服务)。页面配置写入当前工作区的 `private/docbench-services.json`。需要校验业务成功码、配置页码路径或对接专用协议时使用下文的 TOML。

配置文件为 [config/engines.toml](../config/engines.toml)。复制一个小节并改名即可同时保留多套参数。建议将自己的版本放在 `config/engines.local.toml`，设置 `DOCBENCH_CONFIG` 后启动。文件需 UTF-8。任务开始时冻结配置、原件和答案哈希、评分代码和主要依赖版本。运行期间修改文件不会改变该批次。网页改参数只影响新批次，参数 JSON 整体替换该引擎的 `params`。

| 配置名 | 方式 | 输入和输出 |
|---|---|---|
| `mupdf` / `mupdf_flow` | PyMuPDF，sort 为 true / false | PDF 文字层，分别按页面几何或内容流抽取 |
| `mupdf_grid` | PyMuPDF，额外调用 find_tables | PDF 文字层与矢量表格。用实际单元格边界推断跨度，策略可选 lines、lines_strict、text |
| `pypdf` / `pypdf_layout` | pypdf，plain / layout | PDF 文字层，后者尝试保留间距 |
| `pdfium` | pypdfium2 的 get_text_bounded | PDF 文字层 |
| `offline` | 导入已经生成的预测 | 校验原件哈希与 ID 后重算，适合异步任务和复杂供应商 SDK |
| `command` | 操作员自定义命令 | 本机独立程序，模板见后文 |

前六种配置均在此版实际运行，读取文字层时不会调用 OCR。纯图片 PDF 若无文字层返回空值，按未命中处理。直接传 JPG / PNG 给 PDF 专用引擎会在启动前被拒绝。

## OCR 和多模态引擎

下表描述本项目实际实现和模拟验证的协议。端口是可编辑示例。请核对你部署的服务说明、版本、模型名和响应样例，尤其是页数限制与空白页处理。未在构建环境安装这些模型或访问实际供应商。

| 配置名 | 发送 | 取值 |
|---|---|---|
| `mineru` | 兼容旧版 `POST /file_parse`，multipart 的 `files`，请求 Markdown 且关闭图片与 ZIP | 唯一 `results.*.md_content`，按 Markdown 投影 |
| `mineru_zip` | 兼容同步 `POST /v1/file_parse`，multipart 的 `file`，`output_formats=default` | 仅接收 HTTP 200 下 ZIP 根目录唯一 `markdown.md`。收到 202 立即标为未完成，保留响应，不自动查询或重新提交 |
| `ppocr` | PaddleX 风格 `/ocr`，JSON 的 `file` 为 Base64，`fileType` 为 0 表示 PDF、1 表示图像 | `result.ocrResults[].prunedResult.rec_texts` 按返回顺序用换行拼接。保留原响应，未从框坐标猜表格 |
| `structure` / `paddle_vl` | PP-StructureV3 / PaddleOCR-VL 的 `/layout-parsing` | `result.layoutParsingResults[].markdown.text` 按页投影 |
| `vision` | OpenAI 兼容 Chat Completions，每页一张 PNG，非流式、无历史上下文 | 唯一 `choices[0].message.content` 字符串，要求 finish_reason 为 stop 且无 refusal。保存 usage、模型名和输入 PNG 哈希 |
| `custom` | 已购买的接口，multipart、Base64 JSON、二进制直传 | 同步 JSON 可配置路径，也可读取纯文本 |

接口参考 [MinerU](https://github.com/opendatalab/MinerU)、[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)、[PaddleX](https://github.com/PaddlePaddle/PaddleX)。各分支的返回协议可能不同。没有专用适配器时，遇到异步、签名、文件 URL、多阶段任务或 Responses API，请通过外部适配脚本或离线预测接入，不要直接把任务 ID 当作答案。

### 专用服务

仅在确认文档授权、服务地址与费用后提交。每个配置会独立发送原件。密钥优先读环境变量，未设置时读 DocBench 工作目录下的专用文件。文件仅含一行密钥，macOS 和 Linux 上权限设为 `0600`。请勿共享 `private/`。工作台显示“已配置”仅表示有凭证。共享实例仍需单独放行服务 ID。

**scantext-pp** 使用 `SCANTEXT_API_KEY` 或 `private/scantext.token`。在 `private/scantext.url` 写入完整同步地址，默认指向本机 12911 端口。建议 HTTPS。显式指定 RFC 1918 内网 IPv4 的 HTTP 地址和固定路径时，文件和凭证以明文发送。每份最多 10 页，超过时整批拒绝，不截取前 10 页。

- `scantext_auto` 通过 `POST /api/v1/parse/sync` 上传 file，按页、块顺序读取纯文本。结构化表格保留合并跨度，跳过被覆盖的占位格。降级和缺失结构会提示复核。原始响应保留路径和来源，默认关闭逐字坐标。
- `scantext_vl` 使用同一接口的 `vl_native`，按页读取 PaddleOCR-VL 的 Markdown。与自动路由比较时要考虑两者输出格式的差异。

**[MinerU 官方 v4](https://mineru.net/apiManage/docs)** 使用 `MINERU_API_TOKEN` 或 `private/mineru.token`。每份最多 200 页、200 MB。每个文件独立调用 `POST /api/v4/file-urls/batch`，PUT 至签名地址，轮询 `GET /api/v4/extract-results/batch/{batch_id}` 后下载结果。只有官方 API 收到 Bearer。存储域名按文档限制，域名变化、文件标识不符、ZIP 超过 32 MiB 或 full.md 不唯一均会失败。超时后云端可能仍在处理，重跑前先核对官方任务和额度。

| 对照场景 | VLM | Pipeline |
|---|---|---|
| 原生 PDF，is_ocr=false | `mineru_cloud_vlm` | `mineru_cloud_pipeline` |
| 扫描、混合页、错误字符映射，is_ocr=true | `mineru_cloud_vlm_ocr` | `mineru_cloud_pipeline_ocr` |

两组默认启用表格与公式，语言 ch。固定同一批样本，横向比较模型，纵向比较 OCR 开关。开关记录的是提交参数，云端实际路由不可见。VLM 的公式开关只影响行内公式。API 版本不锁定模型权重。按原生、扫描、双栏、合并表头、数字与公式分别看错误，公式转录分数不代表数学等价。

[官方输出](https://opendatalab.github.io/MinerU/reference/output_files/)优先按 layout.json 核对物理页序和空页，按 *_content_list.json 的 page_idx 分页投影。保留分页块和 full.md，拒绝重号、越界、非空页缺块或只有一份分页文件。旧记录及仅有 full.md 的结果沿用全文投影，多页不推断页界。批次号、原件和 ZIP 摘要可用于核对来源，离线回放不请求云端。

上游可能把续表合并到首页，后续页留下空表块。遇到这种情况，保留原始归属并标记缺失内容，不靠答案反推行号。图片路径、图题不能证明识别了节点与边或图表序列。

### Magpie 的四条视觉模型路线

共用本机 `http://127.0.0.1:3425/v1/chat/completions`。凭证由 `DOCBENCH_MAGPIE_TOKEN` 或 `private/magpie.token` 提供，只能发往这个地址。网关可能继续转发到外部计费服务。首次运行前确认上游权限和原件的对外授权。

| 工作台配置 | 请求中的 model |
|---|---|
| `magpie_qwen4` | `syncotech-flash/Qwen/Qwen4-35B-A3B` |
| `magpie_qwen38_flash_next` | `syncotech-flash/Qwen/Qwen3.8-Flash-Next-FP8` |
| `magpie_qwen38_27b` | `syncotech-flash/Qwen3.8-27B-h100-weekly` |
| `magpie_deepseek_v41_flash` | `syncotech-flash/DeepSeek/DeepSeek-V4.1-Flash-1017` |

四路均把 PDF 渲染为 160 DPI 图像逐页转录，使用相同提示词、temperature 0、max_tokens 8192 和 Markdown 投影。通过 `sent_png_sha256` 核对实际发出的图片。这里的名称标识网关路由，服务端实际权重与推理参数可能变化。空白页仍要返回字符串。`null`、截断、拒答均会导致该份失败。详见[选型实测](SELECTION.md)中的单页对照。

### WPS 转换与离线评测

`wps_json` 读取 [WPS PDF 转文档](https://open.wps.cn/documents/app-integration-dev/docs-center/convert/api-docs/ocr/pdf-to-docs)返回的 JSON。按原页号及原始行次序读文字，保留行框，不推断单元格。仅在尺寸、裁剪和旋转可核实时将框换算为 PDF 页面坐标。

`wps_docx` 提取 Word 正文、表格、`gridSpan`、`vMerge` 和单元格明确声明的灰白底色。表格按行展开成文本，另保留结构。分节边界可以辅助定位，字体或编辑软件会影响实际分页。多页存在显式分页冲突、分节数不符时只保留文档级内容，不猜页码。嵌套表、旧版横向合并、跨度冲突会报错。没有证据的样式、图层与页眉页脚不充当业务结构。

工作台的两项均是**离线读取**。新样本先用 `tools.wps` 采集一次，后续比较不必再次提交。输入清单为 JSON 数组，每行含 `pack`、`id`、`input`、`input_sha256` 和正整数 `pages`。`input` 为与清单同目录的 PDF 文件名。工具会检查内容摘要。认证读取进程环境中的 `WPS_ACCESS_TOKEN` 或 `WPS_APP_ID` 与 `WPS_APP_SECRET`，不自动执行 .env 文件。

只有明确获准向 WPS 提交的 PDF 才能用 `--submit-urls`。该选项指向私有 JSON 文件，内容为输入摘要到短时 HTTPS 链接的映射。链接要便于服务匿名拉取，仅提供对应原件，转换后立即关闭。不要发布目录、答案、配置或采购材料。可用 `--format json` 或 `--format docx` 限定一路，省略时处理两路。提交可能产生费用，参见[官方计价](https://open.wps.cn/documents/app-integration-dev/docs-center/price/detail)。

```sh
# 已有本机转换缓存时，以下命令不向 WPS 发起请求
.venv/bin/python -m tools.wps private/wps/cohort/inputs.json
.venv/bin/python -m lab run complex300 wps_json --ids s00076-tilt s00087-photo
.venv/bin/python -m lab run complex300 wps_docx --ids s00076-tilt s00087-photo
```

任务状态与原始文件按内容摘要和格式存入 `private/wps/cache/v7-default`。已有提交只[查询原任务](https://open.wps.cn/documents/app-integration-dev/docs-center/convert/api-docs/ocr/to-docs-status)，未确认提交或失败不会自动重发。成功的离线文件含原始内容、其摘要和可重复生成的投影，存入 `predictions/<引擎>/<数据集>/`。失败另记 `.failed.json`，转换工具会以非零状态退出并报告失败项。保留这些记录参与评测。只有导入和回放的耗时会显示在通用批次报告中，供应商实际耗时另查采集记录。

### 两种测试方式

- **原件直传**能验证文字层、自动分流、拆页和端到端效果。默认每份请求一次。若接口只返回一整段 Markdown，多页文件可评全文编辑距离，不能定位到页的表格不会被判为匹配，整份通过也不能成立。
- **统一页面图**用于比较同样看到页面图时的识别表现。使用 `mineru_pages`、`ppocr_pages`，或给原件类 HTTP 引擎添加参数 `docbench_page_dpi = 160`。该参数只在本地使用，不会发送给服务商。每页恰好返回一个结果，按原页顺序组合。视觉模型使用自身的 `dpi`。同一 DPI 时采用同一渲染代码，可检查 `sent_png_sha256`。JPG / PNG 保持原始像素量，按 EXIF 方向展开，透明处合成白底。PDF 使用 MuPDF。两种方式应分别报告。整份提交优先观察端到端准确性，逐页模式便于定位单页差错。

单页图像上限 4,000 万像素。大于该值会失败，不静默缩小。超时限制覆盖**整份文档**，包含逐页请求，建议先用小样本估算。第 n 页异常会导致该份按失败计，已取得的原始响应仍可查阅。一个 500 页文件可能产生 500 次请求，调参期间请限制抽样范围。

### 运行示例

```sh
# 先确认本机服务确实监听了对应端口
python -m lab run starter ppocr_pages --ids s00000-scan --allow-external
python -m lab run starter mineru --ids s00008-native --allow-external
python -m tools.matrix starter --track scan --limit 5 --seed 42 --engines mineru_pages ppocr_pages vision --allow-external --out reports/scan-pilot
```

视觉配置中的模型名是占位符。改为实际可用模型和版本，设置合适的 token 上限，按服务商要求用 `max_tokens` 或 `max_completion_tokens`。不支持 temperature 的接口请删除该参数。建议要求模型逐字转录、保留数字与标点、复杂表格用 HTML、空白格保留。固定提示词并至少重复测试关键样本，温度 0 也可能有随机差异。

## 示例一　供应商按页返回 JSON

假设供应商成功时返回以下数据。这里只演示字段路径，不包含密钥。

```json
{"code":0,"data":{"pages":[{"page":0,"markdown":"## 标题"},{"page":1,"markdown":"第 2 页"}]}}
```

```toml
[engines.vendor]
kind = "custom"
label = "采购接口 A"
version = "请换成供应商实际版本"
url = "https://example.invalid/v1/parse"
timeout = 240
key_env = "DOC_VENDOR_KEY"
key_header = "Authorization"
key_prefix = "Bearer "
transport = "multipart"
file_field = "document"
success_path = "code"
success_value = 0
result_path = "data.pages"
page_path = "markdown"
page_number_path = "page"
page_base = 0
format = "markdown"
params = { language = "zh", table = true }
```

- `success_path` 与 `success_value` 成对提供，类型和值都必须匹配。业务状态码不是 HTTP 状态码，强烈建议明确指定。使用 `X-API-Key` 时通常改 `key_header` 并把 `key_prefix` 设为空串。
- 路径按点号分段，数组下标从 0 开始。全文返回可只写 `result_path = "data.text"`。分页结果可直接给字符串数组，或以 `page_path` 从每页记录取字符串。若接口提供页码，请配置 `page_number_path` 及起始值 0 或 1，乱序、重复和跳号均拒绝。没有显式页码时只能按数组位置解释。
- `transport = "base64"` 将原件 Base64 放进 `file_field` 对应的 JSON 字段。二进制上传用 `transport = "binary"` 且不附加业务参数。响应为纯 UTF-8 时设置 `plain_response = true` 并删除所有 JSON 路径和状态字段。纯文本结果必须用 `format = "text"`，避免被当成标记解析。
- 若 `data.pages` 已经是 `[{"number":1,"text":"…","tables":[…]}]`，删掉 `page_path`，返回逐页结构。表格格式见[标注指南](ANNOTATION.md)。只有声明的 Markdown、HTML 才会尝试表格投影。

密钥由启动进程的环境变量提供。可用系统凭证管理器或在本地终端临时设置。不要把密钥贴进网页、TOML、命令参数、网址或样本。除下文 scantext-pp 的专用内网配置外，携带凭证的普通 HTTP 仅限本机。内网无密钥服务若确有需要可在 TOML 明确设置 `allow_insecure_lan = true`。默认关闭跟随重定向和继承系统代理。服务端、文档和响应均需来自可信环境。

## 示例二　离线推理

```sh
python -m tools.exchange inputs starter local-input --track native --tag text-only --limit 3 --seed 42
```

导出目录包含原件和 `inputs.json`，不会导出答案。文件内容仍可能含个人数据，ID 也可能提示任务类型。外部程序只能读取原件，不应读取答案。将每条预测写为 `predictions/starter/<id>.json`，带上对应清单的真实输入哈希。

```json
{"id":"s00000-native","input_sha256":"填入 inputs.json 中的 64 位十六进制值","pages":[{"number":1,"text":"解析得到的文字"}]}
```

`pages` 和 `text` 二选一，后者表示未分页的全文。答案中的 `scope`、`original` 等字段不能出现在预测根对象。不同模型可复制 offline 配置并修改 folder、version、format。再按完全相同的筛选和种子运行。

```sh
python -m lab run starter offline --track native --tag text-only --limit 3 --seed 42
```

## 示例三　本地命令

```toml
[engines.my_cli]
kind = "command"
label = "我的本地解析程序"
version = "2026-12"
format = "text"
timeout = 120
argv = ["/absolute/path/to/python", "/absolute/path/to/examples/local_adapter.py", "{input}", "{output}", "{params}"]
params = {extraction_mode = "plain"}
```

将前两个路径换为可执行文件和脚本的绝对路径。Windows 路径可用 TOML 单引号。三处占位符须单独占一个参数。每次在独立临时目录运行一份，输入文件名统一为 input.pdf、input.jpg 或 input.png，配置写入 params.json。示例脚本 [local_adapter.py](../examples/local_adapter.py) 调用 pypdf。输出到 output.json，内容为 `{"pages":["第一页","第二页"]}` 或规范逐页对象。命令以当前用户权限运行，不经过 shell，仍须信任命令及其环境。耗时包含程序启动，模型冷启动影响较大时优先使用常驻 HTTP 服务。

## 成本与失败

使用 HTTP 和本地命令均需在网页确认或使用 `--allow-external`。单个响应体上限 32 MiB，整份原始响应累计 256 MiB。只有同步 HTTP 200 被映射为结果。连续三份失败、超时或空结果时，外部批次会暂停。没有自动付费重试。收到 202、连接中断、超时或用户强制终止时，服务端仍可能已受理或扣费。先从原始响应检查任务号，再根据供应商记录决定是否重新提交。已提交到本机的条目不会在恢复时重复。项目不读取账单，模型提供的 usage 仅供估算，实际金额以供方为准。
