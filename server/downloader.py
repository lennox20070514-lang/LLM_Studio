"""Curated catalog, live mirror ping, comprehensive VRAM-aware multi-modal search & cancelable downloader."""

from __future__ import annotations

import concurrent.futures
import math
import re
import shutil
import tarfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import httpx

from server.audio_runtime import AUDIO_BUNDLES
from server.sd_runtime import IMAGE_BUNDLES, VIDEO_BUNDLES, resolve_bundle_file_path
from server.version import APP_VERSION

USER_AGENT = f"LLM-Studio/{APP_VERSION}"

TRUSTED_AUTHORS = {
    "qwen",
    "unsloth",
    "bartowski",
    "ggml-org",
    "deepseek-ai",
    "google",
    "microsoft",
    "thudm",
    "zai-org",
    "meta-llama",
    "mistralai",
    "lmstudio-community",
    "mradermacher",
    "quantstack",
    "black-forest-labs",
    "stabilityai",
    "wan-ai",
    "tencent",
    "lightricks",
    "comfy-org",
    "funaudiollm",
    "fishaudio",
    "hexgrad",
    "openai",
    "systran",
    "swivid",
    "alibaba-pai",
}

CN_QUERY_ALIASES: dict[str, str] = {
    "千问": "qwen",
    "通义": "qwen",
    "通义千问": "qwen",
    "深度求索": "deepseek",
    "智谱": "glm",
    "清言": "glm",
    "羊驼": "llama",
    "谷歌": "gemma",
    "微软": "phi",
    "混元": "hunyuan",
    "万相": "wan",
    "通义万相": "wan",
    "书生": "internlm",
    "百川": "baichuan",
    "月之暗面": "kimi",
    "豆包": "doubao",
    "可灵": "kling",
    "语音": "tts",
    "生图": "flux",
    "视频": "wan",
}

MIRROR_DEFS = [
    {"id": "modelscope", "name": "ModelScope 魔搭", "url": "https://modelscope.cn"},
    {"id": "hf-mirror", "name": "HF-Mirror 国内镜像", "url": "https://hf-mirror.com"},
    {"id": "huggingface", "name": "Hugging Face 官方", "url": "https://huggingface.co"},
]

MODEL_CATALOG: dict[str, list[dict[str, Any]]] = {
    "llm": [
        {
            "id": "qwen3.5-9b",
            "name": "Qwen3.5-9B",
            "vramGb": 6.4,
            "sizeGb": 5.56,
            "estTps": 75,
            "repo": "unsloth/Qwen3.5-9B-GGUF",
            "file": "Qwen3.5-9B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3-14b",
            "name": "Qwen3-14B",
            "vramGb": 9.8,
            "sizeGb": 8.53,
            "estTps": 45,
            "repo": "unsloth/Qwen3-14B-GGUF",
            "file": "Qwen3-14B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3.5-4b",
            "name": "Qwen3.5-4B",
            "vramGb": 3.4,
            "sizeGb": 2.71,
            "estTps": 118,
            "repo": "unsloth/Qwen3.5-4B-GGUF",
            "file": "Qwen3.5-4B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3-8b",
            "name": "Qwen3-8B",
            "vramGb": 5.5,
            "sizeGb": 4.68,
            "estTps": 82,
            "repo": "Qwen/Qwen3-8B-GGUF",
            "file": "Qwen3-8B-Q4_K_M.gguf",
        },
        {
            "id": "qwen3-4b",
            "name": "Qwen3-4B",
            "vramGb": 3.0,
            "sizeGb": 2.33,
            "estTps": 122,
            "repo": "Qwen/Qwen3-4B-GGUF",
            "file": "Qwen3-4B-Q4_K_M.gguf",
        },
        {
            "id": "qwen2.5-coder-7b",
            "name": "Qwen2.5-Coder-7B",
            "vramGb": 5.2,
            "sizeGb": 4.36,
            "estTps": 86,
            "repo": "bartowski/Qwen2.5-Coder-7B-Instruct-GGUF",
            "file": "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf",
        },
        {
            "id": "qwen2.5-coder-14b",
            "name": "Qwen2.5-Coder-14B",
            "vramGb": 9.2,
            "sizeGb": 8.37,
            "estTps": 46,
            "repo": "bartowski/Qwen2.5-Coder-14B-Instruct-GGUF",
            "file": "Qwen2.5-Coder-14B-Instruct-Q4_K_M.gguf",
        },
        {
            "id": "deepseek-r1-0528-qwen3-8b",
            "name": "DeepSeek-R1-0528-Qwen3-8B",
            "vramGb": 5.6,
            "sizeGb": 4.77,
            "estTps": 80,
            "repo": "unsloth/DeepSeek-R1-0528-Qwen3-8B-GGUF",
            "file": "DeepSeek-R1-0528-Qwen3-8B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "deepseek-r1-7b",
            "name": "DeepSeek-R1-Qwen-7B",
            "vramGb": 5.1,
            "sizeGb": 4.36,
            "estTps": 86,
            "repo": "unsloth/DeepSeek-R1-Distill-Qwen-7B-GGUF",
            "file": "DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf",
        },
        {
            "id": "deepseek-r1-14b",
            "name": "DeepSeek-R1-Qwen-14B",
            "vramGb": 9.6,
            "sizeGb": 8.37,
            "estTps": 46,
            "repo": "unsloth/DeepSeek-R1-Distill-Qwen-14B-GGUF",
            "file": "DeepSeek-R1-Distill-Qwen-14B-Q4_K_M.gguf",
        },
        {
            "id": "llama-3.1-8b",
            "name": "Llama-3.1-8B-Instruct",
            "vramGb": 5.4,
            "sizeGb": 4.58,
            "estTps": 84,
            "repo": "bartowski/Meta-Llama-3.1-8B-Instruct-GGUF",
            "file": "Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf",
        },
        {
            "id": "llama-3.2-3b",
            "name": "Llama-3.2-3B-Instruct",
            "vramGb": 2.7,
            "sizeGb": 1.88,
            "estTps": 135,
            "repo": "bartowski/Llama-3.2-3B-Instruct-GGUF",
            "file": "Llama-3.2-3B-Instruct-Q4_K_M.gguf",
        },
        {
            "id": "gemma-3-4b",
            "name": "Gemma 3 4B",
            "vramGb": 3.1,
            "sizeGb": 2.37,
            "estTps": 120,
            "repo": "unsloth/gemma-3-4b-it-GGUF",
            "file": "gemma-3-4b-it-UD-Q4_K_XL.gguf",
        },
        {
            "id": "gemma-3-12b",
            "name": "Gemma 3 12B",
            "vramGb": 7.9,
            "sizeGb": 6.92,
            "estTps": 55,
            "repo": "unsloth/gemma-3-12b-it-GGUF",
            "file": "gemma-3-12b-it-UD-Q4_K_XL.gguf",
        },
        {
            "id": "ministral-3-8b",
            "name": "Ministral-3-8B-Instruct",
            "vramGb": 5.7,
            "sizeGb": 4.84,
            "estTps": 80,
            "repo": "mistralai/Ministral-3-8B-Instruct-2512-GGUF",
            "file": "Ministral-3-8B-Instruct-2512-Q4_K_M.gguf",
        },
        {
            "id": "phi-4-mini",
            "name": "Phi-4 Mini",
            "vramGb": 3.0,
            "sizeGb": 2.32,
            "estTps": 124,
            "repo": "unsloth/Phi-4-mini-instruct-GGUF",
            "file": "Phi-4-mini-instruct-Q4_K_M.gguf",
        },
        {
            "id": "glm-4.7-flash",
            "name": "GLM-4.7-Flash",
            "vramGb": 17.2,
            "sizeGb": 16.32,
            "estTps": 34,
            "repo": "unsloth/GLM-4.7-Flash-GGUF",
            "file": "GLM-4.7-Flash-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3-coder-30b-a3b",
            "name": "Qwen3-Coder-30B-A3B",
            "vramGb": 17.3,
            "sizeGb": 16.45,
            "estTps": 32,
            "repo": "unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF",
            "file": "Qwen3-Coder-30B-A3B-Instruct-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3-30b-a3b",
            "name": "Qwen3-30B-A3B",
            "vramGb": 17.5,
            "sizeGb": 16.5,
            "estTps": 28,
            "repo": "unsloth/Qwen3-30B-A3B-GGUF",
            "file": "Qwen3-30B-A3B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3.5-27b",
            "name": "Qwen3.5-27B",
            "vramGb": 17.4,
            "sizeGb": 16.41,
            "estTps": 20,
            "repo": "unsloth/Qwen3.5-27B-GGUF",
            "file": "Qwen3.5-27B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3.5-2b",
            "name": "Qwen3.5-2B",
            "vramGb": 2.0,
            "sizeGb": 1.25,
            "estTps": 155,
            "repo": "unsloth/Qwen3.5-2B-GGUF",
            "file": "Qwen3.5-2B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3.5-0.8b",
            "name": "Qwen3.5-0.8B 超轻",
            "vramGb": 1.1,
            "sizeGb": 0.52,
            "estTps": 210,
            "repo": "unsloth/Qwen3.5-0.8B-GGUF",
            "file": "Qwen3.5-0.8B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3-1.7b",
            "name": "Qwen3-1.7B",
            "vramGb": 1.8,
            "sizeGb": 1.06,
            "estTps": 165,
            "repo": "unsloth/Qwen3-1.7B-GGUF",
            "file": "Qwen3-1.7B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3-32b",
            "name": "Qwen3-32B 旗舰",
            "vramGb": 19.8,
            "sizeGb": 18.65,
            "estTps": 22,
            "repo": "unsloth/Qwen3-32B-GGUF",
            "file": "Qwen3-32B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwq-32b",
            "name": "QwQ-32B 强推理",
            "vramGb": 19.8,
            "sizeGb": 18.68,
            "estTps": 22,
            "repo": "unsloth/QwQ-32B-GGUF",
            "file": "QwQ-32B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen2.5-14b",
            "name": "Qwen2.5-14B-Instruct",
            "vramGb": 9.0,
            "sizeGb": 7.96,
            "estTps": 48,
            "repo": "bartowski/Qwen2.5-14B-Instruct-GGUF",
            "file": "Qwen2.5-14B-Instruct-Q4_0.gguf",
        },
        {
            "id": "glm-4-9b-0414",
            "name": "GLM-4-9B-0414",
            "vramGb": 6.7,
            "sizeGb": 5.78,
            "estTps": 72,
            "repo": "unsloth/GLM-4-9B-0414-GGUF",
            "file": "GLM-4-9B-0414-UD-Q4_K_XL.gguf",
        },
        {
            "id": "glm-z1-9b-0414",
            "name": "GLM-Z1-9B 强推理",
            "vramGb": 6.7,
            "sizeGb": 5.76,
            "estTps": 72,
            "repo": "unsloth/GLM-Z1-9B-0414-GGUF",
            "file": "GLM-Z1-9B-0414-UD-Q4_K_XL.gguf",
        },
        {
            "id": "gpt-oss-20b",
            "name": "GPT-OSS-20B MoE",
            "vramGb": 11.9,
            "sizeGb": 11.06,
            "estTps": 52,
            "repo": "unsloth/gpt-oss-20b-GGUF",
            "file": "gpt-oss-20b-UD-Q4_K_XL.gguf",
        },
        {
            "id": "deepseek-r1-llama-8b",
            "name": "DeepSeek-R1-Llama-8B",
            "vramGb": 5.4,
            "sizeGb": 4.58,
            "estTps": 84,
            "repo": "unsloth/DeepSeek-R1-Distill-Llama-8B-GGUF",
            "file": "DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf",
        },
        {
            "id": "deepseek-r1-32b",
            "name": "DeepSeek-R1-Qwen-32B",
            "vramGb": 19.6,
            "sizeGb": 18.49,
            "estTps": 22,
            "repo": "unsloth/DeepSeek-R1-Distill-Qwen-32B-GGUF",
            "file": "DeepSeek-R1-Distill-Qwen-32B-Q4_K_M.gguf",
        },
        {
            "id": "phi-4-14b",
            "name": "Phi-4 14B",
            "vramGb": 9.3,
            "sizeGb": 8.28,
            "estTps": 46,
            "repo": "unsloth/phi-4-GGUF",
            "file": "phi-4-Q4_K_M.gguf",
        },
        {
            "id": "gemma-3-27b",
            "name": "Gemma 3 27B",
            "vramGb": 16.5,
            "sizeGb": 15.41,
            "estTps": 26,
            "repo": "unsloth/gemma-3-27b-it-GGUF",
            "file": "gemma-3-27b-it-Q4_K_M.gguf",
        },
        {
            "id": "gemma-3-1b",
            "name": "Gemma 3 1B 超轻",
            "vramGb": 1.4,
            "sizeGb": 0.75,
            "estTps": 190,
            "repo": "unsloth/gemma-3-1b-it-GGUF",
            "file": "gemma-3-1b-it-Q4_K_M.gguf",
        },
        {
            "id": "devstral-small-24b",
            "name": "Devstral-Small 24B 编程",
            "vramGb": 14.5,
            "sizeGb": 13.35,
            "estTps": 30,
            "repo": "unsloth/Devstral-Small-2505-GGUF",
            "file": "Devstral-Small-2505-Q4_K_M.gguf",
        },
        {
            "id": "mistral-small-3.1-24b",
            "name": "Mistral-Small-3.1 24B",
            "vramGb": 14.5,
            "sizeGb": 13.35,
            "estTps": 30,
            "repo": "unsloth/Mistral-Small-3.1-24B-Instruct-2503-GGUF",
            "file": "Mistral-Small-3.1-24B-Instruct-2503-Q4_K_M.gguf",
        },
        {
            "id": "llama-3.2-1b",
            "name": "Llama-3.2-1B-Instruct",
            "vramGb": 1.4,
            "sizeGb": 0.75,
            "estTps": 195,
            "repo": "bartowski/Llama-3.2-1B-Instruct-GGUF",
            "file": "Llama-3.2-1B-Instruct-Q4_K_M.gguf",
        },
    ],
    "audio": [
        {
            "id": b["id"],
            "name": b["name"],
            "author": b["author"],
            "subkind": b["subkind"],
            "vramGb": b["vramGb"],
            "sizeGb": b["sizeGb"],
            "estMetric": b["estMetric"],
            "ready": True,
        }
        for b in AUDIO_BUNDLES
    ],
    "image": [
        {
            "id": b["id"],
            "name": b["name"],
            "author": b["author"],
            "vramGb": b["vramGb"],
            "sizeGb": b["sizeGb"],
            "estMetric": b["estMetric"],
            "ready": True,
            "componentCount": len(b["files"]),
        }
        for b in IMAGE_BUNDLES
    ],
    "video": [
        {
            "id": b["id"],
            "name": b["name"],
            "author": b["author"],
            "vramGb": b["vramGb"],
            "sizeGb": b["sizeGb"],
            "estMetric": b["estMetric"],
            "ready": True,
            "componentCount": len(b["files"]),
        }
        for b in VIDEO_BUNDLES
    ],
}

