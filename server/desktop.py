"""Native frameless desktop window host for LLM Studio (Edge WebView2 + WinForms System Tray)."""

from __future__ import annotations

import ctypes
import multiprocessing
import os
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import httpx
import uvicorn

from server.app import (
    GATEWAY_PORT,
    app,
    audio_runtime,
    db,
    register_tray_disposer,
    register_window_activator,
    runtime,
    sd_runtime,
)
from server.hardware import warm_hardware_cache_async
from server.paths import DATA_DIR, FROZEN, ICON_FILE, WEB_DIR, WEBVIEW_PROFILE
from server.tray_menu import ModernTrayMenu
from server.version import APP_ID, APP_NAME


def _configure_webview2_env(disable_gpu: bool = False) -> None:
    """Hardening flags for Edge WebView2 across diverse Windows PCs.

    - --no-proxy-server: prevents Clash/VPN/dead system proxies from hijacking 127.0.0.1:8787
    - --disable-features=CalculateNativeWinOcclusion,... & --disable-renderer-backgrounding:
      prevents WebView2 compositor from freezing solid white when restored from tray or sleep.
    """
    extra_flags = [
        "--no-proxy-server",
        "--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling",
        "--disable-renderer-backgrounding",
        "--disable-background-timer-throttling",
        "--disable-backgrounding-occluded-windows",
    ]
    if disable_gpu or os.environ.get("LLM_STUDIO_DISABLE_GPU") == "1":
        extra_flags.append("--disable-gpu")
    existing = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "").strip()
    merged = existing.split() if existing else []
    for fl in extra_flags:
        if fl not in merged:
            merged.append(fl)
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = " ".join(merged)


def _acquire_single_instance_mutex() -> tuple[int | None, bool]:
    """Ensure only one desktop GUI host touches the WebView2 profile at a time."""
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, "Local\\LLM_Studio_SingleInstance_v1")
        err = ctypes.get_last_error()
        return int(handle) if handle else None, err == 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return None, False

_STARTUP_BG_MAP: dict[tuple[str, str], str] = {
    ("light", "ice"): "#F3F7FC",
    ("dark", "ice"): "#13171D",
    ("light", "warm"): "#FAF9F5",
    ("dark", "warm"): "#191816",
    ("light", "mist"): "#F5F6F8",
    ("dark", "mist"): "#151618",
    ("light", "sage"): "#F3F7F4",
    ("dark", "sage"): "#131816",
    ("light", "lavender"): "#F6F4FB",
    ("dark", "lavender"): "#16141C",
    ("light", "blush"): "#FAF4F6",
    ("dark", "blush"): "#1A1517",
}


def _resolve_startup_bg(settings: dict) -> str:
    mode = settings.get("themeMode", "light")
    palette = settings.get("themePalette", "ice")
    if palette == "custom":
        if mode == "dark":
            return "#141518"
        bg = str(settings.get("themeCustomBg") or "#F3F7FC").strip()
        if len(bg) == 7 and bg.startswith("#"):
            return bg.upper()
    return _STARTUP_BG_MAP.get((mode, palette), "#13171D" if mode == "dark" else "#F3F7FC")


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


def _wake_existing_instance() -> bool:
    """If another LLM Studio instance is running (even hidden in tray), reveal it and return True."""
    try:
        r = httpx.post(
            f"http://127.0.0.1:{GATEWAY_PORT}/api/window/show",
            timeout=1.2,
            trust_env=False,
        )
        if r.status_code == 200 and r.json().get("shown"):
            return True
    except Exception:
        pass
    return _focus_existing_window()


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
        if r.status_code != 200:
            return False
        data = r.json()
        return isinstance(data, dict) and "vramUsedGb" in data
    except Exception:
        return False


