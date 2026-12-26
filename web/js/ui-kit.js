// High-craft zero-dependency UI primitives inspired by:
// - emilkowalski/sonner (stacked spring toasts with hover expand & swipe dismiss)
// - pacocoursey/cmdk (global Ctrl+K command palette with fuzzy search & keyboard nav)
// - barvian/number-flow (accessible odometer rolling digits)
// - floating-ui/floating-ui (collision-aware viewport positioning)

function esc(s) {
  return String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/* ==================== 1. Sonner-Style Stacked Spring Toaster ==================== */

const TOAST_ICONS = {
  success:
    '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9.5"/><path d="M8.5 12.3l2.3 2.3 4.8-5.1"/></svg>',
  error:
    '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9.5"/><line x1="12" y1="8" x2="12" y2="12.5"/><circle cx="12" cy="16.2" r="0.6" fill="currentColor"/></svg>',
  info:
    '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9.5"/><line x1="12" y1="11" x2="12" y2="16"/><circle cx="12" cy="7.8" r="0.6" fill="currentColor"/></svg>'
};

function inferToastType(text) {
  const s = String(text || '');
  if (/失败|错误|异常|超时|无法|不足|为空|不存在|禁止|占用|校验/.test(s)) return 'error';
  if (/已复制|已启动|已完成|已保存|已导入|已生成|已开启|已更新|已恢复|实测完成|完成|最新|已设/.test(s)) {
    return 'success';
  }
  return 'info';
}

class SonnerToaster {
  constructor() {
    this.toasts = [];
    this.expanded = false;
    this.seq = 0;
    this.bound = false;
  }

  _ensureHost() {
    const host = document.getElementById('toast-stack');
    if (!host) return null;
    if (!this.bound) {
      this.bound = true;
      host.addEventListener('mouseenter', () => {
        this.expanded = true;
        host.setAttribute('data-expanded', 'true');
        this._pauseAll();
        this._layout();
      });
      host.addEventListener('mouseleave', () => {
        this.expanded = false;
        host.removeAttribute('data-expanded');
        this._resumeAll();
        this._layout();
      });
    }
    return host;
  }

  show(text, opts = {}) {
    const host = this._ensureHost();
    if (!host) return;
    const type = opts.type || inferToastType(text);
    const duration = typeof opts.duration === 'number' ? opts.duration : type === 'error' ? 3800 : 2800;
    const id = ++this.seq;

    const el = document.createElement('div');
    el.className = `sonner-toast sonner-${type}`;
    el.setAttribute('role', 'status');
    el.setAttribute('data-mounted', 'false');
    el.innerHTML = `
      <span class="sonner-icon">${TOAST_ICONS[type] || TOAST_ICONS.info}</span>
      <span class="sonner-text">${esc(text)}</span>
    `;

    // Horizontal swipe-to-dismiss (Sonner gesture)
    let startX = null;
    let deltaX = 0;
    el.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      startX = e.clientX;
      deltaX = 0;
      el.setAttribute('data-swiping', 'true');
      el.setPointerCapture(e.pointerId);
    });
    el.addEventListener('pointermove', (e) => {
      if (startX === null) return;
      deltaX = Math.max(0, e.clientX - startX);
      el.style.setProperty('--swipe-x', `${deltaX}px`);
    });
    const endSwipe = () => {
      if (startX === null) return;
      startX = null;
      el.removeAttribute('data-swiping');
      if (deltaX > 56) {
        this.dismiss(id);
      } else {
        el.style.setProperty('--swipe-x', '0px');
      }
    };
    el.addEventListener('pointerup', endSwipe);
    el.addEventListener('pointercancel', endSwipe);
    el.addEventListener('click', () => {
      if (deltaX < 6) this.dismiss(id);
    });

    const item = {
      id,
      el,
      remaining: duration,
      startedAt: performance.now(),
      timer: null
    };

    // Keep max 4 toasts in stack
    while (this.toasts.length >= 4) {
      this.dismiss(this.toasts[this.toasts.length - 1].id);
    }

    host.appendChild(el);
    this.toasts.unshift(item);
    this._layout();

    requestAnimationFrame(() => {
      el.setAttribute('data-mounted', 'true');
      this._layout();
    });

    if (!this.expanded) {
      this._schedule(item);
    }
    return id;
  }

  _schedule(item) {
    clearTimeout(item.timer);
    item.startedAt = performance.now();
    item.timer = setTimeout(() => this.dismiss(item.id), Math.max(400, item.remaining));
  }

  _pauseAll() {
    const now = performance.now();
    this.toasts.forEach((t) => {
      clearTimeout(t.timer);
      t.timer = null;
      t.remaining = Math.max(400, t.remaining - (now - t.startedAt));
    });
  }

  _resumeAll() {
    this.toasts.forEach((t) => this._schedule(t));
  }

  dismiss(id) {
    const idx = this.toasts.findIndex((t) => t.id === id);
    if (idx === -1) return;
    const [item] = this.toasts.splice(idx, 1);
    clearTimeout(item.timer);
    item.el.setAttribute('data-removed', 'true');
    this._layout();
    setTimeout(() => item.el.remove(), 260);
  }

  _layout() {
    let offset = 0;
    const gap = 10;
    this.toasts.forEach((item, index) => {
      const el = item.el;
      const h = el.offsetHeight || 44;
      el.style.setProperty('--index', String(index));
      el.style.setProperty('--offset', `${offset}px`);
      el.style.zIndex = String(100 - index);
      el.setAttribute('data-front', index === 0 ? 'true' : 'false');
      el.setAttribute('data-visible', index < 3 ? 'true' : 'false');
      offset += h + gap;
    });
  }
}

