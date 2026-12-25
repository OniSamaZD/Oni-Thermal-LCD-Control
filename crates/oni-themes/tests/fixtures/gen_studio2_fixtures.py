"""Reference renders of Studio 2 documents from the Python app (QPainter), for the Rust parity test.

Run: PYTHONPATH=/home/claude/w:/home/claude/w/repo/src QT_QPA_PLATFORM=offscreen python3 gen_studio2_fixtures.py
Fonts: fontconfig is limited to the bundled Inter Regular/Bold, so "Segoe UI" resolves to Inter (as the Rust
fallback mapping does on machines without Segoe UI).
"""
import json, os, shutil, sys, tempfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "studio2"
FONTS = HERE.parents[3] / "assets" / "fonts"
fontdir = Path(tempfile.mkdtemp(prefix="oni-fc-"))
for name in ("Inter-Regular.ttf", "Inter-Bold.ttf"):
    shutil.copy(FONTS / name, fontdir / name)
(fontdir / "fonts.conf").write_text(f"""<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig><dir>{fontdir}</dir><cachedir>{fontdir}/cache</cachedir></fontconfig>""")
os.environ["FONTCONFIG_FILE"] = str(fontdir / "fonts.conf")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication
app = QGuiApplication(sys.argv)

from thermalright_lcd.studio2.model import Studio2Theme, new_document, new_layer, normalize_document
from thermalright_lcd.studio2.render import Studio2Renderer
from thermalright_lcd.studio2.demo import demo_art, demo_document


class Sensor:
    def __init__(self, value, unit="", label="", available=True):
        self.value = value; self.unit = unit; self.label = label; self.available = available


VALUES = {"cpu.temperature": (61.4, "°C"), "gpu.temperature": (55.0, "°C"), "cpu.usage": (37.5, "%"), "gpu.usage": (82.25, "%"),
          "memory.usage": (64.0, "%"), "cpu.clock": (4875.0, "MHz"), "gpu.power": (231.7, "W"), "game.fps": (144, ""),
          "HWiNFO:fan1": (1210.0, "RPM")}
LABELS = {"HWiNFO:fan1": "Chassis Fan #1"}
NOW = datetime(2026, 12, 25, 14, 37, 5)
CLOCK = 1000.0
HISTORY = {"cpu.usage": [(CLOCK - 60 + i * 2.0, 30 + 25 * ((i * 7) % 11) / 10) for i in range(31)],
           "gpu.usage": [(CLOCK - 30 + i, 50 + (i % 5) * 9.5) for i in range(31)]}


def coverage(display):
    from thermalright_lcd.studio2.model import CANVAS
    w, h = CANVAS[display]
    doc = new_document(display, "Parity coverage")
    doc["background"].update({"kind": "gradient", "color": "#101830", "color2": "#401050", "angle": 30.0})
    L = [
        new_layer("shape", (w, h), x=10, y=10, w=400, h=200, fill="#00000080", stroke="#ffffff60", stroke_width=3, radius=20),
        new_layer("shape", (w, h), shape="ellipse", x=430, y=20, w=160, h=100, fill="#ff5fc080", stroke="#ffffffaa", stroke_width=2),
        new_layer("shape", (w, h), shape="line", x=430, y=140, w=160, h=60, fill="#5ff2ff", stroke_width=5),
        new_layer("text", (w, h), text="Héllo ONI · AVATAR", x=20, y=20, w=380, h=60, size=40, color="#ffffff", outline=2, outline_color="#000000"),
        new_layer("text", (w, h), text="Italic right", x=20, y=80, w=380, h=50, size=30, italic=True, bold=False, align="right", color="#ffd36e"),
        new_layer("time", (w, h), format="hh:mm:ss AP", x=20, y=130, w=380, h=70, size=48, align="center", glow=True),
        new_layer("date", (w, h), format="dddd, d MMMM", x=620, y=20, w=420, h=50, size=28, shadow=True),
        new_layer("date", (w, h), format="yyyy-MM-dd", x=620, y=70, w=420, h=40, size=24, align="right"),
        new_layer("sensor", (w, h), binding="cpu.temperature", x=620, y=110, w=260, h=110, warn=50.0, critical=70.0),
        new_layer("sensor", (w, h), binding="HWiNFO:fan1", x=880, y=110, w=300, h=110, decimals=1, align="right"),
        new_layer("sensor", (w, h), binding="gpu.power", show_label=False, x=1050, y=20, w=200, h=80, size=36, unit=" Watt"),
        new_layer("duo", (w, h), binding="cpu.usage", binding2="gpu.usage", x=10, y=230, w=420, h=110, decimals=1),
        new_layer("ring", (w, h), binding="gpu.usage", x=450, y=230, w=180, h=180),
        new_layer("ring", (w, h), binding="cpu.usage", x=640, y=230, w=150, h=150, show_label=False, sweep=360.0, start=0.0, thickness=20),
        new_layer("gauge", (w, h), binding="cpu.usage", x=800, y=230, w=200, h=200),
        new_layer("bar", (w, h), binding="memory.usage", x=1010, y=240, w=250, h=26, segments=8),
        new_layer("bar", (w, h), binding="gpu.usage", vertical=True, x=1220, y=280, w=36, h=150, radius=6),
        new_layer("graph", (w, h), binding="cpu.usage", x=1010, y=290, w=200, h=120, grid=True),
        new_layer("graph", (w, h), binding="gpu.usage", x=10, y=350, w=420, h=110, fill=False, auto_scale=True, line_width=2, seconds=30.0),
        new_layer("image", (w, h), asset="assets/badge.png", x=1100, y=100, w=120, h=120, mask="circle", fit="fill"),
        new_layer("image", (w, h), asset="assets/missing.png", x=1180, y=20, w=80, h=60),
        new_layer("text", (w, h), text="Rotated 15°", x=450, y=420, w=300, h=50, size=26, rotation=15.0, color="#7cc8ff"),
        new_layer("text", (w, h), text="half", x=760, y=430, w=200, h=40, size=26, opacity=0.5),
    ]
    doc["layers"] = L
    return normalize_document(doc)


