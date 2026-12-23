"""stable-diffusion.cpp (sd-server.exe) process manager, image bundle discovery & generation proxy."""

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

from server.paths import DEFAULT_IMAGE_DIR, IMAGES_OUT_DIR, SD_LOG, SD_SERVER_BIN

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
                "repo": "black-forest-labs/FLUX.1-schnell",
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
                "repo": "black-forest-labs/FLUX.1-schnell",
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
        "id": "sdxl-turbo",
        "name": "SDXL Turbo",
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
]

IMAGE_BUNDLES_BY_ID: dict[str, dict[str, Any]] = {b["id"]: b for b in IMAGE_BUNDLES}


def resolve_bundle_file_path(image_root: Path, fspec: dict[str, Any]) -> Path:
    return image_root / fspec["subdir"] / Path(fspec["file"]).name


def _image_roots(extra_download_dir: str | None = None) -> list[Path]:
    roots: list[Path] = [DEFAULT_IMAGE_DIR]
    if extra_download_dir:
        cand = Path(extra_download_dir) / "image"
        if cand not in roots:
            roots.append(cand)
    return roots


def discover_image_models(extra_download_dir: str | None = None) -> list[dict[str, Any]]:
    """Discover complete ready-to-run image bundles & standalone checkpoint files."""
    roots = _image_roots(extra_download_dir)
    found: dict[str, dict[str, Any]] = {}

    for root in roots:
        if not root.exists():
            continue
        # 1. Check curated bundles whose required files are all present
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
                    "steps": b.get("steps", 8),
                    "cfgScale": b.get("cfgScale", 1.0),
                    "samplingMethod": b.get("samplingMethod"),
                    "flowShift": b.get("flowShift"),
                    "offloadToCpu": b.get("offloadToCpu", True),
                    "slots": slots,
                    "primaryPath": slots.get("diffusion_model") or slots.get("model") or "",
                }

        # 2. Discover any standalone checkpoints dropped into image/checkpoints/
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
                    "steps": 20,
                    "cfgScale": 5.0,
                    "samplingMethod": "euler_a",
                    "offloadToCpu": size_gb > 5.0,
                    "slots": {"model": resolved},
                    "primaryPath": resolved,
                }
    return list(found.values())


class SdRuntime:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._log_handle = None
        self.active_model_id: str | None = None
        self.active_model_name: str | None = None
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
            raise RuntimeError("尚未安装图像推理内核（stable-diffusion.cpp），请先在图像页点击一键安装")
        slots: dict[str, str] = model.get("slots") or {}
        if not slots:
            raise RuntimeError("模型权重文件不完整，请重新下载")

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
            if slots.get("t5xxl"):
                cmd += ["--t5xxl", slots["t5xxl"]]

            cmd += ["--attn-type", "off,diffusion=flash"]
            if model.get("offloadToCpu", True):
                cmd += ["--offload-to-cpu"]
            if model.get("cfgScale") is not None:
                cmd += ["--cfg-scale", str(model["cfgScale"])]
            if model.get("steps") is not None:
                cmd += ["--steps", str(model["steps"])]
            if model.get("samplingMethod"):
                cmd += ["--sampling-method", str(model["samplingMethod"])]
            if model.get("flowShift") is not None:
                cmd += ["--flow-shift", str(model["flowShift"])]

            self._proc = subprocess.Popen(
                cmd,
                stdout=self._log_handle,
                stderr=subprocess.STDOUT,
                cwd=str(SD_SERVER_BIN.parent),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.active_model_id = model["id"]
            self.active_model_name = model["name"]
            self.active_model_cfg = model

        deadline = time.time() + 90.0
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
        raise RuntimeError("sd-server 启动超时（90s），请检查显存或日志")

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
    ) -> dict[str, Any]:
        if not self.is_alive() or not self.active_model_cfg:
            raise RuntimeError("请先启用一个图像模型")

        cfg = self.active_model_cfg
        use_size = size or cfg.get("defaultSize") or "1024x1024"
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
        t0 = time.perf_counter()
        with httpx.Client(timeout=300.0, trust_env=False) as client:
            resp = client.post(f"{SD_INTERNAL_BASE}/v1/images/generations", json=payload)
            if resp.status_code != 200:
                raise RuntimeError(f"生图失败 ({resp.status_code}): {resp.text[:300]}")
            data = resp.json()
        elapsed_s = round(time.perf_counter() - t0, 2)

        IMAGES_OUT_DIR.mkdir(parents=True, exist_ok=True)
        out_items: list[dict[str, Any]] = []
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        for idx, entry in enumerate(data.get("data") or []):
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
            "created": int(data.get("created") or time.time()),
            "model": self.active_model_id,
            "modelName": self.active_model_name,
            "size": use_size,
            "elapsedSec": elapsed_s,
            "data": out_items,
        }
