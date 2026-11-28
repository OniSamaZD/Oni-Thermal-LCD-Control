"""Native Windows 11 window management for the frameless ONI Celestial window.

Why this exists
---------------
Celestial draws its own title area (banner artwork, rail brand, minimize/maximize/close buttons) and therefore uses
Qt.FramelessWindowHint. For a frameless top-level Qt creates a WS_POPUP window without WS_CAPTION / WS_THICKFRAME /
WS_MAXIMIZEBOX. Windows only offers its window-management features to windows that have those styles and that report
caption / maximize-button areas through WM_NCHITTEST, so before this module:
  * dragging to the top edge never showed the Snap Bar, Win+Z never opened Snap Layouts and hovering the maximize
    button never showed the layout flyout;
  * the title area was moved by Qt (startSystemMove) and a double-click was detected by hand from two presses and
    answered with Qt's showMaximized()/showNormal() on a WS_POPUP window: Qt computes that geometry itself, a 250 ms
    later Celestial rescale rebuild resized the layout again, and a maximized popup covered the taskbar until a second
    correction moved the content inside the work area -- the visible size/position jumps.

What it does
------------
The window keeps Qt.FramelessWindowHint (so Qt still treats the whole window as client area and its geometry stays
correct), and the native styles WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU are added
back. A native event filter then
  * WM_NCCALCSIZE: makes the whole window client area (no visible system title bar or border);
  * WM_GETMINMAXINFO: a maximized window uses its monitor's work area (taskbar stays visible);
  * WM_WINDOWPOSCHANGED: Windows still lets a maximized window overhang its monitor by the invisible frame; the
    window is clipped to the work area with a window region (nothing bleeds onto a neighbouring monitor) and the shell
    insets its content by the same amount in the same layout pass -- no second correction step;
  * WM_NCHITTEST: reports resize edges, HTCAPTION for the banner artwork / rail brand (native drag, Aero Snap, Snap
    Bar, Snap Assist, double-click maximize/restore performed by Windows itself) and HTMAXBUTTON for the Celestial
    maximize button (Windows 11 Snap Layouts flyout);
  * WM_NCLBUTTONDOWN/UP on HTMAXBUTTON: maximize/restore through WM_SYSCOMMAND (native animation, restore geometry);
  * WM_NCMOUSEMOVE / WM_NCMOUSELEAVE: hover state of the Celestial maximize button.
DWM keeps the system drop shadow and Windows 11 rounded corners.

Nothing here touches LCD output, workers or timers; the filter runs only on GUI-thread window messages of one HWND.
"""
from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QPoint

IS_WINDOWS = sys.platform == "win32"

