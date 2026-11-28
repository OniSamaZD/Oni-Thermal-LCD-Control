from __future__ import annotations

from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from PIL import ImageChops

from thermalright_lcd.sensor_theme import ResolvedSensor, SensorTheme, format_sensor_value, validate_theme
from thermalright_lcd.sensor_theme_editor import SAMPLE_HISTORY, SAMPLE_SENSOR_VALUES, SensorThemeDocument
from thermalright_lcd.sensor_theme_presets import BUILTIN_SENSOR_THEMES
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme_runtime import SensorThemeOutputRuntime
from thermalright_lcd.sensor_theme_store import SensorThemeStore


ROOT = Path(__file__).resolve().parents[1]
THEME_IDS = (
    "premium-meg-mechanical-deck-916",
    "premium-meg-mechanical-deck-686",
)


class MsiMechanicalDeckThemeTests(unittest.TestCase):
    def themes(self):
        by_id = {theme.id: theme for theme in BUILTIN_SENSOR_THEMES}
        return [by_id[theme_id] for theme_id in THEME_IDS]

    @staticmethod
    def _text(element, sensor, now):
        if element.type == "text":
            return element.text
        if element.type in {"sensor_value", "value_unit", "fps", "frametime"}:
            return format_sensor_value(element, sensor)
        if element.type == "sensor_label":
            return element.text or sensor.label or element.sensor_binding
        if element.type == "sensor_label_value":
            return f"{element.text or sensor.label or element.sensor_binding}  {format_sensor_value(element, sensor)}"
        if element.type == "clock":
            return now.strftime(element.time_format)
        if element.type == "date":
            return now.strftime(element.date_format)
        return ""

    @classmethod
    def _glyph_box(cls, renderer, element, values, now):
        sensor = renderer.resolver.resolve(element.sensor_binding, values) if element.sensor_binding else ResolvedSensor("", None)
        text = cls._text(element, sensor, now)
        if not text:
            return None
        font = renderer._font(element, None)
        draw = __import__("PIL.ImageDraw", fromlist=["Draw"]).Draw(
            __import__("PIL.Image", fromlist=["Image"]).new(
                "L", (max(1, round(element.width)), max(1, round(element.height)))
            )
        )
        available_width = max(1, element.width - 2 * element.padding)
        available_height = max(1, element.height - 2 * element.padding)
        while font.size > 9:
            measured = draw.textlength(text, font=font) + max(0, len(text) - 1) * element.letter_spacing
            bounds = draw.textbbox((0, 0), text or " ", font=font)
            if measured <= available_width and bounds[3] - bounds[1] <= available_height:
                break
            font = renderer._font(element, None, font.size - 1)
        measured = draw.textlength(text, font=font) + max(0, len(text) - 1) * element.letter_spacing
        bounds = draw.textbbox((0, 0), text or " ", font=font)
        height = bounds[3] - bounds[1]
        if measured > available_width + 0.01 or height > available_height + 0.01:
            raise AssertionError(f"{element.id} clips {text!r}: {measured:.1f}x{height} in {available_width}x{available_height}")
        x = element.x + (element.padding if element.alignment == "left" else
                         (element.width - measured) / 2 if element.alignment == "center" else
                         element.width - measured - element.padding)
        y = element.y + (element.padding if element.vertical_alignment == "top" else
                         (element.height - height) / 2 if element.vertical_alignment == "middle" else
                         element.height - height - element.padding)
        return (x, y, x + measured, y + height)

    def test_two_exact_native_editable_layouts_are_registered(self):
        expected = {
            "premium-meg-mechanical-deck-916": ((1920, 462), "0416:5408"),
            "premium-meg-mechanical-deck-686": ((1280, 480), "0416:5302"),
        }
        required = {
            "cpu.temperature", "cpu.usage", "cpu.clock", "gpu.temperature", "gpu.usage",
            "gpu.clock", "memory.usage", "gpu.memory_usage", "game.fps",
        }
        for theme in self.themes():
            size, preset = expected[theme.id]
            self.assertEqual((theme.canvas.width, theme.canvas.height), size)
            self.assertEqual(theme.canvas.preset, preset)
            self.assertEqual(theme.background_asset, "assets/background.webp")
            self.assertTrue(required.issubset({element.sensor_binding for element in theme.elements}))
            self.assertTrue(any(element.type == "clock" for element in theme.elements))
            self.assertTrue(any(element.type == "date" for element in theme.elements))
            self.assertNotIn("cpu.model", {element.sensor_binding for element in theme.elements})
            self.assertNotIn("gpu.model", {element.sensor_binding for element in theme.elements})
            self.assertEqual(theme.metadata["animation_modes"]["off"]["fps"], 1)
            self.assertEqual(theme.metadata["animation_modes"]["low"]["fps"], 5)
            self.assertTrue(all(element.background_color == "transparent" for element in theme.elements))

    def test_packaged_artwork_is_exact_native_and_contains_no_live_demo_layer(self):
        for theme in self.themes():
            root = ROOT / "assets" / "sensor-themes" / theme.id
            asset = root / "assets" / "background.webp"
            self.assertTrue(asset.is_file())
            with __import__("PIL.Image", fromlist=["Image"]).open(asset) as image:
                self.assertEqual(image.size, (theme.canvas.width, theme.canvas.height))
            validate_theme(theme, {"assets/background.webp"})

    def test_normal_artwork_has_no_cyan_debug_grid_and_text_regions_are_dark(self):
        text_types = {"text", "sensor_value", "clock", "date", "fps"}
        for theme in self.themes():
            asset = ROOT / "assets" / "sensor-themes" / theme.id / "assets" / "background.webp"
            with __import__("PIL.Image", fromlist=["Image"]).open(asset) as source:
                rgb = source.convert("RGB")
                cyan_pixels = sum(1 for red, green, blue in rgb.get_flattened_data()
                                  if blue > 100 and green > 100 and blue > red * 1.35 and green > red * 1.35)
                self.assertLess(cyan_pixels, rgb.width * rgb.height * 0.0001, theme.id)
                gray = rgb.convert("L")
                for element in theme.elements:
                    if element.type not in text_types:
                        continue
                    crop = gray.crop((round(element.x), round(element.y),
                                      round(element.x + element.width), round(element.y + element.height)))
                    histogram = crop.histogram(); total = sum(histogram); accumulated = 0; percentile_90 = 255
                    for level, count in enumerate(histogram):
                        accumulated += count
                        if accumulated >= total * 0.9:
                            percentile_90 = level
                            break
                    mean = sum(level * count for level, count in enumerate(histogram)) / total
                    self.assertLessEqual(mean, 50, f"{theme.id}:{element.id} mean={mean:.1f}")
                    self.assertLessEqual(percentile_90, 130,
                                         f"{theme.id}:{element.id} p90={percentile_90}")

    def test_live_cpu_gpu_graphs_share_the_mechanical_chamber_and_history_is_bounded(self):
        for theme in self.themes():
            graphs = [element for element in theme.elements if element.type in {"line_graph", "area_graph"}]
            self.assertEqual({element.sensor_binding for element in graphs}, {"cpu.usage", "gpu.usage"})
            self.assertEqual(len({(item.x, item.y, item.width, item.height) for item in graphs}), 1)
            self.assertTrue(all(item.history_duration == 60 for item in graphs))
            runtime = SensorThemeOutputRuntime(clock=lambda: 0)
            state = runtime.apply(theme.canvas.preset, theme, asset_root=ROOT / "assets" / "sensor-themes" / theme.id, fps=5)
            for index in range(12):
                image = runtime.render_due(
                    theme.canvas.preset,
                    {"cpu.usage": index % 100, "gpu.usage": (index * 3) % 100},
                    monotonic_now=index / 5,
                    wall_time=datetime(2026, 10, 10, 14, 30),
                )
                if image is not None:
                    image.close()
            self.assertEqual(state.history["cpu.usage"].maxlen, 302)
            self.assertEqual(state.history["gpu.usage"].maxlen, 302)
            self.assertLessEqual(len(state.history["cpu.usage"]), 12)
            self.assertLessEqual(len(state.history["gpu.usage"]), 12)
            self.assertEqual(state.error_count, 0)

    def test_off_and_low_modes_use_one_runtime_without_widget_schedulers(self):
        theme = self.themes()[0]
        runtime = SensorThemeOutputRuntime(clock=lambda: 0)
        off = runtime.apply(theme.canvas.preset, theme, fps=1)
        self.assertTrue(all(element.animation == "none" for element in off.theme.elements))
        low = runtime.apply(theme.canvas.preset, theme, fps=5)
        self.assertIs(runtime.state(theme.canvas.preset), low)
        self.assertEqual(low.fps, 5)
        self.assertEqual(set(low.history), {"cpu.usage", "gpu.usage"})

    def test_missing_values_render_differently_without_static_demo_values(self):
        renderer = SensorThemeRenderer()
        for theme in self.themes():
            root = ROOT / "assets" / "sensor-themes" / theme.id
            sample = renderer.render(theme, SAMPLE_SENSOR_VALUES, history=SAMPLE_HISTORY, asset_root=root,
                                     now=datetime(2026, 10, 10, 14, 30))
            missing = renderer.render(theme, {}, history={}, asset_root=root,
                                      now=datetime(2026, 10, 10, 14, 30))
            try:
                self.assertIsNotNone(ImageChops.difference(sample, missing).getbbox())
                self.assertTrue(all(element.unavailable_text == "--" for element in theme.elements
                                    if element.sensor_binding))
            finally:
                sample.close(); missing.close()

    def test_actual_worst_case_glyph_bounds_do_not_clip_or_collide(self):
        values = {
            "cpu.model": "AMD Ryzen Threadripper PRO 7995WX 96-Cores Processor",
            "gpu.model": "NVIDIA GeForce RTX 5090 Professional Graphics Adapter",
            "cpu.temperature": 999.9, "gpu.temperature": 999.9,
            "cpu.usage": 100.0, "gpu.usage": 100.0,
            "cpu.clock": 99999.0, "gpu.clock": 99999.0,
            "memory.usage": 100.0, "memory.total": 1024.0,
            "gpu.memory_usage": 100.0, "gpu.memory_total": 128.0,
            "game.fps": 9999.0,
        }
        now = datetime(2026, 12, 31, 23, 59)
        artwork_labels = {
            "premium-meg-mechanical-deck-916": ((70, 18, 220, 56), (1700, 18, 1850, 56), (700, 45, 1220, 115)),
            # The structurally redesigned 6.86 artwork deliberately contains
            # no baked labels; every heading remains editable live content.
            "premium-meg-mechanical-deck-686": (),
        }
        renderer = SensorThemeRenderer()
        text_types = {"text", "sensor_value", "sensor_label", "sensor_label_value", "value_unit", "clock", "date", "fps", "frametime"}
        for theme in self.themes():
            boxes = []
            for element in theme.elements:
                if element.type not in text_types:
                    continue
                box = self._glyph_box(renderer, element, values, now)
                self.assertIsNotNone(box, f"{theme.id}:{element.id}")
                self.assertGreaterEqual(box[0], element.x)
                self.assertGreaterEqual(box[1], element.y)
                self.assertLessEqual(box[2], element.x + element.width + 0.01)
                self.assertLessEqual(box[3], element.y + element.height + 0.01)
                for other_id, other in boxes:
                    intersects = box[0] < other[2] and box[2] > other[0] and box[1] < other[3] and box[3] > other[1]
                    self.assertFalse(intersects, f"{theme.id}: glyph collision {element.id} / {other_id}")
                for reserved in artwork_labels[theme.id]:
                    intersects = box[0] < reserved[2] and box[2] > reserved[0] and box[1] < reserved[3] and box[3] > reserved[1]
                    self.assertFalse(intersects, f"{theme.id}: {element.id} overlaps artwork label {reserved}")
                boxes.append((element.id, box))

    def test_missing_value_glyph_bounds_are_safe(self):
        renderer = SensorThemeRenderer()
        now = datetime(2026, 12, 31, 23, 59)
        for theme in self.themes():
            for element in theme.elements:
                if element.sensor_binding and element.type in {"sensor_value", "sensor_label", "sensor_label_value", "value_unit", "fps", "frametime"}:
                    box = self._glyph_box(renderer, element, {}, now)
                    self.assertIsNotNone(box, f"{theme.id}:{element.id}")
                    self.assertLessEqual(box[2], element.x + element.width + 0.01)
                    self.assertLessEqual(box[3], element.y + element.height + 0.01)

    def test_gallery_store_designer_and_round_trip_use_the_same_composition(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SensorThemeStore(user_directory=Path(folder))
            for theme_id in THEME_IDS:
                stored = store.get(theme_id)
                self.assertTrue((stored.root / stored.theme.background_asset).is_file())
                document = SensorThemeDocument(store)
                document.load(stored)
                self.assertEqual(document.theme.to_dict(), stored.theme.to_dict())
                duplicate = SensorTheme.from_dict(document.theme.to_dict())
                self.assertEqual(duplicate.to_dict(), stored.theme.to_dict())


if __name__ == "__main__":
    unittest.main()
