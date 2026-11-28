"""Element palette, colour field and the context-sensitive property inspector."""

from __future__ import annotations

import json
from typing import Iterable

from PySide6.QtCore import QByteArray, QMimeData, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox,
    QFontComboBox, QFormLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from ..sensor_theme import (
    ELEMENT_TYPES, SUPPORTED_SENSOR_BINDINGS, ThemeElement, applicable_element_fields,
)
from .common import FRIENDLY_ELEMENT_NAMES, FRIENDLY_SENSOR_NAMES

class ElementPalette(QListWidget):
    addRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.SingleSelection); self.setDragEnabled(True)
        for kind in sorted(ELEMENT_TYPES, key=lambda value: FRIENDLY_ELEMENT_NAMES[value]):
            item = QListWidgetItem(FRIENDLY_ELEMENT_NAMES[kind]); item.setData(Qt.UserRole, kind); self.addItem(item)
        self.itemDoubleClicked.connect(lambda item: self.addRequested.emit(item.data(Qt.UserRole)))

    def startDrag(self, supported_actions) -> None:
        item = self.currentItem()
        if item is None: return
        mime = QMimeData(); mime.setData("application/x-oni-sensor-element", QByteArray(item.data(Qt.UserRole).encode("utf-8")))
        drag = QDrag(self); drag.setMimeData(mime); drag.exec(Qt.CopyAction)


class ThemeColorField(QWidget):
    changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(4)
        self.edit = QLineEdit(); self.button = QPushButton("●"); self.button.setFixedWidth(34)
        row.addWidget(self.edit, 1); row.addWidget(self.button)
        self.edit.editingFinished.connect(lambda: self.changed.emit(self.edit.text()))
        self.button.clicked.connect(self.choose)

    def setText(self, value: str) -> None:
        self.edit.setText(str(value)); self._swatch()

    def text(self) -> str: return self.edit.text()

    def _swatch(self) -> None:
        color = QColor(self.edit.text())
        self.button.setStyleSheet(f"color: {color.name() if color.isValid() else '#ffffff'}")

    def choose(self) -> None:
        initial = QColor(self.edit.text())
        color = QColorDialog.getColor(initial if initial.isValid() else QColor("white"), self, "Choose color", QColorDialog.ShowAlphaChannel)
        if color.isValid():
            value = color.name(QColor.HexArgb) if color.alpha() < 255 else color.name()
            # QColor writes #AARRGGBB; Phase 1 uses #RRGGBBAA.
            if len(value) == 9: value = f"#{value[3:]}{value[1:3]}"
            self.setText(value); self.changed.emit(value)