export const toast = new SonnerToaster();

/* ==================== 2. NumberFlow-Style Odometer Digits ==================== */

const REEL_HTML = '<span>0</span><span>1</span><span>2</span><span>3</span><span>4</span><span>5</span><span>6</span><span>7</span><span>8</span><span>9</span>';

export function renderNumberFlow(el, rawText) {
  if (!el) return;
  const text = String(rawText ?? '');
  if (el.dataset.nfValue === text) return;
  el.dataset.nfValue = text;
  el.setAttribute('aria-label', text);

  const chars = Array.from(text);
  const signature = chars.map((ch) => (ch >= '0' && ch <= '9' ? 'D' : ch)).join('');

  // Smooth in-place digit roll when character pattern matches
  if (el.dataset.nfSig === signature) {
    const reels = el.querySelectorAll('.nf-reel');
    let rIdx = 0;
    for (const ch of chars) {
      if (ch >= '0' && ch <= '9') {
        const reel = reels[rIdx++];
        if (reel) reel.style.setProperty('--nf-d', ch);
      }
    }
    return;
  }

  el.dataset.nfSig = signature;
  const frag = document.createDocumentFragment();
  const wrap = document.createElement('span');
  wrap.className = 'nf-wrap';
  wrap.setAttribute('aria-hidden', 'true');

  const newReels = [];
  for (const ch of chars) {
    if (ch >= '0' && ch <= '9') {
      const slot = document.createElement('span');
      slot.className = 'nf-digit';
      const reel = document.createElement('span');
      reel.className = 'nf-reel';
      reel.innerHTML = REEL_HTML;
      reel.style.setProperty('--nf-d', '0');
      slot.appendChild(reel);
      wrap.appendChild(slot);
      newReels.push([reel, ch]);
    } else {
      const sep = document.createElement('span');
      sep.className = 'nf-char';
      sep.textContent = ch;
      wrap.appendChild(sep);
    }
  }
  frag.appendChild(wrap);
  el.innerHTML = '';
  el.appendChild(frag);

  if (newReels.length) {
    requestAnimationFrame(() => {
      for (const [reel, d] of newReels) {
        reel.style.setProperty('--nf-d', d);
      }
    });
  }
}

/* ==================== 3. cmdk-Style Global Command Palette (Ctrl+K) ==================== */

