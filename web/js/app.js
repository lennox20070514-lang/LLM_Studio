import { mockApi as api } from './mock-api.js';

const MULTIMODAL_META = {
  audio: {
    title: '语音',
    engine: 'CosyVoice 2 · SenseVoice',
    route: 'POST /v1/audio/speech  ·  POST /v1/audio/transcriptions',
    flowRun: '拉起语音服务 (~3 GB)',
    candidates: ['CosyVoice 2 (TTS)', 'Fish Speech (TTS)', 'SenseVoice (ASR)', 'faster-whisper (ASR)']
  },
  image: {
    title: '图像',
    engine: 'ComfyUI Headless API',
    route: 'POST /v1/images/generations',
    flowRun: '拉起 ComfyUI 生图 (~9 GB)',
    candidates: ['FLUX.1 FP8 / GGUF', 'Qwen-Image 量化版', '工作流 JSON 模板']
  },
  video: {
    title: '视频',
    engine: 'ComfyUI Video Queue',
    route: 'POST /v1/videos/generations',
    flowRun: '拉起 Wan 视频推理 (~11 GB)',
    candidates: ['Wan 2.2 5B (480p)', 'Wan 14B GGUF 量化', 'RIFE 插帧 / 超分']
  }
};

let snap = null;
let currentView = 'llm';
let statsMode = 'daily';
let busyModelId = null;
let isBenchRunning = false;
const revealedKeys = new Set();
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
  }, 1900);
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

  const isMM = view in MULTIMODAL_META;
  $$('.view').forEach((v) => v.classList.remove('active'));
  if (isMM) {
    renderMultimodal(view);
    $('#view-multimodal').classList.add('active');
  } else {
    $(`#view-${view}`).classList.add('active');
  }
}

function renderTopbar() {
  const activeModel = snap.models.find((m) => m.id === snap.activeModelId);
  const dot = $('#top-status-dot');
  const navDot = $('#nav-llm-dot');

  dot.className = 'pulse-dot';
  if (busyModelId) {
    dot.classList.add('loading');
    $('#top-model-name').textContent = '切换中…';
    $('#top-model-meta').textContent = '';
    $('#btn-top-stop').classList.add('hidden');
  } else if (activeModel) {
    dot.classList.add('running');
    navDot.classList.add('on');
    $('#top-model-name').textContent = activeModel.name;
    $('#top-model-meta').textContent = `${snap.activeConfig.ctxSize / 1024}K · ${snap.activeConfig.thinking ? '思考' : '快速'}`;
    $('#btn-top-stop').classList.remove('hidden');
  } else {
    navDot.classList.remove('on');
    $('#top-model-name').textContent = '待机';
    $('#top-model-meta').textContent = '0 模型驻留';
    $('#btn-top-stop').classList.add('hidden');
  }

  const pct = Math.min(100, (snap.vramUsedGb / snap.hardware.vramTotalGb) * 100);
  const bar = $('#top-vram-bar');
  bar.style.width = `${pct.toFixed(1)}%`;
  bar.classList.toggle('high', pct >= 82);
  $('#top-vram-val').textContent = `${snap.vramUsedGb.toFixed(1)} / ${snap.hardware.vramTotalGb.toFixed(1)} GB`;

  const bench = activeModel ? snap.benchmarks[activeModel.id] : null;
  if (!isBenchRunning) {
    $('#top-speed-val').textContent = bench ? bench.genTps.toFixed(1) : '--';
  }
  $('#btn-top-bench').disabled = !activeModel || isBenchRunning || Boolean(busyModelId);
}

