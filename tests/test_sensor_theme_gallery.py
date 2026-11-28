from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from thermalright_lcd.sensor_theme import validate_theme
from thermalright_lcd.sensor_theme_editor import SAMPLE_HISTORY, SAMPLE_SENSOR_VALUES
from thermalright_lcd.sensor_theme_presets import BUILTIN_SENSOR_THEMES, BUILTIN_THEME_CATEGORIES
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme_store import SensorThemeStore
from thermalright_lcd.settings import AppSettings, SettingsStore
from thermalright_lcd.oni_pages import OniSensorThemesBrowser


class BuiltinSensorThemeGalleryTests(unittest.TestCase):
    def test_all_families_have_two_native_layouts(self):
        self.assertEqual(len(BUILTIN_THEME_CATEGORIES), 7)
        self.assertEqual(len(BUILTIN_SENSOR_THEMES), 38)
        families: dict[str, set[tuple[int, int]]] = {}
        for theme in BUILTIN_SENSOR_THEMES:
            validate_theme(theme, {theme.background_asset} if theme.background_asset else ())
            families.setdefault(str(theme.metadata["family"]), set()).add((theme.canvas.width, theme.canvas.height))
            self.assertEqual(theme.author, "ONI")
            self.assertTrue(theme.metadata["tags"])
            self.assertTrue(theme.metadata["compatible_devices"])
            for element in theme.elements:
                self.assertGreaterEqual(element.x, 0)
                self.assertGreaterEqual(element.y, 0)
                self.assertLessEqual(element.x + element.width, theme.canvas.width)
                self.assertLessEqual(element.y + element.height, theme.canvas.height)
        self.assertEqual(len(families), 19)
        self.assertTrue(all(sizes == {(1920, 462), (1280, 480)} for sizes in families.values()))

    def test_all_presets_render_at_exact_native_geometry(self):
        renderer = SensorThemeRenderer()
        for theme in BUILTIN_SENSOR_THEMES:
            image = renderer.render(theme, SAMPLE_SENSOR_VALUES, history=SAMPLE_HISTORY)
            try:
                self.assertEqual(image.size, (theme.canvas.width, theme.canvas.height), theme.id)
            finally:
                image.close()

    def test_default_store_exposes_generated_builtins_but_injected_store_isolated(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual(len(SensorThemeStore(user_directory=root / "user").list_builtin()), 58)
            self.assertEqual(SensorThemeStore(root / "user", root / "empty").list_builtin(), [])

    def test_gallery_preferences_round_trip_and_old_settings_remain_compatible(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            store = SettingsStore(path)
            settings = AppSettings(sensor_theme_favorites=["oni-cyberpunk-916"], recent_sensor_themes=["minimal-oled-686"])
            store.save(settings)
            loaded = store.load()
            self.assertEqual(loaded.sensor_theme_favorites, settings.sensor_theme_favorites)
            self.assertEqual(loaded.recent_sensor_themes, settings.recent_sensor_themes)
            path.write_text('{"theme_name":"ONI Blue"}', encoding="utf-8")
            legacy = store.load()
            self.assertEqual(legacy.sensor_theme_favorites, [])
            self.assertEqual(legacy.recent_sensor_themes, [])

    def test_qt_gallery_search_favorites_and_thumbnail_cache(self):
        app = QApplication.instance() or QApplication([])
        del app
        with tempfile.TemporaryDirectory() as folder:
            class SaveSink:
                def save(self, _settings): pass
            class Owner:
                cards = []
                settings = AppSettings()
                store = SaveSink()
            browser = OniSensorThemesBrowser(Owner(), SensorThemeStore(user_directory=Path(folder)))
            browser.refresh()
            self.assertEqual(browser.list.count(), 58)
            self.assertEqual(len(browser._thumbnail_cache), 58)
            with patch("thermalright_lcd.oni_pages.SensorThemeRenderer.render", side_effect=AssertionError("cache miss")):
                browser.refresh()
            browser.search.setText("minimal oled")
            self.assertEqual(browser.list.count(), 2)
            browser.list.setCurrentRow(0)
            browser.toggle_favorite()
            browser.origin.setCurrentText("Favorites")
            self.assertEqual(browser.list.count(), 1)
            browser.close()

    def test_gallery_reserves_space_for_cards_and_scales_preview_responsively(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            class SaveSink:
                def save(self, _settings): pass
            class Owner:
                cards = []
                settings = AppSettings()
                store = SaveSink()
            browser = OniSensorThemesBrowser(Owner(), SensorThemeStore(user_directory=Path(folder)))
            browser.resize(1500, 900); browser.show(); app.processEvents(); browser._update_preview_layout(); app.processEvents()
            tall_preview = browser.large_preview.height()
            self.assertGreaterEqual(browser.list.height(), 300)
            self.assertGreaterEqual(tall_preview, 150)
            self.assertLessEqual(tall_preview, 320)
            self.assertLessEqual(tall_preview, round(browser.contentsRect().height() * .35))
            pixmap = browser.large_preview.pixmap()
            stored = browser.selected()
            self.assertIsNotNone(pixmap)
            self.assertAlmostEqual(pixmap.width() / pixmap.height(), stored.theme.canvas.width / stored.theme.canvas.height, delta=.02)

            compact_item = next(browser.list.item(index) for index in range(browser.list.count()) if browser.list.item(index).data(Qt.UserRole).endswith("-686"))
            browser.list.setCurrentItem(compact_item); app.processEvents()
            compact = browser.selected(); compact_pixmap = browser.large_preview.pixmap()
            self.assertAlmostEqual(compact_pixmap.width() / compact_pixmap.height(), compact.theme.canvas.width / compact.theme.canvas.height, delta=.02)

            browser.resize(1180, 620); app.processEvents(); browser._update_preview_layout(); app.processEvents()
            self.assertLess(browser.large_preview.height(), tall_preview)
            self.assertGreaterEqual(browser.list.height(), browser.list.minimumHeight())
            self.assertLessEqual(browser.large_preview.geometry().bottom(), browser.details.geometry().top())
            browser.close()


if __name__ == "__main__":
    unittest.main()
