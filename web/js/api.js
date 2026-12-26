// Real HTTP API adapter for LLM Station backend (same-origin on :8787)

async function request(path, options = {}, timeoutMs = 15000) {
  const ctrl = timeoutMs > 0 && !options.signal ? new AbortController() : null;
  const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
  let res;
  try {
    res = await fetch(path, {
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
      ...(ctrl ? { signal: ctrl.signal } : {}),
      ...options
    });
  } catch (err) {
    if (err && err.name === 'AbortError') {
      throw new Error('本地服务响应超时，请稍后重试');
    }
    throw err;
  } finally {
    if (timer) clearTimeout(timer);
  }
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const msg =
      (data && (typeof data.detail === 'string' ? data.detail : data.detail?.error?.message)) ||
      `请求失败 (${res.status})`;
    throw new Error(msg);
  }
  return data;
}

export function estimateModelVram(model, ctxSize) {
  if (model.category !== 'llm') return model.vramGb;
  const ctx = ctxSize || model.defaultCtx || 16384;
  const kvGb = (model.vramGb > 7.5 ? 0.95 : 0.55) * (ctx / 16384);
  return Number((model.vramGb + kvGb).toFixed(1));
}

export const api = {
  getSnapshot() {
    return request('/api/snapshot');
  },

  getTelemetry() {
    return request('/api/telemetry', {}, 4500);
  },

  startModel(modelId) {
    return request(
      '/api/models/start',
      {
        method: 'POST',
        body: JSON.stringify({ modelId })
      },
      0
    );
  },

  async stopModel(category = 'all', modelId = null) {
    const res = await request('/api/models/stop', {
      method: 'POST',
      body: JSON.stringify({ category, modelId })
    });
    return res.snapshot;
  },

  async updateContext(ctxSize) {
    const res = await request(
      '/api/models/context',
      {
        method: 'POST',
        body: JSON.stringify({ ctxSize })
      },
      0
    );
    return res.snapshot;
  },

  async toggleThinking(enabled) {
    const res = await request('/api/models/thinking', {
      method: 'POST',
      body: JSON.stringify({ enabled })
    });
    return res.snapshot;
  },

  async toggleSmartModality(enabled) {
    const res = await request('/api/settings', {
      method: 'POST',
      body: JSON.stringify({ smartModality: enabled })
    });
    return res.snapshot;
  },

  runBenchmark() {
    return request('/api/models/benchmark', { method: 'POST' }, 0);
  },

  downloadModel(category, item) {
    return request('/api/models/download', {
      method: 'POST',
      body: JSON.stringify({
        category,
        catalogId: item.id,
        modelId: item.id,
        name: item.name || item.id,
        repo: item.repo || null,
        file: item.file || null
      })
    });
  },

  deleteModel(modelId) {
    return request(`/api/models/${encodeURIComponent(modelId)}`, {
      method: 'DELETE'
    });
  },

  pauseDownload(taskId) {
    return request(`/api/downloads/${encodeURIComponent(taskId)}/pause`, {
      method: 'POST'
    });
  },

  resumeDownload(taskId) {
    return request(`/api/downloads/${encodeURIComponent(taskId)}/resume`, {
      method: 'POST'
    });
  },

  cancelDownload(taskId) {
    return request(`/api/downloads/${encodeURIComponent(taskId)}/cancel`, {
      method: 'POST'
    });
  },

  getModelQuants(repo) {
    const params = new URLSearchParams({ repo });
    return request(`/api/models/quants?${params.toString()}`);
  },

  scanLocalModels(path, category = 'llm') {
    return request('/api/models/local-scan', {
      method: 'POST',
      body: JSON.stringify({ path, category })
    });
  },

  importLocalModels(items) {
    return request('/api/models/local-import', {
      method: 'POST',
      body: JSON.stringify({ items })
    });
  },

  openDir(target = 'models', path = null) {
    return request('/api/system/open-dir', {
      method: 'POST',
      body: JSON.stringify({ target, path })
    });
  },

  async toggleMinimizeToTray(enabled) {
    const res = await request('/api/settings', {
      method: 'POST',
      body: JSON.stringify({ minimizeToTray: enabled })
    });
    return res.snapshot;
  },

  clearDownloads() {
    return request('/api/downloads/clear', { method: 'POST' });
  },

  checkUpdate() {
    return request('/api/update/check', { method: 'POST' });
  },

  applyUpdate() {
    return request('/api/update/apply', { method: 'POST' });
  },

  searchModels(q, category, offset = 0, limit = 15) {
    const params = new URLSearchParams({
      q: q || '',
      category: category || 'llm',
      offset: String(offset),
      limit: String(limit)
    });
    return request(`/api/models/search?${params.toString()}`);
  },

  pingMirrors() {
    return request('/api/mirrors/ping', { method: 'POST' });
  },

  installRuntime(backend) {
    return request('/api/runtime/install', {
      method: 'POST',
      body: JSON.stringify({ backend: backend || null })
    });
  },

  installSdRuntime(backend) {
    return request('/api/sd-runtime/install', {
      method: 'POST',
      body: JSON.stringify({ backend: backend || null })
    });
  },

  installAudioRuntime(backend) {
    return request('/api/audio-runtime/install', {
      method: 'POST',
      body: JSON.stringify({ backend: backend || null })
    });
  },

  generateImage({ prompt, size, init_image = null, ref_images = null, strength = null }) {
    return request(
      '/api/images/generate',
      {
        method: 'POST',
        body: JSON.stringify({ prompt, size, init_image, ref_images, strength })
      },
      0
    );
  },

  generateVideo({ prompt, video_frames, init_image = null }) {
    return request(
      '/api/videos/generate',
      {
        method: 'POST',
        body: JSON.stringify({ prompt, video_frames, init_image })
      },
      0
    );
  },

  synthesizeSpeech({ text, sid = 0, speed = 1.0 }) {
    return request(
      '/api/audio/speech',
      {
        method: 'POST',
        body: JSON.stringify({ input: text, sid, speed })
      },
      0
    );
  },

  async transcribeAudio(file) {
    const fd = new FormData();
    fd.append('file', file, file.name || 'audio.wav');
    const res = await fetch('/api/audio/transcribe', {
      method: 'POST',
      body: fd
    });
    const text = await res.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = null;
    }
    if (!res.ok) {
      const msg =
        (data && (typeof data.detail === 'string' ? data.detail : data.detail?.error?.message)) ||
        `识别失败 (${res.status})`;
      throw new Error(msg);
    }
    return data;
  },

  async updateGatewaySettings(patch) {
    const res = await request('/api/settings', {
      method: 'POST',
      body: JSON.stringify(patch)
    });
    return res.snapshot;
  },

  createKey(name) {
    return request('/api/keys', {
      method: 'POST',
      body: JSON.stringify({ name })
    });
  },

  async toggleKey(id) {
    const res = await request(`/api/keys/${encodeURIComponent(id)}/toggle`, {
      method: 'POST'
    });
    return res.snapshot;
  },

  async renameKey(id, name) {
    const res = await request(`/api/keys/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ name })
    });
    return res.snapshot;
  },

  async deleteKey(id) {
    const res = await request(`/api/keys/${encodeURIComponent(id)}`, {
      method: 'DELETE'
    });
    return res.snapshot;
  },

  async setMirror(activeMirror) {
    const res = await request('/api/settings', {
      method: 'POST',
      body: JSON.stringify({ activeMirror })
    });
    return res.snapshot;
  },

  async updateDownloadDir(downloadDir) {
    const res = await request('/api/settings', {
      method: 'POST',
      body: JSON.stringify({ downloadDir })
    });
    return res.snapshot;
  },

  async updateTheme(themePatch) {
    const res = await request('/api/settings', {
      method: 'POST',
      body: JSON.stringify(themePatch)
    });
    return res.snapshot;
  },

  async submitSponsorAction(action) {
    const res = await request('/api/settings/sponsor', {
      method: 'POST',
      body: JSON.stringify({ action })
    });
    return res.snapshot;
  }
};
