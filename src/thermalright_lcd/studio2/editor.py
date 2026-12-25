"""Studio 2 editor page: library, canvas with direct manipulation, layer list, property inspector, LCD output.

Everything the user edits is a Studio 2 document (model.py); the canvas draws it with the same renderer the LCD uses,
so the preview is exactly what the panel shows.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import re
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog,
                               QFontComboBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
                               QMenu, QSpinBox, QSplitter, QToolButton, QVBoxLayout, QWidget)

from . import model
from .model import (ALIGN, ANIMATIONS, BACKGROUND, CANVAS, COMMON, DATE_FORMATS, DISPLAY_NAMES, FITS, KINDS, MASKS,
                    SENSORS, SHAPES, TIME_FORMATS, TYPE_DEFAULTS, Studio2Theme, design_size, new_document, new_layer)
from .package import PackageError, export_package, import_package
from .render import Studio2Renderer
from .store import Studio2Store

MEDIA_FILTER = "Images and videos (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.mp4 *.mkv *.mov *.webm *.avi)"
IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)"
HANDLE = 9
LABELS = {
    "name": "Name", "x": "X", "y": "Y", "w": "Width", "h": "Height", "rotation": "Rotation°", "opacity": "Opacity", "visible": "Visible",
    "locked": "Locked", "shadow": "Shadow", "shadow_color": "Shadow colour", "glow": "Glow", "glow_color": "Glow colour",
    "animation": "Animation", "anim_speed": "Animation speed", "text": "Text", "font": "Font", "size": "Size", "bold": "Bold",
    "italic": "Italic", "color": "Colour", "align": "Align", "outline": "Outline", "outline_color": "Outline colour",
    "format": "Format", "binding": "Sensor", "binding2": "Sensor 2", "label": "Label", "label2": "Label 2", "show_label": "Show label",
    "unit": "Unit (blank = auto)", "decimals": "Decimals", "label_size": "Label size", "label_color": "Label colour", "warn": "Warning at",
    "warn_color": "Warning colour", "critical": "Critical at", "critical_color": "Critical colour", "divider_color": "Divider colour",
    "min": "Minimum", "max": "Maximum", "thickness": "Thickness", "start": "Start angle", "sweep": "Sweep", "color2": "Colour 2",
    "track": "Track colour", "show_value": "Show value", "text_color": "Text colour", "vertical": "Vertical", "radius": "Corner radius",
    "segments": "Segments", "seconds": "History (s)", "fill": "Fill", "fill_color": "Fill colour", "line_width": "Line width",
    "auto_scale": "Auto scale", "grid": "Grid", "ticks": "Ticks", "face": "Dial colour", "tick_color": "Tick colour", "needle": "Needle colour", "asset": "File", "fit": "Fit", "mask": "Mask", "pixelate": "Pixelate",
    "shape": "Shape", "stroke": "Stroke colour", "stroke_width": "Stroke width", "kind": "Background", "angle": "Gradient angle",
    "loop": "Loop video", "blur": "Blur", "dim": "Dim",
}
PREVIEW_W, PREVIEW_H = 112, 64
# The "Add" palette: (label, layer type, settings). Each entry is shown as a live miniature of the widget itself.
PALETTE = (
    ("Ring", "ring", {}),
    ("Needle gauge", "gauge", {}),
    ("Graph", "graph", {"grid": True}),
    ("Bar", "bar", {}),
    ("Segment bar", "bar", {"segments": 10, "radius": 2, "color": "#5ff2ff", "color2": "#5ff2ff"}),
    ("Vertical bar", "bar", {"vertical": True, "w": 40, "h": 180}),
    ("Value", "sensor", {}),
    ("Two values", "duo", {}),
    ("Thin ring", "ring", {"thickness": 6, "sweep": 360.0, "start": 0.0, "color": "#ffd36e", "color2": "#ff5fc0", "show_label": False}),
    ("Half gauge", "gauge", {"start": 270.0, "sweep": 180.0, "ticks": 6, "w": 240, "h": 240}),
    ("Clock", "time", {}),
    ("Date", "date", {}),
    ("Text", "text", {}),
    ("Image", "image", {}),
    ("Panel", "shape", {}),
    ("Circle", "shape", {"shape": "ellipse", "fill": "#ff5fc066", "w": 200, "h": 200}),
)
_PREVIEW_VALUES = None


def palette_preview(kind: str, overrides: dict) -> QImage:
    """A miniature of the widget, drawn by the real renderer with sample values (CPU 63 %, 58 °C)."""
    global _PREVIEW_VALUES
    from ..sensor_theme import ResolvedSensor
    if _PREVIEW_VALUES is None:
        _PREVIEW_VALUES = {key: ResolvedSensor(key, value, "", key, True) for key, value in
                           {"cpu.usage": 63.0, "gpu.usage": 41.0, "cpu.temperature": 58.0, "gpu.temperature": 66.0, "memory.usage": 49.0}.items()}
    layer = new_layer(kind, (1920, 462), **overrides); w, h = layer["w"], layer["h"]
    layer.update(x=0, y=0, opacity=1.0, animation="none")
    if kind == "image":
        layer.update(w=200, h=120); w, h = 200, 120
    doc = new_document(); doc["layers"] = [layer]
    history = {"cpu.usage": [(i * 1.0, 50 + 30 * __import__("math").sin(i / 5.0) + (i % 7) * 2) for i in range(61)]}
    frame = Studio2Renderer().render_qimage(doc, _PREVIEW_VALUES, history=history, now=datetime(2026, 1, 1, 12, 34))
    piece = frame.copy(0, 0, min(w, frame.width()), min(h, frame.height()))
    if kind == "image":
        p = QPainter(piece); p.setPen(QColor("#9fb7ff")); f = QFont(); f.setPixelSize(28); p.setFont(f); p.drawText(piece.rect(), Qt.AlignCenter, "🖼"); p.end()
    tile = QImage(PREVIEW_W * 2, PREVIEW_H * 2, QImage.Format_ARGB32_Premultiplied); tile.fill(QColor("#141833"))
    p = QPainter(tile); p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    scaled = piece.scaled(tile.width() - 16, tile.height() - 16, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    p.drawImage((tile.width() - scaled.width()) // 2, (tile.height() - scaled.height()) // 2, scaled); p.end()
    return tile


PALETTE_GROUPS = (
    ("Gauges", [e for e in PALETTE if e[1] in {"ring", "gauge"}]),
    ("Values", [e for e in PALETTE if e[1] in {"sensor", "duo"}]),
    ("Graphs & bars", [e for e in PALETTE if e[1] in {"graph", "bar"}]),
    ("Clock & text", [e for e in PALETTE if e[1] in {"time", "date", "text"}]),
    ("Images & shapes", [e for e in PALETTE if e[1] in {"image", "shape"}]),
)
# Inspector: what most people change first is open; position and effects stay folded until needed.
INSPECTOR_SECTIONS = (
    ("Content", ["text", "binding", "label", "binding2", "label2", "format", "show_value", "show_label", "unit", "decimals", "asset", "fit", "mask", "shape", "seconds"]),
    ("Look", ["font", "size", "label_size", "bold", "italic", "color", "color2", "label_color", "text_color", "track", "face", "needle", "tick_color",
              "fill", "fill_color", "divider_color", "stroke", "stroke_width", "thickness", "line_width", "radius", "align"]),
    ("Scale", ["min", "max", "start", "sweep", "ticks", "segments", "vertical", "auto_scale", "grid"]),
    ("Alerts", ["warn", "warn_color", "critical", "critical_color"]),
    ("Position", ["name", "x", "y", "w", "h", "rotation", "opacity", "visible", "locked"]),
    ("Effects", ["animation", "anim_speed", "shadow", "shadow_color", "glow", "glow_color", "outline", "outline_color", "pixelate"]),
)
STYLE = """
QWidget#studio2Page { background: #0d0f1c; color: #e8e6f5; font-size: 13px; }
QFrame#s2Bar, QFrame#s2Panel { background: #151829; border: 1px solid #262a44; border-radius: 12px; }
QWidget#studio2Page QLineEdit#s2Title { background: transparent; border: none; font-size: 18px; font-weight: 700; color: #ffffff; padding: 2px 4px; }
QWidget#studio2Page QLineEdit#s2Title:focus { background: #1d2138; border-radius: 6px; }
QLabel#s2Heading { font-size: 14px; font-weight: 700; color: #ffffff; }
QLabel#s2Caption { font-size: 10px; font-weight: 700; letter-spacing: 1px; color: #8d8fb3; padding-top: 6px; }
QLabel#s2Status, QLabel#s2Hint { color: #8d8fb3; font-size: 12px; }
QWidget#studio2Page QPushButton, QWidget#studio2Page QToolButton#s2More { background: #1f2340; border: 1px solid #2e3356; border-radius: 8px; padding: 6px 14px; color: #e8e6f5; }
QWidget#studio2Page QPushButton:hover, QWidget#studio2Page QToolButton#s2More:hover { background: #283058; border-color: #8b5cf6; }
QWidget#studio2Page QPushButton#s2Primary { background: #8b5cf6; border-color: #8b5cf6; color: white; font-weight: 700; }
QWidget#studio2Page QPushButton#s2Primary:hover { background: #9d74ff; }
QWidget#studio2Page QPushButton#s2Icon, QWidget#studio2Page QPushButton#s2Mini { padding: 4px 9px; min-width: 18px; }
QToolButton#s2More::menu-indicator { image: none; }
QToolButton#s2Tile { background: #1b1f36; border: 1px solid #262a44; border-radius: 10px; padding: 6px 4px; color: #d9d7ef; font-size: 12px; }
QToolButton#s2Tile:hover { border-color: #8b5cf6; background: #222747; }
QListWidget#s2Layers { background: #11142a; border: 1px solid #262a44; border-radius: 8px; padding: 4px; }
QListWidget#s2Layers::item { padding: 5px 6px; border-radius: 6px; }
QListWidget#s2Layers::item:selected { background: #8b5cf6; color: white; }
QFrame#s2Section { background: #1a1e35; border: 1px solid #262a44; border-radius: 10px; }
QWidget#studio2Page QPushButton#s2SectionHead { background: transparent; border: none; font-weight: 700; color: #ffffff; text-align: left; padding: 4px 0; }
QWidget#studio2Page QPushButton#s2SectionHead:hover { color: #c4b5fd; background: transparent; }
QWidget#studio2Page QLabel, QWidget#studio2Page QCheckBox { color: #c9c7e0; background: transparent; }
QListWidget#s2Layers::item { color: #e8e6f5; }
QWidget#studio2Page QScrollBar:vertical { background: transparent; width: 8px; margin: 0; }
QWidget#studio2Page QScrollBar::handle:vertical { background: #2e3356; border-radius: 4px; min-height: 30px; }
QWidget#studio2Page QScrollBar:horizontal { background: transparent; height: 8px; margin: 0; }
QWidget#studio2Page QScrollBar::handle:horizontal { background: #2e3356; border-radius: 4px; min-width: 30px; }
QWidget#studio2Page QScrollBar::add-line, QWidget#studio2Page QScrollBar::sub-line { width: 0; height: 0; }
QWidget#studio2Page QScrollBar::add-page, QWidget#studio2Page QScrollBar::sub-page { background: transparent; }
QWidget#studio2Page QComboBox, QWidget#studio2Page QLineEdit, QWidget#studio2Page QSpinBox, QWidget#studio2Page QDoubleSpinBox, QWidget#studio2Page QFontComboBox {
    background: #11142a; border: 1px solid #2e3356; border-radius: 6px; padding: 4px 6px; color: #e8e6f5; min-height: 20px; }