class SensorThemeProperties(QScrollArea):
    propertyChanged = Signal(str, object)
    resourceRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.element: ThemeElement | None = None; self.loading = False
        self.controls: dict[str, QWidget] = {}; self.rows: dict[str, tuple[QLabel, QWidget]] = {}; self.groups: dict[str, QGroupBox] = {}; self.field_groups: dict[str, str] = {}
        body = QWidget(); outer = QVBoxLayout(body); outer.setContentsMargins(8, 8, 8, 8); outer.setSpacing(8)
        self.title = QLabel("Select an element"); self.title.setObjectName("inspectorTitle"); self.title.setWordWrap(True); outer.addWidget(self.title)
        self._group(outer, "Geometry")
        self._line("name", "Name"); self._double("x", "X", -8192, 8192); self._double("y", "Y", -8192, 8192)
        self._double("width", "Width", 1, 8192); self._double("height", "Height", 1, 8192)
        self._double("rotation", "Rotation", -3600, 3600); self._double("opacity", "Opacity", 0, 1, .05, 2)
        self._check("visible", "Visible"); self._check("locked", "Locked"); self._spin("z_index", "Layer order", -1000000, 1000000); self._line("group_id", "Group")

        self._group(outer, "Typography")
        self._line("text", "Text"); self._font("font_family", "Font"); self._resource("font_file", "Packaged font", "font")
        self._double("font_size", "Font size", 1, 512); self._spin("font_weight", "Weight", 100, 900)
        self._check("italic", "Italic"); self._combo("alignment", "Alignment", (("Left", "left"), ("Center", "center"), ("Right", "right")))
        self._combo("vertical_alignment", "Vertical align", (("Top", "top"), ("Middle", "middle"), ("Bottom", "bottom")))
        self._double("letter_spacing", "Letter spacing", -50, 100, .5); self._color("text_color", "Text color")
        self._double("padding", "Padding", 0, 1000); self._color("text_outline_color", "Outline color"); self._double("text_outline_width", "Outline width", 0, 100)
        self._line("time_format", "Time format"); self._line("date_format", "Date format")

        self._group(outer, "Appearance")
        self._color("foreground_color", "Foreground"); self._color("background_color", "Background")
        self._line("fill_gradient", "Gradient colors")
        self._color("border_color", "Border color"); self._double("border_width", "Border width", 0, 100)
        self._double("corner_radius", "Corner radius", 0, 4096); self._check("shadow", "Shadow")
        self._color("shadow_color", "Shadow color"); self._double("shadow_offset_x", "Shadow X", -100, 100)
        self._double("shadow_offset_y", "Shadow Y", -100, 100); self._double("shadow_blur", "Shadow blur", 0, 100)
        self._check("glow", "Glow"); self._color("glow_color", "Glow color"); self._double("glow_strength", "Glow strength", 0, 100)

        self._group(outer, "Animation")
        self._combo("animation", "Animation", (("None", "none"), ("Smooth", "smooth"), ("Fade", "fade"), ("Pulse", "pulse")))
        self._double("animation_duration", "Duration", .05, 10, .05, 2)

        self._group(outer, "Sensor")
        self._sensor_combo(); self._line("unit", "Unit"); self._spin("decimal_precision", "Decimals", 0, 8)
        self._line("prefix", "Prefix"); self._line("suffix", "Suffix"); self._line("unavailable_text", "Unavailable text")
        self._double("minimum", "Minimum", -1000000, 1000000); self._double("maximum", "Maximum", -1000000, 1000000)
        self._optional("warning_threshold", "Warning threshold"); self._optional("critical_threshold", "Critical threshold")
        self._color("value_color", "Value color"); self._color("warning_color", "Warning color"); self._color("critical_color", "Critical color")

        self._group(outer, "Gauge / Bar")
        self._double("thickness", "Thickness", 1, 1000); self._double("start_angle", "Start angle", -3600, 3600)
        self._double("end_angle", "End angle", -3600, 3600)
        self._combo("direction", "Direction", (("Clockwise", "clockwise"), ("Counterclockwise", "counterclockwise"), ("Left to right", "left_to_right"), ("Right to left", "right_to_left"), ("Bottom to top", "bottom_to_top"), ("Top to bottom", "top_to_bottom")))
        self._color("track_color", "Track color")

        self._group(outer, "Graph")
        self._double("history_duration", "History seconds", 1, 86400); self._double("line_width", "Line width", 1, 100)
        self._check("fill", "Fill graph"); self._color("fill_color", "Fill color"); self._check("smoothing", "Smooth line")
        self._check("automatic_scale", "Automatic scale"); self._double("scale_min", "Scale minimum", -1000000, 1000000)
        self._double("scale_max", "Scale maximum", -1000000, 1000000)

        self._group(outer, "Image")
        self._resource("asset", "Image asset", "image")
        self._combo("image_fit", "Fit", (("Contain", "contain"), ("Cover", "cover"), ("Stretch", "stretch"), ("Crop", "crop")))
        self._line("crop", "Crop L,T,R,B")
        outer.addStretch(); self.setWidget(body); self.setWidgetResizable(True); self.setMinimumWidth(300); self.setMaximumWidth(370)

    def _group(self, outer: QVBoxLayout, title: str) -> None:
        group = QGroupBox(title); form = QFormLayout(group); form.setContentsMargins(8, 8, 8, 8); form.setSpacing(6)
        self.groups[title] = group; self.current_group = title; self.form = form; outer.addWidget(group)

    def _row(self, name: str, label: str, widget: QWidget) -> QWidget:
        title = QLabel(label); self.form.addRow(title, widget); self.controls[name] = widget; self.rows[name] = (title, widget); self.field_groups[name] = self.current_group; return widget

    def _line(self, name: str, label: str) -> None:
        widget = self._row(name, label, QLineEdit()); widget.editingFinished.connect(lambda n=name: self._commit(n))

    def _optional(self, name: str, label: str) -> None:
        self._line(name, label); self.controls[name].setPlaceholderText("Not set")

    def _spin(self, name: str, label: str, low: int, high: int) -> None:
        widget = QSpinBox(); widget.setRange(low, high); self._row(name, label, widget); widget.editingFinished.connect(lambda n=name: self._commit(n))

    def _double(self, name: str, label: str, low: float, high: float, step: float = 1, decimals: int = 2) -> None:
        widget = QDoubleSpinBox(); widget.setRange(low, high); widget.setSingleStep(step); widget.setDecimals(decimals)
        self._row(name, label, widget); widget.editingFinished.connect(lambda n=name: self._commit(n))

    def _check(self, name: str, label: str) -> None:
        widget = QCheckBox(); self._row(name, label, widget); widget.toggled.connect(lambda _value, n=name: self._commit(n))

    def _combo(self, name: str, label: str, values: Iterable[tuple[str, str]]) -> None:
        widget = QComboBox()
        for text, value in values: widget.addItem(text, value)
        self._row(name, label, widget); widget.currentIndexChanged.connect(lambda _index, n=name: self._commit(n))

    def _font(self, name: str, label: str) -> None:
        widget = QFontComboBox(); self._row(name, label, widget); widget.currentFontChanged.connect(lambda _font, n=name: self._commit(n))

    def _color(self, name: str, label: str) -> None:
        widget = ThemeColorField(); self._row(name, label, widget); widget.changed.connect(lambda _value, n=name: self._commit(n))

    def _resource(self, name: str, label: str, kind: str) -> None:
        container = QWidget(); row = QHBoxLayout(container); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(4)
        edit = QLineEdit(); edit.setReadOnly(True); choose = QPushButton("Choose…"); choose.setToolTip("Copy a resource into this user theme")
        row.addWidget(edit, 1); row.addWidget(choose); self._row(name, label, container); container._editor = edit
        choose.clicked.connect(lambda _checked=False, resource_kind=kind: self.resourceRequested.emit(resource_kind))

    def _sensor_combo(self) -> None:
        widget = QComboBox(); current_group = None
        for binding in SUPPORTED_SENSOR_BINDINGS:
            group = binding.split(".", 1)[0].title()
            if group != current_group:
                widget.addItem(f"— {group} —", None); widget.model().item(widget.count() - 1).setEnabled(False); current_group = group
            widget.addItem(FRIENDLY_SENSOR_NAMES.get(binding, binding), binding)
        self._row("sensor_binding", "Sensor", widget); widget.currentIndexChanged.connect(lambda _index: self._commit("sensor_binding"))

    def set_element(self, element: ThemeElement | None) -> None:
        self.element = element; self.loading = True
        self.title.setText(f"{FRIENDLY_ELEMENT_NAMES[element.type]} · {element.name}" if element else "Select an element")
        applicable = applicable_element_fields(element.type) | {"name"} if element else set()
        for name, (label, container) in self.rows.items():
            shown = name in applicable; label.setVisible(shown); container.setVisible(shown)
            if not shown or element is None: continue
            value = getattr(element, name)
            control = self.controls[name]
            if hasattr(control, "_editor"): control._editor.setText(str(value))
            elif isinstance(control, ThemeColorField): control.setText(str(value))
            elif isinstance(control, QLineEdit): control.setText(json.dumps(value) if name in {"crop","fill_gradient"} else "" if value is None else str(value))
            elif isinstance(control, QFontComboBox): control.setCurrentFont(QFont(str(value)))
            elif isinstance(control, QComboBox):
                index = control.findData(value); control.setCurrentIndex(index if index >= 0 else 0)
            elif isinstance(control, QCheckBox): control.setChecked(bool(value))
            else: control.setValue(value)
        for title, group in self.groups.items():
            group.setVisible(any(name in applicable and self.field_groups[name] == title for name in self.rows))
        self.loading = False

    def _value(self, name: str) -> object:
        control = self.controls[name]
        if isinstance(control, ThemeColorField): return control.text()
        if isinstance(control, QLineEdit):
            text = control.text().strip()
            if name in {"warning_threshold", "critical_threshold"}: return None if not text else float(text)
            if name in {"crop","fill_gradient"}: return json.loads(text)
            return text
        if isinstance(control, QFontComboBox): return control.currentFont().family()
        if isinstance(control, QComboBox): return control.currentData()
        if isinstance(control, QCheckBox): return control.isChecked()
        return control.value()

    def _commit(self, name: str) -> None:
        if self.loading or self.element is None: return
        try: self.propertyChanged.emit(name, self._value(name))
        except (ValueError, json.JSONDecodeError): self.set_element(self.element)
