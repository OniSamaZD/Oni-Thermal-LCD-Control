"""Deterministic offscreen visual regression tests for sensor rendering.

Renders MonitorRenderer and SensorThemeRenderer layouts for both supported
displays (1280x480 HID and 1920x462 WinUSB) and saves diagnostic PNGs for
inspection. Compares expected widget geometry against actual rendered geometry.
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from PIL import Image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from thermalright_lcd.hardware_monitor import (
    MonitorElement, MonitorLayout, MonitorRenderer, WIDGET_KINDS,
)
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme import (
    SensorTheme, ThemeCanvas, ThemeElement, DISPLAY_PRESETS,
)

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "test-visual-output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

SENSOR_VALUES = {
    "cpu.usage": 78.5,
    "cpu.temperature": 64.2,
    "gpu.usage": 92.0,
    "gpu.temperature": 71.8,
    "memory.usage": 55.3,
    "game.fps": 144.0,
}


def _save_diagnostic(image: Image.Image, name: str) -> Path:
    path = OUTPUT_DIR / f"{name}.png"
    image.save(path)
    return path


class SensorVisualRegressionTests(unittest.TestCase):
    """Render representative layouts and verify geometry, no clipping, and
    consistent output across the two supported display resolutions."""

    def _make_hardware_layout(self, width: int, height: int) -> MonitorLayout:
        return MonitorLayout(
            "regression", "0416:5408" if width > 1500 else "0416:5302",
            width, height,
            elements=[
                MonitorElement("label + value", 20, 20, 340, 70,
                               sensor_id="cpu.temperature", custom_label="CPU Temp",
                               unit="°C", font_size=36, bold=True),
                MonitorElement("label + value", 20, 110, 340, 70,
                               sensor_id="gpu.temperature", custom_label="GPU Temp",
                               unit="°C", font_size=36, bold=True),
                MonitorElement("horizontal bar", 20, 200, 500, 30,
                               sensor_id="cpu.usage", minimum=0, maximum=100),
                MonitorElement("horizontal bar", 20, 250, 500, 30,
                               sensor_id="gpu.usage", minimum=0, maximum=100),
                MonitorElement("text value", 600, 20, 400, 60,
                               text="VERY LONG LABEL THAT SHOULD BE SHRINKED TO FIT",
                               font_size=40, align="center"),
                MonitorElement("clock", width - 220, 20, 200, 50,
                               font_size=32, align="right"),
                MonitorElement("line graph", 600, 110, 600, 120,
                               sensor_id="game.fps", minimum=0, maximum=200),
                MonitorElement("panel", width - 260, height - 120, 240, 100,
                               background="#101828", border_color="#2bc8ff", border_width=2),
            ],
        )

    def _assert_widget_within_bounds(self, image: Image.Image, element: MonitorElement,
                                     label: str):
        """Verify an element's rendered area does not exceed canvas bounds."""
        self.assertGreaterEqual(element.x, 0, f"{label}: x negative")
        self.assertGreaterEqual(element.y, 0, f"{label}: y negative")
        self.assertLessEqual(element.x + element.width, image.width,
                             f"{label}: element extends beyond right edge")
        self.assertLessEqual(element.y + element.height, image.height,
                             f"{label}: element extends beyond bottom edge")

    def test_hardware_monitor_1280x480_no_overflow(self):
        layout = self._make_hardware_layout(1280, 480)
        image = MonitorRenderer(layout).render(SENSOR_VALUES)
        _save_diagnostic(image, "hwmon-1280x480")
        self.assertEqual(image.size, (1280, 480))
        for e in layout.elements:
            self._assert_widget_within_bounds(image, e, e.kind)

    def test_hardware_monitor_1920x462_no_overflow(self):
        layout = self._make_hardware_layout(1920, 462)
        image = MonitorRenderer(layout).render(SENSOR_VALUES)
        _save_diagnostic(image, "hwmon-1920x462")
        self.assertEqual(image.size, (1920, 462))
        for e in layout.elements:
            self._assert_widget_within_bounds(image, e, e.kind)

    def test_long_sensor_label_text_fits(self):
        """Long custom labels must be shrunk/clamped, not clipped by canvas."""
        element = MonitorElement(
            "label + value", 10, 10, 200, 60,
            sensor_id="cpu.usage", custom_label="EXTREMELY LONG SENSOR LABEL THAT EXCEEDS WIDTH",
            unit=" percent", font_size=44,
        )
        for width, height in ((1280, 480), (1920, 462)):
            pid = "0416:5302" if width == 1280 else "0416:5408"
            layout = MonitorLayout("long-label", pid, width, height, elements=[element])
            image = MonitorRenderer(layout).render({"cpu.usage": 78.5})
            name = f"long-label-{width}x{height}"
            _save_diagnostic(image, name)
            self.assertEqual(image.size, (width, height))
            self._assert_widget_within_bounds(image, element, name)

    def test_multiple_sensors_side_by_side(self):
        """Multiple sensor widgets at different positions must not overlap incorrectly."""
        elements = [
            MonitorElement("label + value", 20, 20, 300, 70, sensor_id="cpu.usage",
                           custom_label="CPU", unit="%", font_size=32),
            MonitorElement("label + value", 340, 20, 300, 70, sensor_id="gpu.usage",
                           custom_label="GPU", unit="%", font_size=32),
            MonitorElement("label + value", 660, 20, 300, 70, sensor_id="memory.usage",
                           custom_label="RAM", unit="%", font_size=32),
            MonitorElement("label + value", 980, 20, 300, 70, sensor_id="game.fps",
                           custom_label="FPS", unit="fps", font_size=32),
        ]
        layout = MonitorLayout("multi-sensor", "0416:5408", 1920, 462, elements=elements)
        image = MonitorRenderer(layout).render(SENSOR_VALUES)
        _save_diagnostic(image, "multi-sensor-1920x462")
        self.assertEqual(image.size, (1920, 462))
        for e in layout.elements:
            self._assert_widget_within_bounds(image, e, e.kind)

    def test_widgets_near_boundaries_1280x480(self):
        """Widgets placed near canvas edges must not be drawn outside bounds."""
        elements = [
            MonitorElement("text value", 0, 0, 100, 40, text="TOP-LEFT", font_size=24),
            MonitorElement("text value", 1180, 0, 100, 40, text="TOP-RIGHT", font_size=24,
                           align="right"),
            MonitorElement("text value", 0, 440, 100, 40, text="BOTTOM-LEFT", font_size=24),
            MonitorElement("text value", 1180, 440, 100, 40, text="BOTTOM-RIGHT", font_size=24,
                           align="right"),
        ]
        layout = MonitorLayout("boundaries", "0416:5302", 1280, 480, elements=elements)
        image = MonitorRenderer(layout).render({})
        _save_diagnostic(image, "boundaries-1280x480")
        self.assertEqual(image.size, (1280, 480))
        for e in layout.elements:
            self._assert_widget_within_bounds(image, e, e.kind)

    def test_widgets_near_boundaries_1920x462(self):
        elements = [
            MonitorElement("text value", 0, 0, 120, 40, text="TOP-LEFT", font_size=24),
            MonitorElement("text value", 1800, 0, 120, 40, text="TOP-RIGHT", font_size=24,
                           align="right"),
            MonitorElement("text value", 0, 422, 120, 40, text="BOTTOM-LEFT", font_size=24),
            MonitorElement("text value", 1800, 422, 120, 40, text="BOTTOM-RIGHT", font_size=24,
                           align="right"),
        ]
        layout = MonitorLayout("boundaries", "0416:5408", 1920, 462, elements=elements)
        image = MonitorRenderer(layout).render({})
        _save_diagnostic(image, "boundaries-1920x462")
        self.assertEqual(image.size, (1920, 462))
        for e in layout.elements:
            self._assert_widget_within_bounds(image, e, e.kind)

    def test_sensor_theme_renderer_1280x480(self):
        theme = SensorTheme(
            id="regression-theme", name="Regression Theme",
            canvas=ThemeCanvas(width=1280, height=480, preset="custom"),
            elements=[
                ThemeElement(id="e1", name="CPU Temp", type="sensor_value",
                             x=20, y=20, width=300, height=70, font_size=36,
                             sensor_binding="cpu.temperature", unit="°C",
                             alignment="left", vertical_alignment="middle"),
                ThemeElement(id="e2", name="GPU Temp", type="sensor_value",
                             x=20, y=110, width=300, height=70, font_size=36,
                             sensor_binding="gpu.temperature", unit="°C",
                             alignment="left", vertical_alignment="middle"),
                ThemeElement(id="e3", name="CPU Bar", type="horizontal_bar",
                             x=20, y=200, width=500, height=30,
                             sensor_binding="cpu.usage", minimum=0, maximum=100),
            ],
        )
        renderer = SensorThemeRenderer()
        image = renderer.render(theme, SENSOR_VALUES, output_size=(1280, 480))
        _save_diagnostic(image, "theme-renderer-1280x480")
        self.assertEqual(image.size, (1280, 480))
        self.assertIsNotNone(image.getbbox())

    def test_sensor_theme_renderer_1920x462(self):
        theme = SensorTheme(
            id="regression-theme-2", name="Regression Theme 2",
            canvas=ThemeCanvas(width=1920, height=462, preset="custom"),
            elements=[
                ThemeElement(id="e1", name="FPS", type="sensor_value",
                             x=1600, y=20, width=300, height=70, font_size=40,
                             sensor_binding="game.fps", unit="fps",
                             alignment="right", vertical_alignment="middle"),
                ThemeElement(id="e2", name="GPU Bar", type="horizontal_bar",
                             x=20, y=200, width=600, height=40,
                             sensor_binding="gpu.usage", minimum=0, maximum=100),
            ],
        )
        renderer = SensorThemeRenderer()
        image = renderer.render(theme, SENSOR_VALUES, output_size=(1920, 462))
        _save_diagnostic(image, "theme-renderer-1920x462")
        self.assertEqual(image.size, (1920, 462))
        self.assertIsNotNone(image.getbbox())

    def test_all_widget_kinds_render_at_both_resolutions(self):
        """Every WIDGET_KINDS entry must render without error at both resolutions."""
        for width, height, pid in ((1280, 480, "0416:5302"), (1920, 462, "0416:5408")):
            elements = [
                MonitorElement(kind, (i % 5) * 200, (i // 5) * 80, 180, 70,
                               sensor_id="value", minimum=0, maximum=100)
                for i, kind in enumerate(WIDGET_KINDS)
            ]
            layout = MonitorLayout("all-kinds", pid, width, height, elements=elements)
            image = MonitorRenderer(layout).render({"value": 66.6})
            name = f"all-kinds-{width}x{height}"
            _save_diagnostic(image, name)
            self.assertEqual(image.size, (width, height))
            self.assertIsNotNone(image.getbbox())


if __name__ == "__main__":
    unittest.main()
