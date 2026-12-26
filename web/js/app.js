import { api, estimateModelVram } from './api.js';
import {
  toast,
  renderNumberFlow,
  createCommandPalette,
  positionFloating,
  initFloatingTooltips,
  syncSegmentedIndicators,
  initSegmentedResizeSync
} from './ui-kit.js';

let segSyncRaf = 0;
function scheduleSegSync() {
  cancelAnimationFrame(segSyncRaf);
  segSyncRaf = requestAnimationFrame(() => syncSegmentedIndicators());
}

let cmdk = null;

const CATEGORY_LABEL = {
  llm: '语言',
  audio: '语音',
  image: '图像',
  video: '视频'
};

const CTX_STOPS_K = [4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256];

let snap = null;
let currentView = 'models';
let activeCategory = 'llm';
let statsMode = 'daily';
let busyModelId = null;
let isBenchRunning = false;
let editingKeyId = null;
let ctxDrawerOpen = false;
let draftCtxK = 32;
let searchResults = null;
let searchHasMore = true;
let searchNextOffset = 0;
let isSearching = false;
let isLoadingMore = false;
let searchTimer = null;
let searchSeq = 0;
let isPingingMirrors = false;
let isCheckingUpdate = false;
let dlPopoverOpen = false;
let studioModelMenuOpen = false;
let themeDrawerOpen = false;
let chatMode = 'text';
let chatImgSize = '1024x1024';
let chatVidFrames = 17;
let imageRefDataUrl = null;
let imageRefName = '';
let imageRefStrength = 0.72;
let videoInitDataUrl = null;
let videoInitName = '';
let chatAttachments = [];
let voiceSubMode = 'tts';
let voiceGroup = 'zh_f';
let chatAudSid = 3;
let voiceSpeed = 1.0;
let chatMessages = [];
let chatImageEntries = [];
let chatVideoEntries = [];
let voiceTtsEntries = [];
let voiceAsrEntries = [];
let chatStreaming = false;
let chatAbort = null;
let chatLastTps = null;
let isRecording = false;
let recTimer = null;
let recSeconds = 0;
let recStream = null;
let recAudioCtx = null;
let recProcessor = null;
let recSamples = [];
let recSampleRate = 48000;
let openQuantIdx = -1;
let loadingQuantIdx = -1;
let localImportMode = false;
let localScanItems = [];
let localScanPath = '';
let isScanningLocal = false;
let confirmCallback = null;
let themeState = {
  mode: 'light',
  palette: 'ice',
  customBg: '#f3f7fc',
  customAccent: '#4c7eb8'
};
let themeSaveTimer = null;
const confirmingDeleteKeys = new Set();
const confirmingDeleteModels = new Set();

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

function showToast(text, opts) {
  toast.show(text, opts);
}

const COPY_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="4" width="11" height="13" rx="2.5"/><path d="M15 17v1a2.5 2.5 0 0 1-2.5 2.5h-6A2.5 2.5 0 0 1 4 18V9.5A2.5 2.5 0 0 1 6.5 7H9"/></svg>';
const CHECK_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';
const TRASH_SVG = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M8 6V4.5A1.5 1.5 0 0 1 9.5 3h5A1.5 1.5 0 0 1 16 4.5V6"/><path d="M6 6l1 14a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-14"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg>';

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
    const prevHtml = btnEl.innerHTML;
    btnEl.classList.add('copied');
    btnEl.innerHTML = CHECK_SVG;
    setTimeout(() => {
      btnEl.classList.remove('copied');
      btnEl.innerHTML = prevHtml;
    }, 1400);
  }
  showToast(toastMsg);
}

const CUSTOM_CSS_KEYS = [
  '--bg-page',
  '--bg-sidebar',
  '--bg-card',
  '--bg-subtle',
  '--bg-hover',
  '--accent',
  '--accent-hover',
  '--accent-soft',
  '--accent-border',
  '--dot-l1',
  '--dot-l2',
  '--dot-l3',
  '--dot-l4'
];

function hexToRgb(hex) {
  const clean = (hex || '').replace('#', '').trim();
  if (!/^[0-9a-fA-F]{6}$/.test(clean)) return { r: 243, g: 247, b: 252 };
  return {
    r: parseInt(clean.slice(0, 2), 16),
    g: parseInt(clean.slice(2, 4), 16),
    b: parseInt(clean.slice(4, 6), 16)
  };
}

function rgbToHex(r, g, b) {
  const clamp = (v) => Math.max(0, Math.min(255, Math.round(v)));
  return (
    '#' +
    [clamp(r), clamp(g), clamp(b)]
      .map((v) => v.toString(16).padStart(2, '0'))
      .join('')
  );
}

function mixHex(a, b, ratio) {
  const ca = hexToRgb(a);
  const cb = hexToRgb(b);
  return rgbToHex(
    ca.r + (cb.r - ca.r) * ratio,
    ca.g + (cb.g - ca.g) * ratio,
    ca.b + (cb.b - ca.b) * ratio
  );
}

function applyThemeState(next, { persist = false } = {}) {
  themeState = { ...themeState, ...next };
  const root = document.documentElement;
  root.setAttribute('data-theme', themeState.mode);

  if (themeState.palette && themeState.palette !== 'ice' && themeState.palette !== 'custom') {
    root.setAttribute('data-palette', themeState.palette);
  } else {
    root.removeAttribute('data-palette');
  }

  if (themeState.palette === 'custom') {
    const isDark = themeState.mode === 'dark';
    const bgHex = themeState.customBg || '#f3f7fc';
    const accHex = themeState.customAccent || '#4c7eb8';
    const accRgb = hexToRgb(accHex);
    const bgRgb = hexToRgb(bgHex);
    const lum = (0.299 * bgRgb.r + 0.587 * bgRgb.g + 0.114 * bgRgb.b) / 255;

    if (isDark) {
      const darkPage = mixHex('#141518', bgHex, 0.1);
      root.style.setProperty('--bg-page', darkPage);
      root.style.setProperty('--bg-sidebar', mixHex('#101114', bgHex, 0.08));
      root.style.setProperty('--bg-card', mixHex('#1c1e22', bgHex, 0.12));
      root.style.setProperty('--bg-subtle', mixHex('#24272c', bgHex, 0.14));
      root.style.setProperty('--bg-hover', mixHex('#2e3138', bgHex, 0.15));
      const darkAcc = mixHex(accHex, '#ffffff', 0.2);
      const daRgb = hexToRgb(darkAcc);
      root.style.setProperty('--accent', darkAcc);
      root.style.setProperty('--accent-hover', mixHex(accHex, '#ffffff', 0.34));
      root.style.setProperty('--accent-soft', `rgba(${daRgb.r}, ${daRgb.g}, ${daRgb.b}, 0.16)`);
      root.style.setProperty('--accent-border', `rgba(${daRgb.r}, ${daRgb.g}, ${daRgb.b}, 0.36)`);
      root.style.setProperty('--dot-l1', mixHex(darkPage, accHex, 0.25));
      root.style.setProperty('--dot-l2', mixHex(darkPage, accHex, 0.45));
      root.style.setProperty('--dot-l3', mixHex(darkPage, accHex, 0.7));
      root.style.setProperty('--dot-l4', darkAcc);
    } else {
      // Keep custom light backgrounds airy & readable even if user picks a deep color
      const softPage = lum < 0.72 ? mixHex(bgHex, '#ffffff', 0.78) : bgHex;
      root.style.setProperty('--bg-page', softPage);
      root.style.setProperty('--bg-sidebar', mixHex(softPage, '#000000', 0.035));
      root.style.setProperty('--bg-card', '#ffffff');
      root.style.setProperty('--bg-subtle', mixHex(softPage, '#000000', 0.055));
      root.style.setProperty('--bg-hover', mixHex(softPage, '#000000', 0.095));
      root.style.setProperty('--accent', accHex);
      root.style.setProperty('--accent-hover', mixHex(accHex, '#000000', 0.14));
      root.style.setProperty('--accent-soft', `rgba(${accRgb.r}, ${accRgb.g}, ${accRgb.b}, 0.12)`);
      root.style.setProperty('--accent-border', `rgba(${accRgb.r}, ${accRgb.g}, ${accRgb.b}, 0.32)`);
      root.style.setProperty('--dot-l1', mixHex('#ffffff', accHex, 0.24));
      root.style.setProperty('--dot-l2', mixHex('#ffffff', accHex, 0.48));
      root.style.setProperty('--dot-l3', accHex);
      root.style.setProperty('--dot-l4', mixHex(accHex, '#000000', 0.22));
    }
  } else {
    CUSTOM_CSS_KEYS.forEach((k) => root.style.removeProperty(k));
  }

  localStorage.setItem('llm_studio_theme_v1', JSON.stringify(themeState));
  localStorage.setItem('llm_station_theme', themeState.mode);
  syncThemeControls();

  if (persist) {
    clearTimeout(themeSaveTimer);
    themeSaveTimer = setTimeout(() => {
      api
        .updateTheme({
          themeMode: themeState.mode,
          themePalette: themeState.palette,
          themeCustomBg: themeState.customBg,
          themeCustomAccent: themeState.customAccent
        })
        .catch(() => {});
    }, 220);
  }
}

function syncThemeControls() {
  $$('#theme-segmented .seg-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.themeVal === themeState.mode);
  });
  $$('#palette-grid .palette-chip').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.palette === themeState.palette);
  });
  const bgInp = $('#input-custom-bg');
  const accInp = $('#input-custom-accent');
  if (bgInp && document.activeElement !== bgInp) bgInp.value = themeState.customBg;
  if (accInp && document.activeElement !== accInp) accInp.value = themeState.customAccent;

  const customBtn = $('#btn-theme-custom');
  const drawer = $('#theme-custom-drawer');
  if (customBtn && drawer) {
    customBtn.classList.toggle('open', themeDrawerOpen);
    customBtn.setAttribute('aria-expanded', String(themeDrawerOpen));
    drawer.classList.toggle('hidden', !themeDrawerOpen);
  }
  scheduleSegSync();
}

function openConfirmModal({ title, message, confirmLabel = '确认', onConfirm }) {
  confirmCallback = onConfirm;
  $('#confirm-title').textContent = title;
  $('#confirm-msg').textContent = message;
  $('#btn-confirm-ok').textContent = confirmLabel;
  $('#confirm-modal').classList.remove('hidden');
}

function closeConfirmModal() {
  confirmCallback = null;
  $('#confirm-modal').classList.add('hidden');
}

function switchView(view) {
  currentView = view;
  $$('.nav-item').forEach((btn) => btn.classList.toggle('active', btn.dataset.view === view));
  $$('.view').forEach((v) => v.classList.toggle('active', v.id === `view-${view}`));
  $('.main-content')?.classList.toggle('studio-full', view === 'chat');
  if (view === 'chat') {
    renderStudioView();
    setTimeout(() => {
      if (chatMode === 'audio' && voiceSubMode === 'tts') $('#voice-tts-input')?.focus();
      else if (chatMode !== 'audio') $('#chat-input')?.focus();
    }, 40);
  } else if (view === 'stats') {
    if (snap) renderStatsView();
    refreshSnapshot();
  } else if (view === 'keys') {
    refreshSnapshot();
  }
  scheduleSegSync();
}

function switchCategory(cat) {
  activeCategory = cat;
  renderModelsView();
  scheduleSegSync();
}

async function refreshSnapshot() {
  try {
    snap = await api.getSnapshot();
    renderAll();
  } catch {
    // ignore transient poll failures
  }
}

function renderTopbar() {
  const running = getRunningModels();
  const dot = $('#top-status-dot');
  const navDot = $('#nav-dot-models');

  dot.className = 'pulse-dot';
  if (busyModelId) {
    dot.classList.add('loading');
    $('#top-model-name').textContent = '加载中…';
    $('#btn-top-stop').classList.add('hidden');
  } else if (running.length > 0) {
    dot.classList.add('running');
    navDot.classList.add('on');
    $('#top-model-name').textContent = running.map((m) => m.name).join(' + ');
    const stopBtn = $('#btn-top-stop');
    stopBtn.textContent = running.length > 1 ? '全部停止' : '停止';
    stopBtn.classList.remove('hidden');
  } else {
    navDot.classList.remove('on');
    $('#top-model-name').textContent = '待机';
    $('#btn-top-stop').classList.add('hidden');
  }

  const pct = Math.min(100, (snap.vramUsedGb / Math.max(1, snap.hardware.vramTotalGb)) * 100);
  const bar = $('#top-vram-bar');
  bar.style.width = `${pct.toFixed(1)}%`;
  bar.classList.toggle('high', pct >= 82);
  renderNumberFlow($('#top-vram-val'), `${snap.vramUsedGb.toFixed(1)} / ${snap.hardware.vramTotalGb.toFixed(1)} GB`);

  // Update badge dot on Settings nav
  const updDot = $('#nav-dot-update');
  if (updDot) updDot.classList.toggle('on', Boolean(snap.update && snap.update.hasUpdate));

  renderDownloadManager();
  renderChatHeader();
}

function renderDownloadManager() {
  const queue = snap.downloadQueue || [];
  const activeTasks = queue.filter((t) => t.status === 'downloading');
  const pausedTasks = queue.filter((t) => t.status === 'paused');
  const trigger = $('#btn-dl-manager');
  const badge = $('#dl-active-badge');

  trigger.classList.toggle('open', dlPopoverOpen);
  trigger.classList.toggle('has-active', activeTasks.length > 0 || pausedTasks.length > 0);
  if (activeTasks.length > 0) {
    const avgPct = Math.round(activeTasks.reduce((a, t) => a + (t.pct || 0), 0) / activeTasks.length);
    badge.textContent = activeTasks.length > 1 ? `${activeTasks.length} · ${avgPct}%` : `${avgPct}%`;
    badge.classList.remove('hidden');
  } else if (pausedTasks.length > 0) {
    badge.textContent = `暂停 ${pausedTasks.length}`;
    badge.classList.remove('hidden');
  } else {
    badge.classList.add('hidden');
  }

  const pop = $('#dl-popover');
  pop.classList.toggle('hidden', !dlPopoverOpen);
  if (!dlPopoverOpen) return;

  const list = $('#dl-task-list');
  if (!queue.length) {
    list.innerHTML = '<div class="dl-empty">当前无下载任务</div>';
    requestAnimationFrame(() => positionFloating(trigger, pop, { offset: 8, padding: 12, align: 'end' }));
    return;
  }

  list.innerHTML = queue
    .map((t) => {
      const isActive = t.status === 'downloading';
      const isPaused = t.status === 'paused';
      const canPause = t.kind === 'model';
      const spd = t.speedMb > 0 ? `${t.speedMb.toFixed(1)} MB/s` : '';
      const sizeInfo = t.totalMb > 0 ? `${t.downloadedMb || 0}/${t.totalMb} MB` : '';
      const statusText =
        t.status === 'done'
          ? '已完成'
          : t.status === 'cancelled'
          ? '已取消'
          : t.status === 'paused'
          ? ['已暂停', sizeInfo].filter(Boolean).join(' · ')
          : t.status === 'error'
          ? `失败：${t.error || ''}`
          : [t.stage || '下载中', sizeInfo, spd].filter(Boolean).join(' · ');

      const tid = escapeHtml(t.id);
      const tname = escapeHtml(t.name);
      const safeStatus = escapeHtml(statusText);
      const pctVal = Math.max(0, Math.min(100, Number(t.pct) || 0));

      let rightCtrl = `<span class="badge mono">${t.status === 'done' ? '完成' : t.status === 'cancelled' ? '取消' : '错误'}</span>`;
      if (isActive) {
        rightCtrl = `<div class="dl-task-btns">${
          canPause ? `<button class="dl-pause-btn" data-pause-dl="${tid}">暂停</button>` : ''
        }<button class="dl-cancel-btn" data-cancel-dl="${tid}">取消</button></div>`;
      } else if (isPaused) {
        rightCtrl = `<div class="dl-task-btns"><button class="dl-pause-btn" data-resume-dl="${tid}">继续</button><button class="dl-cancel-btn" data-cancel-dl="${tid}">取消</button></div>`;
      } else if (t.status === 'error' && canPause) {
        rightCtrl = `<div class="dl-task-btns"><button class="dl-pause-btn" data-resume-dl="${tid}">重试</button><span class="badge mono">错误</span></div>`;
      }

      return `
        <div class="dl-task-row">
          <div class="dl-task-top">
            <span class="dl-task-name" title="${tname}">${tname}</span>
            ${rightCtrl}
          </div>
          ${
            isActive || isPaused
              ? `<div class="dl-bar"><div class="dl-bar-fill" style="width:${pctVal}%"></div></div>`
              : ''
          }
          <div class="dl-task-meta mono">
            <span>${safeStatus}</span>
            ${isActive || isPaused ? `<span>${pctVal}%</span>` : ''}
          </div>
        </div>
      `;
    })
    .join('');

  requestAnimationFrame(() => positionFloating(trigger, pop, { offset: 8, padding: 12, align: 'end' }));
}

