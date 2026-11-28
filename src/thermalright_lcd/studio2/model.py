"""Studio 2 document model: one LCD-sized canvas, a background and an ordered list of layers (bottom first).

Documents are plain JSON-compatible dicts normalised by `normalize_document`, so an imported file can never carry
unknown types, out-of-range numbers or unsafe asset paths into the renderer.
"""
from __future__ import annotations

from copy import deepcopy
import re
import uuid

FORMAT = "oni-studio2"
SCHEMA_VERSION = 1
CANVAS = {"0416:5408": (1920, 462), "0416:5302": (1280, 480)}
DISPLAY_NAMES = {"0416:5408": '9.16" (1920×462)', "0416:5302": '6.86" (1280×480)'}
MAX_LAYERS = 256
ROTATIONS = (0, 90, 180, 270)

# The live sensors a layer can bind to (the same logical keys the sensor resolver understands).
SENSORS = {
    "cpu.temperature": ("CPU Temp", "°C", 0, 100), "cpu.usage": ("CPU Load", "%", 0, 100), "cpu.clock": ("CPU Clock", " MHz", 0, 6000),
    "cpu.package_power": ("CPU Power", " W", 0, 300), "gpu.temperature": ("GPU Temp", "°C", 0, 100), "gpu.hotspot": ("GPU Hotspot", "°C", 0, 110),
    "gpu.usage": ("GPU Load", "%", 0, 100), "gpu.clock": ("GPU Clock", " MHz", 0, 3500), "gpu.memory_usage": ("VRAM", "%", 0, 100),
    "gpu.power": ("GPU Power", " W", 0, 600), "gpu.fan_speed": ("GPU Fan", " RPM", 0, 4000), "memory.usage": ("RAM", "%", 0, 100),
    "storage.temperature": ("SSD Temp", "°C", 0, 90), "network.download": ("Download", "", 0, 1000), "network.upload": ("Upload", "", 0, 1000),
    "game.fps": ("FPS", "", 0, 240), "game.frametime": ("Frametime", " ms", 0, 50), "cooling.fan_speed": ("Fan", " RPM", 0, 3000),
    "cooling.pump_speed": ("Pump", " RPM", 0, 4000),
}

_QUALIFIED = re.compile(r"^[A-Za-z][A-Za-z0-9 ._-]{0,40}:[^\x00-\x1f]{1,160}$")   # a provider sensor, e.g. "HWiNFO:<id>"


def valid_binding(value) -> bool:
    return isinstance(value, str) and (value in SENSORS or bool(_QUALIFIED.match(value)))


def sensor_meta(binding: str) -> tuple[str, str, float, float]:
    """(label, unit, typical min, typical max); provider sensors use their own name and unit."""
    if binding in SENSORS:
        return SENSORS[binding]
    return (binding.split(":", 1)[-1][-28:], "", 0, 100)


LAYER_TYPES = ("text", "time", "date", "sensor", "duo", "ring", "gauge", "bar", "graph", "image", "shape")
ANIMATIONS = ("none", "fly_in", "fade", "pulse", "scroll", "float")
FITS = ("fill", "fit", "stretch", "center")
MASKS = ("none", "rounded", "circle")
SHAPES = ("rect", "ellipse", "line")
ALIGN = ("left", "center", "right")
TIME_FORMATS = ("HH:mm", "HH:mm:ss", "hh:mm AP", "hh:mm:ss AP")
DATE_FORMATS = ("dd.MM.yyyy", "dddd, d MMMM", "yyyy-MM-dd", "ddd dd MMM", "MM/dd/yyyy")

_HEX = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")
_ASSET = re.compile(r"^assets/[A-Za-z0-9._-]{1,80}$")

COMMON = {"id": "", "type": "text", "name": "", "x": 40, "y": 40, "w": 300, "h": 90, "rotation": 0.0, "opacity": 1.0,
          "visible": True, "locked": False, "shadow": False, "shadow_color": "#000000b4", "glow": False,
          "glow_color": "#7cc8ffcc", "animation": "none", "anim_speed": 1.0}
