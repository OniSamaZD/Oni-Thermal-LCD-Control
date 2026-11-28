"""Measured mechanical openings and safe, relative telemetry placement.

The boxes below are dark *interiors* measured against the composed native
foreground artwork. They deliberately exclude illuminated metal borders.
"""

from __future__ import annotations

from dataclasses import dataclass

from thermalright_lcd.sensor_theme import ThemeElement


@dataclass(frozen=True)
class Zone:
    name: str
    bounds: tuple[int, int, int, int]
    padding: int
    alignment: str = "center"
    minimum_font: int = 12

    @property
    def interior(self) -> tuple[int, int, int, int]:
        x0, y0, x1, y1 = self.bounds
        p = self.padding
        return x0 + p, y0 + p, x1 - p, y1 - p

    def rect(self, left: float, top: float, right: float, bottom: float) -> tuple[int, int, int, int]:
        x0, y0, x1, y1 = self.interior
        width, height = x1 - x0, y1 - y0
        box = (round(x0 + width * left), round(y0 + height * top),
               round(x0 + width * right), round(y0 + height * bottom))
        if not (x0 <= box[0] < box[2] <= x1 and y0 <= box[1] < box[3] <= y1):
            raise ValueError(f"{self.name}: element escaped measured interior: {box}")
        return box


MATRIX_ZONES: dict[str, dict[str, Zone]] = {
    "686": {
        "cpu": Zone("cpu", (151, 60, 462, 192), 13, minimum_font=15),
        "gpu": Zone("gpu", (151, 274, 462, 399), 13, minimum_font=15),
        "history": Zone("history", (508, 174, 968, 294), 12, minimum_font=14),
        "ram": Zone("ram", (1040, 60, 1153, 119), 5),
        "vram": Zone("vram", (1040, 145, 1153, 203), 5),
        "fps": Zone("fps", (1040, 227, 1153, 291), 5),
        "time": Zone("time", (1040, 314, 1153, 377), 5),
    },
    "916": {
        "cpu": Zone("cpu", (134, 96, 400, 214), 12, minimum_font=15),
        "gpu": Zone("gpu", (134, 275, 400, 376), 11, minimum_font=15),
        "history": Zone("history", (563, 126, 1340, 331), 14, minimum_font=15),
        "ram": Zone("ram", (1556, 77, 1781, 132), 6),
        "vram": Zone("vram", (1556, 159, 1781, 217), 6),
        "fps": Zone("fps", (1556, 237, 1781, 303), 6),
        "time": Zone("time", (1556, 323, 1781, 392), 6),
    },
}


TITAN_ZONES: dict[str, dict[str, Zone]] = {
    "686": {
        "cpu": Zone("cpu", (72, 77, 278, 199), 10),
        "gpu": Zone("gpu", (72, 269, 278, 396), 10),
        "history": Zone("history", (346, 83, 936, 366), 14),
        "ram": Zone("ram", (1007, 82, 1194, 145), 6),
        "vram": Zone("vram", (1007, 168, 1194, 229), 6),
        "fps": Zone("fps", (1007, 252, 1194, 314), 6),
        "time": Zone("time", (1007, 337, 1194, 399), 6),
    },
    "916": {
        "cpu": Zone("cpu", (163, 107, 405, 208), 9),
        "gpu": Zone("gpu", (163, 257, 405, 357), 9),
        "history": Zone("history", (586, 143, 1333, 312), 13),
        "ram": Zone("ram", (1512, 97, 1753, 143), 5),
        "vram": Zone("vram", (1512, 168, 1753, 215), 5),
        "fps": Zone("fps", (1512, 242, 1753, 289), 5),
        "time": Zone("time", (1512, 313, 1753, 361), 5),
    },
}