function renderLLMView() {
  const activeModel = snap.models.find((m) => m.id === snap.activeModelId);

  // Context segmented
  $$('#ctx-segmented .seg-btn').forEach((btn) => {
    const val = Number(btn.dataset.ctx);
    btn.classList.toggle('active', val === snap.activeConfig.ctxSize);
    btn.disabled = !activeModel || Boolean(busyModelId);
  });

  // Thinking toggle
  const thinkOn = snap.activeConfig.thinking;
  const sw = $('#toggle-thinking');
  sw.classList.toggle('on', thinkOn);
  sw.setAttribute('aria-checked', String(thinkOn));
  const chip = $('#thinking-state-chip');
  chip.textContent = thinkOn ? '开' : '关';
  chip.classList.toggle('on', thinkOn);

  // Bench readout
  const bench = activeModel ? snap.benchmarks[activeModel.id] : null;
  if (!isBenchRunning) {
    $('#bench-gen').textContent = bench ? bench.genTps.toFixed(1) : '--';
    $('#bench-prefill').textContent = bench ? bench.prefillTps : '--';
    $('#bench-ttft').textContent = bench ? bench.ttftMs : '--';
  }
  $('#btn-run-bench').disabled = !activeModel || isBenchRunning || Boolean(busyModelId);

  // Models list
  $('#llm-count-meta').textContent = `${snap.models.length} 个已就绪 · 单活互斥`;
  const list = $('#model-list');
  list.innerHTML = '';

  snap.models.forEach((m) => {
    const isRunning = snap.activeModelId === m.id && !busyModelId;
    const isLoading = busyModelId === m.id;
    const b = snap.benchmarks[m.id];

    const card = document.createElement('div');
    card.className = `model-card${isRunning ? ' active' : ''}`;
    card.innerHTML = `
      <div class="model-card-head">
        <div>
          <div class="model-name">${m.name}</div>
          <div class="model-badges">
            <span class="badge">${m.quant}</span>
            <span class="badge">${m.sizeGb} GB</span>
            <span class="badge ${m.fit === 'good' ? 'fit-good' : 'fit-tight'}">${m.fitLabel}</span>
          </div>
        </div>
        <span class="status-badge ${isLoading ? 'loading' : isRunning ? 'running' : ''}">
          ${isLoading ? '加载中…' : isRunning ? '运行中' : '未启用'}
        </span>
      </div>
      <div class="model-metrics mono">
        <span>默认 ${m.defaultCtx / 1024}K</span>
        <span>·</span>
        <span>${b ? b.genTps.toFixed(1) + ' tok/s' : '--'}</span>
        <span>·</span>
        <span>${fmtNum(m.tokens)} tok</span>
      </div>
      <div class="model-card-foot">
        <span class="model-file mono" title="${m.file}">${m.file}</span>
        ${
          isRunning
            ? `<button class="btn-subtle btn-xs" data-action="stop" data-id="${m.id}">停止</button>`
            : `<button class="btn-primary btn-xs" data-action="start" data-id="${m.id}" ${busyModelId ? 'disabled' : ''}>${isLoading ? '启动中…' : '启用'}</button>`
        }
      </div>
    `;
    list.appendChild(card);
  });
}

