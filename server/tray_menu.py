"""Modern Windows 11 native-styled floating tray popup menu (rounded DWM corners, dark/light auto-theme)."""

from __future__ import annotations

import ctypes
import time
import winreg
from ctypes import wintypes
from typing import Any, Callable


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


def _is_system_dark_tray(fallback_dark: bool = True) -> bool:
    """Match Windows 11 taskbar / system tray dark or light theme."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "SystemUsesLightTheme")
            return int(val) == 0
    except Exception:
        return fallback_dark


def _rgb_to_colorref(r: int, g: int, b: int) -> int:
    return (b << 16) | (g << 8) | r


def _apply_win11_popup_chrome(hwnd: int, dark: bool, border_rgb: tuple[int, int, int]) -> None:
    """Apply Windows 11 native rounded corners, hairline border, drop shadow, and hide from Alt+Tab."""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        GWL_EXSTYLE = -20
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_NOACTIVATE = 0x08000000
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            get_long = user32.GetWindowLongPtrW
            set_long = user32.SetWindowLongPtrW
            get_long.argtypes = [wintypes.HWND, ctypes.c_int]
            get_long.restype = ctypes.c_longlong
            set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_longlong]
            set_long.restype = ctypes.c_longlong
        else:
            get_long = user32.GetWindowLongW
            set_long = user32.SetWindowLongW
            get_long.argtypes = [wintypes.HWND, ctypes.c_int]
            get_long.restype = ctypes.c_long
            set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
            set_long.restype = ctypes.c_long
        ex = get_long(hwnd, GWL_EXSTYLE)
        ex = (ex | WS_EX_TOOLWINDOW) & ~WS_EX_NOACTIVATE
        set_long(hwnd, GWL_EXSTYLE, ex)
    except Exception:
        pass

    try:
        dwm = ctypes.WinDLL("dwmapi")
        dwm.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        # DWMWA_USE_IMMERSIVE_DARK_MODE (20)
        dark_val = ctypes.c_int(1 if dark else 0)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), 4)
        # DWMWA_WINDOW_CORNER_PREFERENCE (33) = DWMWCP_ROUND (2)
        round_val = ctypes.c_int(2)
        dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(round_val), 4)
        # DWMWA_BORDER_COLOR (34)
        border_val = ctypes.c_uint(_rgb_to_colorref(*border_rgb))
        dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_val), 4)
        # Activate native Windows 11 drop shadow on borderless window
        dwm.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.POINTER(_MARGINS)]
        margins = _MARGINS(0, 0, 0, 1)
        dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
    except Exception:
        pass


def _get_dpi_scale(hwnd: int, fallback_dpi: int = 96) -> float:
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetDpiForWindow.argtypes = [wintypes.HWND]
        user32.GetDpiForWindow.restype = wintypes.UINT
        dpi = int(user32.GetDpiForWindow(hwnd))
        if dpi >= 96:
            return dpi / 96.0
    except Exception:
        pass
    return max(1.0, fallback_dpi / 96.0)


def _set_foreground(hwnd: int) -> None:
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        # Ensure popup floats above Windows 11 TopMost taskbar / tray overflow flyout
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        HWND_TOPMOST = ctypes.c_void_p(-1)
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_SHOWWINDOW = 0x0040
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


class ModernTrayMenu:
    """Crisp, DPI-aware, dark/light adaptive Windows 11 floating menu for WinForms NotifyIcon."""

    def __init__(self, get_fallback_dark: Callable[[], bool]) -> None:
        import System.Drawing as Drawing  # type: ignore
        import System.Reflection as Reflection  # type: ignore
        import System.Windows.Forms as WinForms  # type: ignore

        self._Drawing = Drawing
        self._WinForms = WinForms
        self._get_fallback_dark = get_fallback_dark

        form = WinForms.Form()
        form.FormBorderStyle = getattr(WinForms.FormBorderStyle, "None")
        form.ShowInTaskbar = False
        form.TopMost = True
        form.StartPosition = WinForms.FormStartPosition.Manual
        form.KeyPreview = True
        form.AutoScaleMode = getattr(WinForms.AutoScaleMode, "None")

        # Enable double-buffering via reflection to eliminate any hover flicker
        try:
            prop = form.GetType().GetProperty(
                "DoubleBuffered",
                Reflection.BindingFlags.Instance | Reflection.BindingFlags.NonPublic,
            )
            if prop is not None:
                prop.SetValue(form, True, None)
        except Exception:
            pass

        self._form = form
        self._rows: list[dict[str, Any]] = []
        self._rects: list[tuple[int, int, int, int]] = []
        self._hovered_idx: int = -1
        self._dark: bool = True
        self._scale: float = 1.0
        self._palette: dict[str, tuple[int, int, int]] = {}
        self._last_hide_ts: float = 0.0

        # Bind handlers and keep strong references so pythonnet GC never collects them
        self._on_paint_cb = self._on_paint
        self._on_mouse_move_cb = self._on_mouse_move
        self._on_mouse_leave_cb = self._on_mouse_leave
        self._on_mouse_up_cb = self._on_mouse_up
        self._on_deactivate_cb = self._on_deactivate
        self._on_key_down_cb = self._on_key_down

        form.Paint += self._on_paint_cb
        form.MouseMove += self._on_mouse_move_cb
        form.MouseLeave += self._on_mouse_leave_cb
        form.MouseUp += self._on_mouse_up_cb
        form.Deactivate += self._on_deactivate_cb
        form.KeyDown += self._on_key_down_cb

    def _build_palette(self, dark: bool) -> dict[str, tuple[int, int, int]]:
        if dark:
            return {
                "bg": (31, 32, 35),
                "border": (56, 58, 64),
                "hover": (47, 49, 55),
                "danger_hover": (66, 36, 39),
                "danger_text": (248, 128, 128),
                "text": (240, 242, 245),
                "status_active": (214, 222, 232),
                "muted": (142, 149, 160),
                "sep": (50, 52, 58),
                "dot_idle": (110, 117, 128),
                "dot_running": (74, 222, 128),
            }
        return {
            "bg": (255, 255, 255),
            "border": (214, 220, 228),
            "hover": (241, 243, 247),
            "danger_hover": (253, 238, 238),
            "danger_text": (214, 48, 49),
            "text": (24, 26, 31),
            "status_active": (44, 52, 64),
            "muted": (116, 124, 136),
            "sep": (232, 236, 241),
            "dot_idle": (156, 163, 175),
            "dot_running": (22, 163, 74),
        }

    def _c(self, key: str):
        r, g, b = self._palette[key]
        return self._Drawing.Color.FromArgb(r, g, b)

    def _s(self, px: float) -> int:
        return max(1, int(round(px * self._scale)))

    def show_at_cursor(self, rows: list[dict[str, Any]]) -> None:
        WinForms = self._WinForms
        Drawing = self._Drawing

        # Ensure native handle exists so we can read exact per-monitor DPI
        hwnd = int(self._form.Handle.ToInt64())
        pt = WinForms.Cursor.Position
        screen = WinForms.Screen.FromPoint(pt)
        self._scale = _get_dpi_scale(hwnd, getattr(self._form, "DeviceDpi", 96))

        self._dark = _is_system_dark_tray(self._get_fallback_dark())
        self._palette = self._build_palette(self._dark)
        self._form.BackColor = self._c("bg")
        self._rows = list(rows)
        self._hovered_idx = -1

        # Compute crisp DPI-scaled layout & measure text width
        font_item = Drawing.Font(
            "Microsoft YaHei UI", 13.5 * self._scale, Drawing.FontStyle.Regular, Drawing.GraphicsUnit.Pixel
        )
        font_status = Drawing.Font(
            "Microsoft YaHei UI", 12.0 * self._scale, Drawing.FontStyle.Regular, Drawing.GraphicsUnit.Pixel
        )
        try:
            max_text_w = self._s(148)
            for row in self._rows:
                kind = row.get("kind", "item")
                label = str(row.get("label") or "")
                if kind == "item":
                    sz = WinForms.TextRenderer.MeasureText(label, font_item)
                    max_text_w = max(max_text_w, int(sz.Width) + self._s(36))
                elif kind == "status":
                    sz = WinForms.TextRenderer.MeasureText(label, font_status)
                    max_text_w = max(max_text_w, int(sz.Width) + self._s(48))
        finally:
            font_item.Dispose()
            font_status.Dispose()

        menu_w = max(self._s(196), min(self._s(268), max_text_w))
        y = self._s(6)
        rects: list[tuple[int, int, int, int]] = []
        for row in self._rows:
            kind = row.get("kind", "item")
            if kind == "sep":
                h = self._s(9)
            elif kind == "status":
                h = self._s(30)
            else:
                h = self._s(36)
            rects.append((0, y, menu_w, h))
            y += h
        menu_h = y + self._s(6)
        self._rects = rects

        # Position cleanly above cursor, clamped inside monitor bounds
        bounds = screen.Bounds
        margin = self._s(8)
        gap = self._s(8)
        x = pt.X - int(menu_w * 0.25)
        top = pt.Y - menu_h - gap
        if top < bounds.Top + margin:
            top = pt.Y + gap
        if top + menu_h > bounds.Bottom - margin:
            top = bounds.Bottom - menu_h - margin
        if x + menu_w > bounds.Right - margin:
            x = bounds.Right - menu_w - margin
        if x < bounds.Left + margin:
            x = bounds.Left + margin

        self._form.Size = Drawing.Size(menu_w, menu_h)
        self._form.Location = Drawing.Point(int(x), int(top))
        _apply_win11_popup_chrome(hwnd, self._dark, self._palette["border"])
        self._form.Invalidate()
        self._form.Show()
        self._form.Update()
        _set_foreground(hwnd)
        self._form.Activate()

    def hide(self) -> None:
        if self._form.Visible:
            self._hovered_idx = -1
            self._last_hide_ts = time.monotonic()
            self._form.Hide()

    def was_just_hidden(self, threshold_sec: float = 0.22) -> bool:
        return (time.monotonic() - self._last_hide_ts) < threshold_sec

    def dispose(self) -> None:
        try:
            self._form.Hide()
            self._form.Dispose()
        except Exception:
            pass

    def _is_interactive(self, idx: int) -> bool:
        return 0 <= idx < len(self._rows) and self._rows[idx].get("kind") == "item" and bool(
            self._rows[idx].get("enabled", True)
        )

    def _hit_test(self, y: int) -> int:
        for idx, (_rx, ry, _rw, rh) in enumerate(self._rects):
            if ry <= y < ry + rh:
                return idx if self._is_interactive(idx) else -1
        return -1

    def _on_mouse_move(self, _sender, args) -> None:
        idx = self._hit_test(args.Y)
        if idx != self._hovered_idx:
            self._hovered_idx = idx
            self._form.Cursor = (
                self._WinForms.Cursors.Hand if idx >= 0 else self._WinForms.Cursors.Default
            )
            self._form.Invalidate()

    def _on_mouse_leave(self, _sender, _args) -> None:
        if self._hovered_idx != -1:
            self._hovered_idx = -1
            self._form.Cursor = self._WinForms.Cursors.Default
            self._form.Invalidate()

    def _trigger(self, idx: int) -> None:
        if not self._is_interactive(idx):
            return
        cb = self._rows[idx].get("on_click")
        self.hide()
        if callable(cb):
            cb()

    def _on_mouse_up(self, _sender, args) -> None:
        if args.Button == self._WinForms.MouseButtons.Left:
            idx = self._hit_test(args.Y)
            if idx >= 0:
                self._trigger(idx)

    def _on_deactivate(self, _sender, _args) -> None:
        self.hide()

    def _on_key_down(self, _sender, args) -> None:
        Keys = self._WinForms.Keys
        if args.KeyCode == Keys.Escape:
            self.hide()
            return
        interactive = [i for i in range(len(self._rows)) if self._is_interactive(i)]
        if not interactive:
            return
        if args.KeyCode == Keys.Down:
            if self._hovered_idx not in interactive:
                self._hovered_idx = interactive[0]
            else:
                pos = interactive.index(self._hovered_idx)
                self._hovered_idx = interactive[(pos + 1) % len(interactive)]
            self._form.Invalidate()
        elif args.KeyCode == Keys.Up:
            if self._hovered_idx not in interactive:
                self._hovered_idx = interactive[-1]
            else:
                pos = interactive.index(self._hovered_idx)
                self._hovered_idx = interactive[(pos - 1) % len(interactive)]
            self._form.Invalidate()
        elif args.KeyCode in (Keys.Enter, Keys.Return, Keys.Space):
            if self._hovered_idx >= 0:
                self._trigger(self._hovered_idx)

    @staticmethod
    def _rounded_rect_path(x: float, y: float, w: float, h: float, r: float):
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        path = Drawing2D.GraphicsPath()
        d = max(2.0, min(r * 2.0, w, h))
        path.AddArc(x, y, d, d, 180, 90)
        path.AddArc(x + w - d, y, d, d, 270, 90)
        path.AddArc(x + w - d, y + h - d, d, d, 0, 90)
        path.AddArc(x, y + h - d, d, d, 90, 90)
        path.CloseFigure()
        return path

    def _on_paint(self, _sender, args) -> None:
        Drawing = self._Drawing
        WinForms = self._WinForms
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        g = args.Graphics
        g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
        g.PixelOffsetMode = Drawing2D.PixelOffsetMode.HighQuality
        g.Clear(self._c("bg"))

        font_item = Drawing.Font(
            "Microsoft YaHei UI", 13.5 * self._scale, Drawing.FontStyle.Regular, Drawing.GraphicsUnit.Pixel
        )
        font_status = Drawing.Font(
            "Microsoft YaHei UI", 12.0 * self._scale, Drawing.FontStyle.Regular, Drawing.GraphicsUnit.Pixel
        )
        tff = (
            WinForms.TextFormatFlags.VerticalCenter
            | WinForms.TextFormatFlags.Left
            | WinForms.TextFormatFlags.SingleLine
            | WinForms.TextFormatFlags.EndEllipsis
            | WinForms.TextFormatFlags.NoPrefix
        )
        try:
            pad_x = self._s(6)
            text_left = self._s(16)
            pill_r = float(self._s(6))

            for idx, (row, (rx, ry, rw, rh)) in enumerate(zip(self._rows, self._rects)):
                kind = row.get("kind", "item")

                if kind == "sep":
                    mid_y = ry + rh // 2
                    pen = Drawing.Pen(self._c("sep"), max(1.0, self._scale * 0.9))
                    try:
                        g.DrawLine(pen, 0, mid_y, rw, mid_y)
                    finally:
                        pen.Dispose()
                    continue

                if kind == "status":
                    running = bool(row.get("running"))
                    dot_sz = self._s(7)
                    dot_x = text_left
                    dot_y = ry + (rh - dot_sz) // 2
                    dot_path = self._rounded_rect_path(
                        float(dot_x), float(dot_y), float(dot_sz), float(dot_sz), float(self._s(2))
                    )
                    dot_brush = Drawing.SolidBrush(self._c("dot_running" if running else "dot_idle"))
                    try:
                        g.FillPath(dot_brush, dot_path)
                    finally:
                        dot_brush.Dispose()
                        dot_path.Dispose()

                    tx = dot_x + dot_sz + self._s(8)
                    txt_rect = Drawing.Rectangle(tx, ry, max(10, rw - tx - self._s(12)), rh)
                    WinForms.TextRenderer.DrawText(
                        g,
                        str(row.get("label") or ""),
                        font_status,
                        txt_rect,
                        self._c("status_active" if running else "muted"),
                        tff,
                    )
                    continue

                is_hover = idx == self._hovered_idx
                is_danger = bool(row.get("danger"))
                if is_hover:
                    pill_path = self._rounded_rect_path(
                        float(pad_x),
                        float(ry + self._s(1)),
                        float(rw - pad_x * 2),
                        float(rh - self._s(2)),
                        pill_r,
                    )
                    hb = Drawing.SolidBrush(self._c("danger_hover" if is_danger else "hover"))
                    try:
                        g.FillPath(hb, pill_path)
                    finally:
                        hb.Dispose()
                        pill_path.Dispose()

                txt_color = self._c("danger_text") if (is_hover and is_danger) else self._c("text")
                txt_rect = Drawing.Rectangle(text_left, ry, max(10, rw - text_left - self._s(14)), rh)
                WinForms.TextRenderer.DrawText(
                    g,
                    str(row.get("label") or ""),
                    font_item,
                    txt_rect,
                    txt_color,
                    tff,
                )
        finally:
            font_item.Dispose()
            font_status.Dispose()