QWidget#studio2Page QComboBox:focus, QWidget#studio2Page QSpinBox:focus, QWidget#studio2Page QDoubleSpinBox:focus { border-color: #8b5cf6; }
QWidget#studio2Page QScrollArea { background: transparent; }
QWidget#studio2Page QScrollArea > QWidget > QWidget { background: transparent; }
QSplitter::handle { background: transparent; }
"""

# Sensor Studio 2 follows the modern ONI palette: the navy draft colours above map onto the shell's colours, which
# are then turned to the active colour theme (see celestial.kit.set_color_theme).
_PALETTE_MAP = {"#0d0f1c": "#0b0719", "#151829": "#130c26", "#262a44": "#2a1a4f", "#1d2138": "#1a1033", "#8d8fb3": "#a99cd3",
                "#1f2340": "#1f1340", "#2e3356": "#3a2468", "#283058": "#2c1a58", "#1b1f36": "#180f30", "#d9d7ef": "#ddd3fb",
                "#222747": "#24164a", "#11142a": "#0f0a22", "#1a1e35": "#160e2e", "#c9c7e0": "#d0c6ec", "#e8e6f5": "#ece6ff",
                "#5a6085": "#5d4a8a"}


def themed_css(css: str) -> str:
    for old, new in _PALETTE_MAP.items(): css = css.replace(old, new)
    try:
        from ..celestial.kit import tint_css
        return tint_css(css)
    except Exception:
        return css


CHOICES = {"animation": ANIMATIONS, "align": ALIGN, "fit": FITS, "mask": MASKS, "shape": SHAPES, "kind": KINDS}


class ColorButton(QPushButton):
    changed = Signal(str)

    def __init__(self, value: str) -> None:
        super().__init__(); self.value = value; self.setFixedHeight(26); self.clicked.connect(self.pick); self._paint()

    def _paint(self) -> None:
        c = QColor(self.value[:7]); text = "#000000" if c.lightness() > 140 else "#ffffff"
        self.setText(self.value); self.setStyleSheet(f"background:{self.value[:7]};color:{text};border:1px solid {themed_css('#5a6085')};border-radius:4px;")

    def pick(self) -> None:
        start = QColor(self.value[:7]); start.setAlpha(int(self.value[7:9], 16) if len(self.value) == 9 else 255)
        color = QColorDialog.getColor(start, self, "Colour", QColorDialog.ShowAlphaChannel)
        if color.isValid():
            self.value = "#%02x%02x%02x" % (color.red(), color.green(), color.blue()) + ("" if color.alpha() == 255 else "%02x" % color.alpha())
            self._paint(); self.changed.emit(self.value)


class Studio2Canvas(QWidget):
    """Shows the document scaled to fit; click selects, drag moves, corner handles resize, arrows nudge."""
    selected = Signal(str)
    edited = Signal(str)      # "begin" (before a change, for undo) / "move" (live) / "end"

    def __init__(self, editor: "Studio2EditorPage") -> None:
        super().__init__(); self.editor = editor; self.setMinimumHeight(200); self.setFocusPolicy(Qt.StrongFocus); self.setMouseTracking(True)
        self.frame: QImage | None = None; self.scale = 1.0; self.offset = QPointF(0, 0); self._drag = None; self.snap = True; self.guides: list = []
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def sizeHint(self) -> QSize:
        return QSize(900, 300)

    # geometry ------------------------------------------------------------
    def _layout(self) -> None:
        doc = self.editor.doc; dw, dh = design_size(doc)
        self.scale = max(0.05, min((self.width() - 24) / dw, (self.height() - 24) / dh))
        self.offset = QPointF((self.width() - dw * self.scale) / 2, (self.height() - dh * self.scale) / 2)

    def to_doc(self, pos) -> QPointF:
        return QPointF((pos.x() - self.offset.x()) / self.scale, (pos.y() - self.offset.y()) / self.scale)

    def layer_rect(self, layer) -> QRectF:
        return QRectF(layer["x"], layer["y"], layer["w"], layer["h"])

    def view_rect(self, r: QRectF) -> QRectF:
        return QRectF(self.offset.x() + r.x() * self.scale, self.offset.y() + r.y() * self.scale, r.width() * self.scale, r.height() * self.scale)

    # painting ------------------------------------------------------------
    def paintEvent(self, _event) -> None:
        self._layout(); p = QPainter(self); p.fillRect(self.rect(), QColor("#0d1022"))
        doc = self.editor.doc; dw, dh = design_size(doc); target = QRectF(self.offset.x(), self.offset.y(), dw * self.scale, dh * self.scale)
        p.fillRect(target, QColor(30, 30, 40)); step = 16; p.save(); p.setClipRect(target)
        for yy in range(0, int(target.height()), step):          # checkerboard shows transparency (video background)
            for xx in range(0, int(target.width()), step):
                if (xx // step + yy // step) % 2:
                    p.fillRect(QRectF(target.x() + xx, target.y() + yy, step, step), QColor(42, 42, 54))
        p.restore()
        if self.frame is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform); p.drawImage(target, self.frame)
        p.setPen(QPen(QColor("#5ff2ff"), 1)); p.setBrush(Qt.NoBrush); p.drawRect(target)
        layer = self.editor.selected_layer()
        if layer is not None:
            r = self.view_rect(self.layer_rect(layer))
            p.setPen(QPen(QColor("#ff5fc0"), 1.5, Qt.DashLine)); p.drawRect(r)
            if not layer["locked"]:
                p.setPen(QPen(QColor("#ffffff"), 1)); p.setBrush(QColor("#ff5fc0"))
                for corner in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
                    p.drawRect(QRectF(corner.x() - HANDLE / 2, corner.y() - HANDLE / 2, HANDLE, HANDLE))
        p.setPen(QPen(QColor(95, 242, 255, 170), 1, Qt.DashLine))
        for kind, value in self.guides:
            if kind == "v":
                x = self.offset.x() + value * self.scale; p.drawLine(QPointF(x, target.top()), QPointF(x, target.bottom()))
            else:
                y = self.offset.y() + value * self.scale; p.drawLine(QPointF(target.left(), y), QPointF(target.right(), y))
        p.end()

    # interaction ---------------------------------------------------------
    def _hit_handle(self, layer, pos) -> str | None:
        r = self.view_rect(self.layer_rect(layer))
        for name, corner in (("tl", r.topLeft()), ("tr", r.topRight()), ("bl", r.bottomLeft()), ("br", r.bottomRight())):
            if abs(pos.x() - corner.x()) <= HANDLE and abs(pos.y() - corner.y()) <= HANDLE:
                return name
        return None

    def mousePressEvent(self, event) -> None:
        self.setFocus(); pos = event.position(); doc_pos = self.to_doc(pos); layer = self.editor.selected_layer()
        if layer is not None and not layer["locked"] and (handle := self._hit_handle(layer, pos)):
            self._drag = ("resize", handle, doc_pos, dict(layer)); self.edited.emit("begin"); return
        for candidate in reversed(self.editor.doc["layers"]):
            if candidate["visible"] and self.layer_rect(candidate).contains(doc_pos):
                self.selected.emit(candidate["id"])
                if not candidate["locked"]:
                    self._drag = ("move", None, doc_pos, dict(candidate)); self.edited.emit("begin")
                return
        self.selected.emit("")

    def mouseMoveEvent(self, event) -> None:
        pos = event.position(); layer = self.editor.selected_layer()
        if self._drag is None:
            handle = self._hit_handle(layer, pos) if layer is not None and not layer["locked"] else None
            self.setCursor(Qt.SizeFDiagCursor if handle in {"tl", "br"} else Qt.SizeBDiagCursor if handle in {"tr", "bl"} else Qt.ArrowCursor); return
        if layer is None:
            return
        mode, handle, start, orig = self._drag; d = self.to_doc(pos) - start; dw, dh = design_size(self.editor.doc); self.guides = []
        if mode == "move":
            x, y = orig["x"] + d.x(), orig["y"] + d.y()
            if self.snap and not event.modifiers() & Qt.AltModifier:
                x, y = self._snap(x, y, orig["w"], orig["h"], dw, dh)
            layer["x"], layer["y"] = int(round(x)), int(round(y))
        else:
            x0, y0, x1, y1 = orig["x"], orig["y"], orig["x"] + orig["w"], orig["y"] + orig["h"]
            if "l" in handle: x0 = min(x1 - 8, x0 + d.x())
            if "r" in handle: x1 = max(x0 + 8, x1 + d.x())
            if "t" in handle: y0 = min(y1 - 8, y0 + d.y())
            if "b" in handle: y1 = max(y0 + 8, y1 + d.y())
            if event.modifiers() & Qt.ShiftModifier and orig["h"]:   # keep aspect ratio
                ratio = orig["w"] / orig["h"]; w = x1 - x0; h = w / ratio
                if "t" in handle: y0 = y1 - h
                else: y1 = y0 + h
            layer.update(x=int(round(x0)), y=int(round(y0)), w=int(round(x1 - x0)), h=int(round(y1 - y0)))
        self.edited.emit("move")

    def _snap(self, x, y, w, h, dw, dh, tol=8):
        targets_x = [0, dw / 2 - w / 2, dw - w]; targets_y = [0, dh / 2 - h / 2, dh - h]
        for other in self.editor.doc["layers"]:
            if other["id"] == self.editor.selected_id or not other["visible"]:
                continue
            targets_x += [other["x"], other["x"] + other["w"] - w]; targets_y += [other["y"], other["y"] + other["h"] - h]
        for tx in targets_x:
            if abs(x - tx) <= tol / max(self.scale, 0.1):
                x = tx; self.guides.append(("v", tx + (w / 2 if tx == dw / 2 - w / 2 else 0))); break
        for ty in targets_y:
            if abs(y - ty) <= tol / max(self.scale, 0.1):
                y = ty; self.guides.append(("h", ty + (h / 2 if ty == dh / 2 - h / 2 else 0))); break
        return x, y

    def mouseReleaseEvent(self, _event) -> None:
        if self._drag is not None:
            self._drag = None; self.guides = []; self.edited.emit("end"); self.update()

    def keyPressEvent(self, event) -> None:
        layer = self.editor.selected_layer(); step = 10 if event.modifiers() & Qt.ShiftModifier else 1
        moves = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, -step), Qt.Key_Down: (0, step)}
        if layer is not None and not layer["locked"] and event.key() in moves:
            self.edited.emit("begin"); dx, dy = moves[event.key()]; layer["x"] += dx; layer["y"] += dy; self.edited.emit("end"); return
        if layer is not None and event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.editor.delete_layer(); return
        super().keyPressEvent(event)


class Studio2EditorPage(QWidget):
    """The Studio 2 tab."""

    def __init__(self, owner=None, store: Studio2Store | None = None, live_value_provider=None, parent=None) -> None:
        super().__init__(parent); self.setObjectName("studio2Page")
        self.owner = owner; self.store = store or Studio2Store(); self.live_value_provider = live_value_provider
        self.renderer = Studio2Renderer(); self.doc = new_document(); self.selected_id = ""; self.dirty = False
        self.undo_stack: list[str] = []; self.redo_stack: list[str] = []; self._history: dict[str, list] = {}; self._values = {}
        self._last_values_at = 0.0; self._render_ms = 0.0
        self._build()
        self.tick = QTimer(self); self.tick.timeout.connect(self._tick); self.tick.start(500)
        self._render_pending = False
        self.refresh_library(); self._load_initial()

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        self.setStyleSheet(themed_css(STYLE))
        root = QVBoxLayout(self); root.setContentsMargins(12, 10, 12, 10); root.setSpacing(10)

        # ---- top bar: theme name · open · new · save · more ······ undo / redo
        top = QFrame(); top.setObjectName("s2Bar"); bar = QHBoxLayout(top); bar.setContentsMargins(14, 8, 10, 8); bar.setSpacing(8)
        self.name_edit = QLineEdit(); self.name_edit.setObjectName("s2Title"); self.name_edit.setToolTip("Theme name (click to rename)"); self.name_edit.setMinimumWidth(220)
        self.name_edit.editingFinished.connect(self._rename); bar.addWidget(self.name_edit, 1)
        self.library = QComboBox(); self.library.setObjectName("s2Open"); self.library.setMinimumWidth(200); self.library.setToolTip("Open a saved Studio 2 theme")
        self.library.activated.connect(self._open_from_library); bar.addWidget(self.library)
        self.btn_new = QPushButton("New"); self.btn_new.clicked.connect(self.new_theme)
        self.btn_save = QPushButton("Save"); self.btn_save.setObjectName("s2Primary"); self.btn_save.clicked.connect(self.save)
        self.btn_more = QToolButton(); self.btn_more.setText("More"); self.btn_more.setPopupMode(QToolButton.InstantPopup); self.btn_more.setObjectName("s2More")
        menu = QMenu(self.btn_more)
        for text, slot in (("Import theme (.oni2)…", self.import_dialog), ("Export theme (.oni2)…", self.export_dialog), (None, None),
                           ("Duplicate", self.duplicate), ("Create demo theme", self.create_demo), ("HWiNFO sensors…", self.open_hwinfo), (None, None)):
            if text is None:
                menu.addSeparator(); continue
            act = menu.addAction(text); act.triggered.connect(lambda _=False, f=slot: f())
        orient = menu.addMenu("Orientation")
        self.rotation_box = QComboBox()   # model of the orientation choice (shown through the menu)
        for deg, text in ((0, "Landscape"), (180, "Landscape (flipped)"), (90, "Portrait"), (270, "Portrait (flipped)")):
            self.rotation_box.addItem(text, deg); act = orient.addAction(text)
            act.triggered.connect(lambda _=False, d=deg: (self.rotation_box.setCurrentIndex(self.rotation_box.findData(d)), self._change_rotation(0)))
        menu.addSeparator(); delete = menu.addAction("Delete theme…"); delete.triggered.connect(self.delete_theme)
        self.btn_more.setMenu(menu)
        for w in (self.btn_new, self.btn_save, self.btn_more):
            bar.addWidget(w)
        bar.addSpacing(10)
        self.btn_undo = QPushButton("↶"); self.btn_undo.setToolTip("Undo (Ctrl+Z)"); self.btn_undo.clicked.connect(self.undo)
        self.btn_redo = QPushButton("↷"); self.btn_redo.setToolTip("Redo (Ctrl+Y)"); self.btn_redo.clicked.connect(self.redo)
        for w in (self.btn_undo, self.btn_redo):
            w.setObjectName("s2Icon"); bar.addWidget(w)
        root.addWidget(top)

        split = QSplitter(Qt.Horizontal); split.setChildrenCollapsible(False); split.setHandleWidth(8)

        # ---- left: widgets palette and layers
        left = QFrame(); left.setObjectName("s2Panel"); lv = QVBoxLayout(left); lv.setContentsMargins(12, 12, 12, 12); lv.setSpacing(8)
        lv.addWidget(self._heading("Add widget"))
        palette = QWidget(); grid = QGridLayout(palette); grid.setContentsMargins(0, 0, 0, 0); grid.setHorizontalSpacing(6); grid.setVerticalSpacing(6)
        row = 0
        for group, entries in PALETTE_GROUPS:
            caption = QLabel(group.upper()); caption.setObjectName("s2Caption"); grid.addWidget(caption, row, 0, 1, 2); row += 1
            for i, (label, kind, overrides) in enumerate(entries):
                b = QToolButton(); b.setText(label); b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon); b.setIcon(QIcon(QPixmap.fromImage(palette_preview(kind, overrides))))
                b.setIconSize(QSize(PREVIEW_W, PREVIEW_H)); b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed); b.setToolTip(f"Add {label}"); b.setObjectName("s2Tile")
                b.clicked.connect(lambda _=False, k=kind, o=overrides: self.add_layer(k, **o)); grid.addWidget(b, row + i // 2, i % 2)
            row += (len(entries) + 1) // 2
        palette_scroll = QScrollArea(); palette_scroll.setWidgetResizable(True); palette_scroll.setFrameShape(QFrame.NoFrame); palette_scroll.setWidget(palette)
        palette_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); lv.addWidget(palette_scroll, 3)
        layers_head = QHBoxLayout(); layers_head.addWidget(self._heading("Layers")); layers_head.addStretch()
        for text, tip, slot in (("▲", "Bring forward", lambda: self.move_layer(1)), ("▼", "Send backward", lambda: self.move_layer(-1)),
                                ("⧉", "Duplicate layer (Ctrl+D)", self.duplicate_layer), ("✕", "Delete layer (Del)", self.delete_layer)):
            b = QPushButton(text); b.setToolTip(tip); b.setObjectName("s2Mini"); b.clicked.connect(slot); layers_head.addWidget(b)
        lv.addLayout(layers_head)
        self.layer_list = QListWidget(); self.layer_list.setObjectName("s2Layers"); self.layer_list.setDragDropMode(QAbstractItemView.InternalMove)
        self.layer_list.currentItemChanged.connect(self._list_selected); self.layer_list.model().rowsMoved.connect(self._list_reordered)
        self.layer_list.itemChanged.connect(self._list_item_changed); lv.addWidget(self.layer_list, 2)
        split.addWidget(left)

        # ---- centre: canvas with its own toolbar (display · snap ··· send to LCD)
        center = QFrame(); center.setObjectName("s2Panel"); cv = QVBoxLayout(center); cv.setContentsMargins(12, 10, 12, 10); cv.setSpacing(8)
        tools = QHBoxLayout(); tools.setSpacing(8)
        self.display_box = QComboBox()
        for key, text in DISPLAY_NAMES.items():
            self.display_box.addItem(text, key)
        self.display_box.setToolTip("The LCD this theme is designed for"); self.display_box.activated.connect(self._change_display); tools.addWidget(self.display_box)
        self.snap_box = QCheckBox("Snap"); self.snap_box.setChecked(True); tools.addWidget(self.snap_box)
        tools.addStretch()
        self.target_box = QComboBox()
        self.target_box.addItem("Display 1 (9.16\")", "0416:5408"); self.target_box.addItem("Display 2 (6.86\")", "0416:5302"); self.target_box.addItem("Both displays", "both")
        self.fps_box = QComboBox()
        for fps in (1, 2, 5, 10, 15, 30):
            self.fps_box.addItem(f"{fps} FPS", fps)
        self.fps_box.setCurrentIndex(3)
        self.btn_apply = QPushButton("Send to LCD"); self.btn_apply.setObjectName("s2Primary"); self.btn_apply.clicked.connect(self.apply_to_lcd)
        for w in (self.target_box, self.fps_box, self.btn_apply):
            tools.addWidget(w)
        cv.addLayout(tools)
        self.canvas = Studio2Canvas(self); self.canvas.selected.connect(self.select_layer); self.canvas.edited.connect(self._canvas_edited); cv.addWidget(self.canvas, 1)
        self.snap_box.toggled.connect(lambda on: setattr(self.canvas, "snap", on))
        self.status = QLabel("Ready"); self.status.setObjectName("s2Status"); cv.addWidget(self.status)
        split.addWidget(center)

        # ---- right: properties
        right = QFrame(); right.setObjectName("s2Panel"); rv = QVBoxLayout(right); rv.setContentsMargins(12, 12, 6, 12); rv.setSpacing(6)
        self.inspector_title = self._heading("Properties"); rv.addWidget(self.inspector_title)
        self.inspector_scroll = QScrollArea(); self.inspector_scroll.setWidgetResizable(True); self.inspector_scroll.setMinimumWidth(300); self.inspector_scroll.setFrameShape(QFrame.NoFrame)
        self.inspector_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rv.addWidget(self.inspector_scroll, 1)
        split.addWidget(right)
        split.setStretchFactor(0, 0); split.setStretchFactor(1, 1); split.setStretchFactor(2, 0); split.setSizes([2 * PREVIEW_W + 70, 900, 340])
        root.addWidget(split, 1)
        self._open_sections = {"Content", "Look"}

        for seq, slot in (("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo), ("Ctrl+Shift+Z", self.redo), ("Ctrl+S", self.save), ("Ctrl+D", self.duplicate_layer)):
            QShortcut(QKeySequence(seq), self, activated=slot, context=Qt.WidgetWithChildrenShortcut)

    @staticmethod
    def _heading(text: str) -> QLabel:
        label = QLabel(text); label.setObjectName("s2Heading"); return label

    # ------------------------------------------------------------------ library
    def refresh_library(self) -> None:
        self.library.blockSignals(True); self.library.clear()
        for doc in self.store.list():
            self.library.addItem(f"{doc['name']}  ·  {DISPLAY_NAMES[doc['display']].split(' ')[0]}", doc["id"])
        index = self.library.findData(self.doc["id"]); self.library.setCurrentIndex(index); self.library.blockSignals(False)

    def _load_initial(self) -> None:
        docs = self.store.list()
        if docs:
            self.load(docs[0]["id"])
        else:
            self.doc = new_document(); self.store.save(self.doc); self._doc_loaded()

    def _open_from_library(self, index: int) -> None:
        doc_id = self.library.itemData(index)
        if doc_id and doc_id != self.doc["id"] and self.request_leave():
            self.load(doc_id)
        else:
            self.refresh_library()

    def load(self, doc_id: str) -> bool:
        try:
            self.doc = self.store.load(doc_id)
        except (OSError, ValueError) as exc:
            self._set_status(f"Could not open: {exc}"); return False
        self.undo_stack.clear(); self.redo_stack.clear(); self.selected_id = ""; self.dirty = False; self._doc_loaded(); return True

    def folder(self) -> Path:
        return self.store.folder(self.doc["id"])

    def _doc_loaded(self) -> None:
        self.renderer = Studio2Renderer(); self._history = {}
        self.name_edit.setText(self.doc["name"]); self.display_box.setCurrentIndex(self.display_box.findData(self.doc["display"]))
        self.rotation_box.setCurrentIndex(self.rotation_box.findData(self.doc["rotation"])); self.fps_box.setCurrentIndex(self.fps_box.findData(self.doc["fps"]))
        target = self.target_box.findData(self.doc["display"])
        if target >= 0:
            self.target_box.setCurrentIndex(target)
        self.refresh_library(); self._rebuild_layer_list(); self._build_inspector(); self.request_render(); self._update_title()

    def new_theme(self) -> None:
        if not self.request_leave():
            return
        self.doc = new_document(self.display_box.currentData() or "0416:5408"); self.store.save(self.doc)
        self.undo_stack.clear(); self.redo_stack.clear(); self.selected_id = ""; self.dirty = False; self._doc_loaded(); self._set_status("New theme created")

    def save(self) -> bool:
        try:
            self.doc = self.store.save(self.doc)
        except OSError as exc:
            self._set_status(f"Save failed: {exc}"); return False
        self.dirty = False; self.refresh_library(); self._update_title()
        message = "Saved"
        if self.owner is not None and hasattr(self.owner, "sensor_theme_document_changed"):
            theme = Studio2Theme(self.doc); result = self.owner.sensor_theme_document_changed("saved", theme, self.folder(), theme.id)
            message = result or message
        self._set_status(message); return True

    def duplicate(self) -> None:
        self.save(); copy = self.store.duplicate(self.doc["id"], model.new_id(), self.doc["name"] + " copy"); self.load(copy["id"]); self._set_status("Duplicated")

    def delete_theme(self) -> None:
        answer = QMessageBox.question(self, "Delete theme", f"Delete '{self.doc['name']}' permanently?")
        if answer != QMessageBox.Yes:
            return
        self.store.delete(self.doc["id"])
        if self.owner is not None and hasattr(self.owner, "sensor_theme_document_changed"):
            self.owner.sensor_theme_document_changed("deleted", None, None, "studio2:" + self.doc["id"])
        self.dirty = False; self.doc = new_document(); self._load_initial(); self._set_status("Deleted")

    def import_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Studio 2 theme", str(Path.home()), "Studio 2 theme (*.oni2)")
        if path:
            self.import_file(Path(path))

    def import_file(self, path: Path) -> bool:
        if not self.request_leave():
            return False
        try:
            doc = import_package(path, self.store)
        except (PackageError, OSError) as exc:
            QMessageBox.warning(self, "Import failed", str(exc)); self._set_status(f"Import failed: {exc}"); return False
        self.load(doc["id"]); self._set_status(f"Imported {path.name}"); return True

    def export_dialog(self) -> None:
        name = re.sub(r"[^A-Za-z0-9._ -]+", "", self.doc["name"]).strip() or "theme"
        path, _ = QFileDialog.getSaveFileName(self, "Export Studio 2 theme", str(Path.home() / f"{name}.oni2"), "Studio 2 theme (*.oni2)")
        if path:
            self.export_file(Path(path))

    def export_file(self, path: Path) -> Path | None:
        self.save()
        try:
            out = export_package(self.doc, self.folder(), path)
        except (PackageError, OSError) as exc:
            QMessageBox.warning(self, "Export failed", str(exc)); self._set_status(f"Export failed: {exc}"); return None
        self._set_status(f"Exported {out.name}"); return out

    def create_demo(self) -> None:
        if not self.request_leave():
            return
        from .demo import demo_art, demo_document
        display = self.display_box.currentData() or "0416:5408"; doc = demo_document(display)
        folder = self.store.folder(doc["id"]); (folder / "assets").mkdir(parents=True, exist_ok=True)
        demo_art(display).save(str(folder / "assets" / "oni-chan-night.png"))
        self.store.save(doc); self.load(doc["id"]); self._set_status("Demo theme created")

    def request_leave(self) -> bool:
        if not self.dirty:
            return True
        answer = QMessageBox.question(self, "Unsaved changes", f"Save changes to '{self.doc['name']}'?", QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if answer == QMessageBox.Save:
            return self.save()
        if answer == QMessageBox.Discard:
            self.dirty = False; return True
        return False

    def apply_to_lcd(self) -> None:
        if self.owner is None or not hasattr(self.owner, "apply_sensor_theme"):
            self._set_status("No LCD output available"); return
        if not self.save():
            return
        theme = Studio2Theme(self.doc); target = self.target_box.currentData() or self.doc["display"]; fps = self.fps_box.currentData() or 10
        targets = ("0416:5408", "0416:5302") if target == "both" else (target,)
        mismatched = [t for t in targets if CANVAS[t] != CANVAS[self.doc["display"]]]
        try:
            message = self.owner.apply_sensor_theme(theme, self.folder(), targets, fps)
        except Exception as exc:
            QMessageBox.warning(self, "LCD output", str(exc)); self._set_status(f"LCD output failed: {exc}"); return
        if mismatched:
            message += " · scaled to the other panel size"
        self._set_status(message)

    # ------------------------------------------------------------------ document edits
    def _snapshot(self) -> str:
        return json.dumps(self.doc, sort_keys=True)

    def push_undo(self) -> None:
        snap = self._snapshot()
        if not self.undo_stack or self.undo_stack[-1] != snap:
            self.undo_stack.append(snap); del self.undo_stack[:-100]
        self.redo_stack.clear()

    def _restore(self, snap: str) -> None:
        self.doc = json.loads(snap)
        if self.selected_layer() is None:
            self.selected_id = ""
        self.dirty = True; self._rebuild_layer_list(); self._build_inspector(); self.request_render(); self._update_title()

    def undo(self) -> None:
        if self.undo_stack:
            self.redo_stack.append(self._snapshot()); self._restore(self.undo_stack.pop())

    def redo(self) -> None:
        if self.redo_stack:
            self.undo_stack.append(self._snapshot()); self._restore(self.redo_stack.pop())

    def changed(self, rebuild_list: bool = False, rebuild_inspector: bool = False) -> None:
        self.dirty = True; self._update_title()
        if rebuild_list:
            self._rebuild_layer_list()
        if rebuild_inspector:
            self._build_inspector()
        self.request_render()

    def selected_layer(self) -> dict | None:
        return next((layer for layer in self.doc["layers"] if layer["id"] == self.selected_id), None)

    def select_layer(self, layer_id: str) -> None:
        if layer_id == self.selected_id:
            return
        self.selected_id = layer_id; self._sync_list_selection(); self._build_inspector(); self.canvas.update()

    def add_layer(self, kind: str, **overrides) -> dict:
        self.push_undo(); layer = new_layer(kind, design_size(self.doc), **overrides)
        if kind == "image":
            path, _ = QFileDialog.getOpenFileName(self, "Choose image", str(Path.home()), IMAGE_FILTER)
            if path:
                layer["asset"] = self._import_asset(Path(path))
        self.doc["layers"].append(layer); self.selected_id = layer["id"]; self.changed(rebuild_list=True, rebuild_inspector=True)
        return layer

    def delete_layer(self) -> None:
        layer = self.selected_layer()
        if layer is None:
            return
        self.push_undo(); self.doc["layers"].remove(layer); self.selected_id = ""; self.changed(rebuild_list=True, rebuild_inspector=True)

    def duplicate_layer(self) -> None:
        layer = self.selected_layer()
        if layer is None:
            return
        self.push_undo(); copy = deepcopy(layer); copy["id"] = model.new_id(); copy["x"] += 20; copy["y"] += 20; copy["name"] = layer["name"] + " copy"
        self.doc["layers"].insert(self.doc["layers"].index(layer) + 1, copy); self.selected_id = copy["id"]; self.changed(rebuild_list=True, rebuild_inspector=True)

    def move_layer(self, direction: int) -> None:
        layer = self.selected_layer()
        if layer is None:
            return
        layers = self.doc["layers"]; i = layers.index(layer); j = max(0, min(len(layers) - 1, i + direction))
        if i != j:
            self.push_undo(); layers.insert(j, layers.pop(i)); self.changed(rebuild_list=True)

    def _import_asset(self, path: Path) -> str:
        """Copy a media file into this theme's assets folder; returns its document reference."""
        stem = re.sub(r"[^A-Za-z0-9_-]+", "-", path.stem).strip("-")[:50] or "asset"; ext = path.suffix.lower()
        folder = self.folder() / "assets"; folder.mkdir(parents=True, exist_ok=True); name = f"{stem}{ext}"; n = 2
        while (folder / name).exists() and (folder / name).stat().st_size != path.stat().st_size:
            name = f"{stem}-{n}{ext}"; n += 1
        if not (folder / name).exists():
            import shutil
            shutil.copyfile(path, folder / name)
        return f"assets/{name}"

    def _rename(self) -> None:
        text = self.name_edit.text().strip()[:80]
        if text and text != self.doc["name"]:
            self.push_undo(); self.doc["name"] = text; self.changed()

    def _change_display(self, _index: int) -> None:
        display = self.display_box.currentData()
        if display == self.doc["display"]:
            return
        self.push_undo(); old = design_size(self.doc); self.doc["display"] = display; new = design_size(self.doc)
        sx, sy = new[0] / old[0], new[1] / old[1]
        for layer in self.doc["layers"]:   # keep the composition: scale positions and sizes to the new panel
            layer["x"] = int(layer["x"] * sx); layer["y"] = int(layer["y"] * sy); layer["w"] = max(4, int(layer["w"] * sx)); layer["h"] = max(4, int(layer["h"] * sy))
        target = self.target_box.findData(display)
        if target >= 0:
            self.target_box.setCurrentIndex(target)
        self.changed(rebuild_inspector=True)

    def _change_rotation(self, _index: int) -> None:
        rotation = self.rotation_box.currentData()
        if rotation != self.doc["rotation"]:
            self.push_undo(); portrait_before = self.doc["rotation"] in (90, 270); self.doc["rotation"] = rotation
            if portrait_before != (rotation in (90, 270)):
                for layer in self.doc["layers"]:
                    layer["x"], layer["y"] = layer["y"], layer["x"]
            self.changed()

    def _canvas_edited(self, phase: str) -> None:
        if phase == "begin":
            self.push_undo()
        elif phase == "move":
            self.dirty = True; self.request_render(fast=True)
        else:
            self.changed(rebuild_inspector=True)

    # ------------------------------------------------------------------ layer list
    def _rebuild_layer_list(self) -> None:
        self.layer_list.blockSignals(True); self.layer_list.clear()
        for layer in reversed(self.doc["layers"]):
            item = QListWidgetItem(("🔒 " if layer["locked"] else "") + layer["name"]); item.setData(Qt.UserRole, layer["id"])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsDragEnabled); item.setCheckState(Qt.Checked if layer["visible"] else Qt.Unchecked)
            item.setToolTip(f"{layer['type']} · {layer['w']}×{layer['h']} at {layer['x']},{layer['y']}"); self.layer_list.addItem(item)
        self.layer_list.blockSignals(False); self._sync_list_selection()

    def _sync_list_selection(self) -> None:
        self.layer_list.blockSignals(True); self.layer_list.setCurrentRow(-1)
        for row in range(self.layer_list.count()):
            if self.layer_list.item(row).data(Qt.UserRole) == self.selected_id:
                self.layer_list.setCurrentRow(row)
        self.layer_list.blockSignals(False)

    def _list_selected(self, current, _previous) -> None:
        self.select_layer(current.data(Qt.UserRole) if current else "")

    def _list_item_changed(self, item) -> None:
        layer = next((l for l in self.doc["layers"] if l["id"] == item.data(Qt.UserRole)), None)
        if layer is not None and layer["visible"] != (item.checkState() == Qt.Checked):
            self.push_undo(); layer["visible"] = item.checkState() == Qt.Checked; self.changed()

    def _list_reordered(self, *_args) -> None:
        order = [self.layer_list.item(row).data(Qt.UserRole) for row in range(self.layer_list.count())][::-1]
        by_id = {layer["id"]: layer for layer in self.doc["layers"]}
        if order != [layer["id"] for layer in self.doc["layers"]] and set(order) == set(by_id):
            self.push_undo(); self.doc["layers"] = [by_id[i] for i in order]; self.changed()

    # ------------------------------------------------------------------ inspector
    def _build_inspector(self) -> None:
        """Properties in a few short sections; only the fields that matter for this layer (or background) are shown."""
        panel = QWidget(); outer = QVBoxLayout(panel); outer.setContentsMargins(0, 0, 6, 0); outer.setSpacing(6)
        layer = self.selected_layer()
        if layer is None:
            self.inspector_title.setText("Background")
            target = self.doc["background"]; kind = target["kind"]
            content = ["kind"] + {"color": ["color"], "gradient": ["color", "color2", "angle"], "image": ["asset", "fit"], "video": ["asset", "fit", "loop"]}[kind]
            sections = [("Content", content), ("Effects", ["blur", "dim", "pixelate"] if kind in {"image", "video"} else ["dim"])]
            for title, keys in sections:
                self._section(outer, title, target, keys, BACKGROUND, background=True)
            hint = QLabel("Click a widget on the left to add it. Select a layer on the canvas to edit it: drag to move, "
                          "corners to resize (Shift keeps ratio), arrow keys to nudge.")
            hint.setWordWrap(True); hint.setObjectName("s2Hint"); outer.addWidget(hint)
        else:
            self.inspector_title.setText(f"{layer['name']}")
            defaults = dict(COMMON); defaults.update(TYPE_DEFAULTS[layer["type"]]); keys = [k for k in defaults if k not in {"id", "type"}]
            used = set()
            for title, wanted in INSPECTOR_SECTIONS:
                fields = [k for k in wanted if k in keys and k not in used]
                if title == "Look":   # anything type-specific that is not listed elsewhere
                    fields += [k for k in keys if k not in used and k not in fields and not any(k in w for _t, w in INSPECTOR_SECTIONS)]
                used.update(fields)
                if fields:
                    self._section(outer, title, layer, fields, defaults)
        outer.addStretch(1)
        old = self.inspector_scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self.inspector_scroll.setWidget(panel)

    def _section(self, outer: QVBoxLayout, title: str, target: dict, keys: list[str], defaults: dict, background: bool = False) -> None:
        box = QFrame(); box.setObjectName("s2Section"); v = QVBoxLayout(box); v.setContentsMargins(10, 6, 10, 8); v.setSpacing(4)
        head = QPushButton(); head.setObjectName("s2SectionHead"); head.setCheckable(True); head.setChecked(title in self._open_sections)
        head.setText(("▾  " if head.isChecked() else "▸  ") + title); head.setCursor(Qt.PointingHandCursor); head.setFlat(True)
        body = QWidget(); form = QFormLayout(body); form.setContentsMargins(0, 4, 0, 0); form.setSpacing(6); form.setLabelAlignment(Qt.AlignLeft)
        for key in keys:
            self._add_field(form, target, key, defaults[key], background=background)
        body.setVisible(head.isChecked())

        def toggle(on, h=head, b=body, t=title):
            b.setVisible(on); h.setText(("▾  " if on else "▸  ") + t)
            (self._open_sections.add if on else self._open_sections.discard)(t)
        head.toggled.connect(toggle); v.addWidget(head); v.addWidget(body); outer.addWidget(box)

    def _add_field(self, form: QFormLayout, target: dict, key: str, default, background: bool = False) -> None:
        value = target[key]; label = LABELS.get(key, key)

        def commit(new_value, rebuild=False, _key=key):
            if target.get(_key) == new_value:
                return
            self.push_undo(); target[_key] = new_value
            if _key == "name":
                rebuild = True
            self.changed(rebuild_list=rebuild or _key in {"visible", "locked"}, rebuild_inspector=_key in {"kind", "binding", "binding2", "name"})
        if key in {"binding", "binding2"}:
            w = QComboBox(); w.setMaxVisibleItems(24)
            for sensor_key, (name, unit, *_r) in SENSORS.items():
                w.addItem(f"{name}  ({sensor_key})", sensor_key)
            provider = self.provider_sensors()
            if provider:
                w.insertSeparator(w.count())
                for qid, name in provider:
                    w.addItem(f"★ {name}", qid)
            if w.findData(value) < 0:
                w.addItem(f"★ {value.split(':', 1)[-1]}", value)
            w.setCurrentIndex(w.findData(value)); w.activated.connect(lambda _i, w=w: commit(w.currentData(), rebuild=True))
        elif key == "format":
            w = QComboBox(); w.setEditable(True); w.addItems(TIME_FORMATS if target.get("type") == "time" else DATE_FORMATS); w.setCurrentText(value)
            w.lineEdit().editingFinished.connect(lambda w=w: commit(w.currentText()[:40]))
        elif key in CHOICES:
            w = QComboBox()
            for option in CHOICES[key]:
                w.addItem(option.replace("_", " ").title(), option)
            w.setCurrentIndex(w.findData(value)); w.activated.connect(lambda _i, w=w: commit(w.currentData()))
        elif key == "font":
            w = QFontComboBox(); w.setCurrentFont(QFont(value)); w.currentFontChanged.connect(lambda f: commit(f.family()))
        elif key == "asset":
            w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); name = QLabel(value.split("/")[-1] if value else "(none)"); name.setObjectName("secondaryStatus")
            pick = QPushButton("Choose…"); h.addWidget(name, 1); h.addWidget(pick)
            filt = MEDIA_FILTER if background else IMAGE_FILTER

            def choose(_=False):
                path, _f = QFileDialog.getOpenFileName(self, "Choose file", str(Path.home()), filt)
                if path:
                    ref = self._import_asset(Path(path)); new_kind = None
                    if background:
                        new_kind = "video" if Path(path).suffix.lower() in {".mp4", ".mkv", ".mov", ".webm", ".avi"} else "image"
                    self.push_undo(); target["asset"] = ref
                    if new_kind:
                        target["kind"] = new_kind
                    self.changed(rebuild_inspector=True)
            pick.clicked.connect(choose)
        elif isinstance(default, bool):
            w = QCheckBox(); w.setChecked(bool(value)); w.toggled.connect(lambda on: commit(bool(on)))
        elif isinstance(default, str) and (default.startswith("#") or key.endswith("color") or key in {"color2", "track", "fill", "stroke"}):
            w = ColorButton(value); w.changed.connect(lambda v: commit(v))
        elif isinstance(default, int):
            w = QSpinBox(); lo, hi = (-4000, 4000) if key in {"x", "y"} else (0, 4000) if key in {"w", "h"} else (0, 600)
            if key == "decimals":
                lo, hi = 0, 4
            w.setRange(lo, hi); w.setValue(int(value)); w.setKeyboardTracking(False); w.valueChanged.connect(lambda v: commit(int(v)))
        elif isinstance(default, float):
            w = QDoubleSpinBox(); w.setDecimals(2); rng = {"opacity": (0, 1, 0.05), "anim_speed": (0.1, 10, 0.1), "dim": (0, 0.95, 0.05),
                                                           "rotation": (-360, 360, 1), "start": (-360, 360, 5), "sweep": (-360, 360, 5),
                                                           "angle": (-360, 360, 5), "seconds": (5, 3600, 5)}.get(key, (-1e6, 1e6, 1))
            w.setRange(rng[0], rng[1]); w.setSingleStep(rng[2]); w.setValue(float(value)); w.setKeyboardTracking(False); w.valueChanged.connect(lambda v: commit(float(v)))
        else:
            w = QLineEdit(str(value)); w.editingFinished.connect(lambda w=w: commit(w.text()[:400]))
        w.setObjectName(f"studio2Field_{key}"); w.setMinimumWidth(60); w.setSizePolicy(QSizePolicy.Ignored, w.sizePolicy().verticalPolicy()); form.addRow(label, w)

    def provider_sensors(self) -> list[tuple[str, str]]:
        """Sensors chosen in the HWiNFO Sensors window (settings.sensor_favorites) with readable names."""
        favorites = list(getattr(getattr(self.owner, "settings", None), "sensor_favorites", []) or [])
        if not favorites:
            return []
        names = {}
        values = self._live_values()
        for item in (values.values() if isinstance(values, dict) else values or ()):
            definition = getattr(item, "definition", None)
            if definition is not None:
                names[definition.qualified_id] = f"{definition.name} ({definition.provider})"
        return [(qid, names.get(qid, qid.split(":", 1)[-1])) for qid in favorites if ":" in qid]

    def open_hwinfo(self) -> None:
        if self.owner is not None and hasattr(self.owner, "open_hwinfo_sensors"):
            self.owner.open_hwinfo_sensors(); self._last_values_at = 0.0; self._build_inspector(); self.request_render()

    # ------------------------------------------------------------------ rendering
    def request_render(self, fast: bool = False) -> None:
        if fast:
            self._render_now()
        elif not self._render_pending:
            self._render_pending = True; QTimer.singleShot(0, self._render_now)

    def _live_values(self):
        now = time.monotonic()
        if now - self._last_values_at > 0.45 and self.live_value_provider is not None:
            try:
                snapshot = self.live_value_provider()
                self._values = snapshot if isinstance(snapshot, dict) else (getattr(snapshot, "values", None) or {})
            except Exception:
                self._values = {}
            self._last_values_at = now
        return self._values

    def _resolved(self):
        from ..sensor_theme import SensorBindingResolver
        theme = Studio2Theme(self.doc); values = self._live_values()
        if not hasattr(self, "_resolver"):
            self._resolver = SensorBindingResolver()
        resolved = self._resolver.resolve_many(theme.bindings(), values) if values else {}
        stamp = time.monotonic()
        for binding, seconds in theme.history_durations().items():   # the editor keeps its own graph history
            samples = self._history.setdefault(binding, []); item = resolved.get(binding)
            if item is not None and item.available and isinstance(item.value, (int, float)):
                if not samples or stamp - samples[-1][0] >= 0.45:
                    samples.append((stamp, float(item.value)))
            while samples and samples[0][0] < stamp - seconds:
                samples.pop(0)
        return resolved

    def _render_now(self) -> None:
        self._render_pending = False; t0 = time.perf_counter()
        try:
            self.canvas.frame = self.renderer.render_qimage(self.doc, self._resolved(), history=self._history, asset_root=self.folder(),
                                                            transparent=self.doc["background"]["kind"] == "video")
            if self.doc["rotation"]:   # the canvas edits in design orientation
                from PySide6.QtGui import QTransform
                self.canvas.frame = self.canvas.frame.transformed(QTransform().rotate(-self.doc["rotation"]))
        except Exception as exc:  # never let a bad value break the editor
            self._set_status(f"Render error: {exc}")
        self._render_ms = (time.perf_counter() - t0) * 1000; self.canvas.update()

    def _tick(self) -> None:
        if not self.isVisible():
            return
        animated = Studio2Theme(self.doc).has_animation()
        interval = 66 if animated else 500
        if self.tick.interval() != interval:
            self.tick.setInterval(interval)
        self.request_render()

    # ------------------------------------------------------------------ status
    def _set_status(self, text: str) -> None:
        self.status.setText(text)

    def _update_title(self) -> None:
        layers = len(self.doc["layers"]); w, h = design_size(self.doc)
        self.status.setToolTip(f"{w}×{h} · {layers} layers · render {self._render_ms:.1f} ms")
        self.btn_save.setText("Save*" if self.dirty else "Save")
