"use strict";
const $ = (id) => document.getElementById(id);
async function readData() {
  const encoded = $("dataset").textContent;
  const raw = atob(encoded),
    bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  const stream = new Blob([bytes])
    .stream()
    .pipeThrough(new DecompressionStream("gzip"));
  return new Response(stream).json();
}
const D = await readData(),
  E = D.engines,
  O = D.originals,
  K = D.order;
const enc = (v) =>
  String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const value = (v) =>
  v == null
    ? "未定位"
    : v === ""
      ? "〔空〕"
      : typeof v === "boolean"
        ? v
          ? "是"
          : "否"
        : Array.isArray(v) || typeof v === "object"
          ? JSON.stringify(v)
          : String(v);
const pct = (v) => (v == null ? "—" : (v * 100).toFixed(2) + "%");
const num = (v) => (v == null ? "—" : v.toLocaleString("en-US"));
const label = (k) => E[k].s.name;
const stateClass = (x) =>
  ["通过", "相符", "一致", "保留", "正确"].includes(x)
    ? "good"
    : [
          "错误",
          "不同",
          "错页",
          "页失败",
          "整份失败",
          "失败",
          "关键",
          "仍错",
          "误改",
        ].includes(x)
      ? "bad"
      : [
            "需复核",
            "缺证",
            "未定位",
            "有争议",
            "文字一致，表格有差异",
            "表格一致，文字有差异",
            "有差异",
          ].includes(x)
        ? "warn"
        : "neutral";
const badge = (x) =>
  '<span class="' + stateClass(x) + '">' + enc(x) + "</span>";
const pval = (v) => "<code>" + enc(value(v)) + "</code>";
const btn = (act, val, txt, cls = "") =>
  '<button class="' +
  cls +
  '" data-do="' +
  act +
  '" data-val="' +
  enc(val) +
  '">' +
  enc(txt) +
  "</button>";
const tabs = (options, active, act) =>
  options.map(([v, t]) => btn(act, v, t, active === v ? "sel" : "")).join("");
const opt = (v, t) => '<option value="' + enc(v) + '">' + enc(t) + "</option>";
const grid = (headers, rows, big = true) =>
  '<table class="' +
  (big ? "big" : "") +
  '"><thead><tr>' +
  headers.map((t) => "<th>" + t + "</th>").join("") +
  "</tr></thead><tbody>" +
  rows
    .map(
      (row) =>
        '<tr class="' +
        (row.current ? "chosen" : "") +
        '">' +
        row.map((t) => "<td>" + t + "</td>").join("") +
        "</tr>",
    )
    .join("") +
  "</tbody></table>";
const callout = (v, c = "") =>
  '<div class="callout ' + c + '">' + enc(v) + "</div>";
const blank = (v) => '<p class="blank">' + enc(v) + "</p>";
const sec = (x) =>
  x == null ? "—" : x > 0 && x < 0.005 ? "&lt;0.01" : x.toFixed(2);
const magpie = K.filter((k) => k.startsWith("magpie_") || k === "qwen");
const groups = { all: K, magpie, products: K.slice(4, 12), local: K.slice(12) };
const seconds = new Set(["p50_s", "p95_s", "sum_s"]);
const fields = {
  content: "内容",
  strict: "严格文本",
  numbers: "数字序列",
  shape: "结构 F1",
  cell: "单元格 F1",
  verified: "整份 /10",
  scoped_pass: "局部 /11",
  failed_files: "最终失败 /15",
  empty_files: "空 /15",
  failed_pages: "未交付页",
  followup_attempts: "另行补取",
  followup_usable: "补取成功",
  content_cer: "CER",
  strict_cer: "严格 CER",
  content_edits: "编辑数",
  median: "逐份中位",
  macro: "逐份均值",
  worst: "最低内容",
  worst_doc: "最低样本",
  strict_pass: "严格整份 /10",
  numeric_cell: "数字格 F1",
  cells_ok: "对齐 /686",
  pred_cells: "返回格",
  header_exact: "表头 /69",
  tables_ok: "整表 /11",
  pred_tables: "返回表",
  rowid_exact: "行号 /91",
  numeric_exact: "一致 /572",
  prose_exact: "正文 /234",
  table_field_exact: "表内 /338",
  numeric_critical: "关键",
  numeric_review: "需复核",
  numeric_style: "仅格式",
  numeric_unlocated: "未定位",
  scoped_error: "差异",
  scoped_misplaced: "错页",
  scoped_missing: "缺证",
  scoped_failed: "失败页",
  latency_n: "计时份数",
  p50_s: "P50 秒",
  p95_s: "P95 秒",
  sum_s: "合计秒",
  failed_fraction: "失败率",
  recovered_files: "曾重试",
  list_estimate_cny: "估算费用",
  actual_fee_cny: "实扣",
  usage_pages: "用量回执页",
  prompt_tokens: "输入 token",
  completion_tokens: "输出 token",
  sensitivity_9: "同 9 份",
  white_sim_content: "纯白页模拟",
};
const modes = [
  [
    "all",
    "概览",
    [
      "content",
      "numbers",
      "cell",
      "header_exact",
      "verified",
      "scoped_pass",
      "failed_files",
    ],
    "内容与数字按整批编辑数计算。单元格同时要求位置、合并跨度、文本相符。局部列只统计主任务指定检查全部通过的页。scantext 原生 VL、自动换 VL 1.8 各有一份整件重试后交付。单页补取只用于诊断。",
  ],
  [
    "text",
    "文字",
    [
      "content",
      "content_cer",
      "strict",
      "strict_cer",
      "content_edits",
      "median",
      "worst",
      "verified",
    ],
    "内容忽略空白，严格文本保留空格、制表和换行。CER 为编辑距离除以参考长度。文字次序变化会被计入，分数可能小于 0。点击列名排序，点击服务查看它的最低分样本。",
  ],
  [
    "cells",
    "表格",
    [
      "pred_tables",
      "tables_ok",
      "shape",
      "cell",
      "numeric_cell",
      "pred_cells",
      "cells_ok",
      "header_exact",
      "rowid_exact",
    ],
    "合成集共 11 表、686 个锚点。结构 F1 只比格位与跨度，单元格 F1 还要求内容相同。纯文字接口若未提供结构，交付的表格为 0，不能用这个数评价它的认字能力。",
  ],
  [
    "numbers",
    "业务字段",
    [
      "numbers",
      "numeric_exact",
      "prose_exact",
      "table_field_exact",
      "numeric_critical",
      "numeric_review",
      "numeric_style",
      "numeric_unlocated",
      "header_exact",
    ],
    "572 个检查点中，正文有 234 个，表内有 338 个，含 9 个应留空的位置。前三列只数完全一致。表内按行标识和列号取值，表头另查。缺少结构时即使读对了字也可能无法定位。关键指规则报警。数字序列另按 742 个片段计算。",
  ],
  [
    "forms",
    "公开件",
    [
      "scoped_pass",
      "scoped_error",
      "scoped_misplaced",
      "scoped_missing",
      "scoped_failed",
    ],
    "每页只计一次，出现差异时优先于错页和缺证。工资表两页的行组定义有争议，流程图和曲线还需要关系证据。公开件不能据此给出全文准确率。",
  ],
  [
    "cost",
    "耗时与费用",
    [
      "latency_n",
      "p50_s",
      "p95_s",
      "sum_s",
      "failed_files",
      "empty_files",
      "recovered_files",
      "list_estimate_cny",
      "actual_fee_cny",
    ],
    "按未失败且有记录的文件计时，保留空输出。有整件重试时累计两次耗时。WPS 为实际提交到下载，包含轮询。OCR 和接口计时边界、机器负载不同。WPS 仅按公开单价估算，实扣未知。本地硬件与电费未折算。",
  ],
  [
    "robust",
    "稳定性",
    [
      "failed_fraction",
      "failed_files",
      "failed_pages",
      "followup_attempts",
      "followup_usable",
      "empty_files",
      "content",
      "sensitivity_9",
      "white_sim_content",
      "usage_pages",
      "prompt_tokens",
      "completion_tokens",
    ],
    "未交付页包含中断后没有继续发出的页。另行补取的页只用于诊断，不会恢复失败状态。用量只计主任务可读回执，未包含诊断和重试的额外用量，不能据此推算实扣。",
  ],
];
let mode = "all",
  sort = "",
  direction = -1;
