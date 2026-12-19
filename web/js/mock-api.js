// Local Mock Gateway — mirrors docs/ARCHITECTURE.md API contract.
// When switching to the real backend, replace calls in app.js with fetch('/api/...') and remove this file.

const STORAGE_KEY = 'llm_station_mock_v1';

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function randChars(len = 24) {
  const alphabet = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
  let out = '';
  for (let i = 0; i < len; i++) {
    out += alphabet[Math.floor(Math.random() * alphabet.length)];
  }
  return out;
}

function buildInitialDailySeries() {
  // Deterministic 52*7 = 364 days ending today
  const days = [];
  const today = new Date();
  let seed = 20261219;
  const nextRand = () => {
    seed = (seed * 1664525 + 1013904223) % 4294967296;
    return seed / 4294967296;
  };

  for (let i = 363; i >= 0; i--) {
    const d = new Date(today);
    d.setDate(today.getDate() - i);
    const iso = d.toISOString().slice(0, 10);
    // Concentrate realistic local usage in recent 90 days + occasional earlier bursts
    const recentBoost = i < 45 ? 0.82 : i < 120 ? 0.45 : 0.18;
    const active = nextRand() < recentBoost;
    if (!active) {
      days.push({ date: iso, input: 0, cache: 0, output: 0, requests: 0, avgTps: 0 });
      continue;
    }
    const base = Math.floor((0.3 + nextRand() * 2.2) * (i < 14 ? 42000 : 24000));
    const cacheRatio = 0.35 + nextRand() * 0.45;
    const cache = Math.floor(base * cacheRatio);
    const input = Math.floor(base * (1 - cacheRatio));
    const output = Math.floor(base * (0.22 + nextRand() * 0.28));
    const requests = Math.max(1, Math.floor((input + output) / 1400));
    const avgTps = Number((46 + nextRand() * 34).toFixed(1));
    days.push({ date: iso, input, cache, output, requests, avgTps });
  }
  return days;
}

function defaultState() {
  return {
    hardware: {
      gpu: 'NVIDIA GeForce RTX 5070 Ti Laptop',
      vramTotalGb: 12.0,
      vramIdleGb: 0.8,
      ramGb: 32,
      driver: '591.86 · CUDA 13.1',
      runtime: 'llama.cpp b13435 (CUDA 13.5)',
      dataDir: 'c:\\Lennox\\LLM_local\\data'
    },
    gateway: {
      baseUrl: 'http://127.0.0.1:8787/v1',
      modelAlias: 'local',
      requireAuth: true,
      allowLan: false
    },
    activeMirror: 'modelscope',
    mirrors: [
      { id: 'modelscope', name: 'ModelScope 魔搭', url: 'https://modelscope.cn', latencyMs: 32 },
      { id: 'hf-mirror', name: 'HF-Mirror 国内镜像', url: 'https://hf-mirror.com', latencyMs: 88 },
      { id: 'huggingface', name: 'Hugging Face 官方', url: 'https://huggingface.co', latencyMs: 210 }
    ],
    activeModelId: 'qwen3.5-9b',
    activeConfig: {
      ctxSize: 32768,
      thinking: false
    },
    benchmarks: {
      'qwen3.5-9b': { genTps: 76.4, prefillTps: 1420, ttftMs: 118 },
      'qwen3-14b': { genTps: 45.8, prefillTps: 890, ttftMs: 186 }
    },
    models: [
      {
        id: 'qwen3.5-9b',
        name: 'Qwen3.5-9B',
        quant: 'UD-Q4_K_XL',
        sizeGb: 5.56,
        baseVramGb: 5.8,
        fit: 'good',
        fitLabel: '显存充裕',
        file: 'Qwen3.5-9B-UD-Q4_K_XL.gguf',
        defaultCtx: 32768,
        tokens: 1842000,
        cacheHit: 0.64,
        avgTps: 75.2
      },
      {
        id: 'qwen3-14b',
        name: 'Qwen3-14B',
        quant: 'UD-Q4_K_XL',
        sizeGb: 8.53,
        baseVramGb: 8.9,
        fit: 'tight',
        fitLabel: '12GB 甜点上限',
        file: 'Qwen3-14B-UD-Q4_K_XL.gguf',
        defaultCtx: 16384,
        tokens: 965000,
        cacheHit: 0.58,
        avgTps: 45.4
      }
    ],
    keys: [
      {
        id: 'k-1',
        name: '本地 Harness',
        secret: 'sk-local-' + randChars(24),
        enabled: true,
        scopes: ['llm'],
        requests: 428,
        tokens: 2145000,
        createdAt: '2026-12-19'
      },
      {
        id: 'k-2',
        name: '终端 CLI',
        secret: 'sk-local-' + randChars(24),
        enabled: true,
        scopes: ['llm'],
        requests: 96,
        tokens: 662000,
        createdAt: '2026-12-19'
      }
    ],
    dailySeries: buildInitialDailySeries()
  };
}

function loadState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return defaultState();
    return JSON.parse(raw);
  } catch {
    return defaultState();
  }
}

let state = loadState();

function persist() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // ignore storage errors
  }
}