function buildModelCard(m) {
  const isRunning = snap.runningModelIds.includes(m.id) && !busyModelId;
  const isLoading = busyModelId === m.id;
  const effectiveCtx = m.category === 'llm'
    ? (isRunning ? snap.activeConfig.ctxSize : (m.ctxSize || m.defaultCtx))
    : null;
  const vram = estimateModelVram(m, effectiveCtx);

  let speedHtml = '';
  if (m.category === 'llm') {
    const hasReal = typeof m.measuredTps === 'number' && m.measuredTps > 0;
    const val = hasReal ? m.measuredTps.toFixed(1) : `~${m.estTps}`;
    speedHtml = `
      <span class="stat-pair mono">
        <strong>${val}</strong>
        <span>tok/s</span>
        ${hasReal ? '' : '<span class="stat-est">预估</span>'}
      </span>
    `;
  } else if (m.estMetric) {
    speedHtml = `<span class="stat-pair mono"><strong>${escapeHtml(m.estMetric)}</strong></span>`;
  }

  const badgeHtml = isLoading
    ? '<span class="status-badge loading">加载中…</span>'
    : isRunning
    ? '<span class="status-badge running">运行中</span>'
    : '';

  const confirmingDel = confirmingDeleteModels.has(m.id);
  const safeMid = escapeHtml(m.id);
  const card = document.createElement('div');
  card.className = `model-card${isRunning ? ' active' : ''}`;
  card.innerHTML = `
    <div class="model-card-head">
      <div class="model-name">${escapeHtml(m.name)}</div>
      ${badgeHtml}
    </div>
    <div class="model-card-bottom">
      <div class="model-core-stats">
        <span class="stat-pair mono">
          <strong>${vram.toFixed(1)} GB</strong>
          <span class="stat-est">显存</span>
        </span>
        ${speedHtml}
      </div>
      <div class="model-card-actions">
        <button class="icon-trash ${confirmingDel ? 'confirming' : ''}" data-action="delete" data-id="${safeMid}" title="${
          m.imported
            ? confirmingDel
              ? '再点一次移出列表（不删原文件）'
              : '从列表移出（保留原文件）'
            : confirmingDel
            ? '再点一次删除模型文件'
            : '删除本地模型'
        }" aria-label="${m.imported ? '移出模型' : '删除模型'}">
          ${TRASH_SVG}
          ${confirmingDel ? '<span class="trash-confirm-label">确认</span>' : ''}
        </button>
        ${
          isRunning
            ? `<button class="btn-subtle btn-xs" data-action="stop" data-id="${safeMid}">停止</button>`
            : `<button class="btn-primary btn-xs" data-action="start" data-id="${safeMid}" ${busyModelId ? 'disabled' : ''}>${isLoading ? '启动中…' : '启用'}</button>`
        }
      </div>
    </div>
  `;
  return card;
}

function fmtCtxK(ctxSize) {
  const k = Math.round(ctxSize / 1024);
  return `${k}K`;
}

function ctxKToRatio(k) {
  if (k <= CTX_STOPS_K[0]) return 0;
  const last = CTX_STOPS_K.length - 1;
  if (k >= CTX_STOPS_K[last]) return 1;
  for (let i = 0; i < last; i++) {
    const a = CTX_STOPS_K[i];
    const b = CTX_STOPS_K[i + 1];
    if (k >= a && k <= b) {
      return (i + (k - a) / (b - a)) / last;
    }
  }
  return 0;
}

function renderCtxSlider() {
  const slider = $('#ctx-slider');
  const fill = $('#ctx-slider-fill');
  const thumb = $('#ctx-slider-thumb');
  const dotsEl = $('#ctx-slider-dots');
  const labelsEl = $('#ctx-slider-labels');

  const ratio = ctxKToRatio(draftCtxK);
  const pct = (ratio * 100).toFixed(3);
  thumb.style.left = `calc(11px + (100% - 22px) * ${ratio})`;
  fill.style.width = `calc(22px + (100% - 22px) * ${ratio})`;

  const last = CTX_STOPS_K.length - 1;
  dotsEl.innerHTML = CTX_STOPS_K.map((stop, idx) => {
    const pos = (idx / last) * 100;
    const isFilled = stop < draftCtxK;
    return `<span class="tick-dot${isFilled ? ' filled' : ''}" style="left:${pos}%"></span>`;
  }).join('');

  labelsEl.innerHTML = CTX_STOPS_K.map((stop, idx) => {
    const pos = (idx / last) * 100;
    const isActive = stop === draftCtxK;
    return `<span class="tick-label${isActive ? ' active' : ''}" data-stop-k="${stop}" style="left:${pos}%">${stop}K</span>`;
  }).join('');

  const inp = $('#input-ctx-custom');
  if (document.activeElement !== inp) {
    inp.value = String(draftCtxK);
  }

  const currentK = Math.round(snap.activeConfig.ctxSize / 1024);
  const applyBtn = $('#btn-ctx-apply');
  applyBtn.disabled = Boolean(busyModelId) || draftCtxK === currentK;
  applyBtn.textContent = busyModelId ? '应用中…' : '应用';
  slider.setAttribute('aria-valuenow', String(draftCtxK));
}

function renderRuntimeBanner() {
  const rt = snap.runtime;
  const sd = snap.sdRuntime;
  const aud = snap.audioRuntime;
  const banner = $('#runtime-banner');
  if (!rt || !banner) return;

  const isLlmInstalling = rt.status === 'installing';
  const isSdInstalling = Boolean(sd && sd.status === 'installing');
  const isAudInstalling = Boolean(aud && aud.status === 'installing');

  const showLlmBanner = activeCategory === 'llm' && !rt.installed && !isLlmInstalling;
  const showImgBanner = activeCategory === 'image' && sd && !sd.installed && !isSdInstalling;
  const showVidBanner = activeCategory === 'video' && sd && !sd.installed && !isSdInstalling;
  const showAudBanner = activeCategory === 'audio' && aud && !aud.installed && !isAudInstalling;
  const showBanner = showLlmBanner || showImgBanner || showVidBanner || showAudBanner;
  banner.classList.toggle('hidden', !showBanner);

  const populateSelect = (sel, info, installing) => {
    if (!sel || !info || !info.backends) return;
    const prev = sel.value;
    const key = info.backends.map((b) => b.id).join(',');
    if (sel.dataset.optsKey !== key) {
      sel.dataset.optsKey = key;
      sel.innerHTML = info.backends
        .map((b) => `<option value="${b.id}">${b.label}</option>`)
        .join('');
    }
    if (prev && info.backends.some((b) => b.id === prev)) {
      sel.value = prev;
    } else {
      sel.value = info.backend || info.recommended || info.backends[0]?.id || '';
    }
    sel.disabled = installing;
  };

  if (showImgBanner && sd) {
    populateSelect($('#select-runtime-backend'), sd, isSdInstalling);
    $('#runtime-banner-title').textContent = `未检测到图像内核 (sd.cpp) · 推荐 ${sd.recommendedLabel || sd.recommended}`;
    $('#btn-install-runtime').textContent = '一键安装';
    $('#btn-install-runtime').dataset.rtKind = 'sd';
  } else if (showVidBanner && sd) {
    populateSelect($('#select-runtime-backend'), sd, isSdInstalling);
    $('#runtime-banner-title').textContent = `未检测到视频内核 (sd.cpp) · 推荐 ${sd.recommendedLabel || sd.recommended}`;
    $('#btn-install-runtime').textContent = '一键安装';
    $('#btn-install-runtime').dataset.rtKind = 'sd';
  } else if (showAudBanner && aud) {
    populateSelect($('#select-runtime-backend'), aud, isAudInstalling);
    $('#runtime-banner-title').textContent = '未检测到语音内核 (sherpa-onnx · 约 47 MB)';
    $('#btn-install-runtime').textContent = '一键安装';
    $('#btn-install-runtime').dataset.rtKind = 'audio';
  } else if (showLlmBanner) {
    populateSelect($('#select-runtime-backend'), rt, isLlmInstalling);
    $('#runtime-banner-title').textContent = `未检测到语言内核 (llama.cpp) · 推荐 ${rt.recommendedLabel || rt.recommended}`;
    $('#btn-install-runtime').textContent = '一键安装';
    $('#btn-install-runtime').dataset.rtKind = 'llm';
  }

  populateSelect($('#select-env-backend'), rt, isLlmInstalling);
  const envBtn = $('#btn-env-install-runtime');
  if (envBtn) {
    envBtn.disabled = isLlmInstalling;
    envBtn.textContent = isLlmInstalling
      ? `${rt.pct || 0}%`
      : rt.installed
      ? '重装'
      : '安装';
  }

  if (sd) {
    populateSelect($('#select-env-sd-backend'), sd, isSdInstalling);
    const sdBtn = $('#btn-env-install-sd');
    if (sdBtn) {
      sdBtn.disabled = isSdInstalling;
      sdBtn.textContent = isSdInstalling
        ? `${sd.pct || 0}%`
        : sd.installed
        ? '重装'
        : '安装';
    }
  }

  if (aud) {
    populateSelect($('#select-env-audio-backend'), aud, isAudInstalling);
    const audBtn = $('#btn-env-install-audio');
    if (audBtn) {
      audBtn.disabled = isAudInstalling;
      audBtn.textContent = isAudInstalling
        ? `${aud.pct || 0}%`
        : aud.installed
        ? '重装'
        : '安装';
    }
  }
}

function renderModelsView() {
  renderRuntimeBanner();
  const sm = snap.smartModality;
  const smSw = $('#toggle-smart-modality');
  smSw.classList.toggle('on', sm);
  smSw.setAttribute('aria-checked', String(sm));

  $$('#model-subtabs .seg-btn').forEach((btn) => {
    const cat = btn.dataset.cat;
    btn.classList.toggle('active', cat === activeCategory);
    const dot = $(`#subdot-${cat}`);
    if (dot) dot.classList.toggle('on', getRunningModels(cat).length > 0);
  });

  const isLlm = activeCategory === 'llm';
  $('#llm-control-card').classList.toggle('hidden', !isLlm);

  if (isLlm) {
    const activeLlm = getRunningModels('llm')[0];
    const currentK = Math.round(snap.activeConfig.ctxSize / 1024);
    if (!ctxDrawerOpen) {
      draftCtxK = currentK;
    }

    const trigger = $('#btn-ctx-toggle');
    $('#ctx-trigger-val').textContent = fmtCtxK(snap.activeConfig.ctxSize);
    trigger.classList.toggle('open', ctxDrawerOpen);
    trigger.setAttribute('aria-expanded', String(ctxDrawerOpen));
    $('#ctx-drawer').classList.toggle('hidden', !ctxDrawerOpen);
    if (ctxDrawerOpen) {
      renderCtxSlider();
    }

    const thinkOn = snap.activeConfig.thinking;
    const sw = $('#toggle-thinking');
    sw.classList.toggle('on', thinkOn);
    sw.setAttribute('aria-checked', String(thinkOn));
    const chip = $('#thinking-state-chip');
    chip.textContent = thinkOn ? '开' : '关';
    chip.classList.toggle('on', thinkOn);

    const bench = activeLlm ? snap.benchmarks[activeLlm.id] : null;
    if (!isBenchRunning) {
      renderNumberFlow($('#bench-gen'), bench ? bench.genTps.toFixed(1) : '--');
      renderNumberFlow($('#bench-prefill'), bench ? String(bench.prefillTps) : '--');
      renderNumberFlow($('#bench-ttft'), bench ? String(bench.ttftMs) : '--');
    }
    $('#btn-run-bench').disabled = !activeLlm || isBenchRunning || Boolean(busyModelId);
  }
  scheduleSegSync();

  const list = $('#model-list');
  list.innerHTML = '';
  const items = snap.models.filter((m) => m.category === activeCategory);

  if (!items.length) {
    const empty = document.createElement('button');
    empty.className = 'empty-slot-card';
    empty.innerHTML = `
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
      <span>添加${CATEGORY_LABEL[activeCategory]}模型</span>
    `;
    empty.addEventListener('click', () => openAddModal(activeCategory));
    list.appendChild(empty);
    return;
  }

  items.forEach((m) => list.appendChild(buildModelCard(m)));
}