TYPE_DEFAULTS = {
    "text": {"text": "ONI", "font": "Segoe UI", "size": 48, "bold": True, "italic": False, "color": "#ffffff",
             "align": "left", "outline": 0, "outline_color": "#000000"},
    "time": {"format": "HH:mm", "font": "Segoe UI", "size": 64, "bold": True, "italic": False, "color": "#ffffff",
             "align": "left", "outline": 0, "outline_color": "#000000"},
    "date": {"format": "dd.MM.yyyy", "font": "Segoe UI", "size": 30, "bold": False, "italic": False, "color": "#d8e6ff",
             "align": "left", "outline": 0, "outline_color": "#000000"},
    "sensor": {"binding": "cpu.temperature", "label": "", "show_label": True, "unit": "", "decimals": 0, "font": "Segoe UI",
               "size": 44, "label_size": 18, "bold": True, "italic": False, "color": "#ffffff", "label_color": "#9fb7ff",
               "align": "left", "warn": 0.0, "warn_color": "#ffc04d", "critical": 0.0, "critical_color": "#ff4d6a",
               "outline": 0, "outline_color": "#000000"},
    "duo": {"binding": "cpu.temperature", "binding2": "gpu.temperature", "label": "", "label2": "", "decimals": 0,
            "font": "Segoe UI", "size": 36, "label_size": 16, "bold": True, "italic": False, "color": "#ffffff",
            "label_color": "#9fb7ff", "divider_color": "#ffffff55", "outline": 0, "outline_color": "#000000"},
    "ring": {"binding": "cpu.usage", "min": 0.0, "max": 100.0, "thickness": 14, "start": 225.0, "sweep": 270.0,
             "color": "#45d0ff", "color2": "#c45bff", "track": "#ffffff26", "show_value": True, "show_label": True,
             "label": "", "decimals": 0, "font": "Segoe UI", "size": 30, "text_color": "#ffffff", "unit": ""},
    "gauge": {"binding": "cpu.usage", "min": 0.0, "max": 100.0, "start": 225.0, "sweep": 270.0, "ticks": 10,
              "color": "#45d0ff", "color2": "#ff4d6a", "face": "#0b0f1dcc", "tick_color": "#ffffffaa", "needle": "#ff5fc0",
              "show_value": True, "show_label": True, "label": "", "decimals": 0, "font": "Segoe UI", "size": 26,
              "text_color": "#ffffff", "unit": ""},
    "bar": {"binding": "gpu.usage", "min": 0.0, "max": 100.0, "vertical": False, "color": "#45d0ff", "color2": "#c45bff",
            "track": "#ffffff26", "radius": 8, "segments": 0},
    "graph": {"binding": "cpu.usage", "min": 0.0, "max": 100.0, "seconds": 60.0, "color": "#45d0ff", "fill": True,
              "fill_color": "#45d0ff40", "line_width": 3, "auto_scale": False, "grid": False},
    "image": {"asset": "", "fit": "fill", "mask": "none", "radius": 24, "pixelate": 0},
    "shape": {"shape": "rect", "fill": "#00000080", "stroke": "#ffffff40", "stroke_width": 0, "radius": 16},
}
BACKGROUND = {"kind": "color", "color": "#0b0f1d", "color2": "#24124a", "angle": 0.0, "asset": "", "fit": "fill",
              "loop": True, "blur": 0, "dim": 0.0, "pixelate": 0}
KINDS = ("color", "gradient", "image", "video")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _num(value, default, lo, hi, cast=float):
    try:
        v = cast(value)
    except (TypeError, ValueError):
        return default
    if v != v:  # NaN
        return default
    return max(lo, min(hi, v))


def _color(value, default):
    return value if isinstance(value, str) and _HEX.match(value) else default


def _text(value, default, limit=400):
    return value[:limit] if isinstance(value, str) else default


def _choice(value, options, default):
    return value if value in options else default


def _asset(value):
    return value if isinstance(value, str) and _ASSET.match(value) and ".." not in value else ""


def _bool(value, default):
    return value if isinstance(value, bool) else default


