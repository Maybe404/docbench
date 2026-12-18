"use strict";

// Use the same verdict vocabulary in the dashboard, case table and review log.
const verdicts = {
  matched: ["标注符合", "ok"],
  mismatch: ["不匹配", "bad"],
  uncertain: ["存疑", "warn"],
  failed: ["执行异常", "bad"],
  unscored: ["未计分", ""],
};
const decisions = {
  accept: "确认可接受",
  reject: "确认有误",
  unsure: "仍存疑",
  reopen: "重新打开",
};
const activeStates = ["running", "validating", "queued"];
const runById = (id) => init.history.find((h) => h.id === id);
const verdictBadge = (k) => badge(...verdicts[k]);
const runLink = (h) => (h.batch ? "#batch/" + h.batch : "#run/" + h.id);
const pendingKey = (h) => (h.batch ? "batch/" + h.batch : "run/" + h.id);
function workActions(h, stats) {
  const link = stats
    ? `<a class="button small" href="#review/run/${h.id}">待复核 ${count(stats.pending)}</a>`
    : "";
  return `<div class="line"><a class="button small" href="${runLink(h)}">查看${h.batch ? "对照" : "报告"}</a>${link}</div>`;
}
function activity(h) {
  return `<span class="activity">${statusBadge(h.status)}<small>${count(h.done)} / ${count(h.total)}</small></span>`;
}
function reviewLink(h, kind, n) {
  return `<a href="#review/run/${h.id}/${kind || ""}" class="keyline"><span><i class="key ${kind}"></i>${verdicts[kind][0]}</span><b>${count(n)}</b></a>`;
}
function recentChart(states, stats) {
  const recent = states
    .filter((h) => h.done && stats[h.id])
    .slice(0, 12)
    .reverse();
  if (!recent.length) return hint("评测完成后显示结果分布。");
  const kinds = Object.keys(verdicts);
  const bars = recent.map((h, i) => {
    const values = stats[h.id];
    const title =
      historyName(h) +
      "\n" +
      kinds.map((k) => verdicts[k][0] + " " + count(values[k])).join(" · ");
    return `<a class="column" href="#run/${h.id}" aria-label="${esc(title)}" title="${esc(title)}"><div>${kinds.map((k) => `<span class="key ${k}" style="height:${(100 * (values[k] || 0)) / h.done}%"></span>`).join("")}</div><small>${(i + 1).toString().padStart(2, "0")}</small></a>`;
  });
  return `<div class="row"><h2>最近 ${recent.length} 次运行</h2>${hint("每列代表一次运行，最右为最新")}</div>
    <div class="plot"><div class="axis"><small>100%</small><small>50%</small><small>0%</small></div><div class="columns">${bars.join("")}</div></div>
    <div class="legendrow">${kinds.map((k) => `<span><i class="key ${k}"></i>${verdicts[k][0]}</span>`).join("")}</div>`;
}
function overview(stats) {
  const h = init.history[0];
  if (!h) return welcome() + tiles();
  const s = stats[h.id] || {};
  return `<div class="summary-grid space"><section class="card inner">${recentChart(init.history, stats)}</section>
    <section class="card inner"><div class="row"><h2>最新运行</h2>${activity(h)}</div>
    <div class="row sm"><a href="#run/${h.id}"><b>${esc(h.label)}</b></a><small>${esc(packName(h.pack))}</small></div>
    ${
      stats[h.id]
        ? `<div class="review-keys">${["mismatch", "uncertain", "failed", "unscored"].map((k) => reviewLink(h, k, s[k])).join("")}</div>`
        : `<div class="progress-sm"><progress max="${h.total}" value="${h.done}"></progress>${hint(h.current || h.message || statuses[h.status])}</div>`
    }
    ${workActions(h, stats[h.id])}</section></div>`;
}

async function workspace(v, home) {
  const title = home ? "评测工作台" : "运行记录";
  $("main").innerHTML = `<h1>${title}</h1>` + hint("读取运行记录…");
  const data = await call("/api/review?overview=true");
  if (v !== view) return;
  const stats = data.by_run;
  const history = init.history;
  $("main").innerHTML =
    `<div class="row"><h1>${title}</h1><div class="line counts"><a href="#sets">${count(init.packs.length)} 套数据集</a><span>${count(init.packs.reduce((n, p) => n + p.count, 0))} 份输入</span><a href="#services">${init.engines.length} 项服务配置</a></div></div>` +
    (home
      ? history.length
        ? `<details class="distribution"><summary>运行分布与最新判定</summary>${overview(stats)}</details>`
        : overview(stats)
      : "") +
    (history.length
      ? `<section class="card space history-list"><div class="row pad"><h2>${home ? "运行记录" : "全部运行"} <small id="runTotal"></small></h2>
    <div class="line filters"><input id="runSearch" type="search" placeholder="服务、数据集或批次" aria-label="搜索运行">
    <select id="runState" aria-label="运行状态">${opt("", "全部状态") + [...new Set(history.map((h) => h.status))].map((k) => opt(k, statuses[k])).join("")}</select>
    <select id="runPack" aria-label="按数据集筛选">${opt("", "全部数据集") + [...new Set(history.map((h) => h.pack))].map((k) => opt(k, packName(k))).join("")}</select></div></div>
    <div id="historyRows"></div></section>`
      : home
        ? ""
        : welcome());
  const latest = history.find((h) => stats[h.id]);
  updateQueueCount(latest, stats);
  if (!history.length) return;
  const paint = (page = 1) => {
    const q = $("runSearch").value.trim().toLowerCase();
    const list = history.filter(
      (h) =>
        (!$("runState").value || $("runState").value === h.status) &&
        (!$("runPack").value || $("runPack").value === h.pack) &&
        [h.label, h.engine, h.id, h.pack, packName(h.pack)]
          .join(" ")
          .toLowerCase()
          .includes(q),
    );
    $("runTotal").textContent = count(list.length);
    const rows = list
      .slice((page - 1) * 25, page * 25)
      .map((h) => {
        const s = stats[h.id];
        return `<tr><td><a class="item-link" href="#run/${h.id}">${esc(h.label)}</a>
        ${h.batch ? `<a class="batch-chip" href="#batch/${h.batch}">对照组 · ${h.batch.slice(-5)}</a>` : hint(h.id.slice(-10))}</td>
        <td>${esc(packName(h.pack))}</td><td>${activity(h)}</td>
        <td>${s ? `<a class="review-number" href="#review/run/${h.id}">${count(s.pending)}</a>` : "—"}</td>
        <td><small>${esc(date(h.created))}</small></td>
        <td class="num"><a href="#run/${h.id}">查看报告</a></td></tr>`;
      })
      .join("");
    $("historyRows").innerHTML =
      (rows
        ? table(
            ["服务 / 批次", "数据集", "状态 / 进度", "待复核", "创建时间", ""],
            rows,
          )
        : '<p class="hint empty">没有符合条件的运行记录</p>') +
      pager(page, list.length, "historyPage").replace("份 ·", "次 ·");
    document
      .querySelectorAll('[data-act="historyPage"]')
      .forEach((b) => (b.onclick = () => paint(Number(b.dataset.val))));
  };
  ["runState", "runPack", "runSearch"].forEach(
    (k) => ($(k).oninput = () => paint()),
  );
  paint();
  if (init.history.some((h) => activeStates.includes(h.status)))
    pollTimer = setTimeout(() => {
      if (
        v === view &&
        !$("modal").open &&
        !$("runSearch").value &&
        !$("runState").value &&
        !$("runPack").value
      )
        render();
    }, 3000);
}
function latestReport() {
  return init.history.find((h) => ["completed", "paused"].includes(h.status));
}
let badgeRequest = 0;
async function refreshQueueCount(v) {
  const latest = latestReport();
  if (!latest) return updateQueueCount(null, {});
  const id = ++badgeRequest;
  const params = latest.batch ? { batch: latest.batch } : { run: latest.id };
  try {
    const data = await call(
      "/api/review?overview=true&" + new URLSearchParams(params),
    );
    if (id === badgeRequest && view === v)
      updateQueueCount(latest, data.by_run);
  } catch (e) {
    if (id === badgeRequest && view === v) notice(e.message);
  }
}
function updateQueueCount(latest, stats) {
  badgeRequest++;
  const n = latest?.batch
    ? init.history
        .filter((h) => h.batch === latest.batch)
        .reduce((total, h) => total + (stats[h.id]?.pending || 0), 0)
    : stats[latest?.id]?.pending;
  $("queueCount").textContent = n ? count(n) : "";
  $("queueCount").title = n ? "最新有报告的任务中待复核的结果数" : "";
}