function renderKeysView() {
  const effectiveUrl = snap.gateway.allowLan
    ? snap.gateway.lanBaseUrl
    : snap.gateway.baseUrl;
  $('#ep-base-url').textContent = effectiveUrl;
  $('#btn-copy-base').dataset.copy = effectiveUrl;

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
    const isEditing = editingKeyId === k.id;
    const safeKid = escapeHtml(k.id);
    const safeKname = escapeHtml(k.name);
    const row = document.createElement('div');
    row.className = 'key-row';
    row.innerHTML = `
      <div class="key-info">
        <div class="key-title-line">
          ${
            isEditing
              ? `<input type="text" class="key-rename-input" data-rename-input="${safeKid}" value="${safeKname}" maxlength="32" />
                 <button class="icon-pencil active" data-key-action="edit-name" data-id="${safeKid}" title="保存" aria-label="保存名称">
                   ${CHECK_SVG}
                 </button>`
              : `<span class="key-name">${safeKname}</span>
                 <button class="icon-pencil" data-key-action="edit-name" data-id="${safeKid}" title="修改名称" aria-label="修改名称">
                   <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
                 </button>`
          }
        </div>
        <div class="key-secret-line mono">
          <button class="icon-copy" data-key-action="copy" data-id="${safeKid}" title="复制 Key" aria-label="复制 Key">${COPY_SVG}</button>
          <span>${escapeHtml(maskSecret(k.secret))}</span>
          <span>·</span>
          <span>${k.requests} 次</span>
          <span>·</span>
          <span>${fmtNum(k.tokens)} tok</span>
        </div>
      </div>
      <div class="key-actions">
        <button class="icon-trash ${confirming ? 'confirming' : ''}" data-key-action="delete" data-id="${safeKid}" title="${confirming ? '再点一次确认删除' : '删除 Key'}" aria-label="删除 Key">
          ${TRASH_SVG}
          ${confirming ? '<span class="trash-confirm-label">确认</span>' : ''}
        </button>
      </div>
    `;
    container.appendChild(row);
  });

  if (editingKeyId) {
    const inp = container.querySelector(`input[data-rename-input="${editingKeyId}"]`);
    if (inp) {
      inp.focus();
      inp.select();
    }
  }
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
    { val: avgTps > 0 ? `${avgTps.toFixed(1)}` : '--', label: '均速 tok/s' },
    { val: `${activeDays} 天`, label: '活跃天数' }
  ];

  const kpiGrid = $('#stats-kpi-grid');
  if (kpiGrid.children.length !== kpis.length) {
    kpiGrid.innerHTML = kpis
      .map((k) => `<div class="kpi-item"><div class="kpi-val"></div><div class="kpi-label">${escapeHtml(k.label)}</div></div>`)
      .join('');
  }
  if (currentView === 'stats') {
    kpis.forEach((k, idx) => {
      const itemEl = kpiGrid.children[idx];
      if (!itemEl) return;
      const valEl = itemEl.querySelector('.kpi-val');
      const lblEl = itemEl.querySelector('.kpi-label');
      if (lblEl) lblEl.textContent = k.label;
      if (valEl) renderNumberFlow(valEl, k.val);
    });
  }

  $$('#stats-mode-seg .seg-btn').forEach((b) => b.classList.toggle('active', b.dataset.mode === statsMode));
  scheduleSegSync();

  const grid = $('#matrix-grid');
  grid.innerHTML = '';

  if (statsMode === 'daily') {
    const maxVal = Math.max(1, peakDay);
    days.forEach((d) => {
      const t = d.input + d.cache + d.output;
      const lvl = t === 0 ? '' : t < maxVal * 0.2 ? 'l1' : t < maxVal * 0.45 ? 'l2' : t < maxVal * 0.72 ? 'l3' : 'l4';
      const dot = document.createElement('div');
      dot.className = `matrix-dot ${lvl}`;
      dot.addEventListener('mouseenter', () => {
        $('#matrix-readout').textContent = `${d.date} · ${fmtNum(t)} tokens`;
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
          $('#matrix-readout').textContent = `${w.start} ~ ${w.end} · ${fmtNum(w.val)} tokens`;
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
      const pct = m.tokens > 0 ? ((m.tokens / maxModelTok) * 100).toFixed(1) : '0';
      const tps = typeof m.measuredTps === 'number' && m.measuredTps > 0 ? `${m.measuredTps.toFixed(1)}` : `~${m.estTps}`;
      return `
        <div class="dist-item">
          <div class="dist-top">
            <span class="dist-name">${escapeHtml(m.name)}</span>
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
      const pct = k.tokens > 0 ? ((k.tokens / maxKeyTok) * 100).toFixed(1) : '0';
      return `
        <div class="dist-item">
          <div class="dist-top">
            <span class="dist-name">${escapeHtml(k.name)}</span>
            <span class="dist-nums mono">${k.requests} 次 · ${fmtNum(k.tokens)}</span>
          </div>
          <div class="dist-bar-track"><div class="dist-bar-fill" style="width:${pct}%"></div></div>
        </div>
      `;
    })
    .join('');
}

function renderSettingsView() {
  syncThemeControls();

  const traySw = $('#toggle-tray');
  if (traySw) {
    const on = snap.minimizeToTray !== false;
    traySw.classList.toggle('on', on);
    traySw.setAttribute('aria-checked', String(on));
  }

  if (document.activeElement !== $('#input-download-path')) {
    $('#input-download-path').value = snap.downloadDir || snap.defaultDownloadDir;
  }

  const hw = snap.hardware;
  const rows = [
    ['GPU', hw.gpu],
    ['显存', `${hw.vramTotalGb.toFixed(0)} GB`],
    ['内存', `${hw.ramGb} GB`],
    ['驱动 / CUDA', hw.driver],
    ['语言内核', hw.runtime],
    ['图像 / 视频内核', hw.sdRuntime || '未安装'],
    ['语音内核', hw.audioRuntime || '未安装']
  ];
  $('#env-hw-list').innerHTML = rows
    .map(([k, v]) => `<div class="kv-row"><span class="kv-k">${escapeHtml(k)}</span><span class="mono">${escapeHtml(v)}</span></div>`)
    .join('');

  $('#env-mirror-list').innerHTML = snap.mirrors
    .map((m) => {
      let latText = '未测速';
      if (isPingingMirrors) latText = '测速中…';
      else if (typeof m.latencyMs === 'number') {
        latText = m.latencyMs < 0 ? '超时' : `${m.latencyMs} ms`;
      }
      return `
      <div class="mirror-item ${snap.activeMirror === m.id ? 'active' : ''}" data-mirror="${escapeHtml(m.id)}">
        <div>
          <div class="mirror-name">${escapeHtml(m.name)}</div>
          <div class="mirror-url mono">${escapeHtml(m.url)}</div>
        </div>
        <span class="badge mono">${latText}</span>
      </div>
    `;
    })
    .join('');

  const pingBtn = $('#btn-ping-mirrors');
  if (pingBtn) {
    pingBtn.disabled = isPingingMirrors;
    pingBtn.textContent = isPingingMirrors ? '测速中…' : '测速';
  }

  // About & GitHub Auto-Update
  const appInfo = snap.app || { version: '0.6.2', githubUrl: 'https://github.com/lennox20070514-lang/LLM_Studio' };
  const upd = snap.update || {};
  $('#about-version').textContent = `v${appInfo.version}`;
  $('#link-github').href = appInfo.githubUrl;

  const noteEl = $('#about-update-note');
  const chkBtn = $('#btn-check-update');
  const applyBtn = $('#btn-apply-update');

  chkBtn.disabled = isCheckingUpdate || upd.status === 'downloading' || upd.status === 'applying';
  chkBtn.textContent = isCheckingUpdate ? '检查中…' : '检查更新';

  if (upd.status === 'downloading') {
    noteEl.textContent = `下载新版本 ${upd.pct || 0}%`;
    applyBtn.classList.add('hidden');
  } else if (upd.status === 'applying') {
    noteEl.textContent = '正在应用更新并重启…';
    applyBtn.classList.add('hidden');
  } else if (upd.hasUpdate) {
    noteEl.textContent = `发现新版 v${upd.latestVersion}`;
    applyBtn.textContent = `更新至 v${upd.latestVersion}`;
    applyBtn.classList.remove('hidden');
  } else {
    noteEl.textContent = upd.noRelease ? '仓库尚未发布 Release' : upd.checkedAt ? '已是最新' : '';
    applyBtn.classList.add('hidden');
  }
}

function inferQuantLabel(item) {
  if (item.quant) return item.quant;
  const f = item.file || '';
  const m = f.match(/((?:UD[-_])?(?:IQ\d+_[A-Z0-9_]+|Q\d+_[A-Z0-9_]+|MXFP4|FP8|BF16|F16))/i);
  return m ? m[1].toUpperCase() : '';
}

function openAddModal(category) {
  clearTimeout(searchTimer);
  searchSeq++;
  activeCategory = category;
  searchResults = null;
  openQuantIdx = -1;
  loadingQuantIdx = -1;
  localImportMode = false;
  localScanItems = [];
  localScanPath = '';
  isScanningLocal = false;
  const curated = (snap.catalog && snap.catalog[category]) || [];
  searchNextOffset = curated.length;
  searchHasMore = true;
  isSearching = false;
  isLoadingMore = false;
  const mirror = snap.mirrors.find((m) => m.id === snap.activeMirror);
  $('#modal-title').textContent = `添加${CATEGORY_LABEL[category]}模型`;
  $('#modal-mirror-badge').textContent = mirror ? mirror.name : 'ModelScope';
  $('#input-model-search').value = '';
  if ($('#input-local-path')) $('#input-local-path').value = '';
  syncAddModalMode();
  renderCatalog();
  $('#catalog-list').scrollTop = 0;
  $('#add-modal').classList.remove('hidden');
  setTimeout(() => $('#input-model-search').focus(), 40);
}

function closeAddModal() {
  clearTimeout(searchTimer);
  searchSeq++;
  isSearching = false;
  isLoadingMore = false;
  isScanningLocal = false;
  localImportMode = false;
  openQuantIdx = -1;
  loadingQuantIdx = -1;
  $('#add-modal').classList.add('hidden');
}

function syncAddModalMode() {
  const mirror = snap?.mirrors?.find((m) => m.id === snap.activeMirror);
  $('#modal-online-bar')?.classList.toggle('hidden', localImportMode);
  $('#catalog-list')?.classList.toggle('hidden', localImportMode);
  $('#local-import-panel')?.classList.toggle('hidden', !localImportMode);
  const badge = $('#modal-mirror-badge');
  if (badge) {
    badge.textContent = localImportMode ? '本地导入' : mirror ? mirror.name : 'ModelScope';
  }
  if (localImportMode) {
    const hints = (snap?.importHints && snap.importHints[activeCategory]) || {
      formats: '.gguf / .safetensors / .onnx',
      tip: '选择模型目录自动扫描识别，导入不复制原文件。'
    };
    const fmtEl = $('#local-hint-formats');
    const tipEl = $('#local-hint-tip');
    if (fmtEl) fmtEl.textContent = hints.formats || '';
    if (tipEl) tipEl.textContent = hints.tip || '';
    renderLocalImportList();
  }
}

function renderLocalImportList() {
  const list = $('#local-import-list');
  const bar = $('#local-scan-bar');
  const summary = $('#local-scan-summary');
  const allBtn = $('#btn-import-all');
  if (!list) return;

  if (isScanningLocal) {
    bar?.classList.add('hidden');
    list.innerHTML = '<div class="catalog-empty muted-text">正在扫描本地目录…</div>';
    return;
  }

  if (!localScanPath) {
    bar?.classList.add('hidden');
    list.innerHTML = '';
    return;
  }

  if (!localScanItems.length) {
    bar?.classList.add('hidden');
    list.innerHTML = `<div class="catalog-empty muted-text">未检测到可识别的${CATEGORY_LABEL[activeCategory]}模型</div>`;
    return;
  }

  const importable = localScanItems.filter((it) => !it.alreadyExists && it.ready !== false);
  if (bar && summary && allBtn) {
    bar.classList.remove('hidden');
    summary.textContent = `发现 ${localScanItems.length} 个模型`;
    allBtn.classList.toggle('hidden', importable.length < 2);
  }

  list.innerHTML = localScanItems
    .map((it, idx) => {
      const subTag = it.subkind ? `${it.subkind.toUpperCase()} · ` : '';
      const fmtTag = it.formatTag ? `<span class="catalog-author mono">${escapeHtml(it.formatTag)}</span>` : '';
      let actionHtml = '';
      if (it.alreadyExists) {
        actionHtml = '<span class="badge">已存在</span>';
      } else if (it.ready === false) {
        actionHtml =
          '<span class="catalog-manual-tag" title="缺少配套 VAE 或编码器，放入同目录或在线下载同类一键包即可自动复用">缺组件</span>';
      } else {
        actionHtml = `<button class="btn-primary btn-xs" data-local-import-idx="${idx}">导入</button>`;
      }
      return `
        <div class="catalog-item">
          <div class="catalog-item-main">
            <div class="catalog-info">
              <div class="catalog-name-row">
                <div class="catalog-name">${escapeHtml(it.name)}</div>
                ${fmtTag}
              </div>
              <div class="catalog-meta mono">${subTag}${it.sizeGb} GB · 约 ${it.vramGb} GB 显存</div>
            </div>
            ${actionHtml}
          </div>
        </div>
      `;
    })
    .join('');
}

function getDisplayedCatalog() {
  const base = searchResults !== null ? searchResults : ((snap.catalog && snap.catalog[activeCategory]) || []);
  const q = ($('#input-model-search')?.value || '').trim().toLowerCase();
  if (searchResults !== null || !q) return base;
  return base.filter(
    (item) =>
      item.name.toLowerCase().includes(q) ||
      (item.repo && item.repo.toLowerCase().includes(q)) ||
      (item.author && item.author.toLowerCase().includes(q)) ||
      item.id.toLowerCase().includes(q)
  );
}

function renderCatalog() {
  const list = $('#catalog-list');
  const prevScroll = list.scrollTop;
  list.innerHTML = '';

  if (isSearching) {
    list.innerHTML = `<div class="catalog-empty muted-text">正在从镜像源搜索…</div>`;
    return;
  }

  const items = getDisplayedCatalog();
  if (!items.length) {
    list.innerHTML = `<div class="catalog-empty muted-text">暂无匹配结果</div>`;
    return;
  }

  const qNow = ($('#input-model-search')?.value || '').trim();
  const frag = document.createDocumentFragment();
  items.forEach((item, idx) => {
    const installed = snap.models.some((m) => m.id === item.id);
    const dlTask = snap.downloads && snap.downloads[item.id];
    const isDownloading = dlTask && dlTask.status === 'downloading';
    const isPaused = dlTask && dlTask.status === 'paused';
    const isError = dlTask && dlTask.status === 'error';
    const metric = item.estTps ? `~${item.estTps} tok/s` : item.estMetric || '';
    const sizeStr = item.sizeGb ? `${item.sizeGb} GB · ` : '';

    const row = document.createElement('div');
    row.className = 'catalog-item';
    const authorTag = item.author ? `<span class="catalog-author mono">${escapeHtml(item.author)}</span>` : '';
    const qLabel = activeCategory === 'llm' && item.repo ? inferQuantLabel(item) : '';
    const isQuantOpen = openQuantIdx === idx;
    const quantBtn = qLabel
      ? `<button class="catalog-quant-btn${isQuantOpen ? ' open' : ''}" data-quant-toggle="${idx}" title="切换量化版本">${escapeHtml(qLabel)} ▾</button>`
      : '';

    let quantDrawerHtml = '';
    if (isQuantOpen) {
      if (loadingQuantIdx === idx) {
        quantDrawerHtml = `<div class="quant-picker-row"><span class="muted-text">正在获取量化列表…</span></div>`;
      } else if (item.quants && item.quants.length) {
        quantDrawerHtml = `<div class="quant-picker-row">${item.quants
          .map(
            (q, qIdx) =>
              `<button class="quant-opt${q.file === item.file ? ' active' : ''}" data-pick-item="${idx}" data-pick-quant="${qIdx}">${escapeHtml(q.quant)} · ${q.sizeGb}G</button>`
          )
          .join('')}</div>`;
      } else {
        quantDrawerHtml = `<div class="quant-picker-row"><span class="muted-text">仅检测到当前单一量化版本</span></div>`;
      }
    }

    const canDirectDownload = activeCategory === 'llm' || Boolean(item.ready);
    const safeRepo = item.repo && /^[a-zA-Z0-9._-]+\/[a-zA-Z0-9._-]+$/.test(item.repo) ? item.repo : '';

    let actionCtrl = '';
    if (isDownloading) {
      actionCtrl = `<span class="badge mono">下载中</span>`;
    } else if (isPaused) {
      actionCtrl = `<span class="badge mono">已暂停</span>`;
    } else if (installed) {
      actionCtrl = `<span class="badge">已下载</span>`;
    } else if (canDirectDownload) {
      actionCtrl = `<button class="btn-primary btn-xs" data-download-idx="${idx}" title="${isError ? escapeHtml(dlTask.error) : ''}">${isError ? '重试' : '下载'}</button>`;
    } else if (safeRepo) {
      actionCtrl = `<div class="catalog-manual-wrap"><span class="catalog-manual-tag" title="该仓库未预配一键组合包，请点详情下载后放入本地模型目录">需自配包导入</span><a class="btn-ghost btn-xs link-btn" href="https://hf-mirror.com/${safeRepo}" target="_blank" rel="noopener">详情</a></div>`;
    } else {
      actionCtrl = `<span class="catalog-manual-tag">需自配包导入</span>`;
    }

    row.innerHTML = `
      <div class="catalog-item-main">
        <div class="catalog-info">
          <div class="catalog-name-row">
            <div class="catalog-name">${escapeHtml(item.name)}</div>
            ${authorTag}
            ${quantBtn}
          </div>
          <div class="catalog-meta mono">${escapeHtml(sizeStr)}约 ${item.vramGb} GB 显存${metric ? ' · ' + escapeHtml(metric) : ''}</div>
        </div>
        ${actionCtrl}
      </div>
      ${quantDrawerHtml}
    `;
    frag.appendChild(row);
  });

  // Footer: infinite scroll loader / trigger / end marker
  const canLoadMore = searchHasMore && (searchResults !== null || !qNow);
  if (isLoadingMore) {
    const foot = document.createElement('div');
    foot.className = 'catalog-footer muted-text';
    foot.textContent = '正在加载更多…';
    frag.appendChild(foot);
  } else if (canLoadMore) {
    const moreBtn = document.createElement('button');
    moreBtn.className = 'catalog-load-more';
    moreBtn.id = 'btn-load-more';
    moreBtn.textContent = '加载更多';
    frag.appendChild(moreBtn);
  } else if (searchResults !== null) {
    const endFoot = document.createElement('div');
    endFoot.className = 'catalog-footer muted-text';
    endFoot.textContent = '已加载全部';
    frag.appendChild(endFoot);
  }

  list.appendChild(frag);
  list.scrollTop = prevScroll;
}

/* ---------------- Full-Page Studio Workspace (Chat / Image / Video / Voice) ---------------- */

function escapeHtml(s) {
  return String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function fmtBytes(n) {
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${n} B`;
}

function getEffectiveImageModel() {
  if (!snap) return null;
  return getRunningModels('image')[0] || snap.models.find((m) => m.category === 'image') || null;
}

function getEffectiveVideoModel() {
  if (!snap) return null;
  return getRunningModels('video')[0] || snap.models.find((m) => m.category === 'video') || null;
}

function getEffectiveTtsModel() {
  if (!snap) return null;
  const runTts = getRunningModels('audio').find((m) => m.subkind !== 'asr');
  return runTts || snap.models.find((m) => m.category === 'audio' && m.subkind !== 'asr') || null;
}

function getEffectiveAsrModel() {
  if (!snap) return null;
  const runAsr = getRunningModels('audio').find((m) => m.subkind === 'asr');
  return runAsr || snap.models.find((m) => m.category === 'audio' && m.subkind === 'asr') || null;
}

function getVoiceOptionsForModel(model, group) {
  if (!model || model.voiceProfile === 'single' || (model.speakerCount || 1) <= 1) {
    return { mode: 'single', options: [{ sid: 0, label: '默认音色' }] };
  }
  if (model.voiceProfile === 'kokoro_v1_1') {
    if (group === 'en') {
      return {
        mode: 'kokoro',
        options: [
          { sid: 0, label: '美式女声 · Maple' },
          { sid: 1, label: '美式女声 · Sol' },
          { sid: 2, label: '英式女声 · Vale' }
        ]
      };
    }
    if (group === 'zh_m') {
      const opts = [];
      for (let i = 0; i < 45; i++) {
        opts.push({ sid: 58 + i, label: `中文男声 #${String(i + 1).padStart(2, '0')}` });
      }
      return { mode: 'kokoro', options: opts };
    }
    const opts = [];
    for (let i = 0; i < 55; i++) {
      opts.push({ sid: 3 + i, label: `中文女声 #${String(i + 1).padStart(2, '0')}` });
    }
    return { mode: 'kokoro', options: opts };
  }
  const count = Math.max(1, Number(model.speakerCount || 1));
  const opts = [];
  for (let i = 0; i < count; i++) {
    opts.push({ sid: i, label: `声线 #${i + 1}` });
  }
  return { mode: 'multi', options: opts };
}

function getCurrentVoiceLabel() {
  const tts = getEffectiveTtsModel();
  const info = getVoiceOptionsForModel(tts, voiceGroup);
  const hit = info.options.find((o) => o.sid === chatAudSid);
  return hit ? hit.label : `音色 #${chatAudSid}`;
}

function renderVoiceControls() {
  const tts = getEffectiveTtsModel();
  const asr = getEffectiveAsrModel();
  const info = getVoiceOptionsForModel(tts, voiceGroup);

  $$('#voice-submode-seg .seg-btn').forEach((b) => {
    b.classList.toggle('active', b.dataset.voiceMode === voiceSubMode);
  });
  $('#voice-tts-pane')?.classList.toggle('hidden', voiceSubMode !== 'tts');
  $('#voice-asr-pane')?.classList.toggle('hidden', voiceSubMode !== 'asr');

  // Ensure selected sid belongs to current option pool
  if (!info.options.some((o) => o.sid === chatAudSid)) {
    chatAudSid = info.options[0]?.sid ?? 0;
  }

  const grpSeg = $('#voice-group-seg');
  const sel = $('#select-voice-id');
  const prevBtn = $('#btn-voice-prev');
  const nextBtn = $('#btn-voice-next');
  const randBtn = $('#btn-voice-random');
  const singleBadge = $('#voice-single-badge');

  if (grpSeg) {
    grpSeg.classList.toggle('hidden', info.mode !== 'kokoro');
    $$('#voice-group-seg .seg-btn').forEach((b) => {
      b.classList.toggle('active', b.dataset.vgroup === voiceGroup);
    });
  }
  if (sel) {
    sel.classList.toggle('hidden', info.mode === 'single');
    const key = `${tts?.id || 'none'}:${info.mode}:${voiceGroup}:${info.options.length}`;
    if (sel.dataset.optsKey !== key) {
      sel.dataset.optsKey = key;
      sel.innerHTML = info.options
        .map((o) => `<option value="${o.sid}">${escapeHtml(o.label)}</option>`)
        .join('');
    }
    sel.value = String(chatAudSid);
  }
  prevBtn?.classList.toggle('hidden', info.mode === 'single');
  nextBtn?.classList.toggle('hidden', info.mode === 'single');
  randBtn?.classList.toggle('hidden', info.mode === 'single');
  singleBadge?.classList.toggle('hidden', info.mode !== 'single');

  const spdVal = $('#voice-speed-val');
  if (spdVal) spdVal.textContent = `${voiceSpeed.toFixed(2).replace(/0$/, '')}x`;
  const spdInp = $('#input-voice-speed');
  if (spdInp && document.activeElement !== spdInp) spdInp.value = String(voiceSpeed);

  const ttsText = $('#voice-tts-input')?.value || '';
  const cnt = $('#voice-char-count');
  if (cnt) cnt.textContent = `${ttsText.trim().length} 字`;

  const genBtn = $('#btn-voice-generate');
  if (genBtn) {
    genBtn.textContent = chatStreaming ? '合成中…' : '生成语音';
    genBtn.disabled = chatStreaming || !tts;
  }

  const recBtn = $('#btn-voice-record');
  const upBtn = $('#btn-audio-upload');
  const dropzone = $('#voice-dropzone');
  const dropHint = $('#voice-drop-hint');
  if (dropzone) dropzone.classList.toggle('recording', isRecording);
  if (recBtn) {
    recBtn.textContent = isRecording
      ? `停止并识别 (${String(Math.floor(recSeconds / 60)).padStart(2, '0')}:${String(recSeconds % 60).padStart(2, '0')})`
      : '开始录音';
    recBtn.disabled = (!isRecording && chatStreaming) || !asr;
  }
  if (upBtn) upBtn.disabled = chatStreaming || isRecording || !asr;
  if (dropHint) {
    dropHint.textContent = isRecording
      ? '正在录音…'
      : asr
      ? '拖拽音频文件或点击录音'
      : '未下载语音识别模型';
  }
  scheduleSegSync();
}

function renderVoiceResults() {
  const ttsBox = $('#voice-tts-results');
  if (ttsBox) {
    const tts = getEffectiveTtsModel();
    if (!voiceTtsEntries.length) {
      ttsBox.innerHTML = tts ? '' : '<div class="chat-empty">未下载语音合成模型</div>';
    } else {
      ttsBox.innerHTML = voiceTtsEntries
        .map((e) => {
          if (e.loading) {
            return `<div class="card voice-card-item"><div class="voice-card-text muted-text">正在合成：${escapeHtml(e.text.slice(0, 60))}…</div></div>`;
          }
          if (e.error) {
            return `<div class="card voice-card-item"><div class="voice-card-text">${escapeHtml(e.error)}</div></div>`;
          }
          const meta = `${e.modelName || ''} · ${e.voiceLabel || ''} · ${e.speed}x · ${e.elapsedSec || 0}s`;
          return `
            <div class="card voice-card-item">
              <div class="voice-card-top">
                <div class="voice-card-text">${escapeHtml(e.text)}</div>
              </div>
              <audio class="voice-audio-player" controls ${e.autoplay ? 'autoplay' : ''} src="${e.url}"></audio>
              <div class="chat-img-meta mono">
                <span>${escapeHtml(meta)}</span>
                ${e.url ? `<a class="link-btn accent-text" href="${e.url}" download="${e.filename || 'speech.wav'}">下载 WAV</a>` : ''}
              </div>
            </div>
          `;
        })
        .join('');
    }
  }

  const asrBox = $('#voice-asr-results');
  if (asrBox) {
    if (!voiceAsrEntries.length) {
      asrBox.innerHTML = '';
    } else {
      asrBox.innerHTML = voiceAsrEntries
        .map((e, idx) => {
          if (e.loading) {
            return `<div class="card voice-card-item"><div class="voice-card-text muted-text">正在识别 ${escapeHtml(e.sourceName)}…</div></div>`;
          }
          if (e.error) {
            return `<div class="card voice-card-item"><div class="voice-card-text">${escapeHtml(e.error)}</div></div>`;
          }
          const meta = `${e.sourceName} · ${e.modelName || ''} · ${e.elapsedSec || 0}s`;
          return `
            <div class="card voice-card-item">
              <div class="voice-card-text">${escapeHtml(e.text || '（未识别到文字）')}</div>
              <div class="chat-img-meta mono">
                <span>${escapeHtml(meta)}</span>
                <button class="text-action-btn" data-copy-asr="${idx}">复制文本</button>
              </div>
            </div>
          `;
        })
        .join('');
    }
  }
}

function renderComposerAttachments() {
  const bar = $('#composer-attachments');
  const strengthWrap = $('#composer-strength-wrap');
  const attachBtnLabel = $('#composer-attach-label');
  const fileInp = $('#input-composer-file');
  if (!bar) return;

  if (chatMode === 'text') {
    if (attachBtnLabel) attachBtnLabel.textContent = '附件';
    if (fileInp) {
      fileInp.accept = '.txt,.md,.py,.js,.ts,.tsx,.jsx,.json,.csv,.yaml,.yml,.toml,.html,.css,.sql,.xml,.sh,.ps1,.log,.c,.cpp,.h,.go,.rs,.java,image/*';
      fileInp.multiple = true;
    }
    strengthWrap?.classList.add('hidden');
    if (!chatAttachments.length) {
      bar.classList.add('hidden');
      bar.innerHTML = '';
      return;
    }
    bar.classList.remove('hidden');
    bar.innerHTML = chatAttachments
      .map(
        (f, i) => `
          <span class="attach-chip" title="${escapeHtml(f.name)}">
            <span class="attach-chip-name">${escapeHtml(f.name)}</span>
            <span class="muted-text mono">${fmtBytes(f.size)}</span>
            <button class="attach-remove-btn" data-remove-att="${i}" aria-label="移除">×</button>
          </span>
        `
      )
      .join('');
    return;
  }

  if (chatMode === 'image') {
    const imgModel = getEffectiveImageModel();
    const isRefMode = imgModel?.refMode === 'ref';
    if (attachBtnLabel) attachBtnLabel.textContent = '参考图';
    if (fileInp) {
      fileInp.accept = 'image/*';
      fileInp.multiple = false;
    }
    if (!imageRefDataUrl) {
      bar.classList.add('hidden');
      bar.innerHTML = '';
      strengthWrap?.classList.add('hidden');
      return;
    }
    bar.classList.remove('hidden');
    strengthWrap?.classList.toggle('hidden', isRefMode);
    $('#img-strength-val').textContent = imageRefStrength.toFixed(2);
    bar.innerHTML = `
      <div class="attach-thumb-chip">
        <img src="${imageRefDataUrl}" alt="" />
        <span class="attach-chip-name">${escapeHtml(imageRefName || '参考图')}</span>
        <button class="attach-remove-btn" data-clear-img-ref="1" aria-label="移除参考图">×</button>
      </div>
    `;
    return;
  }

  if (chatMode === 'video') {
    if (attachBtnLabel) attachBtnLabel.textContent = '首帧图';
    if (fileInp) {
      fileInp.accept = 'image/*';
      fileInp.multiple = false;
    }
    strengthWrap?.classList.add('hidden');
    if (!videoInitDataUrl) {
      bar.classList.add('hidden');
      bar.innerHTML = '';
      return;
    }
    bar.classList.remove('hidden');
    bar.innerHTML = `
      <div class="attach-thumb-chip">
        <img src="${videoInitDataUrl}" alt="" />
        <span class="attach-chip-name">${escapeHtml(videoInitName || '首帧图')}</span>
        <button class="attach-remove-btn" data-clear-vid-ref="1" aria-label="移除首帧图">×</button>
      </div>
    `;
    return;
  }

  bar.classList.add('hidden');
  strengthWrap?.classList.add('hidden');
}

function getStudioCategory() {
  return chatMode === 'text' ? 'llm' : chatMode;
}

function renderStudioModelPopover() {
  const btn = $('#btn-studio-model');
  const pop = $('#studio-model-popover');
  const list = $('#studio-model-list');
  if (!btn || !pop || !list) return;

  btn.classList.toggle('open', studioModelMenuOpen);
  btn.setAttribute('aria-expanded', String(studioModelMenuOpen));
  pop.classList.toggle('hidden', !studioModelMenuOpen);
  if (!studioModelMenuOpen || !snap) return;

  const curCat = getStudioCategory();
  const items = (snap.models || []).filter((m) => m.category === curCat);
  if (!items.length) {
    list.innerHTML = `
      <div class="studio-model-empty">
        <span>暂无${CATEGORY_LABEL[curCat]}模型</span>
        <button class="btn-primary btn-xs" data-studio-add-cat="${curCat}">添加</button>
      </div>
    `;
    requestAnimationFrame(() => positionFloating(btn, pop, { offset: 6, padding: 12, align: 'end' }));
    return;
  }

  list.innerHTML = items
    .map((m) => {
      const isRunning = snap.runningModelIds.includes(m.id) && !busyModelId;
      const isLoading = busyModelId === m.id;
      const dotCls = isLoading ? 'loading' : isRunning ? 'running' : '';
      const effectiveCtx =
        m.category === 'llm' ? (isRunning ? snap.activeConfig.ctxSize : m.ctxSize || m.defaultCtx) : null;
      const vram = estimateModelVram(m, effectiveCtx);
      const sub = m.subkind ? `${m.subkind.toUpperCase()} · ` : '';
      return `
        <div class="studio-model-row">
          <div class="studio-model-row-info">
            <div class="studio-model-row-title">
              <span class="pulse-dot sq-dot ${dotCls}"></span>
              <span title="${escapeHtml(m.name)}">${escapeHtml(m.name)}</span>
            </div>
            <div class="studio-model-row-meta mono">${sub}${vram.toFixed(1)} GB</div>
          </div>
          ${
            isRunning
              ? `<button class="btn-subtle btn-xs" data-studio-model-act="stop" data-id="${m.id}">停用</button>`
              : `<button class="btn-primary btn-xs" data-studio-model-act="start" data-id="${m.id}" ${busyModelId ? 'disabled' : ''}>${isLoading ? '启动中…' : '启用'}</button>`
          }
        </div>
      `;
    })
    .join('');
  requestAnimationFrame(() => positionFloating(btn, pop, { offset: 6, padding: 12, align: 'end' }));
}

function renderChatHeader() {
  const activeLlm = snap ? getRunningModels('llm')[0] : null;
  const activeImg = snap ? getRunningModels('image')[0] : null;
  const activeVid = snap ? getRunningModels('video')[0] : null;
  const activeAuds = snap ? getRunningModels('audio') : [];
  const installedImgs = snap ? snap.models.filter((m) => m.category === 'image') : [];
  const installedVids = snap ? snap.models.filter((m) => m.category === 'video') : [];

  const dot = $('#chat-status-dot');
  const nameEl = $('#chat-model-name');
  const tpsEl = $('#chat-tps-chip');

  $$('#chat-mode-seg .seg-btn').forEach((b) => {
    b.classList.toggle('active', b.dataset.chatMode === chatMode);
  });
  $$('#chat-size-seg .seg-btn').forEach((b) => {
    b.classList.toggle('active', b.dataset.imgSize === chatImgSize);
  });
  $$('#chat-vid-seg .seg-btn').forEach((b) => {
    b.classList.toggle('active', Number(b.dataset.vidFrames) === chatVidFrames);
  });

  $('#studio-thread-pane')?.classList.toggle('hidden', chatMode === 'audio');
  $('#studio-audio-pane')?.classList.toggle('hidden', chatMode !== 'audio');
  $('#chat-size-seg')?.classList.toggle('hidden', chatMode !== 'image');
  $('#chat-vid-seg')?.classList.toggle('hidden', chatMode !== 'video');
  $('#studio-params-bar')?.classList.toggle('hidden', chatMode !== 'image' && chatMode !== 'video');

  const inp = $('#chat-input');
  if (inp) {
    inp.placeholder =
      chatMode === 'image' || chatMode === 'video' ? '输入画面描述…' : '输入消息…';
  }

  if (dot && nameEl) {
    dot.className = 'pulse-dot sq-dot';
    if (busyModelId) {
      dot.classList.add('loading');
      nameEl.textContent = '加载中…';
    } else if (chatMode === 'image') {
      if (activeImg) {
        dot.classList.add('running');
        nameEl.textContent = activeImg.name;
      } else {
        nameEl.textContent = installedImgs.length ? '选择图像模型' : '未下载模型';
      }
      tpsEl?.classList.add('hidden');
    } else if (chatMode === 'video') {
      if (activeVid) {
        dot.classList.add('running');
        nameEl.textContent = activeVid.name;
      } else {
        nameEl.textContent = installedVids.length ? '选择视频模型' : '未下载模型';
      }
      tpsEl?.classList.add('hidden');
    } else if (chatMode === 'audio') {
      const targetAud = voiceSubMode === 'asr' ? getEffectiveAsrModel() : getEffectiveTtsModel();
      if (activeAuds.length) {
        dot.classList.add('running');
        nameEl.textContent = activeAuds.map((a) => a.name).join(' + ');
      } else {
        nameEl.textContent = targetAud ? '选择语音模型' : '未下载模型';
      }
      tpsEl?.classList.add('hidden');
    } else {
      if (activeLlm) {
        dot.classList.add('running');
        nameEl.textContent = activeLlm.name;
      } else {
        const hasLlm = snap && snap.models.some((m) => m.category === 'llm');
        nameEl.textContent = hasLlm ? '选择语言模型' : '未下载模型';
      }
      if (tpsEl) {
        if (chatLastTps && chatLastTps > 0) {
          renderNumberFlow(tpsEl, `${chatLastTps.toFixed(1)} tok/s`);
          tpsEl.classList.remove('hidden');
        } else {
          tpsEl.classList.add('hidden');
        }
      }
    }
  }

  const sendBtn = $('#btn-chat-send');
  if (sendBtn) {
    if (chatMode === 'image') {
      sendBtn.textContent = chatStreaming ? '生成中…' : '生成';
      sendBtn.disabled = chatStreaming || !installedImgs.length;
    } else if (chatMode === 'video') {
      sendBtn.textContent = chatStreaming ? '生成中…' : '生成';
      sendBtn.disabled = chatStreaming || !installedVids.length;
    } else {
      sendBtn.textContent = chatStreaming ? '停止' : '发送';
      sendBtn.disabled = !chatStreaming && !activeLlm;
    }
  }

  renderComposerAttachments();
  renderStudioModelPopover();
  if (chatMode === 'audio') {
    renderVoiceControls();
  }
  scheduleSegSync();
}

function renderChatMessages() {
  if (chatMode === 'audio') {
    renderVoiceControls();
    renderVoiceResults();
    return;
  }

  const box = $('#chat-messages');
  if (!box) return;

  if (chatMode === 'image') {
    const installedImgs = snap ? snap.models.filter((m) => m.category === 'image') : [];
    if (!chatImageEntries.length) {
      box.innerHTML = installedImgs.length ? '' : '<div class="chat-empty">未下载图像模型</div>';
      return;
    }
    box.innerHTML = chatImageEntries
      .map((entry, idx) => {
        const refThumb = entry.refPreview
          ? `<img class="msg-ref-thumb" src="${entry.refPreview}" alt="参考图" />`
          : '';
        const userHtml = `<div class="chat-msg user">${refThumb}<div class="chat-bubble">${escapeHtml(entry.prompt)}</div></div>`;
        if (entry.loading) {
          return `${userHtml}<div class="chat-msg assistant"><div class="chat-bubble muted-text">正在生成图像…</div></div>`;
        }
        if (entry.error) {
          return `${userHtml}<div class="chat-msg assistant"><div class="chat-bubble">${escapeHtml(entry.error)}</div></div>`;
        }
        const imgSrc = entry.url || (entry.b64 ? `data:image/png;base64,${entry.b64}` : '');
        const meta = `${entry.modelName || ''} · ${entry.size || ''} · ${entry.elapsedSec || 0}s`;
        return `
          ${userHtml}
          <div class="chat-msg assistant">
            <div class="chat-bubble">
              <img class="chat-gen-img" src="${imgSrc}" alt="" />
              <div class="chat-img-meta mono">
                <span>${escapeHtml(meta)}</span>
                <div class="chat-img-meta-actions">
                  <button class="text-action-btn" data-use-as-ref="${idx}">设为参考图</button>
                  ${entry.url ? `<a class="link-btn accent-text" href="${entry.url}" download="${entry.filename || 'image.png'}">保存</a>` : ''}
                </div>
              </div>
            </div>
          </div>
        `;
      })
      .join('');
    box.scrollTop = box.scrollHeight;
    return;
  }

  if (chatMode === 'video') {
    const installedVids = snap ? snap.models.filter((m) => m.category === 'video') : [];
    if (!chatVideoEntries.length) {
      box.innerHTML = installedVids.length ? '' : '<div class="chat-empty">未下载视频模型</div>';
      return;
    }
    box.innerHTML = chatVideoEntries
      .map((entry) => {
        const refThumb = entry.refPreview
          ? `<img class="msg-ref-thumb" src="${entry.refPreview}" alt="首帧图" />`
          : '';
        const userHtml = `<div class="chat-msg user">${refThumb}<div class="chat-bubble">${escapeHtml(entry.prompt)}</div></div>`;
        if (entry.loading) {
          return `${userHtml}<div class="chat-msg assistant"><div class="chat-bubble muted-text">正在渲染视频（约需数十秒）…</div></div>`;
        }
        if (entry.error) {
          return `${userHtml}<div class="chat-msg assistant"><div class="chat-bubble">${escapeHtml(entry.error)}</div></div>`;
        }
        const isWebp = (entry.mimeType || '').includes('webp') || (entry.filename || '').endsWith('.webp');
        const mediaEl = isWebp
          ? `<img class="chat-gen-img" src="${entry.url}" alt="" />`
          : `<video class="chat-gen-video" src="${entry.url}" controls autoplay loop muted playsinline></video>`;
        const meta = `${entry.modelName || ''} · ${entry.frames || 17}帧 · ${entry.elapsedSec || 0}s`;
        return `
          ${userHtml}
          <div class="chat-msg assistant">
            <div class="chat-bubble">
              ${mediaEl}
              <div class="chat-img-meta mono">
                <span>${escapeHtml(meta)}</span>
                ${entry.url ? `<a class="link-btn accent-text" href="${entry.url}" download="${entry.filename || 'video.webm'}">保存</a>` : ''}
              </div>
            </div>
          </div>
        `;
      })
      .join('');
    box.scrollTop = box.scrollHeight;
    return;
  }

  const activeLlm = snap ? getRunningModels('llm')[0] : null;
  if (!chatMessages.length) {
    box.innerHTML = activeLlm ? '' : '<div class="chat-empty">未启用语言模型</div>';
    return;
  }

  box.innerHTML = chatMessages
    .map((m) => {
      if (m.role === 'user') {
        const attHtml =
          m.attachments && m.attachments.length
            ? `<div class="msg-attach-row">${m.attachments
                .map((a) => `<span class="msg-attach-chip mono">${escapeHtml(a.name)}</span>`)
                .join('')}</div>`
            : '';
        return `<div class="chat-msg user">${attHtml}<div class="chat-bubble">${escapeHtml(m.displayContent ?? m.content)}</div></div>`;
      }
      const thinkHtml = m.reasoning
        ? `<details class="chat-think"${m.streaming && !m.content ? ' open' : ''}><summary>思考过程</summary><div class="chat-think-body">${escapeHtml(m.reasoning)}</div></details>`
        : '';
      const body = m.content ? escapeHtml(m.content) : m.streaming ? '…' : '';
      return `<div class="chat-msg assistant">${thinkHtml}${body ? `<div class="chat-bubble">${body}</div>` : ''}</div>`;
    })
    .join('');
  box.scrollTop = box.scrollHeight;
}

function renderStudioView() {
  renderChatHeader();
  renderChatMessages();
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('读取图片失败'));
    reader.readAsDataURL(file);
  });
}

function readFileAsText(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('读取文件失败'));
    reader.readAsText(file);
  });
}

