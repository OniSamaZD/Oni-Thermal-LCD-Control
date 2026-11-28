"""Generate ten original, native-resolution ONI telemetry panels.

The static artwork is drawn from the same compartment specification as the
editable live widgets. No sensor number is ever painted into a background.
This script is an authoring tool; it is not loaded by the runtime.
"""

from __future__ import annotations

import math
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from thermalright_lcd.sensor_theme import SensorTheme, ThemeCanvas, ThemeElement


# Each tuple is (left, top, right, bottom), in native pixels. There is no
# cross-display resize or crop: the compact and ultrawide designs are separate.
DESIGNS = {
    "nexus": ("ONI NEXUS", "Sci-Fi / HUD", "#43E7FF", "#9282FF", "#071927", "orbital",
        {"cpu": (36, 78, 348, 356), "gpu": (1572, 78, 1884, 356), "history": (380, 120, 1540, 312), "ram": (386, 340, 650, 436), "vram": (680, 340, 944, 436), "fps": (1002, 340, 1242, 436), "time": (1280, 340, 1530, 436)},
        {"cpu": (22, 94, 252, 350), "gpu": (1028, 94, 1258, 350), "history": (278, 114, 1002, 316), "ram": (280, 340, 448, 458), "vram": (464, 340, 632, 458), "fps": (648, 340, 812, 458), "time": (828, 340, 1000, 458)}),
    "reactor": ("ONI REACTOR", "Sci-Fi / HUD", "#48FFCC", "#FFB045", "#091A1B", "core",
        {"cpu": (38, 82, 530, 315), "gpu": (1390, 82, 1882, 315), "history": (565, 302, 1355, 430), "ram": (40, 334, 287, 430), "vram": (305, 334, 552, 430), "fps": (1368, 334, 1615, 430), "time": (1633, 334, 1880, 430)},
        {"cpu": (24, 82, 350, 314), "gpu": (930, 82, 1256, 314), "history": (370, 300, 910, 452), "ram": (24, 334, 188, 452), "vram": (198, 334, 362, 452), "fps": (918, 334, 1082, 452), "time": (1092, 334, 1256, 452)}),
    "titan": ("ONI TITAN", "Industrial", "#FFC05A", "#92AFC3", "#171B1D", "piston",
        {"cpu": (36, 72, 510, 236), "gpu": (36, 250, 510, 420), "history": (536, 76, 1356, 330), "ram": (1380, 74, 1884, 154), "vram": (1380, 166, 1884, 246), "fps": (1380, 258, 1884, 330), "time": (536, 344, 1356, 420)},
        {"cpu": (22, 74, 384, 246), "gpu": (22, 260, 384, 448), "history": (402, 72, 978, 308), "ram": (996, 74, 1258, 156), "vram": (996, 170, 1258, 252), "fps": (996, 266, 1258, 334), "time": (402, 328, 978, 448)}),
    "phantom-x": ("ONI PHANTOM X", "Cyberpunk / Neon", "#BE6CFF", "#FF4BCB", "#120B23", "shards",
        {"cpu": (46, 96, 516, 344), "gpu": (540, 100, 1010, 344), "history": (1034, 82, 1878, 326), "ram": (46, 356, 350, 434), "vram": (374, 356, 678, 434), "fps": (702, 356, 1006, 434), "time": (1034, 346, 1878, 434)},
        {"cpu": (24, 80, 414, 316), "gpu": (436, 80, 826, 316), "history": (848, 80, 1256, 316), "ram": (24, 334, 254, 452), "vram": (268, 334, 498, 452), "fps": (512, 334, 742, 452), "time": (756, 334, 1256, 452)}),
    "inferno": ("ONI INFERNO", "Gaming", "#FF4A39", "#FFC05E", "#1C090C", "flame",
        {"cpu": (42, 76, 900, 210), "gpu": (1020, 76, 1878, 210), "history": (250, 236, 1670, 336), "ram": (42, 356, 408, 434), "vram": (430, 356, 796, 434), "fps": (818, 356, 1218, 434), "time": (1240, 356, 1878, 434)},
        {"cpu": (22, 78, 624, 210), "gpu": (656, 78, 1258, 210), "history": (130, 238, 1150, 338), "ram": (22, 352, 272, 452), "vram": (284, 352, 534, 452), "fps": (546, 352, 796, 452), "time": (808, 352, 1258, 452)}),
    "quantum": ("ONI QUANTUM", "Sci-Fi / HUD", "#80F7E7", "#4E8EFF", "#061C27", "lab",
        {"cpu": (40, 84, 472, 282), "gpu": (1448, 84, 1880, 282), "history": (500, 74, 1420, 350), "ram": (40, 302, 472, 428), "vram": (1448, 302, 1880, 428), "fps": (500, 366, 920, 428), "time": (1000, 366, 1420, 428)},
        {"cpu": (22, 76, 314, 292), "gpu": (966, 76, 1258, 292), "history": (330, 76, 950, 346), "ram": (22, 310, 314, 450), "vram": (966, 310, 1258, 450), "fps": (330, 364, 620, 450), "time": (660, 364, 950, 450)}),
    "nebula": ("ONI NEBULA", "Sci-Fi / HUD", "#7AAEFF", "#E680FF", "#0C102B", "stars",
        {"cpu": (44, 90, 470, 354), "gpu": (1450, 90, 1876, 354), "history": (510, 192, 1410, 352), "ram": (492, 74, 716, 172), "vram": (732, 74, 956, 172), "fps": (972, 74, 1188, 172), "time": (1204, 74, 1428, 172)},
        {"cpu": (22, 100, 300, 372), "gpu": (980, 100, 1258, 372), "history": (320, 210, 960, 370), "ram": (320, 76, 464, 194), "vram": (482, 76, 626, 194), "fps": (644, 76, 788, 194), "time": (806, 76, 960, 194)}),
    "overdrive": ("ONI OVERDRIVE", "Gaming", "#FFCF58", "#FF6248", "#14131C", "track",
        {"cpu": (44, 80, 590, 346), "gpu": (620, 80, 1170, 346), "history": (1200, 82, 1878, 270), "ram": (44, 364, 398, 434), "vram": (420, 364, 774, 434), "fps": (796, 364, 1150, 434), "time": (1200, 290, 1878, 434)},
        {"cpu": (22, 86, 402, 318), "gpu": (422, 86, 802, 318), "history": (824, 86, 1258, 302), "ram": (22, 340, 248, 452), "vram": (262, 340, 488, 452), "fps": (502, 340, 788, 452), "time": (824, 322, 1258, 452)}),
    "matrix-core": ("ONI MATRIX CORE", "Cyberpunk / Neon", "#80F781", "#DAFF99", "#07160E", "terminal",
        {"cpu": (42, 82, 666, 222), "gpu": (42, 238, 666, 388), "history": (694, 82, 1470, 388), "ram": (1492, 82, 1878, 148), "vram": (1492, 160, 1878, 226), "fps": (1492, 238, 1878, 304), "time": (1492, 316, 1878, 388)},
        {"cpu": (22, 82, 450, 230), "gpu": (22, 244, 450, 402), "history": (472, 82, 966, 402), "ram": (988, 82, 1258, 152), "vram": (988, 166, 1258, 236), "fps": (988, 250, 1258, 320), "time": (988, 334, 1258, 402)}),
    "apex": ("ONI APEX", "Elegant", "#EAC47C", "#96C5D8", "#14120F", "royal",
        {"cpu": (42, 82, 610, 320), "gpu": (1310, 82, 1878, 320), "history": (640, 82, 1280, 320), "ram": (42, 340, 428, 428), "vram": (448, 340, 834, 428), "fps": (854, 340, 1240, 428), "time": (1260, 340, 1878, 428)},
        {"cpu": (22, 82, 406, 324), "gpu": (874, 82, 1258, 324), "history": (426, 82, 854, 324), "ram": (22, 344, 278, 452), "vram": (292, 344, 548, 452), "fps": (562, 344, 818, 452), "time": (832, 344, 1258, 452)}),
}