function reviewSummary(d) {
  const event = d.events.at(-1);
  return (
    verdictBadge(d.verdict) +
    (event
      ? " " +
        badge(decisions[event.action], event.action === "reject" ? "bad" : "")
      : "")
  );
}
function mountDecision(st) {
  const r = st.d.review;
  if (!r) return;
  const last = r.events.at(-1);
  const el = $("reviewPanel");
  el.innerHTML = `<div class="row"><div class="reason">${reviewSummary(r)} <span>${esc(r.reasons.join(" · "))}</span></div>
    <button class="small" id="reviewEdit">${last ? "复核记录 · " + r.revision : "人工复核"}</button></div>
    <div id="reviewForm" hidden>
    <div class="line sm"><select aria-label="人工结论" id="actionChoice">${
      opt("", "选择复核意见") +
      Object.entries(decisions)
        .map(([k, v]) => opt(k, v))
        .join("")
    }</select>
    <input maxlength="1000" id="reviewNote" placeholder="备注或存疑原因（可选）" aria-label="复核备注">
    <button id="reviewSave" class="primary small">记录意见</button></div>
    ${hint("人工意见单独留存，不会修改标准答案、预测或分数。")}
    ${
      last
        ? `<div class="review-log">${[...r.events]
            .reverse()
            .map(
              (event) =>
                `<p><small>${esc(date(event.at))}</small>　${esc(decisions[event.action])}　${esc(event.note)}</p>`,
            )
            .join("")}</div>`
        : ""
    }</div>`;
  $("reviewEdit").onclick = () => {
    $("reviewForm").hidden = !$("reviewForm").hidden;
  };
  $("reviewSave").onclick = async () => {
    const action = $("actionChoice").value;
    if (!action) return notice("请选择复核意见");
    const originView = view;
    const button = $("reviewSave");
    button.disabled = true;
    try {
      const updated = await call(
        "/api/runs/" + st.run + "/review/" + sid(st.d.sample.id),
        { revision: r.revision, action, note: $("reviewNote").value },
      );
      if (st === previewState) {
        st.d.review = updated;
        $("formError").textContent = "";
        mountDecision(st);
      }
      if (originView !== view) return;
      refreshQueueCount(view);
      if (route === "review") await queuePage.refresh();
      if (route === "run" && resultView?.run === st.run) {
        await loadItems(resultView.page);
        await runReviewStrip(st.run, view);
      }
      if (route === "batch") await batchPage(location.hash.split("/")[1], view);
    } catch (e) {
      button.disabled = false;
      if (st === previewState || !$("modal").open) notice(e.message);
    }
  };
}
let queuePage;
async function reviewPage(v, parts) {
  const [, scope, key, kind] = parts;
  const ready = init.history.filter((h) =>
    ["completed", "paused"].includes(h.status),
  );
  const selected =
    scope === "batch"
      ? "batch/" + key
      : scope === "run"
        ? "run/" + key
        : scope === "all"
          ? "all"
          : ready[0]
            ? pendingKey(ready[0])
            : "all";
  const batches = [...new Set(ready.map((h) => h.batch).filter(Boolean))];
  const filters = [
    ["all", "所有运行"],
    ...batches.map((id) => ["batch/" + id, "对照组 · " + id]),
    ...ready.map((h) => ["run/" + h.id, historyName(h)]),
  ];
  if (!filters.some(([k]) => k === selected))
    throw Error("该运行还没有可复核的报告");
  const state = (queuePage = {
    page: 1,
    stage: kind ? "all" : "pending",
    kind: kind || "",
    seq: 0,
  });
  $("main").innerHTML =
    `<div class="row"><h1>人工复核</h1><select id="reviewRun" aria-label="复核范围">${filters.map(([id, n]) => opt(id, n, id === selected)).join("")}</select></div>
    <p class="hint sm">每份文件在每个服务下各计一次。标注符合只适用于已核验的范围。执行异常包括空结果、超时和失败。人工意见不改变自动评分。</p>
    <section class="card space"><div class="row pad"><div id="reviewStages" class="tabs"></div>
    <div class="filters line"><select id="reviewVerdict" aria-label="自动判定"></select>
    <input type="search" id="reviewSearch" placeholder="搜索文件、服务或原因" aria-label="搜索待复核记录"></div></div>
    <div id="reviewList"></div></section>`;
  $("reviewRun").onchange = () => go("review/" + $("reviewRun").value);
  state.refresh = async (page = state.page) => {
    const seq = ++state.seq;
    const params = new URLSearchParams({
      page,
      query: $("reviewSearch").value,
      stage: state.stage,
      verdict: state.kind,
    });
    if (selected !== "all") {
      const [type, id] = selected.split("/");
      params.set(type, id);
    }
    const obj = await call("/api/review?" + params);
    if (view !== v || state.seq !== seq) return;
    if (!obj.rows.length && page > 1) return state.refresh(page - 1);
    state.page = page;
    const latest = ready[0];
    if (
      latest &&
      obj.by_run[latest.id] &&
      !(latest.batch && selected.startsWith("run/"))
    )
      updateQueueCount(latest, obj.by_run);
    $("reviewStages").innerHTML = [
      ["pending", "待复核"],
      ["resolved", "已复核"],
      ["all", "全部"],
    ]
      .map(([k, t]) =>
        btn(
          t + " " + count(obj.stages[k]),
          "stage",
          k,
          k === state.stage ? "on" : "",
        ),
      )
      .join("");
    $("reviewStages")
      .querySelectorAll("button")
      .forEach(
        (b) =>
          (b.onclick = () => {
            state.stage = b.dataset.val;
            state.refresh(1);
          }),
      );
    $("reviewVerdict").innerHTML =
      opt("", "全部判定") +
      Object.entries(verdicts)
        .map(([k, [t]]) =>
          opt(k, t + " · " + count(obj.counts[k]), state.kind === k),
        )
        .join("");
    const rows = obj.rows
      .map(
        (r, i) => `<tr>
      <td>${btn(r.source || r.id, "examine", i, "link item-link")}${hint(label(r.scope) + " · " + (r.source ? r.id : packName(r.pack)))}</td>
      <td><a href="#run/${r.run}">${esc(r.label)}</a>${hint(r.run.slice(-10))}</td>
      <td>${verdictBadge(r.verdict)}${hint(statuses[r.status])}</td>
      <td class="reasons">${esc(r.reasons.join(" · "))}</td><td>${r.decision ? esc(decisions[r.decision]) : "—"}</td>
      <td>${btn("查看证据", "examine", i, "small")}</td></tr>`,
      )
      .join("");
    $("reviewList").innerHTML =
      (rows
        ? table(
            ["样本 / 范围", "服务", "自动判定", "依据", "人工意见", ""],
            rows,
          )
        : '<p class="empty hint">当前范围没有符合筛选条件的记录</p>') +
      pager(page, obj.total, "reviewPage").replace("份 ·", "项 ·");
    $("reviewList")
      .querySelectorAll('[data-act="examine"]')
      .forEach(
        (b) =>
          (b.onclick = () => {
            const r = obj.rows[Number(b.dataset.val)];
            inspectSample(r.id, r.run);
          }),
      );
    $("reviewList")
      .querySelectorAll('[data-act="reviewPage"]')
      .forEach((b) => (b.onclick = () => state.refresh(Number(b.dataset.val))));
  };
  $("reviewVerdict").onchange = () => {
    state.kind = $("reviewVerdict").value;
    state.refresh(1);
  };
  $("reviewSearch").oninput = () => state.refresh(1);
  await state.refresh();
}
async function runReviewStrip(run, v) {
  const data = await call("/api/review?overview=true&run=" + sid(run));
  if (v !== view || !$("reviewStrip")) return;
  const s = data.summary;
  $("reviewStrip").innerHTML =
    `<a class="button small" href="#review/run/${run}">待复核 ${count(s.pending)}</a>` +
    Object.entries(verdicts)
      .map(
        ([k, [name]]) =>
          `<a href="#review/run/${run}/${k}"><i class="key ${k}"></i>${name} ${count(s[k])}</a>`,
      )
      .join("");
  const latest = latestReport();
  if (latest?.id === run && !latest.batch)
    updateQueueCount(latest, data.by_run);
}

