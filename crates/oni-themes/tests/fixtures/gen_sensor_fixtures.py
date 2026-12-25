"""Regenerate the sensor-theme parity fixtures with the Python app.

PYTHONPATH=<python app>/src python3 gen_sensor_fixtures.py <python repo root> <inter fonts dir>

The Python renderer asks FreeType for Segoe UI; here that family is mapped to the bundled Inter (regular /
bold) and Pillow's basic layout is forced (what the frozen Windows build uses), so the Rust renderer can
be compared with the same font files.
"""
import json, sys
from datetime import datetime
from pathlib import Path
from PIL import ImageFont

repo, fonts = Path(sys.argv[1]), Path(sys.argv[2])
_truetype = ImageFont.truetype
def truetype(font=None, size=10, *args, **kwargs):
    name = str(font)
    mapping = {"Segoe UI Bold.ttf": "Inter-Bold.ttf", "segoeuib.ttf": "Inter-Bold.ttf", "Segoe UI.ttf": "Inter-Regular.ttf", "segoeui.ttf": "Inter-Regular.ttf"}
    if name in mapping:
        font = str(fonts / mapping[name])
    elif not Path(name).is_file():
        raise OSError(name)
    kwargs["layout_engine"] = ImageFont.Layout.BASIC
    return _truetype(font, size, *args, **kwargs)
ImageFont.truetype = truetype

from thermalright_lcd.sensor_theme import SensorTheme
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme_store import SensorThemeStore
from thermalright_lcd.studio.common import SAMPLE_SENSOR_VALUES, SAMPLE_HISTORY

store = SensorThemeStore(user_directory=Path("/tmp/oni-fixture-user"))
NOW = datetime(2026, 12, 25, 14, 37, 5)
cases = ["oni-cyberpunk-916", "minimal-oled-686", "sci-fi-hud-686", "premium-rog-red-cyber-916", "premium-nzxt-ice-686",
         "premium-meg-mechanical-deck-686", "premium-chronos-instruments-916", "premium-phantom-matrix-686", "oni-apex-916", "oni-reactor-686"]
out = Path("sensor"); out.mkdir(exist_ok=True); meta = []
for theme_id in cases:
    stored = store.get(theme_id)
    image = SensorThemeRenderer().render(stored.theme, SAMPLE_SENSOR_VALUES, history=SAMPLE_HISTORY, asset_root=stored.root, now=NOW)
    image.save(out / f"{theme_id}.png")
    meta.append({"id": theme_id, "asset_root": str(stored.root.relative_to(repo / "assets")) if stored.root.is_relative_to(repo / "assets") else ""})

# one synthetic theme that exercises every element type and effect
synthetic = json.loads((Path(__file__).parent / "synthetic-theme.json").read_text(encoding="utf-8"))
theme = SensorTheme.from_dict(synthetic)
image = SensorThemeRenderer().render(theme, SAMPLE_SENSOR_VALUES, history=SAMPLE_HISTORY, asset_root=Path(__file__).parent / "synthetic", now=NOW)
image.save(out / "synthetic.png")
transparent = SensorThemeRenderer().render(theme, SAMPLE_SENSOR_VALUES, history=SAMPLE_HISTORY, asset_root=Path(__file__).parent / "synthetic", now=NOW, transparent_background=True, output_size="0416:5302")
transparent.save(out / "synthetic-overlay-5302.png")
meta.append({"id": "synthetic"})
(out / "cases.json").write_text(json.dumps({"now": NOW.isoformat(), "cases": meta}, indent=1), encoding="utf-8")
print("ok", len(meta))
