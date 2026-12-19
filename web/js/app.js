import { mockApi as api, MODEL_CATALOG, estimateModelVram } from './mock-api.js';

const CATEGORY_META = {
  llm: { title: '语言推理', route: '' },
  audio: { title: '语音', route: '/v1/audio/*' },
  image: { title: '图像', route: '/v1/images/generations' },
  video: { title: '视频', route: '/v1/videos/generations' }
};

let snap = null;
let currentView = 'llm';
let modalCategory = 'llm';
let statsMode = 'daily';
let busyModelId = null;
let isBenchRunning = false;
const downloadingIds = new Map();
const confirmingDeleteKeys = new Set();

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function fmtNum(n) {
  if (n >= 1e9) return (n / 1e9).toFixed(2) + 'B';
  if (n >= 1e6) return (n / 1e6).toFixed(2) + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(1) + 'K';
  return String(n);
}

function maskSecret(s) {
  return `${s.slice(0, 12)}••••${s.slice(-4)}`;
}

function getRunningModels(category) {
  return snap.models.filter(
    (m) => snap.runningModelIds.includes(m.id) && (!category || m.category === category)
  );
}

function showToast(text) {
  const stack = $('#toast-stack');
  const el = document.createElement('div');
  el.className = 'toast';
  el.textContent = text;
  stack.appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transform = 'translateY(6px)';
    el.style.transition = 'all 0.16s ease';
    setTimeout(() => el.remove(), 180);
  }, 2100);
}

async function copyText(text, btnEl, toastMsg = '已复制') {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement('textarea');
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
  }
  if (btnEl) {
    const prev = btnEl.textContent;
    btnEl.classList.add('copied');
    btnEl.textContent = '已复制';
    setTimeout(() => {
      btnEl.classList.remove('copied');
      btnEl.textContent = prev;
    }, 1400);
  }
  showToast(toastMsg);
}

function setTheme(theme) {
  document.documentElement.setAttribute('data-theme', theme);
  localStorage.setItem('llm_station_theme', theme);
  const isDark = theme === 'dark';
  $('#icon-sun').classList.toggle('hidden', !isDark);
  $('#icon-moon').classList.toggle('hidden', isDark);
  $('#theme-label').textContent = isDark ? '浅色' : '深色';
}

function switchView(view) {
  currentView = view;
  $$('.nav-item').forEach((btn) => btn.classList.toggle('active', btn.dataset.view === view));

  const isMM = view === 'audio' || view === 'image' || view === 'video';
  $$('.view').forEach((v) => v.classList.remove('active'));
  if (isMM) {
    renderMultimodalView(view);
    $('#view-multimodal').classList.add('active');
  } else {
    $(`#view-${view}`).classList.add('active');
  }
}

function renderTopbar() {
  const running = getRunningModels();
  const dot = $('#top-status-dot');

  // Update sidebar category dots
  ['llm', 'audio', 'image', 'video'].forEach((cat) => {
    const navDot = $(`#nav-dot-${cat}`);
    if (navDot) navDot.classList.toggle('on', getRunningModels(cat).length > 0);
  });

  dot.className = 'pulse-dot';
  if (busyModelId) {
    dot.classList.add('loading');
    $('#top-model-name').textContent = '切换中…';
    $('#top-model-meta').textContent = '';
    $('#btn-top-stop').classList.add('hidden');
  } else if (running.length > 0) {
    dot.classList.add('running');
    $('#top-model-name').textContent = running.map((m) => m.name).join(' + ');
    const llm = running.find((m) => m.category === 'llm');
    $('#top-model-meta').textContent = llm
      ? `${snap.activeConfig.ctxSize / 1024}K · ${snap.activeConfig.thinking ? '思考' : '快速'}`
      : `${running.length} 运行中`;
    $('#btn-top-stop').classList.remove('hidden');
  } else {
    $('#top-model-name').textContent = '待机';
    $('#top-model-meta').textContent = '';
    $('#btn-top-stop').classList.add('hidden');
  }

  // Smart modality sync
  const sm = snap.smartModality;
  ['#toggle-smart-modality', '#toggle-mm-smart'].forEach((sel) => {
    const el = $(sel);
    if (el) {
      el.classList.toggle('on', sm);
      el.setAttribute('aria-checked', String(sm));
    }
  });

  const pct = Math.min(100, (snap.vramUsedGb / snap.hardware.vramTotalGb) * 100);
  const bar = $('#top-vram-bar');
  bar.style.width = `${pct.toFixed(1)}%`;
  bar.classList.toggle('high', pct >= 82);
  $('#top-vram-val').textContent = `${snap.vramUsedGb.toFixed(1)} / ${snap.hardware.vramTotalGb.toFixed(1)} GB`;
}

