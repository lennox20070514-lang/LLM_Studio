"""PCL-style automatic llama.cpp runtime detector & multi-mirror installer for Windows x64."""

from __future__ import annotations

import concurrent.futures
import re
import shutil
import subprocess
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import httpx

from server.paths import DATA_DIR, LLAMA_DIR, LLAMA_SERVER_BIN
from server.version import APP_VERSION

USER_AGENT = f"LLM-Studio/{APP_VERSION}"
PINNED_RELEASE = "b13435"

# Domestic GitHub release acceleration proxies + official GitHub fallback
GITHUB_MIRRORS = [
    "https://gh-proxy.org/",
    "https://gh-proxy.com/",
    "https://edgeone.gh-proxy.org/",
    "https://hk.gh-proxy.org/",
    "",  # direct github.com
]

BACKEND_LABELS = {
    "cuda-13.5": "CUDA 13.5（RTX 50/40/30）",
    "cuda-12.4": "CUDA 12.4（旧驱动 NVIDIA）",
    "vulkan": "Vulkan（通用显卡）",
    "cpu": "CPU（纯处理器）",
}


def detect_recommended_backend(gpu_name: str, driver_str: str) -> dict[str, str]:
    """Recommend optimal llama.cpp Windows x64 backend based on detected GPU & CUDA/driver version."""
    low_gpu = (gpu_name or "").lower()
    if "nvidia" in low_gpu or "rtx" in low_gpu or "gtx" in low_gpu:
        m = re.search(r"CUDA\s+(\d+)\.(\d+)", driver_str or "", flags=re.IGNORECASE)
        if m:
            major, minor = int(m.group(1)), int(m.group(2))
            if major >= 13:
                return {"backend": "cuda-13.5", "label": "CUDA 13.5"}
            if major == 12 and minor >= 4:
                return {"backend": "cuda-12.4", "label": "CUDA 12.4"}
        # Fallback to NVIDIA driver major version before async CUDA probe completes
        dm = re.search(r"\b(\d{3})\.\d+", driver_str or "")
        if dm:
            drv_major = int(dm.group(1))
            if drv_major >= 580:
                return {"backend": "cuda-13.5", "label": "CUDA 13.5"}
            if drv_major >= 550:
                return {"backend": "cuda-12.4", "label": "CUDA 12.4"}
        return {"backend": "vulkan", "label": "Vulkan"}
    if any(k in low_gpu for k in ("radeon", "amd", "intel", "arc")):
        return {"backend": "vulkan", "label": "Vulkan"}
    return {"backend": "cpu", "label": "CPU"}


def _asset_names_for_backend(tag: str, backend: str) -> list[str]:
    if backend == "cuda-13.5":
        return [
            f"llama-{tag}-bin-win-cuda-13.5-x64.zip",
            "cudart-llama-bin-win-cuda-13.5-x64.zip",
        ]
    if backend == "cuda-12.4":
        return [
            f"llama-{tag}-bin-win-cuda-12.4-x64.zip",
            "cudart-llama-bin-win-cuda-12.4-x64.zip",
        ]
    if backend == "vulkan":
        return [f"llama-{tag}-bin-win-vulkan-x64.zip"]
    return [f"llama-{tag}-bin-win-cpu-x64.zip"]


def _resolve_latest_tag() -> str:
    """Resolve latest bXXXXX release tag from ggml-org/llama.cpp; fall back to PINNED_RELEASE."""
    try:
        with httpx.Client(timeout=6.0, follow_redirects=True) as client:
            r = client.get(
                "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=5",
                headers={"User-Agent": USER_AGENT},
            )
            if r.status_code == 200 and isinstance(r.json(), list):
                for rel in r.json():
                    tag = str(rel.get("tag_name") or "")
                    assets = rel.get("assets") or []
                    if re.match(r"^b\d+$", tag) and len(assets) >= 10:
                        return tag
    except Exception:
        pass
    return PINNED_RELEASE


