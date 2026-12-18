"use strict";
const $ = (id) => document.getElementById(id);
$("quickNew").onclick = (event) => {
  event.preventDefault();
  $("new").click();
};
$("fold").onclick = () => document.body.classList.toggle("folded");
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (x) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        x
      ],
  );
const pretty = (x) => esc(JSON.stringify(x, null, 2));
const count = (n) => (n ?? 0).toLocaleString("zh-CN");
function pct(x) {
  if (x == null) return "—";
  const n = (100 * x).toFixed(2);
  if (x < 1 && n === "100.00") return "＞99.99%";
  if (x > 0 && n === "0.00") return "＜0.01%";
  return (n === "-0.00" ? "−＜0.01" : n) + "%";
}
const date = (x) => new Date(x).toLocaleString("zh-CN", { hour12: false });
const btn = (txt, act, value = "", css = "link") =>
  '<button type="button" class="' +
  css +
  '" data-act="' +
  act +
  '" data-val="' +
  esc(value) +
  '">' +
  esc(txt) +
  "</button>";
const opt = (v, label = v, sel = false) =>
  '<option value="' +
  esc(v) +
  '" ' +
  (sel ? "selected" : "") +
  ">" +
  esc(label) +
  "</option>";
const hint = (s) => '<div class="hint">' + esc(s) + "</div>";
const badge = (s, cls = "") =>
  '<span class="pill ' + cls + '">' + esc(s) + "</span>";
const textLink = (txt, url, cl = "") =>
  '<a class="' + cl + '" download href="' + url + '">' + esc(txt) + "</a>";
const names = {
  writer: "Writer 导出",
  weasyprint: "网页导出",
  mapping: "错误字符映射",
  "wrong-cmap": "错误字符映射",
  chinese: "中文",
  serif: "衬线字体",
  sans: "无衬线字体",
  "synthetic-grid": "合成表格",
  merged: "合并单元格",
  handwritten: "中文手写",
  brush: "仿写局部线",
  "hand-grid": "仿写全线表",
  simple: "普通表格",
  serial: "多页混排",
  english: "英文",
  illumination: "实拍光照",
  scanning: "实体扫描",
  skew: "实拍倾斜",
  warping: "纸张弯曲",
  "screen-photography": "屏摄",
  native: "原生 PDF",
  mixed: "混合 PDF",
  scan: "扫描 PDF",
  table: "表格",
  form: "中文表单",
  upload: "上传文件",
  full: "全文",
  partial: "局部标注",
  tables: "表格结构",
  checks: "条件检查",
  none: "无答案",
  "text-only": "纯文字 PDF",
  "wrong-ocr": "错误文字层",
  long: "长文档",
  multipage: "多页",
  columns: "双栏",
  grid: "网格表格",
  photo: "模拟拍照",
  tilt: "倾斜",
  dense: "密集",
  low: "低清",
  prose: "段落",
  borderless: "无线表格",
  continuation: "续表",
  alternating: "交替页面",
  double: "同页双表",
  "blank-page": "含空白页",
  "simulated-brush": "仿手写",
  reverse: "逆序写入",
  row: "逐行写入",
  dev: "开发",
  test: "测试",
  val: "验证",
  stress: "压力",
  user: "自建",
};
const label = (k) => (Object.hasOwn(names, k) ? names[k] : k);
const tagLabel = (k) => {
  const tags = {
    native: "原始写入顺序",
    partial: "断线表格",
    scan: "清晰扫描版",
    mixed: "同页图文混排",
    handwritten: "真人手写行",
  };
  return Object.hasOwn(tags, k) ? tags[k] : label(k);
};
const statuses = {
  ok: "已返回",
  failed: "失败",
  timeout: "超时",
  empty: "空结果",
  completed: "已完成",
  interrupted: "已中断",
  running: "运行中",
  paused: "已暂停",
  invalid: "无效",
  queued: "排队中",
  validating: "校验输入",
};
const measuring = {
  content: "内容 1−CER",
  strict: "严格 1−CER",
  literal: "原始文本 1−CER",
  literal_exact: "原始文本全对率",
  strict_full: "逐页严格与结构通过率",
  nonempty_cell: "非空单元格 F1",
  numeric_cell: "含数字单元格 F1",
  content_cer: "内容 CER",
  strict_cer: "严格 CER",
  numbers: "数字序列 1−ER",
  numeric_docs: "数字序列全对率",
  content_exact: "内容全对率",
  strict_exact: "严格文本全对率",
  full: "整份通过率（含告警拦截）",
  matched_full: "整份匹配率（告警前）",
  grouped: "数字序列（去千分位空格）",
  unlocated_full: "缺少分页的全文占比",
  page: "逐页内容通过率",
  cell: "单元格 F1",
  shape: "格位与跨度 F1",
  table: "整表 F1",
  checks: "局部检查通过率",
  q_absent: "指定内容排除",
  q_present: "指定内容存在",
  q_block: "内容块命中",
  q_entity: "实体片段命中",
  q_table: "表格关系",
  q_math: "公式字面命中",
  q_order: "阅读顺序",
};
const statusBadge = (k) =>
  badge(
    statuses[k] || k,
    k === "ok" || k === "completed"
      ? "ok"
      : ["invalid", "failed", "timeout"].includes(k)
        ? "bad"
        : "warn",
  );
const currentKey = "docbench-current";
let init = { packs: [], engines: [], history: [] },
  view = 0,
  modal = 0,
  route = "",
  seenTimer,
  pollTimer,
  cacheURL;
