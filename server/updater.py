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

from server.paths import APP_DIR, DATA_DIR, FROZEN, LOGS_DIR
from server.version import APP_NAME, APP_VERSION, GITHUB_REPO

USER_AGENT = f"LLM-Studio/{APP_VERSION}"
GITHUB_MIRRORS = [
    "https://gh-proxy.org/",
    "https://gh-proxy.com/",
    "https://edgeone.gh-proxy.org/",
    "https://hk.gh-proxy.org/",
    "",
]


def _clean_launch_env() -> dict[str, str]:
    """Return a clean environment stripped of PyInstaller --onefile internal variables.

    Without stripping _PYI_* / _MEI* and sys._MEIPASS from PATH, a restarted
    onefile exe inherits the dying process's _PYI_APPLICATION_HOME_DIR and
    _PYI_PARENT_PROCESS_LEVEL, skips unpacking its own _MEI folder, and crashes
    trying to load python3xx.dll from the already-deleted temp directory.
    """
    env: dict[str, str] = {}
    strip_exact = {"PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "TCL_LIBRARY", "TK_LIBRARY"}
    for k, v in os.environ.items():
        ku = k.upper()
        if ku.startswith("_PYI_") or ku.startswith("_MEI") or ku in strip_exact:
            continue
        env[k] = v

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        mei_norm = os.path.normcase(os.path.normpath(str(meipass)))
        for path_key in ("PATH", "Path"):
            if path_key in env:
                parts = env[path_key].split(os.pathsep)
                cleaned = [
                    p for p in parts
                    if p and os.path.normcase(os.path.normpath(p)) != mei_norm
                ]
                env[path_key] = os.pathsep.join(cleaned)
    return env


def _ps_single_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def _build_ps_updater_script(
    new_exe: Path,
    cur_exe: Path,
    app_dir: Path,
    log_file: Path,
    wait_pids: list[int],
    relaunch_args: list[str] | None = None,
) -> str:
    pids_literal = ", ".join(str(p) for p in wait_pids if p and p > 0)
    args_stmt = ""
    if relaunch_args:
        quoted_args = ", ".join(_ps_single_quote(a) for a in relaunch_args)
        args_stmt = f" -ArgumentList @({quoted_args})"
    return "\r\n".join(
        [
            "$ErrorActionPreference = 'Continue'",
            f"$newExe = {_ps_single_quote(str(new_exe))}",
            f"$curExe = {_ps_single_quote(str(cur_exe))}",
            f"$bakExe = {_ps_single_quote(str(cur_exe) + '.old')}",
            f"$appDir = {_ps_single_quote(str(app_dir))}",
            f"$logFile = {_ps_single_quote(str(log_file))}",
            f"$waitPids = @({pids_literal})",
            "$curName = [System.IO.Path]::GetFileNameWithoutExtension($curExe)",
            "function Write-Log([string]$msg) {",
            "  try {",
            "    $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'",
            "    Add-Content -LiteralPath $logFile -Value \"[$ts] $msg\" -Encoding UTF8",
            "  } catch {}",
            "}",
            "# Belt-and-suspenders: strip any PyInstaller env vars before relaunching",
            "Get-ChildItem Env: | Where-Object {",
            "  $_.Name -match '^(_PYI_|_MEI|PYTHONHOME$|PYTHONPATH$|PYTHONSTARTUP$|TCL_LIBRARY$|TK_LIBRARY$)'",
            "} | ForEach-Object { Remove-Item -LiteralPath (\"Env:\" + $_.Name) -ErrorAction SilentlyContinue }",
            "Write-Log \"Updater started: $newExe -> $curExe (waitPids=$($waitPids -join ','))\"",
            "# 1. Wait for both Python child and PyInstaller bootloader parent (same exe name) to exit",
            "$deadline = (Get-Date).AddSeconds(25)",
            "while ((Get-Date) -lt $deadline) {",
            "  $alive = $false",
            "  for ($idx = 0; $idx -lt $waitPids.Count; $idx++) {",
            "    $p = $waitPids[$idx]",
            "    $proc = Get-Process -Id $p -ErrorAction SilentlyContinue",
            "    if ($proc -and ($idx -eq 0 -or $proc.ProcessName -ieq $curName)) { $alive = $true }",
            "  }",
            "  if (-not $alive) { break }",
            "  Start-Sleep -Milliseconds 250",
            "}",
            "Start-Sleep -Milliseconds 350",
            "# 2. Atomic replace with backup & rollback",
            "$replaced = $false",
            "for ($i = 0; $i -lt 30; $i++) {",
            "  try {",
            "    if (Test-Path -LiteralPath $bakExe) {",
            "      Remove-Item -LiteralPath $bakExe -Force -ErrorAction SilentlyContinue",
            "    }",
            "    if (Test-Path -LiteralPath $curExe) {",
            "      Move-Item -LiteralPath $curExe -Destination $bakExe -Force -ErrorAction Stop",
            "    }",
            "    try {",
            "      Move-Item -LiteralPath $newExe -Destination $curExe -Force -ErrorAction Stop",
            "      $replaced = $true",
            "      break",
            "    } catch {",
            "      # Roll back so the user never loses the original exe",
            "      if ((Test-Path -LiteralPath $bakExe) -and -not (Test-Path -LiteralPath $curExe)) {",
            "        Move-Item -LiteralPath $bakExe -Destination $curExe -Force -ErrorAction SilentlyContinue",
            "      }",
            "      throw",
            "    }",
            "  } catch {",
            "    Start-Sleep -Milliseconds 500",
            "  }",
            "}",
            "if ($replaced) {",
            "  Write-Log 'Replaced exe successfully.'",
            "  Remove-Item -LiteralPath $bakExe -Force -ErrorAction SilentlyContinue",
            "} else {",
            "  Write-Log 'ERROR: Timed out replacing exe; relaunching existing binary.'",
            "}",
            "# 3. Brief settle then relaunch updated exe cleanly from its original directory",
            "Start-Sleep -Milliseconds 300",
            "try {",
            "  if (Test-Path -LiteralPath $curExe) {",
            f"    Start-Process -FilePath $curExe -WorkingDirectory $appDir{args_stmt}",
            "    Write-Log 'Relaunched updated exe.'",
            "  } else {",
            "    Write-Log 'ERROR: Target exe missing after update.'",
            "  }",
            "} catch {",
            "  Write-Log (\"ERROR relaunching: \" + $_.Exception.Message)",
            "}",
            "Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue",
        ]
    )


def _spawn_updater_script(
    new_exe: Path,
    cur_exe: Path,
    app_dir: Path,
    upd_dir: Path,
    wait_pids: list[int],
    relaunch_args: list[str] | None = None,
) -> Path:
    """Write and launch a detached PowerShell self-updater in a PyInstaller-free environment."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOGS_DIR / "updater.log"
    ps1 = upd_dir / "apply_update.ps1"
    ps1.write_text(
        _build_ps_updater_script(
            new_exe=new_exe,
            cur_exe=cur_exe,
            app_dir=app_dir,
            log_file=log_file,
            wait_pids=wait_pids,
            relaunch_args=relaunch_args,
        ),
        encoding="utf-8-sig",
    )

    sys_root = os.environ.get("SystemRoot", r"C:\Windows")
    ps_exe = Path(sys_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    ps_cmd = str(ps_exe) if ps_exe.exists() else "powershell.exe"

    flags = (
        getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    )
    subprocess.Popen(
        [
            ps_cmd,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(ps1),
        ],
        cwd=str(app_dir),
        env=_clean_launch_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=flags,
    )
    return ps1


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


def _discover_latest_tag() -> tuple[str | None, bool]:
    """Discover latest release tag WITHOUT hitting rate-limited api.github.com (immune to 403).

    Returns (tag_with_prefix_or_none, found_any_release).
    """
    atom_url = f"https://github.com/{GITHUB_REPO}/releases.atom"
    tag_re = re.compile(r"/releases/tag/([^\"'<>\s/?#]+)")

    # 1. Fast domestic mirror Atom feeds (works in China with NO VPN and zero API rate limit)
    for pref in GITHUB_MIRRORS[:-1]:
        try:
            with httpx.Client(timeout=6.0, follow_redirects=True, trust_env=False) as client:
                r = client.get(pref + atom_url, headers={"User-Agent": USER_AGENT})
            if r.status_code == 200 and "<feed" in r.text:
                m = tag_re.search(r.text)
                if m:
                    return m.group(1), True
                if "<entry" not in r.text:
                    return None, False
        except Exception:
            continue

    # 2. Direct / system-proxy GitHub Atom feed & /releases/latest redirect (also zero API rate limit)
    for web_url in (atom_url, f"https://github.com/{GITHUB_REPO}/releases/latest"):
        try:
            r = _get_with_proxy_fallback(web_url, timeout=8.0)
            if r.status_code == 200:
                m_url = tag_re.search(str(r.url))
                if m_url:
                    return m_url.group(1), True
                m_body = tag_re.search(r.text)
                if m_body:
                    return m_body.group(1), True
                if "<feed" in r.text and "<entry" not in r.text:
                    return None, False
        except Exception:
            continue

    raise RuntimeError("无法连接更新源，请检查网络后重试")


def _resolve_release_assets(tag: str) -> tuple[str | None, str | None]:
    """Resolve .exe and SHA256SUMS.txt URLs for a release tag without using api.github.com."""
    dl_base = f"https://github.com/{GITHUB_REPO}/releases/download/{tag}"

    # 1. Try GitHub's rate-limit-free expanded_assets HTML fragment
    try:
        r = _get_with_proxy_fallback(
            f"https://github.com/{GITHUB_REPO}/releases/expanded_assets/{tag}", timeout=6.0
        )
        if r.status_code == 200:
            exes = re.findall(rf"/releases/download/{re.escape(tag)}/([^\"'<>]+\.exe)", r.text, flags=re.IGNORECASE)
            shas = re.findall(rf"/releases/download/{re.escape(tag)}/([^\"'<>]*sha256[^\"'<>]*)", r.text, flags=re.IGNORECASE)
            if exes:
                exe_url = f"{dl_base}/{exes[0]}"
                sha_url = f"{dl_base}/{shas[0]}" if shas else f"{dl_base}/SHA256SUMS.txt"
                return exe_url, sha_url
    except Exception:
        pass

    # 2. Probe deterministic CI asset names through domestic mirrors (works completely without VPN)
    for exe_name in ("LLM.Studio.exe", "LLM%20Studio.exe"):
        cand_raw = f"{dl_base}/{exe_name}"
        for pref in GITHUB_MIRRORS:
            try:
                kw: dict[str, Any] = {"trust_env": False} if pref else {}
                with httpx.Client(timeout=6.0, follow_redirects=True, **kw) as client:
                    r = client.head(pref + cand_raw, headers={"User-Agent": USER_AGENT})
                if r.status_code in (200, 206, 302):
                    return cand_raw, f"{dl_base}/SHA256SUMS.txt"
            except Exception:
                continue

    return None, None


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
            raw_tag, has_rel = _discover_latest_tag()
            if not has_rel or not raw_tag:
                self._update(
                    status="idle",
                    latestVersion=APP_VERSION,
                    hasUpdate=False,
                    noRelease=True,
                    checkedAt=int(time.time()),
                    error=None,
                )
                return self.get_status()

            tag_ver = raw_tag.lstrip("vV")
            dl_url: str | None = None
            sha_url: str | None = None
            if is_newer(tag_ver, APP_VERSION):
                dl_url, sha_url = _resolve_release_assets(raw_tag)

            has_upd = bool(tag_ver and is_newer(tag_ver, APP_VERSION) and dl_url)
            self._update(
                status="ready" if has_upd else "idle",
                latestVersion=tag_ver or APP_VERSION,
                hasUpdate=has_upd,
                noRelease=False,
                releaseUrl=f"https://github.com/{GITHUB_REPO}/releases/tag/{raw_tag}",
                downloadUrl=dl_url,
                sha256Url=sha_url,
                notes="",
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
            direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            chosen = None
            chosen_opener = urllib.request.urlopen
            for p in prefixes:
                if self._cancel_evt.is_set():
                    raise InterruptedError("cancelled")
                open_fn = direct_opener.open if p else urllib.request.urlopen
                try:
                    req = urllib.request.Request(
                        p + dl_url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"}
                    )
                    with open_fn(req, timeout=15) as resp:
                        if resp.status in (200, 206):
                            chosen = p + dl_url
                            chosen_opener = open_fn
                            break
                except Exception:
                    continue
            if not chosen:
                raise RuntimeError("无法连接更新下载源，请稍后重试")

            t0 = time.time()
            done = 0
            req = urllib.request.Request(chosen, headers={"User-Agent": USER_AGENT})
            with chosen_opener(req, timeout=60) as resp, open(new_exe, "wb") as f:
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

            # Optional SHA256 verification (supports domestic mirrors without VPN)
            if sha_url:
                try:
                    sha_text = ""
                    for p in prefixes:
                        try:
                            if p:
                                with httpx.Client(timeout=8.0, follow_redirects=True, trust_env=False) as client:
                                    r = client.get(p + sha_url, headers={"User-Agent": USER_AGENT})
                            else:
                                r = _get_with_proxy_fallback(sha_url, timeout=8.0)
                            if r.status_code == 200 and r.text:
                                sha_text = r.text
                                break
                        except Exception:
                            continue
                    if sha_text:
                        m = re.search(r"\b([0-9a-fA-F]{64})\b", sha_text)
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
            # Wait for both the Python child and outer PyInstaller bootloader parent
            wait_pids = [os.getpid()]
            try:
                ppid = os.getppid()
                if ppid and ppid != os.getpid():
                    wait_pids.append(ppid)
            except Exception:
                pass

            _spawn_updater_script(
                new_exe=new_exe,
                cur_exe=cur_exe,
                app_dir=cur_exe.parent,
                upd_dir=upd_dir,
                wait_pids=wait_pids,
            )
            # Let final telemetry / tray disposal settle cleanly before terminating
            time.sleep(0.2)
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
