"""Paint caches (2026-11-10, GUI-thread optimization): cached layers must give the same pixels as direct painting."""
import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QPoint, QRect, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QRegion
    from PySide6.QtWidgets import QApplication, QWidget
    HAS_QT = True
except ImportError:
    HAS_QT = False


def max_channel_difference(a: QImage, b: QImage) -> int:
    a = a.convertToFormat(QImage.Format_ARGB32); b = b.convertToFormat(QImage.Format_ARGB32)
    assert a.size() == b.size(), (a.size(), b.size())
    pa = bytes(a.constBits()); pb = bytes(b.constBits())
    return max((abs(x - y) for x, y in zip(pa, pb)), default=0)


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class AtmosphericShellCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def direct(self, shell):
        from thermalright_lcd.gui import _active_theme_tokens
        image = QImage(shell.size(), QImage.Format_ARGB32_Premultiplied); image.fill(Qt.transparent)
        shell._render_atmosphere(QPainter(image), _active_theme_tokens()); return image

    def test_cached_atmosphere_matches_direct_painting_and_is_reused(self):
        from thermalright_lcd.gui import AtmosphericShell
        shell = AtmosphericShell(); shell.resize(640, 360)
        first = shell.grab().toImage(); self.assertLessEqual(max_channel_difference(first, self.direct(shell)), 1)
        cached = shell._atmosphere
        # a partial repaint (what scrolling a translucent page causes) copies only that rectangle from the same cache
        partial = shell.grab(QRect(100, 80, 200, 120)).toImage()
        self.assertIs(shell._atmosphere, cached, "no re-render for an unchanged size and theme")
        self.assertLessEqual(max_channel_difference(partial, first.copy(100, 80, 200, 120)), 1)

    def test_resize_and_theme_change_rebuild_the_cache(self):
        from thermalright_lcd.gui import AtmosphericShell
        shell = AtmosphericShell(); shell.resize(320, 200); shell.grab(); key = shell._atmosphere_key
        shell.resize(400, 240); shell.grab(); self.assertNotEqual(shell._atmosphere_key, key)
        key = shell._atmosphere_key; previous = self.app.property("oniThemeName")
        try:
            self.app.setProperty("oniThemeName", "ONI Celestial" if previous != "ONI Celestial" else "ONI Blue"); image = shell.grab().toImage()
            self.assertNotEqual(shell._atmosphere_key, key)
            self.assertLessEqual(max_channel_difference(image, self.direct(shell)), 1)
        finally: self.app.setProperty("oniThemeName", previous)


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class GlassOverlayCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def test_overlay_pixmap_matches_drawing_the_layers_directly(self):
        from thermalright_lcd.celestial.cinematic import GlassFrame
        frame = GlassFrame(SimpleNamespace(frames=[])); frame.resize(300, 180)
        rect = QRectF(.5, .5, 299, 179); radius = 16.0
        def backdrop():
            # in the app the decoration is composited over the frosted artwork: use an opaque, non-uniform backdrop
            image = QImage(300, 180, QImage.Format_ARGB32_Premultiplied); p = QPainter(image)
            g = QLinearGradient(0, 0, 300, 180); g.setColorAt(0, QColor(20, 10, 60)); g.setColorAt(.5, QColor(200, 120, 240)); g.setColorAt(1, QColor(5, 5, 5)); p.fillRect(image.rect(), g); p.end()
            return image
        def transparent():
            image = QImage(300, 180, QImage.Format_ARGB32_Premultiplied); image.fill(Qt.transparent); return image
        for glow in (0.0, 1.0):
            frame._glow = glow
            for make in (backdrop, transparent):
                direct = make(); cached = make()
                p = QPainter(direct); p.setRenderHint(QPainter.Antialiasing); frame._decorate(p, rect, radius); p.end()
                p = QPainter(cached); p.drawPixmap(0, 0, frame._overlay(rect, radius)); p.end()
                self.assertLessEqual(max_channel_difference(direct, cached), 2, f"glow {glow}, {'backdrop' if make is backdrop else 'transparent'}")
        pixmap = frame._overlay(rect, radius); self.assertIs(frame._overlay(rect, radius), pixmap, "reused while nothing changes")


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class KitWidgetCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def backdrop(self, w, h):
        image = QImage(w, h, QImage.Format_ARGB32_Premultiplied); p = QPainter(image)
        g = QLinearGradient(0, 0, w, h); g.setColorAt(0, QColor(30, 12, 70)); g.setColorAt(1, QColor(180, 110, 230)); p.fillRect(image.rect(), g); p.end(); return image

    def compare(self, widget):
        w, h = widget.width(), widget.height(); direct = self.backdrop(w, h); cached = self.backdrop(w, h)
        widget._render(QPainter(direct), w, h)
        widget.render(cached, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)   # paintEvent -> cache, no window background
        return max_channel_difference(direct, cached)

    def test_sparkline_cache_matches_and_follows_new_samples(self):
        from thermalright_lcd.celestial.kit import Sparkline
        spark = Sparkline(); spark.resize(240, 48)
        for v in (10, 40, 35, 80, 62, 5, 99): spark.add(v)
        self.assertLessEqual(self.compare(spark), 2); first = spark._line
        spark.render(self.backdrop(240, 48), QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren); self.assertIs(spark._line, first, "scrolling reuses the line")
        spark.add(50); self.assertLessEqual(self.compare(spark), 2); self.assertIsNot(spark._line, first, "a new sample redraws it")

    def test_icon_tile_cache_matches_for_both_states(self):
        from thermalright_lcd.celestial.kit import IconTile
        for name in ("home", "cpu", "gpu"):
            for active in (False, True):
                tile = IconTile(name, 42); tile.active = active
                self.assertLessEqual(self.compare(tile), 2, f"{name} active={active}")


if __name__ == "__main__":
    unittest.main()