async function batchPage(id, v) {
  const data = await call("/api/batches/" + sid(id));
  if (v !== view) return;
  const runs = data.runs;
  runs.forEach((h) => Object.assign(runById(h.id) || {}, h));
  if (latestReport()?.batch === id)
    updateQueueCount(runs[0], data.review.by_run);
  const first = runs[0];
  const stats = data.review.by_run;
  const current = runs.find((h) => activeStates.includes(h.status));
  const ready = runs.filter((h) => h.summary);
  const finished = runs.every((h) => h.status === "completed");
  const metrics = [
    "content",
    "content_cer",
    "strict",
    "numeric_docs",
    "full",
    "cell",
    "checks",
  ].filter((k) => ready.some((h) => h.summary.rates[k] != null));
  const total = runs.length * first.total;
  const done = runs.reduce((n, r) => n + r.done, 0);
  const canResume =
    !current && !finished && !runs.some((h) => h.status === "invalid");
  const compact = {
    content: "内容 1−CER",
    content_cer: "CER",
    strict: "严格 1−CER",
    numeric_docs: "数字全对",
    full: "整份通过",
    cell: "单元格 F1",
    checks: "局部检查",
  };
  const tableRows = runs
    .map((h, i) => {
      const s = h.summary;
      return `<tr><td><a href="#run/${h.id}" class="item-link">${i + 1}. ${esc(h.label)}</a>${hint(h.version + " · " + h.id.slice(-6))}</td>
      <td>${activity(h)}</td>${metrics.map((k) => "<td>" + pct(s?.rates[k]) + "</td>").join("")}
      <td>${s ? count(s.status.empty) : "—"}</td><td>${s ? count((s.status.failed || 0) + (s.status.timeout || 0)) : "—"}</td>
      <td>${s ? s.elapsed.toFixed(2) + " s" : "—"}</td>
      <td>${s ? `<a class="review-number" href="#review/run/${h.id}">${count(stats[h.id].pending)}</a>` : "—"}</td></tr>`;
    })
    .join("");
  const prior = $("matrix")?.dataset.view === String(v);
  const metric = prior ? $("matrixMetric").value : "";
  const query = prior ? $("matrixQuery").value : "";
  const page = prior ? Number($("matrix").dataset.page) || 1 : 1;
  const editing = prior && document.activeElement === $("matrixQuery");
  const caret = editing && $("matrixQuery").selectionStart;
  const expanded = prior && $("batchParams").open;
  $("main").innerHTML = `<div class="row"><div><h1>服务对照</h1>
    <p class="hint sm">${esc(packName(first.pack))}　·　${count(first.total)} 份文件　·　${runs.length} 项服务　·　同一组输入与答案</p></div>
    <div class="line">${current ? btn("暂停整组", "pause", current.id, "small") : canResume ? '<button id="resumeBatch">继续未完成项</button>' : ""}
    ${ready.length ? `<a href="#review/batch/${id}" class="button primary">待复核 ${count(data.review.summary.pending)}</a>` : ""}</div></div>
    ${
      !finished
        ? `<div class="card inner space"><div class="row"><b>${current ? "正在运行 · " + esc(current.label) : "未完成，以下指标仅覆盖已出报告的部分"}</b><span>${count(done)} / ${count(total)}</span></div>
    <progress max="${total}" value="${done}"></progress>${hint(
      current?.current ||
        runs
          .map((h) => h.message)
          .filter(Boolean)
          .join(" · "),
    )}</div>`
        : ""
    }
    <div class="card space" id="serviceResults"><div class="row pad"><h2>服务表现</h2>${hint("每个服务独立计分，点击名称查看分母、快照和导出")}</div>
    ${table(["服务", "状态 / 进度", ...metrics.map((k) => compact[k]), "空结果", "失败", "耗时", "待复核"], tableRows)}
    <div class="hint pad">失败含超时，耗时为解析时间之和。— 表示无适用分母或尚未出报告。整份通过仅统计全文标注。局部检查和表格分数仅适用于已标范围。</div></div>
    <details class="sm" id="batchParams" ${expanded ? "open" : ""}><summary>参数与样本摘要</summary><p class="mono">SHA-256 ${esc(first.selection)}</p>${runs.map((h) => `<h3 class="sm">${esc(h.label)} · ${esc(h.version)}</h3><pre>${pretty(h.params)}</pre>`).join("")}</details>
    ${
      ready.length
        ? `<section class="card space"><div class="row pad"><h2>同一份原件的结果</h2><div class="filters line">
    <select id="matrixMetric" aria-label="对照指标">${opt("", "自动判定") + metrics.map((k) => opt(k, measuring[k])).join("")}</select>
    <input type="search" id="matrixQuery" placeholder="搜索 ID 或文件名" aria-label="搜索对照文件"></div></div><div id="matrix"></div></section>`
        : ""
    }`;
  if ($("resumeBatch"))
    $("resumeBatch").onclick = async () => {
      const external = runs.filter(
        (h) => h.status !== "completed" && h.external,
      );
      if (
        external.length &&
        !confirm(
          "恢复这些服务将继续发送剩余原件或页面。此前中断的请求可能已经计费，请核实后确认。\n" +
            external.map((h) => h.url || h.label).join("\n"),
        )
      )
        return;
      $("resumeBatch").disabled = true;
      try {
        await call("/api/batches/" + id + "/resume", {
          allow: !!external.length,
        });
        if (v === view) render();
      } catch (e) {
        if (v === view) {
          notice(e.message);
          $("resumeBatch").disabled = false;
        }
      }
    };
  clearTimeout(pollTimer);
  if (current)
    pollTimer = setTimeout(() => {
      if (v === view) batchPage(id, v);
    }, 1600);
  if (!ready.length) return;
  let seq = 0;
  const matrix = $("matrix");
  matrix.dataset.view = String(v);
  $("matrixQuery").value = query;
  if (metrics.includes(metric)) $("matrixMetric").value = metric;
  if (editing) {
    $("matrixQuery").focus({ preventScroll: true });
    $("matrixQuery").setSelectionRange(caret, caret);
  }
  async function show(page = 1) {
    matrix.dataset.page = String(page);
    const my = ++seq;
    const result = await call(
      "/api/batches/" +
        id +
        "/samples?" +
        new URLSearchParams({ page, query: $("matrixQuery").value }),
    );
    if (v !== view || my !== seq || !matrix.isConnected) return;
    const metric = $("matrixMetric").value;
    const body = result.rows
      .map((row, j) => {
        const cells = runs
          .map((r, i) => {
            const item = row.results[r.id];
            if (!item) return "<td>—</td>";
            const text = metric
              ? pct(item.rates[metric])
              : reviewSummary(item.review);
            return `<td><button class="link" data-result="${j},${i}" title="${esc(item.review.reasons.join(" · "))}">${text}</button></td>`;
          })
          .join("");
        return `<tr><td>${esc(first.pack.startsWith("user-") ? row.source : row.id)}${hint(label(row.scope))}</td>${cells}</tr>`;
      })
      .join("");
    matrix.innerHTML =
      (body
        ? table(
            ["文件 / 范围", ...runs.map((h, i) => i + 1 + ". " + h.label)],
            body,
          )
        : '<p class="hint empty">没有匹配的原件</p>') +
      pager(page, result.total, "batchNext");
    matrix.querySelectorAll("[data-result]").forEach(
      (b) =>
        (b.onclick = () => {
          const [j, i] = b.dataset.result.split(",");
          inspectSample(result.rows[j].id, runs[i].id);
        }),
    );
    matrix
      .querySelectorAll("[data-act=batchNext]")
      .forEach((b) => (b.onclick = () => show(Number(b.dataset.val))));
  }
  $("matrixMetric").onchange = () => show(Number(matrix.dataset.page));
  $("matrixQuery").oninput = () => show();
  await show(page);
}