def _rgb(code: str) -> tuple[int, int, int]:
    return tuple(int(code[index:index + 2], 16) for index in (1, 3, 5))


def artwork(name: str, size: tuple[int, int], zones: dict[str, tuple[int, int, int, int]]) -> Image.Image:
    family, _, accent, secondary, base, motif, _, _ = DESIGNS[name]
    width, height = size
    br, bg, bb = _rgb(base)
    image = Image.new("RGB", size)
    draw = ImageDraw.Draw(image)
    for y in range(height):
        shade = int(7 * math.sin(y / height * math.pi))
        draw.line((0, y, width, y), fill=(min(255, br + shade), min(255, bg + shade), min(255, bb + shade)))
    image = image.convert("RGBA")
    glow = Image.new("RGBA", size)
    gd = ImageDraw.Draw(glow)
    ar, ag, ab = _rgb(accent)
    sr, sg, sb = _rgb(secondary)
    for cx, cy, color in ((int(width * .22), int(height * .44), (ar, ag, ab, 85)),
                          (int(width * .79), int(height * .58), (sr, sg, sb, 70))):
        gd.ellipse((cx - 180, cy - 160, cx + 180, cy + 160), fill=color)
    image.alpha_composite(glow.filter(ImageFilter.GaussianBlur(70)))
    d = ImageDraw.Draw(image, "RGBA")
    rail = (ar, ag, ab, 125)
    fine = (ar, ag, ab, 44)
    d.rectangle((5, 5, width - 6, height - 6), outline=rail, width=2)
    d.rectangle((12, 12, width - 13, height - 13), outline=fine, width=1)
    if motif in {"terminal", "lab", "orbital"}:
        spacing = 28 if motif == "terminal" else 45
        for x in range(24, width, spacing):
            d.line((x, 20, x, height - 20), fill=(ar, ag, ab, 17 if motif == "terminal" else 9))
        for y in range(20, height, spacing):
            d.line((20, y, width - 20, y), fill=(ar, ag, ab, 17 if motif == "terminal" else 9))
    elif motif == "royal":
        for y in range(26, height - 22, 13):
            d.line((25, y, width - 25, y), fill=(218, 178, 96, 8))
    elif motif == "piston":
        for y in (64, height // 2, height - 40):
            d.rectangle((16, y - 4, width - 16, y + 4), fill=(69, 76, 80, 210), outline=rail, width=1)
    elif motif == "track":
        for y in range(65, height - 30, 32):
            d.line((30, y, width - 30, y), fill=(ar, ag, ab, 18), width=2)
    # Original motifs occupy the negative space and remain separate from live data.
    if motif in {"orbital", "core", "stars", "royal"}:
        cx, cy = width // 2, height // 2
        for radius in (int(height * .34), int(height * .48), int(height * .68)):
            d.arc((cx-radius, cy-radius, cx+radius, cy+radius), 205, 330, fill=fine, width=2)
            d.arc((cx-radius, cy-radius, cx+radius, cy+radius), 25, 155, fill=fine, width=2)
        if motif == "core":
            radius_base = 75 if width == 1280 else 103
            for radius in (radius_base // 2, radius_base * 3 // 4, radius_base):
                d.arc((cx-radius, cy-radius, cx+radius, cy+radius), 30, 165, fill=rail, width=3)
                d.arc((cx-radius, cy-radius, cx+radius, cy+radius), 210, 345, fill=rail, width=3)
            for index in range(24):
                angle = math.tau * index / 24
                r0, r1 = radius_base + 8, radius_base + (18 if index % 3 == 0 else 12)
                d.line((cx + math.cos(angle) * r0, cy + math.sin(angle) * r0,
                        cx + math.cos(angle) * r1, cy + math.sin(angle) * r1),
                       fill=rail, width=2)
            d.ellipse((cx-23, cy-23, cx+23, cy+23), fill=(3, 45, 43, 220), outline=rail, width=3)
            d.ellipse((cx-9, cy-9, cx+9, cy+9), fill=(ar, ag, ab, 150))
        if motif == "stars":
            for i in range(135):
                x = (i * 1381 + 37) % width; y = (i * 421 + 53) % height
                d.point((x, y), fill=(sr, sg, sb, 110 if i % 7 == 0 else 45))
    elif motif in {"piston", "track", "flame"}:
        for i in range(0, width + 80, 95):
            alpha = 24 if motif == "piston" else 10
            d.polygon(((i, 58), (i + 52, 58), (i + 25, 73), (i - 25, 73)), fill=(ar, ag, ab, alpha))
            d.line((i, height - 20, i + 42, height - 20), fill=rail, width=3)
    elif motif == "shards":
        for i in range(14):
            x = i * width // 13
            d.polygon(((x, 58), (x + 80, 58), (x - 55, height - 20)), fill=(sr, sg, sb, 6))
    # Recessed, illuminated bays are the shared artwork/widget blueprint.
    for index, (key, box) in enumerate(zones.items()):
        x0, y0, x1, y1 = box
        gap = 3
        tint = (ar, ag, ab, 140) if index % 2 == 0 else (sr, sg, sb, 130)
        if motif in {"shards", "flame", "track"}:
            cut = 13 if motif == "shards" else 9
            points = ((x0+cut, y0), (x1-cut, y0), (x1, y0+cut), (x1, y1-cut),
                      (x1-cut, y1), (x0+cut, y1), (x0, y1-cut), (x0, y0+cut))
            d.polygon(points, fill=(2, 8, 14, 215))
            d.line((*points, points[0]), fill=tint, width=2, joint="curve")
        elif motif == "terminal":
            d.rectangle(box, fill=(0, 12, 4, 225), outline=tint, width=1)
            d.line((x0 + 5, y0 + 5, x0 + 60, y0 + 5), fill=tint, width=2)
        elif motif == "royal":
            d.rounded_rectangle((x0-2, y0-2, x1+2, y1+2), radius=12,
                                fill=(23, 18, 10, 230), outline=(230, 190, 114, 90), width=3)
            d.rounded_rectangle((x0+3, y0+3, x1-3, y1-3), radius=9,
                                outline=(230, 190, 114, 45), width=1)
        elif motif == "piston":
            d.rectangle(box, fill=(3, 7, 8, 225), outline=(88, 100, 105, 220), width=4)
            d.line((x0+8, y0+7, x1-8, y0+7), fill=tint, width=2)
        else:
            d.rounded_rectangle(box, radius=10, fill=(2, 8, 14, 213), outline=tint, width=2)
            d.rounded_rectangle((x0 + gap, y0 + gap, x1 - gap, y1 - gap), radius=7,
                                outline=(220, 231, 246, 24), width=1)
        if motif not in {"terminal", "piston"}:
            d.line((x0 + 14, y0 + 7, x0 + min(95, (x1 - x0) // 3), y0 + 7), fill=tint, width=3)
            d.line((x1 - min(65, (x1 - x0) // 4), y1 - 7, x1 - 14, y1 - 7), fill=tint, width=2)
        for px, py in ((x0 + 8, y0 + 8), (x1 - 8, y0 + 8), (x0 + 8, y1 - 8), (x1 - 8, y1 - 8)):
            d.ellipse((px-2, py-2, px+2, py+2), fill=(230, 234, 241, 92))
    # A continuous spine connects the chambers instead of detached dashboard cards.
    d.line((18, 54, width - 18, 54), fill=rail, width=2)
    d.line((18, height - 19, width - 18, height - 19), fill=rail, width=2)
    for x in (20, width - 20):
        d.line((x, 20, x, height - 20), fill=rail, width=2)
    return image.convert("RGB")


def _box(box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = box
    return x0, y0, x1 - x0, y1 - y0


def elements(name: str, size: tuple[int, int], zones: dict[str, tuple[int, int, int, int]]) -> list[ThemeElement]:
    family, _, accent, secondary, _, motif, _, _ = DESIGNS[name]
    width, _ = size
    compact = width == 1280
    bright = "#F3F8FF"
    muted = "#A5B9C8"
    result: list[ThemeElement] = []

    def add(key: str, kind: str, box: tuple[int, int, int, int], *, binding: str = "", label: str = "",
            color: str = bright, font: int = 20, unit: str = "", align: str = "left", **extra) -> None:
        result.append(ThemeElement(
            id=key, name=key.replace("-", " ").title(), type=kind, x=box[0], y=box[1],
            width=box[2], height=box[3], sensor_binding=binding, text=label,
            font_size=font, font_weight=700 if kind != "text" else 600,
            text_color=color, value_color=color, foreground_color=color,
            background_color="transparent", border_color="transparent", alignment=align,
            padding=2, vertical_alignment="middle", unit=unit, **extra,
        ))

    add("brand", "text", (34, 18, min(750, width - 240), 30), label=family + "  //  ONI TELEMETRY",
        font=19 if not compact else 16, color=accent)
    add("panel-indicator", "text", (width - 205, 18, 165, 26), label="ONI // SENSOR PANEL", font=12,
        color=muted, align="right")

    for prefix, color in (("cpu", accent), ("gpu", secondary)):
        x0, y0, x1, y1 = zones[prefix]
        w, h = x1 - x0, y1 - y0
        tight = h < 190
        gauge = motif in {"orbital", "core", "stars", "royal", "track", "shards"} and h >= 210 and w >= 270
        add(f"{prefix}-heading", "text", (x0 + 18, y0 + 10, w - 36, 20),
            label=f"{prefix.upper()}  /  THERMAL", font=13 if compact else 15, color=color)
        if gauge:
            diameter = min(h - 54, w // 2 - 22)
            gx = x0 + 16
            gy = y0 + (h - diameter) // 2 + 8
            add(f"{prefix}-dial", "arc_gauge", (gx, gy, diameter, diameter), binding=f"{prefix}.usage",
                color=color, thickness=10 if compact else 13, track_color="#263640",
                start_angle=135, end_angle=405, animation="smooth", animation_duration=0.5)
            add(f"{prefix}-temp", "sensor_value", (gx + 17, gy + diameter // 2 - 26, diameter - 34, 54),
                binding=f"{prefix}.temperature", color=bright, font=34 if compact else 40,
                unit="°C", align="center", decimal_precision=1)
            tx = gx + diameter + 10
            tw = x1 - tx - 18
            add(f"{prefix}-usage", "sensor_value", (tx, y0 + 57, tw, 44), binding=f"{prefix}.usage",
                color=color, font=27 if compact else 31, unit="%", decimal_precision=0)
            add(f"{prefix}-clock-label", "text", (tx, y0 + 118, tw, 20), label="CORE CLOCK", color=muted,
                font=11 if compact else 13)
            add(f"{prefix}-clock", "sensor_value", (tx, y0 + 143, tw, 36), binding=f"{prefix}.clock",
                color=bright, font=20 if compact else 23, unit=" MHz", decimal_precision=0)
        elif w < 320:
            add(f"{prefix}-temp", "sensor_value", (x0 + 20, y0 + 40, w - 40, 53),
                binding=f"{prefix}.temperature", color=bright, font=34 if compact else 38,
                unit="°C")
            add(f"{prefix}-usage", "sensor_value", (x0 + 20, y0 + 100, w - 40, 39),
                binding=f"{prefix}.usage", color=color, font=24, unit="%", decimal_precision=0)
            add(f"{prefix}-bar", "horizontal_bar", (x0 + 20, y0 + 145, w - 40, 8),
                binding=f"{prefix}.usage", color=color, track_color="#203038", corner_radius=3,
                animation="smooth", animation_duration=0.5)
            add(f"{prefix}-clock", "sensor_value", (x0 + 20, y1 - 39, w - 40, 27),
                binding=f"{prefix}.clock", color=muted, font=18,
                unit=" MHz", decimal_precision=0)
        else:
            top = y0 + 35
            add(f"{prefix}-temp", "sensor_value", (x0 + 20, top, max(100, int(w * .40)), 50),
                binding=f"{prefix}.temperature", color=bright, font=36 if compact else 42, unit="°C")
            add(f"{prefix}-usage", "sensor_value", (x0 + int(w * .48), top + 3, int(w * .43), 46),
                binding=f"{prefix}.usage", color=color, font=26 if compact else 30, unit="%", decimal_precision=0)
            add(f"{prefix}-clock", "sensor_value", (x0 + 20, y1 - 44, int(w * .48), 28),
                binding=f"{prefix}.clock", color=muted, font=18 if compact else 21,
                unit=" MHz", decimal_precision=0)
            add(f"{prefix}-bar", "horizontal_bar", (x0 + int(w * .54), y1 - 38, int(w * .39), 14),
                binding=f"{prefix}.usage", color=color, track_color="#203038", corner_radius=4,
                animation="smooth", animation_duration=0.5)

    hx0, hy0, hx1, hy1 = zones["history"]
    hw, hh = hx1-hx0, hy1-hy0
    add("history-heading", "text", (hx0 + 18, hy0 + 10, hw - 36, 22),
        label="CPU  /  GPU    60 SEC LIVE HISTORY", color=accent, font=13 if compact else 15,
        align="center")
    graph = (hx0 + 22, hy0 + 42, hw - 44, hh - (94 if hh >= 185 else 62))
    for prefix, color, fill in (("cpu", accent, True), ("gpu", secondary, False)):
        add(f"{prefix}-history", "area_graph" if fill else "line_graph", graph,
            binding=f"{prefix}.usage", color=color, line_width=3,
            fill=fill, fill_color=color + "22", history_duration=60,
            scale_min=0, scale_max=100)
    if hh >= 185:
        for index, (key, binding, title, unit) in enumerate((
            ("package-power", "cpu.package_power", "CPU W", " W"),
            ("hotspot", "gpu.hotspot", "HOTSPOT", "°C"),
            ("fan", "gpu.fan_speed", "GPU FAN", " RPM"),
        )):
            x = hx0 + 22 + index * ((hw - 44) // 3)
            col = (hw - 44) // 3
            add(f"{key}-label", "text", (x, hy1 - 47, col - 8, 16), label=title,
                color=muted, font=10 if compact else 12)
            add(key, "sensor_value", (x, hy1 - 30, col - 8, 22), binding=binding,
                color=accent if index != 1 else secondary, font=15 if compact else 17,
                unit=unit, decimal_precision=0)

    for key, binding, color in (("ram", "memory.usage", accent), ("vram", "gpu.memory_usage", secondary)):
        x0, y0, x1, y1 = zones[key]
        w, h = x1-x0, y1-y0
        add(f"{key}-label", "text", (x0 + 16, y0 + 8, w - 32, 20), label=key.upper(),
            font=12 if compact else 14, color=muted)
        add(f"{key}-value", "sensor_value", (x0 + 16, y0 + 30, w - 32, max(30, h - 54)),
            binding=binding, unit="%", font=28 if compact else 32, color=color, decimal_precision=0)
        add(f"{key}-bar", "horizontal_bar", (x0 + 16, y1 - 17, w - 32, 5),
            binding=binding, color=color, track_color="#27343C", corner_radius=2,
            animation="smooth", animation_duration=0.5)

    x0, y0, x1, y1 = zones["fps"]
    w, h = x1-x0, y1-y0
    add("fps-label", "text", (x0 + 16, y0 + 7, w - 32, 20), label="FRAME RATE  /  FPS", color=muted,
        font=11 if compact else 13)
    add("fps-value", "fps", (x0 + 16, y0 + 28, w - 32, max(31, h - (58 if h >= 100 else 36))), binding="game.fps",
        color=accent, font=29 if compact else 33, decimal_precision=0)
    if h >= 100:
        add("frame-time", "sensor_value", (x0 + 16, y1 - 27, w - 32, 20), binding="game.frametime",
            color=muted, font=13, unit=" ms", decimal_precision=1)
    x0, y0, x1, y1 = zones["time"]
    w, h = x1-x0, y1-y0
    add("time-value", "clock", (x0 + 16, y0 + 7, w * .46, max(31, h - 17)), color=bright,
        font=28 if compact else 33, time_format="%H:%M")
    add("date-value", "date", (x0 + int(w * .57), y0 + 7, int(w * .38), max(31, h - 17)),
        color=muted, font=13 if compact else 16, date_format="%d.%m.%Y", align="right")
    return result


def generate() -> None:
    # The earlier procedural panel authoring helpers remain for older analysis
    # artifacts, but production generation must use the composed artwork path.
    # In particular, never regenerate the physically verified NEXUS baseline.
    from compose_premium_collection import compose

    compose()


if __name__ == "__main__":
    generate()