let resultView, previewState, launch, setState;
const sid = (k) => encodeURIComponent(k);
function notice(s) {
  if ($("modal").open && $("formError")) {
    $("formError").textContent = s;
    return;
  }
  $("toast").textContent = s;
  clearTimeout(seenTimer);
  seenTimer = setTimeout(() => ($("toast").textContent = ""), 5600);
}
async function call(url, body, blob = false) {
  const opts = {
    cache: "no-store",
    headers: {
      "X-DocBench": document.querySelector('meta[name="docbench"]').content,
    },
  };
  if (body !== undefined) {
    opts.method = "POST";
    if (body instanceof FormData) opts.body = body;
    else {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
  }
  const r = await fetch(url, opts);
  if (!r.ok) {
    let err = {};
    try {
      err = await r.json();
    } catch {}
    throw Error(err.message || err.detail?.[0]?.msg || "请求失败 " + r.status);
  }
  return blob ? r : r.json();
}
function go(hash) {
  if (location.hash === "#" + hash) render();
  else location.hash = hash;
}
function hide() {
  if ($("modal").open) $("modal").close();
  cleanup();
}
function cleanup() {
  modal++;
  previewState = null;
  launch = null;
  if (cacheURL) {
    URL.revokeObjectURL(cacheURL);
    cacheURL = null;
  }
}
$("modal").addEventListener("cancel", cleanup);
function dialog(title, body, sub = "", big = false) {
  cleanup();
  $("modal").className = big ? "big" : "";
  $("panel").innerHTML =
    '<div class="modalhead row"><div><h2 id="dialogTitle">' +
    esc(title) +
    "</h2>" +
    sub +
    "</div>" +
    btn("×", "close", "", "close") +
    '</div><div role="alert" class="error" id="formError"></div>' +
    body;
  if (!$("modal").open) $("modal").showModal();
  $("modal").scrollTop = 0;
  return modal;
}
const metric = (s, num, sub, focus = false) =>
  '<div class="metric"><div class="label">' +
  esc(s) +
  '</div><b class="' +
  (focus ? "focus" : "") +
  '">' +
  esc(num) +
  "</b>" +
  hint(sub) +
  "</div>";
function table(cols, body) {
  return (
    '<div class="scroll"><table><thead><tr>' +
    cols.map((n) => "<th>" + esc(n) + "</th>").join("") +
    "</tr></thead><tbody>" +
    body +
    "</tbody></table></div>"
  );
}
function errBox(e) {
  return '<div class="block bad">' + esc(e.message || e) + "</div>";
}
const tagOptions = (obj, all) =>
  opt("", all) +
  Object.entries(obj)
    .map(([k, n]) =>
      opt(k, (all === "全部标签" ? tagLabel(k) : label(k)) + " · " + n),
    )
    .join("");
function packName(k) {
  return init.packs.find((o) => o.pack === k)?.title || k;
}
function engines(id) {
  return init.engines.find((e) => e.id === id);
}
const historyName = (h) =>
  h.id.slice(-6) +
  " · " +
  h.label +
  " · " +
  packName(h.pack) +
  " · " +
  count(h.total) +
  " 份 · " +
  date(h.created);
function welcome() {
  return (
    '<section class="card inner empty space"><h2>开始第一次本地评测</h2><p class="hint">建议先用 PyMuPDF 测试配对集中的原生 PDF，无需网络或密钥。</p>' +
    btn("新建评测", "new", "starter", "primary") +
    "</section>"
  );
}
async function render() {
  clearTimeout(pollTimer);
  $("toast").textContent = "";
  let id = ++view;
  let [tab, arg] = location.hash.slice(1).split("/");
  tab = tab || "home";
  route = tab;
  document
    .querySelectorAll("nav a")
    .forEach((a) =>
      a.classList.toggle(
        "on",
        a.hash === "#" + (["run", "batch"].includes(tab) ? "history" : tab),
      ),
    );
  try {
    const obj = await call("/api/init");
    if (id !== view) return;
    init = obj;
    const latest = init.history[0];
    $("latestTask").innerHTML = latest
      ? `<small>最近运行</small><b>${esc(latest.label)}</b><small>${esc(packName(latest.pack))} · ${count(latest.total)} 份</small><a class="primary button" href="${runLink(latest)}">${latest.batch ? "查看对照" : "查看报告"}</a>`
      : "";
    $("queueCount").textContent = "";
    if (!["home", "history"].includes(tab)) refreshQueueCount(id);
    $("place").textContent =
      {
        home: "工作台",
        history: "运行记录",
        run: "评测报告",
        batch: "服务对照",
        sets: "数据集",
        review: "人工复核",
        cases: "错误案例",
        audit: "离线复核",
        services: "解析服务",
        rules: "评分说明",
        api: "API 接入",
      }[tab] || "工作台";
    $("connection").textContent = init.shared ? "共享工作区" : "本机运行";
    document.title = $("place").textContent + " · DocBench";
    if (tab === "home" || tab === "history")
      return await workspace(id, tab === "home");
    if (tab === "review")
      return await reviewPage(id, location.hash.slice(1).split("/"));
    if (tab === "batch") return await batchPage(arg, id);
    if (tab === "audit") return await formsAudit(id, arg);
    if (tab === "cases") return await caseLibrary(id);
    if (tab === "services") return servicePage();
    if (tab === "api") return apiPage();
    if (tab === "sets") {
      showSets(arg);
      return;
    }
    if (tab === "rules") {
      rules();
      return;
    }
    if (tab === "run" && arg && !init.history.some((h) => h.id === arg))
      throw Error("未找到该批次");
    const selected = tab === "run" ? arg : localStorage.getItem(currentKey);
    const run = init.history.find((h) => h.id === selected) || init.history[0];
    if (!run) {
      $("main").innerHTML = "<h1>评测工作台</h1>" + welcome() + tiles();
      return;
    }
    localStorage.setItem(currentKey, run.id);
    await openReport(run, id);
  } catch (e) {
    if (id === view) $("main").innerHTML = errBox(e);
  }
}
function tiles() {
  return (
    '<section class="grid space">' +
    init.packs
      .map(
        (x) =>
          '<article class="tile card"><div class="row">' +
          badge(x.pack) +
          "<small>" +
          count(x.pages) +
          " 页</small></div><h2>" +
          esc(x.title) +
          "</h2><div><strong>" +
          count(x.count) +
          "</strong> 份 · " +
          count(x.groups) +
          " 个分组</div>" +
          hint(x.info.coverage) +
          '<div class="row">' +
          btn("样本与答案 →", "pack", x.pack) +
          btn("新建评测", "new", x.pack, "small") +
          "</div></article>",
      )
      .join("") +
    "</section>"
  );
}
async function showSets(k) {
  if (!k) {
    $("main").innerHTML =
      "<h1>数据集</h1>" +
      hint("按评分范围分别查看。来源分组数不等于独立业务样本量。") +
      tiles();
    return;
  }
  const v = view;
  $("main").innerHTML = hint("读取清单…");
  try {
    const s = await call("/api/pack/" + sid(k));
    if (v !== view) return;
    const tracks = s.seal.tracks;
    let tags = {};
    s.rows.forEach((r) =>
      r.tags.forEach((t) => (tags[t] = (tags[t] || 0) + 1)),
    );
    setState = { ...s, k, page: 1 };
    $("main").innerHTML =
      '<div class="row"><div>' +
      btn("← 全部数据集", "sets") +
      "<h1>" +
      esc(s.seal.title) +
      "</h1></div>" +
      btn("用这套数据评测", "new", k, "primary") +
      '</div><div class="block faint space">' +
      esc(s.seal.info.coverage) +
      '<div class="mono">SHA-256 ' +
      esc(s.seal.sha256) +
      '</div></div><div class="card space"><div class="line pad filters"><select id="setTrack">' +
      tagOptions(tracks, "全部类别") +
      '</select><select id="setTag">' +
      tagOptions(tags, "全部标签") +
      '</select><input id="setQuery" placeholder="样本 ID / 来源文件"><span class="right">' +
      btn("测试勾选项", "multi", "", "small") +
      '</span></div><div id="setRows"></div></div>';
    setState.selected = new Set();
    for (const key of ["setTrack", "setTag", "setQuery"])
      $(key).oninput = () => {
        s.page = 1;
        setState.page = 1;
        setRows();
      };
    setRows();
  } catch (e) {
    if (v === view) $("main").innerHTML = errBox(e);
  }
}
function pager(p, total, act) {
  return (
    '<div class="row pad"><small>' +
    count(total) +
    " 份 · 第 " +
    p +
    " / " +
    Math.max(1, Math.ceil(total / 25)) +
    ' 页</small><div class="line">' +
    (p > 1 ? btn("上一页", act, p - 1, "small") : "") +
    (total > 25 * p ? btn("下一页", act, p + 1, "small") : "") +
    "</div></div>"
  );
}
function setRows() {
  let s = setState,
    p = s.page;
  const a = s.rows.filter(
    (r) =>
      (!$("setTrack").value || r.track === $("setTrack").value) &&
      (!$("setTag").value || r.tags.includes($("setTag").value)) &&
      (r.id + " " + r.source)
        .toLowerCase()
        .includes($("setQuery").value.toLowerCase()),
  );
  $("setRows").innerHTML =
    table(
      ["选择", "样本", "类型", "页数", "标注范围", "标签", ""],
      a
        .slice((p - 1) * 25, p * 25)
        .map(
          (r) =>
            '<tr><td><input type="checkbox" aria-label="勾选 ' +
            esc(r.id) +
            '" data-pick="' +
            esc(r.id) +
            '" ' +
            (s.selected.has(r.id) ? "checked" : "") +
            "></td><td>" +
            btn(r.id, "sample", r.id) +
            (r.split === "user" ? hint(r.source) : "") +
            "</td><td>" +
            esc(label(r.track)) +
            "</td><td>" +
            r.pages +
            "</td><td>" +
            badge(label(r.scope)) +
            "</td><td>" +
            esc(r.tags.join(" · ")) +
            "</td><td>" +
            btn("看原件", "sample", r.id) +
            "</td></tr>",
        )
        .join(""),
    ) + pager(p, a.length, "setPage");
  document.querySelector("[data-act=multi]").textContent =
    "测试已选 " + s.selected.size + " 份";
}
function rules() {
  $("main").innerHTML =
    '<h1>评分说明</h1><div class="card inner help space narrow">' +
    [
      [
        "先看覆盖范围",
        "全文样本、表格裁剪和局部检查采用不同标准。标成“—”表示该指标不适用。没有标准答案的上传文件仅展示输出。失败、超时及空结果按空预测计分，已暂停的报告只包含已提交条目。",
      ],
      [
        "文本与数字",
        "原始文本使用接口原字符串（可能含标记）。严格文本对声明的 Markdown / HTML 先做文字投影，统一换行符。内容模式另做 NFC 并删除所有空白，可能掩盖单词边界错误。CER 是字符编辑距离之和除以参考字符数之和。1−CER 可为负，不截断。数字按出现顺序比较带符号、分组、小数、百分号的词元。数字全对不保证字段归属正确。",
      ],
      [
        "表格与分页",
        "表格逐页、按出现顺序比较。非空单元格和含数字单元格另报 F1，避免空格子掩盖内容错误。格位 F1 检查行、列和跨行跨列。单元格 F1 还比较文本，整表 F1 要求整张表所有格都匹配。纯文字输出没有结构时无法命中。全文与结构通过要求页数、忽略空白的逐页内容、英文字母词序列、数字序列和表格全对且没有投影告警。逐页严格与结构通过另要求逐页保留空白的文本一致。它不涵盖坐标、图片含义或版式还原。",
      ],
      [
        "局部证据",
        "OmniDocBench、XFUND 检查局部片段，不代表全文准确率。olmOCR 检查有无、顺序及表格关系，公式只比较字面。baseline 项不计分。这里的指标为本地诊断，不可与官方排行榜直接比较。",
      ],
      [
        "自动判定与复核",
        "比对依据是未舍入的后台计数。数字、内容、格位或条件有明确差异时提示不匹配。主项一致但严格文本有差异、存在警告或条件未执行时提示存疑。仅在标注范围内符合不保证整份业务文档正确。空结果、超时及失败归为执行异常。无可执行标注时不推断准确率。人工意见绑定原始记录版本，保存在独立复核日志中。",
      ],
      [
        "预览与溯源",
        "分数由后端从封存的标准答案和预测计算。原件预览是渲染副本，不参与评分。可对照另一渲染器、下载原件及原始响应。模型的 HTML、Markdown 只作为文本显示。发现映射差异时先检查“原始输出”。",
      ],
      [
        "测试边界",
        "同源变体按组解释，不得按独立业务文档计算置信区间。自定义接口可在解析服务页登记，其他外部引擎在配置文件中登记。令牌只放在环境变量中。外部调用前请确认授权、数据许可、费用和隐私要求。",
      ],
    ]
      .map(([k, s]) => "<h2>" + k + "</h2><p>" + s + "</p>")
      .join("") +
    "</div>";
}

function newRun(pack, ids, clone, engine) {
  if (!init.packs.length) return upload();
  if (!init.engines.length) return notice("没有可用服务，请先检查服务配置");
  const target =
    init.packs.find((x) => x.pack === pack) ||
    init.packs.find((x) => x.pack === "starter") ||
    init.packs[0];
  const form = `<div class="form compose">
    <div class="configBody">
      <section><div class="row"><h3>评测数据</h3>${btn("上传文件", "uploadNew")}</div>
        <label>数据集<select id="packs" ${ids ? "disabled" : ""}>${init.packs.map((s) => opt(s.pack, s.title, s.pack === target.pack)).join("")}</select></label>
        <div id="selector"></div><div id="chosen" class="faint">正在读取清单…</div>
      </section>
      <section><div class="row"><h3>解析服务 <small id="serviceTotal"></small></h3><button type="button" id="addTarget" class="small">＋ 添加对照服务</button></div>
        <div id="targets"></div>
      </section>
    </div>
    <div class="compose-foot"><div id="warning"></div><div class="action"><small id="volume"></small>${btn("取消", "close", "", "")}<button type="button" class="primary" id="submitRun" disabled>开始评测</button></div></div>
  </div>`;
  const m = dialog(
    "新建评测",
    form,
    hint("所有服务使用相同的文件、顺序和标准答案，按选择顺序依次运行。"),
  );
  $("modal").className = "compose-modal";
  launch = { ids, seq: 0, targets: [] };
  const l = launch;
  $("panel").querySelector("[data-act=uploadNew]").onclick = upload;
  function rowConfig(el) {
    const e = engines(el.querySelector("select").value);
    return {
      engine: e.id,
      revision: e.revision,
      params: el.querySelector("textarea").value,
      timeout: Number(el.querySelector("input").value),
    };
  }
  function add(e, snapshot = false) {
    if (l.targets.length >= 16) return;
    const first = !l.targets.length;
    const row = document.createElement("div");
    row.className = "target";
    row.innerHTML = `<div class="line"><label>服务配置<select ${first ? 'id="engine"' : ""}>${init.engines.map((o) => opt(o.id, o.label, o.id === e.id)).join("")}</select></label>
      <label class="seconds">超时（秒）<input type="number" min="1" max="86400" ${first ? 'id="timeout"' : ""}></label>
      ${first ? "" : '<button class="small remove" aria-label="移除服务" title="移除服务">×</button>'}</div>
      <div class="hint endpoint" ${first ? 'id="endpoint"' : ""}></div>
      <details ${first ? "open" : ""}><summary>解析参数 · JSON</summary>
      <textarea rows="4" aria-label="解析参数 JSON" spellcheck="false" ${first ? 'id="params"' : ""}></textarea>
      <div class="row"><small>请勿在参数中填写凭证</small><button class="link reset">恢复默认值</button></div></details>`;
    $("targets").append(row);
    l.targets.push(row);
    const service = row.querySelector("select");
    const reset = (snapshot = false) => {
      const selected = engines(service.value);
      const current = snapshot ? clone.engine : selected;
      row.querySelector("input").value = current.timeout;
      row.querySelector("textarea").value = JSON.stringify(
        current.params,
        null,
        2,
      );
      row.querySelector(".endpoint").textContent = [
        selected.version,
        selected.url || (selected.external ? "本地命令" : "本机读取"),
        selected.key_env
          ? (selected.credential_ready ? "已配置凭证 · " : "未设置 ") +
            selected.key_env
          : "",
      ]
        .filter(Boolean)
        .join(" · ");
      ready(true);
    };
    if (!first)
      row.querySelector(".remove").onclick = () => {
        row.remove();
        l.targets = l.targets.filter((x) => x !== row);
        ready(true);
      };
    service.onchange = () => reset();
    row.querySelector(".reset").onclick = () => reset();
    row
      .querySelectorAll("input, textarea")
      .forEach((el) => (el.oninput = () => ready(true)));
    reset(snapshot);
  }
  function ready(reset = false) {
    if (modal !== m) return;
    const warnings = [],
      errors = [];
    let total = 0;
    let cloud = false;
    const targets = l.targets.map(rowConfig);
    const seen = new Set();
    targets.forEach((cfg, i) => {
      const e = engines(cfg.engine);
      let params;
      try {
        params = JSON.parse(cfg.params);
      } catch {}
      if (!params || typeof params !== "object" || Array.isArray(params))
        errors.push(e.label + " 的参数须是 JSON 对象");
      if (
        !Number.isInteger(cfg.timeout) ||
        cfg.timeout < 1 ||
        cfg.timeout > 86400
      )
        errors.push(e.label + " 的超时范围为 1–86400 秒");
      const key = JSON.stringify([cfg.engine, cfg.timeout, params]);
      if (seen.has(key)) errors.push("服务和参数重复，请调整后运行");
      seen.add(key);
      if (!e.credential_ready)
        errors.push("请先设置 " + e.key_env + " 并重启服务");
      if (
        l.expected &&
        l.hasImages &&
        ["pymupdf", "pypdf", "pdfium"].includes(e.kind)
      )
        errors.push(e.label + " 仅支持 PDF，请改选图片解析服务");
      if (!e.external) return;
      const dpi = e.kind === "vision" ? params?.dpi : params?.docbench_page_dpi;
      const calls = (dpi ? l.pages : l.files) || 0;
      total += calls;
      if (e.kind === "mineru_cloud") cloud = true;
      warnings.push(
        i +
          1 +
          ". " +
          e.label +
          " · " +
          (e.url || "外部命令") +
          " · " +
          (dpi
            ? "按页发送 PNG，PDF " + dpi + " DPI"
            : e.kind === "command"
              ? "执行命令"
              : "发送原件") +
          " · 最多 " +
          count(calls) +
          (e.kind === "mineru_cloud"
            ? " 份原件上传至 MinerU 公有云，另含申请、轮询和下载，可能计费"
            : e.kind === "command"
              ? " 次命令"
              : " 次请求") +
          (e.kind === "scantext" && e.url.startsWith("http:")
            ? " · HTTP 明文传输凭证和文件"
            : ""),
      );
    });
    if (reset) {
      $("warning").innerHTML =
        (errors.length
          ? '<div class="error">' + esc(errors.join("。")) + "</div>"
          : "") +
        (warnings.length
          ? `<div class="block warn"><div id="costNote">${warnings.map(esc).join("<br>")}</div>
        <label class="check"><input type="checkbox" id="allow" ${!l.expected ? "disabled" : ""}>我已核对以上服务、传输范围和费用，允许本次调用</label></div>`
          : "");
      if ($("allow")) $("allow").onchange = () => ready();
    }
    $("volume").textContent = l.expected
      ? count(l.files) +
        " 份 × " +
        targets.length +
        " 项服务" +
        (total
          ? " · 最多 " +
            count(total) +
            (cloud ? " 次外部处理（不含轮询等请求）" : " 次外部调用")
          : "")
      : "";
    $("addTarget").disabled = targets.length >= 16 || !!l.pending;
    $("serviceTotal").textContent = targets.length;
    $("submitRun").disabled =
      !l.expected ||
      !!errors.length ||
      !targets.length ||
      (warnings.length && !$("allow")?.checked) ||
      !!l.pending;
  }
  function query() {
    return ids
      ? { pack: $("packs").value, ids }
      : {
          pack: $("packs").value,
          track: $("track").value,
          tag: $("tag").value,
          split: $("split").value,
          limit: Number($("limit").value),
          seed: Number($("seed").value),
        };
  }
  async function update(reset = false) {
    const seq = ++l.seq;
    l.expected = null;
    ready(true);
    $("chosen").textContent = "确认样本范围…";
    try {
      const pack = $("packs").value;
      if (reset && !ids) {
        $("selector").innerHTML = "";
        const data = await call("/api/select", { pack, limit: 1 });
        if (m !== modal || seq !== l.seq) return;
        const seal = data.seal;
        $("selector").innerHTML = `<div class="fields">
          <label>文件类别<select id="track">${tagOptions(seal.tracks, "全部类别")}</select></label>
          <label>场景标签<select id="tag">${tagOptions(data.tags, "全部标签")}</select></label>
          <label>划分<select id="split">${tagOptions(data.splits, "全部划分")}</select></label>
          <label>样本上限（0 为全部）<input id="limit" type="number" value="${seal.count <= 150 ? 0 : 20}" min="0" max="100000"></label>
          <label>抽样种子<input id="seed" type="number" value="42" min="0"></label></div>`;
        if (["starter", "extended", "office"].includes(pack))
          $("track").value = "native";
        for (const el of $("selector").querySelectorAll("input,select"))
          el.oninput = () => update();
      }
      if (
        !ids &&
        ["limit", "seed"].some((k) => !$(k).value || !$(k).validity.valid)
      )
        throw Error("请填写有效的上限和种子");
      const q = query();
      const s = await call("/api/select", q);
      if (m !== modal || seq !== l.seq) return;
      l.expected = s.selection;
      l.query = q;
      l.files = s.count;
      l.pages = s.pages;
      l.hasImages = Object.keys(s.formats).some((k) => k !== "pdf");
      $("chosen").innerHTML =
        `<b>${count(s.count)} 份文件 · ${count(s.pages)} 页 · ${count(s.groups)} 组</b>
       ${hint(s.seal.info.coverage)}
       <details><summary>样本清单${s.count > 30 ? "（前 30 份）" : ""}</summary>
       ${s.sample.map((x) => `<div class="source-name">${esc(x.split === "user" ? x.source : x.id)} · ${esc(label(x.scope))}</div>`).join("")}</details>`;
      ready(true);
    } catch (e) {
      if (m === modal && seq === l.seq) {
        l.expected = null;
        $("chosen").innerHTML = errBox(e);
        ready(true);
      }
    }
  }
  $("packs").onchange = () => update(true);
  $("addTarget").onclick = () => {
    const chosen = l.targets.map((t) => rowConfig(t).engine);
    add(init.engines.find((e) => !chosen.includes(e.id)) || init.engines[0]);
    l.targets.at(-1).querySelector("select").focus();
  };
  $("submitRun").onclick = async () => {
    if (l.pending || !l.expected || $("submitRun").disabled) return;
    const targets = l.targets.map(rowConfig);
    const body = {
      ...l.query,
      expected_selection: l.expected,
      allow: !!$("allow")?.checked,
    };
    l.pending = true;
    ready();
    try {
      const result =
        targets.length === 1
          ? await call("/api/runs", { ...body, ...targets[0] })
          : await call("/api/batches", { ...body, targets });
      if (m === modal) {
        hide();
        go(result.batch ? "batch/" + result.batch : "run/" + result.run);
      }
    } catch (e) {
      if (m === modal) notice(e.message);
    } finally {
      l.pending = false;
      ready();
    }
  };
  add(engines(clone?.engine.id || engine) || init.engines[0], !!clone);
  update(true);
}

function upload() {
  const m = dialog(
    "上传文件",
    `<div class="form">
    <label class="drop" id="drop">原件 · 支持拖入多份 PDF、JPG 或 PNG
    <input type="file" multiple id="file" accept=".pdf,.jpg,.jpeg,.png"></label>
    <div id="sha" class="mono"></div>
    <div class="fields sm">
    <label>数据集名称（选填）<input id="uploadTitle" maxlength="100" placeholder="默认使用文件名"></label>
    <label>文档类型<select id="type">${["upload", "native", "scan", "mixed"].map((s) => opt(s, label(s))).join("")}</select></label></div>
    <label>标准答案（选填）<input type="file" multiple id="answer" accept=".json,.txt"></label>
    <div class="hint">批量上传请用同名文件配对，例如 A.pdf 对应 A.json 或 A.txt。JSON 需含原件 SHA-256，UTF-8 TXT 用换页符 U+000C 分页。</div>
    <div id="pairs" class="sm"></div>
    <div class="block faint sm">没有答案的文件仅解析，不计算准确率。每批最多 50 份，单份原件 64 MiB、答案 8 MiB，整个请求限 75 MiB。
    <label class="check sm"><input type="checkbox" id="reviewed">我已核对每份原件与答案的对应关系、内容及页序</label></div>
    <div class="action">${btn("取消", "close", "", "")}<button id="submitUpload" class="primary" disabled>保存并选择服务</button></div></div>`,
    hint("导入只写入本机 datasets/，不会自动调用服务。"),
  );
  const items = (k) => Array.from($(k).files);
  const stem = (f) =>
    f.name
      .normalize("NFC")
      .replace(/\.[^.]+$/, "")
      .toLowerCase();
  function match() {
    $("formError").textContent = "";
    $("reviewed").checked = false;
    const files = items("file"),
      answers = items("answer");
    const one = files.length === 1 && answers.length === 1;
    const refs = new Map(answers.map((f) => [stem(f), f]));
    const sources = new Set(files.map(stem));
    let msg = "";
    if (files.length > 50) msg = "每批最多 50 份原件";
    else if (
      files.some((f) => f.size > 67108864) ||
      answers.some((f) => f.size > 8388608)
    )
      msg = "单个原件或答案过大";
    else if (
      [...files, ...answers].reduce((n, f) => n + f.size, 0) >
      75 * 1024 * 1024
    )
      msg = "请分批上传，单次请求最多 75 MiB";
    else if (sources.size !== files.length || refs.size !== answers.length)
      msg = "主文件名重复，无法唯一对应";
    else if (!one && files.length && answers.some((f) => !sources.has(stem(f))))
      msg = "部分答案无法匹配，请核对主文件名";
    $("pairs").innerHTML = files.length
      ? table(
          ["原件", "对应答案"],
          files
            .map(
              (f) =>
                `<tr><td>${esc(f.name)}</td><td>${esc((one ? answers[0] : refs.get(stem(f)))?.name || "无答案")}</td></tr>`,
            )
            .join(""),
        )
      : "";
    $("submitUpload").disabled = !!msg || !files.length;
    if (msg) notice(msg);
  }
  $("answer").onchange = match;
  $("file").onchange = async () => {
    match();
    const [f, ...rest] = items("file");
    $("sha").textContent = "";
    if (!f || rest.length || f.size > 67108864) return;
    const hash = await crypto.subtle.digest("SHA-256", await f.arrayBuffer());
    if (m === modal && $("file").files[0] === f)
      $("sha").textContent =
        "SHA-256 " +
        Array.from(new Uint8Array(hash), (x) =>
          x.toString(16).padStart(2, "0"),
        ).join("");
  };
  $("drop").ondragover = (e) => {
    e.preventDefault();
    $("drop").classList.add("dragging");
  };
  $("drop").ondragleave = () => $("drop").classList.remove("dragging");
  $("drop").ondrop = (e) => {
    e.preventDefault();
    $("drop").classList.remove("dragging");
    $("file").files = e.dataTransfer.files;
    $("file").onchange();
  };
  $("submitUpload").onclick = async () => {
    const files = items("file"),
      answers = items("answer");
    if (answers.length && !$("reviewed").checked)
      return notice("请先核对并确认答案");
    const body = new FormData();
    files.forEach((f) => body.append("files", f));
    answers.forEach((f) => body.append("answers", f));
    body.append("track", $("type").value);
    body.append("title", $("uploadTitle").value);
    body.append("reviewed", String($("reviewed").checked));
    $("submitUpload").disabled = true;
    try {
      const res = await call("/api/uploads", body);
      init = await call("/api/init");
      if (modal === m) newRun(res.pack);
    } catch (e) {
      if (modal === m) {
        notice(e.message);
        $("submitUpload").disabled = false;
      }
    }
  };
}

function showMetrics(obj, offline) {
  const r = obj.rates,
    c = obj.counts,
    n = obj.files;
  let items = "";
  if (c.texts) {
    items += metric(
      "内容 1−CER",
      pct(r.content),
      count(c.content_edits) + " 次编辑 / " + count(c.content_n) + " 字符",
      true,
    );
    items += metric(
      "严格 1−CER",
      pct(r.strict),
      count(c.strict_edits) + " 次编辑 · 保留空白",
    );
    items += metric(
      "数字序列全对率",
      pct(r.numeric_docs),
      count(c.numbers_exact) + " / " + count(c.numeric_docs) + " 份含数字",
    );
    items += metric(
      "逐页内容与结构通过率",
      pct(r.full),
      count(c.verified_full) + " / " + count(c.full) + " 份",
    );
  }
  if (c.checks)
    items += metric(
      "局部检查通过率",
      pct(r.checks),
      count(c.hits) + " / " + count(c.checks) + " 项",
      true,
    );
  if (c.tables || c.pred_tables) {
    items += metric(
      "单元格 F1",
      pct(r.cell),
      count(c.cells_ok) + " 个匹配 · " + count(c.cells) + " 个参考",
      !c.texts,
    );
    if (!c.texts)
      items +=
        metric(
          "格位与跨度 F1",
          pct(r.shape),
          count(c.shape_ok) + " 个结构匹配",
        ) + metric("整表 F1", pct(r.table), count(c.tables_ok) + " 张表全对");
  }
  items += metric(
    "正常返回",
    count(obj.status.ok) + " / " + count(n),
    "P95 " +
      (obj.p95 ?? 0).toFixed(2) +
      (offline ? " 秒 · 本机重放" : " 秒 · 仅解析"),
  );
  return '<div class="metrics">' + items + "</div>";
}
function breakdown(summary) {
  return table(
    ["指标", "结果", "统计量", "数量"],
    Object.entries(summary.rates)
      .filter(([k, v]) => v != null)
      .map(
        ([k, v]) =>
          "<tr><td>" +
          esc(measuring[k] || k) +
          "</td><td>" +
          pct(v) +
          "</td><td></td><td></td></tr>",
      )
      .join("") +
      Object.entries(summary.counts)
        .map(
          ([k, v]) =>
            "<tr><td></td><td></td><td>" +
            esc(k) +
            "</td><td>" +
            count(v) +
            "</td></tr>",
        )
        .join(""),
  );
}
function charts() {
  const { report: r, dimension: key, metric: k } = resultView;
  const values = Object.entries(r[key]).sort((a, b) => b[1].files - a[1].files);
  const bars = values
    .map(([name, m]) => {
      const rate = m.rates[k];
      return (
        '<div class="hbar"><span>' +
        esc(key === "tags" ? tagLabel(name) : label(name)) +
        " <small>(" +
        count(m.files) +
        ')</small></span><div class="track"><div class="fill ' +
        (k.endsWith("_cer") ? "loss" : "") +
        '" style="width:' +
        Math.min(100, Math.max(0, 100 * (rate ?? 0))) +
        '%"></div></div><strong>' +
        pct(rate) +
        "</strong></div>"
      );
    })
    .join("");
  $("chart").innerHTML = bars || hint("当前没有可分组的结果");
}
async function openReport(h, v) {
  const run = h.id;
  const intro =
    '<div class="row"><div><div class="eyebrow">文档解析评测　/　' +
    esc(packName(h.pack)) +
    "</div><h1>" +
    esc(h.label) +
    " " +
    statusBadge(h.status) +
    '</h1><div class="subline"><span>' +
    esc(date(h.created)) +
    '</span><span class="mono">' +
    esc(run) +
    "</span>" +
    '<span id="activeArgs"></span>' +
    btn("参数快照", "config", run) +
    "</div></div>" +
    '<div class="line"><select id="choose" aria-label="切换批次" style="max-width:260px">' +
    init.history.map((s) => opt(s.id, historyName(s), s.id === run)).join("") +
    "</select>" +
    (h.batch
      ? '<a class="button small" href="#batch/' + h.batch + '">返回服务对照</a>'
      : "") +
    btn("复用参数", "clone", run, "small") +
    "</div></div>";
  $("main").innerHTML = intro + '<div id="results" class="space"></div>';
  $("choose").onchange = () => go("run/" + $("choose").value);
  const ready = h.status === "completed" || h.status === "paused";
  if (!ready || h.status === "paused") {
    const ongoing = ["validating", "running", "queued"].includes(h.status);
    $("results").innerHTML =
      '<div class="card inner"><div class="row"><h2 id="progressTxt">' +
      esc(statuses[h.status]) +
      "　" +
      h.done +
      " / " +
      h.total +
      "</h2>" +
      (ongoing
        ? btn("暂停", "pause", run, "small")
        : h.status !== "invalid"
          ? btn("继续未提交项", "resume", run, "small")
          : "") +
      '</div><div class="track sm"><div id="progressBar" class="fill" style="width:' +
      (100 * h.done) / h.total +
      '%"></div></div><p id="progressNote" class="hint sm">' +
      esc(h.message || h.current) +
      "</p></div>";
    if (ongoing) {
      const poll = async () => {
        if (v !== view) return;
        try {
          let s = await call("/api/runs/" + run);
          if (v !== view) return;
          if (!["queued", "validating", "running"].includes(s.status)) {
            await render();
            return;
          }
          $("progressTxt").textContent =
            statuses[s.status] + "　" + s.done + " / " + s.total;
          $("progressBar").style.width = (100 * s.done) / s.total + "%";
          $("progressNote").textContent = s.message || s.current;
          pollTimer = setTimeout(poll, 800);
        } catch (e) {
          if (v === view) notice(e.message);
        }
      };
      pollTimer = setTimeout(poll, 300);
    }
    if (!ready || !h.done) return;
  }
  const [r, plan] = await Promise.all([
    call("/api/runs/" + run + "/report"),
    call("/api/runs/" + run + "/plan"),
  ]);
  if (v !== view) return;
  if (
    r.id !== plan.id ||
    r.selection !== plan.selection ||
    r.policy !== plan.policy ||
    r.total !== h.total ||
    r.summary.files !== h.done ||
    r.status !== h.status ||
    h.pack !== plan.pack
  )
    throw Error("报告与任务记录不一致，请重新载入并执行离线复核");
  const e = plan.engine,
    p = e.params;
  const summary = [
    e.kind === "pymupdf"
      ? "sort=" + p.sort + (p.tables ? " · " + (p.strategy || "lines") : "")
      : p.extraction_mode || p.model || "",
    p.docbench_page_dpi || e.kind === "vision"
      ? "逐页 " + (p.docbench_page_dpi || p.dpi) + " DPI"
      : "",
    e.version === "local" ? "" : e.version,
  ].filter(Boolean);
  $("activeArgs").textContent = summary.join(" · ");
  const o = r.summary,
    c = o.counts;
  const met = Object.keys(measuring).filter((k) => o.rates[k] != null);
  resultView = {
    run,
    report: r,
    dimension: Object.keys(r.track).length > 1 ? "track" : "tags",
    metric: met[0],
    page: 1,
    seq: 0,
  };
  const msg = [];
  if (e.kind === "offline")
    msg.push("耗时仅含本机读取和转换，未计入供应商的处理时间。");
  if (e.wps_format === "docx")
    msg.push("Word 多页结果按分节推定原页，字体和排版可能改变打印页码。");
  if (h.status !== "completed") msg.push("未完成批次，只显示已提交项。");
  if (!c.evaluated) msg.push("无可计分的标准答案，仅展示解析结果。");
  else if (c.evaluated !== o.files)
    msg.push("其中 " + (o.files - c.evaluated) + " 份无可评分答案。");
  if (c.checks)
    msg.push(
      "局部检查仅作诊断，不能推算全文准确率。未实现的条件 " +
        count(c.unsupported) +
        " 项。",
    );
  if (c.tables && !c.pred_tables)
    msg.push("本批未返回结构化表格，所有参考格均未命中。");
  if (o.files !== (o.status.ok || 0))
    msg.push("空结果、超时及失败条目按空预测计入分母。");
  const actions =
    '<div class="line"><div class="hint">' +
    count(o.files) +
    " 份文件 · " +
    count(o.groups) +
    " 个来源分组 · " +
    esc(r.policy) +
    '</div><div class="right line">' +
    btn("离线复核", "replay", run, "small") +
    btn("对比批次", "compare", run, "small") +
    ["results.csv", "report.json", "plan.json"]
      .map((x, i) =>
        textLink(
          ["导出 CSV", "报告 JSON", "运行清单"][i],
          "/api/runs/" + run + "/export/" + x,
          "button small",
        ),
      )
      .join("") +
    "</div></div>";
  const chart = met.length
    ? '<div class="dashboard"><section class="card inner"><div class="row"><h2>分组表现</h2><div class="filters line"><select id="dimension" aria-label="分组维度">' +
      ["track", "tags", "split"]
        .map((x, i) =>
          opt(x, ["按类别", "按标签", "按划分"][i], resultView.dimension === x),
        )
        .join("") +
      '</select><select id="metric" aria-label="指标">' +
      met.map((k) => opt(k, measuring[k])).join("") +
      '</select></div></div><div id="chart" ></div><div class="hint space">括号内为文件数，标签可重叠。— 表示无分母。图条仅画 0 到 100%，超出看数值。</div></section>' +
      '<section class="card inner"><div class="row"><h2>处理情况</h2><small>共 ' +
      count(o.files) +
      ' 份</small></div><div class="sm">' +
      ["ok", "empty", "failed", "timeout"]
        .map(
          (k) =>
            '<div class="legend">' +
            btn(statuses[k], "filter", k) +
            "<b>" +
            count(o.status[k]) +
            "</b></div>",
        )
        .join("") +
      '</div><div class="row sm"><small>“已返回”不代表正确</small>' +
      btn("全部指标 ↗", "metrics") +
      "</div></section></div>"
    : "";
  $("results").insertAdjacentHTML(
    "beforeend",
    actions +
      showMetrics(o, e.kind === "offline") +
      '<div class="line" id="reviewStrip"></div>' +
      (msg.length
        ? '<div class="block warn" style="margin-bottom:16px">' +
          esc(msg.join(" ")) +
          "</div>"
        : "") +
      chart +
      '<section class="card space" id="list"><div class="pad row"><h2>逐份核对</h2><div class="line filters"><select id="itemStatus" aria-label="结果状态">' +
      opt("", "全部状态") +
      opt("issue", "主项差异或提示") +
      [
        ["content", "内容差异（含标点与表示）"],
        ["strict", "严格文本差异"],
        ["numbers", "数字有误"],
        ["shape", "格位或跨度有误"],
        ["cell", "单元格差异"],
        ["table", "整表差异"],
        ["checks", "检查未通过"],
        ["full", "整份未通过"],
      ]
        .filter(([key]) => o.rates[key] != null)
        .map(([key, name]) => opt(key, name))
        .join("") +
      (o.files !== (o.counts.evaluated || 0)
        ? opt("unlabeled", "无可执行标注")
        : "") +
      opt("clean", "未见主项差异") +
      ["empty", "failed", "timeout", "ok"]
        .map((k) => opt(k, statuses[k]))
        .join("") +
      '</select><select id="itemTrack" aria-label="文件类别">' +
      opt("", "全部类别") +
      Object.keys(r.track)
        .map((k) => opt(k, label(k)))
        .join("") +
      '</select><select id="itemTag" aria-label="筛选场景">' +
      opt("", "全部标签") +
      Object.keys(r.tags)
        .map((k) => opt(k, tagLabel(k)))
        .join("") +
      '</select><input id="search" placeholder="搜索样本 ID 或标签"></div></div><div id="rows"></div></section>',
  );
  if (met.length) {
    $("dimension").onchange = () => {
      resultView.dimension = $("dimension").value;
      charts();
    };
    $("metric").onchange = () => {
      resultView.metric = $("metric").value;
      charts();
    };
    charts();
  }
  for (const key of ["itemTrack", "itemStatus", "itemTag", "search"])
    $(key).oninput = () => loadItems(1);
  await Promise.all([loadItems(1), runReviewStrip(run, v)]);
}
async function loadItems(page) {
  const rv = resultView;
  rv.page = page;
  const s = ++rv.seq,
    v = view;
  const q = new URLSearchParams({
    page,
    filter: $("itemStatus").value,
    query: $("search").value,
    track: $("itemTrack").value,
    tag: $("itemTag").value,
  });
  $("rows").innerHTML = hint("正在核对筛选条件…");
  const data = await call("/api/runs/" + rv.run + "/items?" + q);
  if (v !== view || s !== rv.seq) return;
  const keys = ["content", "numbers", "full", "cell", "checks"].filter(
    (k) => rv.report.summary.rates[k] != null,
  );
  const body = data.rows
    .map(
      (r) =>
        "<tr><td>" +
        btn(r.id, "item", r.id) +
        "</td><td>" +
        esc(label(r.track)) +
        "</td><td>" +
        reviewSummary(r.review) +
        hint(r.status === "ok" ? r.review.reasons[0] : statuses[r.status]) +
        "</td>" +
        keys.map((k) => "<td>" + pct(r.rates[k]) + "</td>").join("") +
        "<td>" +
        r.elapsed.toFixed(3) +
        " s</td><td>" +
        btn("核对 →", "item", r.id) +
        "</td></tr>",
    )
    .join("");
  $("rows").innerHTML =
    (body
      ? table(
          [
            "样本",
            "类别",
            "状态",
            ...keys.map((k) => measuring[k]),
            "耗时",
            "",
          ],
          body,
        )
      : '<p class="empty hint">没有匹配的样本</p>') +
    pager(page, data.total, "itemPage");
}
async function compare(run) {
  const target = init.history.find((s) => s.id === run);
  const matches = init.history.filter(
    (s) =>
      s.id !== run &&
      s.status === "completed" &&
      target.status === "completed" &&
      s.selection === target.selection,
  );
  const m = dialog(
    "对比批次",
    '<div class="form">' +
      (matches.length
        ? '<label>对照批次<select id="other">' +
          matches.map((s) => opt(s.id, historyName(s))).join("") +
          '</select></label><div id="cmp"></div>'
        : "<p>还没有样本、顺序一致的其他已完成批次。请使用“复用参数”，选择另一种解析方式后运行。</p>") +
      "</div>",
    hint("仅比较同一批原件、答案与评分策略。环境不同会先离线复核两批结果。"),
  );
  if (!matches.length) return;
  async function update() {
    const other = $("other").value;
    $("cmp").innerHTML = hint("正在核验样本是否一致…");
    try {
      const { a, b, rechecked, offline, replay_code_sha256 } = await call(
        "/api/compare/" + run + "/" + other,
      );
      if (m !== modal || other !== $("other").value) return;
      const rows = Object.keys(measuring)
        .filter((k) => a.summary.rates[k] != null || b.summary.rates[k] != null)
        .map((k) => [
          measuring[k],
          pct(a.summary.rates[k]),
          pct(b.summary.rates[k]),
        ]);
      rows.push(
        ["正常返回", a.summary.status.ok || 0, b.summary.status.ok || 0],
        [
          "P95 秒",
          ...[a, b].map(
            (r) =>
              r.summary.p95.toFixed(3) +
              (offline?.includes(r.id) ? " · 本机重放" : ""),
          ),
        ],
      );
      $("cmp").innerHTML =
        (rechecked
          ? hint(
              "两批结果已离线复核 · " +
                a.policy +
                (replay_code_sha256
                  ? " · 代码指纹 " + replay_code_sha256.slice(0, 12)
                  : "") +
                "。耗时来自各自的运行环境。",
            )
          : "") +
        table(
          [
            "指标",
            target.label + " · " + run.slice(-6),
            matches.find((h) => h.id === other).label + " · " + other.slice(-6),
          ],
          rows
            .map(
              (x) =>
                "<tr>" +
                x.map((n) => "<td>" + esc(n) + "</td>").join("") +
                "</tr>",
            )
            .join(""),
        );
      const metrics = Object.keys(measuring).filter(
        (k) => a.summary.rates[k] != null || b.summary.rates[k] != null,
      );
      if (metrics.length) {
        $("cmp").insertAdjacentHTML(
          "beforeend",
          '<h3 class="space">同场景对照</h3><div class="fields sm"><select id="cmpDimension" aria-label="比较分组">' +
            opt("track", "按类别") +
            opt("tags", "按标签") +
            opt("split", "按划分") +
            '</select><select id="cmpMetric" aria-label="比较指标">' +
            metrics.map((k) => opt(k, measuring[k])).join("") +
            '</select></div><div class="sm" id="cmpGroup"></div>',
        );
        function draw() {
          const d = $("cmpDimension").value,
            k = $("cmpMetric").value;
          $("cmpGroup").innerHTML = table(
            ["场景", "份数", run.slice(-6), other.slice(-6)],
            Object.keys(a[d])
              .map(
                (n) =>
                  "<tr><td>" +
                  esc(d === "tags" ? tagLabel(n) : label(n)) +
                  "</td><td>" +
                  count(a[d][n].files) +
                  "</td><td>" +
                  pct(a[d][n].rates[k]) +
                  "</td><td>" +
                  pct(b[d][n].rates[k]) +
                  "</td></tr>",
              )
              .join(""),
          );
        }
        $("cmpDimension").onchange = $("cmpMetric").onchange = draw;
        draw();
      }
    } catch (e) {
      if (m === modal && other === $("other").value)
        $("cmp").innerHTML = errBox(e);
    }
  }
  $("other").onchange = update;
  await update();
}
async function inspectSample(uid, run = null, page = 1, previous = {}) {
  const m = dialog("正在加载…", '<div class="empty">验证原件和答案哈希…</div>');
  const d = await call(
    run
      ? "/api/runs/" + run + "/sample/" + uid
      : "/api/truth/" + setState.k + "/" + uid,
  );
  if (modal !== m) return;
  const s = d.sample;
  const file = "/api/file/" + s.pack + "/" + uid;
  const isFull = s.scope === "full",
    scored = !!run,
    canPage =
      !scored || !d.prediction || d.prediction.paginated || s.pages === 1;
  const views = [];
  if (isFull && scored) views.push(["diff", "逐字对照"]);
  if (
    d.truth.pages.some((p) => p.tables?.length) ||
    d.prediction?.pages.some((p) => p.tables?.length)
  )
    views.push(["cells", "表格"]);
  if (d.truth.pages.some((p) => p.checks?.length))
    views.push(["checks", "检查项"]);
  if (scored) views.push(["raw", "原始输出"], ["score", "计分明细"]);
  views.push(["truth", "答案 JSON"]);

  const flagged =
    canPage && d.evaluation
      ? [
          ...new Set([
            ...d.evaluation.pages
              .filter((a) => a.exact === false)
              .map((a) => a.page),
            ...d.evaluation.errors.map((a) => a.page),
            ...d.evaluation.checks
              .filter((a) => a.ok === false)
              .map((a) => a.page),
          ]),
        ]
          .filter((v) => v >= 1 && v <= s.pages)
          .sort((a, b) => a - b)
      : [];
  const sub =
    '<div class="line">' +
    (d.peers?.services.length > 1
      ? '<select id="peer" aria-label="切换同一份原件的解析服务">' +
        d.peers.services
          .map((h) =>
            opt(
              h.run,
              h.index + ". " + h.label + " · " + statuses[h.status],
              h.run === run,
            ),
          )
          .join("") +
        "</select>"
      : run
        ? "<b>" + esc(runById(run)?.label) + "</b>"
        : "") +
    badge(label(s.track)) +
    "<small>" +
    esc(s.source) +
    "</small>" +
    textLink("原件 ↓", file) +
    textLink("答案 ↓", file + "?truth=true") +
    (flagged.length && s.pages > 1
      ? '<select id="jump" aria-label="定位差异页">' +
        opt("", "定位差异页 · " + flagged.length) +
        flagged.map((n) => opt(n, "第 " + n + " 页")).join("") +
        "</select>"
      : "") +
    (run ? "" : btn("测试此文件", "single", s.id)) +
    "</div>" +
    peerSummary(d.peers);
  const mood = dialog(
    s.id + " · " + label(s.scope),
    (scored ? '<div id="reviewPanel"></div>' : "") +
      '<div class="split"><div class="paper"><div class="tools line">' +
      btn("‹", "prev", "", "small") +
      '<label>页 <input type="number" value="' +
      page +
      '" id="pageNo" min="1" max="' +
      s.pages +
      '"> / ' +
      s.pages +
      "</label>" +
      btn("›", "next", "", "small") +
      '<select id="renderer" aria-label="预览引擎" ' +
      (s.ext !== "pdf" ? "disabled" : "") +
      ">" +
      (s.ext === "pdf"
        ? opt("mupdf", "MuPDF") + opt("pdfium", "PDFium")
        : opt("mupdf", "图片")) +
      '</select><select id="resolution" aria-label="预览分辨率">' +
      opt("144", "标准") +
      opt("240", "高清") +
      "</select>" +
      '<select id="zoom" aria-label="预览缩放">' +
      opt("fit", "整页") +
      opt(100, "适宽") +
      opt(150, "150%") +
      opt(220, "220%") +
      opt(320, "320%") +
      "</select></div>" +
      '<div class="viewer" id="viewer"></div><div class="preview-foot">仅用于预览 · 评分读取原始文件与预测 · 显示异常请下载原件<div class="mono">' +
      esc(s.sha256) +
      "</div></div></div>" +
      '<div class="analysis"><div class="tools tabs" id="tabs">' +
      views.map(([k, v]) => btn(v, "tab", k, "")).join("") +
      '</div><div id="pane"></div></div></div>',
    sub,
    true,
  );
  const st = (previewState = {
    d,
    m: mood,
    num: page,
    run,
    canPage,
    tab: views.some(([id]) => id === previous.tab) ? previous.tab : views[0][0],
    rev: 0,
    req: 0,
    mode:
      previous.mode ??
      (d.record?.rates.full === 1 && d.record.rates.strict_full === 0
        ? "strict"
        : "content"),
    explicitMode: previous.mode,
    whole: !canPage || !!previous.whole,
  });
  if (scored) mountDecision(st);
  for (const id of ["renderer", "resolution", "zoom"]) {
    if (previous[id]) $(id).value = previous[id];
  }
  if ($("peer"))
    $("peer").onchange = () =>
      inspectSample(uid, $("peer").value, st.num, {
        tab: st.tab,
        mode: st.explicitMode,
        whole: st.canPage && st.whole,
        renderer: $("renderer").value,
        resolution: $("resolution").value,
        zoom: $("zoom").value,
      });
  $("pageNo").onchange = () => movePage(Number($("pageNo").value));
  if ($("jump"))
    $("jump").onchange = () => {
      if ($("jump").value) {
        st.whole = false;
        movePage(Number($("jump").value));
        $("jump").value = "";
      }
    };
  $("renderer").onchange = $("resolution").onchange = () => loadImage(st);
  $("zoom").onchange = () => {
    const im = $("viewer").querySelector("img");
    if (im) setPreviewSize(im);
  };
  loadImage(st);
  paintPane(st);
}
function setPreviewSize(im) {
  const zoom = $("zoom").value;
  im.classList.toggle("fit-page", zoom === "fit");
  im.style.width = zoom === "fit" ? "auto" : zoom + "%";
}
function movePage(i) {
  const st = previewState;
  if (!st) return;
  if (!Number.isInteger(i) || i < 1 || i > st.d.sample.pages) {
    $("pageNo").value = st.num;
    return;
  }
  st.num = i;
  $("pageNo").value = i;
  loadImage(st);
  paintPane(st);
}
async function loadImage(st) {
  const s = st.d.sample,
    num = st.num,
    q = ++st.req,
    renderer = $("renderer").value;
  if (cacheURL) {
    URL.revokeObjectURL(cacheURL);
    cacheURL = null;
  }
  $("viewer").innerHTML =
    '<div class="loading">正在读取第 ' + num + " 页…</div>";
  for (const [act, enabled] of [
    ["prev", num > 1],
    ["next", num < s.pages],
  ])
    document.querySelector("[data-act=" + act + "]").disabled = !enabled;
  try {
    const r = await call(
      "/api/preview/" +
        s.pack +
        "/" +
        s.id +
        "/" +
        num +
        "?renderer=" +
        renderer +
        "&dpi=" +
        $("resolution").value,
      undefined,
      true,
    );
    if (
      r.headers.get("x-renderer") !== renderer ||
      r.headers.get("x-input-sha256") !== s.sha256 ||
      Number(r.headers.get("x-page")) !== num
    )
      throw Error("预览元数据与样本不一致");
    const blob = await r.blob();
    if (st.m !== modal || st.req !== q) return;
    const im = new Image();
    cacheURL = URL.createObjectURL(blob);
    im.src = cacheURL;
    im.alt = s.id + " 第 " + num + " 页";
    await im.decode();
    if (st.m !== modal || st.req !== q) return;
    setPreviewSize(im);
    $("viewer").replaceChildren(im);
    if (r.headers.get("x-render-warnings") === "1") {
      const warning = document.createElement("div");
      warning.className = "block warn";
      warning.textContent = "渲染器报告异常，建议切换引擎并下载原件核对。";
      $("viewer").prepend(warning);
    }
    $("viewer").scrollTo(0, 0);
  } catch (e) {
    if (st.m === modal && st.req === q) $("viewer").innerHTML = errBox(e);
  }
}
function highlight(value, items, field) {
  const a = Array.isArray(value),
    symbols = a ? value : Array.from(value),
    sep = a ? "　" : "";
  const pieces = [];
  let pos = 0;
  for (const op of items) {
    const [x, y] = op[field];
    if (x > pos) pieces.push(esc(symbols.slice(pos, x).join(sep)));
    pieces.push(
      '<mark class="' +
        field +
        '">' +
        (x === y ? "∅" : esc(symbols.slice(x, y).join(sep))) +
        "</mark>",
    );
    pos = y;
  }
  if (pos < symbols.length) pieces.push(esc(symbols.slice(pos).join(sep)));
  return "<span>" + pieces.join(sep) + "</span>";
}
async function paintPane(st) {
  const seq = ++st.rev;
  const d = st.d,
    p = st.num,
    rec = d.record,
    ev = d.evaluation,
    tab = st.tab;
  const t = d.truth.pages[p - 1];
  const u = d.prediction?.pages[st.canPage ? p - 1 : 0];
  for (const b of $("tabs").querySelectorAll("button"))
    b.classList.toggle("on", b.dataset.val === tab);
  let h = "";
  if (rec?.error) h += '<div class="block bad">' + esc(rec.error) + "</div>";
  if (rec?.status === "empty")
    h +=
      '<div class="block warn">' +
      (rec.counts.evaluated
        ? "空结果，按未命中处理"
        : "空结果，没有适用的评分条件") +
      "</div>";
  if (st.canPage && d.prediction?.pages.length > d.sample.pages)
    h +=
      '<div class="block warn">多返回的页面只能在原始输出中查看，已计入整篇比对。</div>';
  if (!st.canPage)
    h +=
      '<div class="block warn">接口只返回整篇内容，没有可靠页码。切换原件页码不会切分预测。</div>';
  if (rec?.warnings.length)
    h += '<div class="block warn">' + esc(rec.warnings.join(" · ")) + "</div>";
  if (tab === "diff") {
    if (rec?.rates.full === 1 && rec.rates.strict_full === 0)
      h += hint(
        "逐页内容与结构通过，严格文本仍有差异。严格投影保留空白与换行。",
      );
    if (rec?.rates.content_exact === 1 && rec.rates.full === 0)
      h +=
        '<div class="block warn">全文忽略空白后相同，整份仍未通过。请检查页码、数字、英文词边界、表格或投影告警。</div>';
    if (d.sample.pages > 1 && st.canPage && ev?.pages[p - 1]?.exact === false) {
      h += hint(
        "本页内容有差异，逐页编辑次数 " +
          count(ev.pages[p - 1].edits) +
          "。整篇距离会另行对齐。",
      );
    }
    h +=
      '<div class="line sm"><select aria-label="差异模式" id="mode">' +
      [
        ["content", "忽略空白"],
        ["strict", "严格投影"],
        ["literal", "原始文本"],
        ["numbers", "数字序列"],
      ]
        .map(([k, v]) => opt(k, v, k === st.mode))
        .join("") +
      "</select>" +
      (st.canPage
        ? '<label><input type="checkbox" id="whole" ' +
          (st.whole ? "checked" : "") +
          "> 整篇比对</label>"
        : "") +
      '<small>∅ 表示此处无对应字符</small></div><div id="diff" class="space">正在计算…</div>';
    $("pane").innerHTML = h;
    $("mode").onchange = () => {
      st.mode = st.explicitMode = $("mode").value;
      paintPane(st);
    };
    if ($("whole"))
      $("whole").onchange = () => {
        st.whole = $("whole").checked;
        paintPane(st);
      };
    try {
      const diff = await call(
        "/api/runs/" +
          st.run +
          "/diff/" +
          d.sample.id +
          "?num=" +
          (st.whole ? 0 : p) +
          "&mode=" +
          st.mode,
      );
      if (modal !== st.m || seq !== st.rev) return;
      const scope = st.whole ? "整篇" : "第 " + p + " 页";
      $("diff").innerHTML =
        (diff.truncated
          ? '<div class="block warn">' +
            esc(diff.reason || "仅高亮前 400 段，分数仍按全部内容计算。") +
            "</div>"
          : badge(
              scope +
                " · " +
                (diff.items.length
                  ? diff.items.length + " 段差异"
                  : "当前文本模式一致"),
              diff.items.length ? "warn" : "ok",
            )) +
        '<div class="text-compare space"><div><b>标准答案</b><pre>' +
        highlight(diff.reference, diff.items, "ref") +
        "</pre></div><div><b>用于评分的预测</b><pre>" +
        highlight(diff.predicted, diff.items, "pred") +
        "</pre></div></div>" +
        '<details class="space"><summary>精确偏移与差异片段 · 从 0 开始</summary><pre>' +
        pretty(diff.items) +
        "</pre></details>";
    } catch (e) {
      if (st.m === modal && seq === st.rev) $("diff").innerHTML = errBox(e);
    }
    return;
  }
  if (tab === "cells") {
    h += hint(
      "位置从 1 开始。下列值依次为跨行数、跨列数和内容。null 表示缺失。",
    );
    if (ev) {
      const errs = ev.errors.filter((x) => x.page === p || x.page == null);
      h +=
        '<div class="sm">' +
        badge(
          st.canPage
            ? "第 " + p + " 页 · " + errs.length + " 个格位差异"
            : "缺少分页信息，结构不可核对",
          errs.length ? "warn" : "",
        ) +
        "</div>" +
        errs
          .map(
            (x) =>
              '<div class="diff"><b>表 ' +
              x.table +
              "　R" +
              x.r +
              " C" +
              x.c +
              "</b><pre>标准 " +
              pretty(x.expected) +
              "\n预测 " +
              pretty(x.actual) +
              "</pre></div>",
          )
          .join("");
    }
    h +=
      '<details class="space" open><summary>原始格位及跨度 · 标准答案</summary><pre>' +
      pretty(t.tables || []) +
      "</pre></details>";
    if (u)
      h +=
        '<details class="space"><summary>预测格位及跨度</summary><pre>' +
        pretty(u.tables || []) +
        "</pre></details>";
  } else if (tab === "checks") {
    const map = new Map((ev?.checks || []).map((x) => [x.id, x]));
    const qs = [...(t.checks || [])].sort(
      (a, b) => Number(map.get(a.id)?.ok) - Number(map.get(b.id)?.ok),
    );
    h += hint("按条件逐条展示，未通过项在前。局部命中无法证明全文正确。");
    for (const a of qs) {
      const v = map.get(a.id);
      h +=
        '<div class="diff">' +
        (v
          ? badge(
              v.ok == null ? "未计分" : v.ok ? "命中" : "未命中",
              v.ok == null ? "" : v.ok ? "ok" : "bad",
            )
          : "") +
        " " +
        badge(a.type) +
        " <small>" +
        esc(v?.detail) +
        "</small><pre>" +
        esc(a.text ?? a.math ?? JSON.stringify(a)) +
        "</pre><details><summary>条件原文</summary><pre>" +
        pretty(a) +
        "</pre></details></div>";
    }
  } else if (tab === "truth") {
    h +=
      hint("原件 SHA-256 与此页标注在读取时校验。") +
      '<pre class="plain">' +
      pretty(t) +
      "</pre>";
    if (d.truth.original)
      h +=
        '<details class="space"><summary>上游原始标注</summary><pre>' +
        pretty(d.truth.original) +
        "</pre></details>";
  } else if (tab === "raw") {
    if (d.prediction?.sent_png_sha256?.[p - 1]) {
      h +=
        '<div class="block faint">' +
        textLink(
          "核验并下载第 " + p + " 页模型输入 PNG ↓",
          "/api/runs/" + st.run + "/sent/" + d.sample.id + "/" + p,
        ) +
        '<div class="mono">SHA-256 ' +
        esc(d.prediction.sent_png_sha256[p - 1]) +
        "</div>" +
        hint("从原件与运行参数重建，仅哈希等于实际请求时提供下载。") +
        "</div>";
    }
    h +=
      "<h3>" +
      (st.canPage ? "第 " + p + " 页" : "完整文档") +
      " · 接口内容</h3>" +
      hint("以纯文本显示，不执行 HTML。下载保留的响应体可核对字段映射。") +
      '<pre class="plain"><span>' +
      esc(u?.literal ?? "未返回该页") +
      "</span></pre>" +
      '<details class="space"><summary>用于评分的页面投影</summary><pre>' +
      pretty(u || {}) +
      "</pre></details>" +
      '<details class="space"><summary>所有返回页面及诊断</summary><pre>' +
      pretty(d.prediction) +
      "</pre></details>" +
      '<div class="space">' +
      rec.raw
        .map(
          (o, j) =>
            '<div class="diff">' +
            textLink(
              "下载原始响应 " + (j + 1) + " ↓",
              "/api/runs/" + st.run + "/raw/" + d.sample.id + "/" + (j + 1),
            ) +
            " · " +
            count(o.size) +
            ' B<div class="mono">' +
            o.sha256 +
            "</div></div>",
        )
        .join("") +
      "</div>";
  } else
    h +=
      breakdown(rec) +
      '<details class="space"><summary>逐页记录</summary><pre>' +
      pretty(ev.pages) +
      "</pre></details>";
  $("pane").innerHTML = h;
  $("pane").scrollTop = 0;
}
$("upload").onclick = upload;
$("new").onclick = () =>
  newRun(
    setState && route === "sets" && location.hash.includes("/")
      ? setState.k
      : undefined,
  );
document.addEventListener("change", (e) => {
  const id = e.target.dataset.pick;
  if (!id) return;
  if (e.target.checked) setState.selected.add(id);
  else setState.selected.delete(id);
  document.querySelector("[data-act=multi]").textContent =
    "测试已选 " + setState.selected.size + " 份";
});
document.addEventListener("click", async (e) => {
  const target = e.target.closest("button[data-act]");
  if (!target) return;
  const k = target.dataset.act,
    x = target.dataset.val;
  try {
    if (k === "close") hide();
    if (k === "new") newRun(x);
    if (k === "sets") {
      setState = null;
      go("sets");
    }
    if (k === "pack") go("sets/" + x);
    if (k === "run") go("run/" + x);

    if (k === "itemPage") await loadItems(Number(x));
    if (k === "setPage") {
      setState.page = Number(x);
      setRows();
    }
    if (k === "single") newRun(previewState.d.sample.pack, [x]);
    if (k === "multi") {
      if (!setState.selected.size) return notice("请先勾选样本");
      newRun(setState.k, [...setState.selected]);
    }
    if (k === "item") await inspectSample(x, resultView.run);
    if (k === "sample") await inspectSample(x);
    if (k === "tab") {
      previewState.tab = x;
      paintPane(previewState);
    }
    if (k === "prev" || k === "next")
      movePage(previewState.num + (k === "next" ? 1 : -1));
    if (k === "metrics")
      dialog("全部指标与原始计数", breakdown(resultView.report.summary));
    if (k === "filter") {
      $("itemStatus").value = x;
      await loadItems(1);
      $("list").scrollIntoView({ behavior: "smooth" });
    }
    if (k === "pause") {
      await call("/api/runs/" + x + "/pause", {});
      target.disabled = true;
      notice("将于当前文件处理后暂停");
    }
    if (k === "compare") await compare(x);
    if (k === "replay") {
      target.disabled = true;
      target.textContent = "复核中…";
      try {
        const verdict = await call("/api/runs/" + x + "/replay", {});
        notice(
          "离线复核通过 · " +
            verdict.files +
            " 份记录与原始输出、评分及汇总一致",
        );
      } finally {
        target.disabled = false;
        target.textContent = "离线复核";
      }
    }
    if (["resume", "config", "clone"].includes(k)) {
      const obj = await call("/api/runs/" + x + "/plan");
      if (k === "config")
        dialog(
          "参数快照",
          '<div class="form"><pre>' + pretty(obj) + "</pre></div>",
        );
      if (k === "clone") {
        if (!engines(obj.engine.id)) return notice("当前配置中找不到该引擎");
        const plan = await call("/api/runs/" + x + "/export/plan.json");
        newRun(
          obj.pack,
          plan.items.map((i) => i.id),
          obj,
        );
      }
      if (k === "resume") {
        const external = !["pymupdf", "pypdf", "pdfium", "offline"].includes(
          obj.engine.kind,
        );
        if (
          external &&
          !confirm(
            "将使用原冻结配置 " +
              (obj.engine.url || obj.engine.kind) +
              " 继续剩余项。中断中的请求可能已收费，请核实后确认。",
          )
        )
          return;
        await call("/api/runs/" + x + "/resume", { allow: external });
        await render();
      }
    }
  } catch (err) {
    notice(err.message);
  }
});
window.addEventListener("hashchange", () => {
  hide();
  render();
});
window.addEventListener("unhandledrejection", (e) =>
  notice(e.reason?.message || "页面加载失败，请核对本地服务"),
);
render();