WM_GETMINMAXINFO = 0x0024; WM_WINDOWPOSCHANGING = 0x0046; WM_WINDOWPOSCHANGED = 0x0047; WM_NCCALCSIZE = 0x0083; WM_NCHITTEST = 0x0084; WM_NCMOUSEMOVE = 0x00A0; WM_NCLBUTTONDOWN = 0x00A1; WM_NCLBUTTONUP = 0x00A2
WM_NCLBUTTONDBLCLK = 0x00A3; WM_NCMOUSELEAVE = 0x02A2; WM_SYSCOMMAND = 0x0112; WM_NCRBUTTONUP = 0x00A5
HTCLIENT = 1; HTCAPTION = 2; HTMAXBUTTON = 9; HTLEFT = 10; HTRIGHT = 11; HTTOP = 12; HTTOPLEFT = 13; HTTOPRIGHT = 14; HTBOTTOM = 15; HTBOTTOMLEFT = 16; HTBOTTOMRIGHT = 17
SC_MAXIMIZE = 0xF030; SC_RESTORE = 0xF120
GWL_STYLE = -16; WS_CAPTION = 0x00C00000; WS_THICKFRAME = 0x00040000; WS_MINIMIZEBOX = 0x00020000; WS_MAXIMIZEBOX = 0x00010000; WS_SYSMENU = 0x00080000
SWP_NOSIZE = 0x1; SWP_NOMOVE = 0x2; SWP_NOZORDER = 0x4; SWP_NOACTIVATE = 0x10; SWP_FRAMECHANGED = 0x20
SM_CXSIZEFRAME = 32; SM_CYSIZEFRAME = 33; SM_CXPADDEDBORDER = 92
DWMWA_WINDOW_CORNER_PREFERENCE = 33; DWMWCP_ROUND = 2


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [("rgrc", _RECT * 3), ("lppos", ctypes.c_void_p)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MINMAXINFO(ctypes.Structure):
    _fields_ = [("ptReserved", _POINT), ("ptMaxSize", _POINT), ("ptMaxPosition", _POINT), ("ptMinTrackSize", _POINT), ("ptMaxTrackSize", _POINT)]


class _WINDOWPOS(ctypes.Structure):
    _fields_ = [("hwnd", ctypes.c_void_p), ("hwndInsertAfter", ctypes.c_void_p), ("x", ctypes.c_int), ("y", ctypes.c_int), ("cx", ctypes.c_int), ("cy", ctypes.c_int), ("flags", ctypes.c_uint)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", _RECT), ("rcWork", _RECT), ("dwFlags", ctypes.c_ulong)]


class _MARGINS(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int), ("top", ctypes.c_int), ("bottom", ctypes.c_int)]


class _MSG(ctypes.Structure):
    _fields_ = [("hWnd", ctypes.c_void_p), ("message", ctypes.c_uint), ("wParam", ctypes.c_size_t), ("lParam", ctypes.c_ssize_t),
                ("time", ctypes.c_ulong), ("pt_x", ctypes.c_long), ("pt_y", ctypes.c_long)]


def _api():
    user32 = ctypes.WinDLL("user32", use_last_error=True); dwm = ctypes.WinDLL("dwmapi")
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t; user32.GetWindowLongPtrW.argtypes = (ctypes.c_void_p, ctypes.c_int)
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t; user32.SetWindowLongPtrW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t)
    user32.SetWindowPos.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint)
    user32.IsZoomed.argtypes = (ctypes.c_void_p,); user32.GetWindowRect.argtypes = (ctypes.c_void_p, ctypes.POINTER(_RECT))
    user32.GetDpiForWindow.argtypes = (ctypes.c_void_p,); user32.GetDpiForWindow.restype = ctypes.c_uint
    user32.GetSystemMetricsForDpi.argtypes = (ctypes.c_int, ctypes.c_uint)
    user32.ScreenToClient.argtypes = (ctypes.c_void_p, ctypes.POINTER(_POINT))
    user32.MonitorFromRect.argtypes = (ctypes.POINTER(_RECT), ctypes.c_ulong); user32.MonitorFromRect.restype = ctypes.c_void_p
    user32.MonitorFromWindow.argtypes = (ctypes.c_void_p, ctypes.c_ulong); user32.MonitorFromWindow.restype = ctypes.c_void_p
    user32.GetMonitorInfoW.argtypes = (ctypes.c_void_p, ctypes.POINTER(_MONITORINFO))
    user32.PostMessageW.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)
    dwm.DwmExtendFrameIntoClientArea.argtypes = (ctypes.c_void_p, ctypes.POINTER(_MARGINS))
    dwm.DwmSetWindowAttribute.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint)
    return user32, dwm


