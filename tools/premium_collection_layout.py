"""Art-directed telemetry coordinates for the nine mechanical ONI families.

Coordinates identify dark *interiors* in the native compositions, not the
outer extent of a decorative panel. All values remain live theme elements.
"""

from __future__ import annotations

from thermalright_lcd.sensor_theme import ThemeElement

# Regions are (left, top, right, bottom), in native output pixels.
REGIONS = {
    "reactor": {
        "916": {"cpu": (250, 129, 610, 231), "gpu": (1300, 122, 1660, 308),
                "history": (275, 240, 590, 306), "ram": (320, 376, 500, 429),
                "vram": (610, 376, 780, 429), "fps": (1150, 376, 1325, 429),
                "time": (1430, 376, 1610, 429)},
        "686": {"cpu": (155, 128, 402, 223), "gpu": (880, 91, 1125, 225),
                "history": (160, 58, 400, 121), "ram": (125, 352, 292, 427),
                "vram": (325, 352, 465, 427), "fps": (818, 352, 962, 427),
                "time": (995, 352, 1155, 427)},
    },
    "titan": {
        "916": {"cpu": (105, 130, 435, 210), "gpu": (105, 253, 435, 335),
                "history": (575, 126, 1340, 335), "ram": (1530, 128, 1780, 176),
                "vram": (1530, 193, 1780, 241), "fps": (1530, 258, 1780, 306),
                "time": (1530, 323, 1780, 371)},
        "686": {"cpu": (72, 103, 264, 207), "gpu": (72, 272, 264, 375),
                "history": (350, 105, 920, 362), "ram": (1012, 91, 1205, 154),
                "vram": (1012, 176, 1205, 239), "fps": (1012, 261, 1205, 324),
                "time": (1012, 346, 1205, 409)},
    },
    "phantom-x": {
        "916": {"cpu": (150, 157, 410, 280), "gpu": (548, 165, 790, 280),
                "history": (1070, 155, 1755, 265), "ram": (1080, 305, 1190, 350),
                "vram": (1220, 305, 1330, 350), "fps": (1370, 305, 1480, 350),
                "time": (1520, 305, 1675, 350)},
        "686": {"cpu": (93, 148, 295, 318), "gpu": (315, 148, 485, 318),
                "history": (640, 158, 1140, 278), "ram": (155, 365, 325, 437),
                "vram": (435, 365, 600, 437), "fps": (730, 365, 895, 437),
                "time": (980, 365, 1145, 437)},
    },
    "inferno": {
        "916": {"cpu": (270, 95, 730, 185), "gpu": (1030, 95, 1530, 185),
                "history": (620, 210, 1270, 280), "ram": (320, 347, 545, 407),
                "vram": (645, 347, 865, 407), "fps": (1080, 347, 1295, 407),
                "time": (1425, 347, 1635, 407)},
        "686": {"cpu": (160, 132, 390, 232), "gpu": (890, 132, 1120, 232),
                "history": (305, 282, 975, 334), "ram": (170, 371, 340, 428),
                "vram": (405, 371, 575, 428), "fps": (705, 371, 875, 428),
                "time": (940, 371, 1110, 428)},
    },
    "quantum": {
        "916": {"cpu": (465, 111, 740, 207), "gpu": (1180, 111, 1455, 207),
                "history": (625, 221, 1295, 317), "ram": (95, 374, 325, 426),
                "vram": (1540, 374, 1770, 426), "fps": (370, 374, 600, 426),
                "time": (1320, 374, 1500, 426)},
        "686": {"cpu": (340, 112, 540, 208), "gpu": (740, 112, 940, 208),
                "history": (365, 220, 915, 312), "ram": (98, 377, 288, 425),
                "vram": (758, 377, 948, 425), "fps": (300, 377, 490, 425),
                "time": (970, 377, 1160, 425)},
    },
    "nebula": {
        "916": {"cpu": (75, 160, 350, 320), "gpu": (1570, 160, 1845, 320),
                "history": (510, 220, 1410, 332), "ram": (400, 50, 620, 108),
                "vram": (700, 50, 920, 108), "fps": (1020, 50, 1230, 108),
                "time": (1320, 50, 1530, 108)},
        "686": {"cpu": (55, 150, 270, 340), "gpu": (1010, 150, 1225, 340),
                "history": (330, 225, 950, 335), "ram": (365, 54, 475, 111),
                "vram": (510, 54, 620, 111), "fps": (655, 54, 765, 111),
                "time": (800, 54, 920, 111)},
    },
    "overdrive": {
        "916": {"cpu": (95, 125, 430, 330), "gpu": (615, 125, 950, 330),
                "history": (1125, 160, 1770, 278), "ram": (990, 315, 1170, 371),
                "vram": (1215, 315, 1395, 371), "fps": (1440, 315, 1600, 371),
                "time": (1660, 315, 1830, 371)},
        "686": {"cpu": (67, 124, 305, 318), "gpu": (370, 124, 625, 318),
                "history": (755, 150, 1180, 280), "ram": (115, 358, 285, 417),
                "vram": (350, 358, 520, 417), "fps": (755, 358, 925, 417),
                "time": (990, 358, 1160, 417)},
    },
    "matrix-core": {
        "916": {"cpu": (105, 120, 445, 210), "gpu": (105, 257, 445, 347),
                "history": (610, 162, 1440, 328), "ram": (1600, 119, 1810, 167),
                "vram": (1600, 183, 1810, 231), "fps": (1600, 247, 1810, 295),
                "time": (1600, 311, 1810, 359)},
        "686": {"cpu": (90, 112, 354, 207), "gpu": (90, 262, 354, 357),
                "history": (485, 176, 948, 319), "ram": (1052, 107, 1220, 165),
                "vram": (1052, 184, 1220, 242), "fps": (1052, 261, 1220, 319),
                "time": (1052, 338, 1220, 396)},
    },
    "apex": {
        "916": {"cpu": (115, 141, 425, 318), "gpu": (1495, 141, 1805, 318),
                "history": (705, 143, 1215, 300), "ram": (425, 321, 605, 379),
                "vram": (720, 321, 900, 379), "fps": (1020, 321, 1200, 379),
                "time": (1315, 321, 1495, 379)},
        "686": {"cpu": (75, 153, 340, 325), "gpu": (940, 153, 1205, 325),
                "history": (455, 151, 825, 302), "ram": (345, 331, 425, 400),
                "vram": (475, 331, 555, 400), "fps": (725, 331, 805, 400),
                "time": (850, 331, 940, 400)},
    },
}


