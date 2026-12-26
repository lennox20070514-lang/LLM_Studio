"""stable-diffusion.cpp (sd-server.exe) process manager, image & video bundle discovery & generation proxy."""

from __future__ import annotations

import atexit
import base64
import json
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from server.paths import (
    DEFAULT_IMAGE_DIR,
    DEFAULT_VIDEO_DIR,
    IMAGES_OUT_DIR,
    SD_LOG,
    SD_SERVER_BIN,
    VIDEOS_OUT_DIR,
)

SD_INTERNAL_HOST = "127.0.0.1"
SD_INTERNAL_PORT = 18081
SD_INTERNAL_BASE = f"http://{SD_INTERNAL_HOST}:{SD_INTERNAL_PORT}"

# Verified one-click ready-to-run image model bundles (shared VAE / encoders auto-reused)
IMAGE_BUNDLES: list[dict[str, Any]] = [
    {
        "id": "z-image-turbo",
        "name": "Z-Image-Turbo",
        "author": "Tongyi / leejet",
        "vramGb": 5.8,
        "sizeGb": 6.12,
        "estMetric": "~5s/图",
        "defaultSize": "1024x1024",
        "steps": 9,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "leejet/Z-Image-Turbo-GGUF",
                "file": "z_image_turbo-Q4_K.gguf",
                "sizeGb": 3.60,
            },
            {
                "slot": "llm",
                "subdir": "encoders",
                "repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF",
                "file": "Qwen3-4B-Instruct-2507-Q4_0.gguf",
                "sizeGb": 2.21,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "lodestones/Chroma",
                "file": "ae.safetensors",
                "sizeGb": 0.31,
            },
        ],
    },
    {
        "id": "flux-2-klein-4b",
        "name": "FLUX.2 Klein 4B 超轻",
        "author": "black-forest-labs / unsloth",
        "refMode": "ref",
        "vramGb": 4.6,
        "sizeGb": 4.81,
        "estMetric": "~3s/图",
        "defaultSize": "1024x1024",
        "steps": 4,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "unsloth/FLUX.2-klein-4B-GGUF",
                "file": "flux-2-klein-4b-Q4_0.gguf",
                "sizeGb": 2.29,
            },
            {
                "slot": "llm",
                "subdir": "encoders",
                "repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF",
                "file": "Qwen3-4B-Instruct-2507-Q4_0.gguf",
                "sizeGb": 2.21,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/flux2-dev",
                "file": "split_files/vae/flux2-vae.safetensors",
                "sizeGb": 0.31,
            },
        ],
    },
    {
        "id": "flux-2-klein-9b",
        "name": "FLUX.2 Klein 9B 精绘",
        "author": "black-forest-labs / unsloth",
        "refMode": "ref",
        "vramGb": 8.6,
        "sizeGb": 10.27,
        "estMetric": "~6s/图",
        "defaultSize": "1024x1024",
        "steps": 4,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "unsloth/FLUX.2-klein-9B-GGUF",
                "file": "flux-2-klein-9b-Q4_K_M.gguf",
                "sizeGb": 5.28,
            },
            {
                "slot": "llm",
                "subdir": "encoders",
                "repo": "unsloth/Qwen3-8B-GGUF",
                "file": "Qwen3-8B-Q4_K_M.gguf",
                "sizeGb": 4.68,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/flux2-dev",
                "file": "split_files/vae/flux2-vae.safetensors",
                "sizeGb": 0.31,
            },
        ],
    },
    {
        "id": "z-image-turbo-q8",
        "name": "Z-Image-Turbo Q8 高画质",
        "author": "Tongyi / leejet",
        "vramGb": 8.2,
        "sizeGb": 8.65,
        "estMetric": "~7s/图",
        "defaultSize": "1024x1024",
        "steps": 9,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "leejet/Z-Image-Turbo-GGUF",
                "file": "z_image_turbo-Q8_0.gguf",
                "sizeGb": 6.13,
            },
            {
                "slot": "llm",
                "subdir": "encoders",
                "repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF",
                "file": "Qwen3-4B-Instruct-2507-Q4_0.gguf",
                "sizeGb": 2.21,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "lodestones/Chroma",
                "file": "ae.safetensors",
                "sizeGb": 0.31,
            },
        ],
    },
    {
        "id": "flux-schnell",
        "name": "FLUX.1 schnell",
        "author": "black-forest-labs",
        "vramGb": 8.4,
        "sizeGb": 9.55,
        "estMetric": "~6s/图",
        "defaultSize": "1024x1024",
        "steps": 4,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "city96/FLUX.1-schnell-gguf",
                "file": "flux1-schnell-Q4_0.gguf",
                "sizeGb": 6.31,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "lodestones/Chroma",
                "file": "ae.safetensors",
                "sizeGb": 0.31,
            },
            {
                "slot": "clip_l",
                "subdir": "encoders",
                "repo": "comfyanonymous/flux_text_encoders",
                "file": "clip_l.safetensors",
                "sizeGb": 0.23,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/t5-v1_1-xxl-encoder-gguf",
                "file": "t5-v1_1-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 2.70,
            },
        ],
    },
    {
        "id": "flux-dev",
        "name": "FLUX.1 dev 旗舰",
        "author": "black-forest-labs",
        "vramGb": 8.6,
        "sizeGb": 9.56,
        "estMetric": "~18s/图",
        "defaultSize": "1024x1024",
        "steps": 20,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "city96/FLUX.1-dev-gguf",
                "file": "flux1-dev-Q4_0.gguf",
                "sizeGb": 6.32,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "lodestones/Chroma",
                "file": "ae.safetensors",
                "sizeGb": 0.31,
            },
            {
                "slot": "clip_l",
                "subdir": "encoders",
                "repo": "comfyanonymous/flux_text_encoders",
                "file": "clip_l.safetensors",
                "sizeGb": 0.23,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/t5-v1_1-xxl-encoder-gguf",
                "file": "t5-v1_1-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 2.70,
            },
        ],
    },
    {
        "id": "flux-krea-dev",
        "name": "FLUX.1 Krea 写实摄影",
        "author": "Krea / QuantStack",
        "vramGb": 8.6,
        "sizeGb": 9.57,
        "estMetric": "~18s/图",
        "defaultSize": "1024x1024",
        "steps": 20,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "QuantStack/FLUX.1-Krea-dev-GGUF",
                "file": "flux1-krea-dev-Q4_K_S.gguf",
                "sizeGb": 6.33,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "lodestones/Chroma",
                "file": "ae.safetensors",
                "sizeGb": 0.31,
            },
            {
                "slot": "clip_l",
                "subdir": "encoders",
                "repo": "comfyanonymous/flux_text_encoders",
                "file": "clip_l.safetensors",
                "sizeGb": 0.23,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/t5-v1_1-xxl-encoder-gguf",
                "file": "t5-v1_1-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 2.70,
            },
        ],
    },
    {
        "id": "flux-kontext-dev",
        "name": "FLUX.1 Kontext 构图精控",
        "author": "BFL / QuantStack",
        "refMode": "ref",
        "vramGb": 8.6,
        "sizeGb": 9.57,
        "estMetric": "~18s/图",
        "defaultSize": "1024x1024",
        "steps": 20,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "QuantStack/FLUX.1-Kontext-dev-GGUF",
                "file": "flux1-kontext-dev-Q4_K_S.gguf",
                "sizeGb": 6.33,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "lodestones/Chroma",
                "file": "ae.safetensors",
                "sizeGb": 0.31,
            },
            {
                "slot": "clip_l",
                "subdir": "encoders",
                "repo": "comfyanonymous/flux_text_encoders",
                "file": "clip_l.safetensors",
                "sizeGb": 0.23,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/t5-v1_1-xxl-encoder-gguf",
                "file": "t5-v1_1-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 2.70,
            },
        ],
    },
    {
        "id": "juggernaut-xl-v9",
        "name": "Juggernaut XL v9 写实人像",
        "author": "RunDiffusion",
        "vramGb": 7.2,
        "sizeGb": 6.62,
        "estMetric": "~6s/图",
        "defaultSize": "1024x1024",
        "steps": 25,
        "cfgScale": 5.0,
        "samplingMethod": "dpm++2m",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "RunDiffusion/Juggernaut-XL-v9",
                "file": "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors",
                "sizeGb": 6.62,
            },
        ],
    },
    {
        "id": "animagine-xl-4",
        "name": "Animagine XL 4.0 二次元",
        "author": "cagliostrolab",
        "vramGb": 7.0,
        "sizeGb": 6.46,
        "estMetric": "~6s/图",
        "defaultSize": "1024x1024",
        "steps": 25,
        "cfgScale": 5.0,
        "samplingMethod": "euler_a",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "cagliostrolab/animagine-xl-4.0",
                "file": "animagine-xl-4.0-opt.safetensors",
                "sizeGb": 6.46,
            },
        ],
    },
    {
        "id": "sdxl-turbo",
        "name": "SDXL Turbo 极速",
        "author": "stabilityai",
        "vramGb": 6.8,
        "sizeGb": 6.46,
        "estMetric": "~2s/图",
        "defaultSize": "512x512",
        "steps": 4,
        "cfgScale": 1.0,
        "samplingMethod": "euler_a",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "stabilityai/sdxl-turbo",
                "file": "sd_xl_turbo_1.0_fp16.safetensors",
                "sizeGb": 6.46,
            },
        ],
    },
    {
        "id": "sdxl-base-1.0",
        "name": "SDXL 1.0 Base 标准",
        "author": "stabilityai",
        "vramGb": 7.0,
        "sizeGb": 6.46,
        "estMetric": "~7s/图",
        "defaultSize": "1024x1024",
        "steps": 25,
        "cfgScale": 6.0,
        "samplingMethod": "euler_a",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "stabilityai/stable-diffusion-xl-base-1.0",
                "file": "sd_xl_base_1.0.safetensors",
                "sizeGb": 6.46,
            },
        ],
    },
    {
        "id": "sd-1.5",
        "name": "Stable Diffusion 1.5 经典超轻",
        "author": "stable-diffusion-v1-5",
        "vramGb": 3.8,
        "sizeGb": 3.97,
        "estMetric": "~1.5s/图",
        "defaultSize": "512x512",
        "steps": 20,
        "cfgScale": 7.0,
        "samplingMethod": "euler_a",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "stable-diffusion-v1-5/stable-diffusion-v1-5",
                "file": "v1-5-pruned-emaonly.safetensors",
                "sizeGb": 3.97,
            },
        ],
    },
    {
        "id": "qwen-image",
        "name": "Qwen-Image",
        "author": "Qwen / QuantStack",
        "vramGb": 9.4,
        "sizeGb": 12.94,
        "estMetric": "~14s/图",
        "defaultSize": "1024x1024",
        "steps": 20,
        "cfgScale": 2.5,
        "samplingMethod": "euler",
        "flowShift": 3.0,
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "QuantStack/Qwen-Image-GGUF",
                "file": "Qwen_Image-Q3_K_S.gguf",
                "sizeGb": 8.34,
            },
            {
                "slot": "llm",
                "subdir": "encoders",
                "repo": "mradermacher/Qwen2.5-VL-7B-Instruct-GGUF",
                "file": "Qwen2.5-VL-7B-Instruct.Q4_K_M.gguf",
                "sizeGb": 4.36,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Qwen-Image_ComfyUI",
                "file": "split_files/vae/qwen_image_vae.safetensors",
                "sizeGb": 0.24,
            },
        ],
    },
    {
        "id": "flux-2-klein-4b-q8",
        "name": "FLUX.2 Klein 4B Q8 高画质",
        "author": "black-forest-labs / unsloth",
        "refMode": "ref",
        "vramGb": 6.4,
        "sizeGb": 6.53,
        "estMetric": "~4s/图",
        "defaultSize": "1024x1024",
        "steps": 4,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "unsloth/FLUX.2-klein-4B-GGUF",
                "file": "flux-2-klein-4b-Q8_0.gguf",
                "sizeGb": 4.01,
            },
            {
                "slot": "llm",
                "subdir": "encoders",
                "repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF",
                "file": "Qwen3-4B-Instruct-2507-Q4_0.gguf",
                "sizeGb": 2.21,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/flux2-dev",
                "file": "split_files/vae/flux2-vae.safetensors",
                "sizeGb": 0.31,
            },
        ],
    },
    {
        "id": "flux-2-klein-9b-q8",
        "name": "FLUX.2 Klein 9B Q8 旗舰",
        "author": "black-forest-labs / unsloth",
        "refMode": "ref",
        "vramGb": 11.4,
        "sizeGb": 14.53,
        "estMetric": "~9s/图",
        "defaultSize": "1024x1024",
        "steps": 4,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "unsloth/FLUX.2-klein-9B-GGUF",
                "file": "flux-2-klein-9b-Q8_0.gguf",
                "sizeGb": 9.54,
            },
            {
                "slot": "llm",
                "subdir": "encoders",
                "repo": "unsloth/Qwen3-8B-GGUF",
                "file": "Qwen3-8B-Q4_K_M.gguf",
                "sizeGb": 4.68,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/flux2-dev",
                "file": "split_files/vae/flux2-vae.safetensors",
                "sizeGb": 0.31,
            },
        ],
    },
    {
        "id": "z-image-turbo-q6",
        "name": "Z-Image-Turbo Q6 均衡",
        "author": "Tongyi / leejet",
        "vramGb": 7.0,
        "sizeGb": 7.42,
        "estMetric": "~6s/图",
        "defaultSize": "1024x1024",
        "steps": 9,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "leejet/Z-Image-Turbo-GGUF",
                "file": "z_image_turbo-Q6_K.gguf",
                "sizeGb": 4.90,
            },
            {
                "slot": "llm",
                "subdir": "encoders",
                "repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF",
                "file": "Qwen3-4B-Instruct-2507-Q4_0.gguf",
                "sizeGb": 2.21,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "lodestones/Chroma",
                "file": "ae.safetensors",
                "sizeGb": 0.31,
            },
        ],
    },
    {
        "id": "flux-schnell-q8",
        "name": "FLUX.1 schnell Q8 极速精绘",
        "author": "black-forest-labs / city96",
        "vramGb": 12.8,
        "sizeGb": 15.06,
        "estMetric": "~8s/图",
        "defaultSize": "1024x1024",
        "steps": 4,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "city96/FLUX.1-schnell-gguf",
                "file": "flux1-schnell-Q8_0.gguf",
                "sizeGb": 11.82,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "lodestones/Chroma",
                "file": "ae.safetensors",
                "sizeGb": 0.31,
            },
            {
                "slot": "clip_l",
                "subdir": "encoders",
                "repo": "comfyanonymous/flux_text_encoders",
                "file": "clip_l.safetensors",
                "sizeGb": 0.23,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/t5-v1_1-xxl-encoder-gguf",
                "file": "t5-v1_1-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 2.70,
            },
        ],
    },
    {
        "id": "flux-dev-q8",
        "name": "FLUX.1 dev Q8 极致画质",
        "author": "black-forest-labs / city96",
        "vramGb": 13.0,
        "sizeGb": 15.08,
        "estMetric": "~22s/图",
        "defaultSize": "1024x1024",
        "steps": 20,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "city96/FLUX.1-dev-gguf",
                "file": "flux1-dev-Q8_0.gguf",
                "sizeGb": 11.84,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "lodestones/Chroma",
                "file": "ae.safetensors",
                "sizeGb": 0.31,
            },
            {
                "slot": "clip_l",
                "subdir": "encoders",
                "repo": "comfyanonymous/flux_text_encoders",
                "file": "clip_l.safetensors",
                "sizeGb": 0.23,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/t5-v1_1-xxl-encoder-gguf",
                "file": "t5-v1_1-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 2.70,
            },
        ],
    },
    {
        "id": "flux-kontext-dev-q6",
        "name": "FLUX.1 Kontext Q6 精修",
        "author": "BFL / QuantStack",
        "refMode": "ref",
        "vramGb": 11.2,
        "sizeGb": 12.41,
        "estMetric": "~20s/图",
        "defaultSize": "1024x1024",
        "steps": 20,
        "cfgScale": 1.0,
        "samplingMethod": "euler",
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "QuantStack/FLUX.1-Kontext-dev-GGUF",
                "file": "flux1-kontext-dev-Q6_K.gguf",
                "sizeGb": 9.17,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "lodestones/Chroma",
                "file": "ae.safetensors",
                "sizeGb": 0.31,
            },
            {
                "slot": "clip_l",
                "subdir": "encoders",
                "repo": "comfyanonymous/flux_text_encoders",
                "file": "clip_l.safetensors",
                "sizeGb": 0.23,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/t5-v1_1-xxl-encoder-gguf",
                "file": "t5-v1_1-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 2.70,
            },
        ],
    },
    {
        "id": "qwen-image-edit",
        "name": "Qwen-Image-Edit 指令修图",
        "author": "Qwen / QuantStack",
        "refMode": "ref",
        "vramGb": 9.4,
        "sizeGb": 12.94,
        "estMetric": "~14s/图",
        "defaultSize": "1024x1024",
        "steps": 20,
        "cfgScale": 2.5,
        "samplingMethod": "euler",
        "flowShift": 3.0,
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "QuantStack/Qwen-Image-Edit-GGUF",
                "file": "Qwen_Image_Edit-Q3_K_S.gguf",
                "sizeGb": 8.34,
            },
            {
                "slot": "llm",
                "subdir": "encoders",
                "repo": "mradermacher/Qwen2.5-VL-7B-Instruct-GGUF",
                "file": "Qwen2.5-VL-7B-Instruct.Q4_K_M.gguf",
                "sizeGb": 4.36,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Qwen-Image_ComfyUI",
                "file": "split_files/vae/qwen_image_vae.safetensors",
                "sizeGb": 0.24,
            },
        ],
    },
    {
        "id": "qwen-image-q4",
        "name": "Qwen-Image Q4 中文海报高精",
        "author": "Qwen / QuantStack",
        "vramGb": 12.8,
        "sizeGb": 16.77,
        "estMetric": "~18s/图",
        "defaultSize": "1024x1024",
        "steps": 20,
        "cfgScale": 2.5,
        "samplingMethod": "euler",
        "flowShift": 3.0,
        "offloadToCpu": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "QuantStack/Qwen-Image-GGUF",
                "file": "Qwen_Image-Q4_K_M.gguf",
                "sizeGb": 12.17,
            },
            {
                "slot": "llm",
                "subdir": "encoders",
                "repo": "mradermacher/Qwen2.5-VL-7B-Instruct-GGUF",
                "file": "Qwen2.5-VL-7B-Instruct.Q4_K_M.gguf",
                "sizeGb": 4.36,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Qwen-Image_ComfyUI",
                "file": "split_files/vae/qwen_image_vae.safetensors",
                "sizeGb": 0.24,
            },
        ],
    },
    {
        "id": "realvis-xl-v5-lightning",
        "name": "RealVisXL V5.0 Lightning 极速写实",
        "author": "SG161222",
        "vramGb": 7.0,
        "sizeGb": 6.46,
        "estMetric": "~2.5s/图",
        "defaultSize": "1024x1024",
        "steps": 5,
        "cfgScale": 1.8,
        "samplingMethod": "dpm++2m",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "SG161222/RealVisXL_V5.0_Lightning",
                "file": "RealVisXL_V5.0_Lightning_fp16.safetensors",
                "sizeGb": 6.46,
            },
        ],
    },
    {
        "id": "realvis-xl-v5",
        "name": "RealVisXL V5.0 摄影写实",
        "author": "SG161222",
        "vramGb": 7.0,
        "sizeGb": 6.46,
        "estMetric": "~6s/图",
        "defaultSize": "1024x1024",
        "steps": 25,
        "cfgScale": 5.0,
        "samplingMethod": "dpm++2m",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "SG161222/RealVisXL_V5.0",
                "file": "RealVisXL_V5.0_fp16.safetensors",
                "sizeGb": 6.46,
            },
        ],
    },
    {
        "id": "dreamshaper-xl-turbo",
        "name": "DreamShaper XL Turbo 万能极速",
        "author": "Lykon",
        "vramGb": 7.0,
        "sizeGb": 6.46,
        "estMetric": "~2.5s/图",
        "defaultSize": "1024x1024",
        "steps": 6,
        "cfgScale": 2.0,
        "samplingMethod": "dpm++2m",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "Lykon/dreamshaper-xl-v2-turbo",
                "file": "DreamShaperXL_Turbo_v2_1.safetensors",
                "sizeGb": 6.46,
            },
        ],
    },
    {
        "id": "noobai-xl-1.1",
        "name": "NoobAI XL 1.1 二次元旗舰",
        "author": "Laxhar",
        "vramGb": 7.2,
        "sizeGb": 6.62,
        "estMetric": "~6s/图",
        "defaultSize": "1024x1024",
        "steps": 24,
        "cfgScale": 5.5,
        "samplingMethod": "euler_a",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "Laxhar/noobai-XL-1.1",
                "file": "NoobAI-XL-v1.1.safetensors",
                "sizeGb": 6.62,
            },
        ],
    },
    {
        "id": "illustrious-xl-0.1",
        "name": "Illustrious XL 二次元插画",
        "author": "OnomaAI",
        "vramGb": 7.0,
        "sizeGb": 6.46,
        "estMetric": "~6s/图",
        "defaultSize": "1024x1024",
        "steps": 24,
        "cfgScale": 5.5,
        "samplingMethod": "euler_a",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "OnomaAIResearch/Illustrious-xl-early-release-v0",
                "file": "Illustrious-XL-v0.1.safetensors",
                "sizeGb": 6.46,
            },
        ],
    },
    {
        "id": "playground-v2.5",
        "name": "Playground v2.5 极高审美",
        "author": "playgroundai",
        "vramGb": 7.0,
        "sizeGb": 6.46,
        "estMetric": "~6s/图",
        "defaultSize": "1024x1024",
        "steps": 25,
        "cfgScale": 3.5,
        "samplingMethod": "euler_a",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "playgroundai/playground-v2.5-1024px-aesthetic",
                "file": "playground-v2.5-1024px-aesthetic.fp16.safetensors",
                "sizeGb": 6.46,
            },
        ],
    },
    {
        "id": "animagine-xl-3.1",
        "name": "Animagine XL 3.1 经典动漫",
        "author": "cagliostrolab",
        "vramGb": 7.0,
        "sizeGb": 6.46,
        "estMetric": "~6s/图",
        "defaultSize": "1024x1024",
        "steps": 24,
        "cfgScale": 6.0,
        "samplingMethod": "euler_a",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "cagliostrolab/animagine-xl-3.1",
                "file": "animagine-xl-3.1.safetensors",
                "sizeGb": 6.46,
            },
        ],
    },
    {
        "id": "dreamshaper-8-lcm",
        "name": "DreamShaper 8 LCM 超轻极速",
        "author": "Lykon",
        "vramGb": 2.8,
        "sizeGb": 1.99,
        "estMetric": "~1s/图",
        "defaultSize": "512x512",
        "steps": 6,
        "cfgScale": 1.8,
        "samplingMethod": "lcm",
        "offloadToCpu": False,
        "files": [
            {
                "slot": "model",
                "subdir": "checkpoints",
                "repo": "Lykon/DreamShaper",
                "file": "DreamShaper8_LCM.safetensors",
                "sizeGb": 1.99,
            },
        ],
    },
]