function buildModelCard(m) {
  const isRunning = snap.runningModelIds.includes(m.id) && !busyModelId;
  const isLoading = busyModelId === m.id;
  const vram = estimateModelVram(m, m.category === 'llm' ? snap.activeConfig.ctxSize : null);

  let speedHtml = '';
  if (m.category === 'llm') {
    const hasReal = typeof m.measuredTps === 'number';
    const val = hasReal ? m.measuredTps.toFixed(1) : `~${m.estTps}`;
    speedHtml = `
      <span class="stat-pair mono">
        <strong>${val}</strong>
        <span>tok/s</span>
        ${hasReal ? '' : '<span class="stat-est">预估</span>'}
      </span>
    `;
  } else if (m.estMetric) {
    speedHtml = `<span class="stat-pair mono"><strong>${m.estMetric}</strong></span>`;
  }

  const card = document.createElement('div');
  card.className = `model-card${isRunning ? ' active' : ''}`;
  card.innerHTML = `
    <div class="model-card-head">
      <div class="model-name">${m.name}</div>
      <span class="status-badge ${isLoading ? 'loading' : isRunning ? 'running' : ''}">
        ${isLoading ? '加载中…' : isRunning ? '运行中' : '未启用'}
      </span>
    </div>
    <div class="model-card-bottom">
      <div class="model-core-stats">
        <span class="stat-pair mono">
          <strong>${vram.toFixed(1)} GB</strong>
          <span class="stat-est">显存</span>
        </span>
        ${speedHtml}
      </div>
      ${
        isRunning
          ? `<button class="btn-subtle btn-xs" data-action="stop" data-id="${m.id}">停止</button>`
          : `<button class="btn-primary btn-xs" data-action="start" data-id="${m.id}" ${busyModelId ? 'disabled' : ''}>${isLoading ? '启动中…' : '启用'}</button>`
      }
    </div>
  `;
  return card;
}

function renderLLMView() {
  const activeLlm = getRunningModels('llm')[0];

  $$('#ctx-segmented .seg-btn').forEach((btn) => {
    const val = Number(btn.dataset.ctx);
    btn.classList.toggle('active', val === snap.activeConfig.ctxSize);
    btn.disabled = !activeLlm || Boolean(busyModelId);
  });

  const thinkOn = snap.activeConfig.thinking;
  const sw = $('#toggle-thinking');
  sw.classList.toggle('on', thinkOn);
  sw.setAttribute('aria-checked', String(thinkOn));
  const chip = $('#thinking-state-chip');
  chip.textContent = thinkOn ? '开' : '关';
  chip.classList.toggle('on', thinkOn);

  const bench = activeLlm ? snap.benchmarks[activeLlm.id] : null;
  if (!isBenchRunning) {
    $('#bench-gen').textContent = bench ? bench.genTps.toFixed(1) : '--';
    $('#bench-prefill').textContent = bench ? bench.prefillTps : '--';
    $('#bench-ttft').textContent = bench ? bench.ttftMs : '--';
  }
  $('#btn-run-bench').disabled = !activeLlm || isBenchRunning || Boolean(busyModelId);

  const list = $('#model-list');
  list.innerHTML = '';
  snap.models.filter((m) => m.category === 'llm').forEach((m) => list.appendChild(buildModelCard(m)));
}