async function handleComposerFiles(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;

  if (chatMode === 'image') {
    const imgFile = files.find((f) => f.type.startsWith('image/'));
    if (!imgFile) {
      showToast('请选择图片文件作为参考图');
      return;
    }
    try {
      imageRefDataUrl = await readFileAsDataUrl(imgFile);
      imageRefName = imgFile.name || '参考图.png';
      renderComposerAttachments();
      showToast(`已载入参考图 · ${imageRefName}`);
    } catch (err) {
      showToast(err.message);
    }
    return;
  }

  if (chatMode === 'video') {
    const imgFile = files.find((f) => f.type.startsWith('image/'));
    if (!imgFile) {
      showToast('请选择图片文件作为视频首帧');
      return;
    }
    try {
      videoInitDataUrl = await readFileAsDataUrl(imgFile);
      videoInitName = imgFile.name || '首帧图.png';
      renderComposerAttachments();
      showToast(`已载入首帧图 · ${videoInitName}`);
    } catch (err) {
      showToast(err.message);
    }
    return;
  }

  // Text chat mode: attach text/code files; if user drops an image, offer smooth guidance
  for (const f of files) {
    if (f.type.startsWith('image/')) {
      try {
        imageRefDataUrl = await readFileAsDataUrl(f);
        imageRefName = f.name || '参考图.png';
        chatMode = 'image';
        renderStudioView();
        showToast('纯文本模型暂不直接读图，已自动切到「生图」并设为参考图');
      } catch {
        showToast('纯文本语言模型暂不支持直接读图（生图/视频页支持参考图）');
      }
      return;
    }
    if (chatAttachments.length >= 5) {
      showToast('单条消息最多附加 5 个文件');
      break;
    }
    if (f.size > 300 * 1024) {
      showToast(`${f.name} 超过 300 KB，已跳过`);
      continue;
    }
    try {
      const content = await readFileAsText(f);
      chatAttachments.push({ name: f.name, size: f.size, content });
    } catch {
      showToast(`无法读取文本文件 ${f.name}`);
    }
  }
  renderComposerAttachments();
}