def _verify_installed_version() -> str | None:
    if not LLAMA_SERVER_BIN.exists():
        return None
    try:
        res = subprocess.run(
            [str(LLAMA_SERVER_BIN), "--version"],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (res.stdout + "\n" + res.stderr).strip()
        m = re.search(r"build\s+(\d+)", out)
        return f"b{m.group(1)}" if m else "installed"
    except Exception:
        return None


class RuntimeInstaller:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancel_evt = threading.Event()
        self._state: dict[str, Any] = {
            "status": "idle",  # idle | installing | done | cancelled | error
            "pct": 0,
            "stage": "",
            "speedMb": 0.0,
            "backend": None,
            "error": None,
        }

    def cancel(self) -> bool:
        with self._lock:
            if self._state["status"] == "installing":
                self._cancel_evt.set()
                self._state.update({"status": "cancelled", "stage": "已取消", "speedMb": 0.0})
                return True
        return False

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

    def clear_finished(self) -> None:
        with self._lock:
            if self._state["status"] in ("done", "cancelled", "error"):
                self._state.update({"status": "idle", "pct": 0, "stage": "", "speedMb": 0.0, "error": None})

    def get_status(self, gpu_name: str = "", driver_str: str = "") -> dict[str, Any]:
        rec = detect_recommended_backend(gpu_name, driver_str)
        installed = LLAMA_SERVER_BIN.exists()
        with self._lock:
            st = dict(self._state)
        return {
            "installed": installed,
            "recommended": rec["backend"],
            "recommendedLabel": rec["label"],
            "backends": [{"id": k, "label": v} for k, v in BACKEND_LABELS.items()],
            **st,
        }

    def start_install(self, backend: str, active_mirror: str = "modelscope") -> dict[str, Any]:
        if backend not in BACKEND_LABELS:
            raise ValueError(f"不支持的后端类型: {backend}")
        with self._lock:
            if self._state["status"] == "installing":
                return dict(self._state)
            self._cancel_evt.clear()
            self._state = {
                "status": "installing",
                "pct": 1,
                "stage": "正在获取最新内核版本…",
                "speedMb": 0.0,
                "backend": backend,
                "error": None,
            }

        t = threading.Thread(
            target=self._run_install,
            args=(backend, active_mirror),
            daemon=True,
        )
        t.start()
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

    def _download_asset(
        self,
        tag: str,
        filename: str,
        dest: Path,
        prefer_domestic: bool,
        pct_start: int,
        pct_end: int,
    ) -> None:
        gh_url = f"https://github.com/ggml-org/llama.cpp/releases/download/{tag}/{filename}"
        prefixes = GITHUB_MIRRORS if prefer_domestic else ["", *GITHUB_MIRRORS[:-1]]
        urls = [p + gh_url for p in prefixes]

        dest.parent.mkdir(parents=True, exist_ok=True)
        chosen_url = None
        total = 0
        supports_ranges = False
        last_err = None

        for cand in urls:
            if self._cancel_evt.is_set():
                raise InterruptedError("cancelled")
            try:
                req = urllib.request.Request(
                    cand, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"}
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    cr = resp.headers.get("Content-Range") or ""
                    total = (
                        int(cr.split("/")[-1])
                        if "/" in cr
                        else int(resp.headers.get("Content-Length") or 0)
                    )
                    supports_ranges = resp.status == 206
                    chosen_url = cand
                    break
            except Exception as exc:
                last_err = exc
                continue

        if self._cancel_evt.is_set():
            raise InterruptedError("cancelled")
        if not chosen_url:
            raise RuntimeError(f"无法下载 {filename}: {last_err}")

        if dest.exists() and total > 0 and dest.stat().st_size == total:
            self._update_progress(pct=pct_end)
            return

        threads = 8 if supports_ranges and total > 8 * 1024 * 1024 else 1
        t0 = time.time()
        done = [0]
        lock = threading.Lock()

        def report(cur: int) -> None:
            if self._cancel_evt.is_set():
                return
            frac = (cur / total) if total else 0.0
            pct = int(pct_start + (pct_end - pct_start) * min(1.0, frac))
            spd = cur / max(time.time() - t0, 0.1) / (1024**2)
            self._update_progress(pct=pct, speedMb=round(spd, 2))

        if threads == 1:
            tmp = Path(f"{dest}.downloading")
            req = urllib.request.Request(chosen_url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as f:
                while True:
                    if self._cancel_evt.is_set():
                        raise InterruptedError("cancelled")
                    buf = resp.read(256 * 1024)
                    if not buf:
                        break
                    f.write(buf)
                    done[0] += len(buf)
                    report(done[0])
            tmp.replace(dest)
            return

        chunk = total // threads
        ranges = [
            (i * chunk, total - 1 if i == threads - 1 else (i + 1) * chunk - 1)
            for i in range(threads)
        ]

        def fetch_part(s: int, e: int) -> None:
            part = Path(f"{dest}.part{s}")
            existing = part.stat().st_size if part.exists() else 0
            expected = e - s + 1
            if existing == expected:
                with lock:
                    done[0] += existing
                return
            if existing > expected:
                part.unlink(missing_ok=True)
                existing = 0
            if existing > 0:
                with lock:
                    done[0] += existing
            for attempt in range(6):
                if self._cancel_evt.is_set():
                    raise InterruptedError("cancelled")
                try:
                    req = urllib.request.Request(
                        chosen_url,
                        headers={
                            "User-Agent": USER_AGENT,
                            "Range": f"bytes={s + existing}-{e}",
                        },
                    )
                    with urllib.request.urlopen(req, timeout=60) as resp, open(
                        part, "ab" if existing else "wb"
                    ) as f:
                        while True:
                            if self._cancel_evt.is_set():
                                raise InterruptedError("cancelled")
                            buf = resp.read(256 * 1024)
                            if not buf:
                                break
                            f.write(buf)
                            existing += len(buf)
                            with lock:
                                done[0] += len(buf)
                                cur = done[0]
                            report(cur)
                    if existing == expected:
                        return
                except InterruptedError:
                    raise
                except Exception:
                    if self._cancel_evt.is_set():
                        raise InterruptedError("cancelled")
                    if attempt == 5:
                        raise
                    time.sleep(2 * (attempt + 1))

        with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as pool:
            futs = [pool.submit(fetch_part, s, e) for s, e in ranges]
            first_err: BaseException | None = None
            for fut in futs:
                try:
                    fut.result()
                except BaseException as exc:
                    if first_err is None:
                        first_err = exc
            if self._cancel_evt.is_set():
                raise InterruptedError("cancelled")
            if first_err is not None:
                raise first_err

        if self._cancel_evt.is_set():
            raise InterruptedError("cancelled")

        tmp_out = Path(f"{dest}.merging")
        with open(tmp_out, "wb") as out_f:
            for s, _ in ranges:
                if self._cancel_evt.is_set():
                    raise InterruptedError("cancelled")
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

    def _run_install(self, backend: str, active_mirror: str) -> None:
        dl_dir = DATA_DIR / "downloads" / "runtime"
        try:
            tag = _resolve_latest_tag()
            if self._cancel_evt.is_set():
                raise InterruptedError("cancelled")
            assets = _asset_names_for_backend(tag, backend)
            prefer_domestic = active_mirror in ("modelscope", "hf-mirror")

            zips: list[Path] = []
            span = 88 // max(1, len(assets))
            for idx, fname in enumerate(assets):
                if self._cancel_evt.is_set():
                    raise InterruptedError("cancelled")
                p0 = 4 + idx * span
                p1 = p0 + span
                self._update_progress(stage=f"下载 {fname} ({idx + 1}/{len(assets)})…", pct=p0)
                out_zip = dl_dir / fname
                self._download_asset(tag, fname, out_zip, prefer_domestic, p0, p1)
                zips.append(out_zip)

            if self._cancel_evt.is_set():
                raise InterruptedError("cancelled")
            self._update_progress(stage="正在解压推理内核…", pct=93, speedMb=0.0)
            LLAMA_DIR.mkdir(parents=True, exist_ok=True)
            base_resolved = LLAMA_DIR.resolve()
            for zpath in zips:
                with zipfile.ZipFile(zpath, "r") as zf:
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        # Prevent Zip Slip traversal and skip symlinks
                        if (info.external_attr >> 16) & 0o170000 == 0o120000:
                            continue
                        target = (LLAMA_DIR / info.filename).resolve()
                        if not target.is_relative_to(base_resolved):
                            continue
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(info) as src, open(target, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                zpath.unlink(missing_ok=True)

            self._update_progress(stage="正在校验内核…", pct=98)
            ver = _verify_installed_version()
            if not ver:
                raise RuntimeError("解压完成但无法运行 llama-server.exe，请尝试切换 Vulkan 或 CPU 后端")

            # Reset cached hardware runtime label so UI refreshes immediately
            from server import hardware

            hardware.reset_static_cache()
            self._update(status="done", pct=100, stage=f"已安装 llama.cpp {ver}", error=None)
        except InterruptedError:
            self._safe_cleanup(dl_dir)
            self._update(status="cancelled", stage="已取消", speedMb=0.0, error=None)
        except Exception as exc:
            if self._cancel_evt.is_set():
                self._safe_cleanup(dl_dir)
                self._update(status="cancelled", stage="已取消", speedMb=0.0, error=None)
            else:
                self._update(status="error", stage="安装失败", speedMb=0.0, error=str(exc))