_MIRROR_LATENCY: dict[str, int | None] = {m["id"]: None for m in MIRROR_DEFS}
_LATENCY_LOCK = threading.Lock()

_SEARCH_CACHE: dict[tuple[str, str, str, int], dict[str, Any]] = {}
_SEARCH_CACHE_LOCK = threading.Lock()
SEARCH_CACHE_TTL = 300.0
SEARCH_CACHE_MAX = 24
_NON_LLM_PIPELINES = {"text-to-image", "text-to-video", "image-to-video", "image-to-image"}


def get_mirrors_with_latency() -> list[dict[str, Any]]:
    with _LATENCY_LOCK:
        return [{**m, "latencyMs": _MIRROR_LATENCY.get(m["id"])} for m in MIRROR_DEFS]


def _ping_one(m: dict[str, str]) -> tuple[str, int]:
    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=5.0, follow_redirects=True) as client:
            r = client.head(m["url"], headers={"User-Agent": USER_AGENT})
            if r.status_code < 500:
                return m["id"], max(1, round((time.perf_counter() - t0) * 1000))
    except Exception:
        pass
    return m["id"], -1


def probe_all_mirrors() -> list[dict[str, Any]]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(MIRROR_DEFS)) as pool:
        results = list(pool.map(_ping_one, MIRROR_DEFS))
    with _LATENCY_LOCK:
        for mid, ms in results:
            _MIRROR_LATENCY[mid] = ms
    return get_mirrors_with_latency()


def probe_mirrors_async() -> None:
    threading.Thread(target=probe_all_mirrors, daemon=True).start()


def build_download_url(mirror_id: str, repo: str, filename: str) -> str:
    clean_file = filename.lstrip("/")
    if mirror_id == "modelscope":
        return f"https://modelscope.cn/models/{repo}/resolve/master/{clean_file}"
    if mirror_id == "hf-mirror":
        return f"https://hf-mirror.com/{repo}/resolve/main/{clean_file}"
    return f"https://huggingface.co/{repo}/resolve/main/{clean_file}"


def _normalize_query(q: str) -> str:
    text = (q or "").strip()
    if not text:
        return ""
    for cn, en in CN_QUERY_ALIASES.items():
        if cn in text:
            text = text.replace(cn, f" {en} ")
    return re.sub(r"\s+", " ", text).strip()


def _estimate_size_gb_from_name(name: str, filename: str = "") -> float:
    combined = f"{name} {filename}"
    m = re.search(r"(\d+(?:\.\d+)?)\s*[bB]\b", combined)
    params_b = float(m.group(1)) if m else 8.0
    low = filename.lower()
    if "q8_0" in low:
        bpp = 1.06
    elif "q6_k" in low:
        bpp = 0.82
    elif "q5_k" in low:
        bpp = 0.72
    elif "q3_k" in low or "iq3" in low:
        bpp = 0.48
    elif "q2_k" in low or "iq2" in low:
        bpp = 0.36
    elif "bf16" in low or "f16" in low:
        bpp = 2.0
    else:
        bpp = 0.60
    return round(max(0.4, params_b * bpp), 2)


_QUANT_ORDER = [
    "ud-q4_k_xl",
    "q4_k_m",
    "q4_k_s",
    "iq4_xs",
    "iq4_nl",
    "q5_k_m",
    "q5_k_s",
    "q6_k",
    "q8_0",
    "q3_k_m",
    "q3_k_l",
    "iq3_m",
    "q2_k",
    "mxfp4",
    "q4_0",
    "bf16",
]