class NativeFrame(QAbstractNativeEventFilter):
    """Native caption / snap / resize behaviour for one frameless QWidget window (Windows only).

    `drag_test(widget)` says whether a pressed child widget belongs to the draggable title area;
    `max_button()` returns the Celestial maximize button (or None)."""

    BORDER = 8   # logical px of the resize band at the window edge (when not maximized)

    def __init__(self, window, drag_test, max_button):
        super().__init__(); self.window = window; self.drag_test = drag_test; self.max_button = max_button
        self.hwnd = None; self.installed = False; self._hover = False; self._api = None; self._region = None; self._gdi = None
        import os
        path = os.environ.get("ONI_WINFRAME_TRACE"); self._trace = open(path, "a", encoding="utf-8") if path else None   # diagnostics only

    # ---- install / remove -----------------------------------------------------------------------------------------
    def attach(self) -> bool:
        import os
        from PySide6.QtGui import QGuiApplication
        if os.environ.get("ONI_CELESTIAL_NATIVE_FRAME") == "0": return False   # diagnostics: the previous Qt-only frameless behaviour
        if not IS_WINDOWS or QGuiApplication.platformName() != "windows": return False   # e.g. the off-screen test platform
        try:
            self._api = _api(); user32, dwm = self._api
            self._gdi = ctypes.WinDLL("gdi32"); self._gdi.CreateRectRgn.argtypes = (ctypes.c_int,) * 4; self._gdi.CreateRectRgn.restype = ctypes.c_void_p
            user32.SetWindowRgn.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool)
            self.hwnd = int(self.window.winId())
            style = user32.GetWindowLongPtrW(self.hwnd, GWL_STYLE)
            user32.SetWindowLongPtrW(self.hwnd, GWL_STYLE, style | WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU)
            margins = _MARGINS(1, 1, 1, 1); dwm.DwmExtendFrameIntoClientArea(self.hwnd, ctypes.byref(margins))   # DWM shadow
            corner = ctypes.c_int(DWMWCP_ROUND); dwm.DwmSetWindowAttribute(self.hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner))
            QCoreApplication.instance().installNativeEventFilter(self); self.installed = True
            user32.SetWindowPos(self.hwnd, None, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
            return True
        except Exception:
            self.detach(); return False

    def detach(self):
        if self._region is not None and self._api is not None:
            try: self._api[0].SetWindowRgn(self.hwnd, None, True)
            except Exception: pass
            self._region = None
        app = QCoreApplication.instance()
        if self.installed and app is not None: app.removeNativeEventFilter(self)
        self.installed = False; self._set_hover(False)

    # ---- helpers --------------------------------------------------------------------------------------------------
    def _frame(self) -> int:
        user32 = self._api[0]; dpi = user32.GetDpiForWindow(self.hwnd) or 96
        return user32.GetSystemMetricsForDpi(SM_CXSIZEFRAME, dpi) + user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi)

    def _set_hover(self, on: bool):
        if on == self._hover: return
        self._hover = on
        try:
            button = self.max_button()
            if button is not None: button.setProperty("nchover", on); button.style().unpolish(button); button.style().polish(button); button.update()
        except RuntimeError: pass

    def hit_test(self, x: int, y: int) -> int:
        """x, y: physical screen coordinates from WM_NCHITTEST."""
        user32 = self._api[0]; rect = _RECT(); user32.GetWindowRect(self.hwnd, ctypes.byref(rect))
        if not user32.IsZoomed(self.hwnd):
            ratio = (user32.GetDpiForWindow(self.hwnd) or 96) / 96; band = max(4, round(self.BORDER * ratio))
            left = x < rect.left + band; right = x >= rect.right - band; top = y < rect.top + band; bottom = y >= rect.bottom - band
            if top and left: return HTTOPLEFT
            if top and right: return HTTOPRIGHT
            if bottom and left: return HTBOTTOMLEFT
            if bottom and right: return HTBOTTOMRIGHT
            if left: return HTLEFT
            if right: return HTRIGHT
            if top: return HTTOP
            if bottom: return HTBOTTOM
        # physical screen point -> physical client point -> Qt logical client point (per-monitor DPI safe)
        point = _POINT(x, y); user32.ScreenToClient(self.hwnd, ctypes.byref(point)); ratio = max(.5, self.window.devicePixelRatioF())
        local = QPoint(int(point.x / ratio), int(point.y / ratio)); child = self.window.childAt(local)
        button = self.max_button()
        if button is not None and child is not None and (child is button or button.isAncestorOf(child)): return HTMAXBUTTON
        if child is not None and self.drag_test(child): return HTCAPTION
        return HTCLIENT

    def _clip_to_monitor(self):
        """A maximized window always overhangs its monitor by the invisible frame (8 px at 100 %, traced 2026-11-08);
        Windows re-applies it after any WM_GETMINMAXINFO / WM_WINDOWPOSCHANGING change. Because the whole window is
        client area here, that overhang would be painted onto the neighbouring monitor. While maximized the window is
        clipped to its monitor's work area with a window region (the shell keeps its content inside with matching
        margins, see CelestialController._taskbar_insets); the region is removed again when the window is restored."""
        user32, gdi = self._api[0], self._gdi
        if user32.IsZoomed(self.hwnd):
            rect = _RECT(); user32.GetWindowRect(self.hwnd, ctypes.byref(rect)); monitor = user32.MonitorFromWindow(self.hwnd, 2)
            info = _MONITORINFO(); info.cbSize = ctypes.sizeof(_MONITORINFO)
            if not monitor or not user32.GetMonitorInfoW(monitor, ctypes.byref(info)): return
            work = info.rcWork; key = (rect.left, rect.top, rect.right, rect.bottom, work.left, work.top, work.right, work.bottom)
            if key == self._region: return
            region = gdi.CreateRectRgn(work.left - rect.left, work.top - rect.top, work.right - rect.left, work.bottom - rect.top)
            if region: user32.SetWindowRgn(self.hwnd, region, True); self._region = key   # the system owns the region now
        elif self._region is not None:
            user32.SetWindowRgn(self.hwnd, None, True); self._region = None

    # ---- native events ------------------------------------------------------------------------------------------
    def nativeEventFilter(self, event_type, message):
        if not self.installed or bytes(event_type) != b"windows_generic_MSG": return False, 0
        msg = _MSG.from_address(int(message))
        if msg.hWnd is None or int(msg.hWnd) != self.hwnd: return False, 0
        kind = msg.message
        trace = self._trace
        if trace is not None and kind in (WM_GETMINMAXINFO, WM_WINDOWPOSCHANGING, WM_SYSCOMMAND, 0x0047, 0x0005):
            try:
                extra = ""
                if kind in (WM_WINDOWPOSCHANGING, 0x0047): p = _WINDOWPOS.from_address(msg.lParam); extra = f"x={p.x} y={p.y} cx={p.cx} cy={p.cy} flags={p.flags:#x}"
                trace.write(f"msg={kind:#06x} wParam={msg.wParam:#x} zoomed={self._api[0].IsZoomed(self.hwnd)} {extra}\n"); trace.flush()
            except Exception as exc: trace.write(f"trace error {exc!r}\n")
        try:
            if kind == WM_NCCALCSIZE and msg.wParam: return True, 0   # the whole window is client area
            if kind == WM_GETMINMAXINFO:
                user32 = self._api[0]; monitor = user32.MonitorFromWindow(self.hwnd, 2); info = _MONITORINFO(); info.cbSize = ctypes.sizeof(_MONITORINFO)
                if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                    mmi = _MINMAXINFO.from_address(msg.lParam); work, full = info.rcWork, info.rcMonitor
                    mmi.ptMaxPosition.x = work.left - full.left; mmi.ptMaxPosition.y = work.top - full.top
                    mmi.ptMaxSize.x = work.right - work.left; mmi.ptMaxSize.y = work.bottom - work.top
                return False, 0   # Qt still applies the widget minimum / maximum track sizes
            if kind == WM_WINDOWPOSCHANGED: self._clip_to_monitor()
            if kind == WM_NCHITTEST:
                x = ctypes.c_short(msg.lParam & 0xFFFF).value; y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                result = self.hit_test(x, y); self._set_hover(result == HTMAXBUTTON); return True, result
            if kind == WM_NCMOUSEMOVE: self._set_hover(msg.wParam == HTMAXBUTTON); return False, 0
            if kind == WM_NCMOUSELEAVE: self._set_hover(False); return False, 0
            if kind in (WM_NCLBUTTONDOWN, WM_NCLBUTTONDBLCLK) and msg.wParam == HTMAXBUTTON: return True, 0   # handled on button up
            if kind == WM_NCLBUTTONUP and msg.wParam == HTMAXBUTTON:
                command = SC_RESTORE if self._api[0].IsZoomed(self.hwnd) else SC_MAXIMIZE
                self._api[0].PostMessageW(self.hwnd, WM_SYSCOMMAND, command, 0); return True, 0
        except Exception as exc:
            if trace is not None: trace.write(f"filter error {exc!r}\n"); trace.flush()
            return False, 0
        return False, 0
