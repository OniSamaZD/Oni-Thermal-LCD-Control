"""Artwork-measured zone safety for MATRIX CORE's native compositions."""

from __future__ import annotations

from pathlib import Path
import sys

from thermalright_lcd.sensor_theme_store import SensorThemeStore

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from premium_zone_layout import MATRIX_ZONES, Zone
from validate_premium_zones import element_zone, raster_bounds
from validate_oni_futuristic_themes import DEMO, WORST_CASE


def test_matrix_core_has_measured_independent_native_zones():
    assert MATRIX_ZONES["916"]["cpu"].bounds != MATRIX_ZONES["686"]["cpu"].bounds
    for suffix, size in (("686", (1280, 480)), ("916", (1920, 462))):
        theme = SensorThemeStore().get(f"oni-matrix-core-{suffix}").theme
        assert (theme.canvas.width, theme.canvas.height) == size
        assert set(MATRIX_ZONES[suffix]) == {"cpu", "gpu", "history", "ram", "vram", "fps", "time"}


def test_zone_relative_rectangles_reject_escape():
    zone = Zone("test", (10, 20, 110, 120), 8)
    assert zone.rect(0, 0, 1, 1) == (18, 28, 102, 112)
    try:
        zone.rect(-.1, 0, 1, 1)
    except ValueError:
        pass
    else:
        raise AssertionError("zone escape accepted")


def test_matrix_core_actual_painted_pixels_stay_in_openings():
    for suffix in ("686", "916"):
        theme = SensorThemeStore().get(f"oni-matrix-core-{suffix}").theme
        zones = MATRIX_ZONES[suffix]
        for values in (DEMO, WORST_CASE, {}):
            for element in theme.elements:
                if element.id == "mechanical-foreground":
                    continue
                zone = element_zone(element.id, zones)
                x0, y0, x1, y1 = zone.interior
                assert x0 <= element.x < element.x + element.width <= x1, (theme.id, element.id)
                assert y0 <= element.y < element.y + element.height <= y1, (theme.id, element.id)
                painted = raster_bounds(theme, element.id, values)
                if painted:
                    assert x0 <= painted[0] < painted[2] <= x1, (theme.id, element.id, painted)
                    assert y0 <= painted[1] < painted[3] <= y1, (theme.id, element.id, painted)
