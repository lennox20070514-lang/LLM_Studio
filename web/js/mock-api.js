// Local Mock Gateway — v2 (VRAM-aware Smart Modality + unified workstation keys + model catalog downloads)

const STORAGE_KEY = 'llm_station_mock_v3';
export const DEFAULT_DOWNLOAD_DIR = 'c:\\Lennox\\LLM_local\\data\\models';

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

export const MODEL_CATALOG = {
  llm: [
    { id: 'qwen3.5-4b', name: 'Qwen3.5-4B', vramGb: 3.1, estTps: 118, repo: 'unsloth/Qwen3.5-4B-GGUF', defaultCtx: 32768 },
    { id: 'qwen3-8b', name: 'Qwen3-8B', vramGb: 5.2, estTps: 84, repo: 'Qwen/Qwen3-8B-GGUF', defaultCtx: 32768 },
    { id: 'qwen3.5-27b', name: 'Qwen3.5-27B', vramGb: 16.5, estTps: 18, repo: 'unsloth/Qwen3.5-27B-GGUF', defaultCtx: 16384 }
  ],
  audio: [
    { id: 'cosyvoice-2', name: 'CosyVoice 2', vramGb: 3.2, estMetric: 'RTF 0.35', repo: 'FunAudioLLM/CosyVoice2-0.5B' },
    { id: 'fish-speech', name: 'Fish Speech 1.5', vramGb: 3.8, estMetric: 'RTF 0.40', repo: 'fishaudio/fish-speech-1.5' },
    { id: 'sensevoice', name: 'SenseVoice', vramGb: 1.4, estMetric: 'RTF 0.08', repo: 'FunAudioLLM/SenseVoiceSmall' }
  ],
  image: [
    { id: 'flux-schnell-fp8', name: 'FLUX.1 schnell', vramGb: 8.6, estMetric: '~5s / 张', repo: 'black-forest-labs/FLUX.1-schnell' },
    { id: 'qwen-image-q4', name: 'Qwen-Image', vramGb: 9.2, estMetric: '~8s / 张', repo: 'Qwen/Qwen-Image' }
  ],
  video: [
    { id: 'wan-2.2-5b', name: 'Wan 2.2 5B', vramGb: 9.8, estMetric: '~90s / 5s', repo: 'Wan-AI/Wan2.2-TI2V-5B' },
    { id: 'wan-2.1-14b-q4', name: 'Wan 2.1 14B', vramGb: 11.2, estMetric: '~6m / 5s', repo: 'Wan-AI/Wan2.1-T2V-14B' }
  ]
};

