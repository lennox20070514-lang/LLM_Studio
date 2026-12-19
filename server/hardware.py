"""Hardware telemetry (nvidia-smi live VRAM, system RAM, LAN IP, llama.cpp version)."""

from __future__ import annotations

import ctypes
import re
import socket
import subprocess
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LLAMA_SERVER_BIN = PROJECT_ROOT / "data" / "runtimes" / "llama.cpp" / "llama-server.exe"

_CACHED_STATIC: dict[str, Any] | None = None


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
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (res.stdout + "\n" + res.stderr).strip()
        m = re.search(r"build\s+(\d+)", out)
        if m:
            return f"llama.cpp b{m.group(1)} (CUDA 13.5)"
        first = out.splitlines()[0] if out else "llama.cpp"
        return first[:48]
    except Exception:
        return "llama.cpp"


def _get_cuda_version() -> str:
    try:
        res = subprocess.run(
            ["nvidia-smi"],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        m = re.search(r"CUDA Version:\s*([\d.]+)", res.stdout)
        return m.group(1) if m else ""
    except Exception:
        return ""


def get_gpu_live() -> dict[str, Any]:
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        line = res.stdout.strip().splitlines()[0]
        parts = [p.strip() for p in line.split(",")]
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
    except Exception:
        return {
            "gpu": "Unknown GPU",
            "vramTotalGb": 12.0,
            "vramUsedGb": 0.0,
            "driver": "N/A",
        }


def get_hardware_snapshot() -> dict[str, Any]:
    global _CACHED_STATIC
    live = get_gpu_live()
    if _CACHED_STATIC is None:
        cuda = _get_cuda_version()
        _CACHED_STATIC = {
            "ramGb": _get_ram_gb(),
            "cuda": cuda,
            "runtime": _get_llama_version(),
            "lanIp": get_lan_ip(),
        }
    driver_str = (
        f"{live['driver']} · CUDA {_CACHED_STATIC['cuda']}"
        if _CACHED_STATIC["cuda"]
        else live["driver"]
    )
    return {
        "gpu": live["gpu"],
        "vramTotalGb": live["vramTotalGb"],
        "vramUsedGb": live["vramUsedGb"],
        "ramGb": _CACHED_STATIC["ramGb"],
        "driver": driver_str,
        "runtime": _CACHED_STATIC["runtime"],
        "lanIp": _CACHED_STATIC["lanIp"],
    }