async function runVoiceTts() {
  if (chatStreaming) return;
  const inp = $('#voice-tts-input');
  const text = (inp?.value || '').trim();
  if (!text) {
    showToast('请输入需要合成的文本');
    return;
  }
  const voiceLabel = getCurrentVoiceLabel();
  // Disable autoplay on older entries so only the newly created one plays
  voiceTtsEntries.forEach((e) => {
    e.autoplay = false;
  });
  const entry = {
    text,
    voiceLabel,
    speed: voiceSpeed,
    loading: true,
    autoplay: true
  };
  voiceTtsEntries.unshift(entry);
  chatStreaming = true;
  renderChatHeader();
  renderVoiceResults();
  try {
    const res = await api.synthesizeSpeech({ text, sid: chatAudSid, speed: voiceSpeed });
    entry.loading = false;
    entry.url = res.url || '';
    entry.filename = res.filename || 'speech.wav';
    entry.elapsedSec = res.elapsedSec;
    entry.modelName = res.modelName;
    if (res.snapshot) {
      snap = res.snapshot;
      renderAll();
    }
  } catch (err) {
    entry.loading = false;
    entry.error = `语音合成失败：${err.message}`;
  } finally {
    chatStreaming = false;
    renderChatHeader();
    renderVoiceResults();
  }
}

async function runVoiceAsrFile(file, labelOverride = null) {
  if (!file || chatStreaming) return;
  const entry = {
    sourceName: labelOverride || file.name || '录音.wav',
    loading: true
  };
  voiceAsrEntries.unshift(entry);
  chatStreaming = true;
  renderChatHeader();
  renderVoiceResults();
  try {
    const res = await api.transcribeAudio(file);
    entry.loading = false;
    entry.text = res.text || '';
    entry.elapsedSec = res.elapsedSec;
    entry.modelName = res.modelName;
    if (res.snapshot) {
      snap = res.snapshot;
      renderAll();
    }
  } catch (err) {
    entry.loading = false;
    entry.error = `语音识别失败：${err.message}`;
  } finally {
    chatStreaming = false;
    renderChatHeader();
    renderVoiceResults();
  }
}

function encodeMonoWav16k(chunks, inputSampleRate) {
  let totalLen = 0;
  chunks.forEach((c) => {
    totalLen += c.length;
  });
  const merged = new Float32Array(totalLen);
  let off = 0;
  chunks.forEach((c) => {
    merged.set(c, off);
    off += c.length;
  });
  const targetRate = 16000;
  const ratio = inputSampleRate / targetRate;
  const outLen = Math.max(1, Math.round(merged.length / ratio));
  const pcm = new Int16Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const srcIdx = Math.min(merged.length - 1, Math.round(i * ratio));
    const s = Math.max(-1, Math.min(1, merged[srcIdx]));
    pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  const buf = new ArrayBuffer(44 + pcm.length * 2);
  const view = new DataView(buf);
  const writeStr = (pos, str) => {
    for (let i = 0; i < str.length; i++) view.setUint8(pos + i, str.charCodeAt(i));
  };
  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + pcm.length * 2, true);
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, targetRate, true);
  view.setUint32(28, targetRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, 'data');
  view.setUint32(40, pcm.length * 2, true);
  for (let i = 0; i < pcm.length; i++) {
    view.setInt16(44 + i * 2, pcm[i], true);
  }
  return new Blob([buf], { type: 'audio/wav' });
}

async function toggleMicRecording() {
  if (isRecording) {
    isRecording = false;
    clearInterval(recTimer);
    recTimer = null;
    try {
      recProcessor?.disconnect();
      recStream?.getTracks().forEach((t) => t.stop());
      await recAudioCtx?.close();
    } catch {
      // ignore cleanup errors
    }
    const samples = recSamples;
    const sr = recSampleRate;
    recSamples = [];
    recStream = null;
    recAudioCtx = null;
    recProcessor = null;
    renderVoiceControls();
    if (!samples.length) {
      showToast('未录到有效声音');
      return;
    }
    const wavBlob = encodeMonoWav16k(samples, sr);
    const wavFile = new File([wavBlob], 'mic_recording.wav', { type: 'audio/wav' });
    await runVoiceAsrFile(wavFile, `麦克风录音 (${recSeconds}s)`);
    return;
  }

  try {
    recStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    recAudioCtx = new AudioCtx();
    recSampleRate = recAudioCtx.sampleRate || 48000;
    const source = recAudioCtx.createMediaStreamSource(recStream);
    recProcessor = recAudioCtx.createScriptProcessor(4096, 1, 1);
    recSamples = [];
    recProcessor.onaudioprocess = (ev) => {
      if (!isRecording) return;
      recSamples.push(new Float32Array(ev.inputBuffer.getChannelData(0)));
    };
    source.connect(recProcessor);
    recProcessor.connect(recAudioCtx.destination);
    isRecording = true;
    recSeconds = 0;
    renderVoiceControls();
    recTimer = setInterval(() => {
      recSeconds++;
      renderVoiceControls();
    }, 1000);
  } catch (err) {
    showToast(`无法打开麦克风：${err.message}`);
  }
}

async function sendQuickChat() {
  if (chatMode === 'image') {
    if (chatStreaming) return;
    const inp = $('#chat-input');
    const prompt = (inp.value || '').trim();
    if (!prompt) return;
    inp.value = '';
    inp.style.height = '';
    const refData = imageRefDataUrl;
    const imgModel = getEffectiveImageModel();
    const isRefMode = imgModel?.refMode === 'ref';
    const entry = { prompt, size: chatImgSize, refPreview: refData, loading: true };
    chatImageEntries.push(entry);
    chatStreaming = true;
    renderChatHeader();
    renderChatMessages();
    try {
      const res = await api.generateImage({
        prompt,
        size: chatImgSize,
        init_image: !isRefMode && refData ? refData : null,
        ref_images: isRefMode && refData ? [refData] : null,
        strength: !isRefMode && refData ? imageRefStrength : null
      });
      const first = (res.data && res.data[0]) || {};
      entry.loading = false;
      entry.url = first.url || '';
      entry.filename = first.filename || 'image.png';
      entry.b64 = first.b64_json || '';
      entry.elapsedSec = res.elapsedSec;
      entry.modelName = res.modelName;
      if (res.snapshot) {
        snap = res.snapshot;
        renderAll();
      }
      if (res.swapped && res.swapped.length) {
        showToast(`智能模态已自动腾换显存（暂下线 ${res.swapped.join('、')}）`);
      }
    } catch (err) {
      entry.loading = false;
      entry.error = `生图失败：${err.message}`;
    } finally {
      chatStreaming = false;
      renderChatHeader();
      renderChatMessages();
    }
    return;
  }

  if (chatMode === 'video') {
    if (chatStreaming) return;
    const inp = $('#chat-input');
    const prompt = (inp.value || '').trim();
    if (!prompt) return;
    inp.value = '';
    inp.style.height = '';
    const initImg = videoInitDataUrl;
    const entry = { prompt, frames: chatVidFrames, refPreview: initImg, loading: true };
    chatVideoEntries.push(entry);
    chatStreaming = true;
    renderChatHeader();
    renderChatMessages();
    try {
      const res = await api.generateVideo({
        prompt,
        video_frames: chatVidFrames,
        init_image: initImg || null
      });
      const first = (res.data && res.data[0]) || {};
      entry.loading = false;
      entry.url = first.url || '';
      entry.filename = first.filename || 'video.webm';
      entry.mimeType = first.mimeType || 'video/webm';
      entry.elapsedSec = res.elapsedSec;
      entry.modelName = res.modelName;
      if (res.snapshot) {
        snap = res.snapshot;
        renderAll();
      }
      if (res.swapped && res.swapped.length) {
        showToast(`智能模态已自动腾换显存（暂下线 ${res.swapped.join('、')}）`);
      }
    } catch (err) {
      entry.loading = false;
      entry.error = `视频生成失败：${err.message}`;
    } finally {
      chatStreaming = false;
      renderChatHeader();
      renderChatMessages();
    }
    return;
  }

  if (chatStreaming) {
    if (chatAbort) chatAbort.abort();
    return;
  }
  const activeLlm = getRunningModels('llm')[0];
  if (!activeLlm) {
    showToast('请先在「模型」页启用一个语言模型');
    return;
  }
  const inp = $('#chat-input');
  const text = (inp.value || '').trim();
  if (!text && !chatAttachments.length) return;

  inp.value = '';
  inp.style.height = '';
  const attached = chatAttachments.slice();
  chatAttachments = [];

  let wireContent = text;
  if (attached.length) {
    const fileBlocks = attached
      .map((a) => `<file name="${a.name}">\n${a.content}\n</file>`)
      .join('\n\n');
    wireContent = text ? `${fileBlocks}\n\n${text}` : `${fileBlocks}\n\n请阅读并分析以上文件。`;
  }

  chatMessages.push({
    role: 'user',
    content: wireContent,
    displayContent: text || `已附加 ${attached.length} 个文件`,
    attachments: attached.map((a) => ({ name: a.name, size: a.size }))
  });
  const assistantMsg = { role: 'assistant', content: '', reasoning: '', streaming: true };
  chatMessages.push(assistantMsg);
  chatStreaming = true;
  chatAbort = new AbortController();
  renderChatHeader();
  renderChatMessages();

  const t0 = performance.now();
  let tokEstimate = 0;

  try {
    const apiMessages = chatMessages
      .slice(0, -1)
      .map((m) => ({ role: m.role, content: m.content }));
    const res = await fetch('/api/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ messages: apiMessages }),
      signal: chatAbort.signal
    });
    if (!res.ok) {
      const errText = await res.text();
      throw new Error(errText || `HTTP ${res.status}`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buf = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split('\n');
      buf = lines.pop() || '';
      for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line.startsWith('data: ') || line === 'data: [DONE]') continue;
        try {
          const obj = JSON.parse(line.slice(6));
          const delta = obj.choices?.[0]?.delta || {};
          if (typeof delta.reasoning_content === 'string' && delta.reasoning_content) {
            assistantMsg.reasoning += delta.reasoning_content;
            tokEstimate++;
          }
          if (typeof delta.content === 'string' && delta.content) {
            assistantMsg.content += delta.content;
            tokEstimate++;
          }
          if (obj.timings?.predicted_per_second > 0) {
            chatLastTps = Number(obj.timings.predicted_per_second);
          }
        } catch {
          // ignore partial SSE chunks
        }
      }
      renderChatMessages();
    }
    if (!chatLastTps && tokEstimate > 0) {
      const sec = Math.max(0.1, (performance.now() - t0) / 1000);
      chatLastTps = tokEstimate / sec;
    }
  } catch (err) {
    if (err.name !== 'AbortError') {
      assistantMsg.content = assistantMsg.content || `请求失败：${err.message}`;
    }
  } finally {
    assistantMsg.streaming = false;
    chatStreaming = false;
    chatAbort = null;
    renderChatHeader();
    renderChatMessages();
  }
}

