"""Idle-resource guards (2026-11-09 performance work): no hidden-page polling, no per-CPU OpenBLAS buffers."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    HAS_QT = True
except ImportError:
    HAS_QT = False

ROOT = Path(__file__).resolve().parents[1]


class OpenBlasDefaultTests(unittest.TestCase):
    def test_package_import_limits_openblas_to_one_thread_before_numpy_loads(self):
        env = {k: v for k, v in os.environ.items() if k != "OPENBLAS_NUM_THREADS"}; env["PYTHONPATH"] = str(ROOT / "src")
        code = "import thermalright_lcd, os, sys; assert 'numpy' not in sys.modules; import numpy; print(os.environ['OPENBLAS_NUM_THREADS'])"
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr); self.assertEqual(out.stdout.strip(), "1")

    def test_a_value_chosen_by_the_user_is_kept(self):
        env = dict(os.environ); env["PYTHONPATH"] = str(ROOT / "src"); env["OPENBLAS_NUM_THREADS"] = "4"
        out = subprocess.run([sys.executable, "-c", "import thermalright_lcd, os; print(os.environ['OPENBLAS_NUM_THREADS'])"], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(out.stdout.strip(), "4")


class NullSender:
    enabled = True
    def __init__(self): self.frames = 0
    def __call__(self, frame): self.frames += 1; return frame.total_bytes
    def close(self): pass


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class HiddenPagePollingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(); self.senders = {}
        self.patches = [patch.dict(os.environ, {"LOCALAPPDATA": self.folder.name}),
                        patch("thermalright_lcd.gui.build_gui_sender", side_effect=lambda device: self.senders.setdefault(device, NullSender()))]
        for item in self.patches: item.start()
        from thermalright_lcd.gui import MainWindow
        self.window = MainWindow(); self.window.resize(1500, 900); self.window.show(); self.app.processEvents()

    def tearDown(self):
        self.window.shutdown(); self.window.deleteLater(); self.app.processEvents(); QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        for item in reversed(self.patches): item.stop()
        self.folder.cleanup()

    def test_home_and_performance_ticks_do_nothing_while_minimized_and_catch_up_on_restore(self):
        w = self.window; calls = []
        for page in (w.home_page, w.performance_page):
            original = page.refresh; page.refresh = lambda page=page, original=original: (calls.append(page), original())[1]
        w.select_page(0, open_dialog=False); self.app.processEvents(); calls.clear()
        w.showMinimized(); self.app.processEvents()
        for _ in range(3): w.home_page._refresh_if_on_screen(); w.performance_page._refresh_if_on_screen()
        self.assertEqual(calls, [], "a minimized window must not poll its pages")
        w.showNormal(); self.app.processEvents(); w._apply_window_visibility()
        self.assertIn(w.home_page, calls, "the visible page refreshes at once when the window is restored")

    def test_hidden_classic_page_does_not_poll(self):
        w = self.window; calls = []; original = w.performance_page.refresh
        w.performance_page.refresh = lambda: (calls.append(1), original())[1]
        w.select_page(0, open_dialog=False); self.app.processEvents()   # Performance page not selected -> hidden
        self.assertFalse(w.performance_page.isVisible()); w.performance_page._refresh_if_on_screen()
        self.assertEqual(calls, [])

    def test_celestial_page_ticks_refresh_when_visible_and_skip_when_minimized(self):
        # regression: a Celestial page's own `window` attribute (the MainWindow) shadows QWidget.window(); the tick
        # raised TypeError on every timer shot in candidate 20261109-130814, so periodic page refreshes never ran
        w = self.window; w.set_theme("ONI Celestial"); self.app.processEvents()
        page = w.celestial_controller.pages["home"]; calls = []
        original = page.refresh; page.refresh = lambda: (calls.append(1), original())[1]
        page._tick(); self.assertEqual(len(calls), 1)
        w.showMinimized(); self.app.processEvents(); page._tick(); self.assertEqual(len(calls), 1)
        w.showNormal(); self.app.processEvents(); restored = len(calls)   # restoring may itself refresh the visible page
        page._tick(); self.assertEqual(len(calls), restored + 1, "ticks refresh again once the window is restored")
        w.set_theme("ONI Blue"); self.app.processEvents()

    def test_lcd_output_keeps_running_while_the_window_is_minimized(self):
        w = self.window; card = w.card_by_id["0416:5408"]; photo = ROOT / "assets" / "ui" / "oni-display-studio-hero.jpg"
        card.load(photo); card.play(coordinated=True)
        import time
        end = time.monotonic() + 1.5
        while time.monotonic() < end: self.app.processEvents(); time.sleep(.02)
        sent = self.senders["0416:5408"].frames; w.showMinimized()
        end = time.monotonic() + 3.0
        while time.monotonic() < end: self.app.processEvents(); time.sleep(.02)
        self.assertGreater(self.senders["0416:5408"].frames, sent, "keepalive/content frames continue while minimized")
        card.stop(coordinated=True)


if __name__ == "__main__":
    unittest.main()