function servicePage() {
  const list = init.engines;
  $("main").innerHTML =
    `<div class="row"><h1>解析服务</h1>${init.operator ? '<button id="register" class="primary">添加自定义接口</button>' : ""}</div>
    <p class="hint sm">仅列出配置。创建任务前请确认服务可用，示例地址不会自动探测。</p>
    ${[
      ["本地解析", (e) => !e.external],
      ["scantext-pp · 同步解析，每份最多 10 页", (e) => e.kind === "scantext"],
      [
        "MinerU 官方云 · 每份最多 200 页，可能计费",
        (e) => e.kind === "mineru_cloud",
      ],
      ["已登记的自定义接口", (e) => e.kind === "custom"],
      [
        "其他接口与命令",
        (e) =>
          e.external &&
          !["custom", "scantext", "mineru_cloud"].includes(e.kind),
      ],
    ]
      .map(([name, test]) => {
        const items = list.filter(test);
        if (!items.length) return "";
        return `<section class="card space"><div class="pad row"><h2>${name} <small>${items.length}</small></h2></div>${table(
          ["服务 / 标识", "输入或协议", "版本 / 地址", "凭证", ""],
          items
            .map(
              (e) => `<tr>
          <td><b>${esc(e.label)}</b>${hint(e.id)}</td>
          <td>${esc({ scantext: "原件 · 同步", mineru_cloud: "原件 · 异步" }[e.kind] || e.transport || (e.kind === "offline" ? "本地预测" : !e.external ? "文字层 PDF" : e.kind))}${e.result_path ? hint(e.result_path) : ""}</td>
          <td>${esc(e.version)}${e.url ? hint(e.url) : ""}</td>
          <td>${e.key_env ? badge(e.credential_ready ? "已配置" : "未设置", e.credential_ready ? "ok" : "warn") + hint(e.key_env) : "—"}</td>
          <td>${btn("选用", "useEngine", e.id, "small")}</td></tr>`,
            )
            .join(""),
        )}</section>`;
      })
      .join("")}`;
  if ($("register")) $("register").onclick = serviceForm;
  document
    .querySelectorAll("[data-act=useEngine]")
    .forEach(
      (b) =>
        (b.onclick = () =>
          newRun(undefined, undefined, undefined, b.dataset.val)),
    );
}
function serviceForm() {
  const m = dialog(
    "添加自定义接口",
    `<form id="customForm" class="form">
    <div class="fields"><label>服务名称<input name="label" maxlength="80" required placeholder="例如 本地 OCR"></label>
    <label>版本<input name="version" maxlength="80" placeholder="例如 2026.12" required></label></div>
    <label>POST 地址<input name="url" type="url" maxlength="2048" required placeholder="http://127.0.0.1:9000/parse"></label>
    <div class="fields"><label>原件传输<select name="transport">${opt("multipart", "multipart 文件") + opt("base64", "Base64 JSON") + opt("binary", "二进制原件")}</select></label>
    <label>文件字段<input name="file_field" value="file" required></label>
    <label>请求认证<select name="auth">${opt("none", "无") + opt("bearer", "Bearer") + opt("api_key", "X-API-Key")}</select></label></div>
    <div class="fields"><label>响应格式<select name="response">${opt("json", "JSON") + opt("plain", "UTF-8 纯文本")}</select></label>
    <label>内容格式<select name="format">${["text", "markdown", "html"].map((t) => opt(t)).join("")}</select></label></div>
    <div class="fields" id="mapping"><label>结果路径<input name="result_path" value="data.text" maxlength="200"></label>
    <label>页内文字路径（可选）<input name="page_path" placeholder="如 content" maxlength="200"></label></div>
    <div class="faint hint">仅本机可登记，保存时不发送文件。外部地址须用 HTTPS。凭证只通过专用环境变量提供，请勿把密钥填入任何字段。需业务成功码、页码校验等高级映射时请配置引擎 TOML。</div>
    <div class="action">${btn("取消", "close", "", "")}<button class="primary" id="saveService">保存接口</button></div></form>`,
  );
  const form = $("customForm");
  const f = form.elements;
  f.transport.onchange = () => {
    f.file_field.disabled = f.transport.value === "binary";
  };
  f.response.onchange = () => {
    const plain = f.response.value === "plain";
    $("mapping").hidden = plain;
    if (plain) f.format.value = "text";
    f.format.disabled = plain;
  };
  form.onsubmit = async (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(form));
    data.plain_response = data.response === "plain";
    delete data.response;
    if (data.plain_response) {
      delete data.page_path;
      delete data.result_path;
    }
    $("saveService").disabled = true;
    try {
      const e = await call("/api/operator/services", data);
      if (m !== modal) return;
      hide();
      await render();
      notice(
        e.key_env
          ? "已保存。请设置 " + e.key_env + " 后重启服务。"
          : "已保存接口，可在新建评测中选择。",
      );
    } catch (error) {
      if (m === modal) {
        notice(error.message);
        $("saveService").disabled = false;
      }
    }
  };
}
function apiPage() {
  const snippet = `import os, time
from pathlib import Path
import httpx

key = os.environ.get("DOCBENCH_API_TOKEN")${init.shared ? "" : ' or Path("private/docbench-api.key").read_text().strip()'}

client = httpx.Client(
    base_url=${JSON.stringify(location.origin)},
    headers={"Authorization": "Bearer " + key},
    trust_env=False,
    timeout=60,
)

def api(path, body=None):
    r = client.get(path) if body is None else client.post(path, json=body)
    return r.raise_for_status().json()

engines = {e["id"]: e for e in api("/api/init")["engines"]}
choice = {"pack": "starter", "track": "native", "limit": 2}
selection = api("/api/select", choice)
targets = [
    {"engine": name, **{k: engines[name][k] for k in ("revision", "params", "timeout")}}
    for name in ("mupdf", "pdfium")
]
group = api("/api/batches", {**choice, "targets": targets,
    "expected_selection": selection["selection"]})
path = "/api/batches/" + group["batch"]
while True:
    result = api(path)
    if all(r["status"] not in ("queued", "validating", "running") for r in result["runs"]):
        break
    time.sleep(1)
print(result)
print(api("/api/review?batch=" + group["batch"]))`;
  $("main").innerHTML =
    `<div class="row"><h1>API 接入</h1><a class="button" href="/api/openapi.json" target="_blank" rel="noopener">OpenAPI JSON ↗</a></div>
    <div class="card inner space help"><div class="row"><h2>${esc(location.origin)}</h2>${badge(init.api_enabled ? "Bearer 已启用" : "Bearer 未启用", init.api_enabled ? "ok" : "warn")}</div>
    <p class="sm">调用方使用工作区令牌。本机可用 python -m lab api-key 创建私有令牌文件，示例从项目根目录读取。也可以在服务端和调用端使用同一环境变量 DOCBENCH_API_TOKEN。共享工作区仅适用于可互相查看数据的可信成员。</p>
    <p>默认仅允许本机访问。共享模式需 HTTPS 反向代理。网络接口需管理员加入 DOCBENCH_SHARED_ENGINES，并在任务中显式授权。</p>
    <div class="line sm"><b>Python 示例</b><button class="small right" id="copyApi">复制示例</button></div><pre class="plain" id="snippet">${esc(snippet)}</pre></div>
    <section class="card space">${table(
      ["请求", "用途"],
      [
        ["GET /api/init", "列出数据集、可选服务及当前配置版本"],
        [
          "POST /api/uploads",
          "上传多份 files 和可选同名 answers，带答案时设 reviewed=true",
        ],
        ["POST /api/select", "核对文件数、页数和选择摘要"],
        ["POST /api/batches", "同一组样本启动一项或多项服务"],
        ["GET /api/batches/{batch}/samples", "按样本查看各服务结果"],
        ["GET /api/runs/{run}/report", "读取计分结果、分组和分母"],
        ["GET /api/review", "筛选未复核结果"],
        ["GET /api/runs/{run}/sample/{id}", "查看原始证据及复核版本"],
        ["POST /api/runs/{run}/review/{id}", "提交人工意见"],
      ]
        .map(([a, b]) => `<tr><td><code>${a}</code></td><td>${b}</td></tr>`)
        .join(""),
    )}</section>`;
  $("copyApi").onclick = async () => {
    await navigator.clipboard.writeText(snippet);
    notice("已复制示例，不含令牌");
  };
}