export function createCommandPalette({ getItems }) {
  const backdrop = document.getElementById('cmdk-modal');
  const input = document.getElementById('cmdk-input');
  const listEl = document.getElementById('cmdk-list');
  if (!backdrop || !input || !listEl) {
    return { open() {}, close() {}, toggle() {}, isOpen: () => false };
  }

  let openState = false;
  let filtered = [];
  let selectedIdx = 0;

  function scoreMatch(item, query) {
    if (!query) return 1;
    const hay = `${item.title} ${item.subtitle || ''} ${item.group || ''} ${item.keywords || ''}`.toLowerCase();
    const tokens = query.toLowerCase().split(/\s+/).filter(Boolean);
    let score = 0;
    for (const tok of tokens) {
      const pos = hay.indexOf(tok);
      if (pos === -1) return 0;
      score += pos === 0 ? 12 : hay.startsWith(tok) ? 10 : 5;
      if (item.title.toLowerCase().includes(tok)) score += 6;
    }
    return score;
  }

  function render() {
    const q = (input.value || '').trim();
    const all = (typeof getItems === 'function' ? getItems() : []) || [];
    filtered = all
      .map((item) => ({ item, score: scoreMatch(item, q) }))
      .filter((x) => x.score > 0)
      .sort((a, b) => (q ? b.score - a.score : 0))
      .map((x) => x.item);

    if (selectedIdx >= filtered.length) selectedIdx = Math.max(0, filtered.length - 1);
    if (!filtered.length) {
      listEl.innerHTML = '<div class="cmdk-empty">无匹配命令</div>';
      return;
    }

    // Preserve group ordering
    const groups = [];
    const groupMap = new Map();
    filtered.forEach((it, flatIdx) => {
      const g = it.group || '快捷操作';
      if (!groupMap.has(g)) {
        const arr = [];
        groupMap.set(g, arr);
        groups.push([g, arr]);
      }
      groupMap.get(g).push({ it, flatIdx });
    });

    listEl.innerHTML = groups
      .map(
        ([gName, entries]) => `
          <div class="cmdk-group">
            <div class="cmdk-group-head">${esc(gName)}</div>
            ${entries
              .map(({ it, flatIdx }) => {
                const sel = flatIdx === selectedIdx;
                const dotCls = it.dot === 'running' ? 'running' : it.dot === 'idle' ? '' : null;
                const leading =
                  dotCls !== null
                    ? `<span class="pulse-dot sq-dot ${dotCls}"></span>`
                    : it.icon
                    ? `<span class="cmdk-item-icon">${it.icon}</span>`
                    : '';
                const right = it.badge
                  ? `<span class="cmdk-badge mono">${esc(it.badge)}</span>`
                  : it.shortcut
                  ? `<kbd class="cmdk-kbd mono">${esc(it.shortcut)}</kbd>`
                  : '';
                return `
                  <button class="cmdk-item" data-cmdk-idx="${flatIdx}" data-selected="${sel ? 'true' : 'false'}" type="button">
                    <span class="cmdk-item-left">
                      ${leading}
                      <span class="cmdk-item-title">${esc(it.title)}</span>
                      ${it.subtitle ? `<span class="cmdk-item-sub mono">${esc(it.subtitle)}</span>` : ''}
                    </span>
                    ${right}
                  </button>
                `;
              })
              .join('')}
          </div>
        `
      )
      .join('');

    const activeEl = listEl.querySelector('.cmdk-item[data-selected="true"]');
    if (activeEl) activeEl.scrollIntoView({ block: 'nearest' });
  }

  function runSelected(idx = selectedIdx) {
    const target = filtered[idx];
    if (!target) return;
    close();
    if (typeof target.action === 'function') {
      target.action();
    }
  }

  function open() {
    openState = true;
    selectedIdx = 0;
    input.value = '';
    backdrop.classList.remove('hidden');
    render();
    requestAnimationFrame(() => input.focus());
  }

  function close() {
    if (!openState) return;
    openState = false;
    backdrop.classList.add('hidden');
  }

  function toggle() {
    if (openState) close();
    else open();
  }

  input.addEventListener('input', () => {
    selectedIdx = 0;
    render();
  });

  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (filtered.length) {
        selectedIdx = (selectedIdx + 1) % filtered.length;
        render();
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (filtered.length) {
        selectedIdx = (selectedIdx - 1 + filtered.length) % filtered.length;
        render();
      }
    } else if (e.key === 'Enter') {
      e.preventDefault();
      runSelected();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      close();
    }
  });

  listEl.addEventListener('mousemove', (e) => {
    const btn = e.target.closest('.cmdk-item[data-cmdk-idx]');
    if (!btn) return;
    const idx = Number(btn.dataset.cmdkIdx);
    if (idx !== selectedIdx) {
      selectedIdx = idx;
      listEl.querySelectorAll('.cmdk-item').forEach((el) => {
        el.setAttribute('data-selected', Number(el.dataset.cmdkIdx) === selectedIdx ? 'true' : 'false');
      });
    }
  });

  listEl.addEventListener('click', (e) => {
    const btn = e.target.closest('.cmdk-item[data-cmdk-idx]');
    if (!btn) return;
    runSelected(Number(btn.dataset.cmdkIdx));
  });

  backdrop.addEventListener('click', (e) => {
    if (e.target === backdrop) close();
  });

  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      toggle();
    } else if (e.key === 'Escape' && openState) {
      e.preventDefault();
      close();
    }
  });

  return { open, close, toggle, isOpen: () => openState };
}

