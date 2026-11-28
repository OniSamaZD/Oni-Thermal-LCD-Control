from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from thermalright_lcd.sensor_theme import SensorTheme, ThemeCanvas, ThemeElement
from thermalright_lcd.sensor_theme_editor import SensorThemeDocument
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme_store import SensorThemeStore, StoredTheme


def _element(element_id: str, x: int) -> ThemeElement:
    return ThemeElement(element_id, element_id, "text", x, 20, 100, 50, text=element_id)


class AdvancedDesignerDocumentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = SensorThemeStore(Path(self.temp.name) / "user", Path(self.temp.name) / "builtins")
        theme = SensorTheme("advanced", "Advanced", ThemeCanvas(640, 240), [_element("one", 20), _element("two", 160)])
        self.document = SensorThemeDocument(self.store)
        self.document.load(StoredTheme(theme, Path(self.temp.name), False))

    def tearDown(self): self.temp.cleanup()

    def test_group_transform_and_undo_are_atomic(self):
        group_id = self.document.group(["one", "two"])
        self.assertEqual(self.document.group_members("one"), ["one", "two"])
        self.assertTrue(self.document.transform_group(["one"], dx=10, dy=5, scale=2))
        self.assertEqual((self.document.element("one").x, self.document.element("two").x), (30, 310))
        self.assertTrue(self.document.undo())
        self.assertEqual((self.document.element("one").x, self.document.element("two").x), (20, 160))
        self.assertEqual(self.document.element("one").group_id, group_id)
        self.assertTrue(self.document.ungroup(["one", "two"]))

    def test_reusable_template_inserts_independent_group(self):
        template = self.document.create_template(["one", "two"], "Pair")
        created = self.document.insert_template(template, (300, 80))
        self.assertEqual(len(created), 2)
        members = self.document.group_members(created[0])
        self.assertEqual(set(members), set(created))
        self.assertEqual(self.document.element(created[0]).x, 300)
        self.assertTrue(self.document.undo())
        self.assertEqual(len(self.document.theme.elements), 2)

    def test_gradients_round_trip_and_render_without_timer_state(self):
        raw = self.document.theme.to_dict()
        raw["background_gradient"] = ["#030711", "#122A46", "#30124A"]
        raw["metadata"] = {"oni_engine": {"minimum_version": 2, "capabilities": ["gradients", "groups"]}}
        raw["elements"][0]["fill_gradient"] = ["#00D9FF80", "#7C4DFF80"]
        theme = SensorTheme.from_dict(raw)
        restored = SensorTheme.from_dict(theme.to_dict())
        self.assertEqual(restored.background_gradient, raw["background_gradient"])
        self.assertEqual(restored.elements[0].fill_gradient, raw["elements"][0]["fill_gradient"])
        renderer = SensorThemeRenderer()
        image = renderer.render(restored, {})
        try:self.assertEqual(image.size, (640, 240))
        finally:image.close()
        self.assertFalse(any("timer" in name.casefold() for name in vars(renderer)))


if __name__ == "__main__": unittest.main()
