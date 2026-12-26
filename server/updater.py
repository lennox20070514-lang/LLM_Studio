"""GitHub Releases update checker & lossless in-place self-updater for LLM Studio."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import httpx

from server.paths import APP_DIR, DATA_DIR, FROZEN
from server.version import APP_NAME, APP_VERSION, GITHUB_REPO

USER_AGENT = f"LLM-Studio/{APP_VERSION}"
GITHUB_MIRRORS = [
    "https://gh-proxy.org/",
    "https://gh-proxy.com/",
    "https://edgeone.gh-proxy.org/",
    "https://hk.gh-proxy.org/",
    "",
]


def _parse_ver(v: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", v or "")]
    return tuple(nums) if nums else (0,)


def is_newer(remote_tag: str, current: str = APP_VERSION) -> bool:
    return _parse_ver(remote_tag) > _parse_ver(current)


def _get_with_proxy_fallback(url: str, timeout: float = 8.0) -> httpx.Response:
    """Try system/env proxy first (including Windows registry proxy), then direct fallback."""
    proxies = urllib.request.getproxies()
    sys_proxy = proxies.get("https") or proxies.get("http")
    attempts: list[dict[str, Any]] = []
    if sys_proxy:
        attempts.append({"proxy": sys_proxy, "trust_env": False})
    attempts.append({"trust_env": True})
    attempts.append({"trust_env": False})

    last_exc: Exception | None = None
    for kw in attempts:
        try:
            with httpx.Client(timeout=timeout, follow_redirects=True, **kw) as client:
                return client.get(url, headers={"User-Agent": USER_AGENT})
        except Exception as exc:
            last_exc = exc
            continue
    raise last_exc or RuntimeError("无法连接 GitHub")


class AppUpdater:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._info: dict[str, Any] = {
            "currentVersion": APP_VERSION,
            "latestVersion": None,
            "hasUpdate": False,
            "noRelease": False,
            "releaseUrl": f"https://github.com/{GITHUB_REPO}/releases",
            "downloadUrl": None,
            "sha256Url": None,
            "notes": "",
            "checkedAt": None,
            "status": "idle",  # idle | checking | ready | downloading | applying | error
            "pct": 0,
            "speedMb": 0.0,
            "error": None,
        }
        self._cancel_evt = threading.Event()

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._info)

    def _update(self, **kwargs: Any) -> None:
        with self._lock:
            self._info.update(kwargs)

    def check(self) -> dict[str, Any]:
        self._update(status="checking", error=None)
        try:
            r = _get_with_proxy_fallback(
                f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest", timeout=8.0
            )
            if r.status_code == 404:
                self._update(
                    status="idle",
                    latestVersion=APP_VERSION,
                    hasUpdate=False,
                    noRelease=True,
                    checkedAt=int(time.time()),
                    error=None,
                )
                return self.get_status()
            if r.status_code != 200:
                raise RuntimeError(f"GitHub API HTTP {r.status_code}")

            rel = r.json()
            tag = str(rel.get("tag_name") or "").lstrip("vV")
            assets = rel.get("assets") or []
            exe_asset = next(
                (a for a in assets if str(a.get("name", "")).lower().endswith(".exe")),
                None,
            )
            sha_asset = next(
                (a for a in assets if "sha256" in str(a.get("name", "")).lower()),
                None,
            )
            has_upd = bool(tag and is_newer(tag, APP_VERSION) and exe_asset)
            self._update(
                status="ready" if has_upd else "idle",
                latestVersion=tag or APP_VERSION,
                hasUpdate=has_upd,
                noRelease=False,
                releaseUrl=rel.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases",
                downloadUrl=exe_asset.get("browser_download_url") if exe_asset else None,
                sha256Url=sha_asset.get("browser_download_url") if sha_asset else None,
                notes=(rel.get("body") or "")[:600],
                checkedAt=int(time.time()),
                error=None,
            )
        except Exception as exc:
            self._update(status="idle", error=str(exc), checkedAt=int(time.time()))
        return self.get_status()

    def check_async(self) -> None:
        threading.Thread(target=self.check, daemon=True).start()

    def cancel_download(self) -> None:
        self._cancel_evt.set()

    def start_update(self, prefer_domestic: bool = True, stop_runtime_cb=None) -> dict[str, Any]:
        with self._lock:
            if self._info["status"] in ("downloading", "applying"):
                return dict(self._info)
            dl_url = self._info.get("downloadUrl")
            sha_url = self._info.get("sha256Url")
            if not dl_url:
                raise RuntimeError("当前 Release 未附带 Windows 可执行文件")
            if not FROZEN:
                raise RuntimeError("开发源码模式请通过 git pull 更新，打包版 exe 支持自动覆盖升级")
            self._cancel_evt.clear()
            self._info.update({"status": "downloading", "pct": 1, "speedMb": 0.0, "error": None})

        threading.Thread(
            target=self._run_update,
            args=(dl_url, sha_url, prefer_domestic, stop_runtime_cb),
            daemon=True,
        ).start()
        return self.get_status()

    def _run_update(
        self, dl_url: str, sha_url: str | None, prefer_domestic: bool, stop_runtime_cb
    ) -> None:
        upd_dir = DATA_DIR / "downloads" / "update"
        upd_dir.mkdir(parents=True, exist_ok=True)
        new_exe = upd_dir / f"{APP_NAME}.new.exe"
        try:
            prefixes = GITHUB_MIRRORS if prefer_domestic else ["", *GITHUB_MIRRORS[:-1]]
            chosen = None
            for p in prefixes:
                if self._cancel_evt.is_set():
                    raise InterruptedError("cancelled")
                try:
                    req = urllib.request.Request(
                        p + dl_url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"}
                    )
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        if resp.status in (200, 206):
                            chosen = p + dl_url
                            break
                except Exception:
                    continue
            if not chosen:
                raise RuntimeError("无法连接更新下载源，请稍后重试")

            t0 = time.time()
            done = 0
            req = urllib.request.Request(chosen, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp, open(new_exe, "wb") as f:
                total = int(resp.headers.get("Content-Length") or 0)
                while True:
                    if self._cancel_evt.is_set():
                        raise InterruptedError("已取消更新下载")
                    buf = resp.read(64 * 1024)
                    if not buf:
                        break
                    f.write(buf)
                    done += len(buf)
                    pct = min(98, int(done * 100 / total)) if total else 50
                    spd = done / max(time.time() - t0, 0.1) / (1024**2)
                    self._update(pct=pct, speedMb=round(spd, 2))

            # Optional SHA256 verification
            if sha_url:
                try:
                    r = _get_with_proxy_fallback(sha_url, timeout=10.0)
                    if r.status_code == 200:
                        m = re.search(r"\b([0-9a-fA-F]{64})\b", r.text)
                        if m:
                            expected = m.group(1).lower()
                            h = hashlib.sha256()
                            with open(new_exe, "rb") as f:
                                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                                    h.update(chunk)
                            if h.hexdigest().lower() != expected:
                                raise RuntimeError("安装包 SHA256 校验失败，已中止更新")
                except RuntimeError:
                    raise
                except Exception:
                    pass

            self._update(status="applying", pct=100, speedMb=0.0)
            if stop_runtime_cb:
                try:
                    stop_runtime_cb()
                except Exception:
                    pass

            cur_exe = Path(sys.executable).resolve()
            bat = upd_dir / "apply_update.bat"
            bat_new = str(new_exe).replace("%", "%%")
            bat_cur = str(cur_exe).replace("%", "%%")
            bat.write_text(
                "\r\n".join(
                    [
                        "@echo off",
                        "chcp 65001 >nul",
                        "for /L %%i in (1,1,15) do (",
                        f'  move /y "{bat_new}" "{bat_cur}" >nul 2>nul && goto :done',
                        "  timeout /t 1 /nobreak >nul",
                        ")",
                        ":done",
                        f'start "" "{bat_cur}"',
                        'del "%~f0"',
                    ]
                ),
                encoding="utf-8",
            )
            subprocess.Popen(
                ["cmd.exe", "/c", str(bat)],
                cwd=str(APP_DIR),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            os._exit(0)
        except InterruptedError:
            new_exe.unlink(missing_ok=True)
            self._update(status="ready", pct=0, speedMb=0.0, error=None)
        except Exception as exc:
            new_exe.unlink(missing_ok=True)
            if self._cancel_evt.is_set():
                self._update(status="ready", pct=0, speedMb=0.0, error=None)
            else:
                self._update(status="error", pct=0, speedMb=0.0, error=str(exc))