def badge(path):
    from PySide6.QtGui import QImage, QPainter, QColor, QLinearGradient
    from PySide6.QtCore import Qt
    img = QImage(96, 64, QImage.Format_ARGB32); img.fill(Qt.transparent)
    p = QPainter(img); g = QLinearGradient(0, 0, 96, 64); g.setColorAt(0, QColor("#ff5fc0")); g.setColorAt(1, QColor("#5ff2ff"))
    p.fillRect(0, 0, 96, 64, g); p.fillRect(30, 20, 36, 24, QColor(255, 255, 255, 200)); p.end(); img.save(str(path))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    assets = OUT / "assets"; assets.mkdir(exist_ok=True)
    demo_art("0416:5408").save(str(assets / "oni-chan-night.png"))
    badge(assets / "badge.png")
    cases = []
    def add(case_id, doc, transparent=False):
        doc = normalize_document(doc)
        doc["id"] = "fixture" + case_id.replace("-", "")[:20]
        doc = normalize_document(doc)
        resolved = {k: Sensor(v, u, LABELS.get(k, "")) for k, (v, u) in VALUES.items()}
        image = Studio2Renderer().render(Studio2Theme(doc), resolved, history=HISTORY, asset_root=OUT, now=NOW,
                                         transparent_background=transparent, clock=CLOCK)
        image.save(OUT / f"{case_id}.png")
        (OUT / f"{case_id}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
        cases.append({"id": case_id, "transparent": transparent})
    add("demo-916", demo_document("0416:5408"))
    add("demo-686", demo_document("0416:5302"))
    add("coverage-686", coverage("0416:5302"))
    cov = coverage("0416:5302"); cov["background"].update({"kind": "image", "asset": "assets/oni-chan-night.png", "fit": "fit", "blur": 6, "dim": 0.3, "pixelate": 0})
    add("coverage-bgimage-686", cov)
    anim = coverage("0416:5302")
    for i, layer in enumerate(anim["layers"]):
        layer["animation"] = ("fade", "pulse", "float", "fly_in", "scroll")[i % 5]
    add("coverage-anim-686", anim)
    portrait = demo_document("0416:5302"); portrait["rotation"] = 90
    add("demo-rot90-686", portrait)
    add("coverage-transparent-686", coverage("0416:5302"), transparent=True)
    pix = coverage("0416:5302"); pix["background"].update({"kind": "image", "asset": "assets/oni-chan-night.png", "fit": "fill", "pixelate": 12})
    for layer in pix["layers"]:
        if layer["type"] == "image":
            layer["pixelate"] = 8; layer["mask"] = "rounded"
    add("coverage-pixelate-686", pix)
    (OUT / "cases.json").write_text(json.dumps({"now": NOW.isoformat(), "clock": CLOCK, "values": {k: [v, u, LABELS.get(k, "")] for k, (v, u) in VALUES.items()},
                                                 "history": HISTORY, "cases": cases}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(len(cases), "cases")


main()
