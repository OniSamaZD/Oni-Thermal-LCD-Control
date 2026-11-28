"""Ready-made sensor components and "new project from media".

A component is a small, pre-styled group of elements (e.g. a CPU temperature card = panel + label + value)
inserted through SensorThemeDocument.insert_template, so it lands as one undoable, grouped step and can be
moved, restyled or ungrouped like anything else. Sizes scale with the canvas height, so the same component
reads well on the 6.86" (1280x480) and the 9.16" (1920x462) panels.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ..sensor_theme import ThemeElement

ACCENT = "#32B7E8"
PANEL = dict(background_color="#05070ACC", border_color=ACCENT, border_width=2, corner_radius=14)
TEXT = dict(text_color="#FFFFFF", alignment="center", vertical_alignment="middle")
MUTED = "#9FB3C8"


@dataclass(frozen=True)
class Component:
    key: str
    name: str
    description: str
    build: Callable[[float], list[dict]]   # unit (canvas-height based scale) -> element dicts at origin (0, 0)


def _el(element_id: str, name: str, kind: str, x: float, y: float, w: float, h: float, **values) -> dict:
    return ThemeElement(element_id, name, kind, round(x, 1), round(y, 1), round(w, 1), round(h, 1), **values).to_dict()


def _value_card(prefix: str, label: str, binding: str, unit: str, *, decimals: int = 0) -> Callable[[float], list[dict]]:
    def build(u: float) -> list[dict]:
        w, h = 210 * u, 118 * u
        return [
            _el(f"{prefix}-panel", f"{label} panel", "text", 0, 0, w, h, text="", **PANEL),
            _el(f"{prefix}-label", f"{label} label", "sensor_label", 0, 8 * u, w, 30 * u, sensor_binding=binding, text=label,
                font_size=max(9, round(18 * u)), text_color=MUTED, alignment="center"),
            _el(f"{prefix}-value", f"{label} value", "sensor_value", 0, 38 * u, w, 70 * u, sensor_binding=binding, unit=unit,
                decimal_precision=decimals, font_size=max(12, round(46 * u)), font_weight=700, **TEXT),
        ]
    return build


def _ring(prefix: str, label: str, binding: str) -> Callable[[float], list[dict]]:
    def build(u: float) -> list[dict]:
        s = 190 * u
        return [
            _el(f"{prefix}-ring", f"{label} ring", "ring_gauge", 0, 0, s, s, sensor_binding=binding, minimum=0, maximum=100,
                thickness=max(6, round(14 * u)), foreground_color=ACCENT, value_color=ACCENT, track_color="#16323F"),
            _el(f"{prefix}-value", f"{label} value", "sensor_value", s * .15, s * .32, s * .7, s * .26, sensor_binding=binding, unit="%", decimal_precision=0,
                font_size=max(12, round(38 * u)), font_weight=700, **TEXT),
            _el(f"{prefix}-label", f"{label} label", "text", s * .15, s * .6, s * .7, s * .14, text=label, font_size=max(9, round(16 * u)),
                text_color=MUTED, alignment="center"),
        ]
    return build


def _bars(u: float) -> list[dict]:
    w, h = 360 * u, 30 * u
    out = []
    for index, (key, label, binding) in enumerate((("cpu", "CPU", "cpu.usage"), ("gpu", "GPU", "gpu.usage"), ("ram", "RAM", "memory.usage"), ("vram", "VRAM", "gpu.memory_usage"))):
        y = index * (h + 12 * u)
        out.append(_el(f"bar-{key}-label", f"{label} label", "text", 0, y, 70 * u, h, text=label, font_size=max(9, round(17 * u)), text_color=MUTED, alignment="left", vertical_alignment="middle"))
        out.append(_el(f"bar-{key}", f"{label} bar", "progress_bar", 74 * u, y + h * .2, w - 160 * u, h * .6, sensor_binding=binding, minimum=0, maximum=100,
                       foreground_color=ACCENT, track_color="#16323F", corner_radius=round(h * .3)))
        out.append(_el(f"bar-{key}-value", f"{label} value", "sensor_value", w - 82 * u, y, 82 * u, h, sensor_binding=binding, unit="%", decimal_precision=0,
                       font_size=max(9, round(18 * u)), text_color="#FFFFFF", alignment="right", vertical_alignment="middle"))
    return out


def _clock(u: float) -> list[dict]:
    w = 230 * u
    return [
        _el("clock-panel", "Clock panel", "text", 0, 0, w, 108 * u, text="", **PANEL),
        _el("clock-time", "Time", "clock", 0, 8 * u, w, 62 * u, time_format="%H:%M", font_size=max(12, round(48 * u)), font_weight=700, **TEXT),
        _el("clock-date", "Date", "date", 0, 70 * u, w, 30 * u, date_format="%d.%m.%Y", font_size=max(9, round(17 * u)), text_color=MUTED, alignment="center"),
    ]


def _history(u: float) -> list[dict]:
    w, h = 420 * u, 150 * u
    return [
        _el("history-panel", "History panel", "text", 0, 0, w, h, text="", **PANEL),
        _el("history-title", "History title", "text", 12 * u, 6 * u, w - 24 * u, 26 * u, text="CPU / GPU · 60 s", font_size=max(9, round(15 * u)), text_color=MUTED, alignment="left"),
        _el("history-cpu", "CPU history", "area_graph", 12 * u, 34 * u, w - 24 * u, h - 46 * u, sensor_binding="cpu.usage", fill=True, fill_color="#32B7E833",
            foreground_color=ACCENT, value_color=ACCENT, line_width=3, history_duration=60, automatic_scale=False, scale_min=0, scale_max=100),
        _el("history-gpu", "GPU history", "line_graph", 12 * u, 34 * u, w - 24 * u, h - 46 * u, sensor_binding="gpu.usage", foreground_color="#B48CFF",
            value_color="#B48CFF", line_width=3, history_duration=60, automatic_scale=False, scale_min=0, scale_max=100),
    ]


def _fps(u: float) -> list[dict]:
    w = 210 * u
    return [
        _el("fps-panel", "FPS panel", "text", 0, 0, w, 118 * u, text="", **PANEL),
        _el("fps-value", "FPS", "fps", 0, 8 * u, w, 66 * u, sensor_binding="game.fps", unit=" FPS", decimal_precision=0, font_size=max(12, round(40 * u)), font_weight=700, **TEXT),
        _el("fps-frametime", "Frametime", "frametime", 0, 74 * u, w, 34 * u, sensor_binding="game.frametime", unit=" ms", decimal_precision=1,
            font_size=max(9, round(17 * u)), text_color=MUTED, alignment="center"),
    ]


COMPONENTS: dict[str, Component] = {item.key: item for item in (
    Component("cpu-temp", "CPU temperature card", "Panel with live CPU temperature", _value_card("cpu-temp", "CPU", "cpu.temperature", "°C")),
    Component("gpu-temp", "GPU temperature card", "Panel with live GPU temperature", _value_card("gpu-temp", "GPU", "gpu.temperature", "°C")),
    Component("cpu-clock", "CPU clock card", "Live CPU frequency", _value_card("cpu-clock", "CPU MHz", "cpu.clock", " MHz")),
    Component("gpu-clock", "GPU clock card", "Live GPU frequency", _value_card("gpu-clock", "GPU MHz", "gpu.clock", " MHz")),
    Component("cpu-ring", "CPU load ring", "Ring gauge with CPU usage", _ring("cpu-ring", "CPU LOAD", "cpu.usage")),
    Component("gpu-ring", "GPU load ring", "Ring gauge with GPU usage", _ring("gpu-ring", "GPU LOAD", "gpu.usage")),
    Component("usage-bars", "Usage bars", "CPU, GPU, RAM and VRAM usage bars", _bars),
    Component("fan", "Fan speed card", "Live fan speed", _value_card("fan", "FAN", "cooling.fan_speed", " RPM")),
    Component("fps", "FPS + frametime", "Game FPS with frametime", _fps),
    Component("history", "CPU/GPU history graph", "60 s usage history", _history),
    Component("clock", "Clock + date", "Time and date panel", _clock),
)}

# Laid out by new_project_from_media(): component key -> (x, y) as fractions of the canvas.
MEDIA_PROJECT_LAYOUT = (("cpu-temp", .02, .06), ("gpu-temp", .98, .06), ("clock", .5, .05), ("usage-bars", .02, .97), ("fps", .98, .97))


def component_unit(canvas_height: int) -> float:
    return max(.45, canvas_height / 480)


def component_template(key: str, canvas_height: int) -> dict[str, object]:
    component = COMPONENTS[key]
    return {"name": component.name, "elements": component.build(component_unit(canvas_height))}


def template_size(template: dict[str, object]) -> tuple[float, float]:
    elements = template["elements"]
    return (max(float(item["x"]) + float(item["width"]) for item in elements), max(float(item["y"]) + float(item["height"]) for item in elements))


def anchored_position(template: dict[str, object], canvas: tuple[int, int], fx: float, fy: float) -> tuple[float, float]:
    """Top-left for a template anchored at a canvas fraction (0 = left/top edge, .5 = centre, 1 = right/bottom edge)."""
    width, height = template_size(template)
    return (round((canvas[0] - width) * fx, 1), round((canvas[1] - height) * fy, 1))