def _extract_quant_label(filename: str) -> str:
    stem = Path(filename).stem
    m = re.search(
        r"(?:^|[-_.])((?:UD[-_])?(?:IQ\d+_[A-Z0-9_]+|Q\d+_[A-Z0-9_]+|MXFP4(?:_[A-Z0-9]+)?|FP8|BF16|F16))$",
        stem,
        flags=re.IGNORECASE,
    )
    if m:
        return m.group(1).upper().replace("_", "_")
    m2 = re.search(
        r"((?:UD[-_])?(?:IQ\d+_[A-Z0-9_]+|Q\d+_[A-Z0-9_]+|MXFP4|FP8|BF16|F16))",
        stem,
        flags=re.IGNORECASE,
    )
    return m2.group(1).upper() if m2 else "GGUF"


def _list_gguf_quants(
    files: list[dict[str, Any]], short_name: str, allow_subdirs: bool = True
) -> list[dict[str, Any]]:
    candidates = []
    for f in files:
        name = f.get("Name") or f.get("path") or f.get("rfilename") or ""
        size = int(f.get("Size") or f.get("size") or 0)
        low = name.lower()
        if not low.endswith(".gguf"):
            continue
        if "mmproj" in low or "-of-" in low:
            continue
        if not allow_subdirs and "/" in name:
            continue
        candidates.append({"name": name, "size": size, "is_root": "/" not in name})
    if not candidates:
        return []
    root_only = [c for c in candidates if c["is_root"]]
    pool = root_only if root_only else candidates

    def _rank(c: dict[str, Any]) -> tuple[int, int]:
        low = c["name"].lower()
        for idx, tag in enumerate(_QUANT_ORDER):
            if tag in low:
                return (idx, len(c["name"]))
        return (len(_QUANT_ORDER), len(c["name"]))

    pool.sort(key=_rank)
    out: list[dict[str, Any]] = []
    seen_labels: set[str] = set()
    for c in pool:
        label = _extract_quant_label(c["name"])
        if label in seen_labels:
            continue
        seen_labels.add(label)
        size_gb = (
            round(c["size"] / (1024**3), 2)
            if c["size"] > 0
            else _estimate_size_gb_from_name(short_name, c["name"])
        )
        out.append(
            {
                "quant": label,
                "file": c["name"],
                "sizeGb": size_gb,
                "vramGb": round(size_gb + 0.85, 1),
                "estTps": _est_tps_from_gb(size_gb),
            }
        )
        if len(out) >= 10:
            break
    return out


def list_repo_quants(repo: str, mirror_id: str = "modelscope") -> list[dict[str, Any]]:
    order = (
        ["hf-mirror", "huggingface", "modelscope"]
        if mirror_id != "huggingface"
        else ["huggingface", "hf-mirror", "modelscope"]
    )
    short_name = re.sub(r"[-_]?GGUF$", "", repo.split("/")[-1], flags=re.IGNORECASE)
    with httpx.Client(timeout=8.0, follow_redirects=True) as client:
        for src in order:
            try:
                if src == "modelscope":
                    r = client.get(
                        f"https://modelscope.cn/api/v1/models/{repo}/repo/files?Revision=master&Recursive=True",
                        headers={"User-Agent": USER_AGENT},
                    )
                    if r.status_code != 200:
                        continue
                    files = r.json().get("Data", {}).get("Files") or []
                else:
                    base = "https://hf-mirror.com" if src == "hf-mirror" else "https://huggingface.co"
                    r = client.get(
                        f"{base}/api/models/{repo}/tree/main",
                        headers={"User-Agent": USER_AGENT},
                    )
                    if r.status_code != 200:
                        continue
                    files = r.json() if isinstance(r.json(), list) else []
                quants = _list_gguf_quants(files, short_name, allow_subdirs=True)
                if quants:
                    return quants
            except Exception:
                continue
    return []


def _pick_best_gguf(files: list[dict[str, Any]], allow_subdirs: bool = True) -> dict[str, Any] | None:
    candidates = []
    for f in files:
        name = f.get("Name") or f.get("path") or f.get("rfilename") or ""
        size = int(f.get("Size") or f.get("size") or 0)
        low = name.lower()
        if not low.endswith(".gguf"):
            continue
        if "mmproj" in low or "-of-" in low:
            continue
        if not allow_subdirs and "/" in name:
            continue
        candidates.append({"name": name, "size": size, "is_root": "/" not in name})
    if not candidates:
        return None
    # Prefer root-level single files over nested subdir files when both exist
    root_only = [c for c in candidates if c["is_root"]]
    pool = root_only if root_only else candidates
    for pref in ("ud-q4_k_xl", "q4_k_m", "q4_k_s", "iq4_xs", "iq4_nl", "q5_k_m", "q4_0", "q6_k", "q8_0"):
        hit = next((c for c in pool if pref in c["name"].lower()), None)
        if hit:
            return hit
    with_size = [c for c in pool if c["size"] > 0]
    if with_size:
        return sorted(with_size, key=lambda x: x["size"])[0]
    return pool[0]


def _est_tps_from_gb(size_gb: float) -> int:
    if size_gb <= 3.5:
        return 115
    if size_gb <= 6.2:
        return 75
    if size_gb <= 9.5:
        return 45
    return 25


def _inspect_repo_gguf(repo: str, mirror_id: str) -> dict[str, Any] | None:
    order = (
        ["modelscope", "hf-mirror", "huggingface"]
        if mirror_id == "modelscope"
        else ["hf-mirror", "huggingface", "modelscope"]
        if mirror_id == "hf-mirror"
        else ["huggingface", "hf-mirror", "modelscope"]
    )
    with httpx.Client(timeout=8.0, follow_redirects=True) as client:
        for src in order:
            try:
                if src == "modelscope":
                    r = client.get(
                        f"https://modelscope.cn/api/v1/models/{repo}/repo/files?Revision=master&Recursive=True"
                    )
                    if r.status_code != 200:
                        continue
                    files = r.json().get("Data", {}).get("Files") or []
                else:
                    base = "https://hf-mirror.com" if src == "hf-mirror" else "https://huggingface.co"
                    r = client.get(f"{base}/api/models/{repo}/tree/main")
                    if r.status_code != 200:
                        continue
                    files = r.json() if isinstance(r.json(), list) else []
                pick = _pick_best_gguf(files, allow_subdirs=True)
                if pick:
                    author = repo.split("/")[0] if "/" in repo else ""
                    short_name = repo.split("/")[-1]
                    short_name = re.sub(r"[-_]?GGUF$", "", short_name, flags=re.IGNORECASE)
                    size_gb = (
                        round(pick["size"] / (1024**3), 2)
                        if pick["size"] > 0
                        else _estimate_size_gb_from_name(short_name, pick["name"])
                    )
                    quants = _list_gguf_quants(files, short_name, allow_subdirs=True)
                    mid = re.sub(r"[^a-zA-Z0-9._-]+", "-", short_name).lower()
                    return {
                        "id": mid,
                        "name": short_name,
                        "author": author,
                        "repo": repo,
                        "file": pick["name"],
                        "quant": _extract_quant_label(pick["name"]),
                        "quants": quants,
                        "sizeGb": size_gb,
                        "vramGb": round(size_gb + 0.85, 1),
                        "estTps": _est_tps_from_gb(size_gb),
                        "source": src,
                    }
            except Exception:
                continue
    return None


def _fetch_exact_size_gb(repo: str, filename: str, base: str) -> float | None:
    if "/" in filename:
        return None
    try:
        with httpx.Client(timeout=5.0, follow_redirects=True) as client:
            r = client.get(f"{base}/api/models/{repo}/tree/main")
            if r.status_code == 200 and isinstance(r.json(), list):
                for f in r.json():
                    if f.get("path") == filename and int(f.get("size") or 0) > 0:
                        return round(int(f["size"]) / (1024**3), 2)
    except Exception:
        pass
    return None


def _score_search_item(item: dict[str, Any], query_low: str, vram_gb: float) -> float:
    score = 0.0
    repo = item.get("repo") or ""
    author = (item.get("author") or (repo.split("/")[0] if "/" in repo else "")).lower()
    name_low = (item.get("name") or "").lower()
    est_vram = float(item.get("vramGb") or 10.0)
    downloads = int(item.get("downloads") or 0)

    # 1. Trusted official & reputable quantization publishers
    if author in TRUSTED_AUTHORS:
        score += 105.0
    if item.get("curated"):
        score += 45.0

    # 2. Popularity boost (log-scaled)
    if downloads > 0:
        score += min(45.0, math.log10(downloads + 1) * 9.0)

    # 3. Fits local GPU VRAM cleanly
    if est_vram <= max(4.0, vram_gb - 0.5):
        score += 65.0
    elif est_vram <= vram_gb * 1.45:
        score += 15.0
    else:
        score -= 35.0

    # 4. Penalize noisy community fine-tune names
    if len(name_low) > 36:
        score -= 25.0
    if any(bad in name_low for bad in ("heretic", "uncensored", "abliterated", "franken", "roleplay")):
        score -= 45.0

    # 5. Query relevance
    tokens = [t for t in re.split(r"[\s\-_/]+", query_low) if t]
    if query_low and query_low in name_low:
        score += 35.0
    elif tokens and all(t in name_low or t in repo.lower() for t in tokens):
        score += 24.0
    return score


