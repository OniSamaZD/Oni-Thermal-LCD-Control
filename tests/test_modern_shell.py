"""The modern shell is the layout for every colour theme; each theme recolours it. "Classic layout" keeps the old shell."""
import os
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QCoreApplication, QEvent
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
class ColourThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        from thermalright_lcd.celestial import kit
        kit.set_color_theme("ONI Celestial")

    def test_celestial_keeps_its_exact_design_colours(self):
        from thermalright_lcd.celestial import kit
        kit.set_color_theme("ONI Celestial")
        self.assertEqual(kit.ACCENT, "#8b5cf6"); self.assertEqual(kit.tint("#6d28d9"), "#6d28d9")

    def test_other_themes_turn_only_the_violet_design_colours(self):
        from thermalright_lcd.celestial import kit
        for name in ("ONI Blue", "Crimson", "Cyberpunk", "Neon Purple", "Emerald", "Monochrome"):
            kit.set_color_theme(name)
            self.assertNotEqual(kit.ACCENT, "#8b5cf6", name)
            for fixed in ("#22c55e", "#fbbf24", "#fb7185", "#ffffff", "#000000"):
                self.assertEqual(kit.tint(fixed), fixed, (name, fixed))
            self.assertEqual(kit.GOOD, "#22c55e"); self.assertEqual(kit.BAD, "#fb7185")

    def test_palette_constants_are_not_tinted_twice(self):
        from thermalright_lcd.celestial import kit
        kit.set_color_theme("ONI Blue")
        self.assertEqual(kit.tint(kit.ACCENT_2), kit.ACCENT_2)
        self.assertIn(kit.ACCENT_HI, kit.stylesheet()); self.assertNotIn("#c084fc", kit.stylesheet())

    def test_page_modules_see_the_active_palette(self):
        from thermalright_lcd.celestial import kit, pages, shell
        kit.set_color_theme("Crimson")
        self.assertEqual(pages.ACCENT_HI, kit.ACCENT_HI); self.assertEqual(shell.ACCENT_2, kit.ACCENT_2)

    def test_artwork_is_recoloured_at_its_own_size(self):
        from thermalright_lcd.celestial import kit
        original = kit.themed_pixmap(kit.asset_path("logo-mask.png"))
        kit.set_color_theme("Emerald"); turned = kit.themed_pixmap(kit.asset_path("logo-mask.png"))
        self.assertFalse(turned.isNull()); self.assertEqual(turned.size(), original.size())
        self.assertNotEqual(turned.toImage(), original.toImage())

    def test_studio2_follows_the_palette(self):
        from thermalright_lcd.celestial import kit
        from thermalright_lcd.studio2.editor import STYLE, themed_css
        kit.set_color_theme("ONI Celestial")
        self.assertNotIn("#0d0f1c", themed_css(STYLE)); self.assertIn("#0b0719", themed_css(STYLE))


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class ModernShellWindowTests(unittest.TestCase):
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
        self.window = MainWindow(); self.window.resize(1672, 941); self.window.show(); self.window._sync_celestial_shell(); self.pump()

    def tearDown(self):
        from thermalright_lcd.celestial import kit
        self.window.shutdown(); self.window.deleteLater(); self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        for item in reversed(self.patches): item.stop()
        self.folder.cleanup(); kit.set_color_theme("ONI Celestial")

    def pump(self, seconds=.05):
        end = time.monotonic() + seconds
        while time.monotonic() < end: self.app.processEvents(); time.sleep(.005)

    def test_default_theme_uses_the_modern_shell_in_its_own_colours(self):
        from thermalright_lcd.celestial import kit
        w = self.window
        self.assertEqual(w.settings.theme_name, "ONI Blue"); self.assertFalse(w.settings.classic_layout)
        self.assertTrue(w.celestial_controller.active); self.assertFalse(w.sidebar.isVisible())
        self.assertEqual(kit.THEME.name, "ONI Blue"); self.assertIn(kit.ACCENT_HI, w.celestial_shell.styleSheet())

    def test_theme_switch_recolours_without_leaving_the_shell(self):
        from thermalright_lcd.celestial import kit
        w = self.window; w.celestial_controller.navigate("settings"); self.pump(.2)
        w.set_theme("Crimson"); self.pump(.2)
        self.assertTrue(w.celestial_controller.active); self.assertEqual(kit.THEME.name, "Crimson")
        self.assertIn(kit.ACCENT_HI, w.celestial_shell.styleSheet()); self.assertEqual(w.celestial_controller.current, "settings")

    def test_classic_layout_option_restores_the_older_shell_and_back(self):
        w = self.window
        w.set_classic_layout(True, persist=True); self.pump(.2)
        self.assertFalse(w.celestial_controller.active); self.assertTrue(w.sidebar.isVisible())
        from thermalright_lcd.settings import SettingsStore
        self.assertTrue(SettingsStore(w.store.path).load().classic_layout)
        w.set_classic_layout(False); self.pump(.2)
        self.assertTrue(w.celestial_controller.active); self.assertFalse(w.sidebar.isVisible())


if __name__ == "__main__":
    unittest.main()