function renderMultimodalView(category) {
  const meta = CATEGORY_META[category];
  $('#mm-title').textContent = meta.title;
  $('#mm-route').textContent = meta.route;
  $('#btn-mm-add').dataset.openAdd = category;
  $('#mm-sched-status').textContent = snap.smartModality
    ? '显存充足时并行 · 不足时自动腾换'
    : '仅在显存充足时并行';

  const list = $('#mm-model-list');
  list.innerHTML = '';
  const items = snap.models.filter((m) => m.category === category);

  if (!items.length) {
    const empty = document.createElement('button');
    empty.className = 'empty-slot-card';
    empty.innerHTML = `
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
      <span>添加${meta.title}模型</span>
    `;
    empty.addEventListener('click', () => openAddModal(category));
    list.appendChild(empty);
    return;
  }

  items.forEach((m) => list.appendChild(buildModelCard(m)));
}

function renderKeysView() {
  const running = getRunningModels();
  $('#ep-base-url').textContent = snap.gateway.baseUrl;
  $('#ep-active-target').textContent = running.length ? running.map((m) => m.name).join(' + ') : '待机';

  const lanSw = $('#toggle-lan');
  lanSw.classList.toggle('on', snap.gateway.allowLan);
  lanSw.setAttribute('aria-checked', String(snap.gateway.allowLan));

  const container = $('#key-list');
  container.innerHTML = '';

  if (!snap.keys.length) {
    container.innerHTML = `<div class="key-row"><span class="muted-text">暂无 Key</span></div>`;
    return;
  }

  snap.keys.forEach((k) => {
    const confirming = confirmingDeleteKeys.has(k.id);
    const row = document.createElement('div');
    row.className = `key-row${k.enabled ? '' : ' disabled'}`;
    row.innerHTML = `
      <div class="key-info">
        <div class="key-title-line">
          <span class="key-name">${k.name}</span>
          ${k.enabled ? '' : '<span class="badge">已暂停</span>'}
        </div>
        <div class="key-secret-line mono">
          <span>${maskSecret(k.secret)}</span>
          <span>·</span>
          <span>${k.requests} 次</span>
          <span>·</span>
          <span>${fmtNum(k.tokens)} tok</span>
        </div>
      </div>
      <div class="key-actions">
        <button class="copy-btn" data-key-action="copy" data-id="${k.id}">复制</button>
        <button class="switch ${k.enabled ? 'on' : ''}" data-key-action="toggle" data-id="${k.id}" title="启用 / 暂停">
          <span class="switch-thumb"></span>
        </button>
        <button class="btn-danger-ghost ${confirming ? 'confirming' : ''}" data-key-action="delete" data-id="${k.id}">
          ${confirming ? '确认删除' : '删除'}
        </button>
      </div>
    `;
    container.appendChild(row);
  });
}

