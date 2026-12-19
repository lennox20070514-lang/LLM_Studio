"""Native frameless desktop window host for LLM Station (Edge WebView2, KeyboardMaster style)."""

from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes

import httpx
import uvicorn
import webview

from server.app import GATEWAY_PORT, app, db, runtime
from server.db import DATA_DIR, PROJECT_ROOT

APP_NAME = "LLM Station"
APP_ID = "Lennox.LLMStation.Desktop.1"
ICON_FILE = PROJECT_ROOT / "assets" / "icon.ico"
WEBVIEW_PROFILE = DATA_DIR / "webview"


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
    """Apply Windows 11 native rounded corners, remove harsh outline, and force custom taskbar icon."""
    try:
        dwm = ctypes.WinDLL("dwmapi")
        dwm.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        # DWMWA_WINDOW_CORNER_PREFERENCE = 33 -> DWMWCP_ROUND = 2
        val = ctypes.c_int(2)
        dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(val), 4)
        # DWMWA_BORDER_COLOR = 34 -> DWMWA_COLOR_NONE = 0xFFFFFFFE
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
            # IMAGE_ICON=1, LR_LOADFROMFILE=0x0010, WM_SETICON=0x0080
            h_big = user32.LoadImageW(None, str(ICON_FILE), 1, 48, 48, 0x0010)
            h_small = user32.LoadImageW(None, str(ICON_FILE), 1, 16, 16, 0x0010)
            if h_big:
                user32.SendMessageW(hwnd, 0x0080, 1, h_big)  # ICON_BIG
            if h_small:
                user32.SendMessageW(hwnd, 0x0080, 0, h_small)  # ICON_SMALL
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


def main() -> None:
    _set_app_user_model_id()
    if _focus_existing_window():
        return

    owns_server = False
    uv_server: uvicorn.Server | None = None

    if not _is_server_up():
        settings = db.get_settings()
        host = "0.0.0.0" if settings["allowLan"] else "127.0.0.1"
        config = uvicorn.Config(
            app, host=host, port=GATEWAY_PORT, log_level="warning"
        )
        uv_server = uvicorn.Server(config)
        threading.Thread(target=uv_server.run, daemon=True).start()
        owns_server = True

        deadline = time.time() + 12.0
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