function renderAll() {
  renderTopbar();
  renderModelsView();
  renderStudioView();
  renderKeysView();
  renderStatsView();
  renderSettingsView();
  if (!$('#add-modal').classList.contains('hidden')) {
    if (localImportMode) {
      renderLocalImportList();
    } else {
      renderCatalog();
    }
  }
  scheduleSegSync();
}

async function handleModelAction(action, id) {
  if (action === 'delete') {
    if (!confirmingDeleteModels.has(id)) {
      confirmingDeleteModels.add(id);
      renderModelsView();
      setTimeout(() => {
        if (confirmingDeleteModels.delete(id)) renderModelsView();
      }, 3000);
      return;
    }
    confirmingDeleteModels.delete(id);
    if (busyModelId) return;
    busyModelId = id;
    renderAll();
    try {
      const res = await api.deleteModel(id);
      snap = res.snapshot;
      showToast(res.removedImport ? '已移出列表（已保留本地原文件）' : '模型文件已删除');
    } catch (err) {
      showToast(err.message);
    } finally {
      busyModelId = null;
      renderAll();
    }
    return;
  }

  if (busyModelId) return;
  busyModelId = id;
  renderAll();
  try {
    if (action === 'start') {
      const targetModel = snap.models.find((x) => x.id === id);
      const targetCtx = targetModel ? (targetModel.ctxSize || targetModel.defaultCtx) : null;
      const estVram = targetModel ? estimateModelVram(targetModel, targetCtx) : 0;
      const { swapped, ctxSize, snapshot } = await api.startModel(id);
      snap = snapshot;
      const m = snap.models.find((x) => x.id === id);
      const ctxTag = ctxSize ? ` · ${fmtCtxK(ctxSize)}` : '';
      if (swapped.length) {
        showToast(`${m.name} 已启动${ctxTag}（已卸载 ${swapped.join('、')}）`);
      } else if (estVram > snap.hardware.vramTotalGb) {
        showToast(`${m.name} 已启动${ctxTag}（显存偏紧，可适当调低上下文）`);
      } else {
        showToast(`${m.name} 已启动${ctxTag}`);
      }
    } else {
      const targetModel = snap.models.find((x) => x.id === id);
      snap = await api.stopModel(targetModel?.category || 'all', id);
      showToast('已停止 · 资源已释放');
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
  renderModelsView();
  renderNumberFlow($('#bench-gen'), '…');
  renderNumberFlow($('#bench-prefill'), '…');
  renderNumberFlow($('#bench-ttft'), '…');
  try {
    const { result, snapshot } = await api.runBenchmark();
    snap = snapshot;
    showToast(`实测完成 · ${result.genTps} tok/s`);
  } catch (e) {
    showToast(e.message);
  } finally {
    isBenchRunning = false;
    renderAll();
  }
}

function buildCommandItems() {
  if (!snap) return [];
  const items = [];

  // 1. Installed local models — quick start / stop from anywhere
  (snap.models || []).forEach((m) => {
    const isRunning = snap.runningModelIds.includes(m.id);
    const effectiveCtx =
      m.category === 'llm' ? (isRunning ? snap.activeConfig.ctxSize : m.ctxSize || m.defaultCtx) : null;
    const vram = estimateModelVram(m, effectiveCtx);
    items.push({
      group: '本地模型',
      title: m.name,
      subtitle: `${CATEGORY_LABEL[m.category] || m.category} · ${vram.toFixed(1)} GB`,
      dot: isRunning ? 'running' : 'idle',
      badge: isRunning ? '停止' : '启用',
      keywords: `${m.id} ${m.category} ${CATEGORY_LABEL[m.category] || ''} start stop 启动 停止`,
      action: () => handleModelAction(isRunning ? 'stop' : 'start', m.id)
    });
  });

  // 2. Views & Workspaces
  const navIcon =
    '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"/></svg>';
  const actionIcon =
    '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>';

  items.push(
    {
      group: '页面导航',
      title: '模型 · 语言推理',
      icon: navIcon,
      keywords: 'models llm 语言 模型',
      action: () => {
        switchView('models');
        switchCategory('llm');
      }
    },
    {
      group: '页面导航',
      title: '模型 · 语音 / 图像 / 视频',
      icon: navIcon,
      keywords: 'models image video audio 图像 视频 语音',
      action: () => {
        switchView('models');
        switchCategory(activeCategory === 'llm' ? 'image' : activeCategory);
      }
    },
    {
      group: '页面导航',
      title: '对话工作台',
      icon: navIcon,
      keywords: 'chat studio 对话 聊天',
      action: () => {
        chatMode = 'text';
        switchView('chat');
      }
    },
    {
      group: '页面导航',
      title: '图像生成工作台',
      icon: navIcon,
      keywords: 'image flux sd 生图 画图 图像',
      action: () => {
        chatMode = 'image';
        switchView('chat');
      }
    },
    {
      group: '页面导航',
      title: '视频生成工作台',
      icon: navIcon,
      keywords: 'video wan 视频',
      action: () => {
        chatMode = 'video';
        switchView('chat');
      }
    },
    {
      group: '页面导航',
      title: '语音合成与识别工作台',
      icon: navIcon,
      keywords: 'audio voice tts asr 语音 录音',
      action: () => {
        chatMode = 'audio';
        switchView('chat');
      }
    },
    {
      group: '页面导航',
      title: 'API Keys 与接入地址',
      icon: navIcon,
      keywords: 'api key baseurl gateway 密钥',
      action: () => switchView('keys')
    },
    {
      group: '页面导航',
      title: '用量统计',
      icon: navIcon,
      keywords: 'stats usage token 统计 热力图',
      action: () => switchView('stats')
    },
    {
      group: '页面导航',
      title: '设置与镜像源',
      icon: navIcon,
      keywords: 'settings theme mirror 设置 主题 镜像 内核',
      action: () => switchView('settings')
    }
  );

  // 3. Quick Actions
  const runningLlm = getRunningModels('llm')[0];
  const baseUrl = snap.gateway.allowLan ? snap.gateway.lanBaseUrl : snap.gateway.baseUrl;
  const firstKey = (snap.keys || [])[0];

  items.push(
    {
      group: '快捷操作',
      title: `添加${CATEGORY_LABEL[activeCategory] || ''}在线模型`,
      icon: actionIcon,
      keywords: 'add download search model 下载 搜索 添加模型',
      action: () => {
        switchView('models');
        openAddModal(activeCategory);
      }
    },
    {
      group: '快捷操作',
      title: '导入本地已下载模型',
      icon: actionIcon,
      keywords: 'import local folder gguf safetensors 本地导入',
      action: () => {
        switchView('models');
        openAddModal(activeCategory);
        localImportMode = true;
        syncAddModalMode();
      }
    },
    {
      group: '快捷操作',
      title: '复制 API Base URL',
      subtitle: baseUrl,
      icon: actionIcon,
      keywords: 'copy url endpoint gateway 地址',
      action: () => copyText(baseUrl, null, '已复制 Base URL')
    }
  );

  if (firstKey) {
    items.push({
      group: '快捷操作',
      title: `复制 API Key（${firstKey.name}）`,
      icon: actionIcon,
      keywords: 'copy api key secret token 密钥',
      action: () => copyText(firstKey.secret, null, `已复制 ${firstKey.name}`)
    });
  }

  if (runningLlm) {
    items.push({
      group: '快捷操作',
      title: '测试当前语言模型输出速度',
      subtitle: runningLlm.name,
      icon: actionIcon,
      keywords: 'benchmark speed tok/s 测速 性能',
      action: () => {
        switchView('models');
        switchCategory('llm');
        handleBenchmark();
      }
    });
  }

  items.push(
    {
      group: '快捷操作',
      title: snap.activeConfig.thinking ? '关闭深度思考模式' : '开启深度思考模式',
      icon: actionIcon,
      badge: snap.activeConfig.thinking ? '当前开' : '当前关',
      keywords: 'thinking reasoning 思考 推理',
      action: async () => {
        const next = !snap.activeConfig.thinking;
        snap = await api.toggleThinking(next);
        renderAll();
        showToast(next ? '思考模式已开启' : '思考模式已关闭');
      }
    },
    {
      group: '快捷操作',
      title: snap.smartModality ? '关闭智能模态调度' : '开启智能模态调度',
      icon: actionIcon,
      badge: snap.smartModality ? '当前开' : '当前关',
      keywords: 'smart modality vram swap 智能模态 显存',
      action: async () => {
        const next = !snap.smartModality;
        snap = await api.toggleSmartModality(next);
        renderAll();
        showToast(next ? '智能模态已开启' : '智能模态已关闭');
      }
    },
    {
      group: '快捷操作',
      title: themeState.mode === 'dark' ? '切换为浅色外观' : '切换为深色外观',
      icon: actionIcon,
      keywords: 'theme dark light 主题 深色 浅色',
      action: () => {
        const nextMode = themeState.mode === 'dark' ? 'light' : 'dark';
        applyThemeState({ mode: nextMode }, { persist: true });
        showToast(nextMode === 'dark' ? '已切换深色主题' : '已切换浅色主题');
      }
    },
    {
      group: '快捷操作',
      title: '打开下载管理',
      icon: actionIcon,
      keywords: 'download queue task 下载 管理 进度',
      action: () => {
        dlPopoverOpen = true;
        renderDownloadManager();
      }
    },
    {
      group: '快捷操作',
      title: '检查软件更新',
      icon: actionIcon,
      keywords: 'update release version 更新 版本',
      action: () => {
        switchView('settings');
        $('#btn-check-update')?.click();
      }
    }
  );

  return items;
}

function bindEvents() {
  cmdk = createCommandPalette({ getItems: buildCommandItems });
  $('#btn-open-cmdk')?.addEventListener('click', () => cmdk.open());

  $$('.nav-item').forEach((btn) => {
    btn.addEventListener('click', () => switchView(btn.dataset.view));
  });

  $$('#model-subtabs .seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => switchCategory(btn.dataset.cat));
  });

  $('#btn-top-stop').addEventListener('click', async () => {
    busyModelId = '__stopping__';
    renderAll();
    try {
      snap = await api.stopModel();
      showToast('已停止 · 显存已释放');
    } catch (e) {
      showToast(e.message);
    } finally {
      busyModelId = null;
      renderAll();
    }
  });

  $('#toggle-smart-modality').addEventListener('click', async () => {
    const next = !snap.smartModality;
    snap = await api.toggleSmartModality(next);
    renderAll();
    showToast(next ? '智能模态已开启' : '智能模态已关闭');
  });

  $('#btn-add-model').addEventListener('click', () => openAddModal(activeCategory));
  $('#btn-close-modal').addEventListener('click', closeAddModal);
  $('#add-modal').addEventListener('click', (e) => {
    if (e.target.id === 'add-modal') closeAddModal();
  });

  // Context collapsible drawer & notched slider
  $('#btn-ctx-toggle').addEventListener('click', () => {
    ctxDrawerOpen = !ctxDrawerOpen;
    if (ctxDrawerOpen) {
      draftCtxK = Math.round(snap.activeConfig.ctxSize / 1024);
    }
    renderModelsView();
  });

  const snapSliderFromClientX = (clientX) => {
    const slider = $('#ctx-slider');
    const rect = slider.getBoundingClientRect();
    const usable = Math.max(1, rect.width - 22);
    const raw = (clientX - rect.left - 11) / usable;
    const clamped = Math.max(0, Math.min(1, raw));
    const idx = Math.round(clamped * (CTX_STOPS_K.length - 1));
    draftCtxK = CTX_STOPS_K[idx];
    renderCtxSlider();
  };

  const sliderEl = $('#ctx-slider');
  sliderEl.addEventListener('pointerdown', (e) => {
    sliderEl.classList.add('dragging');
    sliderEl.setPointerCapture(e.pointerId);
    snapSliderFromClientX(e.clientX);
  });
  sliderEl.addEventListener('pointermove', (e) => {
    if (!sliderEl.classList.contains('dragging')) return;
    snapSliderFromClientX(e.clientX);
  });
  const endDrag = () => sliderEl.classList.remove('dragging');
  sliderEl.addEventListener('pointerup', endDrag);
  sliderEl.addEventListener('pointercancel', endDrag);

  $('#ctx-slider-labels').addEventListener('click', (e) => {
    const lbl = e.target.closest('[data-stop-k]');
    if (!lbl) return;
    draftCtxK = Number(lbl.dataset.stopK);
    renderCtxSlider();
  });

  $('#input-ctx-custom').addEventListener('input', (e) => {
    const v = parseInt(e.target.value, 10);
    if (!Number.isNaN(v)) {
      draftCtxK = Math.max(1, Math.min(256, v));
      renderCtxSlider();
    }
  });

  const applyContext = async () => {
    const clampedK = Math.max(1, Math.min(256, Math.round(draftCtxK || 32)));
    const ctxTokens = clampedK * 1024;
    if (ctxTokens === snap.activeConfig.ctxSize || busyModelId) return;
    const activeLlm = getRunningModels('llm')[0];
    busyModelId = activeLlm ? activeLlm.id : '__ctx__';
    renderAll();
    try {
      snap = await api.updateContext(ctxTokens);
      ctxDrawerOpen = false;
      showToast(`上下文已设为 ${clampedK}K`);
    } catch (err) {
      showToast(err.message);
    } finally {
      busyModelId = null;
      renderAll();
    }
  };

  $('#btn-ctx-apply').addEventListener('click', applyContext);
  $('#input-ctx-custom').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') applyContext();
  });

  $('#toggle-thinking').addEventListener('click', async () => {
    const next = !snap.activeConfig.thinking;
    snap = await api.toggleThinking(next);
    renderAll();
    showToast(next ? '思考模式已开启' : '思考模式已关闭');
  });

  $('#btn-run-bench').addEventListener('click', handleBenchmark);

  $('#model-list').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-action]');
    if (btn) handleModelAction(btn.dataset.action, btn.dataset.id);
  });

  const loadMoreModels = async () => {
    const q = $('#input-model-search').value.trim();
    if (isSearching || isLoadingMore || !searchHasMore) return;
    if (searchResults === null && q) return;

    const mySeq = searchSeq;
    if (searchResults === null) {
      const curated = ((snap.catalog && snap.catalog[activeCategory]) || []).slice();
      searchResults = curated;
      searchNextOffset = curated.length;
    }

    isLoadingMore = true;
    renderCatalog();
    try {
      const res = await api.searchModels(q, activeCategory, searchNextOffset, 15);
      if (mySeq !== searchSeq) return;
      const incoming = res.items || [];
      const existingKeys = new Set(
        searchResults.map((x) => (x.repo ? x.repo.toLowerCase() : x.id))
      );
      incoming.forEach((it) => {
        const k = it.repo ? it.repo.toLowerCase() : it.id;
        if (!existingKeys.has(k)) {
          existingKeys.add(k);
          searchResults.push(it);
        }
      });
      searchNextOffset = typeof res.nextOffset === 'number' ? res.nextOffset : searchResults.length;
      searchHasMore = Boolean(res.hasMore) && (incoming.length > 0 || searchNextOffset > searchResults.length);
      if (res.error && !incoming.length) {
        showToast(`加载更多失败：${res.error}`);
      }
    } catch (err) {
      if (mySeq !== searchSeq) return;
      showToast(err.message);
    } finally {
      if (mySeq === searchSeq) {
        isLoadingMore = false;
        renderCatalog();
      }
    }
  };

  $('#catalog-list').addEventListener('scroll', () => {
    const el = $('#catalog-list');
    if (el.scrollTop + el.clientHeight >= el.scrollHeight - 80) {
      loadMoreModels();
    }
  });

  $('#catalog-list').addEventListener('click', async (e) => {
    if (e.target.closest('#btn-load-more')) {
      loadMoreModels();
      return;
    }

    const qToggle = e.target.closest('[data-quant-toggle]');
    if (qToggle) {
      const idx = Number(qToggle.dataset.quantToggle);
      if (openQuantIdx === idx) {
        openQuantIdx = -1;
        renderCatalog();
        return;
      }
      openQuantIdx = idx;
      const item = getDisplayedCatalog()[idx];
      if (item && (!item.quants || !item.quants.length) && item.repo) {
        loadingQuantIdx = idx;
        renderCatalog();
        try {
          const res = await api.getModelQuants(item.repo);
          item.quants = res.quants || [];
        } catch {
          item.quants = [];
        } finally {
          if (loadingQuantIdx === idx) loadingQuantIdx = -1;
          renderCatalog();
        }
      } else {
        renderCatalog();
      }
      return;
    }

    const qPick = e.target.closest('[data-pick-quant]');
    if (qPick) {
      const idx = Number(qPick.dataset.pickItem);
      const qIdx = Number(qPick.dataset.pickQuant);
      const item = getDisplayedCatalog()[idx];
      const qObj = item?.quants?.[qIdx];
      if (item && qObj) {
        item.file = qObj.file;
        item.quant = qObj.quant;
        item.sizeGb = qObj.sizeGb;
        item.vramGb = qObj.vramGb;
        item.estTps = qObj.estTps;
        openQuantIdx = -1;
        renderCatalog();
      }
      return;
    }

    const btn = e.target.closest('button[data-download-idx]');
    if (!btn) return;
    const item = getDisplayedCatalog()[Number(btn.dataset.downloadIdx)];
    if (!item) return;
    try {
      const res = await api.downloadModel(activeCategory, item);
      snap = res.snapshot;
      renderAll();
      showToast(`已加入下载管理 · ${item.name}`);
    } catch (err) {
      showToast(err.message);
    }
  });

  const runOnlineSearch = async (silent = false) => {
    clearTimeout(searchTimer);
    const q = $('#input-model-search').value.trim();
    if (!q) {
      searchSeq++;
      const curated = (snap.catalog && snap.catalog[activeCategory]) || [];
      searchResults = null;
      searchNextOffset = curated.length;
      searchHasMore = true;
      isSearching = false;
      isLoadingMore = false;
      renderCatalog();
      $('#catalog-list').scrollTop = 0;
      return;
    }
    const mySeq = ++searchSeq;
    isSearching = true;
    isLoadingMore = false;
    renderCatalog();
    try {
      const res = await api.searchModels(q, activeCategory, 0, 15);
      if (mySeq !== searchSeq) return;
      searchResults = res.items || [];
      searchNextOffset = typeof res.nextOffset === 'number' ? res.nextOffset : searchResults.length;
      searchHasMore = Boolean(res.hasMore);
      if (res.error && !searchResults.length && !silent) {
        showToast(`在线搜索受限：${res.error}`);
      }
    } catch (err) {
      if (mySeq !== searchSeq) return;
      if (!silent) showToast(err.message);
      searchResults = [];
      searchHasMore = false;
    } finally {
      if (mySeq === searchSeq) {
        isSearching = false;
        renderCatalog();
        $('#catalog-list').scrollTop = 0;
      }
    }
  };

  $('#input-model-search').addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchSeq++;
    isLoadingMore = false;
    const q = $('#input-model-search').value.trim();
    if (!q) {
      const curated = (snap.catalog && snap.catalog[activeCategory]) || [];
      searchResults = null;
      searchNextOffset = curated.length;
      searchHasMore = true;
      isSearching = false;
      renderCatalog();
      $('#catalog-list').scrollTop = 0;
      return;
    }
    searchResults = null;
    searchHasMore = false;
    renderCatalog();
    const hasCjk = /[\u4e00-\u9fff]/.test(q);
    if (q.length >= 2 || hasCjk) {
      searchTimer = setTimeout(() => runOnlineSearch(true), 380);
    }
  });
  $('#input-model-search').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') runOnlineSearch(false);
  });
  $('#btn-model-search').addEventListener('click', () => runOnlineSearch(false));

  // Local model scan & zero-copy import inside Add Modal
  const runLocalScan = async (overridePath = null) => {
    const p = (overridePath !== null ? overridePath : $('#input-local-path')?.value || '').trim();
    if (!p) {
      showToast('请先选择或输入文件夹路径');
      return;
    }
    if ($('#input-local-path')) $('#input-local-path').value = p;
    localScanPath = p;
    isScanningLocal = true;
    renderLocalImportList();
    try {
      const res = await api.scanLocalModels(p, activeCategory);
      localScanItems = res.items || [];
      localScanPath = res.path || p;
    } catch (err) {
      localScanItems = [];
      showToast(err.message);
    } finally {
      isScanningLocal = false;
      renderLocalImportList();
    }
  };

  $('#btn-open-local-import')?.addEventListener('click', () => {
    localImportMode = true;
    syncAddModalMode();
    setTimeout(() => $('#input-local-path')?.focus(), 40);
  });

  $('#btn-local-back')?.addEventListener('click', () => {
    localImportMode = false;
    syncAddModalMode();
    setTimeout(() => $('#input-model-search')?.focus(), 40);
  });

  $('#btn-pick-local-dir')?.addEventListener('click', async () => {
    if (!window.pywebview?.api?.pick_folder) return;
    const initDir = ($('#input-local-path')?.value || '').trim() || snap?.downloadDir || '';
    const chosen = await window.pywebview.api.pick_folder(initDir);
    if (chosen) {
      await runLocalScan(chosen);
    }
  });

  $('#btn-scan-local')?.addEventListener('click', () => runLocalScan());
  $('#input-local-path')?.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') runLocalScan();
  });

  $('#local-import-list')?.addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-local-import-idx]');
    if (!btn) return;
    const idx = Number(btn.dataset.localImportIdx);
    const item = localScanItems[idx];
    if (!item || item.alreadyExists || item.ready === false) return;
    btn.disabled = true;
    try {
      const res = await api.importLocalModels([item]);
      item.alreadyExists = true;
      snap = res.snapshot;
      renderAll();
      showToast(`已导入 · ${item.name}`);
    } catch (err) {
      btn.disabled = false;
      showToast(err.message);
    }
  });

  $('#btn-import-all')?.addEventListener('click', async () => {
    const targets = localScanItems.filter((it) => !it.alreadyExists && it.ready !== false);
    if (!targets.length) return;
    const btn = $('#btn-import-all');
    if (btn) btn.disabled = true;
    try {
      const res = await api.importLocalModels(targets);
      targets.forEach((it) => {
        it.alreadyExists = true;
      });
      snap = res.snapshot;
      renderAll();
      showToast(`已导入 ${res.imported} 个本地模型`);
    } catch (err) {
      showToast(err.message);
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  const startRuntimeInstall = async (backend) => {
    try {
      const res = await api.installRuntime(backend);
      snap = res.snapshot;
      renderAll();
      showToast('已加入下载管理 · 正在安装 llama.cpp');
    } catch (err) {
      showToast(err.message);
    }
  };

  const startSdInstall = async (backend) => {
    try {
      const res = await api.installSdRuntime(backend);
      snap = res.snapshot;
      renderAll();
      showToast('已加入下载管理 · 正在安装图像/视频内核 sd.cpp');
    } catch (err) {
      showToast(err.message);
    }
  };

  const startAudioInstall = async (backend) => {
    try {
      const res = await api.installAudioRuntime(backend);
      snap = res.snapshot;
      renderAll();
      showToast('已加入下载管理 · 正在安装语音内核 sherpa-onnx');
    } catch (err) {
      showToast(err.message);
    }
  };

  $('#btn-install-runtime').addEventListener('click', () => {
    const kind = $('#btn-install-runtime').dataset.rtKind;
    const backend = $('#select-runtime-backend').value;
    if (kind === 'sd') {
      startSdInstall(backend);
    } else if (kind === 'audio') {
      startAudioInstall(backend);
    } else {
      startRuntimeInstall(backend);
    }
  });

  $('#btn-env-install-runtime').addEventListener('click', () => {
    const sel = $('#select-env-backend');
    const backend = sel.value;
    const label = sel.options[sel.selectedIndex]?.text || backend;
    if (snap.runtime && snap.runtime.installed) {
      openConfirmModal({
        title: '重新安装语言推理内核',
        message: `将使用 ${label} 下载最新版 llama.cpp 并覆盖当前内核；若模型正在运行将先自动停止。确认继续？`,
        confirmLabel: '确认重装',
        onConfirm: () => startRuntimeInstall(backend)
      });
    } else {
      startRuntimeInstall(backend);
    }
  });

  $('#btn-env-install-sd').addEventListener('click', () => {
    const sel = $('#select-env-sd-backend');
    const backend = sel.value;
    const label = sel.options[sel.selectedIndex]?.text || backend;
    if (snap.sdRuntime && snap.sdRuntime.installed) {
      openConfirmModal({
        title: '重新安装图像 / 视频内核',
        message: `将使用 ${label} 下载最新版 stable-diffusion.cpp 并覆盖当前内核；若图像或视频模型正在运行将先自动停止。确认继续？`,
        confirmLabel: '确认重装',
        onConfirm: () => startSdInstall(backend)
      });
    } else {
      startSdInstall(backend);
    }
  });

  $('#btn-env-install-audio').addEventListener('click', () => {
    const sel = $('#select-env-audio-backend');
    const backend = sel.value;
    if (snap.audioRuntime && snap.audioRuntime.installed) {
      openConfirmModal({
        title: '重新安装语音内核',
        message: '将下载最新版 sherpa-onnx（约 47 MB，支持语音合成与识别）并覆盖当前内核。确认继续？',
        confirmLabel: '确认重装',
        onConfirm: () => startAudioInstall(backend)
      });
    } else {
      startAudioInstall(backend);
    }
  });

  $('#btn-confirm-cancel').addEventListener('click', closeConfirmModal);
  $('#confirm-modal').addEventListener('click', (e) => {
    if (e.target.id === 'confirm-modal') closeConfirmModal();
  });
  $('#btn-confirm-ok').addEventListener('click', () => {
    const cb = confirmCallback;
    closeConfirmModal();
    if (cb) cb();
  });

  // PCL-style Download Manager popover
  $('#btn-dl-manager').addEventListener('click', (e) => {
    e.stopPropagation();
    dlPopoverOpen = !dlPopoverOpen;
    renderDownloadManager();
  });

  document.addEventListener('click', (e) => {
    if (dlPopoverOpen && !e.target.closest('#dl-manager-wrap')) {
      dlPopoverOpen = false;
      renderDownloadManager();
    }
    if (studioModelMenuOpen && !e.target.closest('#studio-model-wrap')) {
      studioModelMenuOpen = false;
      renderStudioModelPopover();
    }
  });

  $('#btn-dl-clear').addEventListener('click', async () => {
    const res = await api.clearDownloads();
    snap = res.snapshot;
    renderAll();
  });

  $('#dl-task-list').addEventListener('click', async (e) => {
    const pauseBtn = e.target.closest('[data-pause-dl]');
    if (pauseBtn) {
      try {
        const res = await api.pauseDownload(pauseBtn.dataset.pauseDl);
        snap = res.snapshot;
        renderAll();
        showToast('已暂停下载（保留进度）');
      } catch (err) {
        showToast(err.message);
      }
      return;
    }
    const resumeBtn = e.target.closest('[data-resume-dl]');
    if (resumeBtn) {
      try {
        const res = await api.resumeDownload(resumeBtn.dataset.resumeDl);
        snap = res.snapshot;
        renderAll();
        showToast('已继续下载');
      } catch (err) {
        showToast(err.message);
      }
      return;
    }
    const btn = e.target.closest('[data-cancel-dl]');
    if (!btn) return;
    try {
      const res = await api.cancelDownload(btn.dataset.cancelDl);
      snap = res.snapshot;
      renderAll();
      showToast('已取消下载任务');
    } catch (err) {
      showToast(err.message);
    }
  });

  // Full-Page Studio View events (Chat / Image / Video / Voice)
  $('#btn-studio-model')?.addEventListener('click', (e) => {
    e.stopPropagation();
    studioModelMenuOpen = !studioModelMenuOpen;
    renderStudioModelPopover();
  });
  $('#studio-model-list')?.addEventListener('click', async (e) => {
    const addBtn = e.target.closest('[data-studio-add-cat]');
    if (addBtn) {
      studioModelMenuOpen = false;
      renderStudioModelPopover();
      openAddModal(addBtn.dataset.studioAddCat);
      return;
    }
    const actBtn = e.target.closest('[data-studio-model-act]');
    if (!actBtn) return;
    await handleModelAction(actBtn.dataset.studioModelAct, actBtn.dataset.id);
    renderStudioModelPopover();
  });

  $$('#chat-mode-seg .seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (chatStreaming || isRecording) return;
      chatMode = btn.dataset.chatMode;
      studioModelMenuOpen = false;
      renderStudioView();
    });
  });
  $$('#chat-size-seg .seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      chatImgSize = btn.dataset.imgSize;
      renderChatHeader();
    });
  });
  $$('#chat-vid-seg .seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      chatVidFrames = Number(btn.dataset.vidFrames) || 17;
      renderChatHeader();
    });
  });
  $('#input-img-strength')?.addEventListener('input', (e) => {
    imageRefStrength = Number(e.target.value) || 0.72;
    const lbl = $('#img-strength-val');
    if (lbl) lbl.textContent = imageRefStrength.toFixed(2);
  });

  // Composer attachment picker, drag-and-drop & Ctrl+V paste
  $('#btn-composer-attach')?.addEventListener('click', () => {
    $('#input-composer-file')?.click();
  });
  $('#input-composer-file')?.addEventListener('change', (e) => {
    handleComposerFiles(e.target.files);
    e.target.value = '';
  });
  $('#composer-attachments')?.addEventListener('click', (e) => {
    const remAtt = e.target.closest('[data-remove-att]');
    if (remAtt) {
      chatAttachments.splice(Number(remAtt.dataset.removeAtt), 1);
      renderComposerAttachments();
      return;
    }
    if (e.target.closest('[data-clear-img-ref]')) {
      imageRefDataUrl = null;
      imageRefName = '';
      renderComposerAttachments();
      return;
    }
    if (e.target.closest('[data-clear-vid-ref]')) {
      videoInitDataUrl = null;
      videoInitName = '';
      renderComposerAttachments();
    }
  });
  const composerCard = $('#studio-composer-card');
  if (composerCard) {
    composerCard.addEventListener('dragover', (e) => {
      e.preventDefault();
      composerCard.classList.add('drag-over');
    });
    composerCard.addEventListener('dragleave', () => composerCard.classList.remove('drag-over'));
    composerCard.addEventListener('drop', (e) => {
      e.preventDefault();
      composerCard.classList.remove('drag-over');
      if (e.dataTransfer?.files?.length) handleComposerFiles(e.dataTransfer.files);
    });
  }
  $('#chat-input')?.addEventListener('paste', (e) => {
    const items = Array.from(e.clipboardData?.items || []);
    const imgItem = items.find((it) => it.type.startsWith('image/'));
    if (imgItem) {
      const f = imgItem.getAsFile();
      if (f) {
        e.preventDefault();
        handleComposerFiles([f]);
      }
    }
  });
  $('#chat-messages')?.addEventListener('click', (e) => {
    const refBtn = e.target.closest('[data-use-as-ref]');
    if (!refBtn) return;
    const entry = chatImageEntries[Number(refBtn.dataset.useAsRef)];
    if (!entry) return;
    if (entry.b64) {
      imageRefDataUrl = `data:image/png;base64,${entry.b64}`;
      imageRefName = entry.filename || '生成结果.png';
      renderComposerAttachments();
      showToast('已设为参考图，可直接继续修改生成');
    } else if (entry.url) {
      fetch(entry.url)
        .then((r) => r.blob())
        .then((blob) => readFileAsDataUrl(blob))
        .then((url) => {
          imageRefDataUrl = url;
          imageRefName = entry.filename || '生成结果.png';
          renderComposerAttachments();
          showToast('已设为参考图，可直接继续修改生成');
        })
        .catch(() => showToast('无法读取参考图'));
    }
  });

  // Dedicated AI Voice Workstation events (TTS + ASR + Mic Recorder)
  $$('#voice-submode-seg .seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (chatStreaming || isRecording) return;
      voiceSubMode = btn.dataset.voiceMode;
      renderChatHeader();
      renderVoiceResults();
    });
  });
  $$('#voice-group-seg .seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      voiceGroup = btn.dataset.vgroup;
      const opts = getVoiceOptionsForModel(getEffectiveTtsModel(), voiceGroup).options;
      chatAudSid = opts[0]?.sid ?? 0;
      renderVoiceControls();
    });
  });
  $('#select-voice-id')?.addEventListener('change', (e) => {
    chatAudSid = Number(e.target.value) || 0;
  });
  const stepVoice = (delta) => {
    const opts = getVoiceOptionsForModel(getEffectiveTtsModel(), voiceGroup).options;
    if (!opts.length) return;
    const idx = Math.max(0, opts.findIndex((o) => o.sid === chatAudSid));
    const nextIdx = (idx + delta + opts.length) % opts.length;
    chatAudSid = opts[nextIdx].sid;
    renderVoiceControls();
  };
  $('#btn-voice-prev')?.addEventListener('click', () => stepVoice(-1));
  $('#btn-voice-next')?.addEventListener('click', () => stepVoice(1));
  $('#btn-voice-random')?.addEventListener('click', () => {
    const opts = getVoiceOptionsForModel(getEffectiveTtsModel(), voiceGroup).options;
    if (!opts.length) return;
    const pick = opts[Math.floor(Math.random() * opts.length)];
    chatAudSid = pick.sid;
    renderVoiceControls();
    showToast(`已切换音色 · ${pick.label}`);
  });
  $('#input-voice-speed')?.addEventListener('input', (e) => {
    voiceSpeed = Number(e.target.value) || 1.0;
    const lbl = $('#voice-speed-val');
    if (lbl) lbl.textContent = `${voiceSpeed.toFixed(2).replace(/0$/, '')}x`;
  });
  $('#voice-tts-input')?.addEventListener('input', () => {
    const cnt = $('#voice-char-count');
    if (cnt) cnt.textContent = `${($('#voice-tts-input').value || '').trim().length} 字`;
  });
  $('#voice-tts-input')?.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      e.preventDefault();
      runVoiceTts();
    }
  });
  $('#btn-voice-generate')?.addEventListener('click', runVoiceTts);

  $('#btn-voice-record')?.addEventListener('click', toggleMicRecording);
  $('#btn-audio-upload')?.addEventListener('click', () => {
    if (chatStreaming || isRecording) return;
    $('#input-audio-file')?.click();
  });
  $('#input-audio-file')?.addEventListener('change', (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (file) runVoiceAsrFile(file);
  });
  const voiceDropzone = $('#voice-dropzone');
  if (voiceDropzone) {
    voiceDropzone.addEventListener('dragover', (e) => {
      e.preventDefault();
      voiceDropzone.classList.add('drag-over');
    });
    voiceDropzone.addEventListener('dragleave', () => voiceDropzone.classList.remove('drag-over'));
    voiceDropzone.addEventListener('drop', (e) => {
      e.preventDefault();
      voiceDropzone.classList.remove('drag-over');
      const f = e.dataTransfer?.files?.[0];
      if (f) runVoiceAsrFile(f);
    });
  }
  $('#voice-asr-results')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-copy-asr]');
    if (!btn) return;
    const entry = voiceAsrEntries[Number(btn.dataset.copyAsr)];
    if (entry?.text) copyText(entry.text, null, '已复制识别文本');
  });

  $('#btn-chat-clear').addEventListener('click', () => {
    if (chatMode === 'image') {
      chatImageEntries = [];
    } else if (chatMode === 'video') {
      chatVideoEntries = [];
    } else if (chatMode === 'audio') {
      if (voiceSubMode === 'asr') voiceAsrEntries = [];
      else voiceTtsEntries = [];
    } else {
      if (chatStreaming && chatAbort) chatAbort.abort();
      chatMessages = [];
      chatLastTps = null;
    }
    renderStudioView();
  });
  $('#btn-chat-send').addEventListener('click', sendQuickChat);
  $('#chat-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendQuickChat();
    }
  });
  $('#chat-input').addEventListener('input', (e) => {
    const el = e.target;
    el.style.height = 'auto';
    el.style.height = `${Math.min(160, el.scrollHeight)}px`;
  });

  // GitHub Auto-Update actions
  $('#btn-check-update').addEventListener('click', async () => {
    if (isCheckingUpdate) return;
    isCheckingUpdate = true;
    renderSettingsView();
    try {
      const res = await api.checkUpdate();
      snap = res.snapshot;
      if (res.update?.hasUpdate) {
        showToast(`发现新版本 v${res.update.latestVersion}`);
      } else if (res.update?.noRelease) {
        showToast('仓库尚未发布 GitHub Release');
      } else if (res.update?.error) {
        showToast(`检查更新失败：${res.update.error}`);
      } else {
        showToast('当前已是最新版本');
      }
    } catch (err) {
      showToast(err.message);
    } finally {
      isCheckingUpdate = false;
      renderAll();
    }
  });

  $('#btn-apply-update').addEventListener('click', async () => {
    try {
      const res = await api.applyUpdate();
      snap = res.snapshot;
      dlPopoverOpen = true;
      renderAll();
      showToast('开始下载新版本，完成后将自动重启覆盖升级…');
    } catch (err) {
      showToast(err.message);
    }
  });

  $('#btn-ping-mirrors').addEventListener('click', async () => {
    if (isPingingMirrors) return;
    isPingingMirrors = true;
    renderSettingsView();
    try {
      const res = await api.pingMirrors();
      snap = res.snapshot;
      showToast('镜像测速完成');
    } catch (err) {
      showToast(err.message);
    } finally {
      isPingingMirrors = false;
      renderSettingsView();
    }
  });

  $$('.endpoint-card .icon-copy').forEach((btn) => {
    btn.addEventListener('click', () => copyText(btn.dataset.copy, btn));
  });

  $('#toggle-lan').addEventListener('click', async () => {
    const next = !snap.gateway.allowLan;
    snap = await api.updateGatewaySettings({ allowLan: next });
    renderKeysView();
    showToast(next ? '已开启局域网访问（重启工作站生效）' : '已切换为仅本机访问');
  });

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

  const commitKeyRename = async (id) => {
    const inp = $(`input[data-rename-input="${id}"]`);
    if (!inp) {
      editingKeyId = null;
      renderKeysView();
      return;
    }
    const nextName = inp.value.trim();
    const orig = snap.keys.find((k) => k.id === id);
    editingKeyId = null;
    if (!nextName || (orig && nextName === orig.name)) {
      renderKeysView();
      return;
    }
    try {
      snap = await api.renameKey(id, nextName);
      renderAll();
      showToast('名称已更新');
    } catch (err) {
      showToast(err.message);
      renderKeysView();
    }
  };

  $('#key-list').addEventListener('keydown', (e) => {
    const inp = e.target.closest('input[data-rename-input]');
    if (!inp) return;
    if (e.key === 'Enter') {
      e.preventDefault();
      commitKeyRename(inp.dataset.renameInput);
    } else if (e.key === 'Escape') {
      editingKeyId = null;
      renderKeysView();
    }
  });

  $('#key-list').addEventListener('focusout', (e) => {
    const inp = e.target.closest('input[data-rename-input]');
    if (!inp) return;
    const nextEl = e.relatedTarget;
    if (nextEl && nextEl.closest('[data-key-action="edit-name"]')) return;
    commitKeyRename(inp.dataset.renameInput);
  });

  $('#key-list').addEventListener('click', async (e) => {
    const el = e.target.closest('[data-key-action]');
    if (!el) return;
    const { keyAction, id } = el.dataset;
    const keyObj = snap.keys.find((k) => k.id === id);
    if (!keyObj) return;

    if (keyAction === 'edit-name') {
      if (editingKeyId === id) {
        await commitKeyRename(id);
      } else {
        editingKeyId = id;
        renderKeysView();
      }
    } else if (keyAction === 'copy') {
      copyText(keyObj.secret, el, '已复制 API Key');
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

  $$('#stats-mode-seg .seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      statsMode = btn.dataset.mode;
      renderStatsView();
    });
  });

  $('#btn-refresh-stats').addEventListener('click', async () => {
    await refreshSnapshot();
    showToast('已刷新统计数据');
  });

  $$('#theme-segmented .seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      applyThemeState({ mode: btn.dataset.themeVal }, { persist: true });
      showToast(btn.dataset.themeVal === 'dark' ? '已切换深色主题' : '已切换浅色主题');
    });
  });

  $('#btn-theme-custom').addEventListener('click', () => {
    themeDrawerOpen = !themeDrawerOpen;
    syncThemeControls();
  });

  $('#palette-grid').addEventListener('click', (e) => {
    const chip = e.target.closest('.palette-chip[data-palette]');
    if (!chip) return;
    applyThemeState({ palette: chip.dataset.palette }, { persist: true });
  });

  $('#input-custom-bg').addEventListener('input', (e) => {
    applyThemeState({ palette: 'custom', customBg: e.target.value }, { persist: true });
  });

  $('#input-custom-accent').addEventListener('input', (e) => {
    applyThemeState({ palette: 'custom', customAccent: e.target.value }, { persist: true });
  });

  $('#btn-reset-theme').addEventListener('click', () => {
    applyThemeState(
      { palette: 'ice', customBg: '#f3f7fc', customAccent: '#4c7eb8' },
      { persist: true }
    );
    showToast('已恢复默认淡蓝配色');
  });

  $('#toggle-tray').addEventListener('click', async () => {
    const next = !(snap.minimizeToTray !== false);
    snap = await api.toggleMinimizeToTray(next);
    renderSettingsView();
    showToast(next ? '关闭窗口时将最小化到系统托盘' : '关闭窗口时将直接退出');
  });

  $('#btn-pick-path').addEventListener('click', async () => {
    if (!window.pywebview?.api?.pick_folder) return;
    const chosen = await window.pywebview.api.pick_folder($('#input-download-path').value);
    if (chosen) {
      $('#input-download-path').value = chosen;
      snap = await api.updateDownloadDir(chosen);
      renderAll();
      showToast('下载路径已更新');
    }
  });

  $('#btn-open-path').addEventListener('click', async () => {
    try {
      await api.openDir('models');
    } catch (err) {
      showToast(err.message);
    }
  });

  $('#btn-open-logs').addEventListener('click', async () => {
    try {
      await api.openDir('logs');
    } catch (err) {
      showToast(err.message);
    }
  });

  $('#btn-save-path').addEventListener('click', async () => {
    const dir = $('#input-download-path').value;
    snap = await api.updateDownloadDir(dir);
    renderAll();
    showToast('下载路径已保存');
  });

  $('#btn-reset-path').addEventListener('click', async () => {
    snap = await api.updateDownloadDir(snap.defaultDownloadDir);
    renderAll();
    showToast('已恢复默认路径');
  });

  $('#env-mirror-list').addEventListener('click', async (e) => {
    const item = e.target.closest('.mirror-item[data-mirror]');
    if (!item) return;
    snap = await api.setMirror(item.dataset.mirror);
    renderSettingsView();
    showToast('镜像源已切换');
  });
}

