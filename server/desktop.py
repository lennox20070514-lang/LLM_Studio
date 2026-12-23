"""Native frameless desktop window host for LLM Station (Edge WebView2, single-file ready)."""

from __future__ import annotations

import ctypes
import multiprocessing
import os
import sys
import threading
import time
from ctypes import wintypes

import httpx
import uvicorn

from server.app import GATEWAY_PORT, app, db, runtime
from server.paths import DATA_DIR, FROZEN, ICON_FILE, WEB_DIR, WEBVIEW_PROFILE

APP_NAME = "LLM Station"
APP_ID = "Lennox.LLMStation.Desktop.1"


def _set_app_user_model_id() -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def _focus_existing_window() -> bool:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [enum_proc, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]

    found: list[int] = []
    buf = ctypes.create_unicode_buffer(128)

    def cb(hwnd, _lp):
        if user32.IsWindowVisible(hwnd):
            user32.GetWindowTextW(hwnd, buf, 128)
            if buf.value == APP_NAME:
                found.append(hwnd)
                return False
        return True

    user32.EnumWindows(enum_proc(cb), 0)
    if not found:
        return False
    hwnd = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    return True


def _style_frameless_hwnd(hwnd: int) -> None:
    """Apply Windows 11 native rounded corners, remove harsh outline, and set taskbar icon."""
    try:
        dwm = ctypes.WinDLL("dwmapi")
        dwm.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        val = ctypes.c_int(2)
        dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(val), 4)
        none_color = ctypes.c_uint(0xFFFFFFFE)
        dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(none_color), 4)
    except Exception:
        pass

    if ICON_FILE.exists():
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE,
                wintypes.LPCWSTR,
                wintypes.UINT,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.UINT,
            ]
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.SendMessageW.argtypes = [
                wintypes.HWND,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
            ]
            h_big = user32.LoadImageW(None, str(ICON_FILE), 1, 48, 48, 0x0010)
            h_small = user32.LoadImageW(None, str(ICON_FILE), 1, 16, 16, 0x0010)
            if h_big:
                user32.SendMessageW(hwnd, 0x0080, 1, h_big)
            if h_small:
                user32.SendMessageW(hwnd, 0x0080, 0, h_small)
        except Exception:
            pass


def _is_server_up() -> bool:
    try:
        r = httpx.get(
            f"http://127.0.0.1:{GATEWAY_PORT}/api/telemetry",
            timeout=1.0,
            trust_env=False,
        )
        return r.status_code == 200
    except Exception:
        return False


def _run_self_test() -> int:
    """Verify frozen bundle assets, FastAPI app & runtime detection without launching GUI."""
    out_log = DATA_DIR / "logs" / "selftest.txt"
    out_log.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"FROZEN={FROZEN}",
        f"WEB_INDEX={ (WEB_DIR / 'index.html').exists() }",
        f"ICON={ ICON_FILE.exists() }",
        f"DATA_DIR={ DATA_DIR }",
    ]
    from starlette.testclient import TestClient

    with TestClient(app) as client:
        r_ui = client.get("/")
        r_snap = client.get("/api/snapshot")
        assert r_ui.status_code == 200, r_ui.status_code
        assert r_snap.status_code == 200, r_snap.status_code
        snap = r_snap.json()
        lines.append(f"GPU={snap['hardware']['gpu']}")
        lines.append(f"RUNTIME_INSTALLED={snap['runtime']['installed']}")
        lines.append(f"RUNTIME_REC={snap['runtime']['recommended']}")
        lines.append(f"LOCAL_MODELS={len(snap['models'])}")
        lines.append(f"CATALOG_LLM={len(snap['catalog']['llm'])}")
        lines.append("SELF_TEST=PASS")

    out_log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


def _run_headless_server() -> None:
    settings = db.get_settings()
    host = "0.0.0.0" if settings["allowLan"] else "127.0.0.1"
    uvicorn.run(app, host=host, port=GATEWAY_PORT, log_config=None, access_log=False)


def main(argv: list[str] | None = None) -> None:
    multiprocessing.freeze_support()
    args = sys.argv[1:] if argv is None else argv

    if "--self-test" in args:
        raise SystemExit(_run_self_test())
    if "--server" in args:
        _run_headless_server()
        return

    _set_app_user_model_id()
    if _focus_existing_window():
        return

    import webview

    owns_server = False
    uv_server: uvicorn.Server | None = None

    if not _is_server_up():
        settings = db.get_settings()
        host = "0.0.0.0" if settings["allowLan"] else "127.0.0.1"
        config = uvicorn.Config(
            app, host=host, port=GATEWAY_PORT, log_config=None, access_log=False
        )
        uv_server = uvicorn.Server(config)
        threading.Thread(target=uv_server.run, daemon=True).start()
        owns_server = True

        deadline = time.time() + 15.0
        while time.time() < deadline:
            if _is_server_up():
                break
            time.sleep(0.12)

    holder: list = []
    maximized = [False]

    class WindowApi:
        def minimize(self) -> None:
            if holder:
                holder[0].minimize()

        def toggle_maximize(self) -> None:
            if not holder:
                return
            if maximized[0]:
                holder[0].restore()
                maximized[0] = False
            else:
                holder[0].maximize()
                maximized[0] = True

        def close(self) -> None:
            if holder:
                holder[0].destroy()

    win = webview.create_window(
        title=APP_NAME,
        url=f"http://127.0.0.1:{GATEWAY_PORT}/",
        js_api=WindowApi(),
        width=1140,
        height=760,
        min_size=(880, 620),
        resizable=True,
        frameless=True,
        easy_drag=False,
        shadow=True,
        background_color="#FAF9F5",
        text_select=True,
    )
    holder.append(win)

    def on_shown() -> None:
        try:
            hwnd = int(win.native.Handle.ToInt64())
            _style_frameless_hwnd(hwnd)
            if ICON_FILE.exists():
                import clr  # type: ignore

                clr.AddReference("System.Drawing")
                import System.Drawing  # type: ignore

                win.native.Icon = System.Drawing.Icon(str(ICON_FILE))
        except Exception:
            pass

    win.events.shown += on_shown
    WEBVIEW_PROFILE.mkdir(parents=True, exist_ok=True)
    icon_arg = str(ICON_FILE) if ICON_FILE.exists() else None

    try:
        webview.start(
            gui="edgechromium",
            private_mode=False,
            storage_path=str(WEBVIEW_PROFILE),
            icon=icon_arg,
        )
    finally:
        if owns_server:
            runtime.stop()
            if uv_server is not None:
                uv_server.should_exit = True
            os._exit(0)


if __name__ == "__main__":
    main()