function calcVramGb() {
  if (!state.activeModelId) return state.hardware.vramIdleGb;
  const m = state.models.find((x) => x.id === state.activeModelId);
  if (!m) return state.hardware.vramIdleGb;
  // Approximate KV cache footprint with Q8_0 quantization
  const ctxFactor = state.activeConfig.ctxSize / 16384;
  const kvGb = (m.id === 'qwen3-14b' ? 0.95 : 0.55) * ctxFactor;
  return Math.min(state.hardware.vramTotalGb - 0.2, Number((state.hardware.vramIdleGb + m.baseVramGb + kvGb).toFixed(1)));
}

export const mockApi = {
  async getSnapshot() {
    return structuredClone({
      ...state,
      vramUsedGb: calcVramGb()
    });
  },

  async startModel(modelId) {
    await wait(520);
    const target = state.models.find((m) => m.id === modelId);
    if (!target) throw new Error('Model not found');
    state.activeModelId = target.id;
    state.activeConfig.ctxSize = target.defaultCtx;
    persist();
    return this.getSnapshot();
  },

  async stopModel() {
    await wait(240);
    state.activeModelId = null;
    persist();
    return this.getSnapshot();
  },

  async updateContext(ctxSize) {
    await wait(420);
    state.activeConfig.ctxSize = ctxSize;
    persist();
    return this.getSnapshot();
  },

  async toggleThinking(enabled) {
    // 0-second hot toggle via gateway chat_template_kwargs
    await wait(60);
    state.activeConfig.thinking = enabled;
    persist();
    return this.getSnapshot();
  },

  async runBenchmark(onTick) {
    if (!state.activeModelId) throw new Error('请先启动一个模型');
    const is14b = state.activeModelId === 'qwen3-14b';
    const targetGen = (is14b ? 44 : 74) + Math.random() * 5.5;
    const targetPrefill = Math.round((is14b ? 860 : 1380) + Math.random() * 140);
    const targetTtft = Math.round((is14b ? 175 : 108) + Math.random() * 26);

    for (let step = 1; step <= 8; step++) {
      await wait(140);
      const jitter = (Math.random() - 0.5) * 3.2;
      const cur = Number(Math.max(10, (targetGen * (0.72 + 0.28 * (step / 8))) + jitter).toFixed(1));
      if (onTick) onTick(cur);
    }

    const result = {
      genTps: Number(targetGen.toFixed(1)),
      prefillTps: targetPrefill,
      ttftMs: targetTtft
    };
    state.benchmarks[state.activeModelId] = result;
    const m = state.models.find((x) => x.id === state.activeModelId);
    if (m) m.avgTps = result.genTps;
    persist();
    return { result, snapshot: await this.getSnapshot() };
  },

  async updateGatewaySettings(patch) {
    await wait(60);
    Object.assign(state.gateway, patch);
    persist();
    return this.getSnapshot();
  },

  async createKey(name, scopes) {
    await wait(100);
    const idx = state.keys.length + 1;
    const item = {
      id: 'k-' + Date.now(),
      name: (name || '').trim() || `Harness-${idx}`,
      secret: 'sk-local-' + randChars(24),
      enabled: true,
      scopes: scopes.length ? scopes : ['llm'],
      requests: 0,
      tokens: 0,
      createdAt: new Date().toISOString().slice(0, 10)
    };
    state.keys.unshift(item);
    persist();
    return { key: item, snapshot: await this.getSnapshot() };
  },

  async toggleKey(id) {
    await wait(60);
    const k = state.keys.find((x) => x.id === id);
    if (k) k.enabled = !k.enabled;
    persist();
    return this.getSnapshot();
  },

  async regenerateKey(id) {
    await wait(80);
    const k = state.keys.find((x) => x.id === id);
    if (k) k.secret = 'sk-local-' + randChars(24);
    persist();
    return { key: k, snapshot: await this.getSnapshot() };
  },

  async deleteKey(id) {
    await wait(80);
    state.keys = state.keys.filter((x) => x.id !== id);
    persist();
    return this.getSnapshot();
  },

  async setMirror(id) {
    await wait(80);
    state.activeMirror = id;
    persist();
    return this.getSnapshot();
  },

  async simulateRequest() {
    await wait(140);
    const m = state.models.find((x) => x.id === (state.activeModelId || 'qwen3.5-9b'));
    const input = 900 + Math.floor(Math.random() * 1800);
    const cache = Math.floor(input * (0.45 + Math.random() * 0.4));
    const output = 320 + Math.floor(Math.random() * 900);
    const total = input + cache + output;

    const todayCell = state.dailySeries[state.dailySeries.length - 1];
    todayCell.input += input;
    todayCell.cache += cache;
    todayCell.output += output;
    todayCell.requests += 1;
    todayCell.avgTps = m ? m.avgTps : 72.0;

    if (m) m.tokens += total;
    const activeKey = state.keys.find((k) => k.enabled);
    if (activeKey) {
      activeKey.requests += 1;
      activeKey.tokens += total;
    }
    persist();
    return { total, snapshot: await this.getSnapshot() };
  },

  async reset() {
    state = defaultState();
    persist();
    return this.getSnapshot();
  }
};