function renderKeysView() {
  const activeModel = snap.models.find((m) => m.id === snap.activeModelId);
  $('#ep-base-url').textContent = snap.gateway.baseUrl;
  $('#ep-active-target').textContent = activeModel ? activeModel.name : '未启动（待机）';

  const authSw = $('#toggle-require-auth');
  authSw.classList.toggle('on', snap.gateway.requireAuth);
  authSw.setAttribute('aria-checked', String(snap.gateway.requireAuth));

  const lanSw = $('#toggle-lan');
  lanSw.classList.toggle('on', snap.gateway.allowLan);
  lanSw.setAttribute('aria-checked', String(snap.gateway.allowLan));

  const container = $('#key-list');
  container.innerHTML = '';

  if (!snap.keys.length) {
    container.innerHTML = `<div class="key-row"><span class="muted-text">暂无 Key，点击右上角「新建 Key」</span></div>`;
    return;
  }

  snap.keys.forEach((k) => {
    const shown = revealedKeys.has(k.id);
    const confirming = confirmingDeleteKeys.has(k.id);
    const scopeLabels = { llm: '语言', audio: '语音', image: '图像', video: '视频' };
    const scopesHtml = k.scopes.map((s) => `<span class="badge">${scopeLabels[s] || s}</span>`).join('');

    const row = document.createElement('div');
    row.className = `key-row${k.enabled ? '' : ' disabled'}`;
    row.innerHTML = `
      <div class="key-info">
        <div class="key-title-line">
          <span class="key-name">${k.name}</span>
          ${scopesHtml}
          ${k.enabled ? '' : '<span class="badge">已暂停</span>'}
        </div>
        <div class="key-secret-line mono">
          <span>${shown ? k.secret : maskSecret(k.secret)}</span>
          <span>·</span>
          <span>${k.requests} 次</span>
          <span>·</span>
          <span>${fmtNum(k.tokens)} tok</span>
        </div>
      </div>
      <div class="key-actions">
        <button class="copy-btn" data-key-action="reveal" data-id="${k.id}">${shown ? '隐藏' : '查看'}</button>
        <button class="copy-btn" data-key-action="copy" data-id="${k.id}">复制 Key</button>
        <button class="copy-btn" data-key-action="copy-env" data-id="${k.id}">复制 .env</button>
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

  // Mode segmented state
  $$('#stats-mode-seg .seg-btn').forEach((b) => b.classList.toggle('active', b.dataset.mode === statsMode));

  // Build 7-row matrix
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
    // 52 weeks x 7 rows bar-dot matrix (ChatGPT / agy_token_shower style)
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
        // Fill from bottom (row 6) upward
        const lit = 6 - r < filledRows;
        const dot = document.createElement('div');
        dot.className = `matrix-dot ${lit ? (statsMode === 'cumulative' ? 'l3' : 'l4') : ''}`;
        dot.addEventListener('mouseenter', () => {
          $('#matrix-readout').textContent = `${w.start} ~ ${w.end} · ${statsMode === 'cumulative' ? '累计' : '周计'} ${fmtNum(w.val)} tok · ${w.reqs} 次调用`;
        });
        grid.appendChild(dot);
      }
    });
  }

  // Month labels
  const monthsEl = $('#matrix-months');
  const monthLabels = [];
  const now = new Date();
  for (let m = 11; m >= 0; m--) {
    const dt = new Date(now.getFullYear(), now.getMonth() - m, 1);
    monthLabels.push(`${dt.getMonth() + 1}月`);
  }
  monthsEl.innerHTML = monthLabels.map((m) => `<span>${m}</span>`).join('');

  // Model distribution
  const maxModelTok = Math.max(1, ...snap.models.map((m) => m.tokens));
  $('#model-dist-list').innerHTML = snap.models
    .map((m) => {
      const pct = ((m.tokens / maxModelTok) * 100).toFixed(1);
      return `
        <div class="dist-item">
          <div class="dist-top">
            <span class="dist-name">${m.name}</span>
            <span class="dist-nums mono">${m.avgTps.toFixed(1)} tok/s · KV ${(m.cacheHit * 100).toFixed(0)}% · ${fmtNum(m.tokens)}</span>
          </div>
          <div class="dist-bar-track"><div class="dist-bar-fill" style="width:${pct}%"></div></div>
        </div>
      `;
    })
    .join('');

  // Key distribution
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

function renderMultimodal(type) {
  const meta = MULTIMODAL_META[type];
  $('#mm-title').textContent = meta.title;
  $('#mm-engine').textContent = meta.engine;
  $('#mm-route').textContent = meta.route;
  $('#mm-flow-run').textContent = meta.flowRun;
  $('#mm-candidates').innerHTML = meta.candidates.map((c) => `<span class="pill-static">${c}</span>`).join('');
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

function renderAll() {
  renderTopbar();
  renderLLMView();
  renderKeysView();
  renderStatsView();
  renderEnvView();
}

async function handleBenchmark() {
  if (!snap.activeModelId || isBenchRunning) return;
  isBenchRunning = true;
  renderTopbar();
  renderLLMView();
  $('#bench-gen').textContent = '…';
  try {
    const { result, snapshot } = await api.runBenchmark((cur) => {
      $('#top-speed-val').textContent = cur.toFixed(1);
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
  // Navigation
  $$('.nav-item').forEach((btn) => {
    btn.addEventListener('click', () => switchView(btn.dataset.view));
  });

  // Theme toggle
  $('#btn-theme').addEventListener('click', () => {
    const cur = document.documentElement.getAttribute('data-theme');
    setTheme(cur === 'dark' ? 'light' : 'dark');
  });

  // Reset mock
  $('#btn-reset-mock').addEventListener('click', async () => {
    snap = await api.reset();
    revealedKeys.clear();
    confirmingDeleteKeys.clear();
    renderAll();
    showToast('已重置模拟数据');
  });

  // Copy gateway chip
  $('#chip-copy-base').addEventListener('click', () => {
    copyText(snap.gateway.baseUrl, null, '已复制 Base URL');
  });

  // Stop from topbar
  $('#btn-top-stop').addEventListener('click', async () => {
    busyModelId = '__stopping__';
    renderAll();
    snap = await api.stopModel();
    busyModelId = null;
    renderAll();
    showToast('模型已停止 · 显存已释放');
  });

  // Context switch
  $$('#ctx-segmented .seg-btn').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const ctx = Number(btn.dataset.ctx);
      if (ctx === snap.activeConfig.ctxSize || busyModelId) return;
      busyModelId = snap.activeModelId;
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
    showToast(next ? '思考模式已开启 · 即时生效' : '思考模式已关闭 · 即时生效');
  });

  // Benchmarks
  $('#btn-top-bench').addEventListener('click', handleBenchmark);
  $('#btn-run-bench').addEventListener('click', handleBenchmark);

  // Model list start / stop
  $('#model-list').addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-action]');
    if (!btn || busyModelId) return;
    const { action, id } = btn.dataset;
    busyModelId = id;
    renderAll();
    if (action === 'start') {
      snap = await api.startModel(id);
      const m = snap.models.find((x) => x.id === id);
      showToast(`${m.name} 已启动`);
    } else {
      snap = await api.stopModel();
      showToast('模型已停止 · 显存已释放');
    }
    busyModelId = null;
    renderAll();
  });

  // Endpoint copy buttons
  $$('.endpoint-card .copy-btn').forEach((btn) => {
    btn.addEventListener('click', () => copyText(btn.dataset.copy, btn));
  });

  // Gateway toggles
  $('#toggle-require-auth').addEventListener('click', async () => {
    snap = await api.updateGatewaySettings({ requireAuth: !snap.gateway.requireAuth });
    renderKeysView();
    showToast(snap.gateway.requireAuth ? '已开启 Key 鉴权' : '已切换为本机免 Key 调试');
  });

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

  $$('#new-key-scopes .scope-chip').forEach((chip) => {
    chip.addEventListener('click', () => chip.classList.toggle('active'));
  });

  $('#btn-confirm-new-key').addEventListener('click', async () => {
    const name = $('#input-key-name').value;
    const scopes = $$('#new-key-scopes .scope-chip.active').map((c) => c.dataset.scope);
    const res = await api.createKey(name, scopes);
    snap = res.snapshot;
    revealedKeys.add(res.key.id);
    $('#input-key-name').value = '';
    $('#new-key-drawer').classList.add('hidden');
    renderAll();
    await copyText(res.key.secret, null, `已生成并复制 ${res.key.name}`);
  });

  // Key row actions
  $('#key-list').addEventListener('click', async (e) => {
    const el = e.target.closest('[data-key-action]');
    if (!el) return;
    const { keyAction, id } = el.dataset;
    const keyObj = snap.keys.find((k) => k.id === id);
    if (!keyObj) return;

    if (keyAction === 'reveal') {
      if (revealedKeys.has(id)) revealedKeys.delete(id);
      else revealedKeys.add(id);
      renderKeysView();
    } else if (keyAction === 'copy') {
      copyText(keyObj.secret, el, '已复制 API Key');
    } else if (keyAction === 'copy-env') {
      const envBlock = `OPENAI_BASE_URL=${snap.gateway.baseUrl}\nOPENAI_API_KEY=${keyObj.secret}\nOPENAI_MODEL=${snap.gateway.modelAlias}`;
      copyText(envBlock, el, '已复制 .env 配置');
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