let telemetryInFlight = false;

function startTelemetryLoop() {
  setInterval(async () => {
    if (document.hidden || busyModelId || telemetryInFlight || !snap) return;
    telemetryInFlight = true;
    try {
      const t = await api.getTelemetry();
      const prevRun = JSON.stringify(snap.runningModelIds);
      const nextRun = JSON.stringify(t.runningModelIds);
      const hadActiveDl = Object.values(snap.downloads || {}).some((d) => d.status === 'downloading');
      const hasActiveDl = Object.values(t.downloads || {}).some((d) => d.status === 'downloading');
      const hadRtInstall = snap.runtime && snap.runtime.status === 'installing';
      const hasRtInstall = t.runtime && t.runtime.status === 'installing';
      const hadSdInstall = snap.sdRuntime && snap.sdRuntime.status === 'installing';
      const hasSdInstall = t.sdRuntime && t.sdRuntime.status === 'installing';
      const hadAudInstall = snap.audioRuntime && snap.audioRuntime.status === 'installing';
      const hasAudInstall = t.audioRuntime && t.audioRuntime.status === 'installing';

      snap.vramUsedGb = t.vramUsedGb;
      snap.hardware.vramTotalGb = t.vramTotalGb;
      snap.runningModelIds = t.runningModelIds;
      snap.downloads = t.downloads;
      if (t.downloadQueue) snap.downloadQueue = t.downloadQueue;
      if (t.runtime) snap.runtime = t.runtime;
      if (t.sdRuntime) snap.sdRuntime = t.sdRuntime;
      if (t.audioRuntime) snap.audioRuntime = t.audioRuntime;
      if (t.update) snap.update = t.update;
      renderTopbar();
      if (
        hasRtInstall ||
        hadRtInstall ||
        hasSdInstall ||
        hadSdInstall ||
        hasAudInstall ||
        hadAudInstall
      ) {
        renderRuntimeBanner();
      }

      if (
        prevRun !== nextRun ||
        (hadActiveDl && !hasActiveDl) ||
        (hadRtInstall && !hasRtInstall) ||
        (hadSdInstall && !hasSdInstall) ||
        (hadAudInstall && !hasAudInstall)
      ) {
        await refreshSnapshot();
        if (hadRtInstall && !hasRtInstall && snap.runtime?.status === 'done') {
          showToast('llama.cpp 语言内核安装完成');
        }
        if (hadSdInstall && !hasSdInstall && snap.sdRuntime?.status === 'done') {
          showToast('stable-diffusion.cpp 图像/视频内核安装完成');
        }
        if (hadAudInstall && !hasAudInstall && snap.audioRuntime?.status === 'done') {
          showToast('sherpa-onnx 语音内核安装完成');
        }
      } else if (hasActiveDl && !$('#add-modal').classList.contains('hidden')) {
        renderCatalog();
      }
    } catch {
      // ignore transient errors
    } finally {
      telemetryInFlight = false;
    }
  }, 2000);
}