def _apply_fields(raw: dict, defaults: dict, out: dict, canvas_edge: int) -> None:
    for key, default in defaults.items():
        value = raw.get(key, default)
        if key in {"id", "type"}:
            continue
        if isinstance(default, bool):
            out[key] = _bool(value, default)
        elif key in {"x", "y"}:
            out[key] = _num(value, default, -canvas_edge, 2 * canvas_edge, int)
        elif key in {"w", "h"}:
            out[key] = _num(value, default, 4, 2 * canvas_edge, int)
        elif key in {"size", "label_size"}:
            out[key] = _num(value, default, 4, 600, int)
        elif key in {"outline", "thickness", "line_width", "stroke_width", "radius", "segments", "decimals", "blur", "pixelate", "ticks"}:
            out[key] = _num(value, default, 0, 200 if key != "decimals" else 4, int)
        elif key == "rotation":
            out[key] = _num(value, default, -360.0, 360.0)
        elif key == "opacity":
            out[key] = _num(value, default, 0.0, 1.0)
        elif key == "anim_speed":
            out[key] = _num(value, default, 0.1, 10.0)
        elif key in {"min", "max", "warn", "critical"}:
            out[key] = _num(value, default, -1e9, 1e9)
        elif key in {"start", "sweep", "angle"}:
            out[key] = _num(value, default, -360.0, 360.0)
        elif key == "seconds":
            out[key] = _num(value, default, 5.0, 3600.0)
        elif key == "dim":
            out[key] = _num(value, default, 0.0, 0.95)
        elif isinstance(default, str) and default.startswith("#") or key.endswith("color") or key in {"color", "color2", "track", "fill", "stroke"}:
            out[key] = _color(value, default)
        elif key in {"binding", "binding2"}:
            out[key] = value if valid_binding(value) else default
        elif key == "asset":
            out[key] = _asset(value)
        elif key == "animation":
            out[key] = _choice(value, ANIMATIONS, default)
        elif key == "align":
            out[key] = _choice(value, ALIGN, default)
        elif key == "fit":
            out[key] = _choice(value, FITS, default)
        elif key == "mask":
            out[key] = _choice(value, MASKS, default)
        elif key == "shape":
            out[key] = _choice(value, SHAPES, default)
        elif key == "kind":
            out[key] = _choice(value, KINDS, default)
        elif key == "format":
            out[key] = _text(value, default, 40)
        elif key == "font":
            out[key] = _text(value, default, 80)
        else:
            out[key] = _text(value, default)


def normalize_layer(raw: dict, canvas_edge: int = 1920) -> dict | None:
    if not isinstance(raw, dict) or raw.get("type") not in LAYER_TYPES:
        return None
    kind = raw["type"]; out = {"id": raw["id"] if isinstance(raw.get("id"), str) and re.fullmatch(r"[a-z0-9]{1,24}", raw["id"]) else new_id(), "type": kind}
    _apply_fields(raw, COMMON, out, canvas_edge)
    _apply_fields(raw, TYPE_DEFAULTS[kind], out, canvas_edge)
    if not out["name"]:
        out["name"] = default_name(out)
    return out


def default_name(layer: dict) -> str:
    kind = layer["type"]
    if kind in {"sensor", "ring", "gauge", "bar", "graph"}:
        return f"{sensor_meta(layer['binding'])[0]} {kind}"
    if kind == "duo":
        return f"{sensor_meta(layer['binding'])[0]} + {sensor_meta(layer['binding2'])[0]}"
    return {"text": "Text", "time": "Time", "date": "Date", "image": "Image", "shape": "Shape"}[kind]