function peerSummary(peers) {
  if (!peers || peers.services.length < 2) return "";
  if (peers.available < 2)
    return hint("同组中成功且非空的结果不足两份，暂无法比较。");
  const cells =
    peers.same_tables == null
      ? "均未返回结构化表格"
      : peers.same_tables
        ? "表格一致"
        : "表格不同";
  return hint(
    "同组 " +
      peers.available +
      " 份成功且非空的输出中，分段严格文本" +
      (peers.same_text ? "一致" : "不同") +
      "，" +
      cells +
      "。服务间一致不代表正确。",
  );
}

// Review notes stay in the workspace. Render only escaped text and validated cell coordinates.
function caseGrid(cells) {
  if (!cells.length) return hint("表格未能展开，请查看原始标记与告警");
  let width = 0,
    height = 0;
  const anchors = new Map();
  for (const cell of cells) {
    width = Math.max(width, cell.c + (cell.cs || 1) - 1);
    height = Math.max(height, cell.r + (cell.rs || 1) - 1);
    anchors.set(cell.r + ":" + cell.c, cell);
  }
  if (width * height > 100000 || width > 1000)
    return hint("网格过大，请核对结构化记录");
  const through = new Map();
  let html = '<div class="caseScroll"><table>';
  for (let r = 1; r <= height; r++) {
    html += "<tr>";
    for (let col = 1; col <= width; col++) {
      if (through.get(col) >= r) continue;
      const c = anchors.get(r + ":" + col);
      if (!c) {
        html += '<td title="未返回该格" class="caseGap">·</td>';
        continue;
      }
      const rs = +c.rs || 1,
        cs = +c.cs || 1;
      html += `<td title="行 ${r} 列 ${col} · ${rs} × ${cs}" rowspan="${rs}" colspan="${cs}">${esc(c.text)}</td>`;
      for (let k = col; k < col + cs; k++) through.set(k, r + rs - 1);
    }
    html += "</tr>";
  }
  return html + "</table></div>";
}

async function caseLibrary(id) {
  const entries = await call("/api/cases");
  if (id !== view) return;
  $("main").innerHTML =
    `<h1>错误案例</h1>${auditLinks()}<p>下方筛选只针对目审记录，选择渠道仍包含保留和缺证。查看全部字符差异请打开上方的内容差异。</p><p class="hint">逐页对照原件和服务输出。同页可能有多种问题，标为「保留」仅代表本次观察点符合。目审不计入自动评分。</p>`;
  if (!entries.length) {
    $("main").innerHTML += hint("当前工作区暂无案例");
    return;
  }
  const menu = (key, title) =>
    `<select aria-label="${title}" id="case-${key}">${opt("", title)}${[...new Set(entries.map((x) => x[key]))].map((v) => opt(v)).join("")}</select>`;
  $("main").insertAdjacentHTML(
    "beforeend",
    `<div class="line filters caseFilter">${menu("engine", "全部渠道")}${menu("file", "全部文件")}${menu("type", "全部场景")}${menu("level", "全部判定")}<input id="caseSearch" placeholder="搜索页码、字段、错误点"><span id="caseCount"></span></div>
  <div class="caseBody"><aside id="caseList"></aside><section id="caseDetail"></section></div>`,
  );
  let seq = 0;
  async function show(e) {
    const ticket = ++seq,
      pane = $("caseDetail");
    pane.innerHTML = `<div class="line">${badge(e.level, e.level === "错误" ? "bad" : e.level === "保留" ? "" : "warn")}<b>${esc(e.file)} · 第 ${+e.page} 页</b>${esc(e.type)}</div>
    <p>原件　${esc(e.expected)}</p><div class="line" id="caseEngines"></div><p class="caseNote">${esc(e.note)}</p><div class="casePanes"><div><div class="line"><b>原件</b><button id="zoomCase" class="small">放大</button></div><div class="caseScroll"><img alt="原件第 ${+e.page} 页" src="/api/preview/${sid(e.pack)}/${sid(e.uid)}/${+e.num}?dpi=144"></div></div><div id="caseOutput">正在读取…</div></div>`;
    for (const other of entries.filter(
      (x) => x.uid === e.uid && x.pack === e.pack && x.page === e.page,
    )) {
      const b = document.createElement("button");
      b.textContent = other.engine;
      b.className = other === e ? "small primary" : "small";
      b.onclick = () => show(other);
      $("caseEngines").append(b);
    }
    $("zoomCase").onclick = () =>
      pane.querySelector("img").classList.toggle("enlarged");
    try {
      const obj = await call(
        "/api/runs/" + sid(e.run) + "/sample/" + sid(e.uid),
      );
      if (ticket !== seq || view !== id) return;
      if (obj.sample.sha256 !== e.sha256) throw Error("样本哈希已变化");
      const pages = obj.prediction?.pages || [];
      $("caseOutput").innerHTML =
        `<div class="line"><b>${esc(e.engine)}</b><select aria-label="输出页" id="outputPage">${pages.map((_, i) => opt(i, "输出第 " + (i + 1) + " 页", i + 1 === e.num)).join("")}</select><a href="#run/${sid(e.run)}">批次</a></div><div class="caseScroll" id="caseContent"></div>`;
      const paint = () => {
        const page = pages[+$("outputPage").value];
        $("caseContent").innerHTML = page
          ? hint((page.warnings || []).join(" · ")) +
            page.tables.map(caseGrid).join("") +
            `<details ${!page.tables.length ? "open" : ""}><summary>纯文本</summary><pre>${esc(page.text)}</pre></details><details><summary>原始投影文本</summary><pre>${esc(page.literal)}</pre></details>`
          : hint("无解析结果");
      };
      $("outputPage").onchange = paint;
      paint();
    } catch (err) {
      if (ticket === seq && view === id)
        $("caseOutput").textContent = err.message;
    }
  }
  function filter() {
    const q = $("caseSearch").value.trim().toLowerCase();
    const visible = entries.filter(
      (e) =>
        ["engine", "file", "level", "type"].every(
          (k) => !$("case-" + k).value || $("case-" + k).value === e[k],
        ) &&
        [e.note, e.expected, e.uid, e.page].join(" ").toLowerCase().includes(q),
    );
    $("caseCount").textContent = visible.length + " 条";
    $("caseList").innerHTML = visible
      .map(
        (e, i) =>
          `<button data-case="${i}">${badge(e.level, e.level === "错误" ? "bad" : e.level === "保留" ? "" : "warn")} ${esc(e.type)}<br><b>${esc(e.file)} · ${+e.page} 页</b><small>${esc(e.engine)} · ${esc(e.uid)}</small></button>`,
      )
      .join("");
    const select = (b) => {
      for (const el of $("caseList").children)
        el.classList.toggle("chosen", el === b);
      show(visible[+b.dataset.case]);
    };
    for (const b of $("caseList").children) b.onclick = () => select(b);
    if (visible.length) select($("caseList").firstElementChild);
    else {
      seq++;
      $("caseDetail").textContent = "没有符合条件的案例";
    }
  }
  for (const el of document.querySelectorAll(
    ".caseFilter select,.caseFilter input",
  ))
    el.oninput = filter;
  const jump = location.hash.split("/")[1];
  const entry = entries.find((e) => e.run + "-" + e.page === jump);
  if (entry) {
    $("case-engine").value = entry.engine;
    $("case-file").value = entry.file;
    $("caseSearch").value = String(entry.page);
  }
  filter();
}

function auditLinks() {
  return `<div class="line caseFilter"><a class="button" href="#audit/vision">匿名读图复核</a><a class="button" href="#audit/judge">交叉校验与 Qwen</a><a class="button" href="#audit/business">业务错误对照</a><a class="button" href="#cases">目审记录</a><a class="button" href="#audit/content">MinerU VLM · 内容差异</a><a class="button" href="#audit/forms">11 页 · 四路结构复核</a></div>`;
}

