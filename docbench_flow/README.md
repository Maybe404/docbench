# DocBench Flow

这是 DocBench 的独立流程实验目录。它把 PaddleOCR-VL-1.8、MinerU VLM 和 Qwen4 作为三个证据来源，而不是把其中一个结果直接当成最终答案。当前版本是可回放的流程原型，不宣称已经达到通用 100% 准确率。

## 处理原则

1. 三路保留原始响应、分页、哈希、配置指纹和候选结果。视觉引擎按页调用，单页失败不会丢弃同一文档的其他成功页。
2. 先做确定性检查，再做候选选择。检查包括页数、空页、控制字符、数字序列、表格格位、合并跨度和空洞。空表、坏坐标和超大网格不参与结构选择。
3. 数字、表头路径、页码或表格结构冲突时只标记 `review`，不把一个候选的内容拼进另一个候选。
4. 当前默认优先 PaddleOCR-VL-1.8。它截断、缺表或结构异常时才回退到可用的 MinerU/Qwen 证据。Qwen4 作为逐页复核证据，不能因为“多数”就覆盖原页出处。
5. 最终输出必须携带 `selected`、`reviews` 和所有候选的存档目录，方便人工复核和离线回放。

视觉表格协议使用 HTML `rowspan`/`colspan`。Markdown 表格无法表达合并跨度，不能作为复杂表格的结构证据。Paddle 的空白单元格要求使用空的 `td/th`，禁止连续输出 `□` 等视觉占位符。首轮调用失败时只对该页使用一次紧凑提示词重试，仍失败则保留空页和错误原因。

## 启动

```bash
PYTHONPATH=. .venv/bin/python -m docbench_flow serve --port 8899
```

浏览器打开 `http://127.0.0.1:8899/`。接口为 `POST /v1/documents`、`GET /v1/runs/{id}` 和 `GET /v1/runs/{id}/review`。任务状态写入 `runs/tasks.sqlite3`，进程重启后会把 `queued/running` 任务重新排队。上传可带 `Idempotency-Key`，重复提交会复用原任务。

判官只读取已保存的候选和原件截图，不读取标准答案。可以在 API 中提交判官任务：

```bash
curl -X POST http://127.0.0.1:8899/v1/runs/<run_id>/judge
```

离线批次使用 `PYTHONPATH=. .venv/bin/python -m docbench_flow.judge <run_dir>`。判官的匿名标签映射、原始回执、模型配置指纹和解析后的建议保存在该批次的 `judge/` 目录。

独立盲测使用：

```bash
PYTHONPATH=. .venv/bin/python -m docbench_flow.blind freeze
PYTHONPATH=. .venv/bin/python -m docbench_flow.blind run
# 离线重算已有判官记录，不会联网
PYTHONPATH=. .venv/bin/python -m docbench_flow.blind score
# 只有明确需要补判时才允许调用判官接口
PYTHONPATH=. .venv/bin/python -m docbench_flow.blind score --with-judge
```

盲测清单冻结在 `docbench_flow/blind/v1/manifest.json`，答案单独保存在本机的 `answer-key.json`，不会发送给任何解析器或判官。报告会分别统计每页和每项检查的救回、误改、保持正确、保持错误以及判官要求复核的比例。

### 来源独立 v2 盲测

v2 使用 `docbench_flow.independent_batch`，从 `starter` 和 `office` 两个未参与 v1 的数据包中各选 15 个 full-scope PDF。每个 source group 只选一个文件，并排除 `complex300`、`pdf100`、`ledger30` 以及 v1 的 ID、group 和标准答案哈希。标准答案保存在本机，不会发送给三路解析器或判官。

```bash
PYTHONPATH=. .venv/bin/python -m docbench_flow.independent_batch freeze
# 真实调用三路解析器，失败尝试保留并使用新的 run ID 重试
PYTHONPATH=. .venv/bin/python -m docbench_flow.independent_batch run --no-judge
# 只用已有候选和判官回执离线重算，不联网
PYTHONPATH=. .venv/bin/python -m docbench_flow.independent_batch score --no-judge
# 明确需要判官时，才调用已保存候选对应的逐页判官
PYTHONPATH=. .venv/bin/python -m docbench_flow.independent_batch score
```

v2 报告额外记录自动放行后的残错率、复核率、救回和误改、分层统计、请求数、耗时、token、原始响应大小和价格可核验状态。没有官方价格时只报告可审计的成本代理，不臆造金额。

### 多格式来源独立 v3 盲测

v3 扩展到真实图片输入和不同模型判官，覆盖 `real5` 真实扫描/拍照、`hand` 手写、`omni` 图表与复杂版面、`pubtab` 公共表格、`fin` 财报表格和 `hforms` 表单。每个 source group 只选一份，排除历史盲测和已用数据的 ID、group、truth hash。Pipeline 会把 JPG/PNG 无损嵌入临时 PDF，同时在结果中保留原始格式和原始 SHA-256。

```bash
PYTHONPATH=. .venv/bin/python -m docbench_flow.independent_v3 freeze
PYTHONPATH=. .venv/bin/python -m docbench_flow.independent_v3 run --no-judge
# 使用不同于候选 Qwen4 的 DeepSeek-V4.1-Flash 判官
PYTHONPATH=. .venv/bin/python -m docbench_flow.independent_v3 score
```

v3 的判官通过 `--engine` 也可以单独运行。没有核验价格时，报告仍只记录请求数、耗时、token 和原始响应大小。

## 运行离线 130 份回放

```bash
PYTHONPATH=. .venv/bin/python -m docbench_flow.replay130
```

这个命令只读取 `private/field100` 中已经保存的回执，不会调用 Paddle、Qwen 或 MinerU。它输出单引擎基线、流程选择结果、失败页和业务检查汇总。真实调用前先用它检查流程规则，再用一份新 PDF 运行三路。

## 当前限制

- 这是保守编排器，不会凭空修复文字，也不会自动确认关键金额。`accepted` 只表示没有触发当前规则的复核条件，不等于标准答案证明通过。
- Qwen 判官只产生匿名候选选择建议。判官没有标准答案权限，判官建议不会改写原始候选，必须经过独立答案复核后才能统计救回和误改。
- 独立盲测清单与答案分离，选择规则在清单冻结后才能查看答案。不能把本次 130 份回放当成泛化准确率。
- 当前数字检查仍是页级信号，金额、日期、负号和表头路径的业务分类需要继续补充。复杂报表建议通过 `/v1/runs/{id}/review` 与 `/v1/runs/{id}/candidates/{engine}` 人工复核。
- 任务队列已具备 SQLite 状态、并发上限、幂等键和重启恢复。分布式队列、对象存储和跨进程租约仍属于后续生产化工作。