function initNativeWindowControls() {
  const enable = () => {
    if (!window.pywebview || !window.pywebview.api) return;
    document.body.classList.add('native');
  };
  if (window.pywebview) enable();
  window.addEventListener('pywebviewready', enable);

  $('#btn-win-min')?.addEventListener('click', () => window.pywebview?.api?.minimize());
  $('#btn-win-max')?.addEventListener('click', () => window.pywebview?.api?.toggle_maximize());
  $('#btn-win-close')?.addEventListener('click', () => window.pywebview?.api?.close());
  $('#topbar-drag')?.addEventListener('dblclick', () => {
    if (document.body.classList.contains('native')) {
      window.pywebview?.api?.toggle_maximize();
    }
  });
}

async function init() {
  try {
    const raw = localStorage.getItem('llm_studio_theme_v1');
    if (raw) {
      applyThemeState(JSON.parse(raw));
    } else {
      const legacy = localStorage.getItem('llm_station_theme') || 'light';
      applyThemeState({ mode: legacy, palette: 'ice' });
    }
  } catch {
    applyThemeState({ mode: 'light', palette: 'ice' });
  }
  initNativeWindowControls();
  initFloatingTooltips();
  initSegmentedResizeSync();
  bindEvents();

  let lastErr = null;
  for (let attempt = 0; attempt < 8; attempt++) {
    try {
      snap = await api.getSnapshot();
      lastErr = null;
      break;
    } catch (err) {
      lastErr = err;
      await new Promise((r) => setTimeout(r, 500));
    }
  }
  if (!snap) {
    showToast(`本地服务连接异常：${lastErr?.message || '请稍候重试'}`);
    return;
  }
  if (snap.theme) {
    applyThemeState(snap.theme);
  }
  renderAll();
  startTelemetryLoop();
}

init();