async function formsAudit(id, mode) {
  const data = await call(
    mode === "vision"
      ? "/api/blind-report"
      : mode === "judge"
        ? "/api/judge-report"
        : "/api/forms-audit",
  );
  if (id !== view) return;
  $("main").innerHTML =
    `<h1>离线复核</h1>${auditLinks()}<section id="auditBody"></section>`;
  const body = $("auditBody");
  if (mode === "vision") return paintBlind(body, data);
  if (mode === "judge") return judgeView(body, data);
  if (!data.results) {
    body.textContent = "本机尚无复核快照或无访问权限";
    return;
  }
  if (mode === "business") return businessView(body, data.business);
  if (mode === "content") {
    const { docs, run, total, edits } = data.content;
    body.innerHTML = `<h2>MinerU VLM · ${(100 - (100 * edits) / total).toFixed(2)}% 内容准确率</h2>
 <p>10 份合成 PDF · ${total} 个去空白参考字符 · ${edits} 次编辑 · ${docs.filter((d) => d.edits).length} 份存在差异　<a href="#run/${sid(run)}">原批次</a></p>
 <p class="caseNote">金额、日期、编号错误与标点、公式写法差异都计入编辑距离。以下按整份文本对齐，连续编辑会合成一段。位置从 1 开始，∅ 代表空串。与 11 页真实报表独立。</p>
 ${docs.map((d) => `<details class="auditRow"><summary><b>${esc(d.uid)}</b>　${d.edits} 次编辑 / ${d.size} 字符</summary><button class="small auditOpen" data-uid="${esc(d.uid)}">原件、答案与输出</button>${d.ops.map((x) => `<p>第 ${x.ref[0] + 1} 位　${esc(x.before)}<del>${esc(x.expected || "∅")}</del> → <ins>${esc(x.actual || "∅")}</ins>${esc(x.after)}</p>`).join("") || "去空白内容一致"}</details>`).join("")}`;
    for (const button of body.querySelectorAll(".auditOpen")) {
      button.onclick = () =>
        inspectSample(sid(button.dataset.uid), sid(run)).catch((e) =>
          notice(e.message),
        );
    }
    return;
  }
  const all = data.results;
  const engines = [...new Set(all.map((r) => r.engine))];
  body.innerHTML = `<h2>结构复核 · ${all.filter((r) => r.manual === r.auto).length} / ${all.length} 个页次标签一致</h2>
 <p>${esc(data.version)} · 仅评标注点。错误优先于错页，其次为缺证。保留仅表示已检查项通过。目审的“存疑”单列为分歧。</p>
 <p class="caseNote">灰底按禁填候选区检查，白底按可填候选区检查。空格保留不代表输出能区分两者。页归属使用切片页号，标题使用原件物理页号。</p>
 <div class="line caseFilter"><select id="auditEngine" aria-label="渠道">${opt("", "全部渠道")}${engines.map((v) => opt(v, v, v === "MinerU VLM")).join("")}</select>
 <select id="auditStatus" aria-label="复核状态">${["全部页次", "目审分歧", "含错误", "含错页", "含缺证"].map((v) => opt(v)).join("")}</select><span id="auditTotal"></span></div><div id="auditRows"></div>`;
  function renderRows() {
    const engine = $("auditEngine").value,
      filter = $("auditStatus").value;
    const rows = all.filter(
      (r) =>
        (!engine || engine === r.engine) &&
        (filter === "全部页次" ||
          (filter === "目审分歧"
            ? r.auto !== r.manual
            : r.counts[filter.slice(1)])),
    );
    $("auditTotal").textContent = rows.length + " 个页次";
    const fmt = (v) =>
      esc(
        v === null
          ? "未提供可定位证据"
          : v === ""
            ? "空格"
            : typeof v === "string"
              ? v
              : JSON.stringify(v),
      );
    $("auditRows").innerHTML = rows
      .map(
        (
          r,
        ) => `<details class="auditRow"><summary>${badge(r.auto, r.auto === "错误" ? "bad" : r.auto === "保留" ? "" : "warn")} <b>${esc(r.file)} · 第 ${+r.page} 页</b>　${esc(r.engine)}　目审 ${esc(r.manual)} ${r.manual !== r.auto ? "· 分歧" : ""}　${Object.entries(
          r.counts,
        )
          .map(([k, v]) => esc(k) + " " + +v)
          .join(" / ")}</summary>
 <p>目审记录　${esc(r.note)}</p><a href="#cases/${sid(r.run)}-${+r.page}">对照原件与输出${r.original !== r.run ? "（已保存的重试）" : ""}</a>
 ${["错误", "错页", "缺证", "通过"]
   .filter((k) => r.counts[k])
   .map(
     (k) =>
       `<details ${["错误", "错页"].includes(k) ? "open" : ""}><summary>${k} · ${+r.counts[k]}</summary>${r.tests
         .filter((t) => t.status === k)
         .map(
           (t) =>
             `<p><b>${esc(t.kind)} · ${esc(t.label)}</b><br>预期　${fmt(t.expected)}<br>实际　${fmt(t.actual)}</p>`,
         )
         .join("")}</details>`,
   )
   .join("")}</details>`,
      )
      .join("");
  }
  $("auditEngine").onchange = $("auditStatus").onchange = renderRows;
  renderRows();
}