def _run_self_test() -> int:
    """Verify frozen bundle assets, FastAPI app & runtime detection without launching GUI."""
    out_log = DATA_DIR / "logs" / "selftest.txt"
    out_log.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"FROZEN={FROZEN}",
        f"WEB_INDEX={(WEB_DIR / 'index.html').exists()}",
        f"ICON={ICON_FILE.exists()}",
        f"DATA_DIR={DATA_DIR}",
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
        lines.append(f"THEME_PALETTE={snap['theme']['palette']}")
        lines.append(f"LOCAL_MODELS={len(snap['models'])}")
        lines.append(f"CATALOG_LLM={len(snap['catalog']['llm'])}")
        lines.append(f"CATALOG_IMAGE={len(snap['catalog']['image'])}")
        lines.append(f"CATALOG_VIDEO={len(snap['catalog']['video'])}")
        lines.append(f"CATALOG_AUDIO={len(snap['catalog']['audio'])}")
        lines.append(f"SD_RT_INSTALLED={snap['sdRuntime']['installed']}")
        lines.append(f"AUDIO_RT_INSTALLED={snap['audioRuntime']['installed']}")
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
    _mutex_handle, already_running = _acquire_single_instance_mutex()
    if already_running:
        if _wake_existing_instance():
            return
        # Give a starting instance up to 2.5s to become ready before waking again
        for _ in range(5):
            time.sleep(0.5)
            if _wake_existing_instance():
                return
    elif _wake_existing_instance():
        return

    _configure_webview2_env(disable_gpu="--software-gpu" in args)
    warm_hardware_cache_async()
    import webview

    settings = db.get_settings()
    startup_bg = _resolve_startup_bg(settings)
    owns_server = False
    uv_server: uvicorn.Server | None = None

    if not _is_server_up():
        host = "0.0.0.0" if settings["allowLan"] else "127.0.0.1"
        config = uvicorn.Config(
            app, host=host, port=GATEWAY_PORT, log_config=None, access_log=False
        )
        uv_server = uvicorn.Server(config)
        srv_err: list[str] = []

        def _serve() -> None:
            try:
                uv_server.run()
            except BaseException as exc:
                srv_err.append(str(exc))

        srv_thread = threading.Thread(target=_serve, daemon=True)
        srv_thread.start()
        owns_server = True

        deadline = time.time() + 15.0
        while time.time() < deadline:
            if _is_server_up():
                break
            if not srv_thread.is_alive():
                break
            time.sleep(0.12)

        if not _is_server_up():
            msg = (
                f"本地端口 {GATEWAY_PORT} 启动失败（可能已被其他软件占用）。\n"
                f"请关闭占用端口 {GATEWAY_PORT} 的程序后重试。"
            )
            if srv_err:
                msg += f"\n\n详情：{srv_err[0]}"
            try:
                ctypes.windll.user32.MessageBoxW(0, msg, f"{APP_NAME} 启动失败", 0x10)
            except Exception:
                pass
            return

    holder: list = []
    maximized = [False]
    tray_ref: list = [None]
    tray_menu_ref: list = [None]
    tray_keepalive: list = []
    force_quit = [False]
    shown_tray_tip = [False]

    def _log_desktop(msg: str) -> None:
        try:
            lp = DATA_DIR / "logs" / "desktop.log"
            lp.parent.mkdir(parents=True, exist_ok=True)
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            with open(lp, "a", encoding="utf-8") as f:
                f.write(f"[{ts}] {msg}\n")
        except Exception:
            pass

    def dispose_tray() -> None:
        tm = tray_menu_ref[0]
        if tm is not None:
            try:
                tm.dispose()
            except Exception:
                pass
            tray_menu_ref[0] = None
        ni = tray_ref[0]
        if ni is not None:
            try:
                ni.Visible = False
                ni.Dispose()
            except Exception:
                pass
            tray_ref[0] = None
        tray_keepalive.clear()

    def _nudge_webview_repaint(form) -> None:
        """Force WinForms + embedded WebView2 swapchain repaint after tray restore or wake."""
        try:
            form.PerformLayout()
            form.Invalidate(True)
            form.Update()

            def _walk(ctrl) -> None:
                try:
                    for child in ctrl.Controls:
                        try:
                            child.Invalidate()
                            child.Update()
                        except Exception:
                            pass
                        _walk(child)
                except Exception:
                    pass

            _walk(form)
        except Exception:
            pass

    def _attach_webview2_recovery(form) -> None:
        """Auto-reload WebView2 if the Chromium renderer crashes or freezes instead of staying white."""
        try:
            def _bind_core(core) -> None:
                if core is None:
                    return

                def on_process_failed(_sender, args) -> None:
                    kind = getattr(args, "ProcessFailedKind", "unknown")
                    _log_desktop(f"WebView2 ProcessFailed ({kind}) -> auto-reloading UI")
                    try:
                        core.Reload()
                    except Exception:
                        try:
                            core.Navigate(f"http://127.0.0.1:{GATEWAY_PORT}/")
                        except Exception:
                            pass

                tray_keepalive.append(on_process_failed)
                core.ProcessFailed += on_process_failed

            def _walk(ctrl) -> None:
                for child in ctrl.Controls:
                    if hasattr(child, "CoreWebView2"):
                        try:
                            if child.CoreWebView2 is not None:
                                _bind_core(child.CoreWebView2)
                            elif hasattr(child, "CoreWebView2InitializationCompleted"):
                                def on_init_done(sender, _args) -> None:
                                    try:
                                        _bind_core(sender.CoreWebView2)
                                    except Exception:
                                        pass

                                tray_keepalive.append(on_init_done)
                                child.CoreWebView2InitializationCompleted += on_init_done
                        except Exception:
                            pass
                    _walk(child)

            _walk(form)
        except Exception as exc:
            _log_desktop(f"attach webview2 recovery skipped: {exc}")

    def show_from_tray() -> bool:
        if not holder:
            return False
        win_obj = holder[0]
        try:
            import System  # type: ignore
            import System.Windows.Forms as WinForms  # type: ignore

            form = win_obj.native

            def _do_show() -> None:
                form.ShowInTaskbar = True
                form.Show()
                if form.WindowState == WinForms.FormWindowState.Minimized:
                    form.WindowState = WinForms.FormWindowState.Normal
                form.Activate()
                form.BringToFront()
                form.TopMost = True
                form.TopMost = False
                _nudge_webview_repaint(form)

            if form.InvokeRequired:
                form.BeginInvoke(System.Action(_do_show))
            else:
                _do_show()
            return True
        except Exception:
            try:
                win_obj.show()
                return True
            except Exception:
                return False

    def hide_to_tray() -> None:
        if not holder:
            return
        win_obj = holder[0]
        try:
            import System  # type: ignore

            form = win_obj.native

            def _do_hide() -> None:
                form.Hide()
                form.ShowInTaskbar = False
                ni = tray_ref[0]
                if ni is not None and not shown_tray_tip[0]:
                    shown_tray_tip[0] = True
                    try:
                        ni.BalloonTipTitle = APP_NAME
                        ni.BalloonTipText = "已最小化到系统托盘，本地模型与网关继续在后台运行"
                        ni.ShowBalloonTip(2600)
                    except Exception:
                        pass

            if form.InvokeRequired:
                form.BeginInvoke(System.Action(_do_hide))
            else:
                _do_hide()
        except Exception:
            win_obj.hide()

    def quit_app() -> None:
        force_quit[0] = True
        dispose_tray()
        if holder:
            try:
                holder[0].destroy()
            except Exception:
                pass
        if owns_server:
            runtime.stop()
            sd_runtime.stop()
            audio_runtime.stop()
            if uv_server is not None:
                uv_server.should_exit = True
        os._exit(0)

    register_window_activator(show_from_tray)
    register_tray_disposer(dispose_tray)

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
            if db.get_settings().get("minimizeToTray", True) and tray_ref[0] is not None:
                hide_to_tray()
            else:
                quit_app()

        def quit_app(self) -> None:
            quit_app()

        def pick_folder(self, initial_dir: str = "") -> str:
            if not holder:
                return ""
            try:
                dialog_type = getattr(
                    getattr(webview, "FileDialog", webview),
                    "FOLDER",
                    getattr(webview, "FOLDER_DIALOG", 20),
                )
                start_dir = initial_dir if initial_dir and Path(initial_dir).exists() else str(DATA_DIR)
                res = holder[0].create_file_dialog(dialog_type, directory=start_dir)
                if res and len(res) > 0:
                    return str(res[0])
            except Exception:
                pass
            return ""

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
        background_color=startup_bg,
        text_select=True,
    )
    holder.append(win)

    def reset_window_position() -> None:
        if not holder:
            return
        win_obj = holder[0]
        try:
            import System  # type: ignore
            import System.Drawing as Drawing  # type: ignore
            import System.Windows.Forms as WinForms  # type: ignore

            form = win_obj.native

            def _do_reset() -> None:
                wa = WinForms.Screen.PrimaryScreen.WorkingArea
                w = min(1140, max(880, wa.Width - 48))
                h = min(760, max(620, wa.Height - 48))
                x = wa.Left + max(0, (wa.Width - w) // 2)
                y = wa.Top + max(0, (wa.Height - h) // 2)
                form.WindowState = WinForms.FormWindowState.Normal
                maximized[0] = False
                form.Size = Drawing.Size(int(w), int(h))
                form.Location = Drawing.Point(int(x), int(y))
                form.ShowInTaskbar = True
                form.Show()
                form.Activate()
                form.BringToFront()
                form.TopMost = True
                form.TopMost = False
                _nudge_webview_repaint(form)

            if form.InvokeRequired:
                form.BeginInvoke(System.Action(_do_reset))
            else:
                _do_reset()
        except Exception:
            show_from_tray()

    def _setup_winforms_tray(form, icon_obj) -> None:
        import System.Windows.Forms as WinForms  # type: ignore

        ni = WinForms.NotifyIcon()
        ni.Text = f"{APP_NAME} · 待机"
        if icon_obj is not None:
            ni.Icon = icon_obj
        ni.Visible = True

        tray_menu = ModernTrayMenu(
            lambda: db.get_settings().get("themeMode", "light") == "dark"
        )
        tray_menu_ref[0] = tray_menu

        def on_open() -> None:
            show_from_tray()

        def on_reset_pos() -> None:
            reset_window_position()

        def on_stop() -> None:
            def _stop_all() -> None:
                runtime.stop()
                sd_runtime.stop()
                audio_runtime.stop()

            threading.Thread(target=_stop_all, daemon=True).start()

        def on_quit() -> None:
            quit_app()

        def _build_menu_rows() -> list[dict]:
            active_names: list[str] = []
            if runtime.is_alive() and runtime.active_model_name:
                active_names.append(runtime.active_model_name)
            if sd_runtime.is_alive() and sd_runtime.active_model_name:
                active_names.append(sd_runtime.active_model_name)
            active_names.extend(audio_runtime.get_active_names())

            if active_names:
                joined = " + ".join(active_names)
                ni.Text = f"{APP_NAME} · {joined}"[:63]
                rows: list[dict] = [
                    {"kind": "status", "label": joined, "running": True},
                    {"kind": "sep"},
                    {"kind": "item", "label": f"打开 {APP_NAME}", "on_click": on_open},
                    {"kind": "item", "label": "停止模型", "on_click": on_stop},
                    {"kind": "item", "label": "重置窗口位置", "on_click": on_reset_pos},
                    {"kind": "sep"},
                    {"kind": "item", "label": "退出", "danger": True, "on_click": on_quit},
                ]
            else:
                ni.Text = f"{APP_NAME} · 待机"
                rows = [
                    {"kind": "status", "label": "待机", "running": False},
                    {"kind": "sep"},
                    {"kind": "item", "label": f"打开 {APP_NAME}", "on_click": on_open},
                    {"kind": "item", "label": "重置窗口位置", "on_click": on_reset_pos},
                    {"kind": "sep"},
                    {"kind": "item", "label": "退出", "danger": True, "on_click": on_quit},
                ]
            return rows

        def on_mouse_up(_sender, args) -> None:
            if args.Button == WinForms.MouseButtons.Right:
                if not tray_menu.was_just_hidden():
                    tray_menu.show_at_cursor(_build_menu_rows())
            elif args.Button == WinForms.MouseButtons.Left:
                tray_menu.hide()
                show_from_tray()

        def on_double_click(_sender, _args) -> None:
            tray_menu.hide()
            show_from_tray()

        ni.MouseUp += on_mouse_up
        ni.DoubleClick += on_double_click
        tray_ref[0] = ni
        # Hold strong references so pythonnet/GC never disposes the tray icon or delegates
        tray_keepalive[:] = [
            ni,
            icon_obj,
            tray_menu,
            on_open,
            on_reset_pos,
            on_stop,
            on_quit,
            on_mouse_up,
            on_double_click,
        ]

        def on_form_closing(_sender, args) -> None:
            if not force_quit[0] and db.get_settings().get("minimizeToTray", True):
                if args.CloseReason == WinForms.CloseReason.UserClosing:
                    args.Cancel = True
                    hide_to_tray()
                    return
            dispose_tray()

        tray_keepalive.append(on_form_closing)
        form.FormClosing += on_form_closing

    def on_shown() -> None:
        try:
            import clr  # type: ignore

            clr.AddReference("System.Drawing")
            clr.AddReference("System.Windows.Forms")
            import System  # type: ignore
            import System.Drawing  # type: ignore

            form = win.native

            def _init_on_ui_thread() -> None:
                try:
                    hwnd = int(form.Handle.ToInt64())
                    _style_frameless_hwnd(hwnd)
                    icon_obj = None
                    if ICON_FILE.exists():
                        try:
                            icon_obj = System.Drawing.Icon(str(ICON_FILE))
                        except Exception as exc:
                            _log_desktop(f"icon load failed: {exc}")
                    if icon_obj is None:
                        icon_obj = System.Drawing.SystemIcons.Application
                    form.Icon = icon_obj
                    _setup_winforms_tray(form, icon_obj)
                    _attach_webview2_recovery(form)
                    _log_desktop(f"tray initialized on UI thread (visible={bool(tray_ref[0] and tray_ref[0].Visible)})")
                except Exception as exc:
                    _log_desktop(f"ui-thread tray init error: {exc!r}")

            if form.InvokeRequired:
                # Use non-blocking BeginInvoke to avoid pywebview GIL / WinForms UI thread deadlocks
                form.BeginInvoke(System.Action(_init_on_ui_thread))
            else:
                _init_on_ui_thread()
        except Exception as exc:
            _log_desktop(f"on_shown error: {exc!r}")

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
        dispose_tray()
        if owns_server:
            runtime.stop()
            sd_runtime.stop()
            audio_runtime.stop()
            if uv_server is not None:
                uv_server.should_exit = True
            os._exit(0)


if __name__ == "__main__":
    main()