def _extract_repo_from_query(q: str) -> str | None:
    if " " in q or "/" not in q:
        return None
    clean = q.strip().strip("/")
    if clean.startswith("http"):
        # Handle huggingface.co/owner/repo, hf-mirror.com/owner/repo, modelscope.cn/models/owner/repo
        m = re.search(r"modelscope\.cn/models/([^/]+/[^/]+)", clean)
        if m:
            return m.group(1)
        m = re.search(r"(?:huggingface\.co|hf-mirror\.com)/([^/]+/[^/]+)", clean)
        if m:
            return m.group(1)
        parts = [p for p in clean.split("/") if p]
        return f"{parts[-2]}/{parts[-1]}" if len(parts) >= 2 else None
    parts = [p for p in clean.split("/") if p]
    return f"{parts[0]}/{parts[1]}" if len(parts) == 2 else None


def _extract_next_link(resp: httpx.Response, base: str) -> str | None:
    lnk = resp.headers.get("link") or ""
    m = re.search(r'<([^>]+)>;\s*rel="next"', lnk)
    if not m:
        return None
    nxt = m.group(1)
    # Keep cursor pagination pinned to the selected mirror host
    return re.sub(r"^https?://[^/]+", base.rstrip("/"), nxt)


def _make_unique_id(short_name: str, author: str, used_ids: set[str]) -> str:
    base_id = re.sub(r"[^a-zA-Z0-9._-]+", "-", short_name).strip("-").lower() or "model"
    if base_id not in used_ids:
        used_ids.add(base_id)
        return base_id
    auth_slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", author or "repo").strip("-").lower()
    cand = f"{auth_slug}--{base_id}"
    idx = 2
    while cand in used_ids:
        cand = f"{auth_slug}--{base_id}-{idx}"
        idx += 1
    used_ids.add(cand)
    return cand