def elements(slug: str, suffix: str, accent: str, secondary: str) -> list[ThemeElement]:
    if slug in {"matrix-core", "titan", "reactor"}:
        from premium_zone_layout import matrix_elements, titan_elements, reactor_elements

        return {"matrix-core": matrix_elements, "titan": titan_elements,
                "reactor": reactor_elements}[slug](suffix, accent, secondary)
    regions = REGIONS[slug][suffix]
    compact = suffix == "686"
    out: list[ThemeElement] = []

    def add(key: str, kind: str, box: tuple[int, int, int, int], *, binding: str = "",
            label: str = "", color: str = "#EAF6FF", font: int = 20,
            alignment: str = "center", **extra: object) -> None:
        x0, y0, x1, y1 = box
        out.append(ThemeElement(
            id=key, name=key.replace("-", " ").title(), type=kind,
            x=x0, y=y0, width=x1-x0, height=y1-y0, z_index=10,
            sensor_binding=binding, text=label, font_family="Bahnschrift",
            font_size=font, font_weight=700 if kind != "text" else 600,
            text_color=color, value_color=color, foreground_color=color,
            background_color="transparent", border_color="transparent",
            alignment=alignment, vertical_alignment="middle", padding=0, **extra,
        ))

    labels = {"reactor": "REACTOR CORE", "titan": "TITAN ARMOR",
              "phantom-x": "PHANTOM X", "inferno": "INFERNO ENGINE",
              "quantum": "QUANTUM LAB", "nebula": "NEBULA BRIDGE",
              "overdrive": "OVERDRIVE", "matrix-core": "MATRIX CORE", "apex": "APEX PRECISION"}
    add("family-title", "text", (22, 13, 420 if not compact else 310, 39),
        label=f"ONI / {labels[slug]}", color=accent, font=20 if not compact else 17,
        alignment="left")

    radial = slug in {"phantom-x", "nebula", "overdrive", "apex"} and not (slug == "phantom-x" and not compact)
    for prefix, color in (("cpu", accent), ("gpu", secondary)):
        x0, y0, x1, y1 = regions[prefix]
        width, height = x1-x0, y1-y0
        tiny = height < 120 or width < 210
        if radial and not tiny:
            diameter = min(height-8, width * 2 // 3)
            gx = x0 + (width-diameter)//2 if width < 265 else x0+4
            gy = y0 + (height-diameter)//2
            add(f"{prefix}-gauge", "arc_gauge", (gx, gy, gx+diameter, gy+diameter),
                binding=f"{prefix}.usage", color=color, thickness=5 if compact else 7,
                track_color="#21313A", start_angle=140, end_angle=400,
                animation="smooth", animation_duration=.5)
            add(f"{prefix}-temp", "sensor_value",
                (gx+15, gy+diameter//3, gx+diameter-15, gy+diameter*2//3),
                binding=f"{prefix}.temperature", color="#F6FAFF",
                font=25 if compact else 32, unit="°C", decimal_precision=1)
            if width >= 265:
                add(f"{prefix}-usage", "sensor_value", (gx+diameter+5, y0+18, x1-6, y0+51),
                    binding=f"{prefix}.usage", color=color, font=22 if compact else 27,
                    unit="%", decimal_precision=0)
                add(f"{prefix}-clock", "sensor_value", (gx+diameter+5, y1-40, x1-6, y1-11),
                    binding=f"{prefix}.clock", color="#D7E4E9", font=15 if compact else 19,
                    unit=" MHz", decimal_precision=0)
            else:
                add(f"{prefix}-usage", "sensor_value", (x0+4, y1-41, x1-4, y1-23),
                    binding=f"{prefix}.usage", color=color, font=18, unit="%", decimal_precision=0)
                add(f"{prefix}-clock", "sensor_value", (x0+4, y1-22, x1-4, y1-5),
                    binding=f"{prefix}.clock", color="#D7E4E9", font=12,
                    unit=" MHz", decimal_precision=0)
        elif width < 185:
            add(f"{prefix}-temp", "sensor_value", (x0+4, y0+2, x1-4, y0+43),
                binding=f"{prefix}.temperature", color="#F6FAFF",
                font=26, unit="°C", decimal_precision=1)
            add(f"{prefix}-usage", "sensor_value", (x0+4, y0+43, x1-4, y0+75),
                binding=f"{prefix}.usage", color=color, font=20,
                unit="%", decimal_precision=0)
            add(f"{prefix}-clock", "sensor_value", (x0+4, y0+77, x1-4, y1-3),
                binding=f"{prefix}.clock", color="#D5E3E8", font=15,
                unit=" MHz", decimal_precision=0)
        else:
            add(f"{prefix}-temp", "sensor_value", (x0+6, y0+4, x0+width*55//100, y0+height*58//100),
                binding=f"{prefix}.temperature", color="#F6FAFF",
                font=24 if compact else 31, unit="°C", decimal_precision=1)
            add(f"{prefix}-usage", "sensor_value", (x0+width*57//100, y0+4, x1-6, y0+height*58//100),
                binding=f"{prefix}.usage", color=color, font=20 if compact else 24,
                unit="%", decimal_precision=0)
            add(f"{prefix}-clock", "sensor_value", (x0+6, y0+height*60//100, x1-6, y1-4),
                binding=f"{prefix}.clock", color="#D5E3E8", font=15 if compact else 18,
                unit=" MHz", decimal_precision=0)
            add(f"{prefix}-load", "horizontal_bar", (x0+6, y1-8, x1-6, y1-4),
                binding=f"{prefix}.usage", color=color, track_color="#203038",
                corner_radius=2, animation="smooth", animation_duration=.5)

    hx0, hy0, hx1, hy1 = regions["history"]
    add("history-title", "text", (hx0, hy0, hx1, min(hy1, hy0+24)),
        label="CPU / GPU  ·  LIVE HISTORY", color="#C7D9E4",
        font=14 if compact else 16)
    graph_top = hy0+26
    if hy1-graph_top > 20:
        for prefix, color in (("cpu", accent), ("gpu", secondary)):
            add(f"{prefix}-history", "line_graph", (hx0+5, graph_top, hx1-5, hy1-4),
                binding=f"{prefix}.usage", color=color, line_width=2 if compact else 3,
                history_duration=60, scale_min=0, scale_max=100)

    for key, binding, color in (("ram", "memory.usage", accent),
                                ("vram", "gpu.memory_usage", secondary),
                                ("fps", "game.fps", accent)):
        x0, y0, x1, y1 = regions[key]
        h = y1-y0
        add(f"{key}-label", "text", (x0+2, y0, x1-2, y0+min(19, h//3)),
            label=key.upper(), color="#C1D1DB", font=13 if compact else 15)
        add(f"{key}-value", "fps" if key == "fps" else "sensor_value",
            (x0+2, y0+min(19, h//3), x1-2, y1-3), binding=binding,
            color=color, font=19 if compact else 23,
            unit=" " if key == "fps" else "%", decimal_precision=0)
    x0, y0, x1, y1 = regions["time"]
    h = y1-y0
    add("time-value", "clock", (x0+2, y0+2, x1-2, y0+h*63//100),
        font=20 if compact else 24, time_format="%H:%M")
    add("date-value", "date", (x0+2, y0+h*65//100, x1-2, y1-2),
        color="#B8CAD5", font=10 if compact else 12,
        date_format="%d.%m.%Y")
    return out
