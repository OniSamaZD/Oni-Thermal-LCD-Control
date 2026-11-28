"""Inspect measured mechanical zones using actual production widget glyphs."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sys

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from thermalright_lcd.sensor_theme import SensorTheme
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme_store import SensorThemeStore
from premium_zone_layout import MATRIX_ZONES, TITAN_ZONES, REACTOR_ZONES, Zone
from validate_oni_futuristic_themes import DEMO, HISTORY, OUT as PREVIEW_DIR

OUT = ROOT / "analysis" / "premium-zone-rebuild-20261021"
NOW = datetime(2026, 10, 20, 14, 30)


def element_zone(element_id: str, zones: dict[str, Zone]) -> Zone:
    if "history" not in zones and element_id in {"cpu-history", "gpu-history"}:
        return zones[element_id.split("-")[0]]
    if element_id.startswith("cpu-") and element_id != "cpu-history":
        return zones["cpu"]
    if element_id.startswith("gpu-") and element_id != "gpu-history":
        return zones["gpu"]
    if element_id in {"history-title", "cpu-history", "gpu-history"}:
        return zones["history"]
    if element_id in {"time-value", "date-value"}:
        return zones["time"]
    return zones[element_id.split("-")[0]]


def raster_bounds(theme: SensorTheme, element_id: str, values: dict[str, object]) -> tuple[int, int, int, int] | None:
    raw = theme.to_dict()
    raw["background_asset"] = ""
    raw["background_color"] = "transparent"
    raw["elements"] = [element.to_dict() for element in theme.elements if element.id == element_id]
    isolated = SensorTheme.from_dict(raw)
    image = SensorThemeRenderer().render(isolated, values, history=HISTORY,
                                         now=NOW, transparent_background=True)
    try:
        return image.getchannel("A").getbbox()
    finally:
        image.close()


def inspect_theme(slug: str, suffix: str) -> list[str]:
    OUT.mkdir(parents=True, exist_ok=True)
    stored = SensorThemeStore().get(f"oni-{slug}-{suffix}")
    theme = stored.theme
    zones = {"matrix-core": MATRIX_ZONES, "titan": TITAN_ZONES,
             "reactor": REACTOR_ZONES}[slug][suffix]
    production = SensorThemeRenderer().render(theme, DEMO, history=HISTORY,
                                               asset_root=stored.root, now=NOW)
    production.save(OUT / f"{slug}-{suffix}-after.png")
    debug = production.convert("RGBA")
    overlay = Image.new("RGBA", debug.size)
    draw = ImageDraw.Draw(overlay)
    problems: list[str] = []
    raster: dict[str, tuple[int, int, int, int]] = {}
    for name, zone in zones.items():
        draw.rectangle(zone.bounds, outline=(30, 210, 255, 225), width=2)
        draw.rectangle(zone.interior, outline=(255, 214, 40, 230), width=1)
        draw.text((zone.bounds[0], max(0, zone.bounds[1]-15)), name.upper(),
                  fill=(220, 244, 255, 255))
    for element in theme.elements:
        if element.id == "mechanical-foreground":
            continue
        zone = element_zone(element.id, zones)
        widget = (element.x, element.y, element.x + element.width, element.y + element.height)
        interior = zone.interior
        if not (interior[0] <= widget[0] < widget[2] <= interior[2]
                and interior[1] <= widget[1] < widget[3] <= interior[3]):
            problems.append(f"{element.id}: widget outside {zone.name} safe interior: {widget}")
        draw.rectangle(widget, outline=(255, 64, 210, 135), width=1)
        actual = raster_bounds(theme, element.id, DEMO)
        if actual is not None:
            raster[element.id] = actual
            draw.rectangle(actual, outline=(255, 80, 70, 230), width=2)
            if not (interior[0] <= actual[0] < actual[2] <= interior[2]
                    and interior[1] <= actual[1] < actual[3] <= interior[3]):
                problems.append(f"{element.id}: painted pixels outside {zone.name} safe interior: {actual}")
    # A CPU and GPU history trace intentionally share one plot; all text must
    # remain disjoint from other rendered text in its assigned opening.
    text_ids = [e.id for e in theme.elements if e.type in {"text", "sensor_value", "fps", "clock", "date"}]
    for index, left in enumerate(text_ids):
        a = raster.get(left)
        if a is None:
            continue
        for right in text_ids[index+1:]:
            b = raster.get(right)
            if b and min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1]):
                problems.append(f"raster text collision: {left} / {right}")
    debug.alpha_composite(overlay)
    debug.convert("RGB").save(OUT / f"{slug}-{suffix}-debug.png")
    before_path = OUT / "before" / f"{slug}-{suffix}.png"
    if before_path.exists():
        before = Image.open(before_path).convert("RGB")
        comparison = Image.new("RGB", (before.width + production.width, production.height), "#08130B")
        comparison.paste(before, (0, 0))
        comparison.paste(production, (before.width, 0))
        comparison.save(OUT / f"{slug}-{suffix}-before-after.png")
        before.close()
        comparison.close()
    production.close()
    debug.close()
    overlay.close()
    return problems


def inspect_matrix(suffix: str) -> list[str]:
    return inspect_theme("matrix-core", suffix)


if __name__ == "__main__":
    failed = False
    for family in ("matrix-core", "titan", "reactor"):
        for native in ("686", "916"):
            issues = inspect_theme(family, native)
            print(f"{family}-{native}: {len(issues)} issue(s)")
            for issue in issues:
                print("  " + issue)
            failed |= bool(issues)
    if failed:
        raise SystemExit(1)