function renderStatsView() {
  const days = snap.dailySeries;
  let totalInput = 0;
  let totalCache = 0;
  let totalOutput = 0;
  let peakDay = 0;
  let activeDays = 0;
  let tpsSum = 0;
  let tpsCount = 0;

  days.forEach((d) => {
    const t = d.input + d.cache + d.output;
    totalInput += d.input;
    totalCache += d.cache;
    totalOutput += d.output;
    if (t > peakDay) peakDay = t;
    if (t > 0) {
      activeDays++;
      if (d.avgTps > 0) {
        tpsSum += d.avgTps;
        tpsCount++;
      }
    }
  });

  const totalTokens = totalInput + totalCache + totalOutput;
  const cacheRate = totalInput + totalCache > 0 ? (totalCache / (totalInput + totalCache)) * 100 : 0;
  const avgTps = tpsCount ? tpsSum / tpsCount : 0;

  const kpis = [
    { val: fmtNum(totalTokens), label: '累计 Token' },
    { val: fmtNum(peakDay), label: '单日峰值' },
    { val: `${cacheRate.toFixed(1)}%`, label: 'KV 命中率' },
    { val: `${avgTps.toFixed(1)}`, label: '均速 tok/s' },
    { val: `${activeDays} 天`, label: '活跃天数' }
  ];

  $('#stats-kpi-grid').innerHTML = kpis
    .map((k) => `<div class="kpi-item"><div class="kpi-val">${k.val}</div><div class="kpi-label">${k.label}</div></div>`)
    .join('');

  $$('#stats-mode-seg .seg-btn').forEach((b) => b.classList.toggle('active', b.dataset.mode === statsMode));

  const grid = $('#matrix-grid');
  grid.innerHTML = '';

  if (statsMode === 'daily') {
    const maxVal = Math.max(1, peakDay);
    days.forEach((d) => {
      const t = d.input + d.cache + d.output;
      const lvl = t === 0 ? '' : t < maxVal * 0.2 ? 'l1' : t < maxVal * 0.45 ? 'l2' : t < maxVal * 0.72 ? 'l3' : 'l4';
      const dot = document.createElement('div');
      dot.className = `matrix-dot ${lvl}`;
      const hit = d.input + d.cache > 0 ? ((d.cache / (d.input + d.cache)) * 100).toFixed(0) : '0';
      dot.addEventListener('mouseenter', () => {
        $('#matrix-readout').textContent = t
          ? `${d.date} · 总 ${fmtNum(t)} · In ${fmtNum(d.input)} / Cache ${fmtNum(d.cache)} (${hit}%) / Out ${fmtNum(d.output)} · ${d.avgTps} tok/s`
          : `${d.date} · 无调用`;
      });
      grid.appendChild(dot);
    });
  } else {
    const weeks = [];
    for (let w = 0; w < 52; w++) {
      const slice = days.slice(w * 7, w * 7 + 7);
      const sum = slice.reduce((acc, d) => acc + d.input + d.cache + d.output, 0);
      const reqs = slice.reduce((acc, d) => acc + d.requests, 0);
      weeks.push({ start: slice[0]?.date || '', end: slice[slice.length - 1]?.date || '', sum, reqs });
    }
    let running = 0;
    const series = weeks.map((w) => {
      running += w.sum;
      return { ...w, val: statsMode === 'cumulative' ? running : w.sum };
    });
    const maxW = Math.max(1, ...series.map((s) => s.val));

    series.forEach((w) => {
      const filledRows = w.val === 0 ? 0 : Math.max(1, Math.round((w.val / maxW) * 7));
      for (let r = 0; r < 7; r++) {
        const lit = 6 - r < filledRows;
        const dot = document.createElement('div');
        dot.className = `matrix-dot ${lit ? (statsMode === 'cumulative' ? 'l3' : 'l4') : ''}`;
        dot.addEventListener('mouseenter', () => {
          $('#matrix-readout').textContent = `${w.start} ~ ${w.end} · ${statsMode === 'cumulative' ? '累计' : '周计'} ${fmtNum(w.val)} tok · ${w.reqs} 次`;
        });
        grid.appendChild(dot);
      }
    });
  }

  const monthsEl = $('#matrix-months');
  const monthLabels = [];
  const now = new Date();
  for (let m = 11; m >= 0; m--) {
    const dt = new Date(now.getFullYear(), now.getMonth() - m, 1);
    monthLabels.push(`${dt.getMonth() + 1}月`);
  }
  monthsEl.innerHTML = monthLabels.map((m) => `<span>${m}</span>`).join('');

  const llmModels = snap.models.filter((m) => m.category === 'llm');
  const maxModelTok = Math.max(1, ...llmModels.map((m) => m.tokens));
  $('#model-dist-list').innerHTML = llmModels
    .map((m) => {
      const pct = ((m.tokens / maxModelTok) * 100).toFixed(1);
      const tps = typeof m.measuredTps === 'number' ? `${m.measuredTps.toFixed(1)}` : `~${m.estTps}`;
      return `
        <div class="dist-item">
          <div class="dist-top">
            <span class="dist-name">${m.name}</span>
            <span class="dist-nums mono">${tps} tok/s · KV ${(m.cacheHit * 100).toFixed(0)}% · ${fmtNum(m.tokens)}</span>
          </div>
          <div class="dist-bar-track"><div class="dist-bar-fill" style="width:${pct}%"></div></div>
        </div>
      `;
    })
    .join('');

  const maxKeyTok = Math.max(1, ...snap.keys.map((k) => k.tokens));
  $('#key-dist-list').innerHTML = snap.keys
    .map((k) => {
      const pct = ((k.tokens / maxKeyTok) * 100).toFixed(1);
      return `
        <div class="dist-item">
          <div class="dist-top">
            <span class="dist-name">${k.name}</span>
            <span class="dist-nums mono">${k.requests} 次 · ${fmtNum(k.tokens)}</span>
          </div>
          <div class="dist-bar-track"><div class="dist-bar-fill" style="width:${pct}%"></div></div>
        </div>
      `;
    })
    .join('');
}

