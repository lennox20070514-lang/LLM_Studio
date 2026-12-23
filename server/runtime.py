"""llama-server.exe process manager, model discovery & live benchmarking."""

from __future__ import annotations

import atexit
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from server.paths import DEFAULT_GGUF_DIR, LLAMA_LOG as LOG_FILE, LLAMA_SERVER_BIN

INTERNAL_HOST = "127.0.0.1"
INTERNAL_PORT = 18080
INTERNAL_BASE = f"http://{INTERNAL_HOST}:{INTERNAL_PORT}"


def _clean_model_display(stem: str) -> tuple[str, str]:
    """Turn 'Qwen3.5-9B-UD-Q4_K_XL' -> ('qwen3.5-9b', 'Qwen3.5-9B')."""
    cleaned = re.sub(
        r"[-_](?:UD[-_])?(?:IQ\d+_[A-Z0-9_]+|Q\d+_[A-Z0-9_]+|F16|BF16|FP8|MXFP4).*$",
        "",
        stem,
        flags=re.IGNORECASE,
    )
    cleaned = cleaned.strip("-_") or stem
    model_id = re.sub(r"[^a-zA-Z0-9._-]+", "-", cleaned).lower()
    return model_id, cleaned


def _estimate_tps(size_gb: float) -> int:
    # Rough RTX 5070 Ti (bandwidth ~672 GB/s laptop class) decode estimate
    if size_gb <= 3.5:
        return 115
    if size_gb <= 6.2:
        return 75
    if size_gb <= 9.5:
        return 45
    return 25


def estimate_vram_gb(size_gb: float, ctx_size: int) -> float:
    kv_gb = (0.95 if size_gb > 7.0 else 0.55) * (ctx_size / 16384.0)
    return round(size_gb + 0.35 + kv_gb, 1)


def discover_gguf_models(extra_download_dir: str | None = None) -> list[dict[str, Any]]:
    search_dirs: list[Path] = [DEFAULT_GGUF_DIR]
    if extra_download_dir:
        p = Path(extra_download_dir)
        for cand in (p / "gguf", p):
            if cand not in search_dirs:
                search_dirs.append(cand)

    found: dict[str, dict[str, Any]] = {}
    for d in search_dirs:
        if not d.exists() or not d.is_dir():
            continue
        for f in sorted(d.glob("*.gguf")):
            if f.name.lower().startswith("mmproj"):
                continue
            size_gb = round(f.stat().st_size / (1024**3), 2)
            model_id, display_name = _clean_model_display(f.stem)
            if model_id in found:
                continue
            default_ctx = 16384 if size_gb > 7.5 else 65536
            found[model_id] = {
                "id": model_id,
                "category": "llm",
                "name": display_name,
                "path": str(f.resolve()),
                "file": f.name,
                "sizeGb": size_gb,
                "vramGb": round(size_gb + 0.35, 2),
                "defaultCtx": default_ctx,
                "estTps": _estimate_tps(size_gb),
            }
    return list(found.values())