const ratios = new Set([
  "content",
  "strict",
  "numbers",
  "content_cer",
  "strict_cer",
  "macro",
  "median",
  "cell",
  "shape",
  "numeric_cell",
  "worst",
  "failed_fraction",
  "sensitivity_9",
  "white_sim_content",
]);
function pretty(f, s) {
  const v = s[f];
  if (f === "list_estimate_cny")
    return v == null
      ? groups.local.includes(s.engine)
        ? "本地"
        : "未知"
      : "¥" + v.toFixed(2);
  if (f === "actual_fee_cny") return "未知";
  if (v == null) return "—";
  if (ratios.has(f)) return pct(v);
  if (seconds.has(f)) return sec(v);
  return num(v);
}
function scores() {
  const m = modes.find((v) => v[0] === mode),
    keys = m[2];
  $("modes").innerHTML = tabs(modes, mode, "mode");
  const list = groups[$("engineGroup").value].map((k) => E[k].s);
  if (sort)
    list.sort((a, b) =>
      a[sort] == null
        ? b[sort] == null
          ? 0
          : 1
        : b[sort] == null
          ? -1
          : direction * (a[sort] - b[sort]),
    );
  const h = [
    "配置 · " + list.length,
    ...keys.map((f) =>
      f === "actual_fee_cny"
        ? fields[f]
        : btn(
            "sort",
            f,
            fields[f] + (sort === f ? (direction === -1 ? " ↓" : " ↑") : ""),
            sort === f ? "sel" : "",
          ),
    ),
  ];
  const t = $("scoretable");
  t.innerHTML = grid(
    h,
    list.map((s) => [
      btn("selectEngine", s.engine, s.name),
      ...keys.map((f) => {
        const v = pretty(f, s);
        return f === "failed_files" && s[f]
          ? '<span class="ed">' + v + "</span>"
          : f === "content"
            ? '<span class="num">' + v + "</span>"
            : v;
      }),
    ]),
  );
  t.scrollTop = 0;
  $("scorenote").textContent = m[3];
}
$("engineGroup").onchange = scores;
$("white").innerHTML = grid(
  ["模型", "10 份正式", "同 9 份", "10 份纯白页模拟", "空白页返回"],
  magpie.map((k) => {
    const s = E[k].s;
    return [
      enc(label(k)),
      pct(s.content),
      pct(s.sensitivity_9),
      pct(s.white_sim_content),
      enc(
        {
          qwen: "()",
          magpie_qwen38_flash_next: "空的数学公式",
          magpie_qwen38_27b: "stop + null",
          magpie_deepseek_v41_flash: "HTTP 502 · 空内容",
        }[k],
      ),
    ];
  }),
);

const stories = [
  [
    "倾斜交接单",
    "s00076-tilt",
    1,
    "wps_docx",
    "tables",
    "83,178.10 还在，程序却取不到合计",
    "Word 把“序号”从跨 2 行变为 3 行，“结算信息”从第 4 列移到第 3 列。第 10 条和合计变成普通段落。严格按位置比，只有 1 个锚点完全相符。切到 MinerU VLM 可见 82 格均匹配。",
  ],
  [
    "金额被改写",
    "office-014-weasyprint-mapping",
    1,
    "vlm",
    "fields",
    "多条路径同时把 −123.96 读成了 −723.96",
    "这一页故意破坏字符映射。MinerU VLM、scantext 自动、WPS Word 和 PyMuPDF 都给出了同一个错值。WPS JSON、原生 VL 和 Qwen4 对上了原图。另看第 73、76 题。",
  ],
  [
    "跨页归属",
    "health12",
    3,
    "vlm",
    "fields",
    "住院治疗情况在原第 14 页，输出却指向第 12 页",
    "切片含原第 12 至 15 页。表格中“住院治疗情况”应在切片第 3 页，MinerU 归到了切片第 1 页。Word 逻辑分节和 Qwen4 在这一项定位正确。打开 Word 排版，可看到 4 页原件被本地软件排成 5 页。",
  ],
  [
    "工资报表",
    "labor08",
    1,
    "wps_docx",
    "fields",
    "同一格的表头、跨度和底色要分开查",
    "上表的 01 至 13 等栏号依赖多层表头。Word 续表有 11 个网格列，表面看仍可只有 10 个标签。第 44 题把实际横线与底部灰带混作一种行数。两页旧分仅供定位，不能直接推断填报是否正确。",
  ],
  [
    "空白页",
    "s00026-mixed",
    2,
    "magpie_deepseek_v41_flash",
    "text",
    "空白也是应该保留的一页",
    "DeepSeek 返回 HTTP 502，27B 返回 null，整份失败。Qwen4 写出括号，Flash Next 写出空公式。切到第一页和第三页可见前后页诊断。对 29 张 160 DPI 图逐像素检查，只有这一页全白。",
  ],
  [
    "无线框表",
    "s00087-photo",
    1,
    "wps_docx",
    "tables",
    "7 列少了 1 列，认出的字仍接近 99%",
    "参考表是 13 行 7 列。Word 给出 13 行 6 列，82 个锚点没有一项同时满足格位、跨度和内容。MinerU VLM 和 Qwen4 在这张表都匹配 82 格。",
  ],
  [
    "双栏漏句",
    "s00047-row",
    1,
    "vlm",
    "diff",
    "少了一句“以上两部分应同时留存。”",
    "这句在原文末尾。MinerU VLM 漏掉，scantext 自动、WPS 两路和 Qwen4 均保留。原件要求先左栏后右栏，PP-OCRv6 和 PyMuPDF 两种排序却都提前读了右栏标题。第 4 题还能看到编号为什么会被改错。",
  ],
  [
    "转录与顺序",
    "s00076-tilt",
    1,
    "auto",
    "text",
    "同一张清单，文本只得 53.25%，表却全对",
    "scantext 自动输出的文本把“结算信息”放在“货品信息”之前，行内还先读状态再读数值。其独立表格有 82 个匹配锚点。需要问答检索的读序和需要入库的表格，应分别检查。",
  ],
  [
    "输出截断",
    "health12",
    4,
    "magpie_qwen38_flash_next",
    "raw",
    "空格也会耗尽输出预算",
    "原第 15 页的 Flash Next 响应含 3,805 个 &nbsp;，以 length 结束。片段不能当成交付结果。Qwen4 正常停止，仍在“主要用药情况”的表头与行数上失分。Word 通过本页指定检查。",
  ],
  [
    "流程与曲线",
    "health05",
    1,
    "qwen",
    "fields",
    "读出了图题，箭头和数据点在哪里",
    "流程图需要可核对的连接关系，生长曲线要绑定月龄、单位与百分位。当前接口投影没有交付可验证的完整关系。请同时看卫生规范第 44 页。",
  ],
];
const items = Object.keys(O),
  allpages = items.flatMap((u) => O[u].pages.map((_, i) => [u, i + 1]));