def new_layer(kind: str, canvas: tuple[int, int], **overrides) -> dict:
    sizes = {"text": (360, 90), "time": (300, 90), "date": (360, 50), "sensor": (260, 110), "duo": (420, 110),
             "ring": (180, 180), "gauge": (200, 200), "bar": (420, 28), "graph": (480, 140), "image": (300, 300), "shape": (360, 200)}
    w, h = sizes[kind]; w = min(w, canvas[0]); h = min(h, canvas[1])
    raw = {"type": kind, "x": (canvas[0] - w) // 2, "y": (canvas[1] - h) // 2, "w": w, "h": h}
    raw.update(overrides)
    return normalize_layer(raw, max(canvas))


def new_document(display: str = "0416:5408", name: str = "New Studio 2 theme") -> dict:
    return normalize_document({"name": name, "display": display, "background": dict(BACKGROUND), "layers": []})


def normalize_document(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("document must be an object")
    display = raw.get("display") if raw.get("display") in CANVAS else "0416:5408"
    edge = max(CANVAS[display])
    background = {}
    _apply_fields(raw.get("background") if isinstance(raw.get("background"), dict) else {}, BACKGROUND, background, edge)
    layers = [layer for layer in (normalize_layer(item, edge) for item in (raw.get("layers") or [])[:MAX_LAYERS]) if layer]
    seen = set()
    for layer in layers:   # ids must be unique for selection / undo
        while layer["id"] in seen:
            layer["id"] = new_id()
        seen.add(layer["id"])
    doc_id = raw.get("id") if isinstance(raw.get("id"), str) and re.fullmatch(r"[a-z0-9]{6,32}", raw["id"]) else new_id()
    return {"format": FORMAT, "schema": SCHEMA_VERSION, "id": doc_id, "name": _text(raw.get("name"), "Untitled", 80) or "Untitled",
            "display": display, "rotation": _choice(raw.get("rotation"), ROTATIONS, 0), "fps": _choice(raw.get("fps"), (1, 2, 5, 10, 15, 30), 10),
            "background": background, "layers": layers}


def design_size(doc: dict) -> tuple[int, int]:
    """The size the user designs at: the panel size, swapped for portrait rotations."""
    w, h = CANVAS[doc["display"]]
    return (h, w) if doc["rotation"] in (90, 270) else (w, h)


def asset_references(doc: dict) -> set[str]:
    refs = {doc["background"]["asset"]} if doc["background"]["asset"] else set()
    refs.update(layer["asset"] for layer in doc["layers"] if layer["type"] == "image" and layer["asset"])
    return refs


class Studio2Theme:
    """Adapter that lets the existing per-display sensor theme runtime drive a Studio 2 document (engine protocol)."""
    engine = "studio2"

    def __init__(self, doc: dict) -> None:
        self.doc = normalize_document(deepcopy(doc))
        self.id = "studio2:" + self.doc["id"]
        self.name = self.doc["name"]
        bg = self.doc["background"]
        # A video background plays through the media pipeline; the layers are composited on top (same as sensor themes).
        self.background_media = bg["asset"] if bg["kind"] == "video" else ""
        self.background_fit = {"fill": "cover", "fit": "contain", "stretch": "stretch", "center": "center"}[bg["fit"]]
        self.background_media_loop = bool(bg["loop"])
        self.elements = ()   # the classic engine's element list is empty for Studio 2 documents

    def clone(self) -> "Studio2Theme":
        return Studio2Theme(self.doc)

    def visible_layers(self):
        return [layer for layer in self.doc["layers"] if layer["visible"]]

    def bindings(self) -> tuple[str, ...]:
        keys = set()
        for layer in self.visible_layers():
            if layer["type"] in {"sensor", "duo", "ring", "gauge", "bar", "graph"}:
                keys.add(layer["binding"])
            if layer["type"] == "duo":
                keys.add(layer["binding2"])
        return tuple(sorted(keys))

    def history_durations(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for layer in self.visible_layers():
            if layer["type"] == "graph":
                out[layer["binding"]] = max(out.get(layer["binding"], 0.0), float(layer["seconds"]))
        return out

    def has_time(self) -> bool:
        return any(layer["type"] in {"time", "date"} for layer in self.visible_layers())

    def has_animation(self) -> bool:
        return any(layer["animation"] != "none" for layer in self.visible_layers())

    def needs_live_updates(self) -> bool:
        return bool(self.bindings()) or self.has_time() or self.has_animation()

    def create_renderer(self):
        from .render import Studio2Renderer
        return Studio2Renderer()