# Verified one-click ready-to-run video model bundles (Wan 2.1 / 2.2 on sd-server.exe)
VIDEO_BUNDLES: list[dict[str, Any]] = [
    {
        "id": "wan-2.2-5b",
        "name": "Wan 2.2 TI2V 5B（Q4 均衡）",
        "author": "Wan-AI / unsloth",
        "vramGb": 8.5,
        "sizeGb": 7.91,
        "estMetric": "~45s/段 · 480P",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 5.0,
        "samplingMethod": "euler",
        "flowShift": 5.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "unsloth/Wan2.2-TI2V-5B-GGUF",
                "file": "Wan2.2-TI2V-5B-Q4_K_M.gguf",
                "sizeGb": 3.20,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
                "file": "split_files/vae/wan2.2_vae.safetensors",
                "sizeGb": 1.31,
            },
        ],
    },
    {
        "id": "wan-2.2-5b-q3",
        "name": "Wan 2.2 TI2V 5B（Q3 超轻）",
        "author": "Wan-AI / unsloth",
        "vramGb": 7.2,
        "sizeGb": 7.08,
        "estMetric": "~38s/段 · 480P",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 5.0,
        "samplingMethod": "euler",
        "flowShift": 5.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "unsloth/Wan2.2-TI2V-5B-GGUF",
                "file": "Wan2.2-TI2V-5B-Q3_K_M.gguf",
                "sizeGb": 2.37,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
                "file": "split_files/vae/wan2.2_vae.safetensors",
                "sizeGb": 1.31,
            },
        ],
    },
    {
        "id": "wan-2.2-5b-q6",
        "name": "Wan 2.2 TI2V 5B（Q6 高清）",
        "author": "Wan-AI / unsloth",
        "vramGb": 9.2,
        "sizeGb": 8.63,
        "estMetric": "~52s/段 · 480P",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 5.0,
        "samplingMethod": "euler",
        "flowShift": 5.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "unsloth/Wan2.2-TI2V-5B-GGUF",
                "file": "Wan2.2-TI2V-5B-Q6_K.gguf",
                "sizeGb": 3.92,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
                "file": "split_files/vae/wan2.2_vae.safetensors",
                "sizeGb": 1.31,
            },
        ],
    },
    {
        "id": "wan-2.2-5b-q8",
        "name": "Wan 2.2 TI2V 5B（Q8 精画）",
        "author": "Wan-AI / unsloth",
        "vramGb": 10.2,
        "sizeGb": 9.74,
        "estMetric": "~60s/段 · 480P",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 5.0,
        "samplingMethod": "euler",
        "flowShift": 5.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "unsloth/Wan2.2-TI2V-5B-GGUF",
                "file": "Wan2.2-TI2V-5B-Q8_0.gguf",
                "sizeGb": 5.03,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
                "file": "split_files/vae/wan2.2_vae.safetensors",
                "sizeGb": 1.31,
            },
        ],
    },
    {
        "id": "wan-2.1-1.3b",
        "name": "Wan 2.1 T2V 1.3B 轻量",
        "author": "Wan-AI / Comfy-Org",
        "vramGb": 6.2,
        "sizeGb": 6.28,
        "estMetric": "~25s/段 · 480P",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 6.0,
        "samplingMethod": "euler",
        "flowShift": 8.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/diffusion_models/wan2.1_t2v_1.3B_bf16.safetensors",
                "sizeGb": 2.64,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/vae/wan_2.1_vae.safetensors",
                "sizeGb": 0.24,
            },
        ],
    },
    {
        "id": "wan-2.1-14b-q3",
        "name": "Wan 2.1 T2V 14B（Q3 省显存）",
        "author": "Wan-AI / city96",
        "vramGb": 9.6,
        "sizeGb": 10.76,
        "estMetric": "~75s/段 · 480P",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 6.0,
        "samplingMethod": "euler",
        "flowShift": 8.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "city96/Wan2.1-T2V-14B-gguf",
                "file": "wan2.1-t2v-14b-Q3_K_M.gguf",
                "sizeGb": 7.12,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/vae/wan_2.1_vae.safetensors",
                "sizeGb": 0.24,
            },
        ],
    },
    {
        "id": "wan-2.1-14b",
        "name": "Wan 2.1 T2V 14B（Q4 旗舰）",
        "author": "Wan-AI / city96",
        "vramGb": 10.8,
        "sizeGb": 12.05,
        "estMetric": "~90s/段 · 480P",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 6.0,
        "samplingMethod": "euler",
        "flowShift": 8.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "city96/Wan2.1-T2V-14B-gguf",
                "file": "wan2.1-t2v-14b-Q4_0.gguf",
                "sizeGb": 8.41,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/vae/wan_2.1_vae.safetensors",
                "sizeGb": 0.24,
            },
        ],
    },
    {
        "id": "wan-2.1-14b-q5",
        "name": "Wan 2.1 T2V 14B（Q5 高精）",
        "author": "Wan-AI / city96",
        "vramGb": 11.6,
        "sizeGb": 14.13,
        "estMetric": "~105s/段 · 480P",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 6.0,
        "samplingMethod": "euler",
        "flowShift": 8.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "city96/Wan2.1-T2V-14B-gguf",
                "file": "wan2.1-t2v-14b-Q5_K_M.gguf",
                "sizeGb": 10.49,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/vae/wan_2.1_vae.safetensors",
                "sizeGb": 0.24,
            },
        ],
    },
    {
        "id": "wan-2.2-5b-q2",
        "name": "Wan 2.2 TI2V 5B（Q2 极省显存）",
        "author": "Wan-AI / unsloth",
        "vramGb": 6.4,
        "sizeGb": 6.44,
        "estMetric": "~34s/段 · 480P",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 5.0,
        "samplingMethod": "euler",
        "flowShift": 5.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "unsloth/Wan2.2-TI2V-5B-GGUF",
                "file": "Wan2.2-TI2V-5B-Q2_K.gguf",
                "sizeGb": 1.73,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
                "file": "split_files/vae/wan2.2_vae.safetensors",
                "sizeGb": 1.31,
            },
        ],
    },
    {
        "id": "wan-2.2-5b-q5",
        "name": "Wan 2.2 TI2V 5B（Q5 精均衡）",
        "author": "Wan-AI / unsloth",
        "vramGb": 8.9,
        "sizeGb": 8.26,
        "estMetric": "~48s/段 · 480P",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 5.0,
        "samplingMethod": "euler",
        "flowShift": 5.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "unsloth/Wan2.2-TI2V-5B-GGUF",
                "file": "Wan2.2-TI2V-5B-Q5_K_M.gguf",
                "sizeGb": 3.55,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
                "file": "split_files/vae/wan2.2_vae.safetensors",
                "sizeGb": 1.31,
            },
        ],
    },
    {
        "id": "wan-2.1-i2v-14b-480p-q3",
        "name": "Wan 2.1 I2V 14B 图生视频（Q3 480P）",
        "author": "Wan-AI / city96",
        "vramGb": 10.2,
        "sizeGb": 12.82,
        "estMetric": "~80s/段 · 图生视频",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 5.0,
        "samplingMethod": "euler",
        "flowShift": 8.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "city96/Wan2.1-I2V-14B-480P-gguf",
                "file": "wan2.1-i2v-14b-480p-Q3_K_M.gguf",
                "sizeGb": 8.00,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/vae/wan_2.1_vae.safetensors",
                "sizeGb": 0.24,
            },
            {
                "slot": "clip_vision",
                "subdir": "encoders",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/clip_vision/clip_vision_h.safetensors",
                "sizeGb": 1.18,
            },
        ],
    },
    {
        "id": "wan-2.1-i2v-14b-480p-q4",
        "name": "Wan 2.1 I2V 14B 图生视频（Q4 480P）",
        "author": "Wan-AI / city96",
        "vramGb": 11.4,
        "sizeGb": 14.36,
        "estMetric": "~95s/段 · 图生视频",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 5.0,
        "samplingMethod": "euler",
        "flowShift": 8.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "city96/Wan2.1-I2V-14B-480P-gguf",
                "file": "wan2.1-i2v-14b-480p-Q4_0.gguf",
                "sizeGb": 9.54,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/vae/wan_2.1_vae.safetensors",
                "sizeGb": 0.24,
            },
            {
                "slot": "clip_vision",
                "subdir": "encoders",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/clip_vision/clip_vision_h.safetensors",
                "sizeGb": 1.18,
            },
        ],
    },
    {
        "id": "wan-2.1-i2v-14b-720p-q3",
        "name": "Wan 2.1 I2V 14B 图生视频（Q3 720P）",
        "author": "Wan-AI / city96",
        "vramGb": 11.5,
        "sizeGb": 12.82,
        "estMetric": "~110s/段 · 720P",
        "defaultWidth": 1280,
        "defaultHeight": 720,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 5.0,
        "samplingMethod": "euler",
        "flowShift": 8.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "city96/Wan2.1-I2V-14B-720P-gguf",
                "file": "wan2.1-i2v-14b-720p-Q3_K_M.gguf",
                "sizeGb": 8.00,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/vae/wan_2.1_vae.safetensors",
                "sizeGb": 0.24,
            },
            {
                "slot": "clip_vision",
                "subdir": "encoders",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/clip_vision/clip_vision_h.safetensors",
                "sizeGb": 1.18,
            },
        ],
    },
    {
        "id": "wan-2.1-i2v-14b-720p-q4",
        "name": "Wan 2.1 I2V 14B 图生视频（Q4 720P）",
        "author": "Wan-AI / city96",
        "vramGb": 13.0,
        "sizeGb": 14.36,
        "estMetric": "~130s/段 · 720P",
        "defaultWidth": 1280,
        "defaultHeight": 720,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 5.0,
        "samplingMethod": "euler",
        "flowShift": 8.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "city96/Wan2.1-I2V-14B-720P-gguf",
                "file": "wan2.1-i2v-14b-720p-Q4_0.gguf",
                "sizeGb": 9.54,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/vae/wan_2.1_vae.safetensors",
                "sizeGb": 0.24,
            },
            {
                "slot": "clip_vision",
                "subdir": "encoders",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/clip_vision/clip_vision_h.safetensors",
                "sizeGb": 1.18,
            },
        ],
    },
    {
        "id": "wan-2.1-14b-q4km",
        "name": "Wan 2.1 T2V 14B（Q4_K_M 增强）",
        "author": "Wan-AI / city96",
        "vramGb": 11.2,
        "sizeGb": 13.07,
        "estMetric": "~95s/段 · 480P",
        "defaultWidth": 832,
        "defaultHeight": 480,
        "videoFrames": 33,
        "fps": 16,
        "steps": 20,
        "cfgScale": 6.0,
        "samplingMethod": "euler",
        "flowShift": 8.0,
        "offloadToCpu": True,
        "vaeTiling": True,
        "files": [
            {
                "slot": "diffusion_model",
                "subdir": "diffusion",
                "repo": "city96/Wan2.1-T2V-14B-gguf",
                "file": "wan2.1-t2v-14b-Q4_K_M.gguf",
                "sizeGb": 9.43,
            },
            {
                "slot": "t5xxl",
                "subdir": "encoders",
                "repo": "city96/umt5-xxl-encoder-gguf",
                "file": "umt5-xxl-encoder-Q4_K_M.gguf",
                "sizeGb": 3.40,
            },
            {
                "slot": "vae",
                "subdir": "vae",
                "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                "file": "split_files/vae/wan_2.1_vae.safetensors",
                "sizeGb": 0.24,
            },
        ],
    },
]