function businessView(body, data) {
  if (!data) {
    body.textContent = "尚未生成业务复核快照";
    return;
  }
  const [vlm, auto, native, old] = data.engines;
  const kinds = [
    ...new Set(
      data.cases.flatMap((c) =>
        Object.values(c.values)
          .filter((v) => v.level !== "一致")
          .map((v) => v.kind),
      ),
    ),
  ];
  const levels = ["关键", "需复核", "仅格式", "缺证"];
  const brief = (t) =>
    !t ? "无同项证据" : t.actual === "" ? "未输出" : t.actual;
  const match = (c, e) => c.values[e]?.level === "一致";
  const causes = {
    金额: "金额与原件不符，直接影响结算。请同时核对调整额和结算总额。",
    日期: "日期字段发生变化，不能沿用原件的业务日期。",
    时间: "时间字段不同，可能改变事件顺序。",
    正负号: "符号改变会影响收支方向或数值范围。",
    编号: "编号逐字符匹配，保留前导零，区分 I、l、1 以及 O、0。",
    数字: "数值或对应分值不一致。需核对数量、档位或范围。",
    整行遗漏: "缺少原文中的整行或选项，可能遗漏操作要求。",
    跨页归属:
      "结构行被放在其他页，按页回查会失败。文字可能仍在合并后的表格里。",
    表头归属: "列与父表头或字段不对应，不能直接按列取数。",
    空白行丢失:
      "续表只保留四排独立空格，签字栏跨十列进入表内。无法确定少的是哪一个期间。",
    续表标识: "缺少续表字样，后续自动拼表可能受影响。",
    表示格式: "按限定规则还原全半角或摄氏度表示后内容一致。",
    标点: "标点变化可能影响断句，暂列复核。",
    底色证据: "空白不代表允许填写。缺少可核验的底色标记。",
  };
  body.innerHTML = `<h2>业务错误对照</h2><p class="hint">10 份合成文件和 11 页真实报表 · 仅使用历史结果。按检查项计数，同一页可有多项。原生 PaddleOCR-VL 为 scantext-pp 的另一条路径。</p>
 <div class="line caseFilter bizFilters">
 <select aria-label="解析渠道" id="bizEngine">${data.engines.map((e) => opt(e, e === old ? e + "（历史）" : e)).join("")}</select>
 <select aria-label="严重程度" id="bizLevel">${opt("", "全部程度")}${levels.map((l) => opt(l, l, l === "关键")).join("")}</select>
 <select aria-label="错误类型" id="bizKind">${opt("", "全部类型")}${kinds.map((k) => opt(k)).join("")}${kinds.includes("正负号") ? "" : opt("正负号", "正负号（0）")}</select>
 <select aria-label="scantext 同项" id="bizMatch">${opt("", "scantext 同项对照")}${opt("hit", "至少一路一致")}${opt("miss", "无一致证据")}</select>
 <input id="bizQuery" placeholder="文件、页码、原文或结果"></div>
 <p id="bizCount"></p><div class="caseBody bizBody"><aside id="caseList"></aside><section id="bizDetail"></section></div>`;
  const title = (c) =>
    c.uid.startsWith("health")
      ? "卫生规范"
      : c.uid === "labor08"
        ? "劳动工资"
        : c.uid;
  const severity = (v) =>
    badge(
      v.level,
      v.level === "关键" ? "bad" : v.level === "需复核" ? "warn" : "",
    );
  function show(c, e) {
    const t = c.values[e],
      pane = $("bizDetail"),
      pack = sid(c.pack),
      uid = sid(c.uid);
    const src = `/api/preview/${pack}/${uid}/${+c.num}?dpi=144`;
    const peers = [e, ...data.engines.filter((k) => k !== e && k !== old)];
    const mapping =
      c.uid === "office-014-weasyprint-mapping" &&
      ["金额", "日期", "时间", "数字", "编号"].includes(t.kind);
    const note = mapping
      ? "此样本的 PDF 文字层包含错误字符映射。数值与可见原件冲突，不能据此确定服务内部采用了哪条路径。"
      : "";
    const band = t.band;
    const specific =
      t.kind === "跨页归属" && c.page === 87
        ? "scantext 自动保留了页界，但第 28 题丢了分值，不能直接替换整页。"
        : t.kind === "整行遗漏" && c.page === 15
          ? "两路 scantext 都有建议复查和建议转诊，只有自动路由同时保留了本页位置。"
          : t.kind === "空白行丢失" && c.uid === "labor08"
            ? "两路 scantext 都无法独立对齐该续表，不能证明能补回空白行。"
            : "";
    pane.innerHTML = `<div class="line caseFilter">${severity(t)} <b>${esc(t.kind)} · ${esc(title(c))} 第 ${+c.page} 页</b> <a href="/api/file/${pack}/${uid}">下载原件${c.pack === "cnforms11" ? "切片" : ""}</a></div>
 <div class="bizCompare"><div>
 <div class="line"><b>原件</b><button id="bizZoom" class="small">${band ? "查看整页" : "放大"}</button></div>
 <div id="bizViewport"><div id="bizImage"><img alt="原件第 ${+c.page} 页">${band ? `<span style="left:${band[0] * 100}%;top:${band[1] * 100}%;width:${band[2] * 100}%;height:${band[3] * 100}%"></span>` : ""}</div></div>
 <small>${esc(c.uid)} · ${esc(t.label)}</small>
 </div><div class="bizRead"><div><small>标准答案</small><strong>${esc(t.expected)}</strong></div>
 ${peers
   .map((k) => {
     const v = c.values[k];
     return `<div class="${k === e ? "bizSelected" : ""}"><small>${esc(k)}　${v ? severity(v) : ""}</small><strong>${esc(brief(v))}</strong>${v ? `<button class="link" data-biz-run="${esc(v.run)}">查看该路完整输出</button>` : ""}</div>`;
   })
   .join("")}
 </div></div>
 <p class="caseNote">${esc(causes[t.kind] || "请结合原件和该路输出复核标注范围内的差异。")} ${esc(note)} ${esc(specific)}</p>
 <p class="hint">一致仅表示同一检查项符合。跨页归属、内容和表头分别核对，不能直接替换整页。缺少同项证据时不推断正确。</p>`;
    const box = $("bizViewport"),
      img = box.querySelector("img");
    let zoom = !!band;
    function position() {
      box.classList.toggle("bizZoom", zoom);
      if (zoom && band) {
        box.scrollTop =
          img.clientHeight * (band[1] + band[3] / 2) - box.clientHeight / 2;
        box.scrollLeft = Math.max(0, img.clientWidth * band[0] - 18);
      } else box.scrollTop = box.scrollLeft = 0;
    }
    call(src, undefined, true)
      .then(async (response) => {
        if (
          response.headers.get("X-Input-Sha256") !== c.sha256 ||
          Number(response.headers.get("X-Page")) !== c.num
        )
          throw Error("原件或页号已变化，请重新核对");
        const file = await response.blob();
        if (!img.isConnected) return;
        const url = URL.createObjectURL(file);
        img.onload = () => {
          URL.revokeObjectURL(url);
          position();
        };
        img.onerror = () => {
          URL.revokeObjectURL(url);
          box.textContent = "无法显示原件";
        };
        img.src = url;
      })
      .catch((err) => {
        box.textContent = err.message;
      });
    $("bizZoom").onclick = () => {
      zoom = !zoom;
      position();
      $("bizZoom").textContent = zoom ? "查看整页" : "放大";
    };
    for (const b of pane.querySelectorAll("[data-biz-run]"))
      b.onclick = () =>
        inspectSample(uid, sid(b.dataset.bizRun), +c.num).catch((err) =>
          notice(err.message),
        );
  }
  function draw() {
    const e = $("bizEngine").value,
      l = $("bizLevel").value,
      k = $("bizKind").value,
      q = $("bizQuery").value.toLowerCase().trim(),
      m = $("bizMatch");
    m.hidden = e !== vlm;
    const rows = data.cases.filter((c) => {
      const t = c.values[e];
      return (
        t &&
        t.level !== "一致" &&
        (!l || t.level === l) &&
        (!k || t.kind === k) &&
        (e !== vlm ||
          !m.value ||
          (match(c, auto) || match(c, native)) === (m.value === "hit")) &&
        [c.uid, title(c), c.page, t.expected, t.actual, t.label]
          .join(" ")
          .toLowerCase()
          .includes(q)
      );
    });
    $("bizCount").textContent =
      rows.length +
      " 项 · " +
      new Set(rows.map((c) => c.uid + "/" + c.page)).size +
      " 页" +
      (e === vlm
        ? "　其中 scantext 至少一路同项一致 " +
          rows.filter((c) => match(c, auto) || match(c, native)).length +
          " 项"
        : "");
    $("caseList").innerHTML = rows
      .map((c) => {
        const v = c.values[e];
        return `<button>${severity(v)} ${esc(v.kind)}<br><b>${esc(title(c))} · ${+c.page} 页</b><small>${esc(v.expected.slice(0, 30))}</small></button>`;
      })
      .join("");
    const buttons = [...$("caseList").children];
    buttons.forEach(
      (b, i) =>
        (b.onclick = () => {
          buttons.forEach((el) => el.classList.toggle("chosen", el === b));
          show(rows[i], e);
        }),
    );
    if (buttons.length) buttons[0].click();
    else
      $("bizDetail").textContent =
        "这一组合没有记录。可调整严重程度或错误类型。";
  }
  for (const el of body.querySelectorAll(
    ".bizFilters select,.bizFilters input",
  ))
    el.oninput = draw;
  draw();
}