REACTOR_ZONES: dict[str, dict[str, Zone]] = {
    "686": {
        "cpu": Zone("cpu", (137, 59, 414, 234), 10),
        "gpu": Zone("gpu", (864, 59, 1142, 234), 10),
        "ram": Zone("ram", (125, 341, 277, 416), 6),
        "vram": Zone("vram", (321, 341, 463, 416), 6),
        "fps": Zone("fps", (817, 341, 953, 416), 6),
        "time": Zone("time", (994, 341, 1144, 416), 6),
    },
    "916": {
        "cpu": Zone("cpu", (233, 132, 621, 307), 12),
        "gpu": Zone("gpu", (1293, 132, 1681, 307), 12),
        "ram": Zone("ram", (382, 391, 557, 433), 4),
        "vram": Zone("vram", (624, 391, 805, 433), 4),
        "fps": Zone("fps", (1121, 391, 1300, 433), 4),
        "time": Zone("time", (1370, 391, 1546, 433), 4),
    },
}


def reactor_elements(suffix: str, accent: str, secondary: str) -> list[ThemeElement]:
    """Two independent glass telemetry bays flank the unobscured reactor core."""
    zones = REACTOR_ZONES[suffix]
    compact = suffix == "686"
    output: list[ThemeElement] = []

    def add(key: str, kind: str, zone: Zone, fractions: tuple[float, float, float, float],
            *, binding: str = "", label: str = "", color: str = "#EAF6FF",
            font: int = 18, **extra: object) -> None:
        x0, y0, x1, y1 = zone.rect(*fractions)
        output.append(ThemeElement(
            id=key, name=key.replace("-", " ").title(), type=kind,
            x=x0, y=y0, width=x1-x0, height=y1-y0, z_index=10,
            sensor_binding=binding, text=label, font_family="Bahnschrift",
            font_size=font, font_weight=700 if kind != "text" else 600,
            text_color=color, value_color=color, foreground_color=color,
            background_color="transparent", border_color="transparent",
            alignment=zone.alignment, vertical_alignment="middle", padding=0,
            **extra,
        ))

    for prefix, color in (("cpu", accent), ("gpu", secondary)):
        zone = zones[prefix]
        add(f"{prefix}-label", "text", zone, (0, 0, 1, .16),
            label=prefix.upper(), color="#BDE9E7", font=16)
        add(f"{prefix}-temp", "sensor_value", zone, (.02, .18, .58, .48),
            binding=f"{prefix}.temperature", font=28 if compact else 34,
            unit="°C", decimal_precision=1)
        add(f"{prefix}-usage", "sensor_value", zone, (.60, .18, .98, .48),
            binding=f"{prefix}.usage", color=color, font=22 if compact else 27,
            unit="%", decimal_precision=0)
        add(f"{prefix}-clock", "sensor_value", zone, (0, .48, 1, .66),
            binding=f"{prefix}.clock", color="#CDE5E3", font=17 if compact else 20,
            unit=" MHz", decimal_precision=0)
        add(f"{prefix}-history", "line_graph", zone, (.06, .70, .94, .96),
            binding=f"{prefix}.usage", color=color, line_width=2,
            history_duration=60, scale_min=0, scale_max=100)

    for key, binding, color in (("ram", "memory.usage", accent),
                                ("vram", "gpu.memory_usage", secondary),
                                ("fps", "game.fps", accent)):
        zone = zones[key]
        add(f"{key}-label", "text", zone, (0, 0, 1, .36),
            label=key.upper(), color="#C3DFDA", font=12 if compact else 11)
        add(f"{key}-value", "fps" if key == "fps" else "sensor_value",
            zone, (0, .38, 1, 1), binding=binding, color=color,
            font=20 if compact else 18,
            unit=" " if key == "fps" else "%", decimal_precision=0)
    zone = zones["time"]
    add("time-value", "clock", zone, (0, 0, 1, .62),
        font=21 if compact else 18, time_format="%H:%M")
    add("date-value", "date", zone, (0, .62, 1, 1),
        color="#C2DCD8", font=11 if compact else 10, date_format="%d.%m.%Y")
    return output


def matrix_elements(suffix: str, accent: str, secondary: str) -> list[ThemeElement]:
    return zone_elements(MATRIX_ZONES[suffix], suffix, accent, secondary)


