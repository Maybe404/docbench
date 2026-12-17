# 导入原件、标准答案与争议复核

## 一份文件

在工作台点「上传文件」。支持 PDF、JPEG 或 PNG，单个原件最多 64 MiB，答案 8 MiB，PDF 最多 2,000 页。不接收需密码、需修复或空 PDF，不接收动画和超过 4,000 万像素的自有图片。上传时不会发给任何引擎。

- 不附答案可查看模型原始输出，不产生准确率。
- UTF-8 TXT 用真实换页符 U+000C 分页，页数必须等于原件。页尾换行计入严格分，不要额外添加换页符。TXT 本身无法证明文件对应，适合人工确认的小试。正式评测优先使用 JSON。
- JSON 必须提供 `input_sha256`，由项目再次读取原件核对。网页选文件后显示该值。逐页核对后再勾选确认。单件入口用文件哈希生成样本 ID，原始业务 ID 可在批量导入时指定。
- 直接用[表格 PDF](../examples/paired/s00001-native.pdf)和[表格答案](../examples/paired/s00001-native.json)验证。多页示例有 [PDF](../examples/paired/s00008-native.pdf) 和 [JSON](../examples/paired/s00008-native.json)。

```sh
# 导入待查看的原件
python -m lab add examples/paired/s00000-native.pdf

# 确认逐页验过答案后再使用 --reviewed
python -m lab add examples/paired/s00000-native.pdf --answer examples/paired/s00000-native.txt --track native --reviewed
python -m lab add examples/paired/s00001-native.pdf --answer examples/paired/s00001-native.json --track native --reviewed
```

成功后打印新包名，用 `python -m lab run <包名> mupdf_grid` 测试。相同内容重复上传会生成不同包，请在最终验收时按来源去重。

## 全文与表格答案

下面演示两页答案的字段，示例哈希需要替换。完整、可执行的文件见 [examples/paired](../examples/paired/)。

```json
{
  "id": "record-0001",
  "input_sha256": "原件字节的 SHA-256",
  "scope": "full",
  "pages": [
    {
      "number": 1,
      "text": "交接记录\n项目\t数量\n甲\t0007",
      "tables": [[
        {"r":1,"c":1,"text":"项目"},
        {"r":1,"c":2,"text":"数量"},
        {"r":2,"c":1,"text":"甲"},
        {"r":2,"c":2,"text":"0007"}
      ]]
    },
    {"number":2,"text":"","blank":true,"tables":[]}
  ]
}
```

- `full` 表示每页按约定阅读顺序提供完整的 `text`。含表格时，全文中也要按行给出每个锚点一次，列间用制表符，行间用换行。是否保留页眉页脚、签名、水印等应在整个项目内统一。发行版合成 PDF 的约定为可见文字全部保留。不要只抄标题就声明全文。
- 结构化格子按页、按表出现顺序存放。行 `r`、列 `c`、页号 `number` 从 1 开始，行跨度 `rs`、列跨度 `cs` 默认 1。合并格只写左上锚点，空格子写 `"text":""`。不允许重叠或空洞。保留小数点、负号、千位符、百分号、单位、换行和前导零，数值也用字符串。
- `tables` 表示只评格位和表格内容，每页都要有结构化表格。正文未完整标注时不要选择 full。空白页与“识别不出来”必须区分。全空白文档不支持 CER，可以无答案导入。
- 编号或哈希不对应、页号不连续、标注缺页、无审核确认、单元格越界均拒绝。未知内容不得猜写为空格。不能裁决时保留到只读样本或另行制定局部规则，不能让模型预测充当标准答案。

## 一批真实文件

准备原始目录 `private/input`，使用新的输出目录 `private/round1`。建议先脱敏并保存授权记录，再做哈希绑定。

```sh
python -m tools.review prepare private/input private/round1 --track mixed
```

模板目录如下。

| 路径 | 用途 |
|---|---|
| `input/` | 以哈希派生 ID 命名的原件副本，仍包含原始内容 |
| `documents.json` | 原文件名、输入哈希、页数、track、tags、group、split |
| `a/`、`b/` | 两套独立空白 JSON 模板。默认 `text` 是 null，`reviewed` 是 false |
| `decisions/` | 有争议时存放第三人的最终答案 |

在 `documents.json` 中设置真实的类别和分组。同一原件的扫描版、复印版、不同压缩版归同组。同一模板、书写者高度相关时也应隔离，不要让开发样本和盲测集交叉。保留 ID、输入路径、哈希和页数。两位标注者分别只看原件，各自在对应目录填写标准答案，完成后将 `reviewed` 改为 true。不能以同一份机器输出复制到两侧作为独立审核。

```sh
python -m tools.review freeze private/round1 business-v1
python -m lab verify business-v1 --deep
```

有冲突、未确认或不合规的记录会阻止整包写入。查看 `conflicts.json`。若 A 和 B 不同，由第三人重新核对原件，把最终完整答案存为 `decisions/<id>.json`，在根对象补充 `a` 和 `b` 两个候选答案的摘要，从 conflicts.json 精确复制，并填写 `reason` 和 `reviewed=true`。再次 freeze。候选发生变化时原裁决失效。脚本检查字段和记录一致性，无法验证实际标注人身份。只有一位标注人时可用 `--single`，对应记录标记为 single，不能作为双人盲审。

封存后另存 `approved.jsonl` 和 `approved/`。修改答案应创建新版本并在新批次评测。请在只读或版本化存储另存封存文件的 SHA-256，避免静默替换。标注目录内含文件名、原件和裁决依据，勿提交到公开仓库。

## 已经有标注清单

```sh
python -m tools.exchange import-pack my-cases examples/paired/manifest.jsonl
python -m tools.matrix my-cases --engines mupdf mupdf_grid --out reports/my-cases
```

每行 JSON 包含 id、input、input_sha256，已标注项还包含 truth、truth_sha256、reviewed。路径相对清单自身，答案中的 ID 和原件哈希必须一致。缺少 truth 的条目按无答案导入。支持 track、tags、group、split。清单实例见 [manifest.jsonl](../examples/paired/manifest.jsonl)。导入不会按文件排序自动猜配对，也不会覆盖已有包。