function renderEnvView() {
  const hw = snap.hardware;
  const rows = [
    ['GPU', hw.gpu],
    ['显存', `${hw.vramTotalGb.toFixed(0)} GB`],
    ['内存', `${hw.ramGb} GB`],
    ['驱动 / CUDA', hw.driver],
    ['推理内核', hw.runtime],
    ['数据目录', hw.dataDir]
  ];
  $('#env-hw-list').innerHTML = rows
    .map(([k, v]) => `<div class="kv-row"><span class="kv-k">${k}</span><span class="mono">${v}</span></div>`)
    .join('');

  $('#env-mirror-list').innerHTML = snap.mirrors
    .map(
      (m) => `
      <div class="mirror-item ${snap.activeMirror === m.id ? 'active' : ''}" data-mirror="${m.id}">
        <div>
          <div class="mirror-name">${m.name}</div>
          <div class="mirror-url mono">${m.url}</div>
        </div>
        <span class="badge mono">${m.latencyMs} ms</span>
      </div>
    `
    )
    .join('');
}

function openAddModal(category) {
  modalCategory = category;
  const mirror = snap.mirrors.find((m) => m.id === snap.activeMirror);
  $('#modal-title').textContent = `添加${CATEGORY_META[category].title}模型`;
  $('#modal-mirror-badge').textContent = mirror ? mirror.name : 'ModelScope';
  $('#input-custom-repo').value = '';
  renderCatalog();
  $('#add-modal').classList.remove('hidden');
}

function closeAddModal() {
  $('#add-modal').classList.add('hidden');
}

function renderCatalog() {
  const items = MODEL_CATALOG[modalCategory] || [];
  const list = $('#catalog-list');
  list.innerHTML = '';

  items.forEach((item) => {
    const installed = snap.models.some((m) => m.id === item.id);
    const pct = downloadingIds.get(item.id);
    const metric = item.estTps ? `~${item.estTps} tok/s` : item.estMetric || '';

    const row = document.createElement('div');
    row.className = 'catalog-item';
    row.innerHTML = `
      <div class="catalog-info">
        <div class="catalog-name">${item.name}</div>
        <div class="catalog-meta mono">约 ${item.vramGb} GB 显存${metric ? ' · ' + metric : ''}</div>
      </div>
      ${
        pct !== undefined
          ? `<div class="dl-progress-wrap"><div class="dl-bar"><div class="dl-bar-fill" style="width:${pct}%"></div></div><span class="mono muted-text">${pct}%</span></div>`
          : installed
          ? `<span class="badge">已下载</span>`
          : `<button class="btn-primary btn-xs" data-download-id="${item.id}">下载</button>`
      }
    `;
    list.appendChild(row);
  });
}

function renderAll() {
  renderTopbar();
  renderLLMView();
  if (currentView === 'audio' || currentView === 'image' || currentView === 'video') {
    renderMultimodalView(currentView);
  }
  renderKeysView();
  renderStatsView();
  renderEnvView();
  if (!$('#add-modal').classList.contains('hidden')) {
    renderCatalog();
  }
}

async function handleModelAction(action, id) {
  if (busyModelId) return;
  busyModelId = id;
  renderAll();
  try {
    if (action === 'start') {
      const { swapped, snapshot } = await api.startModel(id);
      snap = snapshot;
      const m = snap.models.find((x) => x.id === id);
      if (swapped.length) {
        showToast(`${m.name} 已启动（已自动卸载 ${swapped.join('、')}）`);
      } else {
        showToast(`${m.name} 已启动`);
      }
    } else {
      snap = await api.stopModel(id);
      showToast('已停止并释放显存');
    }
  } catch (err) {
    showToast(err.message);
  } finally {
    busyModelId = null;
    renderAll();
  }
}

