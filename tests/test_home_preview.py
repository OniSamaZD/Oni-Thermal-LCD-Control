import os, sys, tempfile, unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from thermalright_lcd.gui import MainWindow
    from thermalright_lcd.device_connection import DisabledHardwareSender
    from thermalright_lcd.oni_pages import OniHomePage
    HAS_QT = True
except ImportError:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class HomePreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def _window(self, d):
        return patch.dict(os.environ, {"LOCALAPPDATA": d}), patch("thermalright_lcd.gui.build_gui_sender", side_effect=lambda _: DisabledHardwareSender())

    def test_update_preview_for_device_is_a_home_page_method(self):
        self.assertTrue(callable(getattr(OniHomePage, "update_preview_for_device", None)))

    def test_card_frames_update_home_without_slot_errors(self):
        errors = []
        old_hook = sys.excepthook; sys.excepthook = lambda t, v, tb: errors.append(v)
        try:
            with tempfile.TemporaryDirectory() as d:
                env, sender = self._window(d)
                with env, sender:
                    window = MainWindow(); window.resize(1600, 1000); window.show(); self.app.processEvents()
                    card = window.card_by_id[window.home_page.selected_device_id]
                    frame = QImage(720, 173, QImage.Format_RGB888); frame.fill(Qt.green)
                    card._show_image(frame); self.app.processEvents()
                    self.assertEqual(errors, [])
                    self.assertIs(window.home_page.preview_stack.currentWidget(), window.home_page.preview_surface)
                    pixmap = window.home_page.preview.pixmap()
                    self.assertFalse(pixmap.isNull())
                    self.assertEqual(QImage(pixmap.toImage()).pixelColor(pixmap.width() // 2, pixmap.height() // 2), Qt.green)
                    window.shutdown()
        finally:
            sys.excepthook = old_hook

    def test_home_uses_full_resolution_frame_not_the_small_card_widget(self):
        with tempfile.TemporaryDirectory() as d:
            env, sender = self._window(d)
            with env, sender:
                window = MainWindow(); window.resize(1600, 1000); window.show(); self.app.processEvents()
                card = window.card_by_id[window.home_page.selected_device_id]
                frame = QImage(720, 173, QImage.Format_RGB888); frame.fill(Qt.blue)
                card._show_image(frame); card.preview.setFixedSize(120, 29); self.app.processEvents()
                window.home_page._preview_key = 0; window.home_page.refresh(); self.app.processEvents()
                home = window.home_page.preview
                self.assertGreater(home.pixmap().width(), 400)
                self.assertLessEqual(home.width(), window.home_page.preview_stack.width())
                self.assertAlmostEqual(home.width() / home.height(), card.size_target[0] / card.size_target[1], delta=.03)
                window.shutdown()

    def test_degenerate_geometry_never_freezes_a_tiny_fixed_preview(self):
        with tempfile.TemporaryDirectory() as d:
            env, sender = self._window(d)
            with env, sender:
                window = MainWindow(); window.resize(1600, 1000); window.show(); self.app.processEvents()
                page = window.home_page; card = window.card_by_id[page.selected_device_id]
                frame = QImage(720, 173, QImage.Format_RGB888); frame.fill(Qt.red); card._show_image(frame); self.app.processEvents()
                before = page.preview.size()
                with patch.object(page.preview_stack, "contentsRect", return_value=page.preview_stack.rect().adjusted(0, 0, -page.preview_stack.width(), 0)):
                    page._preview_key = 0; page._refresh_preview()
                self.assertEqual(page.preview.size(), before)
                self.assertGreater(page.preview.width(), 50)
                window.shutdown()

    def test_recent_sensor_themes_show_rendered_thumbnails(self):
        with tempfile.TemporaryDirectory() as d:
            env, sender = self._window(d)
            with env, sender:
                window = MainWindow(); window.resize(1600, 1000); window.show(); self.app.processEvents()
                page = window.home_page; page._recent_signature = None; page._refresh_recent(); listing = page.recent_themes.listing
                self.assertGreater(listing.count(), 0)
                for row in range(listing.count()):
                    self.assertFalse(listing.item(row).icon().isNull(), listing.item(row).text())
                window.shutdown()


if __name__ == "__main__":
    unittest.main()
