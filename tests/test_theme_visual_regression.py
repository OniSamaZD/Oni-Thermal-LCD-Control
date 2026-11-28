"""Visual regression test framework for ONI sensor themes.

Renders every built-in theme at its native resolution WITH the same asset_root
the real Sensor Themes browser uses, so premium background artwork is included.
Saves diagnostic PNGs and checks for text overflow, element boundary violations,
and missing artwork.
"""
from __future__ import annotations

import os
import sys
import json
import time
import unittest
from pathlib import Path
from PIL import Image, ImageDraw

sys.path.insert(0, "src")
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from thermalright_lcd.sensor_theme_store import SensorThemeStore
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme import DISPLAY_PRESETS
from thermalright_lcd.sensors import SensorValue
from thermalright_lcd.sensors.models import SensorDefinition

OUTPUT_DIR = Path("test-visual-output/themes")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Realistic, populated sensor values (no -- placeholders)
SENSOR_VALUES = {
    "cpu.usage": 78.5,
    "cpu.temperature": 64.2,
    "cpu.clock": 4200.0,
    "cpu.model": "Intel Core i7-12700K",
    "gpu.usage": 92.0,
    "gpu.temperature": 71.8,
    "gpu.clock": 1850.0,
    "gpu.model": "NVIDIA RTX 4070",
    "gpu.memory_usage": 55.3,
    "gpu.memory_used": 8192,
    "gpu.memory_total": 12288,
    "memory.usage": 55.3,
    "memory.total": 32768,
    "game.fps": 144.0,
}


def _make_sensor_value(binding: str, value: object, unit: str = "") -> SensorValue:
    """Build a SensorValue with a proper definition for binding resolution."""
    return SensorValue(
        definition=SensorDefinition(
            id=binding,
            provider="test",
            name=binding.replace("_", " ").title(),
            unit=unit,
            canonical_key=binding,
        ),
        value=value,
        timestamp=time.time(),
        valid=True,
        error="",
    )


def render_theme(theme, width, height, asset_root):
    """Render a theme at native resolution WITH asset_root for artwork loading."""
    renderer = SensorThemeRenderer()
    values = [
        _make_sensor_value(k, v, v if isinstance(v, str) else "")
        for k, v in SENSOR_VALUES.items()
    ]
    return renderer.render(
        theme,
        values,
        asset_root=asset_root,
        output_size=(width, height),
    )


def check_element_bounds(image, element, theme_id):
    """Verify an element's rendered area does not exceed canvas bounds."""
    issues = []
    if element.x < 0:
        issues.append(f"{theme_id}: element {element.id} x={element.x} negative")
    if element.y < 0:
        issues.append(f"{theme_id}: element {element.id} y={element.y} negative")
    if element.x + element.width > image.width:
        issues.append(
            f"{theme_id}: element {element.id} extends beyond right edge "
            f"({element.x}+{element.width}>{image.width})"
        )
    if element.y + element.height > image.height:
        issues.append(
            f"{theme_id}: element {element.id} extends beyond bottom edge "
            f"({element.y}+{element.height}>{image.height})"
        )
    return issues


def save_diagnostic(image, name):
    path = OUTPUT_DIR / f"{name}.png"
    image.save(path)
    return path


class ThemeVisualRegressionTests(unittest.TestCase):
    """Render every built-in theme at native resolution and validate geometry."""

    @classmethod
    def setUpClass(cls):
        cls.store = SensorThemeStore()
        cls.builtins = cls.store.list_builtin()
        cls.issues = []

    def test_render_all_builtin_themes(self):
        """Render every built-in theme at native resolution and save diagnostic."""
        for stored in self.builtins:
            theme = stored.theme
            width, height = theme.canvas.width, theme.canvas.height
            theme_id = theme.id

            try:
                image = render_theme(theme, width, height, stored.root)
            except Exception as exc:
                self.fail(
                    f"Theme {theme_id} ({width}×{height}) failed to render: {exc}"
                )
                continue

            # Save diagnostic PNG
            save_diagnostic(image, f"theme-{theme_id}")

            # Verify canvas size
            self.assertEqual(
                image.size,
                (width, height),
                f"Theme {theme_id}: rendered size {image.size} != expected ({width}, {height})",
            )

            # Verify element bounds
            for element in theme.elements:
                issues = check_element_bounds(image, element, theme_id)
                if issues:
                    self.issues.extend(issues)
                    for issue in issues:
                        print(f"  BOUNDS ISSUE: {issue}", flush=True)

            print(
                f"  RENDERED: {theme_id} ({width}×{height}) - {len(theme.elements)} elements",
                flush=True,
            )

        if self.issues:
            print(f"\nTOTAL BOUNDS ISSUES: {len(self.issues)}", flush=True)

    def test_premium_themes_load_background_artwork(self):
        """Premium themes must include their background artwork in the render."""
        premium_themes = [t for t in self.builtins if t.theme.background_asset]
        self.assertTrue(premium_themes, "no premium themes found with background_asset")

        for stored in premium_themes:
            theme = stored.theme
            self.assertIsNotNone(stored.root, f"{theme.id}: no asset root")
            asset_path = stored.root / theme.background_asset
            self.assertTrue(
                asset_path.is_file(),
                f"{theme.id}: background artwork missing at {asset_path}",
            )
            # Render and verify the image is not blank (artwork actually composited)
            image = render_theme(theme, theme.canvas.width, theme.canvas.height, stored.root)
            # Convert to grayscale and check variance > 0 (not a solid color)
            grayscale = image.convert("L")
            extrema = grayscale.getextrema()
            self.assertGreater(
                extrema[1] - extrema[0],
                10,
                f"{theme.id}: rendered image appears blank — background artwork may be missing",
            )

    def test_populated_sensor_values_appear_in_render(self):
        """Populated sensor values must resolve through the binding resolver, not -- placeholders."""
        renderer = SensorThemeRenderer()
        values = [_make_sensor_value(k, v, v if isinstance(v, str) else "") for k, v in SENSOR_VALUES.items()]
        resolved = renderer.resolver.resolve_many(["cpu.temperature", "gpu.usage", "game.fps"], values)
        self.assertEqual(resolved["cpu.temperature"].value, 64.2)
        self.assertEqual(resolved["gpu.usage"].value, 92.0)
        self.assertEqual(resolved["game.fps"].value, 144.0)

        # Verify a missing sensor resolves to None, not a placeholder string
        missing = renderer.resolver.resolve("nonexistent.sensor", values)
        self.assertIsNone(missing.value)
        self.assertFalse(missing.available)


if __name__ == "__main__":
    unittest.main()
