"""Shared constants and helpers for ONI Sensor Studio."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PIL import Image
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
)

from ..sensor_theme import (
    SensorTheme,
)
from ..themes import theme_tokens

def _active_theme_tokens():
    app=QApplication.instance();return theme_tokens(app.property("oniThemeName") if app is not None else "ONI Blue")


FRIENDLY_ELEMENT_NAMES = {
    "text": "Text", "sensor_value": "Sensor Value", "sensor_label": "Sensor Label", "sensor_label_value": "Sensor Label + Value", "value_unit": "Value + Unit",
    "image": "Image", "icon": "Icon", "progress_bar": "Progress Bar",
    "horizontal_bar": "Horizontal Bar", "vertical_bar": "Vertical Bar",
    "ring_gauge": "Ring Gauge", "arc_gauge": "Arc Gauge",
    "line_graph": "Line Graph", "area_graph": "Area Graph", "progress_indicator": "Progress Indicator", "clock": "Clock", "date": "Date", "fps": "FPS", "frametime": "Frametime",
}

FRIENDLY_SENSOR_NAMES = {
    "cpu.temperature": "CPU Temperature", "cpu.usage": "CPU Usage",
    "cpu.clock": "CPU Clock", "cpu.package_power": "CPU Package Power",
    "gpu.temperature": "GPU Temperature", "gpu.hotspot": "GPU Hotspot",
    "gpu.usage": "GPU Usage", "gpu.clock": "GPU Clock",
    "gpu.memory_clock": "GPU Memory Clock", "gpu.memory_usage": "GPU Memory Usage",
    "gpu.memory_used": "GPU Memory Used", "gpu.memory_total": "GPU Memory Total",
    "gpu.power": "GPU Power", "gpu.fan_speed": "GPU Fan Speed",
    "memory.usage": "Memory Usage", "storage.temperature": "Storage Temperature",
    "network.download": "Network Download", "network.upload": "Network Upload",
    "game.fps": "Game FPS", "game.fps_1_low": "Game 1% Low FPS",
    "game.frametime": "Game Frametime", "cooling.fan_speed": "Cooling Fan Speed",
    "cooling.pump_speed": "Cooling Pump Speed",
}

SAMPLE_SENSOR_VALUES = {
    "cpu.model": "DEMONSTRATION CPU", "gpu.model": "DEMONSTRATION GPU",
    "cpu.temperature": 64.2, "cpu.usage": 57, "cpu.clock": 5125,
    "cpu.package_power": 121, "gpu.temperature": 70.5, "gpu.hotspot": 82,
    "gpu.usage": 76, "gpu.clock": 2670, "gpu.memory_clock": 10501,
    "gpu.memory_usage": 44, "gpu.memory_used": 10.6, "gpu.memory_total": 24,
    "gpu.power": 286, "gpu.fan_speed": 1480, "memory.usage": 62, "memory.total": 64,
    "storage.temperature": 43, "network.download": 84.3, "network.upload": 11.8,
    "game.fps": 142, "game.fps_1_low": 97, "game.frametime": 7.1,
    "cooling.fan_speed": 1180, "cooling.pump_speed": 2460,
}

SAMPLE_HISTORY = {
    "cpu.usage": [32, 45, 51, 68, 57],
    "gpu.usage": [48, 64, 72, 81, 76],
    "game.frametime": [8.2, 7.8, 9.4, 6.9, 7.1, 10.2, 7.4, 6.8, 7.1],
}

DISPLAY_LABELS = {
    "0416:5408": "Trofeo Vision 9.16 — 1920×462",
    "0416:5302": "Trofeo Vision 6.86 — 1280×480",
    "custom": "Custom canvas",
}


def _theme_signature(theme: SensorTheme) -> str:
    return json.dumps(theme.to_dict(), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


_MEDIA_FILTER = "Photos, GIFs and videos (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.mp4 *.m4v *.mov *.mkv *.webm *.avi)"


def _is_animated(path: Path) -> bool:
    try:
        with Image.open(path) as image:
            return getattr(image, "n_frames", 1) > 1
    except Exception:
        return False


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.stat().st_size == b.stat().st_size and hashlib.sha256(a.read_bytes()).digest() == hashlib.sha256(b.read_bytes()).digest()
    except OSError:
        return False


def _image_to_pixmap(image: Image.Image) -> QPixmap:
    rgb = image.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimage = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(qimage)