function defaultState() {
  return {
    hardware: {
      gpu: 'NVIDIA GeForce RTX 5070 Ti Laptop',
      vramTotalGb: 12.0,
      vramIdleGb: 0.8,
      ramGb: 32,
      driver: '591.86 · CUDA 13.1',
      runtime: 'llama.cpp b13435 (CUDA 13.5)'
    },
    downloadDir: DEFAULT_DOWNLOAD_DIR,
    gateway: {
      baseUrl: 'http://127.0.0.1:8787/v1',
      modelAlias: 'local',
      allowLan: false
    },
    smartModality: true,
    activeMirror: 'modelscope',
    mirrors: [
      { id: 'modelscope', name: 'ModelScope 魔搭', url: 'https://modelscope.cn', latencyMs: 32 },
      { id: 'hf-mirror', name: 'HF-Mirror 国内镜像', url: 'https://hf-mirror.com', latencyMs: 88 },
      { id: 'huggingface', name: 'Hugging Face 官方', url: 'https://huggingface.co', latencyMs: 210 }
    ],
    runningModelIds: ['qwen3.5-9b'],
    activeConfig: {
      ctxSize: 32768,
      thinking: false
    },
    benchmarks: {
      'qwen3.5-9b': { genTps: 76.4, prefillTps: 1420, ttftMs: 118 }
    },
    models: [
      {
        id: 'qwen3.5-9b',
        category: 'llm',
        name: 'Qwen3.5-9B',
        vramGb: 5.8,
        defaultCtx: 32768,
        estTps: 75,
        measuredTps: 76.4,
        tokens: 1842000,
        cacheHit: 0.64
      },
      {
        id: 'qwen3-14b',
        category: 'llm',
        name: 'Qwen3-14B',
        vramGb: 8.9,
        defaultCtx: 16384,
        estTps: 45,
        measuredTps: null,
        tokens: 965000,
        cacheHit: 0.58
      }
    ],
    keys: [
      {
        id: 'k-1',
        name: '本地 Harness',
        secret: 'sk-local-' + randChars(24),
        enabled: true,
        requests: 428,
        tokens: 2145000,
        createdAt: '2026-12-19'
      },
      {
        id: 'k-2',
        name: '终端 CLI',
        secret: 'sk-local-' + randChars(24),
        enabled: true,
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
    // ignore
  }
}

export function estimateModelVram(model, ctxSize) {
  if (model.category !== 'llm') return model.vramGb;
  const ctx = ctxSize || model.defaultCtx || 16384;
  const kvGb = (model.vramGb > 7.5 ? 0.95 : 0.55) * (ctx / 16384);
  return Number((model.vramGb + kvGb).toFixed(1));
}

function calcTotalVramGb() {
  let used = state.hardware.vramIdleGb;
  for (const id of state.runningModelIds) {
    const m = state.models.find((x) => x.id === id);
    if (m) used += estimateModelVram(m, state.activeConfig.ctxSize);
  }
  return Number(Math.min(state.hardware.vramTotalGb, used).toFixed(1));
}

export const mockApi = {
  async getSnapshot() {
    return structuredClone({
      ...state,
      vramUsedGb: calcTotalVramGb()
    });
  },

  async startModel(modelId) {
    await wait(460);
    const target = state.models.find((m) => m.id === modelId);
    if (!target) throw new Error('模型不存在');
    if (state.runningModelIds.includes(modelId)) {
      return { swapped: [], snapshot: await this.getSnapshot() };
    }

    const nextCtx = target.category === 'llm' ? target.defaultCtx : state.activeConfig.ctxSize;
    const needed = estimateModelVram(target, nextCtx);
    const capacity = state.hardware.vramTotalGb - state.hardware.vramIdleGb;
    const swapped = [];

    // Same-category LLM replacement first (only one LLM active at a time by default)
    let remainingIds = [...state.runningModelIds];
    if (target.category === 'llm') {
      remainingIds = remainingIds.filter((id) => {
        const m = state.models.find((x) => x.id === id);
        if (m && m.category === 'llm') {
          swapped.push(m.name);
          return false;
        }
        return true;
      });
    }

    const sumVram = (ids) =>
      ids.reduce((acc, id) => {
        const m = state.models.find((x) => x.id === id);
        return acc + (m ? estimateModelVram(m, nextCtx) : 0);
      }, 0);

    // Check if target fits alongside remaining running models
    if (sumVram(remainingIds) + needed > capacity) {
      if (!state.smartModality) {
        throw new Error('显存不足，请先停止其他模型或开启「智能模态」');
      }
      // Smart modality: unload running models until enough VRAM is freed
      while (remainingIds.length > 0 && sumVram(remainingIds) + needed > capacity) {
        const dropId = remainingIds.shift();
        const dropModel = state.models.find((x) => x.id === dropId);
        if (dropModel) swapped.push(dropModel.name);
      }
    }

    state.runningModelIds = [...remainingIds, target.id];
    if (target.category === 'llm') {
      state.activeConfig.ctxSize = target.defaultCtx;
    }
    persist();
    return { swapped, snapshot: await this.getSnapshot() };
  },

  async stopModel(modelId) {
    await wait(220);
    if (modelId) {
      state.runningModelIds = state.runningModelIds.filter((id) => id !== modelId);
    } else {
      state.runningModelIds = [];
    }
    persist();
    return this.getSnapshot();
  },

  async updateContext(ctxSize) {
    await wait(380);
    state.activeConfig.ctxSize = ctxSize;
    persist();
    return this.getSnapshot();
  },

  async toggleThinking(enabled) {
    await wait(60);
    state.activeConfig.thinking = enabled;
    persist();
    return this.getSnapshot();
  },

  async toggleSmartModality(enabled) {
    await wait(60);
    state.smartModality = enabled;
    persist();
    return this.getSnapshot();
  },

  async runBenchmark(onTick) {
    const activeLlm = state.models.find(
      (m) => m.category === 'llm' && state.runningModelIds.includes(m.id)
    );
    if (!activeLlm) throw new Error('请先启用一个语言模型');

    const base = activeLlm.estTps || 60;
    const targetGen = base + (Math.random() - 0.35) * 6;
    const targetPrefill = Math.round(base * 18 + Math.random() * 140);
    const targetTtft = Math.round((11000 / base) + Math.random() * 25);

    for (let step = 1; step <= 7; step++) {
      await wait(130);
      const jitter = (Math.random() - 0.5) * 3;
      const cur = Number(Math.max(5, targetGen * (0.75 + 0.25 * (step / 7)) + jitter).toFixed(1));
      if (onTick) onTick(cur);
    }

    const result = {
      genTps: Number(targetGen.toFixed(1)),
      prefillTps: targetPrefill,
      ttftMs: targetTtft
    };
    state.benchmarks[activeLlm.id] = result;
    // Update model's real measured average speed
    activeLlm.measuredTps = activeLlm.measuredTps
      ? Number(((activeLlm.measuredTps * 0.6) + (result.genTps * 0.4)).toFixed(1))
      : result.genTps;
    persist();
    return { result, snapshot: await this.getSnapshot() };
  },

  async downloadModel(category, item, onProgress) {
    for (let p = 15; p <= 100; p += 17) {
      await wait(110);
      if (onProgress) onProgress(Math.min(100, p));
    }
    if (!state.models.some((m) => m.id === item.id)) {
      state.models.push({
        id: item.id,
        category,
        name: item.name,
        vramGb: item.vramGb,
        defaultCtx: item.defaultCtx || 16384,
        estTps: item.estTps || null,
        estMetric: item.estMetric || null,
        measuredTps: null,
        tokens: 0,
        cacheHit: 0
      });
      persist();
    }
    return this.getSnapshot();
  },

  async updateGatewaySettings(patch) {
    await wait(60);
    Object.assign(state.gateway, patch);
    persist();
    return this.getSnapshot();
  },

  async createKey(name) {
    await wait(90);
    const idx = state.keys.length + 1;
    const item = {
      id: 'k-' + Date.now(),
      name: (name || '').trim() || `Workstation-${idx}`,
      secret: 'sk-local-' + randChars(24),
      enabled: true,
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

  async updateDownloadDir(dir) {
    await wait(60);
    state.downloadDir = (dir || '').trim() || DEFAULT_DOWNLOAD_DIR;
    persist();
    return this.getSnapshot();
  },

  async simulateRequest() {
    await wait(120);
    const m =
      state.models.find((x) => x.category === 'llm' && state.runningModelIds.includes(x.id)) ||
      state.models.find((x) => x.category === 'llm');
    const input = 900 + Math.floor(Math.random() * 1800);
    const cache = Math.floor(input * (0.45 + Math.random() * 0.4));
    const output = 320 + Math.floor(Math.random() * 900);
    const total = input + cache + output;

    const todayCell = state.dailySeries[state.dailySeries.length - 1];
    todayCell.input += input;
    todayCell.cache += cache;
    todayCell.output += output;
    todayCell.requests += 1;
    const realTps = m ? Number(((m.measuredTps || m.estTps || 65) + (Math.random() - 0.5) * 3).toFixed(1)) : 70;
    todayCell.avgTps = realTps;

    if (m) {
      m.tokens += total;
      m.measuredTps = m.measuredTps
        ? Number(((m.measuredTps * 0.7) + (realTps * 0.3)).toFixed(1))
        : realTps;
    }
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
