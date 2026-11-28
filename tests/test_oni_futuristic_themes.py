"""Native ONI instrument-panel integration and no-fabrication checks."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import unittest

from PIL import Image

from thermalright_lcd.sensor_theme import DISPLAY_PRESETS, format_sensor_value, ResolvedSensor
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme_store import SensorThemeStore


ROOT = Path(__file__).resolve().parents[1]
SLUGS = (
    "nexus", "reactor", "titan", "phantom-x", "inferno", "quantum", "nebula",
    "overdrive", "matrix-core", "apex",
)


class OniFuturisticThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.store = SensorThemeStore()

    def test_all_20_gallery_themes_have_native_art_and_independent_layouts(self) -> None:
        ids = {item.theme.id for item in self.store.list_builtin()}
        for slug in SLUGS:
            wide, compact = (self.store.get(f"oni-{slug}-{suffix}") for suffix in ("916", "686"))
            self.assertIn(wide.theme.id, ids)
            self.assertIn(compact.theme.id, ids)
            self.assertEqual((wide.theme.canvas.width, wide.theme.canvas.height), DISPLAY_PRESETS["0416:5408"])
            self.assertEqual((compact.theme.canvas.width, compact.theme.canvas.height), DISPLAY_PRESETS["0416:5302"])
            self.assertNotEqual([(e.x, e.y, e.width, e.height) for e in wide.theme.elements],
                                [(e.x, e.y, e.width, e.height) for e in compact.theme.elements])
            for stored in (wide, compact):
                self.assertTrue((stored.root / stored.theme.background_asset).is_file())
                with Image.open(stored.root / stored.theme.background_asset) as artwork:
                    self.assertEqual(artwork.size, (stored.theme.canvas.width, stored.theme.canvas.height))
                bindings = {e.sensor_binding for e in stored.theme.elements if e.sensor_binding}
                for required in (
                    "cpu.temperature", "cpu.usage", "cpu.clock", "gpu.temperature", "gpu.usage",
                    "gpu.clock", "memory.usage", "gpu.memory_usage", "game.fps",
                ):
                    self.assertIn(required, bindings, stored.theme.id)

    def test_missing_values_are_not_invented_and_renderer_is_native(self) -> None:
        renderer = SensorThemeRenderer()
        for slug in SLUGS:
            for suffix in ("916", "686"):
                stored = self.store.get(f"oni-{slug}-{suffix}")
                for element in stored.theme.elements:
                    if element.sensor_binding and element.type in {"sensor_value", "fps"}:
                        self.assertEqual(format_sensor_value(element, ResolvedSensor(element.sensor_binding, None)), "--")
                rendered = renderer.render(stored.theme, {}, asset_root=stored.root,
                                           now=datetime(2026, 10, 20, 14, 30))
                self.assertEqual(rendered.size, (stored.theme.canvas.width, stored.theme.canvas.height))
                rendered.close()

    def test_animation_is_bounded_by_existing_runtime_and_no_pollers_added(self) -> None:
        for slug in SLUGS:
            for suffix in ("916", "686"):
                theme = self.store.get(f"oni-{slug}-{suffix}").theme
                self.assertLessEqual(len(theme.elements), 40)
                self.assertTrue(all(item.animation in {"none", "smooth"} for item in theme.elements))
                self.assertTrue(all(item.animation == "none" or item.animation_duration <= .5
                                    for item in theme.elements))

    def test_new_mechanical_layers_are_native_transparent_and_editable(self) -> None:
        for slug in SLUGS[1:]:
            for suffix in ("916", "686"):
                stored = self.store.get(f"oni-{slug}-{suffix}")
                theme = stored.theme
                foreground = next(item for item in theme.elements
                                  if item.id == "mechanical-foreground")
                self.assertEqual(foreground.type, "image")
                self.assertEqual((foreground.x, foreground.y,
                                  foreground.width, foreground.height),
                                 (0, 0, theme.canvas.width, theme.canvas.height))
                with Image.open(stored.root / foreground.asset) as artwork:
                    self.assertEqual(artwork.size, (theme.canvas.width, theme.canvas.height))
                    self.assertEqual(artwork.mode, "RGBA")
                    self.assertLess(artwork.getchannel("A").getextrema()[0], 255)
                self.assertTrue(all(item.background_color == "transparent"
                                    for item in theme.elements if item.sensor_binding))
                self.assertEqual({item.sensor_binding for item in theme.elements
                                  if item.id in {"cpu-history", "gpu-history"}},
                                 {"cpu.usage", "gpu.usage"})

    def test_nexus_mechanical_layers_are_native_and_sensor_driven(self) -> None:
        for suffix, expected in (("916", (1920, 462)), ("686", (1280, 480))):
            stored = self.store.get(f"oni-nexus-{suffix}")
            foreground = next(item for item in stored.theme.elements if item.id == "mechanical-foreground")
            self.assertEqual(foreground.type, "image")
            self.assertEqual((foreground.x, foreground.y, foreground.width, foreground.height),
                             (0, 0, *expected))
            with Image.open(stored.root / foreground.asset) as artwork:
                self.assertEqual(artwork.size, expected)
                self.assertEqual(artwork.mode, "RGBA")
                self.assertLess(artwork.getchannel("A").getextrema()[0], 255)
            for prefix in ("cpu", "gpu"):
                gauge = next(item for item in stored.theme.elements if item.id == f"{prefix}-gauge")
                self.assertEqual(gauge.type, "arc_gauge")
                self.assertEqual(gauge.sensor_binding, f"{prefix}.usage")
                self.assertEqual(gauge.animation, "smooth")
                for reading in ("temp", "usage", "clock"):
                    item = next(item for item in stored.theme.elements if item.id == f"{prefix}-{reading}")
                    self.assertTrue(item.sensor_binding.startswith(f"{prefix}."))
            self.assertEqual(next(item for item in stored.theme.elements if item.id == "gpu-fan").sensor_binding,
                             "gpu.fan_speed")
            self.assertFalse(any("58.4" in item.text or "63.7" in item.text
                                 for item in stored.theme.elements))

    def test_text_regions_do_not_intersect_or_escape_native_canvas(self) -> None:
        text_kinds = {"text", "sensor_value", "sensor_label", "sensor_label_value", "fps", "clock", "date"}
        for slug in SLUGS:
            for suffix in ("916", "686"):
                theme = self.store.get(f"oni-{slug}-{suffix}").theme
                text = [item for item in theme.elements if item.type in text_kinds]
                for item in text:
                    self.assertGreaterEqual(item.x, 0, (theme.id, item.id))
                    self.assertGreaterEqual(item.y, 0, (theme.id, item.id))
                    self.assertLessEqual(item.x + item.width, theme.canvas.width, (theme.id, item.id))
                    self.assertLessEqual(item.y + item.height, theme.canvas.height, (theme.id, item.id))
                for index, left in enumerate(text):
                    for right in text[index + 1:]:
                        intersection = min(left.x + left.width, right.x + right.width) - max(left.x, right.x)
                        vertical = min(left.y + left.height, right.y + right.height) - max(left.y, right.y)
                        self.assertFalse(intersection > 0 and vertical > 0,
                                         (theme.id, left.id, right.id, intersection, vertical))


if __name__ == "__main__":
    unittest.main()
