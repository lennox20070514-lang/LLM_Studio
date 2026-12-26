"""PCL-style automatic sherpa-onnx (unified TTS + ASR) runtime installer for Windows x64."""

from __future__ import annotations

import shutil
import subprocess
import tarfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import httpx

from server.paths import AUDIO_RUNTIME_DIR, DATA_DIR, SHERPA_ASR_BIN, SHERPA_TTS_BIN
from server.version import APP_VERSION

USER_AGENT = f"LLM-Studio/{APP_VERSION}"
PINNED_TAG = "nightly"
PINNED_ASSET = "sherpa-onnx-nightly-windows-x64-shared.tar.bz2"

GITHUB_MIRRORS = [
    "https://gh-proxy.org/",
    "https://gh-proxy.com/",
    "https://edgeone.gh-proxy.org/",
    "https://hk.gh-proxy.org/",
    "",
]

AUDIO_BACKEND_LABELS = {
    "onnx-x64": "ONNX x64（47 MB · TTS+ASR）",
}


def _resolve_latest_sherpa_asset() -> tuple[str, str]:
    try:
        with httpx.Client(timeout=8.0, follow_redirects=True) as client:
            r = client.get(
                "https://api.github.com/repos/k2-fsa/sherpa-onnx/releases?per_page=6",
                headers={"User-Agent": USER_AGENT},
            )
            if r.status_code == 200 and isinstance(r.json(), list):
                for rel in r.json():
                    tag = str(rel.get("tag_name") or "")
                    for a in rel.get("assets") or []:
                        name = str(a.get("name") or "")
                        low = name.lower()
                        if (
                            "windows-x64-shared.tar.bz2" in low
                            or "win-x64-shared.tar.bz2" in low
                        ) and "no-tts" not in low:
                            return tag, name
    except Exception:
        pass
    return PINNED_TAG, PINNED_ASSET


def verify_audio_installed() -> str | None:
    if not SHERPA_TTS_BIN.exists() and not SHERPA_ASR_BIN.exists():
        return None
    bin_to_test = SHERPA_TTS_BIN if SHERPA_TTS_BIN.exists() else SHERPA_ASR_BIN
    try:
        res = subprocess.run(
            [str(bin_to_test), "--help"],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode in (0, 1) or "sherpa" in (res.stdout + res.stderr).lower():
            return "sherpa-onnx"
    except Exception:
        pass
    return None


class AudioRuntimeInstaller:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancel_evt = threading.Event()
        self._active_resp: Any = None
        self._state: dict[str, Any] = {
            "status": "idle",  # idle | installing | done | cancelled | error
            "pct": 0,
            "stage": "",
            "speedMb": 0.0,
            "backend": "onnx-x64",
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

    def get_status(self) -> dict[str, Any]:
        installed = SHERPA_TTS_BIN.exists() or SHERPA_ASR_BIN.exists()
        with self._lock:
            st = dict(self._state)
        return {
            "installed": installed,
            "recommended": "onnx-x64",
            "recommendedLabel": "ONNX x64",
            "backends": [{"id": k, "label": v} for k, v in AUDIO_BACKEND_LABELS.items()],
            **st,
        }

    def start_install(self, backend: str = "onnx-x64", active_mirror: str = "modelscope") -> dict[str, Any]:
        with self._lock:
            if self._state["status"] == "installing":
                return dict(self._state)
            self._cancel_evt.clear()
            self._state = {
                "status": "installing",
                "pct": 1,
                "stage": "正在获取最新 sherpa-onnx 语音内核…",
                "speedMb": 0.0,
                "backend": backend or "onnx-x64",
                "error": None,
            }
        threading.Thread(
            target=self._run_install,
            args=(active_mirror,),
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

    def _run_install(self, active_mirror: str) -> None:
        dl_dir = DATA_DIR / "downloads" / "audio_runtime"
        dl_dir.mkdir(parents=True, exist_ok=True)
        try:
            tag, fname = _resolve_latest_sherpa_asset()
            if self._cancel_evt.is_set():
                raise InterruptedError("cancelled")
            gh_url = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/{tag}/{fname}"
            prefer_domestic = active_mirror in ("modelscope", "hf-mirror")
            prefixes = GITHUB_MIRRORS if prefer_domestic else ["", *GITHUB_MIRRORS[:-1]]
            urls = [p + gh_url for p in prefixes]

            self._update_progress(stage=f"下载 {fname}…", pct=4)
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
                raise RuntimeError(f"无法下载语音内核 {fname}: {last_err}")

            archive_path = dl_dir / fname
            tmp = Path(f"{archive_path}.downloading")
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
                    pct = int(5 + 83 * frac)
                    spd = done / max(time.time() - t0, 0.1) / (1024**2)
                    self._update_progress(pct=pct, speedMb=round(spd, 2))
            with self._lock:
                self._active_resp = None
            tmp.replace(archive_path)

            if self._cancel_evt.is_set():
                raise InterruptedError("cancelled")

            self._update_progress(stage="正在解压语音内核…", pct=92, speedMb=0.0)
            AUDIO_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            with tarfile.open(archive_path, "r:bz2") as tf:
                for member in tf.getmembers():
                    if not member.isfile():
                        continue
                    base_name = Path(member.name).name
                    low = base_name.lower()
                    if not (low.endswith(".exe") or low.endswith(".dll")):
                        continue
                    src = tf.extractfile(member)
                    if src is None:
                        continue
                    with open(AUDIO_RUNTIME_DIR / base_name, "wb") as dst:
                        shutil.copyfileobj(src, dst)
            archive_path.unlink(missing_ok=True)

            self._update_progress(stage="正在校验语音内核…", pct=98)
            ver = verify_audio_installed()
            if not ver:
                raise RuntimeError("解压完成但未找到可运行的 sherpa-onnx 可执行文件")

            self._update(status="done", pct=100, stage="已安装 sherpa-onnx 语音内核", error=None)
        except InterruptedError:
            self._safe_cleanup(dl_dir)
            self._update(status="cancelled", stage="已取消", speedMb=0.0, error=None)
        except Exception as exc:
            if self._cancel_evt.is_set():
                self._safe_cleanup(dl_dir)
                self._update(status="cancelled", stage="已取消", speedMb=0.0, error=None)
            else:
                self._update(status="error", stage="安装失败", speedMb=0.0, error=str(exc))
