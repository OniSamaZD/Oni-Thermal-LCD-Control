"""Offscreen production-renderer previews for the ten ONI panels."""

from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme_store import SensorThemeStore
from generate_oni_futuristic_themes import DESIGNS

OUT = ROOT / "analysis" / "oni-futuristic-20261020"
DEMO = {
    "cpu.temperature": 58.4, "cpu.usage": 42, "cpu.clock": 5125,
    "gpu.temperature": 63.7, "gpu.usage": 67, "gpu.clock": 2760,
    "memory.usage": 38, "gpu.memory_usage": 44, "game.fps": 142,
    "game.frametime": 7.0, "gpu.fan_speed": 1280, "gpu.hotspot": 77.2,
    "cpu.package_power": 105,
}
HISTORY = {
    "cpu.usage": [35 + 19 * (index % 17) / 17 + 8 * (index % 7) / 7 for index in range(90)],
    "gpu.usage": [47 + 15 * (index % 13) / 13 + 9 * (index % 9) / 9 for index in range(90)],
}
WORST_CASE = {
    **DEMO,
    "cpu.temperature": 105.9, "gpu.temperature": 109.9,
    "cpu.usage": 100, "gpu.usage": 100,
    "cpu.clock": 99999, "gpu.clock": 99999,
    "memory.usage": 100, "gpu.memory_usage": 100,
    "game.fps": 999,
}


def make() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    store = SensorThemeStore()
    renderer = SensorThemeRenderer()
    sheets: dict[str, list[Image.Image]] = {"916": [], "686": []}
    for slug in DESIGNS:
        for suffix in ("916", "686"):
            stored = store.get(f"oni-{slug}-{suffix}")
            theme = stored.theme
            output = renderer.render(theme, DEMO, history=HISTORY, asset_root=stored.root,
                                     now=datetime(2026, 10, 20, 14, 30))
            expected = (1920, 462) if suffix == "916" else (1280, 480)
            if output.size != expected:
                raise ValueError(f"wrong render size: {theme.id} {output.size}")
            output.save(OUT / f"{theme.id}-demo.png")
            missing = renderer.render(theme, {}, asset_root=stored.root,
                                      now=datetime(2026, 10, 20, 14, 30))
            missing.save(OUT / f"{theme.id}-missing.png")
            worst = renderer.render(theme, WORST_CASE, history=HISTORY,
                                    asset_root=stored.root,
                                    now=datetime(2026, 10, 20, 14, 30))
            worst.save(OUT / f"{theme.id}-worst.png")
            sheet_tile = output.copy()
            sheet_tile.thumbnail((960, 240), Image.Resampling.LANCZOS)
            sheets[suffix].append(sheet_tile)
    for suffix, tiles in sheets.items():
        tile_width = max(tile.width for tile in tiles)
        tile_height = max(tile.height for tile in tiles)
        sheet = Image.new("RGB", (tile_width * 2, (tile_height + 38) * 5), "#081019")
        draw = ImageDraw.Draw(sheet)
        for index, tile in enumerate(tiles):
            x = (index % 2) * tile_width
            y = (index // 2) * (tile_height + 38)
            sheet.paste(tile, (x, y + 28))
            draw.text((x + 8, y + 5), list(DESIGNS)[index].upper() + "  ·  DEMONSTRATION DATA",
                      fill="#E7F1FF")
        sheet.save(OUT / f"contact-{suffix}.png")
    rows = []
    for slug, (family, *_rest) in DESIGNS.items():
        cells = []
        for suffix in ("916", "686"):
            stem = f"oni-{slug}-{suffix}"
            file = f"{stem}-demo.png"
            links = ' · '.join(
                f'<a href="{escape(stem)}-{mode}.png">{label}</a>'
                for mode, label in (("demo", "DEMONSTRATION"), ("missing", "MISSING DATA"),
                                    ("worst", "WORST CASE"))
            )
            cells.append(f'<div><a href="{escape(file)}"><img src="{escape(file)}" '
                         f'alt="{escape(family)} {suffix}"></a><p>{suffix} · {links}</p></div>')
        rows.append(f'<section><h2>{escape(family)}</h2><div class="pair">{"".join(cells)}</div></section>')
    (OUT / "gallery.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>ONI Futuristic SensorPanel validation</title>'
        '<style>body{background:#071019;color:#e8f2ff;font:16px Segoe UI,Arial;margin:2vw}'
        '.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px}img{width:100%;height:auto}'
        'section{margin:0 0 40px}.pair>div>a{display:block}h2{font-size:20px}'
        'p a{color:#8ce9ff}</style>'
        '<h1>ONI SensorPanel · offscreen validation</h1>'
        '<p>DEMONSTRATION DATA. These are production-renderer images, not live HWiNFO captures.</p>'
        + ''.join(rows), encoding='utf-8')


if __name__ == "__main__":
    make()