function judgeView(body, data) {
  if (!data.cases) {
    body.textContent = "暂无本机交叉校验报告";
    return;
  }
  const action = {
    keep: "漏检",
    review: "提示复核",
    replace: "建议改用原生 VL",
  };
  const labels = [
    "scantext 自动 + 原生 VL",
    "Qwen + 原生 VL",
    "scantext 自动 + Qwen",
  ];
  body.innerHTML = `<h2>交叉校验 · ${data.cases.length} 个已知异常</h2>
 <p class="caseNote">基准为 MinerU VLM。程序先读取匿名预测并冻结决策，再核对答案。样本已参与规则设计，只用于回归。下方的 Qwen 结果是独立转录，不参与第一轮决策。</p>
 <div style="overflow:auto"><table><thead><tr><th>校验渠道</th><th>自动修对</th><th>提示复核</th><th>漏检</th><th>正确字段误报</th><th>正确字段改错</th></tr></thead><tbody>${data.variants.map((v, i) => `<tr><td>${labels[i]}</td><td>${+v.controls.fixed}</td><td>${+v.actions.review}</td><td>${v.actions.keep || 0}</td><td>${+v.controls.false_alarm} / ${+v.controls.correct}</td><td>${v.controls.corrupted || 0} / ${+v.controls.correct}</td></tr>`).join("")}</tbody></table></div>
 <p class="hint">正确对照限于合成样本的可对齐字段。保留原始预测，未回写文档。表格页界和缺行只提醒复核。</p>
 <div class="line caseFilter"><select id="judgeFilter" aria-label="决策筛选">${opt("", "全部异常")}${Object.entries(
   action,
 )
   .map(([k, v]) => opt(k, v))
   .join(
     "",
   )}${opt("extra", "仅 Qwen 补回")}${opt("missing", "Qwen 未补回")}</select><b id="judgeCount"></b>
 <a href="#run/${sid(data.qwen[0])}">Qwen · 合成 18 页</a><a href="#run/${sid(data.qwen[1])}">Qwen · 公开 11 页</a></div><div id="judgeList"></div>`;
  function paint() {
    const f = $("judgeFilter").value;
    const items = data.cases.filter(
      (c) =>
        !f ||
        f === c.event.action ||
        (f === "extra" && c.qok && !c.old) ||
        (f === "missing" && !c.qok),
    );
    $("judgeCount").textContent = items.length + " 项";
    $("judgeList").innerHTML = items
      .map(
        (
          c,
        ) => `<details class="auditRow"><summary>${badge(action[c.event.action], c.event.action === "keep" ? "bad" : "")}　<b>${esc(c.kind)} · ${esc(c.uid)} 第 ${+c.page} 页</b>　${c.qok ? (c.old ? "Qwen 同项正确" : "仅 Qwen 补回") : "Qwen 未补回"}</summary>
  <p>原答案　${esc(c.expected)}<br>MinerU VLM　${esc(c.original || "未输出")}<br>判定依据　${esc(c.event.reason || "三路一致，仍可能同错")}${c.event.action === "replace" ? "<br>采用原生 VL　" + esc(c.event.values[c.event.source]) : ""}<br>Qwen　${esc(c.q?.actual || "无可确认的同项证据")}</p><button class="small" data-judge="${esc(c.uid)}" data-page="${+c.num}" data-case-run="${sid(data.qwen[c.uid.startsWith("health") || c.uid.startsWith("labor") ? 1 : 0])}">核对原件与 Qwen 输出</button></details>`,
      )
      .join("");
    for (const b of body.querySelectorAll("[data-judge]"))
      b.onclick = () =>
        inspectSample(
          sid(b.dataset.judge),
          b.dataset.caseRun,
          +b.dataset.page,
        ).catch((e) => notice(e.message));
  }
  $("judgeFilter").onchange = paint;
  paint();
}

// Anonymous review
function paintBlind(root, data) {
  if (!data.rows) {
    root.textContent = "本机暂无匿名复核或无权限";
    return;
  }
  const { rows, images, paddle } = data;
  const e = (x) =>
    String(x ?? "未提取")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  const $ = (s) => root.querySelector(s);
  const match = (g, s) =>
    rows.filter((r) => r.group === g && r.status === s).length;
  const labels = ["MinerU VLM", "scantext 自动", "scantext 原生 VL"];
  const reasons = {
    code: "编号含形似字符，注意 O / 0、I / 1 及跨行拼接。",
    reference: "编号中的 I、1、l 与 O、0 需要逐位核对。",
    page: "只定位指定锚点所在切片，不代表整表已正确归页。",
    options: "只核对选项文字，不验证复选框或勾选状态。",
    blank:
      "旧口径取上表 5 个期间。续表横线在 481.4、506.9、532.4、558.0、592.0 pt，隔出 4 行。583.2 pt 是灰底起点。此题不能证明丢了整行，禁填格须另验。",
    tail: "核验末句，候选显示各路实际末句。",
  };
  root.innerHTML = `<div class="blind"><small>DOCBENCH　/　QWEN4-35B-A3B　·　103 项</small><h2>局部读图能否纠错？</h2>
 <div class="bStats"><div>剩余问题 · 旧口径<b>${match("剩余18", "正确")} / 18</b></div><div>规则已修 · 保持正确<b>${match("规则已修", "正确")} / 9</b></div><div>正确对照 · 保持正确<b>${match("正确对照", "正确")} / 76</b></div></div>
 <p>建议仅提示复核。#4 将正确编号改错。#44 横线支持 4 行，旧参考为 5 个期间，单列待裁决。跨页题只验锚点。没有写回原结果。</p>
 <details><summary>实验方法与限制</summary><p>逐题发送原图局部及随机去重的匿名候选，可另填 NEW 或弃答。回复冻结后揭盲，忽略空白，保留符号和大小写。76 个对照中仅 4 个有多个不同的非空候选。样本按已知问题选取，不推算生产误改率。模型依据是回复原文，可能有误。</p></details>
 <details><summary>独立转录 · PaddleOCR-VL-1.8　29 页</summary><p>OCR: · 160 DPI · 4096 tokens。合成 10 份 / 18 页，${["内容", "严格", "数字", "单元格 F1", "整份通过"].map((l, i) => l + " " + (100 * paddle.rates[["content", "strict", "numbers", "cell", "full"][i]]).toFixed(2) + "%").join(" · ")}。公开 11 页中截断计失败，缺证和错误均不通过。该模式未参与匿名候选。</p>${paddle.forms.map((f) => `<p>${e(f.uid)}　原件第 ${f.page} 页　${e(f.result)}　${f.finish === "stop" ? `${f.chars} 字符 · ${f.tables} 表` : "finish_reason = length"}</p>`).join("")}</details>
 <div class="bBar"><select aria-label="筛选组">${["全部", "剩余18", "规则已修", "正确对照", "误改", "仍错", "争议", "NEW", "多候选"].map((x) => `<option>${x}</option>`).join("")}</select><input type="search" placeholder="搜索文件、字段、值或 #序号" aria-label="搜索记录"><span></span></div><div class="bRows"></div></div>`;
  const redraw = () => {
    const f = $("select").value,
      q = $("input").value.trim().toLowerCase();
    const list = rows
      .filter(
        (r) =>
          [
            "全部",
            r.group,
            r.status,
            r.choice,
            r.kind === "blank" ? "争议" : "",
            Object.keys(r.options).length > 1 ? "多候选" : "",
          ].includes(f) &&
          [r.uid, r.question, r.gold, r.value, ...r.values, "#" + r.id].some(
            (v) => String(v).toLowerCase().includes(q),
          ),
      )
      .sort(
        (a, b) =>
          Number(a.status === "正确") - Number(b.status === "正确") ||
          a.id - b.id,
      );
    $(".bBar span").textContent = list.length + " 项";
    $(".bRows").innerHTML = list
      .map(
        (r) =>
          `<details data-row="${r.id}"><summary><strong class="${r.status === "正确" ? "" : "bWarn"}">#${r.id}　${r.kind === "blank" ? "争议" : e(r.status)}</strong>　${e(r.uid)} · 第 ${r.page} 页 · ${e(r.key)}　${e(r.group)}<br>${e(r.question)}　<b>${e(r.value || "待复核")}</b></summary><img alt="本题实际发送的局部原图"><p>Qwen　${e(r.choice)} · ${e(r.value)}　｜　参考　${e(r.gold)}<br>${e(reasons[r.kind] || "")}</p><p>模型依据　${e(r.evidence)}</p>${r.values.map((v, j) => `<p>${labels[j]}　${e(Object.keys(r.options).find((k) => r.options[k] === v) || "—")}　${e(v)}</p>`).join("")}<small>回复 SHA-256　${e(r.raw)}</small></details>`,
      )
      .join("");
    for (const d of root.querySelectorAll("[data-row]")) {
      d.ontoggle = () => {
        const im = d.querySelector("img");
        if (!d.open || im.hasAttribute("src")) return;
        const raw = atob(
          images[rows.find((r) => r.id === +d.dataset.row).image],
        );
        const u = URL.createObjectURL(
          new Blob([Uint8Array.from(raw, (c) => c.charCodeAt(0))], {
            type: "image/png",
          }),
        );
        im.onload = im.onerror = () => URL.revokeObjectURL(u);
        im.src = u;
      };
    }
    const first = $("[data-row]");
    if (first) first.open = true;
  };
  $("input").oninput = $("select").onchange = redraw;
  redraw();
}
