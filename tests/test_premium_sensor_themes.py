from __future__ import annotations

from datetime import datetime
from pathlib import Path
import tempfile
import unittest
import zipfile

from PIL import Image, ImageChops, ImageStat

from thermalright_lcd.sensor_theme import SensorTheme, validate_theme
from thermalright_lcd.sensor_theme_editor import SAMPLE_HISTORY, SAMPLE_SENSOR_VALUES, SensorThemeDocument
from thermalright_lcd.sensor_theme_presets import BUILTIN_SENSOR_THEMES
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme_store import SensorThemeStore


ROOT = Path(__file__).resolve().parents[1]
PREMIUM = tuple(theme for theme in BUILTIN_SENSOR_THEMES if theme.id.startswith("premium-"))


class PremiumSensorThemeTests(unittest.TestCase):
    @staticmethod
    def _uniform_dark_edge_rows(image: Image.Image) -> tuple[int, int]:
        rgb = image.convert("RGB")

        def is_blank(y: int) -> bool:
            stats = ImageStat.Stat(rgb.crop((0, y, rgb.width, y + 1)))
            return sum(stats.mean) / 3 <= 5 and max(stats.stddev) <= 5

        top = next((y for y in range(rgb.height) if not is_blank(y)), rgb.height)
        bottom = next((offset for offset, y in enumerate(range(rgb.height - 1, -1, -1))
                       if not is_blank(y)), rgb.height)
        return top, bottom

    def test_premium_families_have_separate_native_layouts(self):
        self.assertEqual(len(PREMIUM), 22)
        families: dict[str, set[tuple[int, int]]] = {}
        for theme in PREMIUM:
            families.setdefault(str(theme.metadata["family"]), set()).add((theme.canvas.width, theme.canvas.height))
            self.assertEqual(theme.background_asset, "assets/background.webp")
            self.assertEqual(theme.canvas.preset, "0416:5408" if theme.id.endswith("916") else "0416:5302")
            self.assertGreaterEqual(len(theme.elements), 12)
            bindings = {element.sensor_binding for element in theme.elements}
            if "mechanical-deck" not in theme.id:
                self.assertIn("cpu.model", bindings)
                self.assertIn("gpu.model", bindings)
            else:
                self.assertNotIn("cpu.model", bindings)
                self.assertNotIn("gpu.model", bindings)
            self.assertIn("memory.total", bindings)
            self.assertIn("gpu.memory_total", bindings)
        self.assertEqual(len(families), 11)
        self.assertTrue(all(sizes == {(1920, 462), (1280, 480)} for sizes in families.values()))

    def test_assets_validate_and_render_at_native_resolution(self):
        renderer = SensorThemeRenderer()
        for theme in PREMIUM:
            root = ROOT / "assets" / "sensor-themes" / theme.id
            validate_theme(theme, {"assets/background.webp"})
            image = renderer.render(theme, SAMPLE_SENSOR_VALUES, history=SAMPLE_HISTORY,
                                    asset_root=root, now=datetime(2026, 10, 9, 14, 30))
            self.assertEqual(image.size, (theme.canvas.width, theme.canvas.height), theme.id)
            self.assertIsNotNone(image.getbbox(), theme.id)
            image.close()

    def test_background_assets_do_not_contain_baked_uniform_letterbox_bands(self):
        for theme in PREMIUM:
            path = ROOT / "assets" / "sensor-themes" / theme.id / theme.background_asset
            with Image.open(path) as image:
                self.assertEqual(image.size, (theme.canvas.width, theme.canvas.height), theme.id)
                top, bottom = self._uniform_dark_edge_rows(image)
            allowed = max(12, round(theme.canvas.height * 0.04))
            self.assertLessEqual(top, allowed, f"{theme.id}: {top}px uniform top band")
            self.assertLessEqual(bottom, allowed, f"{theme.id}: {bottom}px uniform bottom band")

    def test_meg_native_blueprints_keep_live_layers_integrated_and_transparent(self):
        expected_gauges = {
            "premium-meg-gold-dragon-916": {
                "cpu-gauge": (292, 103, 256, 256), "gpu-gauge": (1012, 103, 256, 256),
            },
            "premium-meg-gold-dragon-686": {
                "cpu-gauge": (292, 142, 216, 216), "gpu-gauge": (692, 142, 216, 216),
            },
        }
        required_bindings = {
            "cpu.model", "cpu.temperature", "cpu.usage", "cpu.clock",
            "gpu.model", "gpu.temperature", "gpu.usage", "gpu.clock",
            "memory.usage", "gpu.memory_usage", "game.fps",
        }
        for theme_id, gauges in expected_gauges.items():
            theme = next(item for item in PREMIUM if item.id == theme_id)
            elements = {item.id: item for item in theme.elements}
            self.assertTrue(required_bindings.issubset({item.sensor_binding for item in theme.elements}))
            for element in theme.elements:
                self.assertEqual(element.background_color, "transparent", f"{theme_id}:{element.id}")
            for gauge_id, geometry in gauges.items():
                gauge = elements[gauge_id]
                self.assertEqual((gauge.x, gauge.y, gauge.width, gauge.height), geometry)
                self.assertEqual(gauge.track_color, "#00000000")
                readout = elements[gauge_id.replace("gauge", "usage-readout")]
                self.assertEqual(
                    (readout.x + readout.width / 2, readout.y + readout.height / 2),
                    (gauge.x + gauge.width / 2, gauge.y + gauge.height / 2),
                )
            if theme_id.endswith("686"):
                self.assertLessEqual(elements["cpu-graph"].x + elements["cpu-graph"].width,
                                     elements["gpu-gauge"].x)

    def test_missing_values_use_fallback_and_do_not_match_sample_render(self):
        renderer = SensorThemeRenderer()
        for theme in PREMIUM:
            root = ROOT / "assets" / "sensor-themes" / theme.id
            sample = renderer.render(theme, SAMPLE_SENSOR_VALUES, history=SAMPLE_HISTORY, asset_root=root,
                                     now=datetime(2026, 10, 9, 14, 30))
            missing = renderer.render(theme, {}, history={}, asset_root=root,
                                      now=datetime(2026, 10, 9, 14, 30))
            self.assertIsNotNone(ImageChops.difference(sample, missing).getbbox(), theme.id)
            self.assertTrue(all(element.unavailable_text == "--" for element in theme.elements if element.sensor_binding))
            sample.close(); missing.close()

    def test_long_hardware_names_render_at_native_resolution(self):
        values = dict(SAMPLE_SENSOR_VALUES)
        values.update({
            "cpu.model": "AMD Ryzen Threadripper PRO 7995WX 96-Cores Processor",
            "gpu.model": "NVIDIA GeForce RTX Professional Extremely Long Adapter Name",
        })
        renderer = SensorThemeRenderer()
        for theme in PREMIUM:
            root = ROOT / "assets" / "sensor-themes" / theme.id
            image = renderer.render(theme, values, history=SAMPLE_HISTORY, asset_root=root)
            self.assertEqual(image.size, (theme.canvas.width, theme.canvas.height), theme.id)
            image.close()

    def test_round_trip_preserves_editable_bindings_colors_and_positions(self):
        for theme in PREMIUM:
            loaded = SensorTheme.from_dict(theme.to_dict())
            self.assertEqual(loaded.to_dict(), theme.to_dict())
            self.assertTrue(any(element.sensor_binding == "cpu.temperature" for element in loaded.elements))
            self.assertTrue(any(element.sensor_binding == "gpu.temperature" for element in loaded.elements))
            self.assertTrue(any(element.type in {"ring_gauge", "line_graph", "area_graph", "horizontal_bar"}
                                for element in loaded.elements))
            for element in loaded.elements:
                self.assertGreaterEqual(element.x, 0)
                self.assertGreaterEqual(element.y, 0)
                self.assertLessEqual(element.x + element.width, loaded.canvas.width)
                self.assertLessEqual(element.y + element.height, loaded.canvas.height)

    def test_factory_families_are_visually_and_structurally_distinct(self):
        factory = tuple(theme for theme in PREMIUM if theme.metadata.get("tags", [None])[1:2] == ["factory"])
        self.assertEqual(len(factory), 10)
        signatures: dict[str, tuple[tuple[str, int, int, int, int], ...]] = {}
        for theme in factory:
            family = str(theme.metadata["family"])
            signatures.setdefault(family, tuple(
                (element.type, element.x, element.y, element.width, element.height)
                for element in theme.elements
            ))
            bindings = {element.sensor_binding for element in theme.elements}
            required_bindings = {
                "cpu.temperature", "cpu.usage", "cpu.clock",
                "gpu.temperature", "gpu.clock",
                "memory.usage", "memory.total", "gpu.memory_usage",
                "gpu.memory_total", "game.fps",
            }
            required_bindings.update({"cpu.model", "gpu.model", "gpu.usage"})
            self.assertTrue(required_bindings.issubset(bindings), theme.id)
            text_types = {"text", "sensor_value", "sensor_label_value", "fps", "clock", "date"}
            text_elements = [element for element in theme.elements if element.type in text_types]
            for index, element in enumerate(text_elements):
                for other in text_elements[index + 1:]:
                    intersects = (
                        max(element.x, other.x) < min(element.x + element.width, other.x + other.width)
                        and max(element.y, other.y) < min(element.y + element.height, other.y + other.height)
                    )
                    self.assertFalse(intersects, f"{theme.id}: {element.id} overlaps {other.id}")
        self.assertEqual(len(signatures), 5)
        self.assertEqual(len(set(signatures.values())), 5)

    def test_reconstructed_factory_instruments_respect_reserved_geometry(self):
        by_id = {theme.id: theme for theme in PREMIUM}

        for suffix in ("916", "686"):
            forge = {item.id: item for item in by_id[f"premium-forge-industrial-{suffix}"].elements}
            usage_bar = forge["cpu-usage"]
            usage_label = forge["cpu-usage-label"]
            usage_value = forge["cpu-usage-value"]
            self.assertLessEqual(usage_bar.y + usage_bar.height, usage_label.y)
            self.assertLessEqual(usage_label.x + usage_label.width, usage_value.x)

            silk = {item.id: item for item in by_id[f"premium-silk-elegance-{suffix}"].elements}
            graph = silk["history-cpu"]
            title = silk["history-title"]
            self.assertLessEqual(title.y + title.height, graph.y)
            self.assertLessEqual(silk["cpu-usage"].x + silk["cpu-usage"].width, graph.x)
            self.assertLessEqual(graph.x + graph.width, silk["gpu-usage"].x)

            chronos = {item.id: item for item in by_id[f"premium-chronos-instruments-{suffix}"].elements}
            self.assertFalse(any(item.type in {"ring_gauge", "arc_gauge"} for item in chronos.values()))
            self.assertEqual(chronos["cpu-bar"].sensor_binding, "cpu.usage")
            self.assertEqual(chronos["gpu-bar"].sensor_binding, "gpu.usage")
            self.assertEqual(chronos["cpu-bar"].type, "horizontal_bar")
            self.assertEqual(chronos["gpu-bar"].type, "horizontal_bar")
            self.assertLess(chronos["cpu-temp"].y + chronos["cpu-temp"].height,
                            chronos["gpu-heading"].y)
            self.assertLess(chronos["gpu-temp"].y + chronos["gpu-temp"].height,
                            chronos["ram"].y)
            self.assertLess(chronos["cpu-heading"].x, chronos["cpu-bar"].x)
            self.assertLess(chronos["gpu-heading"].x, chronos["gpu-bar"].x)

    def test_store_resolves_assets_and_duplicate_copies_them(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SensorThemeStore(user_directory=Path(folder))
            stored = store.get("premium-rog-red-cyber-916")
            self.assertTrue((stored.root / stored.theme.background_asset).is_file())
            duplicate = store.duplicate(stored.theme.id, "My ROG Copy")
            copied = store.get(duplicate.id)
            self.assertFalse(copied.built_in)
            self.assertTrue((copied.root / copied.theme.background_asset).is_file())

    def test_designer_opens_edits_and_saves_a_builtin_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SensorThemeStore(user_directory=Path(folder))
            document = SensorThemeDocument(store)
            document.load(store.get("premium-meg-gold-dragon-686"))
            gauge = next(item for item in document.theme.elements if item.type == "ring_gauge")
            self.assertTrue(document.set_property(gauge.id, "sensor_binding", "gpu.temperature"))
            self.assertTrue(document.set_property(gauge.id, "value_color", "#12ABEF"))
            self.assertTrue(document.set_property(gauge.id, "x", gauge.x + 4))
            saved = document.save_as("Editable Premium Copy")
            self.assertTrue(saved.is_file())
            self.assertTrue((saved.parent / "assets" / "background.webp").is_file())
            reopened = store.get(document.theme.id)
            changed = next(item for item in reopened.theme.elements if item.id == gauge.id)
            self.assertEqual((changed.sensor_binding, changed.value_color, changed.x),
                             ("gpu.temperature", "#12ABEF", gauge.x + 4))

    def test_export_package_contains_the_referenced_background(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SensorThemeStore(user_directory=Path(folder) / "user")
            package = store.export_package("premium-aorus-holographic-916", Path(folder) / "premium.oni-theme")
            with zipfile.ZipFile(package) as archive:
                self.assertIn("assets/background.webp", archive.namelist())


if __name__ == "__main__":
    unittest.main()