let unit = stories[0][1],
  pn = 1,
  engine = "wps_docx",
  tab = "tables",
  story = 0,
  wordN = 1,
  boxes = false,
  showAll = false;
const current = () => E[engine].docs[unit];
const currentPage = () => current().pages[pn - 1];
const source = () => O[unit].pages[pn - 1];
const position = () => allpages.findIndex(([u, n]) => u === unit && n === pn);
const shape = (p) =>
  (p.shapes || [])
    .map((x) => (x[0] === 0 ? "投影失败" : x.join(" × ")))
    .join("、") || "无结构表";
const pic = (p, alt) =>
  '<img src="data:image/jpeg;base64,' + p.jpg + '" alt="' + enc(alt) + '">';
const localName = () =>
  O[unit].title + " · 原第 " + O[unit].numbers[pn - 1] + " 页";
function getVerdict(d, n) {
  const p = d.pages[n - 1];
  if (p.supplement) return "补取诊断";
  if (d.failed_pages.includes(n)) return "页失败";
  if (d.diagnostic) return "整份失败";
  if (d.status === "empty") return "空输出";
  if (p.verdict) return p.verdict;
  if (p.score?.exact && p.miss?.length) return "文字一致，表格有差异";
  if (p.total && !p.miss?.length && !p.score?.exact)
    return "表格一致，文字有差异";
  if (p.score?.exact) return "文字一致";
  return "有差异";
}
function fixTabs() {
  if (tab === "diff" && O[unit].scope !== "full") tab = "fields";
  if (tab === "word" && engine !== "wps_docx") tab = "fields";
}
function gotoPage(u, n, k, t, go = true, idx = -1) {
  unit = u;
  pn = n;
  engine = k;
  tab = t;
  boxes = k === "wps_json";
  showAll = false;
  story = idx;
  wordN = unit === "health12" && pn >= 2 ? pn + 1 : pn;
  fixTabs();
  reader();
  if (go) $("reader").scrollIntoView();
}
function showStory(i) {
  const [, u, n, k, t] = stories[i];
  gotoPage(u, n, k, t, false, i);
}
function preview() {
  const r = source(),
    page = currentPage();
  const canShow = page.coords?.some((x) => x.box);
  $("boxes").hidden = !canShow;
  $("boxes").textContent = boxes ? "隐藏行框" : "显示行框";
  $("sourceLabel").textContent = "原件 · 第 " + O[unit].numbers[pn - 1] + " 页";
  let overlay = "";
  if (canShow && boxes) {
    const lines = String(page.text).split("\n");
    overlay = page.coords
      .filter((x) => x.box)
      .map((x) => {
        const [x0, y0, x1, y1] = x.box;
        return (
          '<span class="rect" title="' +
          enc(lines[x.index]) +
          '" style="left:' +
          (100 * x0) / r.w +
          "%;top:" +
          (100 * y0) / r.h +
          "%;width:" +
          (100 * (x1 - x0)) / r.w +
          "%;height:" +
          (100 * (y1 - y0)) / r.h +
          '%"></span>'
        );
      })
      .join("");
  }
  $("sourceDoc").innerHTML =
    '<div class="pageimg" data-do="zoom" data-val="source">' +
    pic(r, localName()) +
    overlay +
    "</div>";
  $("sourceNote").textContent =
    O[unit].source +
    " · " +
    unit +
    " · 切片 " +
    pn +
    "/" +
    O[unit].pages.length +
    (canShow
      ? " · " +
        page.coords.filter((x) => x.box).length +
        " 个行框，悬停查看内容"
      : "");
}
function gridTable(t, dims, wrong, ti) {
  if (!t.length || !dims[0]) return blank("未能投影为有效网格");
  if (dims[0] * dims[1] > 14000)
    return blank("此表过大，请切换到适配器输入查看。");
  const [h, w] = dims,
    slots = new Map(),
    covered = new Set();
  for (const x of t) {
    slots.set(x.r + "," + x.c, x);
    for (let r = x.r; r < x.r + x.rs; r++)
      for (let c = x.c; c < x.c + x.cs; c++) covered.add(r + "," + c);
  }
  let result = '<div class="scroll"><table class="grid"><tbody>';
  for (let r = 1; r <= h; r++) {
    result += "<tr>";
    for (let c = 1; c <= w; c++) {
      const k = r + "," + c,
        x = slots.get(k);
      if (!x) {
        if (!covered.has(k)) result += '<td class="gap" title="缺少锚点"></td>';
        continue;
      }
      const shade =
        x.background_class === "灰底"
          ? ' style="box-shadow:inset 0 0 0 100px #6d6d732b"'
          : "";
      const text = x.text.trim() ? enc(x.text) : "&#160;";
      result +=
        '<td class="' +
        (wrong.has(ti + "," + k) ? "err" : "") +
        '" rowspan="' +
        x.rs +
        '" colspan="' +
        x.cs +
        '" title="行 ' +
        r +
        " 列 " +
        c +
        " · " +
        x.rs +
        " 行 × " +
        x.cs +
        " 列 " +
        enc(x.background_class || "") +
        '"' +
        shade +
        ">" +
        text +
        (x.rs * x.cs > 1 ? "<small>" + x.rs + " × " + x.cs + "</small>" : "") +
        "</td>";
    }
    result += "</tr>";
  }
  return result + "</tbody></table></div>";
}
function viewTables(p) {
  const ref = source(),
    wrong = new Set((p.miss || []).map((x) => x.join(",")));
  const section = (r, title) =>
    "<h3>" +
    title +
    " · " +
    enc(shape(r)) +
    "</h3>" +
    (r.tables || [])
      .map((t, i) => gridTable(t, r.shapes[i], wrong, i + 1))
      .join("");
  let info = ref.tables
    ? "浅红表示位置、跨度或内容至少有一项不同。灰色斜线为未覆盖位置。数字标出跨行 × 跨列。"
    : "公开件只有局部检查。合并格标出跨行 × 跨列，底色只显示适配器明确提取的灰底。";
  if (!p.tables.length) info += " 当前输出没有可供提取的结构表。";
  return (
    '<p class="note">' +
    info +
    "</p>" +
    section(p, "服务输出") +
    (ref.tables?.length ? section(ref, "参考表") : "")
  );
}
function viewChanges(p) {
  const a = Array.from(source().text.normalize("NFC").replace(/\s/gu, "")),
    b = Array.from(p.text.normalize("NFC").replace(/\s/gu, ""));
  if (!p.changes) return blank("没有可比较的全文");
  const chunks = p.changes.items;
  const segments = (v, k, cls) => {
    let j = 0,
      s = "";
    for (const x of chunks) {
      const [from, to] = x[k];
      s +=
        enc(v.slice(j, from).join("")) +
        '<mark class="' +
        cls +
        '">' +
        enc(v.slice(from, to).join("") || "▏") +
        "</mark>";
      j = to;
    }
    return s + enc(v.slice(j).join(""));
  };
  return (
    '<p class="note">按去空白后的全文比较。红色为参考中的差异，紫色为实际输出。竖线表示该位置没有对应字符。' +
    (p.changes.truncated ? "高亮项过多，已截取。" : "") +
    '</p><h3>参考</h3><div class="diff">' +
    segments(a, "ref", "del") +
    '</div><h3>实际</h3><div class="diff">' +
    segments(b, "pred", "ins") +
    "</div>"
  );
}
function viewFields(p) {
  const checks = p.fields || p.tests || [];
  if (!checks.length)
    return blank("本页没有预设的业务检查。请核对正文或结构。");
  const differs = checks.filter((x) => !["通过", "一致"].includes(x.status));
  const rows = showAll ? checks : differs;
  const note =
    unit === "labor08"
      ? callout(
          "保留旧版行组检查。原图上表月度或季度标签与行组不是一一对应，空白、期间、底色项需人工复核。",
          "caution",
        )
      : "";
  return (
    note +
    '<div class="line"><b>' +
    checks.length +
    " 项检查 · " +
    differs.length +
    " 项待看</b>" +
    btn("toggleAll", "", showAll ? "只看差异" : "显示全部") +
    "</div>" +
    (rows.length
      ? rows
          .map(
            (x) =>
              '<div class="field"><div class="line"><b>' +
              enc(x.kind) +
              " · " +
              enc(x.label) +
              "</b>" +
              badge(x.status) +
              "</div><div><small>预期　</small>" +
              pval(x.expected) +
              "</div><div><small>实际　</small>" +
              pval(x.actual) +
              "</div></div>",
          )
          .join("")
      : blank("指定检查全部相符。其余内容未由这些检查覆盖。"))
  );
}
function renderWord() {
  const pages = O[unit].word;
  if (!pages.length) return blank("没有 Word 转换件");
  const note =
    unit === "health12"
      ? "原件 4 页，Word 在本机渲染为 5 页。第 1 节跨前两张纸，下方仅按内容提示选择。"
      : "当前展示的是本机 LibreOffice 打印页。换字体或软件可能重新分页。";
  return (
    callout(note) +
    '<div class="line"><b>打印页 ' +
    wordN +
    "/" +
    pages.length +
    '</b><div class="pills">' +
    pages
      .map((p, n) => btn("word", n + 1, n + 1, n + 1 === wordN ? "sel" : ""))
      .join("") +
    '</div></div><div class="wide" data-do="zoom" data-val="word">' +
    pic(pages[wordN - 1], "Word 打印页") +
    "</div>"
  );
}
function describe(p, d) {
  let s = "";
  if (p.supplement) {
    s += callout(
      "原任务在前一页或更早中断。本页是事后取得的单页输出，仅供查错，不计入正式成绩。",
      "caution",
    );
    if (tab === "fields" || tab === "diff")
      return s + blank("请切到正文或表格查看补取结果。");
  }
  if (d.diagnostic)
    s += callout(
      "整份任务失败，正式评分按零处理。能看到的相邻页只作诊断，不计入正式得分。",
      "caution",
    );
  if (d.failed_pages.includes(pn) && !p.supplement) {
    const note = d.page_notes?.[pn];
    const message = note?.http
      ? "独立取回后续页时返回 HTTP " + note.http
      : note?.invalid
        ? "后续页未返回有效整页结果"
        : d.error || "输出截断或无有效结果";
    const hint = note?.length
      ? "响应长度 " + note.length + " 个字符，含 " + note.nbsp + " 个 &nbsp;。"
      : "";
    return (
      s +
      callout(message + "。" + hint, "caution") +
      blank("无可用的整页输出。")
    );
  }
  if (d.status === "empty")
    s += callout("整份输出为空，已计入分母。", "caution");
  if (p.warnings?.length)
    s += callout([...new Set(p.warnings)].join(" · "), "caution");
  if (d.status === "failed" && !d.diagnostic && !p.supplement)
    s += callout(
      "该文档有页面失败。此处展示已完整返回的单页，公开件只核对指定关系。",
    );
  if (unit === "health12" && engine === "wps_docx" && tab !== "word")
    s += callout(
      "这里按 Word 逻辑分节定位。本机打印页数有变化，请同时核对排版。",
    );
  if (
    unit === "s00076-tilt" &&
    engine === "qwen" &&
    ["fields", "tables"].includes(tab)
  )
    s += callout(
      "83,178.10 在第 6 列，金额读对了。前 5 列没有合并，“本页合计”被写入第 2 列，按第 1 列查找合计行时，金额和末尾空格都无法定位。",
    );
  if (tab === "fields") return s + viewFields(p);
  if (tab === "tables") return s + viewTables(p);
  if (tab === "diff") return s + viewChanges(p);
  if (tab === "word") return s + renderWord();
  const txt = tab === "raw" ? (p.literal ?? p.text) : p.text;
  if (tab === "raw")
    s +=
      '<p class="note">展示评分投影前可读的页面串。对 DOCX、JSON 和结构化接口，显示适配器提取的文本。原始二进制与接口回执只保存在本地。</p>';
  s +=
    '<h3>实际输出</h3><pre class="literal">' +
    enc(txt || "〔空字符串〕") +
    "</pre>";
  if (tab === "text" && source().text != null)
    s +=
      '<h3>参考文本</h3><pre class="literal">' +
      enc(source().text || "〔空白页〕") +
      "</pre>";
  return s;
}
function evidence() {
  const d = current(),
    p = currentPage();
  const views = [
    ["fields", "检查项"],
    ["tables", "表格"],
    ["text", "正文"],
    ...(source().text != null ? [["diff", "差异"]] : []),
    ["raw", "投影前"],
    ...(engine === "wps_docx" ? [["word", "Word 排版"]] : []),
  ];
  $("reading").innerHTML = tabs(views, tab, "tab");
  $("badge").innerHTML = badge(getVerdict(d, pn));
  $("evidence").innerHTML = describe(p, d);
  $("evidence").scrollTop = 0;
  const bits = [];
  if (p.supplement) bits.push("正式未交付，后补展示");
  else if (p.score && !d.diagnostic)
    bits.push(
      p.score.missing
        ? "本页无有效交付"
        : "去空白后 " + p.score.edits + " 次编辑 / " + p.score.chars + " 字",
    );
  if (p.total) bits.push("单元格 " + p.hits + "/" + p.total);
  if (!p.score) bits.push("局部核查，不计全文");
  if (d.retry) bits.push("有重试");
  if (d.run) bits.push(d.run);
  if (d.raw.length) bits.push("快照 " + d.raw[0].slice(0, 10) + "…");
  $("outNote").textContent = bits.join(" · ");
}
function across() {
  const full = source().text != null;
  const t = $("across");
  const tags = {
    "office-014-weasyprint-mapping:1": [73, 76],
    "s00047-row:1": [4, 36],
    "health12:3": [74],
    "health12:4": [33],
    "health86:3": [17],
    "health86:2": [46],
    "labor08:1": [44],
  };
  const probes = tags[unit + ":" + pn] || [];
  const h = [
    "选择服务",
    "状态",
    ...probes.map((i) => "第 " + i + " 题"),
    ...(full ? ["本页编辑数", "匹配格 / 参考格"] : ["首个异常检查"]),
    "投影后的行 × 列",
  ];
  const list = K.map((k) => {
    const d = E[k].docs[unit],
      p = d.pages[pn - 1],
      q = p.tests?.find((x) => x.status !== "通过");
    const a = [
      btn("pick", k, label(k)),
      badge(getVerdict(d, pn)),
      ...probes.map((i) => {
        const c = E[k].cases[i];
        return c.value == null ? badge(c.state) : pval(c.value);
      }),
      ...(full
        ? [
            p.score && !d.diagnostic ? num(p.score.edits) : "—",
            p.total ? p.hits + " / " + p.total : "—",
          ]
        : [q ? enc(q.kind + " · " + q.label) : "—"]),
      p.text == null ? "—" : enc(shape(p)),
    ];
    a.current = k === engine;
    return a;
  });
  const y = t.scrollTop;
  t.innerHTML = grid(h, list);
  t.scrollTop = y;
  $("acrossnote").textContent =
    (full
      ? "编辑数按去空白后的这一页计算，整份得分按全文重新对齐。整份失败的其他页只展示诊断。"
      : "页码题使用切片序号。公开件没有全文分数。") +
    (probes.length ? " 题号对应下方复核区。" : "");
}
function reader() {
  $("storybar").innerHTML = stories
    .map((v, i) => btn("story", i, v[0], story === i ? "sel" : ""))
    .join("");
  $("story").hidden = story < 0;
  if (story >= 0)
    $("story").innerHTML =
      "<h3>" +
      enc(stories[story][5]) +
      "</h3><p>" +
      enc(stories[story][6]) +
      "</p>";
  $("source").value = unit;
  $("chosen").value = engine;
  $("pageno").innerHTML = O[unit].numbers
    .map((n, i) => opt(i + 1, "第 " + n + " 页"))
    .join("");
  $("pageno").value = pn;
  $("index").textContent = position() + 1 + " / 29";
  document.querySelector('[data-do="prevPage"]').disabled = position() === 0;
  document.querySelector('[data-do="nextPage"]').disabled =
    position() === allpages.length - 1;
  preview();
  evidence();
  across();
}
$("source").innerHTML = items.map((u) => opt(u, O[u].title)).join("");
$("source").onchange = (e) => gotoPage(e.target.value, 1, engine, tab, false);
$("pageno").onchange = (e) =>
  gotoPage(unit, +e.target.value, engine, tab, false);
