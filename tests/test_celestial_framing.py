"""One-click media and direct framing in ONI Celestial: a pick is shown at once, the preview moves and zooms it."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent, QWheelEvent
    from PySide6.QtWidgets import QApplication
    HAS_QT = True
except ImportError:
    HAS_QT = False


class NullSender:
    enabled = True
    def __init__(self): self.frames = 0
    def __call__(self, frame): self.frames += 1; return frame.total_bytes
    def close(self): pass


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class CelestialFramingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(); self.senders = {}
        self.patches = [patch.dict(os.environ, {"LOCALAPPDATA": self.folder.name}),
                        patch("thermalright_lcd.gui.build_gui_sender", side_effect=lambda device: self.senders.setdefault(device, NullSender())),
                        patch("PySide6.QtWidgets.QMessageBox.critical", side_effect=lambda *a, **k: self.fail(f"message box: {a[1:3]}")),
                        patch("PySide6.QtWidgets.QMessageBox.warning", side_effect=lambda *a, **k: self.fail(f"message box: {a[1:3]}"))]
        for item in self.patches: item.start()
        from thermalright_lcd.gui import MainWindow
        self.window = MainWindow(); self.window.resize(1672, 941); self.window.show(); self.app.processEvents()
        self.window.set_theme("ONI Celestial"); self.pump(.2)
        from PIL import Image
        self.photo = Path(self.folder.name) / "photo.png"; Image.new("RGB", (800, 400), "red").save(self.photo)

    def tearDown(self):
        self.window.shutdown(); self.window.deleteLater(); self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        for item in reversed(self.patches): item.stop()
        self.folder.cleanup()

    def pump(self, seconds=.05):
        end = time.monotonic() + seconds
        while time.monotonic() < end: self.app.processEvents(); time.sleep(.01)

    def test_recent_media_click_shows_it_on_the_selected_display(self):
        w = self.window; controller = w.celestial_controller; w.settings.media_library = [str(self.photo)]
        controller.navigate("home"); self.pump(.3); home = controller.pages["home"]; home._select("0416:5408"); self.pump(.2)
        home._recent_signature = None; home._refresh_recent(); item = home.media_list.item(0)
        home._show_recent(item); self.pump(.4)
        card = w.card_by_id["0416:5408"]; self.assertEqual(card.path, self.photo); self.assertTrue(card.playing and card.hardware_started)
        self.assertGreater(self.senders["0416:5408"].frames, 0)

    def test_media_library_click_shows_without_a_second_button(self):
        w = self.window; controller = w.celestial_controller; w.settings.media_library = [str(self.photo)]
        controller.navigate("media"); self.pump(.3); page = controller.pages["media"]; page.refresh(force=True)
        page.target.setCurrentIndex(page.target.findData("0416:5302")); item = page.listing.item(0)
        page.listing.itemClicked.emit(item); self.pump(.3)
        self.assertEqual(w.card_by_id["0416:5302"].path, self.photo); self.assertTrue(w.card_by_id["0416:5302"].playing)

    def test_preview_drag_moves_and_wheel_zooms_at_any_zoom(self):
        w = self.window; controller = w.celestial_controller; card = w.card_by_id["0416:5408"]; card.show_media(self.photo)
        controller.navigate("displays"); self.pump(.4); panel = controller.pages["displays"].panels["0416:5408"]; stage = panel.preview
        self.assertEqual(card.zoom_box.value(), 1.0)
        start = QPointF(100, 40); end = QPointF(160, 40)
        stage.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, start, start, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        stage.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, end, end, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        stage.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, end, end, Qt.LeftButton, Qt.NoButton, Qt.NoModifier)); self.pump(.2)
        self.assertGreater(card.pan_x_box.value(), 0)   # moves right with the mouse, without zooming first
        wheel = QWheelEvent(QPointF(50, 30), QPointF(50, 30), QPoint(0, 0), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        stage.wheelEvent(wheel); self.pump(.2); self.assertLess(card.zoom_box.value(), 1.0)   # zoom out below 100%
        panel.framing.zoom.setValue(250); self.pump(.2); self.assertAlmostEqual(card.zoom_box.value(), 2.5)
        stage.mouseDoubleClickEvent(QMouseEvent(QEvent.MouseButtonDblClick, start, start, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)); self.pump(.2)
        self.assertEqual((card.pan_x_box.value(), card.pan_y_box.value(), card.zoom_box.value()), (0, 0, 1.0))

    def test_framing_buttons_rotate_and_fit_includes_stretch(self):
        w = self.window; controller = w.celestial_controller; card = w.card_by_id["0416:5302"]; card.show_media(self.photo)
        controller.navigate("displays"); self.pump(.4); panel = controller.pages["displays"].panels["0416:5302"]
        self.assertIn("Stretch", panel.fits.buttons); panel.fits.buttons["Stretch"].click(); self.pump(.1); self.assertEqual(card.mode.currentText(), "Stretch")
        card.rotate_media(1); self.assertEqual(card.rotation.currentIndex(), 1)
        panel.framing._nudge(10, 0); self.pump(.1); self.assertEqual(card.pan_x_box.value(), 10)


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class TileReadingTests(unittest.TestCase):
    def test_a_megabyte_reading_is_never_shown_as_percent(self):
        from types import SimpleNamespace as R
        from thermalright_lcd.celestial.pages import _tile_reading
        ram = _tile_reading("memory.usage", R(value=23073.0, unit="MB", available=True), "%")
        self.assertIsNotNone(ram); self.assertLessEqual(ram, 100.0)   # Windows' own RAM percentage instead
        self.assertIsNone(_tile_reading("gpu.usage", R(value=512.0, unit="MB", available=True), "%"))
        self.assertEqual(_tile_reading("cpu.temperature", R(value=51.0, unit="°C", available=True), "°C"), 51.0)
        self.assertEqual(_tile_reading("memory.usage", R(value=41.0, unit="%", available=True), "%"), 41.0)


if __name__ == "__main__":
    unittest.main()