class LlamaRuntime:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._log_handle = None
        self.active_model_id: str | None = None
        self.active_model_name: str | None = None
        self.active_model_path: str | None = None
        self.active_ctx_size: int = 32768
        atexit.register(self.stop)

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def get_running_ids(self) -> list[str]:
        if self.is_alive() and self.active_model_id:
            return [self.active_model_id]
        if self.active_model_id and not self.is_alive():
            self.active_model_id = None
            self.active_model_name = None
            self.active_model_path = None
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
        self.active_model_path = None

    def stop(self) -> None:
        with self._lock:
            self._kill_locked()

    def _cleanup_stale_port(self) -> None:
        """If an orphaned llama-server.exe from an earlier crash still holds port 18080, terminate it."""
        try:
            with httpx.Client(timeout=1.0, trust_env=False) as client:
                r = client.get(f"{INTERNAL_BASE}/health")
                if r.status_code not in (200, 503):
                    return
        except Exception:
            return
        # Port 18080 is responding while self._proc is not running -> kill orphan llama-server on this port
        try:
            ps = (
                f"Get-CimInstance Win32_Process -Filter \"Name='llama-server.exe'\" "
                f"| Where-Object {{ $_.CommandLine -like '*--port {INTERNAL_PORT}*' }} "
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

    def start(self, model: dict[str, Any], ctx_size: int) -> None:
        if not LLAMA_SERVER_BIN.exists():
            raise RuntimeError(f"未找到 llama-server.exe: {LLAMA_SERVER_BIN}")
        model_path = Path(model["path"])
        if not model_path.exists():
            raise RuntimeError(f"未找到模型文件: {model_path}")

        with self._lock:
            self._kill_locked()
            self._cleanup_stale_port()
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            self._log_handle = open(LOG_FILE, "w", encoding="utf-8", errors="replace")

            cmd = [
                str(LLAMA_SERVER_BIN),
                "-m",
                str(model_path),
                "--alias",
                f"{model['id']},local",
                "--host",
                INTERNAL_HOST,
                "--port",
                str(INTERNAL_PORT),
                "-ngl",
                "99",
                "-np",
                "1",
                "-c",
                str(ctx_size),
                "-fa",
                "on",
                "-ctk",
                "q8_0",
                "-ctv",
                "q8_0",
                "--jinja",
                "--reasoning",
                "auto",
                "--metrics",
            ]

            self._proc = subprocess.Popen(
                cmd,
                stdout=self._log_handle,
                stderr=subprocess.STDOUT,
                cwd=str(LLAMA_SERVER_BIN.parent),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.active_model_id = model["id"]
            self.active_model_name = model["name"]
            self.active_model_path = str(model_path)
            self.active_ctx_size = ctx_size

        # Wait for /health == 200 (outside lock? keep short polling so stop can't race)
        deadline = time.time() + 120.0
        with httpx.Client(timeout=3.0, trust_env=False) as client:
            while time.time() < deadline:
                if not self.is_alive():
                    tail = self._read_log_tail()
                    self.stop()
                    raise RuntimeError(f"llama-server 启动失败:\n{tail}")
                try:
                    resp = client.get(f"{INTERNAL_BASE}/health")
                    if resp.status_code == 200:
                        return
                except Exception:
                    pass
                time.sleep(0.35)

        self.stop()
        raise RuntimeError("llama-server 启动超时（120s），请检查显存或日志")

    def _read_log_tail(self, lines: int = 20) -> str:
        try:
            text = LOG_FILE.read_text(encoding="utf-8", errors="replace")
            return "\n".join(text.splitlines()[-lines:])
        except Exception:
            return ""

    def get_log_tail(self, lines: int = 80) -> str:
        return self._read_log_tail(lines)

    def benchmark(self) -> dict[str, Any]:
        if not self.is_alive() or not self.active_model_id:
            raise RuntimeError("请先启用一个语言模型")

        payload = {
            "model": self.active_model_id,
            "messages": [
                {
                    "role": "user",
                    "content": "用简洁的中文列出 5 个提升本地大模型推理速度的方法，每条不超过 15 字。",
                }
            ],
            "max_tokens": 128,
            "temperature": 0.2,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        t0 = time.perf_counter()
        with httpx.Client(timeout=120.0, trust_env=False) as client:
            resp = client.post(f"{INTERNAL_BASE}/v1/chat/completions", json=payload)
            resp.raise_for_status()
            data = resp.json()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        timings = data.get("timings") or {}
        usage = data.get("usage") or {}
        gen_tps = float(timings.get("predicted_per_second") or 0.0)
        prefill_tps = float(timings.get("prompt_per_second") or 0.0)
        prompt_ms = float(timings.get("prompt_ms") or 0.0)

        if gen_tps <= 0 and usage.get("completion_tokens") and elapsed_ms > 0:
            gen_tps = usage["completion_tokens"] / (elapsed_ms / 1000.0)
        if prefill_tps <= 0 and usage.get("prompt_tokens") and prompt_ms > 0:
            prefill_tps = usage["prompt_tokens"] / (prompt_ms / 1000.0)
        ttft_ms = prompt_ms if prompt_ms > 0 else min(elapsed_ms, 250.0)

        return {
            "modelId": self.active_model_id,
            "genTps": round(gen_tps, 1),
            "prefillTps": round(prefill_tps),
            "ttftMs": round(ttft_ms),
        }
