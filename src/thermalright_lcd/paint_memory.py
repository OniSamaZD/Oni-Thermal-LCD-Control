"""Release the window's paint caches while it cannot be seen (2026-11-11, RAM stage).

The approved UI renders its large decorations once into window-sized pixmaps (AtmosphericShell atmosphere,
GlassFrame overlays, the Celestial header renders and their blur, ...) so that scrolling stays smooth. Measured in the
packaged EXE (shared FFmpeg, two videos, window minimized - the normal way ONI runs while the LCDs play): about
seven 15.8 MB and three 8 MB private allocations, roughly 120 MB, kept for a window nobody sees.

When the main window is minimized or hidden (tray), these pixmaps are dropped after a short delay; every widget
rebuilds its own cache on its next paint, exactly as on first show, so nothing changes on screen. No UI code changes:
only the cache attributes the widgets already manage are reset (their keys too, so a paint re-renders).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QPixmapCache


# attribute holding a cached pixmap -> attribute holding its key (reset so the next paint re-renders)
_CACHES = (("_atmosphere", "_atmosphere_key"), ("_overlay_pixmap", "_overlay_key"), ("_cache", "_cache_key"), ("_blur", "_blur_key"), ("_line", "_line_key"))
_DICTS = ("_renders",)
DELAY_MS = 1500
TRIM_AGAIN_MS = 45000


def unfreeze_python_heap() -> None:
    import gc
    if gc.get_freeze_count(): gc.unfreeze()


def trim_process_memory() -> bool:
    """While nobody looks at the window: collect Python garbage, give free C-heap pages back and let Windows move the
    process' untouched pages out of its working set. Pages still in use (an LCD video playing in the background)
    come straight back; the RAM shown in Task Manager drops to what ONI actually uses. Nothing is freed that is
    needed, so nothing changes on the LCDs or on screen."""
    import gc, sys
    # Collect once, then move every surviving object to the permanent generation: Python's periodic full collections
    # otherwise walk the whole heap (all window widgets) and pull the trimmed pages back in, ~0.1 MB a minute.
    # unfreeze_python_heap() undoes this when the window is shown again.
    gc.collect(); gc.freeze()
    if sys.platform != "win32": return False
    try:
        import ctypes
        try: ctypes.CDLL("ucrtbase")._heapmin()
        except Exception: pass
        kernel = ctypes.WinDLL("kernel32"); handle = kernel.GetCurrentProcess()
        kernel.SetProcessWorkingSetSizeEx.argtypes = (ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_uint32)
        return bool(kernel.SetProcessWorkingSetSizeEx(handle, ctypes.c_size_t(-1), ctypes.c_size_t(-1), 0))
    except Exception:
        return False


def release(window) -> int:
    """Drop the paint caches of every widget of the window; returns how many pixmaps were released."""
    released = 0
    for widget in [window, *window.findChildren(QObject)]:   # also non-widget helpers (cinematic scene blur)
        state = getattr(widget, "__dict__", None)
        if not state: continue
        for value_name, key_name in _CACHES:
            if state.get(value_name) is not None and key_name in state:
                state[value_name] = None; state[key_name] = None; released += 1
        for name in _DICTS:
            cache = state.get(name)
            if isinstance(cache, dict) and cache: released += len(cache); cache.clear()
    for owner in _shared_caches():
        if owner: released += len(owner); owner.clear()
    QPixmapCache.clear()
    return released


def _shared_caches():
    """Class-level sprite caches (small, but rebuilt on demand like the rest)."""
    try:
        from .celestial.kit import IconTile
        yield IconTile._cache
    except Exception:
        return


class _Watcher(QObject):
    def __init__(self, window):
        super().__init__(window); self.window = window; self.released = 0
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(DELAY_MS); self.timer.timeout.connect(self._maybe_release)
        # once more after the LCD pipeline has settled in the background (decoders warmed up, first frames cached)
        self.trim_later = QTimer(self); self.trim_later.setSingleShot(True); self.trim_later.setInterval(TRIM_AGAIN_MS); self.trim_later.timeout.connect(self._trim_again)
        window.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.window and event.type() in (QEvent.WindowStateChange, QEvent.Hide, QEvent.Show):
            if self._unseen(): self.timer.start()
            else: self.timer.stop(); self.trim_later.stop(); unfreeze_python_heap()
        return False

    def _unseen(self) -> bool:
        return self.window.isMinimized() or not self.window.isVisible()

    def _maybe_release(self):
        if self._unseen():
            self.released += release(self.window); trim_process_memory()
            if not self.trim_later.isActive(): self.trim_later.start()

    def _trim_again(self):
        if self._unseen(): trim_process_memory()


def install(window):
    """Watch the main window; returns the watcher (kept by the caller)."""
    watcher = _Watcher(window)
    if watcher._unseen(): watcher.timer.start()   # started minimized / to tray
    return watcher
