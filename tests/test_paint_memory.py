"""Paint caches are released while the window cannot be seen and rebuilt on the next paint with identical pixels
(2026-11-11, RAM stage)."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget
    HAS_QT = True
except ImportError:
    HAS_QT = False


def same_pixels(a, b):
    a = a.convertToFormat(QImage.Format_ARGB32); b = b.convertToFormat(QImage.Format_ARGB32)
    return a.size() == b.size() and bytes(a.constBits()) == bytes(b.constBits())


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class PaintMemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def build(self):
        from thermalright_lcd.gui import AtmosphericShell
        from thermalright_lcd.celestial.kit import BannerArt, Sparkline
        window = QWidget(); window.resize(900, 600); layout = QVBoxLayout(window)
        shell = AtmosphericShell(); banner = BannerArt(120); spark = Sparkline(); [spark.add(v) for v in (10, 60, 30, 90)]
        for w in (shell, banner, spark): layout.addWidget(w)
        window.show(); self.app.processEvents(); return window, shell, banner, spark

    def test_release_drops_every_cache_and_the_next_paint_gives_the_same_pixels(self):
        from thermalright_lcd import paint_memory
        window, shell, banner, spark = self.build()
        before = [w.grab().toImage() for w in (shell, banner, spark)]
        self.assertIsNotNone(shell._atmosphere); self.assertIsNotNone(banner._cache); self.assertIsNotNone(spark._line)
        released = paint_memory.release(window)
        self.assertGreaterEqual(released, 3)
        self.assertIsNone(shell._atmosphere); self.assertIsNone(banner._cache); self.assertEqual(banner._renders, {}); self.assertIsNone(spark._line)
        after = [w.grab().toImage() for w in (shell, banner, spark)]
        for name, a, b in zip(("atmosphere", "banner", "sparkline"), before, after): self.assertTrue(same_pixels(a, b), f"{name}: identical after rebuild")
        self.assertIsNotNone(shell._atmosphere); self.assertIsNotNone(banner._cache)
        window.close()

    def test_hiding_the_window_releases_after_the_delay_and_showing_cancels(self):
        from thermalright_lcd import paint_memory
        old = paint_memory.DELAY_MS; paint_memory.DELAY_MS = 50
        try:
            window, shell, banner, spark = self.build(); watcher = paint_memory.install(window)
            def wait(ms): loop = QEventLoop(); QTimer.singleShot(ms, loop.quit); loop.exec()
            window.hide(); window.show(); self.app.processEvents(); wait(150)   # shown again before the delay: kept
            self.assertIsNotNone(shell._atmosphere)
            window.hide(); wait(200)
            self.assertIsNone(shell._atmosphere); self.assertGreater(watcher.released, 0)
            window.show(); self.app.processEvents(); shell.grab(); self.assertIsNotNone(shell._atmosphere)
            window.close()
        finally: paint_memory.DELAY_MS = old