async function handleBenchmark() {
  if (!getRunningModels('llm').length || isBenchRunning) return;
  isBenchRunning = true;
  renderLLMView();
  $('#bench-gen').textContent = '…';
  try {
    const { result, snapshot } = await api.runBenchmark((cur) => {
      $('#bench-gen').textContent = cur.toFixed(1);
    });
    snap = snapshot;
    showToast(`测速完成 · ${result.genTps} tok/s`);
  } catch (e) {
    showToast(e.message);
  } finally {
    isBenchRunning = false;
    renderAll();
  }
}

function bindEvents() {
  $$('.nav-item').forEach((btn) => {
    btn.addEventListener('click', () => switchView(btn.dataset.view));
  });

  $('#btn-theme').addEventListener('click', () => {
    const cur = document.documentElement.getAttribute('data-theme');
    setTheme(cur === 'dark' ? 'light' : 'dark');
  });

  $('#btn-reset-mock').addEventListener('click', async () => {
    snap = await api.reset();
    confirmingDeleteKeys.clear();
    downloadingIds.clear();
    renderAll();
    showToast('已重置模拟数据');
  });

  $('#chip-copy-base').addEventListener('click', () => {
    copyText(snap.gateway.baseUrl, null, '已复制 Base URL');
  });

  // Top stop all
  $('#btn-top-stop').addEventListener('click', async () => {
    busyModelId = '__stopping__';
    renderAll();
    snap = await api.stopModel();
    busyModelId = null;
    renderAll();
    showToast('已全部停止 · 显存已释放');
  });

  // Smart modality toggles (topbar + multimodal view synced)
  const onToggleSmart = async () => {
    const next = !snap.smartModality;
    snap = await api.toggleSmartModality(next);
    renderAll();
    showToast(next ? '智能模态已开启' : '智能模态已关闭');
  };
  $('#toggle-smart-modality').addEventListener('click', onToggleSmart);
  $('#toggle-mm-smart').addEventListener('click', onToggleSmart);

  // Context switch
  $$('#ctx-segmented .seg-btn').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const ctx = Number(btn.dataset.ctx);
      const activeLlm = getRunningModels('llm')[0];
      if (!activeLlm || ctx === snap.activeConfig.ctxSize || busyModelId) return;
      busyModelId = activeLlm.id;
      renderAll();
      snap = await api.updateContext(ctx);
      busyModelId = null;
      renderAll();
      showToast(`上下文已切换为 ${ctx / 1024}K`);
    });
  });

  // Thinking hot toggle
  $('#toggle-thinking').addEventListener('click', async () => {
    const next = !snap.activeConfig.thinking;
    snap = await api.toggleThinking(next);
    renderAll();
    showToast(next ? '思考模式已开启' : '思考模式已关闭');
  });

  // Benchmark
  $('#btn-run-bench').addEventListener('click', handleBenchmark);

  // Model cards start/stop (both LLM & multimodal)
  $('#model-list').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-action]');
    if (btn) handleModelAction(btn.dataset.action, btn.dataset.id);
  });
  $('#mm-model-list').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-action]');
    if (btn) handleModelAction(btn.dataset.action, btn.dataset.id);
  });

  // Open add modal (+)
  $$('[data-open-add]').forEach((btn) => {
    btn.addEventListener('click', () => openAddModal(btn.dataset.openAdd));
  });
  $('#btn-mm-add').addEventListener('click', () => {
    openAddModal($('#btn-mm-add').dataset.openAdd || 'audio');
  });
  $('#btn-close-modal').addEventListener('click', closeAddModal);
  $('#add-modal').addEventListener('click', (e) => {
    if (e.target.id === 'add-modal') closeAddModal();
  });

  // Catalog download
  $('#catalog-list').addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-download-id]');
    if (!btn) return;
    const item = (MODEL_CATALOG[modalCategory] || []).find((x) => x.id === btn.dataset.downloadId);
    if (!item || downloadingIds.has(item.id)) return;
    downloadingIds.set(item.id, 5);
    renderCatalog();
    snap = await api.downloadModel(modalCategory, item, (pct) => {
      downloadingIds.set(item.id, pct);
      renderCatalog();
    });
    downloadingIds.delete(item.id);
    renderAll();
    showToast(`${item.name} 下载完成`);
  });

  // Custom repo download
  $('#btn-download-custom').addEventListener('click', async () => {
    const raw = $('#input-custom-repo').value.trim();
    if (!raw) return;
    const name = raw.split('/').pop().replace(/-GGUF$/i, '');
    const customItem = {
      id: 'custom-' + Date.now(),
      name,
      vramGb: modalCategory === 'llm' ? 5.5 : 4.5,
      estTps: modalCategory === 'llm' ? 70 : null,
      estMetric: modalCategory === 'llm' ? null : '预估',
      defaultCtx: 16384
    };
    $('#input-custom-repo').value = '';
    showToast(`开始下载 ${name}…`);
    snap = await api.downloadModel(modalCategory, customItem);
    renderAll();
    closeAddModal();
    showToast(`${name} 已添加`);
  });

  // Endpoint copy
  $$('.endpoint-card .copy-btn').forEach((btn) => {
    btn.addEventListener('click', () => copyText(btn.dataset.copy, btn));
  });

  // LAN toggle
  $('#toggle-lan').addEventListener('click', async () => {
    snap = await api.updateGatewaySettings({ allowLan: !snap.gateway.allowLan });
    renderKeysView();
    showToast(snap.gateway.allowLan ? '已允许局域网访问' : '已限制仅本机访问');
  });

  // New Key drawer
  $('#btn-open-new-key').addEventListener('click', () => {
    $('#new-key-drawer').classList.toggle('hidden');
    $('#input-key-name').focus();
  });

  $('#btn-cancel-new-key').addEventListener('click', () => {
    $('#new-key-drawer').classList.add('hidden');
  });

  const confirmNewKey = async () => {
    const name = $('#input-key-name').value;
    const res = await api.createKey(name);
    snap = res.snapshot;
    $('#input-key-name').value = '';
    $('#new-key-drawer').classList.add('hidden');
    renderAll();
    await copyText(res.key.secret, null, `已生成并复制 ${res.key.name}`);
  };
  $('#btn-confirm-new-key').addEventListener('click', confirmNewKey);
  $('#input-key-name').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') confirmNewKey();
  });

  // Key row actions
  $('#key-list').addEventListener('click', async (e) => {
    const el = e.target.closest('[data-key-action]');
    if (!el) return;
    const { keyAction, id } = el.dataset;
    const keyObj = snap.keys.find((k) => k.id === id);
    if (!keyObj) return;

    if (keyAction === 'copy') {
      copyText(keyObj.secret, el, '已复制 API Key');
    } else if (keyAction === 'toggle') {
      snap = await api.toggleKey(id);
      renderAll();
      showToast(keyObj.enabled ? 'Key 已暂停' : 'Key 已启用');
    } else if (keyAction === 'delete') {
      if (!confirmingDeleteKeys.has(id)) {
        confirmingDeleteKeys.add(id);
        renderKeysView();
        setTimeout(() => {
          if (confirmingDeleteKeys.delete(id)) renderKeysView();
        }, 3000);
        return;
      }
      confirmingDeleteKeys.delete(id);
      snap = await api.deleteKey(id);
      renderAll();
      showToast('Key 已删除');
    }
  });

  // Stats mode & simulate request
  $$('#stats-mode-seg .seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      statsMode = btn.dataset.mode;
      renderStatsView();
    });
  });

  $('#btn-sim-request').addEventListener('click', async () => {
    const { total, snapshot } = await api.simulateRequest();
    snap = snapshot;
    renderAll();
    showToast(`已记录模拟请求 · +${fmtNum(total)} tok`);
  });

  // Mirror select
  $('#env-mirror-list').addEventListener('click', async (e) => {
    const item = e.target.closest('.mirror-item[data-mirror]');
    if (!item) return;
    snap = await api.setMirror(item.dataset.mirror);
    renderEnvView();
    showToast('镜像源已切换');
  });
}

async function init() {
  const savedTheme = localStorage.getItem('llm_station_theme') || 'light';
  setTheme(savedTheme);
  snap = await api.getSnapshot();
  bindEvents();
  renderAll();
}

init();