def titan_elements(suffix: str, accent: str, secondary: str) -> list[ThemeElement]:
    return zone_elements(TITAN_ZONES[suffix], suffix, accent, secondary)


def zone_elements(zones: dict[str, Zone], suffix: str, accent: str,
                  secondary: str) -> list[ThemeElement]:
    compact = suffix == "686"
    output: list[ThemeElement] = []

    def add(key: str, kind: str, zone: Zone, fractions: tuple[float, float, float, float],
            *, binding: str = "", label: str = "", color: str = "#EAF6FF",
            font: int = 18, **extra: object) -> None:
        x0, y0, x1, y1 = zone.rect(*fractions)
        if font < zone.minimum_font and kind in {"text", "sensor_value", "fps"}:
            raise ValueError(f"{zone.name}: font {font} below readable minimum")
        output.append(ThemeElement(
            id=key, name=key.replace("-", " ").title(), type=kind,
            x=x0, y=y0, width=x1-x0, height=y1-y0, z_index=10,
            sensor_binding=binding, text=label, font_family="Bahnschrift",
            font_size=font, font_weight=700 if kind != "text" else 600,
            text_color=color, value_color=color, foreground_color=color,
            background_color="transparent", border_color="transparent",
            alignment=zone.alignment, vertical_alignment="middle", padding=0,
            **extra,
        ))

    for prefix, color in (("cpu", accent), ("gpu", secondary)):
        zone = zones[prefix]
        add(f"{prefix}-label", "text", zone, (0, 0, 1, .20),
            label=prefix.upper(), color="#B8D9C8", font=16)
        add(f"{prefix}-temp", "sensor_value", zone, (.02, .26, .56, .61),
            binding=f"{prefix}.temperature", font=29 if compact else 31,
            unit="°C", decimal_precision=1)
        add(f"{prefix}-usage", "sensor_value", zone, (.58, .26, .98, .61),
            binding=f"{prefix}.usage", color=color, font=23 if compact else 25,
            unit="%", decimal_precision=0)
        add(f"{prefix}-clock", "sensor_value", zone, (.06, .66, .94, .89),
            binding=f"{prefix}.clock", color="#D9ECE2", font=18,
            unit=" MHz", decimal_precision=0)
        add(f"{prefix}-load", "horizontal_bar", zone, (.06, .94, .94, .98),
            binding=f"{prefix}.usage", color=color, track_color="#173325",
            corner_radius=1, animation="smooth", animation_duration=.5)

    graph = zones["history"]
    add("history-title", "text", graph, (0, 0, 1, .23),
        label="CPU / GPU  ·  LIVE HISTORY", color="#C9E5D6",
        font=15 if compact else 17)
    for prefix, color in (("cpu", accent), ("gpu", secondary)):
        add(f"{prefix}-history", "line_graph", graph, (.02, .31, .98, .95),
            binding=f"{prefix}.usage", color=color, line_width=2 if compact else 3,
            history_duration=60, scale_min=0, scale_max=100)

    for key, binding, color in (("ram", "memory.usage", accent),
                                ("vram", "gpu.memory_usage", secondary),
                                ("fps", "game.fps", accent)):
        zone = zones[key]
        add(f"{key}-label", "text", zone, (0, 0, 1, .36),
            label=key.upper(), color="#C9DBD0", font=12 if compact else 14)
        add(f"{key}-value", "fps" if key == "fps" else "sensor_value",
            zone, (0, .38, 1, .98), binding=binding, color=color,
            font=20 if compact else 23,
            unit=" " if key == "fps" else "%", decimal_precision=0)

    clock = zones["time"]
    add("time-value", "clock", clock, (0, .04, 1, .61),
        font=21 if compact else 24, time_format="%H:%M")
    add("date-value", "date", clock, (0, .64, 1, .98),
        color="#BED1C4", font=11 if compact else 12,
        date_format="%d.%m.%Y")
    return output