$("chosen").innerHTML = $("caseEngine").innerHTML = K.map((k) =>
  opt(k, label(k)),
).join("");
$("chosen").onchange = (e) =>
  gotoPage(unit, pn, e.target.value, tab, false, story);

let question = 73;
function filterQuestions() {
  const g = $("caseGroup").value,
    k = $("caseEngine").value,
    st = $("caseState").value,
    term = $("search").value.trim().toLowerCase();
  const list = D.cases.filter(
    (x) =>
      (g === "all" ||
        g === x.group ||
        g === x.status ||
        (g === "有争议" && x.id === 44) ||
        (g === "error" && x.group !== "正确对照")) &&
      (!st || st === E[k].cases[x.id].state) &&
      (!term ||
        (term.match(/^#?\d+$/)
          ? x.id === Number(term.replace("#", ""))
          : [x.uid, x.question, O[x.uid].title, x.gold]
              .join(" ")
              .toLowerCase()
              .includes(term))),
  );
  if (!list.some((x) => x.id === question)) question = list[0]?.id;
  const el = $("questions");
  el.innerHTML =
    '<div class="qhead">' +
    list.length +
    " 项 · " +
    enc(label(k)) +
    "</div>" +
    list
      .map(
        (x) =>
          '<button class="' +
          (x.id === question ? "sel" : "") +
          '" data-do="question" data-val="' +
          x.id +
          '"><strong>#' +
          x.id +
          "</strong>　" +
          badge(x.id === 44 ? "有争议" : E[k].cases[x.id].state) +
          "<small>" +
          enc(x.question) +
          "</small></button>",
      )
      .join("");
  const cur = el.querySelector("button.sel");
  if (
    cur &&
    (cur.offsetTop - el.offsetTop < el.scrollTop + 32 ||
      cur.offsetTop - el.offsetTop + cur.offsetHeight >
        el.scrollTop + el.clientHeight)
  )
    el.scrollTop = Math.max(0, cur.offsetTop - el.offsetTop - 45);
  caseView();
}
function caseView() {
  const x = D.cases.find((x) => x.id === question);
  if (!x) {
    $("caseBody").innerHTML = blank("没有匹配项。可切换案例组或清除搜索。");
    return;
  }
  const filter = $("caseEngine").value;
  const keys = [filter, ...K.filter((k) => k !== filter)];
  let html =
    '<div class="caseLine line"><span>#' +
    x.id +
    "　" +
    enc(x.group) +
    " · " +
    enc(O[x.uid].title) +
    " · 原第 " +
    x.page +
    " 页</span>" +
    btn("fromCase", filter, "回看整页 ↗") +
    "</div><h3>" +
    enc(x.question) +
    "</h3>";
  html +=
    '<img class="crop" alt="当时盲审使用的原件局部图" data-do="zoom" data-val="crop" src="data:image/png;base64,' +
    D.images[x.image] +
    '">';
  html +=
    '<div class="probeValues">' +
    [
      ["原参考", x.gold],
      ["MinerU VLM 原值", x.previous],
      ["Qwen4 盲审 · " + x.status, x.value],
    ]
      .map(
        ([name, v]) =>
          "<div><small>" + enc(name) + "</small>" + pval(v) + "</div>",
      )
      .join("") +
    "</div>";
  if (x.id === 44)
    html += callout(
      "原标签为 5，按贯穿表格的横线可见 4 个大行，末尾还有灰色带。未改写原判定，不据此认定服务错误。",
      "caution",
    );
  if (x.id === 4)
    html += callout(
      "编号里的字母 O、I 与数字 0、1 很像。盲审把原本正确的值改错了，保留源图比多数表决更重要。",
      "caution",
    );
  if (x.id === 4 || x.id === 87)
    html += callout(
      "PP-OCRv5 和 v6 都把相邻栏的句子插到编号两段之间。末尾的字符在转录里，被顺序打断。此时两路一致也会造成误改。",
    );
  if ([59, 93, 98].includes(x.id))
    html += callout(
      "两种本机 PP-OCR 都认出了 I1l 中的小写 l。Qwen4 把它写成数字 1，MinerU VLM 同时受错误字符映射影响。",
    );
  html += '<p class="note">各路独立解析结果 · 点服务名查看该页全文与结构</p>';
  html +=
    '<div class="scroll">' +
    grid(
      ["服务", "状态", "从独立输出定位的值"],
      keys.map((k) => {
        const c = E[k].cases[x.id];
        const row = [
          btn("fromCase", k, label(k)),
          badge(c.state),
          c.value == null ? "—" : pval(c.value),
        ];
        row.current = k === filter;
        return row;
      }),
    ) +
    "</div>";
  $("caseBody").innerHTML = html;
  $("caseBody").scrollTop = 0;
}
$("caseEngine").value = "vlm";
for (const id of ["caseEngine", "caseGroup", "caseState"])
  $(id).onchange = filterQuestions;
$("search").oninput = filterQuestions;
const matrixMetrics = [
  ["content", "内容"],
  ["numbers", "数字序列"],
  ["cell", "单元格 F1"],
  ["full", "整份通过"],
];
const nick = (k) => (k === "apple_3x" ? "Apple Vision · 3 倍图" : label(k));
const mark = (v, txt, choice) => {
  if (v == null) return "—";
  const alpha = ((1 - Math.min(1, Math.max(0, v))) * 0.28).toFixed(3);
  return (
    '<span class="tone" style="background-color:rgba(218,87,51,' +
    alpha +
    ')">' +
    (choice ? btn("inspect", choice, txt) : enc(txt)) +
    "</span>"
  );
};
const fileNames = {
  "s00020-mixed": "混合页",
  "s00049-wrong-ocr": "交接错层",
  "s00076-tilt": "倾斜表",
  "office-014-weasyprint-mapping": "错映射",
  "s00056-wrong-ocr": "水质错层",
  "s00025-alternating": "交替页",
  "s00026-mixed": "含空页",
  "s00047-row": "双栏",
  "s00118-low": "低清双表",
  "s00087-photo": "拍照表",
};
function fileMatrix(metric = "content") {
  $("matrixMode").innerHTML = tabs(matrixMetrics, metric, "matrixMetric");
  const units = Object.keys(fileNames);
  $("matrix").innerHTML = grid(
    ["方案", ...Object.values(fileNames)],
    K.map((k) => [
      enc(label(k)),
      ...units.map((u) => {
        const s = E[k].files[u][metric];
        const show = metric === "full" ? (s ? "通过" : "未过") : pct(s);
        return mark(s, show, k + "|" + u + "|" + metric);
      }),
    ]),
  );
}
function scenarioMatrix(scope = "full") {
  const kinds = {
    full: ["全文 · 96 份", "content", "内容准确率"],
    tables: ["表格 · 64 份", "cell", "单元格 F1"],
    partial: ["局部 · 96 份", "checks", "指定条件命中率"],
    checks: ["条件 · 44 份", "checks", "指定条件命中率"],
  };
  $("scenariosMode").innerHTML = tabs(
    Object.entries(kinds).map(([k, v]) => [k, v[0]]),
    scope,
    "sceneMode",
  );
  const keys = [...groups.local, "apple_3x"].filter(
    (k) => D.extension[k]?.scope[scope],
  );
  const rows = Object.entries(D.scenarios).filter(([, v]) => v.scope === scope);
  $("sceneMap").innerHTML = grid(
    ["场景", "份数", ...keys.map((k) => enc(nick(k)))],
    rows.map(([key, row]) => [
      enc(row.title),
      num(row.files),
      ...keys.map((k) => {
        const s = D.extension[k].scenario[key][kinds[scope][1]];
        return mark(s, pct(s));
      }),
    ]),
  );
  $("sceneNote").textContent =
    rows.length +
    " 个场景，按" +
    kinds[scope][2] +
    "比较。每类只选了 4–16 份，浅红色帮助查找低值。选样有意偏向难例，不适合根据微小差距排序。";
}
function estimates() {
  const pp = (x) => (100 * Number(x)).toFixed(2);
  $("estimates").innerHTML = grid(
    ["左侧", "右侧", "同源组数", "指标", "左减右", "95% 重采样区间"],
    D.sensitivity.map((r) => [
      enc(nick(r.left)),
      enc(nick(r.right)),
      num(+r.groups),
      fields[r.metric],
      pp(r.delta),
      pp(r.low) + " 至 " + pp(r.high),
    ]),
  );
}
function extended() {
  $("pairs").innerHTML = grid(
    [
      "候选组合",
      "参考字段",
      "能配对",
      "两路一致",
      "相同且错",
      "错在几份",
      "无法配对",
    ],
    D.pairs.map((z) => [
      enc(label(z.left)) + " + " + enc(label(z.right)),
      z.total,
      z.paired,
      z.agree,
      z.same_wrong,
      z.with_same_error,
      z.unpaired,
    ]),
  );
  const keys = [
    "apple",
    "PP-OCRv6_medium",
    "PP-OCRv5_mobile",
    ...groups.local.slice(3),
  ];
  const cell = (s, k) => (s && s.rates[k] != null ? pct(s.rates[k]) : "—");
  const checks = (s) =>
    s ? num(s.counts.hits || 0) + " / " + num(s.counts.checks) : "—";
  $("extended").innerHTML = grid(
    [
      "本机方案",
      "96 份内容",
      "另 86 份",
      "96 份数字",
      "整份 /96",
      "条件 /44 份",
      "局部 /96 份",
      "64 表格 F1",
    ],
    keys.map((k) => {
      const r = D.extension[k],
        s = r.scope;
      return [
        enc(label(k)),
        cell(s.full, "content"),
        cell(r.extra, "content"),
        cell(s.full, "numbers"),
        num(s.full.counts.verified_full || 0),
        checks(s.checks),
        checks(s.partial),
        cell(s.tables, "cell"),
      ];
    }),
  );
  const z = ["apple", "apple_3x"].map((k) => D.extension[k].scope.tables);
  $("extraText").innerHTML =
    '<h3>只放大图片，会让表格更好吗</h3><p>在 64 张最大边不超过 700 像素的表格上，用同一台 Mac 跑 Apple Vision，第二次只把图片长宽各放大 3 倍。匹配格增加，但能交付结构的文件数反而减少，两次都没有一张表完全还原。</p><div class="scroll">' +
    grid(
      [
        "图像",
        "有可用表的文件",
        "结构 F1",
        "单元格 F1",
        "匹配格 / 13,253",
        "整表完全匹配",
        "失败",
      ],
      z.map((s, i) => [
        i ? "长宽各 3 倍" : "原图",
        s.any_table + "/64",
        cell(s, "shape"),
        cell(s, "cell"),
        num(s.counts.cells_ok),
        s.counts.tables_ok || 0,
        s.status.failed || 0,
      ]),
    ) +
    '</div><p class="note">fin-136598 的放大结果中，Constant 与 International 两个锚点都覆盖第 2 行第 8 列。保持网格校验，按失败计。64 张表均在分母内。</p>';
}
function methods() {
  const labels = {
    v6: "按 PP-OCRv6 替换",
    v5_v6: "v5 和 v6 一致才替换",
    qwen_v6: "Qwen4 和 v6 一致才替换",
    notify: "Qwen4、v6 有分歧就提醒",
  };
  $("agreement").innerHTML = grid(
    [
      "以 MinerU 为原值",
      "建议替换",
      "修对 /19",
      "误改 /76",
      "送审",
      "送审中原本有错",
      "送审中原本正确",
    ],
    Object.entries(labels).map(([k, t]) => {
      const z = D.agreement[k];
      return [
        t,
        z.replace,
        z.fixed,
        z.spoiled,
        z.review,
        z.escalated_error,
        z.escalated_good,
      ];
    }),
  );
  $("tokenControl").innerHTML =
    '<div class="scroll">' +
    grid(
      ["上限", "实际输出", "其中推理", "停止标志"],
      D.control.requests.map((x) => [
        num(x.limit),
        num(x.completion),
        num(x.reasoning),
        enc(x.finish),
      ]),
    ) +
    "</div><details><summary>单独查看 16384 上限返回的表格</summary>" +
    D.control.tables
      .map((t, i) => gridTable(t, D.control.shapes[i], new Set(), i + 1))
      .join("") +
    "</details>";
  const X = E.wps_json.docs;
  const lines = Object.values(X).flatMap((d) =>
    d.pages.flatMap((p) => p.coords || []),
  );
  const checked = lines.filter((t) => t.center != null);
  const notes = [
    [
      "为什么文字分高，整份分仍低",
      "全文按原页顺序连接，NFC 规范化后去掉空白，逐份计算最少编辑次数。内容准确率取 1 减去编辑总数除以 8,272。严格文本保留空格和换行。整份通过还检查逐页对应、英文单词边界、数字序列、完整表格和投影警告。重排的字会降低内容分，正确文字也可能放错格。",
    ],
    [
      "从 1.15% 追到具体金额",
      "MinerU VLM 的 95 次编辑中，错误字符映射样本占 60 次，其余分别为河流水质 14 次、双栏经费 12 次、林地 4 次、能耗 3 次、交替表格 2 次。编辑次数不等于业务错误数。看格位时，按页、表序、锚点、跨度、文字查交集，再按返回格与参考格的总数计算 F1。",
    ],
    [
      "WPS JSON 的坐标能否直接使用",
      "在成功的 27 页中，" +
        num(lines.filter((x) => x.box).length) +
        " / " +
        num(lines.length) +
        " 个行框可换算到原件页坐标。只有 " +
        checked.length +
        " 行满足同页唯一精确文字匹配且至少 3 字的条件，可用 PDF 文字层位置交叉检查。可换算不保证框正确，纯扫描页也不能靠这种方式验框。",
    ],
    [
      "Word 转换与真实版式",
      "解析 DOCX 的逻辑表格、水平和垂直合并，用分节标记辅助绑定原页。正文分节与物理打印页是两种证据。Word 页签使用 LibreOffice 在本机实际渲染，字体和分页会变化。卫生规范原第 12 至 15 页的四个逻辑页打印成了五页。没有用打印后的纸张替换原件或答案。",
    ],
    [
      "可用性与成本",
      "WPS 的两种格式各成功 13 份、27 页。原第 5 页流程图和第 44 页生长曲线均遭 HTTP 403 拒绝，不能据此评价图表能力。按公开首档每页 0.10 元，各估 2.70 元，实扣未知。其他服务无可靠账单。本地 CPU、渲染、网络、排队和重试成本不宜混算。样本过少，P95 仅描述本轮。",
    ],
    [
      "复核边界",
      "本页只展示授权的合成与公开样本。没有用采购资料打分。Magpie 名称是所请求的路由，不能据此验证背后的权重。历史 MinerU 结果只做离线回放。部分解析器没有表格通道。程序只能评价交付的结构，无法直接证明模型本身看不懂表。",
    ],
  ];
  $("methodText").innerHTML =
    notes
      .map(
        ([q, a]) =>
          "<details><summary>" + q + "</summary><p>" + a + "</p></details>",
      )
      .join("") +
    '<p class="note">方法参考 <a target="_blank" rel="noopener" href="https://github.com/opendatalab/OmniDocBench">OmniDocBench</a> 与 <a target="_blank" rel="noopener" href="https://github.com/allenai/olmocr">olmOCR</a>。本次没有发布上游官方分数。费用依据 <a target="_blank" rel="noopener" href="https://open.wps.cn/documents/app-integration-dev/docs-center/price/detail">WPS 开放平台价目</a>。</p>';
  const downloads = {
    "summary.csv": "服务汇总",
    "documents.csv": "逐份指标",
    "forms.csv": "11 页检查",
    "cases.csv": "103 项对照",
    "agreement.csv": "95 个字段的替换模拟",
    "sensitivity.csv": "配对差值与重采样",
    "extension.csv": "扩展样本",
    "pairs.csv": "扩展字段对照",
  };
  $("downloads").innerHTML = Object.entries(downloads)
    .filter(([v]) => D.csv[v])
    .map(([v, t]) => btn("get", v, t + " ↓"))
    .join("");
  $("hash").textContent =
    "CSV 中比例按 0–1 存储。空单元格代表缺失或不适用。评分策略 " +
    D.policy +
    " · 本机证据 SHA-256 " +
    D.sha256;
}
function zoom(which) {
  const x = D.cases.find((x) => x.id === question);
  const img = which === "word" ? O[unit].word[wordN - 1] : source();
  const src =
    which === "crop"
      ? "data:image/png;base64," + D.images[x.image]
      : "data:image/jpeg;base64," + img.jpg;
  $("zoomName").textContent =
    which === "crop"
      ? "复核题 #" + x.id
      : which === "word"
        ? "Word 打印页 " + wordN
        : localName();
  $("zoomPane").innerHTML =
    '<img src="' + src + '" alt="原件放大查看" data-do="fit">';
  $("zoom").showModal();
  $("zoomPane").scrollTop = $("zoomPane").scrollLeft = 0;
}
document.addEventListener("click", (e) => {
  const a = e.target.closest("[data-do]");
  if (!a) return;
  const v = a.dataset.val;
  switch (a.dataset.do) {
    case "matrixMetric":
      fileMatrix(v);
      break;
    case "sceneMode":
      scenarioMatrix(v);
      break;
    case "inspect": {
      const [k, u, f] = v.split("|");
      const d = E[k].docs[u];
      const bad = d.pages.findIndex((p) =>
        f === "cell"
          ? p.miss?.length
          : f === "numbers"
            ? p.fields?.some((x) => x.status !== "一致")
            : p.score?.edits || p.score?.missing,
      );
      gotoPage(
        u,
        bad < 0 ? 1 : bad + 1,
        k,
        f === "cell" ? "tables" : f === "numbers" ? "fields" : "diff",
      );
      break;
    }
    case "mode":
      mode = v;
      sort = "";
      direction = -1;
      scores();
      break;
    case "sort":
      direction = sort === v ? -direction : -1;
      sort = v;
      scores();
      break;
    case "get": {
      const down = document.createElement("a");
      down.href = "data:text/csv;base64," + D.csv[v];
      down.download = "DocBench-" + v;
      down.click();
      break;
    }
    case "story":
      showStory(+v);
      break;
    case "selectEngine": {
      const u =
        mode === "text"
          ? E[v].s.worst_doc
          : mode === "forms"
            ? "health12"
            : unit;
      gotoPage(
        u,
        u === unit ? pn : 1,
        v,
        mode === "forms" || mode === "numbers"
          ? "fields"
          : mode === "text"
            ? "diff"
            : "tables",
      );
      break;
    }
    case "prevPage":
    case "nextPage": {
      const dest =
        allpages[position() + (a.dataset.do === "prevPage" ? -1 : 1)];
      if (dest) gotoPage(...dest, engine, tab, false);
      break;
    }
    case "pick":
      gotoPage(unit, pn, v, tab, false, story);
      $("reader").scrollIntoView();
      break;
    case "tab":
      tab = v;
      evidence();
      break;
    case "toggleAll":
      showAll = !showAll;
      evidence();
      break;
    case "word":
      wordN = +v;
      evidence();
      break;
    case "boxes":
      boxes = !boxes;
      preview();
      break;
    case "jumpCase":
      $("caseGroup").value = "all";
      $("caseState").value = "";
      $("caseEngine").value = "PP-OCRv6_medium";
      $("search").value = "";
      question = +v;
      filterQuestions();
      $("questions").parentElement.scrollIntoView();
      break;
    case "question":
      question = +v;
      filterQuestions();
      break;
    case "fromCase": {
      const x = D.cases.find((x) => x.id === question);
      gotoPage(x.uid, x.num, v, "fields");
      break;
    }
    case "expandArticle": {
      const open = !$("article").querySelector("details:not([open])");
      $("article")
        .querySelectorAll("details")
        .forEach((el) => (el.open = !open));
      break;
    }
    case "zoom":
      zoom(v);
      break;
    case "close":
      $("zoom").close();
      break;
    case "fit":
      a.classList.toggle("fit");
      break;
  }
});
const links = [...document.querySelectorAll("nav a")];
const storySwitch = $("article").querySelector(
  'button[data-do="expandArticle"]',
);
$("article").addEventListener(
  "toggle",
  () => {
    const open = !$("article").querySelector("details:not([open])");
    storySwitch.setAttribute("aria-expanded", String(open));
    storySwitch.textContent = open ? "收起全部" : "展开全部";
  },
  true,
);
function highlight() {
  const now =
    links
      .filter(
        (x) =>
          $(x.hash.slice(1)).getBoundingClientRect().top < innerHeight * 0.35,
      )
      .at(-1) || links[0];
  for (const l of links) l.classList.toggle("sel", l === now);
}
window.addEventListener("scroll", highlight, { passive: true });
scores();
fileMatrix();
scenarioMatrix();
estimates();
showStory(0);
filterQuestions();
extended();
methods();
highlight();