def _parse_llm_rows(
    rows: list[dict[str, Any]],
    seen_repos: set[str],
    used_ids: set[str],
    base: str,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    source = "hf-mirror" if "hf-mirror" in base else "huggingface"
    for row in rows:
        if not isinstance(row, dict):
            continue
        rid = row.get("id") or ""
        if not rid or rid.lower() in seen_repos:
            continue
        ptag = (row.get("pipeline_tag") or "").lower()
        if ptag in _NON_LLM_PIPELINES:
            continue
        siblings = row.get("siblings") or []
        pick = _pick_best_gguf(siblings, allow_subdirs=True)
        if not pick:
            continue
        seen_repos.add(rid.lower())
        author = rid.split("/")[0] if "/" in rid else ""
        short_name = rid.split("/")[-1]
        short_name = re.sub(r"[-_]?GGUF$", "", short_name, flags=re.IGNORECASE)
        size_gb = _estimate_size_gb_from_name(short_name, pick["name"])
        quants = _list_gguf_quants(siblings, short_name, allow_subdirs=True)
        mid = _make_unique_id(short_name, author, used_ids)
        out.append(
            {
                "id": mid,
                "name": short_name,
                "author": author,
                "repo": rid,
                "file": pick["name"],
                "quant": _extract_quant_label(pick["name"]),
                "quants": quants,
                "sizeGb": size_gb,
                "vramGb": round(size_gb + 0.85, 1),
                "estTps": _est_tps_from_gb(size_gb),
                "downloads": int(row.get("downloads") or 0),
                "source": source,
            }
        )
    return out


def _parse_multimodal_rows(
    rows: list[dict[str, Any]],
    seen_repos: set[str],
    used_ids: set[str],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        rid = row.get("id") or ""
        if not rid or rid.lower() in seen_repos:
            continue
        seen_repos.add(rid.lower())
        short_name = rid.split("/")[-1]
        author = rid.split("/")[0] if "/" in rid else ""
        est_size = _estimate_size_gb_from_name(short_name)
        mid = _make_unique_id(short_name, author, used_ids)
        out.append(
            {
                "id": mid,
                "name": short_name,
                "author": author,
                "repo": rid,
                "vramGb": round(min(24.0, max(1.2, est_size + 1.0)), 1),
                "ready": False,
                "manualImport": True,
                "downloads": int(row.get("downloads") or 0),
            }
        )
    return out


def _enrich_page_sizes(items: list[dict[str, Any]], base: str, enriched: set[str]) -> None:
    targets = [
        it
        for it in items
        if not it.get("curated")
        and it.get("repo")
        and it.get("file")
        and "/" not in it["file"]
        and it["repo"] not in enriched
    ][:8]
    if not targets:
        return
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = {
            pool.submit(_fetch_exact_size_gb, it["repo"], it["file"], base): it
            for it in targets
        }
        for fut, it in futs.items():
            enriched.add(it["repo"])
            try:
                exact = fut.result(timeout=4.5)
                if exact and exact > 0:
                    it["sizeGb"] = exact
                    it["vramGb"] = round(exact + 0.85, 1)
                    it["estTps"] = _est_tps_from_gb(exact)
            except Exception:
                pass


def _build_initial_urls(category: str, q: str, base: str) -> list[tuple[str, dict[str, str] | None]]:
    if category == "llm":
        params: dict[str, str] = {
            "filter": "gguf",
            "sort": "downloads",
            "direction": "-1",
            "limit": "40",
            "full": "true",
        }
        if q:
            params["search"] = q
        urls: list[tuple[str, dict[str, str] | None]] = [(f"{base}/api/models", params)]
        if q:
            spaced = re.sub(r"([a-zA-Z])(\d)", r"\1 \2", q)
            if spaced.lower() != q.lower():
                p2 = dict(params)
                p2["search"] = spaced
                urls.append((f"{base}/api/models", p2))
        return urls

    pipeline_tags = {
        "video": ["text-to-video", "image-to-video"],
        "image": ["text-to-image"],
        "audio": ["text-to-speech", "automatic-speech-recognition"],
    }.get(category, [])
    urls = []
    for ptag in pipeline_tags:
        p = {
            "pipeline_tag": ptag,
            "sort": "downloads",
            "direction": "-1",
            "limit": "25",
        }
        if q:
            p["search"] = q
        urls.append((f"{base}/api/models", p))
    return urls


def _advance_session(session: dict[str, Any], target_count: int, max_hops: int = 2) -> None:
    category = session["category"]
    low_q = session["low_q"]
    vram_gb = session["vram_gb"]
    api_bases = session["api_bases"]

    hops = 0
    with httpx.Client(timeout=10.0, follow_redirects=True) as client:
        while len(session["items"]) < target_count and session["queue"] and hops < max_hops:
            url, params = session["queue"].pop(0)
            hops += 1
            resp = None
            used_base = session["chosen_base"]

            # If this is a first-hop template request, allow failover across api_bases
            bases_to_try = [used_base] if params is None else api_bases
            last_err = None
            for cand_base in bases_to_try:
                req_url = re.sub(r"^https?://[^/]+", cand_base.rstrip("/"), url) if params is not None else url
                try:
                    r = client.get(req_url, params=params, headers={"User-Agent": USER_AGENT})
                    if r.status_code == 200 and isinstance(r.json(), list):
                        resp = r
                        used_base = cand_base
                        session["chosen_base"] = cand_base
                        break
                    last_err = f"HTTP {r.status_code}"
                except Exception as exc:
                    last_err = str(exc)
                    continue

            if resp is None:
                session["last_error"] = last_err
                continue

            session["last_error"] = None
            rows = resp.json()
            if category == "llm":
                batch = _parse_llm_rows(rows, session["seen_repos"], session["used_ids"], used_base)
                batch.sort(key=lambda it: _score_search_item(it, low_q, vram_gb), reverse=True)
            else:
                batch = _parse_multimodal_rows(rows, session["seen_repos"], session["used_ids"])
                batch.sort(
                    key=lambda x: (
                        (100 if (x.get("author") or "").lower() in TRUSTED_AUTHORS else 0)
                        + math.log10(int(x.get("downloads") or 0) + 1) * 15.0
                    ),
                    reverse=True,
                )

            session["items"].extend(batch)
            nxt = _extract_next_link(resp, used_base)
            if nxt:
                session["queue"].append((nxt, None))


def _create_search_session(
    category: str,
    raw_q: str,
    mirror_id: str,
    vram_total_gb: float,
) -> dict[str, Any]:
    q = _normalize_query(raw_q)
    low_q = q.lower()
    raw_low = raw_q.lower()
    tokens = [t for t in re.split(r"[\s\-_/]+", low_q) if t]

    curated: list[dict[str, Any]] = []
    seen_repos: set[str] = set()
    used_ids: set[str] = set()

    for item in MODEL_CATALOG.get(category, []):
        hay = f"{item['name']} {item.get('repo', '')} {item.get('author', '')} {item['id']}".lower()
        if not q or low_q in hay or raw_low in hay or (tokens and all(t in hay for t in tokens)):
            copy = dict(item)
            if "repo" in copy and not copy.get("author"):
                copy["author"] = copy["repo"].split("/")[0]
            copy["curated"] = True
            used_ids.add(copy["id"])
            if copy.get("repo"):
                seen_repos.add(copy["repo"].lower())
            seen_repos.add(copy["name"].lower())
            curated.append(copy)

    api_bases = (
        ["https://huggingface.co", "https://hf-mirror.com"]
        if mirror_id == "huggingface"
        else ["https://hf-mirror.com", "https://huggingface.co"]
    )

    return {
        "ts": time.time(),
        "category": category,
        "q": q,
        "low_q": low_q,
        "vram_gb": vram_total_gb,
        "api_bases": api_bases,
        "chosen_base": api_bases[0],
        "items": curated,
        "curated_count": len(curated),
        "seen_repos": seen_repos,
        "used_ids": used_ids,
        "enriched": set(),
        "queue": _build_initial_urls(category, q, api_bases[0]),
        "last_error": None,
        "lock": threading.Lock(),
    }


def search_models_paginated(
    category: str = "llm",
    query: str = "",
    mirror_id: str = "modelscope",
    vram_total_gb: float = 12.0,
    offset: int = 0,
    limit: int = 15,
) -> dict[str, Any]:
    cat = category if category in MODEL_CATALOG else "llm"
    raw_q = (query or "").strip()
    offset = max(0, int(offset))
    limit = max(1, min(50, int(limit)))

    # Direct owner/repo or URL lookup for LLM
    if cat == "llm" and raw_q:
        direct_repo = _extract_repo_from_query(raw_q)
        if direct_repo:
            if offset > 0:
                return {"items": [], "offset": offset, "limit": limit, "nextOffset": offset, "hasMore": False, "totalLoaded": 0, "error": None}
            res = _inspect_repo_gguf(direct_repo, mirror_id)
            items = [res] if res else []
            return {
                "items": items,
                "offset": 0,
                "limit": limit,
                "nextOffset": len(items),
                "hasMore": False,
                "totalLoaded": len(items),
                "error": None,
            }

    norm_q = _normalize_query(raw_q).lower()
    cache_key = (cat, norm_q, mirror_id, round(vram_total_gb))
    now = time.time()

    with _SEARCH_CACHE_LOCK:
        # Evict expired or excess entries
        if len(_SEARCH_CACHE) >= SEARCH_CACHE_MAX:
            expired = [k for k, v in _SEARCH_CACHE.items() if now - v["ts"] > SEARCH_CACHE_TTL]
            for k in expired:
                _SEARCH_CACHE.pop(k, None)
            if len(_SEARCH_CACHE) >= SEARCH_CACHE_MAX:
                oldest = min(_SEARCH_CACHE.items(), key=lambda kv: kv[1]["ts"])[0]
                _SEARCH_CACHE.pop(oldest, None)

        session = _SEARCH_CACHE.get(cache_key)
        if session is None or (now - session["ts"] > SEARCH_CACHE_TTL):
            session = _create_search_session(cat, raw_q, mirror_id, vram_total_gb)
            _SEARCH_CACHE[cache_key] = session
        else:
            session["ts"] = now

    with session["lock"]:
        need = offset + limit
        # On active search first page, always pull at least one online batch even if curated has matches
        if offset == 0 and raw_q and len(session["items"]) == session["curated_count"] and session["queue"]:
            _advance_session(session, max(need, session["curated_count"] + limit), max_hops=2)
            # Re-rank curated + first online batch cleanly for best initial relevance
            if cat == "llm":
                session["items"].sort(
                    key=lambda it: _score_search_item(it, session["low_q"], vram_total_gb),
                    reverse=True,
                )
        elif len(session["items"]) < need and session["queue"]:
            _advance_session(session, need, max_hops=2)

        page_items = session["items"][offset : offset + limit]
        if cat == "llm" and page_items:
            _enrich_page_sizes(page_items, session["chosen_base"], session["enriched"])

        next_offset = offset + len(page_items)
        has_more = (next_offset < len(session["items"])) or bool(session["queue"])
        return {
            "items": page_items,
            "offset": offset,
            "limit": limit,
            "nextOffset": next_offset,
            "hasMore": has_more,
            "totalLoaded": len(session["items"]),
            "error": session.get("last_error"),
        }


def search_gguf_models(
    query: str, mirror_id: str = "modelscope", vram_total_gb: float = 12.0
) -> list[dict[str, Any]]:
    res = search_models_paginated("llm", query, mirror_id, vram_total_gb, offset=0, limit=25)
    return res["items"]


def search_multimodal_models(
    category: str, query: str, mirror_id: str = "modelscope"
) -> list[dict[str, Any]]:
    res = search_models_paginated(category, query, mirror_id, 12.0, offset=0, limit=20)
    return res["items"]


class _DownloadPaused(Exception):
    pass


class DownloadManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: dict[str, dict[str, Any]] = {}
        self._cancels: dict[str, threading.Event] = {}
        self._pauses: dict[str, threading.Event] = {}
        self._meta: dict[str, dict[str, Any]] = {}
        self._active_resps: dict[str, list[Any]] = {}

    def _close_active_resps(self, task_id: str) -> None:
        with self._lock:
            resps = list(self._active_resps.get(task_id, []))
            self._active_resps[task_id] = []
        for r in resps:
            try:
                r.close()
            except Exception:
                pass

    def get_active(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self._tasks.items()}

    def pause(self, task_id: str) -> bool:
        hit = False
        with self._lock:
            pevt = self._pauses.get(task_id)
            task = self._tasks.get(task_id)
            if pevt and task and task["status"] == "downloading":
                pevt.set()
                task.update({"status": "paused", "stage": "已暂停", "speedMb": 0.0})
                hit = True
        if hit:
            self._close_active_resps(task_id)
        return hit

    def resume(self, task_id: str) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
            meta = self._meta.get(task_id)
            if not task or not meta or task["status"] not in ("paused", "error"):
                return False
            cancel_evt = threading.Event()
            pause_evt = threading.Event()
            self._cancels[task_id] = cancel_evt
            self._pauses[task_id] = pause_evt
            self._active_resps[task_id] = []
            task.update({"status": "downloading", "stage": "继续下载…", "speedMb": 0.0, "error": None})
            kind = meta.get("kind") or "gguf"
            jobs = meta.get("jobs") if kind == "bundle" else None
            urls = list(meta.get("urls") or [])
            dest = Path(meta["dest"])
            extract_dir = Path(meta["extract_dir"]) if meta.get("extract_dir") else None
        if kind == "bundle" and jobs:
            t = threading.Thread(
                target=self._run_bundle_download,
                args=(task_id, jobs, cancel_evt, pause_evt),
                daemon=True,
            )
        elif kind == "archive" and extract_dir is not None:
            t = threading.Thread(
                target=self._run_archive_download,
                args=(task_id, urls, dest, extract_dir, cancel_evt, pause_evt),
                daemon=True,
            )
        else:
            t = threading.Thread(
                target=self._run_download, args=(task_id, urls, dest, cancel_evt, pause_evt), daemon=True
            )
        t.start()
        return True

    def cancel(self, task_id: str) -> bool:
        dest_to_clean: Path | None = None
        was_active = False
        with self._lock:
            evt = self._cancels.get(task_id)
            task = self._tasks.get(task_id)
            meta = self._meta.get(task_id)
            if not task:
                return False
            if meta:
                dest_to_clean = Path(meta["dest"])
            if task["status"] == "downloading" and evt:
                evt.set()
                task.update({"status": "cancelled", "stage": "已取消", "speedMb": 0.0})
                was_active = True
            elif task["status"] == "paused":
                if evt:
                    evt.set()
                task.update({"status": "cancelled", "stage": "已取消", "speedMb": 0.0})
                was_active = True
        if was_active:
            self._close_active_resps(task_id)
            if dest_to_clean is not None:
                time.sleep(0.15)
                self._cleanup_partials(dest_to_clean)
            return True
        return False

    def clear_finished(self) -> None:
        with self._lock:
            keep = {k: v for k, v in self._tasks.items() if v["status"] in ("downloading", "paused")}
            self._tasks = keep
            self._cancels = {k: v for k, v in self._cancels.items() if k in keep}
            self._pauses = {k: v for k, v in self._pauses.items() if k in keep}
            self._meta = {k: v for k, v in self._meta.items() if k in keep}
            self._active_resps = {k: v for k, v in self._active_resps.items() if k in keep}

    def start_gguf_download(
        self,
        model_id: str,
        name: str,
        mirror_id: str,
        repo: str,
        filename: str,
        dest_dir: Path,
    ) -> dict[str, Any]:
        order = (
            ["modelscope", "hf-mirror", "huggingface"]
            if mirror_id == "modelscope"
            else ["hf-mirror", "huggingface", "modelscope"]
            if mirror_id == "hf-mirror"
            else ["huggingface", "hf-mirror", "modelscope"]
        )
        urls = [build_download_url(m, repo, filename) for m in order]
        local_name = Path(filename).name
        dest = dest_dir / "gguf" / local_name

        with self._lock:
            if model_id in self._tasks and self._tasks[model_id]["status"] == "downloading":
                return dict(self._tasks[model_id])
            cancel_evt = threading.Event()
            pause_evt = threading.Event()
            self._cancels[model_id] = cancel_evt
            self._pauses[model_id] = pause_evt
            self._active_resps[model_id] = []
            self._meta[model_id] = {"urls": urls, "dest": str(dest)}
            task = {
                "id": model_id,
                "name": name or model_id,
                "kind": "model",
                "status": "downloading",
                "pct": 0,
                "speedMb": 0.0,
                "downloadedMb": 0.0,
                "totalMb": 0.0,
                "stage": "连接镜像源…",
                "error": None,
                "startedAt": int(time.time()),
            }
            self._tasks[model_id] = task

        t = threading.Thread(
            target=self._run_download, args=(model_id, urls, dest, cancel_evt, pause_evt), daemon=True
        )
        t.start()
        return dict(task)

    def start_bundle_download(
        self,
        bundle: dict[str, Any],
        mirror_id: str,
        dest_dir: Path,
        subdir: str = "image",
    ) -> dict[str, Any]:
        model_id = bundle["id"]
        name = bundle["name"]
        order = (
            ["modelscope", "hf-mirror", "huggingface"]
            if mirror_id == "modelscope"
            else ["hf-mirror", "huggingface", "modelscope"]
            if mirror_id == "hf-mirror"
            else ["huggingface", "hf-mirror", "modelscope"]
        )
        modality_root = dest_dir / subdir
        file_jobs: list[dict[str, Any]] = []
        for fs in bundle["files"]:
            dest = resolve_bundle_file_path(modality_root, fs)
            urls = [build_download_url(m, fs["repo"], fs["file"]) for m in order]
            file_jobs.append(
                {
                    "label": Path(fs["file"]).name,
                    "urls": urls,
                    "dest": str(dest),
                    "estBytes": int(float(fs.get("sizeGb") or 1.0) * (1024**3)),
                }
            )

        with self._lock:
            if model_id in self._tasks and self._tasks[model_id]["status"] == "downloading":
                return dict(self._tasks[model_id])
            cancel_evt = threading.Event()
            pause_evt = threading.Event()
            self._cancels[model_id] = cancel_evt
            self._pauses[model_id] = pause_evt
            self._active_resps[model_id] = []
            self._meta[model_id] = {
                "kind": "bundle",
                "jobs": file_jobs,
                "dest": file_jobs[0]["dest"],
            }
            est_total_mb = round(sum(j["estBytes"] for j in file_jobs) / (1024**2), 1)
            task = {
                "id": model_id,
                "name": name,
                "kind": "model",
                "status": "downloading",
                "pct": 0,
                "speedMb": 0.0,
                "downloadedMb": 0.0,
                "totalMb": est_total_mb,
                "stage": f"准备下载 ({len(file_jobs)} 个组件)…",
                "error": None,
                "startedAt": int(time.time()),
            }
            self._tasks[model_id] = task

        t = threading.Thread(
            target=self._run_bundle_download,
            args=(model_id, file_jobs, cancel_evt, pause_evt),
            daemon=True,
        )
        t.start()
        return dict(task)

    def _run_bundle_download(
        self,
        model_id: str,
        file_jobs: list[dict[str, Any]],
        cancel_evt: threading.Event,
        pause_evt: threading.Event,
    ) -> None:
        def check_stop() -> None:
            if cancel_evt.is_set():
                raise InterruptedError("cancelled")
            if pause_evt.is_set():
                raise _DownloadPaused("paused")

        total_est = max(1, sum(j["estBytes"] for j in file_jobs))
        completed_bytes = 0
        current_dest: Path | None = None

        try:
            for idx, job in enumerate(file_jobs):
                check_stop()
                dest = Path(job["dest"])
                current_dest = dest
                dest.parent.mkdir(parents=True, exist_ok=True)
                with self._lock:
                    if model_id in self._meta:
                        self._meta[model_id]["dest"] = str(dest)

                # Reuse already-downloaded shared VAE/encoder cleanly
                if dest.exists() and dest.stat().st_size > 1024 * 1024:
                    completed_bytes += dest.stat().st_size
                    pct = min(99, int(completed_bytes * 100 / max(total_est, completed_bytes)))
                    self._update_progress(
                        model_id,
                        cancel_evt,
                        pause_evt,
                        pct=pct,
                        downloadedMb=round(completed_bytes / (1024**2), 1),
                        stage=f"复用已有组件 ({idx + 1}/{len(file_jobs)})…",
                    )
                    continue

                self._update_progress(
                    model_id,
                    cancel_evt,
                    pause_evt,
                    stage=f"组件 {idx + 1}/{len(file_jobs)} · {job['label']}",
                )

                url = job.get("resolved_url")
                total = int(job.get("total") or 0)
                supports_ranges = bool(job.get("supports_ranges"))
                last_err = None
                if not url:
                    for cand_url in job["urls"]:
                        check_stop()
                        try:
                            req = urllib.request.Request(
                                cand_url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"}
                            )
                            with urllib.request.urlopen(req, timeout=12) as resp:
                                cr = resp.headers.get("Content-Range") or ""
                                total = (
                                    int(cr.split("/")[-1])
                                    if "/" in cr
                                    else int(resp.headers.get("Content-Length") or 0)
                                )
                                supports_ranges = resp.status == 206
                                url = cand_url
                                break
                        except Exception as exc:
                            last_err = exc
                            continue
                    check_stop()
                    if not url:
                        raise RuntimeError(f"无法下载 {job['label']}: {last_err}")
                    job["resolved_url"] = url
                    job["total"] = total
                    job["supports_ranges"] = supports_ranges

                if total > 0:
                    total_est = max(1, total_est - job["estBytes"] + total)
                    job["estBytes"] = total
                    self._update_progress(
                        model_id, cancel_evt, pause_evt, totalMb=round(total_est / (1024**2), 1)
                    )

                threads = 8 if supports_ranges and total > 16 * 1024 * 1024 else 1
                t0 = time.time()
                file_done = [0]
                ses_bytes = [0]
                b_lock = threading.Lock()

                def report_bundle() -> None:
                    cur_all = completed_bytes + file_done[0]
                    pct = min(99, int(cur_all * 100 / max(total_est, 1)))
                    spd = ses_bytes[0] / max(time.time() - t0, 0.1) / (1024**2)
                    self._update_progress(
                        model_id,
                        cancel_evt,
                        pause_evt,
                        pct=pct,
                        speedMb=round(spd, 2),
                        downloadedMb=round(cur_all / (1024**2), 1),
                    )

                if threads == 1:
                    tmp = Path(f"{dest}.downloading")
                    existing = tmp.stat().st_size if (supports_ranges and tmp.exists()) else 0
                    if total and existing >= total:
                        existing = 0
                    file_done[0] = existing
                    headers = {"User-Agent": USER_AGENT}
                    if existing > 0 and supports_ranges:
                        headers["Range"] = f"bytes={existing}-"
                    r = urllib.request.Request(url, headers=headers)
                    with urllib.request.urlopen(r, timeout=25) as resp, open(
                        tmp, "ab" if existing else "wb"
                    ) as f:
                        with self._lock:
                            self._active_resps.setdefault(model_id, []).append(resp)
                        while True:
                            check_stop()
                            buf = resp.read(64 * 1024)
                            if not buf:
                                break
                            f.write(buf)
                            file_done[0] += len(buf)
                            ses_bytes[0] += len(buf)
                            report_bundle()
                    tmp.replace(dest)
                else:
                    chunk_size = total // threads
                    ranges = [
                        (i * chunk_size, total - 1 if i == threads - 1 else (i + 1) * chunk_size - 1)
                        for i in range(threads)
                    ]

                    def fetch_part(s: int, e: int) -> None:
                        part = Path(f"{dest}.part{s}")
                        existing = part.stat().st_size if part.exists() else 0
                        expected = e - s + 1
                        if existing == expected:
                            with b_lock:
                                file_done[0] += existing
                            return
                        if existing > expected:
                            part.unlink(missing_ok=True)
                            existing = 0
                        if existing > 0:
                            with b_lock:
                                file_done[0] += existing
                        for attempt in range(6):
                            check_stop()
                            try:
                                r = urllib.request.Request(
                                    url,
                                    headers={
                                        "User-Agent": USER_AGENT,
                                        "Range": f"bytes={s + existing}-{e}",
                                    },
                                )
                                with urllib.request.urlopen(r, timeout=25) as resp, open(
                                    part, "ab" if existing else "wb"
                                ) as f:
                                    with self._lock:
                                        self._active_resps.setdefault(model_id, []).append(resp)
                                    while True:
                                        check_stop()
                                        buf = resp.read(64 * 1024)
                                        if not buf:
                                            break
                                        f.write(buf)
                                        existing += len(buf)
                                        with b_lock:
                                            file_done[0] += len(buf)
                                            ses_bytes[0] += len(buf)
                                        report_bundle()
                                if existing == expected:
                                    return
                            except (InterruptedError, _DownloadPaused):
                                raise
                            except Exception:
                                check_stop()
                                if attempt == 5:
                                    raise
                                time.sleep(2 * (attempt + 1))

                    pool = concurrent.futures.ThreadPoolExecutor(max_workers=threads)
                    futs = [pool.submit(fetch_part, s, e) for s, e in ranges]
                    first_err: BaseException | None = None
                    try:
                        for fut in futs:
                            try:
                                fut.result()
                            except BaseException as exc:
                                if first_err is None:
                                    first_err = exc
                                if cancel_evt.is_set() or pause_evt.is_set():
                                    break
                    finally:
                        if cancel_evt.is_set() or pause_evt.is_set():
                            self._close_active_resps(model_id)
                            pool.shutdown(wait=False, cancel_futures=True)
                        else:
                            pool.shutdown(wait=True)
                    check_stop()
                    if first_err is not None:
                        raise first_err

                    tmp_out = Path(f"{dest}.merging")
                    with open(tmp_out, "wb") as out_f:
                        for s, _ in ranges:
                            check_stop()
                            part = Path(f"{dest}.part{s}")
                            with open(part, "rb") as in_f:
                                while True:
                                    buf = in_f.read(4 * 1024 * 1024)
                                    if not buf:
                                        break
                                    out_f.write(buf)
                    tmp_out.replace(dest)
                    for s, _ in ranges:
                        Path(f"{dest}.part{s}").unlink(missing_ok=True)

                completed_bytes += dest.stat().st_size if dest.exists() else file_done[0]

            with self._lock:
                if model_id in self._tasks:
                    self._tasks[model_id].update(
                        {
                            "status": "done",
                            "pct": 100,
                            "speedMb": 0.0,
                            "downloadedMb": round(completed_bytes / (1024**2), 1),
                            "totalMb": round(completed_bytes / (1024**2), 1),
                            "stage": "已完成",
                        }
                    )
        except _DownloadPaused:
            with self._lock:
                if model_id in self._tasks:
                    self._tasks[model_id].update(
                        {"status": "paused", "speedMb": 0.0, "stage": "已暂停", "error": None}
                    )
        except InterruptedError:
            if current_dest is not None:
                self._cleanup_partials(current_dest)
            with self._lock:
                if model_id in self._tasks:
                    self._tasks[model_id].update(
                        {"status": "cancelled", "speedMb": 0.0, "stage": "已取消", "error": None}
                    )
        except Exception as exc:
            if cancel_evt.is_set():
                if current_dest is not None:
                    self._cleanup_partials(current_dest)
                with self._lock:
                    if model_id in self._tasks:
                        self._tasks[model_id].update(
                            {"status": "cancelled", "speedMb": 0.0, "stage": "已取消", "error": None}
                        )
            elif pause_evt.is_set():
                with self._lock:
                    if model_id in self._tasks:
                        self._tasks[model_id].update(
                            {"status": "paused", "speedMb": 0.0, "stage": "已暂停", "error": None}
                        )
            else:
                with self._lock:
                    if model_id in self._tasks:
                        self._tasks[model_id].update(
                            {"status": "error", "speedMb": 0.0, "stage": "失败", "error": str(exc)}
                        )

    def start_archive_download(
        self,
        bundle: dict[str, Any],
        mirror_id: str,
        dest_dir: Path,
    ) -> dict[str, Any]:
        model_id = bundle["id"]
        name = bundle["name"]
        raw_url = bundle["archiveUrl"]
        prefer_domestic = mirror_id in ("modelscope", "hf-mirror")
        gh_mirrors = [
            "https://gh-proxy.org/",
            "https://gh-proxy.com/",
            "https://edgeone.gh-proxy.org/",
            "https://hk.gh-proxy.org/",
            "",
        ]
        prefixes = gh_mirrors if prefer_domestic else ["", *gh_mirrors[:-1]]
        urls = [p + raw_url for p in prefixes]
        audio_root = dest_dir / "audio"
        extract_dir = audio_root / model_id
        archive_dest = audio_root / f"{model_id}.tar.bz2"

        with self._lock:
            if model_id in self._tasks and self._tasks[model_id]["status"] == "downloading":
                return dict(self._tasks[model_id])
            cancel_evt = threading.Event()
            pause_evt = threading.Event()
            self._cancels[model_id] = cancel_evt
            self._pauses[model_id] = pause_evt
            self._active_resps[model_id] = []
            self._meta[model_id] = {
                "kind": "archive",
                "urls": urls,
                "dest": str(archive_dest),
                "extract_dir": str(extract_dir),
            }
            est_mb = round(float(bundle.get("sizeGb") or 0.2) * 1024, 1)
            task = {
                "id": model_id,
                "name": name,
                "kind": "model",
                "status": "downloading",
                "pct": 0,
                "speedMb": 0.0,
                "downloadedMb": 0.0,
                "totalMb": est_mb,
                "stage": "连接语音模型源…",
                "error": None,
                "startedAt": int(time.time()),
            }
            self._tasks[model_id] = task

        t = threading.Thread(
            target=self._run_archive_download,
            args=(model_id, urls, archive_dest, extract_dir, cancel_evt, pause_evt),
            daemon=True,
        )
        t.start()
        return dict(task)

    def _run_archive_download(
        self,
        model_id: str,
        urls: list[str],
        archive_dest: Path,
        extract_dir: Path,
        cancel_evt: threading.Event,
        pause_evt: threading.Event,
    ) -> None:
        def check_stop() -> None:
            if cancel_evt.is_set():
                raise InterruptedError("cancelled")
            if pause_evt.is_set():
                raise _DownloadPaused("paused")

        try:
            archive_dest.parent.mkdir(parents=True, exist_ok=True)
            with self._lock:
                cached = dict(self._meta.get(model_id) or {})
            url = cached.get("resolved_url")
            total = int(cached.get("total") or 0)
            supports_ranges = bool(cached.get("supports_ranges"))
            last_err = None

            if not url:
                for cand_url in urls:
                    check_stop()
                    try:
                        req = urllib.request.Request(
                            cand_url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"}
                        )
                        with urllib.request.urlopen(req, timeout=12) as resp:
                            cr = resp.headers.get("Content-Range") or ""
                            total = (
                                int(cr.split("/")[-1])
                                if "/" in cr
                                else int(resp.headers.get("Content-Length") or 0)
                            )
                            supports_ranges = resp.status == 206
                            url = cand_url
                            break
                    except Exception as exc:
                        last_err = exc
                        continue
                check_stop()
                if not url:
                    raise RuntimeError(f"无法访问语音模型包: {last_err}")
                with self._lock:
                    if model_id in self._meta:
                        self._meta[model_id].update(
                            {"resolved_url": url, "total": total, "supports_ranges": supports_ranges}
                        )

            total_mb = round(total / (1024**2), 1) if total else 0.0
            self._update_progress(model_id, cancel_evt, pause_evt, totalMb=total_mb, stage="下载模型包…")

            tmp = Path(f"{archive_dest}.downloading")
            existing = tmp.stat().st_size if (supports_ranges and tmp.exists()) else 0
            if total and existing >= total:
                existing = 0
            done_bytes = existing
            ses_bytes = 0
            t0 = time.time()

            headers = {"User-Agent": USER_AGENT}
            if existing > 0 and supports_ranges:
                headers["Range"] = f"bytes={existing}-"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp, open(
                tmp, "ab" if existing else "wb"
            ) as f:
                with self._lock:
                    self._active_resps.setdefault(model_id, []).append(resp)
                if not total:
                    total = int(resp.headers.get("Content-Length") or 0)
                while True:
                    check_stop()
                    buf = resp.read(64 * 1024)
                    if not buf:
                        break
                    f.write(buf)
                    done_bytes += len(buf)
                    ses_bytes += len(buf)
                    pct = min(90, int(done_bytes * 90 / total)) if total else 50
                    spd = ses_bytes / max(time.time() - t0, 0.1) / (1024**2)
                    self._update_progress(
                        model_id,
                        cancel_evt,
                        pause_evt,
                        pct=pct,
                        speedMb=round(spd, 2),
                        downloadedMb=round(done_bytes / (1024**2), 1),
                    )
            tmp.replace(archive_dest)
            check_stop()

            self._update_progress(model_id, cancel_evt, pause_evt, pct=92, speedMb=0.0, stage="解压语音模型…")
            tmp_extract = extract_dir.parent / f".tmp_{extract_dir.name}"
            if tmp_extract.exists():
                shutil.rmtree(tmp_extract, ignore_errors=True)
            tmp_extract.mkdir(parents=True, exist_ok=True)
            base_resolved = tmp_extract.resolve()
            with tarfile.open(archive_dest, "r:bz2") as tf:
                for member in tf.getmembers():
                    check_stop()
                    if member.issym() or member.islnk():
                        continue
                    target_path = (tmp_extract / member.name).resolve()
                    if not target_path.is_relative_to(base_resolved):
                        continue
                    if member.isdir():
                        target_path.mkdir(parents=True, exist_ok=True)
                    elif member.isfile():
                        target_path.parent.mkdir(parents=True, exist_ok=True)
                        src = tf.extractfile(member)
                        if src is not None:
                            with open(target_path, "wb") as dst:
                                shutil.copyfileobj(src, dst)

            if extract_dir.exists():
                shutil.rmtree(extract_dir, ignore_errors=True)
            tmp_extract.replace(extract_dir)
            archive_dest.unlink(missing_ok=True)

            with self._lock:
                if model_id in self._tasks:
                    self._tasks[model_id].update(
                        {
                            "status": "done",
                            "pct": 100,
                            "speedMb": 0.0,
                            "downloadedMb": total_mb or round(done_bytes / (1024**2), 1),
                            "totalMb": total_mb or round(done_bytes / (1024**2), 1),
                            "stage": "已完成",
                        }
                    )
        except _DownloadPaused:
            with self._lock:
                if model_id in self._tasks:
                    self._tasks[model_id].update(
                        {"status": "paused", "speedMb": 0.0, "stage": "已暂停", "error": None}
                    )
        except InterruptedError:
            self._cleanup_partials(archive_dest)
            archive_dest.unlink(missing_ok=True)
            with self._lock:
                if model_id in self._tasks:
                    self._tasks[model_id].update(
                        {"status": "cancelled", "speedMb": 0.0, "stage": "已取消", "error": None}
                    )
        except Exception as exc:
            if cancel_evt.is_set():
                self._cleanup_partials(archive_dest)
                archive_dest.unlink(missing_ok=True)
                with self._lock:
                    if model_id in self._tasks:
                        self._tasks[model_id].update(
                            {"status": "cancelled", "speedMb": 0.0, "stage": "已取消", "error": None}
                        )
            elif pause_evt.is_set():
                with self._lock:
                    if model_id in self._tasks:
                        self._tasks[model_id].update(
                            {"status": "paused", "speedMb": 0.0, "stage": "已暂停", "error": None}
                        )
            else:
                with self._lock:
                    if model_id in self._tasks:
                        self._tasks[model_id].update(
                            {"status": "error", "speedMb": 0.0, "stage": "失败", "error": str(exc)}
                        )

    def _cleanup_partials(self, dest: Path) -> None:
        for _ in range(3):
            leftovers = False
            targets = list(dest.parent.glob(f"{dest.name}.part*")) + [
                Path(f"{dest}.downloading"),
                Path(f"{dest}.merging"),
            ]
            for p in targets:
                try:
                    if p.exists():
                        p.unlink(missing_ok=True)
                except OSError:
                    leftovers = True
            if not leftovers:
                return
            time.sleep(0.15)

    def _update_progress(
        self, model_id: str, cancel_evt: threading.Event, pause_evt: threading.Event, **kwargs: Any
    ) -> None:
        if cancel_evt.is_set() or pause_evt.is_set():
            return
        with self._lock:
            t = self._tasks.get(model_id)
            if t and t.get("status") == "downloading":
                t.update(kwargs)

    def _run_download(
        self,
        model_id: str,
        urls: list[str],
        dest: Path,
        cancel_evt: threading.Event,
        pause_evt: threading.Event,
    ) -> None:
        def check_stop() -> None:
            if cancel_evt.is_set():
                raise InterruptedError("cancelled")
            if pause_evt.is_set():
                raise _DownloadPaused("paused")

        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with self._lock:
                cached = dict(self._meta.get(model_id) or {})
            url = cached.get("resolved_url")
            total = int(cached.get("total") or 0)
            supports_ranges = bool(cached.get("supports_ranges"))
            last_err = None

            if not url:
                for cand_url in urls:
                    check_stop()
                    try:
                        req = urllib.request.Request(
                            cand_url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"}
                        )
                        with urllib.request.urlopen(req, timeout=10) as resp:
                            cr = resp.headers.get("Content-Range") or ""
                            total = (
                                int(cr.split("/")[-1])
                                if "/" in cr
                                else int(resp.headers.get("Content-Length") or 0)
                            )
                            supports_ranges = resp.status == 206
                            url = cand_url
                            break
                    except Exception as exc:
                        last_err = exc
                        continue

                check_stop()
                if not url:
                    raise RuntimeError(f"所有镜像源均无法访问该文件: {last_err}")
                with self._lock:
                    if model_id in self._meta:
                        self._meta[model_id].update(
                            {"resolved_url": url, "total": total, "supports_ranges": supports_ranges}
                        )

            total_mb = round(total / (1024**2), 1) if total else 0.0
            self._update_progress(model_id, cancel_evt, pause_evt, totalMb=total_mb, stage="下载中…")

            if dest.exists() and total > 0 and dest.stat().st_size == total:
                with self._lock:
                    if model_id in self._tasks:
                        self._tasks[model_id].update(
                            {"status": "done", "pct": 100, "downloadedMb": total_mb, "stage": "已完成"}
                        )
                return

            threads = 8 if supports_ranges and total > 16 * 1024 * 1024 else 1
            t0 = time.time()
            done_bytes = [0]
            session_bytes = [0]
            byte_lock = threading.Lock()

            if threads == 1:
                tmp = Path(f"{dest}.downloading")
                existing = tmp.stat().st_size if (supports_ranges and tmp.exists()) else 0
                if total and existing >= total:
                    existing = 0
                done_bytes[0] = existing
                headers = {"User-Agent": USER_AGENT}
                if existing > 0 and supports_ranges:
                    headers["Range"] = f"bytes={existing}-"
                r = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(r, timeout=20) as resp, open(
                    tmp, "ab" if existing else "wb"
                ) as f:
                    with self._lock:
                        self._active_resps.setdefault(model_id, []).append(resp)
                    while True:
                        check_stop()
                        buf = resp.read(64 * 1024)
                        if not buf:
                            break
                        f.write(buf)
                        done_bytes[0] += len(buf)
                        session_bytes[0] += len(buf)
                        pct = int(done_bytes[0] * 100 / total) if total else 0
                        speed = session_bytes[0] / max(time.time() - t0, 0.1) / (1024**2)
                        self._update_progress(
                            model_id,
                            cancel_evt,
                            pause_evt,
                            pct=pct,
                            speedMb=round(speed, 2),
                            downloadedMb=round(done_bytes[0] / (1024**2), 1),
                        )
                tmp.replace(dest)
            else:
                chunk_size = total // threads
                ranges = [
                    (i * chunk_size, total - 1 if i == threads - 1 else (i + 1) * chunk_size - 1)
                    for i in range(threads)
                ]

                def fetch_part(s: int, e: int) -> None:
                    part = Path(f"{dest}.part{s}")
                    existing = part.stat().st_size if part.exists() else 0
                    expected = e - s + 1
                    if existing == expected:
                        with byte_lock:
                            done_bytes[0] += existing
                        return
                    if existing > expected:
                        part.unlink(missing_ok=True)
                        existing = 0
                    if existing > 0:
                        with byte_lock:
                            done_bytes[0] += existing
                    for attempt in range(6):
                        check_stop()
                        try:
                            r = urllib.request.Request(
                                url,
                                headers={
                                    "User-Agent": USER_AGENT,
                                    "Range": f"bytes={s + existing}-{e}",
                                },
                            )
                            with urllib.request.urlopen(r, timeout=20) as resp, open(
                                part, "ab" if existing else "wb"
                            ) as f:
                                with self._lock:
                                    self._active_resps.setdefault(model_id, []).append(resp)
                                while True:
                                    check_stop()
                                    buf = resp.read(64 * 1024)
                                    if not buf:
                                        break
                                    f.write(buf)
                                    existing += len(buf)
                                    with byte_lock:
                                        done_bytes[0] += len(buf)
                                        session_bytes[0] += len(buf)
                                        cur = done_bytes[0]
                                        ses = session_bytes[0]
                                    pct = min(99, int(cur * 100 / total))
                                    speed = ses / max(time.time() - t0, 0.1) / (1024**2)
                                    self._update_progress(
                                        model_id,
                                        cancel_evt,
                                        pause_evt,
                                        pct=pct,
                                        speedMb=round(speed, 2),
                                        downloadedMb=round(cur / (1024**2), 1),
                                    )
                            if existing == expected:
                                return
                        except (InterruptedError, _DownloadPaused):
                            raise
                        except Exception:
                            check_stop()
                            if attempt == 5:
                                raise
                            time.sleep(2 * (attempt + 1))

                pool = concurrent.futures.ThreadPoolExecutor(max_workers=threads)
                futs = [pool.submit(fetch_part, s, e) for s, e in ranges]
                first_err: BaseException | None = None
                try:
                    for fut in futs:
                        try:
                            fut.result()
                        except BaseException as exc:
                            if first_err is None:
                                first_err = exc
                            if cancel_evt.is_set() or pause_evt.is_set():
                                break
                finally:
                    if cancel_evt.is_set() or pause_evt.is_set():
                        self._close_active_resps(model_id)
                        pool.shutdown(wait=False, cancel_futures=True)
                    else:
                        pool.shutdown(wait=True)
                check_stop()
                if first_err is not None:
                    raise first_err

                check_stop()
                self._update_progress(model_id, cancel_evt, pause_evt, stage="合并文件中…", speedMb=0.0)

                tmp_out = Path(f"{dest}.merging")
                with open(tmp_out, "wb") as out_f:
                    for s, _ in ranges:
                        check_stop()
                        part = Path(f"{dest}.part{s}")
                        with open(part, "rb") as in_f:
                            while True:
                                buf = in_f.read(4 * 1024 * 1024)
                                if not buf:
                                    break
                                out_f.write(buf)
                tmp_out.replace(dest)
                for s, _ in ranges:
                    Path(f"{dest}.part{s}").unlink(missing_ok=True)

            with self._lock:
                if model_id in self._tasks:
                    self._tasks[model_id].update(
                        {
                            "status": "done",
                            "pct": 100,
                            "speedMb": 0.0,
                            "downloadedMb": total_mb,
                            "stage": "已完成",
                        }
                    )
        except _DownloadPaused:
            # Keep .part* chunks intact so resume picks up cleanly from exact byte offset
            with self._lock:
                if model_id in self._tasks:
                    self._tasks[model_id].update(
                        {"status": "paused", "speedMb": 0.0, "stage": "已暂停", "error": None}
                    )
        except InterruptedError:
            self._cleanup_partials(dest)
            with self._lock:
                if model_id in self._tasks:
                    self._tasks[model_id].update(
                        {"status": "cancelled", "speedMb": 0.0, "stage": "已取消", "error": None}
                    )
        except Exception as exc:
            if cancel_evt.is_set():
                self._cleanup_partials(dest)
                with self._lock:
                    if model_id in self._tasks:
                        self._tasks[model_id].update(
                            {"status": "cancelled", "speedMb": 0.0, "stage": "已取消", "error": None}
                        )
            elif pause_evt.is_set():
                with self._lock:
                    if model_id in self._tasks:
                        self._tasks[model_id].update(
                            {"status": "paused", "speedMb": 0.0, "stage": "已暂停", "error": None}
                        )
            else:
                with self._lock:
                    if model_id in self._tasks:
                        self._tasks[model_id].update(
                            {"status": "error", "speedMb": 0.0, "stage": "失败", "error": str(exc)}
                        )