/* ==================== 4. Floating-UI-Style Collision Positioning ==================== */

export function positionFloating(anchor, floating, { offset = 8, padding = 10, align = 'end' } = {}) {
  if (!anchor || !floating) return;
  const aRect = anchor.getBoundingClientRect();
  const fRect = floating.getBoundingClientRect();
  if (!fRect.width || !fRect.height) return;

  const vw = window.innerWidth;
  const vh = window.innerHeight;

  let top = aRect.bottom + offset;
  let originY = 'top';
  if (top + fRect.height > vh - padding && aRect.top - offset - fRect.height >= padding) {
    top = aRect.top - offset - fRect.height;
    originY = 'bottom';
  } else {
    top = Math.max(padding, Math.min(vh - fRect.height - padding, top));
  }

  let left = align === 'center' ? aRect.left + (aRect.width - fRect.width) / 2 : aRect.right - fRect.width;
  if (align === 'start') left = aRect.left;
  left = Math.max(padding, Math.min(vw - fRect.width - padding, left));

  floating.style.position = 'fixed';
  floating.style.top = `${Math.round(top)}px`;
  floating.style.left = `${Math.round(left)}px`;
  floating.style.right = 'auto';
  floating.style.bottom = 'auto';
  floating.style.transformOrigin = `${originY} ${align === 'center' ? 'center' : align === 'start' ? 'left' : 'right'}`;
}

export function initFloatingTooltips() {
  document.querySelectorAll('.help-tip').forEach((tip) => {
    const pop = tip.querySelector('.help-popover');
    if (!pop) return;
    const place = () => positionFloating(tip, pop, { offset: 8, padding: 12, align: 'center' });
    tip.addEventListener('mouseenter', place);
    tip.addEventListener('focus', place);
  });
}

/* ==================== 5. Spring-Gliding Segmented Indicators ==================== */

export function syncSegmentedIndicators(root = document) {
  const segs = root.querySelectorAll('.segmented');
  segs.forEach((seg) => {
    const active = seg.querySelector('.seg-btn.active');
    let pill = seg.querySelector(':scope > .seg-indicator');
    if (!active || active.offsetWidth === 0 || active.offsetHeight === 0) {
      if (pill) pill.style.opacity = '0';
      return;
    }
    const x = active.offsetLeft;
    const y = active.offsetTop;
    const w = active.offsetWidth;
    const h = active.offsetHeight;
    if (!pill) {
      pill = document.createElement('span');
      pill.className = 'seg-indicator';
      pill.setAttribute('aria-hidden', 'true');
      seg.insertBefore(pill, seg.firstChild);
      // Set initial position without animating from 0px on first paint
      pill.style.transition = 'none';
      pill.style.top = `${y}px`;
      pill.style.height = `${h}px`;
      pill.style.width = `${w}px`;
      pill.style.transform = `translate3d(${x}px, 0, 0)`;
      pill.style.opacity = '1';
      void pill.offsetWidth;
      pill.style.transition = '';
      return;
    }
    pill.style.top = `${y}px`;
    pill.style.height = `${h}px`;
    pill.style.width = `${w}px`;
    pill.style.transform = `translate3d(${x}px, 0, 0)`;
    pill.style.opacity = '1';
  });
}

export function initSegmentedResizeSync() {
  let raf = 0;
  window.addEventListener('resize', () => {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => syncSegmentedIndicators());
  });
}