IMAGE_BUNDLES_BY_ID: dict[str, dict[str, Any]] = {b["id"]: b for b in IMAGE_BUNDLES}
VIDEO_BUNDLES_BY_ID: dict[str, dict[str, Any]] = {b["id"]: b for b in VIDEO_BUNDLES}


def resolve_bundle_file_path(modality_root: Path, fspec: dict[str, Any]) -> Path:
    return modality_root / fspec["subdir"] / Path(fspec["file"]).name


def _modality_roots(default_dir: Path, subdir: str, extra_download_dir: str | None = None) -> list[Path]:
    roots: list[Path] = [default_dir]
    if extra_download_dir:
        cand = Path(extra_download_dir) / subdir
        if cand not in roots:
            roots.append(cand)
    return roots


def discover_image_models(extra_download_dir: str | None = None) -> list[dict[str, Any]]:
    """Discover complete ready-to-run image bundles & standalone checkpoint files."""
    roots = _modality_roots(DEFAULT_IMAGE_DIR, "image", extra_download_dir)
    found: dict[str, dict[str, Any]] = {}

    for root in roots:
        if not root.exists():
            continue
        for b in IMAGE_BUNDLES:
            if b["id"] in found:
                continue
            slots: dict[str, str] = {}
            total_bytes = 0
            all_present = True
            for fs in b["files"]:
                fp = resolve_bundle_file_path(root, fs)
                if not fp.exists() or fp.stat().st_size < 1024 * 1024:
                    all_present = False
                    break
                slots[fs["slot"]] = str(fp.resolve())
                total_bytes += fp.stat().st_size
            if all_present:
                found[b["id"]] = {
                    "id": b["id"],
                    "category": "image",
                    "name": b["name"],
                    "vramGb": b["vramGb"],
                    "sizeGb": round(total_bytes / (1024**3), 2),
                    "estMetric": b["estMetric"],
                    "defaultSize": b.get("defaultSize", "1024x1024"),
                    "refMode": b.get("refMode", "img2img"),
                    "steps": b.get("steps", 8),
                    "cfgScale": b.get("cfgScale", 1.0),
                    "samplingMethod": b.get("samplingMethod"),
                    "flowShift": b.get("flowShift"),
                    "offloadToCpu": b.get("offloadToCpu", True),
                    "slots": slots,
                    "primaryPath": slots.get("diffusion_model") or slots.get("model") or "",
                }

        ckpt_dir = root / "checkpoints"
        known_primary = {m["primaryPath"] for m in found.values()}
        if ckpt_dir.exists():
            for fp in sorted(ckpt_dir.iterdir()):
                if not fp.is_file() or fp.suffix.lower() not in (".safetensors", ".gguf", ".ckpt"):
                    continue
                resolved = str(fp.resolve())
                if resolved in known_primary:
                    continue
                mid = fp.stem.lower().replace(" ", "-")
                if mid in found:
                    continue
                size_gb = round(fp.stat().st_size / (1024**3), 2)
                found[mid] = {
                    "id": mid,
                    "category": "image",
                    "name": fp.stem,
                    "vramGb": round(min(11.5, size_gb + 1.0), 1),
                    "sizeGb": size_gb,
                    "estMetric": "~4s/图",
                    "defaultSize": "512x512",
                    "refMode": "img2img",
                    "steps": 20,
                    "cfgScale": 5.0,
                    "samplingMethod": "euler_a",
                    "offloadToCpu": size_gb > 5.0,
                    "slots": {"model": resolved},
                    "primaryPath": resolved,
                }
    return list(found.values())


