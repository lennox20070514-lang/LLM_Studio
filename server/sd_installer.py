"""PCL-style automatic stable-diffusion.cpp runtime installer for Windows x64 (Vulkan / CUDA12 / CPU)."""

from __future__ import annotations

import re
import subprocess
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import httpx

from server.paths import DATA_DIR, SD_DIR, SD_SERVER_BIN
from server.version import APP_VERSION

USER_AGENT = f"LLM-Studio/{APP_VERSION}"
PINNED_TAG = "master-1288-addada6"
PINNED_HASH = "addada6"

GITHUB_MIRRORS = [
    "https://gh-proxy.org/",
    "https://gh-proxy.com/",
    "https://edgeone.gh-proxy.org/",
    "https://hk.gh-proxy.org/",
    "",
]

SD_BACKEND_LABELS = {
    "vulkan": "Vulkan（推荐 · 31 MB）",
    "cuda12": "CUDA 12（960 MB）",
    "cpu": "CPU（20 MB）",
}


def detect_recommended_sd_backend(gpu_name: str) -> dict[str, str]:
    low = (gpu_name or "").lower()
    if any(k in low for k in ("nvidia", "rtx", "gtx", "radeon", "amd", "intel", "arc")):
        return {"backend": "vulkan", "label": "Vulkan"}
    return {"backend": "cpu", "label": "CPU"}


def _resolve_latest_sd_release() -> tuple[str, list[dict[str, Any]]]:
    try:
        with httpx.Client(timeout=8.0, follow_redirects=True) as client:
            r = client.get(
                "https://api.github.com/repos/leejet/stable-diffusion.cpp/releases/latest",
                headers={"User-Agent": USER_AGENT},
            )
            if r.status_code == 200:
                rel = r.json()
                tag = str(rel.get("tag_name") or "")
                assets = rel.get("assets") or []
                if tag and assets:
                    return tag, assets
    except Exception:
        pass
    return PINNED_TAG, []


def _select_sd_assets(tag: str, assets: list[dict[str, Any]], backend: str) -> list[str]:
    names = [str(a.get("name") or "") for a in assets]
    if backend == "vulkan":
        hit = next((n for n in names if "bin-win-vulkan-x64.zip" in n.lower()), None)
        return [hit or f"sd-master-{PINNED_HASH}-bin-win-vulkan-x64.zip"]
    if backend == "cuda12":
        main = next((n for n in names if "bin-win-cuda12-x64.zip" in n.lower()), None)
        rt = next((n for n in names if "cudart-sd-bin-win-cu12-x64.zip" in n.lower()), None)
        return [
            main or f"sd-master-{PINNED_HASH}-bin-win-cuda12-x64.zip",
            rt or "cudart-sd-bin-win-cu12-x64.zip",
        ]
    hit = next((n for n in names if "bin-win-cpu-x64.zip" in n.lower()), None)
    return [hit or f"sd-master-{PINNED_HASH}-bin-win-cpu-x64.zip"]


