"""Non-blocking hardware telemetry (cached nvidia-smi / WMI GPU fallback, RAM, LAN IP, llama.cpp version)."""

from __future__ import annotations

import ctypes
import re
import shutil
import socket
import subprocess
import threading
import time
from typing import Any

from server.paths import LLAMA_SERVER_BIN

_LOCK = threading.Lock()
_CACHED_STATIC: dict[str, Any] | None = None
_STATIC_LOADING = False

_HAS_NVIDIA_SMI: bool | None = None
_LIVE_CACHE: dict[str, Any] = {
    "gpu": "检测中…",
    "vramTotalGb": 12.0,
    "vramUsedGb": 0.0,
    "driver": "N/A",
}
_LIVE_TS: float = 0.0
_LIVE_REFRESHING = False
_LIVE_TTL_SEC = 3.0


def reset_static_cache() -> None:
    global _CACHED_STATIC
    with _LOCK:
        _CACHED_STATIC = None


def _get_ram_gb() -> int:
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        mem = MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
        return round(mem.ullTotalPhys / (1024**3))
    except Exception:
        return 32


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _get_llama_version() -> str:
    if not LLAMA_SERVER_BIN.exists():
        return "未安装"
    try:
        res = subprocess.run(
            [str(LLAMA_SERVER_BIN), "--version"],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (res.stdout + "\n" + res.stderr).strip()
        m = re.search(r"build\s+(\d+)", out)
        if m:
            return f"llama.cpp b{m.group(1)}"
        first = out.splitlines()[0] if out else "llama.cpp"
        return first[:48]
    except Exception:
        return "llama.cpp"


def _get_cuda_version() -> str:
    if _HAS_NVIDIA_SMI is False or not shutil.which("nvidia-smi"):
        return ""
    try:
        res = subprocess.run(
            ["nvidia-smi"],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        m = re.search(r"CUDA Version:\s*([\d.]+)", res.stdout)
        return m.group(1) if m else ""
    except Exception:
        return ""


def _probe_non_nvidia_gpu() -> dict[str, Any]:
    """One-time fallback probe for AMD / Intel GPUs via PowerShell CIM."""
    try:
        ps = (
            "Get-CimInstance Win32_VideoController | "
            "Sort-Object AdapterRAM -Descending | "
            "Select-Object -First 1 -ExpandProperty Name"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        name = (res.stdout or "").strip().splitlines()[0].strip() if res.stdout.strip() else ""
        if name:
            return {
                "gpu": name,
                "vramTotalGb": 8.0,
                "vramUsedGb": 0.0,
                "driver": "Vulkan / CPU",
            }
    except Exception:
        pass
    return {
        "gpu": "Unknown GPU",
        "vramTotalGb": 8.0,
        "vramUsedGb": 0.0,
        "driver": "N/A",
    }


def _probe_gpu_live_sync() -> dict[str, Any]:
    global _HAS_NVIDIA_SMI
    if _HAS_NVIDIA_SMI is None:
        _HAS_NVIDIA_SMI = bool(shutil.which("nvidia-smi"))
    if not _HAS_NVIDIA_SMI:
        return _probe_non_nvidia_gpu()
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
        if not lines:
            return _probe_non_nvidia_gpu()
        parts = [p.strip() for p in lines[0].split(",")]
        name = parts[0]
        total_gb = round(float(parts[1]) / 1024.0, 1)
        used_gb = round(float(parts[2]) / 1024.0, 1)
        driver = parts[3]
        return {
            "gpu": name,
            "vramTotalGb": total_gb,
            "vramUsedGb": used_gb,
            "driver": driver,
        }
    except FileNotFoundError:
        _HAS_NVIDIA_SMI = False
        return _probe_non_nvidia_gpu()
    except Exception:
        return dict(_LIVE_CACHE) if _LIVE_TS > 0 else _probe_non_nvidia_gpu()


def _refresh_live_worker() -> None:
    global _LIVE_CACHE, _LIVE_TS, _LIVE_REFRESHING
    try:
        data = _probe_gpu_live_sync()
        with _LOCK:
            _LIVE_CACHE = data
            _LIVE_TS = time.monotonic()
    finally:
        with _LOCK:
            _LIVE_REFRESHING = False


def _refresh_static_worker() -> None:
    global _CACHED_STATIC, _STATIC_LOADING
    try:
        data = {
            "ramGb": _get_ram_gb(),
            "cuda": _get_cuda_version(),
            "runtime": _get_llama_version(),
            "lanIp": get_lan_ip(),
        }
        with _LOCK:
            _CACHED_STATIC = data
    finally:
        with _LOCK:
            _STATIC_LOADING = False


def warm_hardware_cache_async() -> None:
    """Kick off background probes on startup so first /api/snapshot never blocks."""
    global _LIVE_REFRESHING, _STATIC_LOADING
    with _LOCK:
        start_live = not _LIVE_REFRESHING
        if start_live:
            _LIVE_REFRESHING = True
        start_static = _CACHED_STATIC is None and not _STATIC_LOADING
        if start_static:
            _STATIC_LOADING = True
    if start_live:
        threading.Thread(target=_refresh_live_worker, daemon=True).start()
    if start_static:
        threading.Thread(target=_refresh_static_worker, daemon=True).start()


def get_gpu_live(blocking_if_cold: bool = False) -> dict[str, Any]:
    """Return cached live GPU telemetry immediately (<1ms) and refresh lazily in background."""
    global _LIVE_CACHE, _LIVE_TS, _LIVE_REFRESHING
    now = time.monotonic()
    with _LOCK:
        if _LIVE_TS == 0.0 and blocking_if_cold:
            pass
        else:
            need_refresh = (now - _LIVE_TS) >= _LIVE_TTL_SEC and not _LIVE_REFRESHING
            if need_refresh and (_HAS_NVIDIA_SMI is not False or _LIVE_TS == 0.0):
                _LIVE_REFRESHING = True
                threading.Thread(target=_refresh_live_worker, daemon=True).start()
            return dict(_LIVE_CACHE)

    data = _probe_gpu_live_sync()
    with _LOCK:
        _LIVE_CACHE = data
        _LIVE_TS = time.monotonic()
    return dict(data)


def get_hardware_snapshot() -> dict[str, Any]:
    global _CACHED_STATIC, _STATIC_LOADING
    # On very first synchronous call (e.g., --self-test), perform one bounded sync probe
    # so GPU name is populated; subsequent calls are strictly non-blocking (<1ms).
    live = get_gpu_live(blocking_if_cold=(_LIVE_TS == 0.0))
    with _LOCK:
        static = dict(_CACHED_STATIC) if _CACHED_STATIC is not None else None
        if static is None and not _STATIC_LOADING:
            _STATIC_LOADING = True
            threading.Thread(target=_refresh_static_worker, daemon=True).start()
    if static is None:
        static = {
            "ramGb": _get_ram_gb(),
            "cuda": "",
            "runtime": "llama.cpp" if LLAMA_SERVER_BIN.exists() else "未安装",
            "lanIp": "127.0.0.1",
        }
    driver_str = (
        f"{live['driver']} · CUDA {static['cuda']}"
        if static["cuda"]
        else live["driver"]
    )
    return {
        "gpu": live["gpu"],
        "vramTotalGb": live["vramTotalGb"],
        "vramUsedGb": live["vramUsedGb"],
        "ramGb": static["ramGb"],
        "driver": driver_str,
        "runtime": static["runtime"],
        "lanIp": static["lanIp"],
    }