def discover_video_models(extra_download_dir: str | None = None) -> list[dict[str, Any]]:
    """Discover complete ready-to-run video bundles."""
    roots = _modality_roots(DEFAULT_VIDEO_DIR, "video", extra_download_dir)
    found: dict[str, dict[str, Any]] = {}

    for root in roots:
        if not root.exists():
            continue
        for b in VIDEO_BUNDLES:
            if b["id"] in found:
                continue
            slots: dict[str, str] = {}
            total_bytes = 0
            all_present = True
            for fs in b["files"]:
                fp = resolve_bundle_file_path(root, fs)
                if not fp.exists() or fp.stat().st_size < 1024 * 1024:
                    all_present = False
                    break
                slots[fs["slot"]] = str(fp.resolve())
                total_bytes += fp.stat().st_size
            if all_present:
                found[b["id"]] = {
                    "id": b["id"],
                    "category": "video",
                    "name": b["name"],
                    "vramGb": b["vramGb"],
                    "sizeGb": round(total_bytes / (1024**3), 2),
                    "estMetric": b["estMetric"],
                    "supportsI2V": b["id"].startswith("wan-2.2-") or ("i2v" in b["id"]),
                    "defaultWidth": b.get("defaultWidth", 832),
                    "defaultHeight": b.get("defaultHeight", 480),
                    "videoFrames": b.get("videoFrames", 33),
                    "fps": b.get("fps", 16),
                    "steps": b.get("steps", 20),
                    "cfgScale": b.get("cfgScale", 5.0),
                    "samplingMethod": b.get("samplingMethod", "euler"),
                    "flowShift": b.get("flowShift", 5.0),
                    "offloadToCpu": b.get("offloadToCpu", True),
                    "vaeTiling": b.get("vaeTiling", True),
                    "slots": slots,
                    "primaryPath": slots.get("diffusion_model") or slots.get("model") or "",
                }
    return list(found.values())