def verify_sd_installed() -> str | None:
    if not SD_SERVER_BIN.exists():
        return None
    try:
        res = subprocess.run(
            [str(SD_SERVER_BIN), "--help"],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (res.stdout + "\n" + res.stderr).strip()
        if "sd-server" in out.lower() or "listen" in out.lower() or "diffusion" in out.lower():
            return "sd.cpp"
        return "sd.cpp" if res.returncode in (0, 1) else None
    except Exception:
        return None


class SdRuntimeInstaller:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancel_evt = threading.Event()
        self._active_resp: Any = None
        self._state: dict[str, Any] = {
            "status": "idle",  # idle | installing | done | cancelled | error
            "pct": 0,
            "stage": "",
            "speedMb": 0.0,
            "backend": None,
            "error": None,
        }

    def cancel(self) -> bool:
        resp = None
        with self._lock:
            if self._state["status"] == "installing":
                self._cancel_evt.set()
                self._state.update({"status": "cancelled", "stage": "已取消", "speedMb": 0.0, "error": None})
                resp = self._active_resp
                self._active_resp = None
            else:
                return False
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass
        return True

    def clear_finished(self) -> None:
        with self._lock:
            if self._state["status"] in ("done", "cancelled", "error"):
                self._state.update({"status": "idle", "pct": 0, "stage": "", "speedMb": 0.0, "error": None})

    def get_status(self, gpu_name: str = "") -> dict[str, Any]:
        rec = detect_recommended_sd_backend(gpu_name)
        installed = SD_SERVER_BIN.exists()
        with self._lock:
            st = dict(self._state)
        return {
            "installed": installed,
            "recommended": rec["backend"],
            "recommendedLabel": rec["label"],
            "backends": [{"id": k, "label": v} for k, v in SD_BACKEND_LABELS.items()],
            **st,
        }

    def start_install(self, backend: str, active_mirror: str = "modelscope") -> dict[str, Any]:
        if backend not in SD_BACKEND_LABELS:
            raise ValueError(f"不支持的图像后端: {backend}")
        with self._lock:
            if self._state["status"] == "installing":
                return dict(self._state)
            self._cancel_evt.clear()
            self._state = {
                "status": "installing",
                "pct": 1,
                "stage": "正在获取最新 sd.cpp 内核…",
                "speedMb": 0.0,
                "backend": backend,
                "error": None,
            }
        threading.Thread(
            target=self._run_install,
            args=(backend, active_mirror),
            daemon=True,
        ).start()
        with self._lock:
            return dict(self._state)

    def _update(self, **kwargs: Any) -> None:
        with self._lock:
            self._state.update(kwargs)

    def _update_progress(self, **kwargs: Any) -> None:
        with self._lock:
            if self._cancel_evt.is_set() or self._state.get("status") != "installing":
                return
            self._state.update(kwargs)

    def _safe_cleanup(self, dl_dir: Path) -> None:
        if not dl_dir.exists():
            return
        for _ in range(3):
            leftovers = False
            for p in list(dl_dir.glob("*")):
                try:
                    if p.is_file():
                        p.unlink(missing_ok=True)
                except OSError:
                    leftovers = True
            if not leftovers:
                return
            time.sleep(0.15)

    def _download_zip(
        self,
        tag: str,
        filename: str,
        dest: Path,
        prefer_domestic: bool,
        p0: int,
        p1: int,
    ) -> None:
        gh_url = f"https://github.com/leejet/stable-diffusion.cpp/releases/download/{tag}/{filename}"
        prefixes = GITHUB_MIRRORS if prefer_domestic else ["", *GITHUB_MIRRORS[:-1]]
        urls = [p + gh_url for p in prefixes]

        dest.parent.mkdir(parents=True, exist_ok=True)
        chosen = None
        total = 0
        last_err = None
        for cand in urls:
            if self._cancel_evt.is_set():
                raise InterruptedError("cancelled")
            try:
                req = urllib.request.Request(
                    cand, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"}
                )
                with urllib.request.urlopen(req, timeout=12) as resp:
                    cr = resp.headers.get("Content-Range") or ""
                    total = (
                        int(cr.split("/")[-1])
                        if "/" in cr
                        else int(resp.headers.get("Content-Length") or 0)
                    )
                    chosen = cand
                    break
            except Exception as exc:
                last_err = exc
                continue

        if self._cancel_evt.is_set():
            raise InterruptedError("cancelled")
        if not chosen:
            raise RuntimeError(f"无法下载 {filename}: {last_err}")

        tmp = Path(f"{dest}.downloading")
        t0 = time.time()
        done = 0
        req = urllib.request.Request(chosen, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as resp, open(tmp, "wb") as f:
            with self._lock:
                self._active_resp = resp
            if not total:
                total = int(resp.headers.get("Content-Length") or 0)
            while True:
                if self._cancel_evt.is_set():
                    raise InterruptedError("cancelled")
                buf = resp.read(64 * 1024)
                if not buf:
                    break
                f.write(buf)
                done += len(buf)
                frac = min(1.0, done / total) if total else 0.5
                pct = int(p0 + (p1 - p0) * frac)
                spd = done / max(time.time() - t0, 0.1) / (1024**2)
                self._update_progress(pct=pct, speedMb=round(spd, 2))
        with self._lock:
            self._active_resp = None
        tmp.replace(dest)

    def _run_install(self, backend: str, active_mirror: str) -> None:
        dl_dir = DATA_DIR / "downloads" / "sd_runtime"
        try:
            tag, rel_assets = _resolve_latest_sd_release()
            if self._cancel_evt.is_set():
                raise InterruptedError("cancelled")
            assets = _select_sd_assets(tag, rel_assets, backend)
            prefer_domestic = active_mirror in ("modelscope", "hf-mirror")

            zips: list[Path] = []
            span = 86 // max(1, len(assets))
            for idx, fname in enumerate(assets):
                if self._cancel_evt.is_set():
                    raise InterruptedError("cancelled")
                p0 = 4 + idx * span
                p1 = p0 + span
                self._update_progress(stage=f"下载 {fname} ({idx + 1}/{len(assets)})…", pct=p0)
                out_zip = dl_dir / fname
                self._download_zip(tag, fname, out_zip, prefer_domestic, p0, p1)
                zips.append(out_zip)

            if self._cancel_evt.is_set():
                raise InterruptedError("cancelled")
            self._update_progress(stage="正在解压图像内核…", pct=93, speedMb=0.0)
            SD_DIR.mkdir(parents=True, exist_ok=True)
            for zp in zips:
                with zipfile.ZipFile(zp, "r") as zf:
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        # Flatten nested bin/ directory inside zip if any
                        target_name = Path(info.filename).name
                        if not target_name:
                            continue
                        with zf.open(info) as src, open(SD_DIR / target_name, "wb") as dst:
                            dst.write(src.read())
                zp.unlink(missing_ok=True)

            self._update_progress(stage="正在校验 sd-server…", pct=98)
            ver = verify_sd_installed()
            if not ver:
                raise RuntimeError("解压完成但未找到可运行的 sd-server.exe，请尝试切换后端重试")

            self._update(status="done", pct=100, stage=f"已安装 stable-diffusion.cpp ({backend})", error=None)
        except InterruptedError:
            self._safe_cleanup(dl_dir)
            self._update(status="cancelled", stage="已取消", speedMb=0.0, error=None)
        except Exception as exc:
            if self._cancel_evt.is_set():
                self._safe_cleanup(dl_dir)
                self._update(status="cancelled", stage="已取消", speedMb=0.0, error=None)
            else:
                self._update(status="error", stage="安装失败", speedMb=0.0, error=str(exc))