class SdRuntime:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._log_handle = None
        self.active_model_id: str | None = None
        self.active_model_name: str | None = None
        self.active_category: str | None = None  # "image" | "video"
        self.active_model_cfg: dict[str, Any] | None = None
        atexit.register(self.stop)

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def get_running_ids(self) -> list[str]:
        if self.is_alive() and self.active_model_id:
            return [self.active_model_id]
        if self.active_model_id and not self.is_alive():
            self.active_model_id = None
            self.active_model_name = None
            self.active_category = None
            self.active_model_cfg = None
        return []

    def _kill_locked(self) -> None:
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=4)
            self._proc = None
        if self._log_handle is not None:
            try:
                self._log_handle.close()
            except Exception:
                pass
            self._log_handle = None
        self.active_model_id = None
        self.active_model_name = None
        self.active_category = None
        self.active_model_cfg = None

    def stop(self) -> None:
        with self._lock:
            self._kill_locked()

    def _cleanup_stale_port(self) -> None:
        try:
            with httpx.Client(timeout=1.0, trust_env=False) as client:
                r = client.get(f"{SD_INTERNAL_BASE}/v1/models")
                if r.status_code not in (200, 503):
                    return
        except Exception:
            return
        try:
            ps = (
                f"Get-CimInstance Win32_Process -Filter \"Name='sd-server.exe'\" "
                f"| Where-Object {{ $_.CommandLine -like '*{SD_INTERNAL_PORT}*' }} "
                f"| ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            time.sleep(0.35)
        except Exception:
            pass

    def start(self, model: dict[str, Any]) -> None:
        if not SD_SERVER_BIN.exists():
            raise RuntimeError("尚未安装图像/视频推理内核（stable-diffusion.cpp），请先在页面顶部点击一键安装")
        slots: dict[str, str] = model.get("slots") or {}
        if not slots:
            raise RuntimeError("模型权重文件不完整，请重新下载")

        is_video = model.get("category") == "video"

        with self._lock:
            self._kill_locked()
            self._cleanup_stale_port()
            SD_LOG.parent.mkdir(parents=True, exist_ok=True)
            self._log_handle = open(SD_LOG, "w", encoding="utf-8", errors="replace")

            cmd = [
                str(SD_SERVER_BIN),
                "--listen-ip",
                SD_INTERNAL_HOST,
                "--listen-port",
                str(SD_INTERNAL_PORT),
            ]
            if slots.get("model"):
                cmd += ["-m", slots["model"]]
            if slots.get("diffusion_model"):
                cmd += ["--diffusion-model", slots["diffusion_model"]]
            if slots.get("vae"):
                cmd += ["--vae", slots["vae"]]
            if slots.get("llm"):
                cmd += ["--llm", slots["llm"]]
            if slots.get("clip_l"):
                cmd += ["--clip_l", slots["clip_l"]]
            if slots.get("clip_g"):
                cmd += ["--clip_g", slots["clip_g"]]
            if slots.get("clip_vision"):
                cmd += ["--clip_vision", slots["clip_vision"]]
            if slots.get("t5xxl"):
                cmd += ["--t5xxl", slots["t5xxl"]]

            cmd += ["--attn-type", "off,diffusion=flash"]
            if model.get("offloadToCpu", True):
                cmd += ["--offload-to-cpu"]
            if model.get("vaeTiling") or is_video:
                cmd += ["--vae-tiling"]
            if is_video:
                cmd += ["--temporal-tiling"]
            if model.get("cfgScale") is not None:
                cmd += ["--cfg-scale", str(model["cfgScale"])]
            if model.get("steps") is not None:
                cmd += ["--steps", str(model["steps"])]
            if model.get("samplingMethod"):
                cmd += ["--sampling-method", str(model["samplingMethod"])]
            if model.get("flowShift") is not None:
                cmd += ["--flow-shift", str(model["flowShift"])]
            if is_video and model.get("videoFrames"):
                cmd += ["--video-frames", str(model["videoFrames"])]
            if is_video and model.get("fps"):
                cmd += ["--fps", str(model["fps"])]

            self._proc = subprocess.Popen(
                cmd,
                stdout=self._log_handle,
                stderr=subprocess.STDOUT,
                cwd=str(SD_SERVER_BIN.parent),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.active_model_id = model["id"]
            self.active_model_name = model["name"]
            self.active_category = "video" if is_video else "image"
            self.active_model_cfg = model

        deadline = time.time() + 120.0
        with httpx.Client(timeout=3.0, trust_env=False) as client:
            while time.time() < deadline:
                if not self.is_alive():
                    tail = self.get_log_tail(20)
                    self.stop()
                    raise RuntimeError(f"sd-server 启动失败:\n{tail}")
                try:
                    resp = client.get(f"{SD_INTERNAL_BASE}/v1/models")
                    if resp.status_code == 200:
                        return
                except Exception:
                    pass
                time.sleep(0.35)

        self.stop()
        raise RuntimeError("sd-server 启动超时（120s），请检查显存或日志")

    def get_log_tail(self, lines: int = 80) -> str:
        try:
            text = SD_LOG.read_text(encoding="utf-8", errors="replace")
            return "\n".join(text.splitlines()[-lines:])
        except Exception:
            return ""

    def generate(
        self,
        prompt: str,
        size: str | None = None,
        n: int = 1,
        negative_prompt: str = "",
        steps: int | None = None,
        cfg_scale: float | None = None,
        seed: int | None = None,
        init_image: str | None = None,
        ref_images: list[str] | None = None,
        strength: float | None = None,
    ) -> dict[str, Any]:
        if not self.is_alive() or not self.active_model_cfg or self.active_category != "image":
            raise RuntimeError("请先启用一个图像模型")

        cfg = self.active_model_cfg
        use_size = size or cfg.get("defaultSize") or "1024x1024"
        clean_refs = [u for u in (ref_images or []) if isinstance(u, str) and u.strip()]
        has_img_input = bool((init_image and init_image.strip()) or clean_refs)

        t0 = time.perf_counter()
        raw_images: list[dict[str, Any]] = []
        created_ts = int(time.time())

        if has_img_input:
            # Use sd-server native /sdcpp/v1/img_gen endpoint for ref_images / img2img
            try:
                w_str, h_str = use_size.lower().split("x", 1)
                use_w, use_h = int(w_str), int(h_str)
            except Exception:
                use_w, use_h = 1024, 1024

            use_steps = int(steps if steps is not None else (cfg.get("steps") or 20))
            use_cfg = float(cfg_scale if cfg_scale is not None else (cfg.get("cfgScale") or 1.0))
            sample_params: dict[str, Any] = {
                "sample_steps": use_steps,
                "guidance": {"txt_cfg": use_cfg},
            }
            if cfg.get("samplingMethod"):
                sample_params["sample_method"] = str(cfg["samplingMethod"])
            if cfg.get("flowShift") is not None:
                sample_params["flow_shift"] = float(cfg["flowShift"])

            use_ref_mode = cfg.get("refMode") == "ref"
            if use_ref_mode:
                refs_payload = clean_refs if clean_refs else ([init_image.strip()] if init_image else [])
                init_payload = None
            else:
                init_payload = (init_image.strip() if init_image else None) or (clean_refs[0] if clean_refs else None)
                refs_payload = []

            payload: dict[str, Any] = {
                "prompt": prompt,
                "negative_prompt": negative_prompt,
                "width": use_w,
                "height": use_h,
                "batch_count": max(1, min(4, int(n))),
                "strength": max(0.1, min(1.0, float(strength if strength is not None else 0.72))),
                "seed": int(seed) if seed is not None else -1,
                "output_format": "png",
                "auto_resize_ref_image": True,
                "init_image": init_payload,
                "ref_images": refs_payload,
                "sample_params": sample_params,
            }
            with httpx.Client(timeout=60.0, trust_env=False) as client:
                resp = client.post(f"{SD_INTERNAL_BASE}/sdcpp/v1/img_gen", json=payload)
                if resp.status_code not in (200, 202):
                    raise RuntimeError(f"参考图生图失败 ({resp.status_code}): {resp.text[:300]}")
                job = resp.json()
                job_id = job.get("id")
                poll_url = job.get("poll_url") or (f"/sdcpp/v1/jobs/{job_id}" if job_id else "")
                if not poll_url:
                    raise RuntimeError("sd-server 未返回生图任务 ID")
                deadline = time.time() + 360.0
                while job.get("status") not in ("completed", "failed", "cancelled"):
                    if not self.is_alive():
                        raise RuntimeError("sd-server 进程意外退出，请检查显存或日志")
                    if time.time() > deadline:
                        raise RuntimeError("生图超时（6 分钟）")
                    time.sleep(0.5)
                    pr = client.get(f"{SD_INTERNAL_BASE}{poll_url}")
                    if pr.status_code != 200:
                        raise RuntimeError(f"查询生图任务失败 ({pr.status_code}): {pr.text[:240]}")
                    job = pr.json()

            if job.get("status") != "completed":
                err_msg = (job.get("error") or {}).get("message") if isinstance(job.get("error"), dict) else str(job.get("error") or "")
                raise RuntimeError(f"参考图生图失败: {err_msg or job.get('status')}")
            result = job.get("result") or {}
            raw_images = result.get("images") or ([{"b64_json": result["b64_json"]}] if result.get("b64_json") else [])
        else:
            extra: dict[str, Any] = {}
            if negative_prompt:
                extra["negative_prompt"] = negative_prompt
            if steps is not None:
                extra["sample_steps"] = int(steps)
            if cfg_scale is not None:
                extra["cfg_scale"] = float(cfg_scale)
            if seed is not None:
                extra["seed"] = int(seed)

            final_prompt = prompt
            if extra:
                final_prompt = f"{prompt} <sd_cpp_extra_args>{json.dumps(extra, ensure_ascii=False)}</sd_cpp_extra_args>"

            payload = {
                "prompt": final_prompt,
                "n": max(1, min(4, int(n))),
                "size": use_size,
                "output_format": "png",
            }
            with httpx.Client(timeout=300.0, trust_env=False) as client:
                resp = client.post(f"{SD_INTERNAL_BASE}/v1/images/generations", json=payload)
                if resp.status_code != 200:
                    raise RuntimeError(f"生图失败 ({resp.status_code}): {resp.text[:300]}")
                data = resp.json()
            created_ts = int(data.get("created") or time.time())
            raw_images = data.get("data") or []

        elapsed_s = round(time.perf_counter() - t0, 2)

        IMAGES_OUT_DIR.mkdir(parents=True, exist_ok=True)
        out_items: list[dict[str, Any]] = []
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        for idx, entry in enumerate(raw_images):
            b64 = entry.get("b64_json") or ""
            fname = f"{self.active_model_id}_{ts}_{idx + 1}.png"
            if b64:
                try:
                    (IMAGES_OUT_DIR / fname).write_bytes(base64.b64decode(b64))
                except Exception:
                    fname = ""
            out_items.append(
                {
                    "b64_json": b64,
                    "filename": fname,
                    "url": f"/api/outputs/images/{fname}" if fname else "",
                }
            )
        return {
            "created": created_ts,
            "model": self.active_model_id,
            "modelName": self.active_model_name,
            "size": use_size,
            "elapsedSec": elapsed_s,
            "data": out_items,
        }

    def generate_video(
        self,
        prompt: str,
        width: int | None = None,
        height: int | None = None,
        video_frames: int | None = None,
        fps: int | None = None,
        negative_prompt: str = "",
        steps: int | None = None,
        cfg_scale: float | None = None,
        seed: int | None = None,
        output_format: str = "webm",
        init_image: str | None = None,
    ) -> dict[str, Any]:
        if not self.is_alive() or not self.active_model_cfg or self.active_category != "video":
            raise RuntimeError("请先启用一个视频模型")

        cfg = self.active_model_cfg
        use_w = int(width or cfg.get("defaultWidth") or 832)
        use_h = int(height or cfg.get("defaultHeight") or 480)
        use_frames = max(5, min(129, int(video_frames or cfg.get("videoFrames") or 33)))
        use_fps = max(8, min(30, int(fps or cfg.get("fps") or 16)))
        use_steps = int(steps or cfg.get("steps") or 20)
        use_cfg = float(cfg_scale if cfg_scale is not None else (cfg.get("cfgScale") or 5.0))
        use_fmt = output_format if output_format in ("webm", "avi", "webp") else "webm"

        sample_params: dict[str, Any] = {
            "sample_steps": use_steps,
            "guidance": {"txt_cfg": use_cfg},
        }
        if cfg.get("samplingMethod"):
            sample_params["sample_method"] = str(cfg["samplingMethod"])
        if cfg.get("flowShift") is not None:
            sample_params["flow_shift"] = float(cfg["flowShift"])

        payload: dict[str, Any] = {
            "prompt": prompt,
            "negative_prompt": negative_prompt,
            "width": use_w,
            "height": use_h,
            "video_frames": use_frames,
            "fps": use_fps,
            "seed": int(seed) if seed is not None else -1,
            "output_format": use_fmt,
            "sample_params": sample_params,
        }
        if init_image and init_image.strip():
            payload["init_image"] = init_image.strip()

        t0 = time.perf_counter()
        with httpx.Client(timeout=60.0, trust_env=False) as client:
            resp = client.post(f"{SD_INTERNAL_BASE}/sdcpp/v1/vid_gen", json=payload)
            if resp.status_code not in (200, 202):
                raise RuntimeError(f"视频生成任务提交失败 ({resp.status_code}): {resp.text[:300]}")
            job = resp.json()
            job_id = job.get("id")
            poll_url = job.get("poll_url") or (f"/sdcpp/v1/jobs/{job_id}" if job_id else "")
            if not poll_url:
                raise RuntimeError("sd-server 未返回视频任务 ID")

            deadline = time.time() + 900.0
            while job.get("status") not in ("completed", "failed", "cancelled"):
                if not self.is_alive():
                    raise RuntimeError("sd-server 进程意外退出，请检查显存或日志")
                if time.time() > deadline:
                    raise RuntimeError("视频生成超时（15 分钟）")
                time.sleep(1.0)
                pr = client.get(f"{SD_INTERNAL_BASE}{poll_url}")
                if pr.status_code != 200:
                    raise RuntimeError(f"查询视频任务失败 ({pr.status_code}): {pr.text[:240]}")
                job = pr.json()

        if job.get("status") != "completed":
            err_msg = (job.get("error") or {}).get("message") if isinstance(job.get("error"), dict) else str(job.get("error") or "")
            raise RuntimeError(f"视频生成失败: {err_msg or job.get('status')}")

        result = job.get("result") or {}
        b64 = result.get("b64_json") or ""
        if not b64 and isinstance(result.get("data"), list) and result["data"]:
            b64 = result["data"][0].get("b64_json") or ""
        if not b64:
            raise RuntimeError("视频生成完成但未返回媒体数据")

        res_fmt = str(result.get("output_format") or use_fmt).lower()
        mime_map = {
            "webm": ("video/webm", ".webm"),
            "mp4": ("video/mp4", ".mp4"),
            "avi": ("video/x-msvideo", ".avi"),
            "webp": ("image/webp", ".webp"),
        }
        mime_type, ext = mime_map.get(res_fmt, (result.get("mime_type") or "video/webm", f".{res_fmt or 'webm'}"))

        VIDEOS_OUT_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        fname = f"{self.active_model_id}_{ts}{ext}"
        (VIDEOS_OUT_DIR / fname).write_bytes(base64.b64decode(b64))
        elapsed_s = round(time.perf_counter() - t0, 2)

        return {
            "created": int(time.time()),
            "model": self.active_model_id,
            "modelName": self.active_model_name,
            "width": use_w,
            "height": use_h,
            "videoFrames": use_frames,
            "fps": use_fps,
            "elapsedSec": elapsed_s,
            "data": [
                {
                    "b64_json": b64,
                    "filename": fname,
                    "mimeType": mime_type,
                    "url": f"/api/outputs/videos/{fname}",
                }
            ],
        }
