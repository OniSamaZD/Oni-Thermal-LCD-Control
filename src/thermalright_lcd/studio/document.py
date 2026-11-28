"""Editable theme document: snapshot undo/redo, element operations, resources, media background, autosave."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
from typing import Callable, Iterable

from PIL import Image
from PySide6.QtCore import Signal, QObject

from ..sensor_theme import (
    DISPLAY_PRESETS, ELEMENT_TYPES, MEDIA_BACKGROUND_CAPABILITY, MEDIA_BACKGROUND_ENGINE_VERSION,
    SensorTheme,
    ThemeCanvas, ThemeElement, ThemeValidationError, applicable_element_fields, media_background_kind,
)
from ..sensor_theme_package import export_theme_package
from ..sensor_theme_renderer import SensorThemeRenderer
from ..sensor_theme_store import SensorThemeStore, StoredTheme
from ..theme_media import missing_media
from .components import COMPONENTS, MEDIA_PROJECT_LAYOUT, anchored_position, component_template
from .common import FRIENDLY_ELEMENT_NAMES, SAMPLE_SENSOR_VALUES, _is_animated, _same_file, _theme_signature

class SensorThemeDocument(QObject):
    """Editable theme state with snapshot command history and safe persistence."""

    themeChanged = Signal(object)
    dirtyChanged = Signal(bool)
    historyChanged = Signal(bool, bool)

    def __init__(self, store: SensorThemeStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self.theme: SensorTheme | None = None
        self.asset_root: Path | None = None
        self.built_in = False
        self._history: list[dict[str, object]] = []
        self._history_index = -1
        self._saved_signature = ""
        self._saved_raw: dict[str, object] | None = None
        self._interaction_before: dict[str, object] | None = None
        self.clipboard: list[dict[str, object]] = []

    @property
    def dirty(self) -> bool:
        return bool(self.theme and _theme_signature(self.theme) != self._saved_signature)

    @property
    def can_undo(self) -> bool:
        return self._history_index > 0

    @property
    def can_redo(self) -> bool:
        return 0 <= self._history_index < len(self._history) - 1

    def _emit_state(self) -> None:
        self.dirtyChanged.emit(self.dirty)
        self.historyChanged.emit(self.can_undo, self.can_redo)

    def load(self, stored: StoredTheme) -> None:
        self.theme = SensorTheme.from_dict(stored.theme.to_dict())
        self.asset_root = stored.root
        self.built_in = stored.built_in
        snapshot = self.theme.to_dict()
        self._history = [deepcopy(snapshot)]
        self._history_index = 0
        self._saved_signature = _theme_signature(self.theme)
        self._saved_raw = deepcopy(snapshot)
        self._interaction_before = None
        self.themeChanged.emit(self.theme)
        self._emit_state()

    def new(self, name: str, preset: str = "0416:5408", *, width: int | None = None, height: int | None = None) -> SensorTheme:
        self.theme = self.store.create(name, preset=preset, width=width, height=height)
        self.asset_root = self.store.user_directory / self.theme.id
        self.built_in = False
        self._history = [deepcopy(self.theme.to_dict())]
        self._history_index = 0
        self._saved_signature = ""
        self._saved_raw = None
        self.themeChanged.emit(self.theme)
        self._emit_state()
        return self.theme

    def _replace(self, raw: dict[str, object], *, emit: bool = True) -> None:
        self.theme = SensorTheme.from_dict(deepcopy(raw))
        if emit:
            self.themeChanged.emit(self.theme)
            self._emit_state()

    def _record(self, before: dict[str, object]) -> bool:
        if self.theme is None or self.theme.to_dict() == before:
            return False
        self._history = self._history[:self._history_index + 1]
        self._history.append(deepcopy(self.theme.to_dict()))
        self._history_index += 1
        self.themeChanged.emit(self.theme)
        self._emit_state()
        return True

    def mutate(self, callback: Callable[[SensorTheme], None]) -> bool:
        if self.theme is None:
            return False
        before = deepcopy(self.theme.to_dict())
        callback(self.theme)
        # Reconstruct once so every edit passes the Phase 1 validator.
        self.theme = SensorTheme.from_dict(self.theme.to_dict())
        return self._record(before)

    def begin_interaction(self) -> None:
        if self.theme is not None and self._interaction_before is None:
            self._interaction_before = deepcopy(self.theme.to_dict())

    def end_interaction(self) -> bool:
        before, self._interaction_before = self._interaction_before, None
        return self._record(before) if before is not None else False

    def preview_changed(self) -> None:
        self.dirtyChanged.emit(self.dirty)

    def undo(self) -> bool:
        if not self.can_undo:
            return False
        self._history_index -= 1
        self._replace(self._history[self._history_index])
        return True

    def redo(self) -> bool:
        if not self.can_redo:
            return False
        self._history_index += 1
        self._replace(self._history[self._history_index])
        return True

    def discard_changes(self) -> bool:
        if self._saved_raw is None:
            return False
        snapshot = deepcopy(self._saved_raw)
        self._history = [deepcopy(snapshot)]; self._history_index = 0
        self._replace(snapshot)
        return True

    def element(self, element_id: str) -> ThemeElement | None:
        return next((item for item in self.theme.elements if item.id == element_id), None) if self.theme else None

    def _unique_element_id(self, base: str) -> str:
        existing = {item.id for item in self.theme.elements} if self.theme else set()
        clean = "".join(character if character.isalnum() else "-" for character in base.casefold()).strip("-") or "element"
        candidate = clean[:48]
        index = 2
        while candidate in existing:
            candidate = f"{clean[:44]}-{index}"
            index += 1
        return candidate

    def _resource_root_for_edit(self) -> Path:
        if self.theme is None:
            raise ThemeValidationError("no theme is open")
        if not self.built_in and self.asset_root is not None:
            root = self.asset_root
        else:
            root = self.store.user_directory / ".editor-work" / self.theme.id
            self.asset_root = root
        root.mkdir(parents=True, exist_ok=True)
        return root

    def ensure_placeholder_asset(self) -> str:
        relative = "assets/placeholder.png"
        target = self._resource_root_for_edit() / "assets" / "placeholder.png"
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            image = Image.new("RGBA", (160, 96), "#071522")
            image.save(target, "PNG")
        return relative

    def add_resource_file(self, source: Path, *, font: bool = False) -> str:
        source = Path(source)
        if not source.is_file():
            raise ThemeValidationError("selected resource does not exist")
        allowed = {".ttf", ".otf"} if font else {".png", ".jpg", ".jpeg", ".webp", ".gif"}
        if source.suffix.casefold() not in allowed:
            raise ThemeValidationError("selected resource type is not supported")
        folder = "fonts" if font else "assets"
        destination_dir = self._resource_root_for_edit() / folder
        destination_dir.mkdir(parents=True, exist_ok=True)
        stem = "".join(character if character.isalnum() or character in "-_" else "-" for character in source.stem)[:48] or "resource"
        destination = destination_dir / f"{stem}{source.suffix.casefold()}"
        index = 2
        while destination.exists() and destination.resolve() != source.resolve():
            destination = destination_dir / f"{stem}-{index}{source.suffix.casefold()}"; index += 1
        if destination.resolve() != source.resolve(): shutil.copy2(source, destination)
        return f"{folder}/{destination.name}"

    def add_element(self, element_type: str, position: tuple[float, float] | None = None) -> ThemeElement:
        if self.theme is None or element_type not in ELEMENT_TYPES:
            raise ThemeValidationError(f"unsupported element type: {element_type}")
        x, y = position or (self.theme.canvas.width * .1, self.theme.canvas.height * .15)
        width, height = (260, 70)
        raw: dict[str, object] = {
            "id": self._unique_element_id(element_type), "name": FRIENDLY_ELEMENT_NAMES[element_type],
            "type": element_type, "x": round(x), "y": round(y), "width": width, "height": height,
        }
        if element_type == "text":
            raw.update(text="Your text", font_size=32, font_weight=600)
        elif element_type in {"sensor_value", "sensor_label", "sensor_label_value", "value_unit"}:
            raw.update(sensor_binding="cpu.usage", text="CPU USAGE" if element_type == "sensor_label" else "", font_size=30)
        elif element_type in {"image", "icon"}:
            raw.update(asset=self.ensure_placeholder_asset(), width=220, height=120)
        elif element_type in {"progress_bar", "progress_indicator", "horizontal_bar"}:
            raw.update(sensor_binding="cpu.usage", width=360, height=28, direction="left_to_right", corner_radius=12)
        elif element_type == "vertical_bar":
            raw.update(sensor_binding="cpu.usage", width=36, height=220, direction="bottom_to_top", corner_radius=12)
        elif element_type in {"ring_gauge", "arc_gauge"}:
            raw.update(sensor_binding="cpu.usage", width=220, height=220, thickness=18)
        elif element_type in {"line_graph", "area_graph"}:
            raw.update(sensor_binding="cpu.usage", width=440, height=180, fill=element_type=="area_graph", background_color="#071522", border_color="#164B67", border_width=1)
        elif element_type == "clock":
            raw.update(width=280, text="", font_size=42, font_weight=600, alignment="center")
        elif element_type == "date":
            raw.update(width=360, text="", font_size=26, alignment="center")
        elif element_type=="fps":raw.update(sensor_binding="game.fps",unit="FPS",width=240,font_size=38)
        elif element_type=="frametime":raw.update(sensor_binding="game.frametime",unit="ms",width=260,font_size=36,decimal_precision=1)
        element = ThemeElement.from_dict(raw)
        max_x = max(0, self.theme.canvas.width - element.width)
        max_y = max(0, self.theme.canvas.height - element.height)
        element.x, element.y = min(max_x, element.x), min(max_y, element.y)
        self.mutate(lambda theme: theme.elements.append(element))
        return self.element(element.id)

    def delete(self, element_ids: Iterable[str]) -> bool:
        selected = set(element_ids)
        return self.mutate(lambda theme: setattr(theme, "elements", [item for item in theme.elements if item.id not in selected]))

    def copy(self, element_ids: Iterable[str]) -> None:
        selected = set(element_ids)
        self.clipboard = [deepcopy(item.to_dict()) for item in self.theme.elements if item.id in selected] if self.theme else []

    def paste(self) -> list[str]:
        if not self.theme or not self.clipboard:
            return []
        created: list[ThemeElement] = []
        for raw in self.clipboard:
            item = dict(raw)
            item["id"] = self._unique_element_id(str(item.get("id", "element")))
            item["name"] = f"{item.get('name', 'Element')} Copy"
            item["x"] = min(self.theme.canvas.width - float(item["width"]), float(item["x"]) + 16)
            item["y"] = min(self.theme.canvas.height - float(item["height"]), float(item["y"]) + 16)
            created.append(ThemeElement.from_dict(item))
        self.mutate(lambda theme: theme.elements.extend(created))
        return [item.id for item in created]

    def duplicate_elements(self, element_ids: Iterable[str]) -> list[str]:
        self.copy(element_ids)
        return self.paste()

    def set_property(self, element_id: str, name: str, value: object) -> bool:
        current = self.element(element_id)
        if current is None or name not in applicable_element_fields(current.type):
            return False
        raw = current.to_dict()
        raw[name] = value
        replacement = ThemeElement.from_dict(raw)
        def apply(theme: SensorTheme) -> None:
            index = next(index for index, item in enumerate(theme.elements) if item.id == element_id)
            theme.elements[index] = replacement
        return self.mutate(apply)

    def reorder(self, element_ids: Iterable[str], operation: str) -> bool:
        selected = set(element_ids)
        if not self.theme or not selected:
            return False
        def apply(theme: SensorTheme) -> None:
            values = [item.z_index for item in theme.elements] or [0]
            for item in theme.elements:
                if item.id not in selected:
                    continue
                if operation == "front": item.z_index = max(values) + 1
                elif operation == "back": item.z_index = min(values) - 1
                elif operation == "forward": item.z_index += 1
                elif operation == "backward": item.z_index -= 1
        return self.mutate(apply)

    def set_layer_order(self, top_to_bottom: Iterable[str]) -> bool:
        """Apply a complete layer order (first id = front-most) as one undoable step; z values become 0..n-1."""
        order = list(top_to_bottom)
        if not self.theme or sorted(order) != sorted(item.id for item in self.theme.elements):
            return False
        rank = {element_id: len(order) - 1 - index for index, element_id in enumerate(order)}
        def apply(theme: SensorTheme) -> None:
            for item in theme.elements: item.z_index = rank[item.id]
        return self.mutate(apply)

    def align(self, element_ids: Iterable[str], operation: str, target_id: str | None = None) -> bool:
        selected_ids = set(element_ids)
        selected = [item for item in self.theme.elements if item.id in selected_ids] if self.theme else []
        if len(selected) < 2 and operation not in {"center_h", "center_v", "center"}:
            return False
        
        # Target-relative operations can work with a single element
        target_relative_ops = {
            "center_in_target", "center_in_target_h", "center_in_target_v",
            "align_to_target_left", "align_to_target_right", "align_to_target_top", "align_to_target_bottom",
            "center_on_target", "center_on_target_h", "center_on_target_v",
            "align_to_target_hcenter", "align_to_target_vcenter",
        }
        all_operations = {
            "left", "hcenter", "right", "top", "vcenter", "bottom",
            "center_h", "center_v", "center", "distribute_h", "distribute_v",
            "center_in_target", "center_in_target_h", "center_in_target_v",
            "align_to_target_left", "align_to_target_right", "align_to_target_top", "align_to_target_bottom",
            "center_on_target", "center_on_target_h", "center_on_target_v",
            "align_to_target_hcenter", "align_to_target_vcenter",
        }
        
        # Target-relative ops need a target
        if operation in target_relative_ops:
            if not target_id:
                raise ThemeValidationError(f"operation '{operation}' requires a target_id")
            target = next((item for item in self.theme.elements if item.id == target_id), None)
            if not target:
                raise ThemeValidationError(f"target element '{target_id}' not found")
        elif operation not in {"left", "hcenter", "right", "top", "vcenter", "bottom", 
                               "center_h", "center_v", "center", "distribute_h", "distribute_v"}:
            raise ThemeValidationError(f"unsupported alignment operation: {operation}")
        
        selected_ids = set(element_ids)
        selected = [item for item in self.theme.elements if item.id in selected_ids] if self.theme else []
        if len(selected) < 2 and operation not in {"center_h", "center_v", "center"}:
            return False

        target = None
        if target_id:
            target = next((item for item in self.theme.elements if item.id == target_id), None)
            if not target:
                raise ThemeValidationError(f"target element '{target_id}' not found")

        def apply(_theme: SensorTheme) -> None:
            canvas = _theme.canvas
            left = min(item.x for item in selected); right = max(item.x + item.width for item in selected)
            top = min(item.y for item in selected); bottom = max(item.y + item.height for item in selected)
            if operation == "left":
                for item in selected: item.x = left
            elif operation == "hcenter":
                center = (left + right) / 2
                for item in selected: item.x = center - item.width / 2
            elif operation == "right":
                for item in selected: item.x = right - item.width
            elif operation == "top":
                for item in selected: item.y = top
            elif operation == "vcenter":
                center = (top + bottom) / 2
                for item in selected: item.y = center - item.height / 2
            elif operation == "bottom":
                for item in selected: item.y = bottom - item.height
            elif operation == "center_h":
                cx = canvas.width / 2
                for item in selected: item.x = cx - item.width / 2
            elif operation == "center_v":
                cy = canvas.height / 2
                for item in selected: item.y = cy - item.height / 2
            elif operation == "center":
                cx = canvas.width / 2
                cy = canvas.height / 2
                for item in selected:
                    item.x = cx - item.width / 2
                    item.y = cy - item.height / 2
            elif operation == "center_in_target":
                if not target: return
                cx = target.x + target.width / 2
                cy = target.y + target.height / 2
                for item in selected:
                    item.x = cx - item.width / 2
                    item.y = cy - item.height / 2
            elif operation == "center_in_target_h":
                if not target: return
                cx = target.x + target.width / 2
                for item in selected: item.x = cx - item.width / 2
            elif operation == "center_in_target_v":
                if not target: return
                cy = target.y + target.height / 2
                for item in selected: item.y = cy - item.height / 2
            elif operation == "align_to_target_left":
                if not target: return
                for item in selected: item.x = target.x
            elif operation == "align_to_target_right":
                if not target: return
                for item in selected: item.x = target.x + target.width - item.width
            elif operation == "align_to_target_top":
                if not target: return
                for item in selected: item.y = target.y
            elif operation == "align_to_target_bottom":
                if not target: return
                for item in selected: item.y = target.y + target.height - item.height
            elif operation == "center_on_target":
                if not target: return
                cx = target.x + target.width / 2
                cy = target.y + target.height / 2
                for item in selected:
                    item.x = cx - item.width / 2
                    item.y = cy - item.height / 2
            elif operation == "center_on_target_h":
                if not target: return
                cx = target.x + target.width / 2
                for item in selected: item.x = cx - item.width / 2
            elif operation == "center_on_target_v":
                if not target: return
                cy = target.y + target.height / 2
                for item in selected: item.y = cy - item.height / 2
            elif operation == "align_to_target_hcenter":
                if not target: return
                cx = target.x + target.width / 2
                for item in selected: item.x = cx - item.width / 2
            elif operation == "align_to_target_vcenter":
                if not target: return
                cy = target.y + target.height / 2
                for item in selected: item.y = cy - item.height / 2
            elif operation == "distribute_h":
                ordered = sorted(selected, key=lambda item: item.x)
                gap = (right - left - sum(item.width for item in ordered)) / (len(ordered) - 1)
                cursor = left
                for item in ordered: item.x, cursor = cursor, cursor + item.width + gap
            elif operation == "distribute_v":
                ordered = sorted(selected, key=lambda item: item.y)
                gap = (bottom - top - sum(item.height for item in ordered)) / (len(ordered) - 1)
                cursor = top
                for item in ordered: item.y, cursor = cursor, cursor + item.height + gap
            elif operation == "center_h":
                cx = canvas.width / 2
                for item in selected: item.x = cx - item.width / 2
            elif operation == "center_v":
                cy = canvas.height / 2
                for item in selected: item.y = cy - item.height / 2
            elif operation == "center":
                cx = canvas.width / 2
                cy = canvas.height / 2
                for item in selected:
                    item.x = cx - item.width / 2
                    item.y = cy - item.height / 2
            elif operation == "distribute_h":
                ordered = sorted(selected, key=lambda item: item.x)
                gap = (right - left - sum(item.width for item in ordered)) / (len(ordered) - 1)
                cursor = left
                for item in ordered: item.x, cursor = cursor, cursor + item.width + gap
            else:
                ordered = sorted(selected, key=lambda item: item.y)
                gap = (bottom - top - sum(item.height for item in ordered)) / (len(ordered) - 1)
                cursor = top
                for item in ordered: item.y, cursor = cursor, cursor + item.height + gap
        return self.mutate(apply)

    # -------------------------------------------------------------------------
    # Intelligent Semantic Alignment System
    # -------------------------------------------------------------------------
    
    def _element_semantic_role(self, element: ThemeElement) -> str:
        """Determine the semantic role of an element based on its properties."""
        # Check element type first for structural elements (gauges, graphs)
        etype = element.type
        ename = element.name.lower() if element.name else ""
        eid = element.id.lower() if element.id else ""
        
        if etype in {"arc_gauge", "ring_gauge"}:
            if "cpu" in ename or "cpu" in eid: return "cpu_gauge"
            if "gpu" in ename or "gpu" in eid: return "gpu_gauge"
            return "gauge"
        if etype in {"line_graph", "area_graph"}:
            if "cpu" in ename or "cpu" in eid: return "cpu_history"
            if "gpu" in ename or "gpu" in eid: return "gpu_history"
            return "history_graph"
        
        # Check sensor binding for sensor elements
        if element.sensor_binding:
            binding = element.sensor_binding.lower()
            if "cpu" in binding and "temp" in binding: return "cpu_temperature"
            if "gpu" in binding and "temp" in binding: return "gpu_temperature"
            if "cpu" in binding and ("usage" in binding or "load" in binding): return "cpu_usage"
            if "gpu" in binding and ("usage" in binding or "load" in binding): return "gpu_usage"
            if "cpu" in binding and "clock" in binding: return "cpu_clock"
            if "gpu" in binding and "clock" in binding: return "gpu_clock"
            if "fan" in binding and "cpu" in binding: return "cpu_fan"
            if "fan" in binding and "gpu" in binding: return "gpu_fan"
            if "memory" in binding or "ram" in binding: return "memory"
            if "vram" in binding or "gpu.memory" in binding: return "vram"
            if "fps" in binding: return "fps"
            if "frametime" in binding: return "frametime"
            if "network" in binding: return "network"
            if "storage" in binding: return "storage"
        
        # Check element type and name for sensor elements
        if etype in {"sensor_value", "sensor_label", "sensor_label_value", "value_unit", "text"}:
            if any(k in ename or k in eid for k in ("temp", "temperature")):
                if "cpu" in ename or "cpu" in eid: return "cpu_temperature"
                if "gpu" in ename or "gpu" in eid: return "gpu_temperature"
                return "temperature"
            if any(k in ename or k in eid for k in ("usage", "load", "util")):
                if "cpu" in ename or "cpu" in eid: return "cpu_usage"
                if "gpu" in ename or "gpu" in eid: return "gpu_usage"
                return "usage"
            if any(k in ename or k in eid for k in ("clock", "freq", "mhz", "ghz")):
                if "cpu" in ename or "cpu" in eid: return "cpu_clock"
                if "gpu" in ename or "gpu" in eid: return "gpu_clock"
                return "clock"
            if "fan" in ename or "fan" in eid or "rpm" in ename:
                if "cpu" in ename or "cpu" in eid: return "cpu_fan"
                if "gpu" in ename or "gpu" in eid: return "gpu_fan"
                return "fan"
            if "memory" in ename or "ram" in ename or "memory" in eid:
                return "memory"
            if "vram" in ename or "vram" in eid:
                return "vram"
            if "fps" in ename or "fps" in eid:
                return "fps"
            if "frametime" in ename or "frametime" in eid:
                return "frametime"
            if etype == "clock": return "clock"
            if etype == "date": return "date"
        
        # Visual elements
        if etype in {"image", "icon"}: return "artwork"
        if etype in {"progress_bar", "progress_indicator", "horizontal_bar", "vertical_bar"}: return "bar"
        
        return "unknown"

    def _detect_visual_regions(self) -> dict[str, dict]:
        """Detect visual regions in the theme: gauge centers, text-safe areas, panel regions, etc."""
        if not self.theme:
            return {}
        
        regions = {
            "gauge_centers": {},      # {role: (cx, cy, radius)}
            "gauge_bounds": {},       # {role: (x, y, w, h)}
            "text_safe_areas": [],    # List of (x, y, w, h) where text can go
            "history_areas": [],      # List of (x, y, w, h) for history graphs
            "panel_areas": [],        # List of (x, y, w, h) for content panels
            "decorative_areas": [],   # List of (x, y, w, h) for decorative elements
            "reserved_spacing": [],   # List of (x, y, w, h) for spacing/margins
        }
        
        canvas_w, canvas_h = self.theme.canvas.width, self.theme.canvas.height
        
        for element in self.theme.elements:
            if not element.visible:
                continue
                
            role = self._element_semantic_role(element)
            ex, ey, ew, eh = element.x, element.y, element.width, element.height
            cx, cy = ex + ew / 2, ey + eh / 2
            
            if role.endswith("_gauge") or element.type in {"arc_gauge", "ring_gauge"}:
                radius = min(ew, eh) / 2
                regions["gauge_centers"][role] = (cx, cy, radius)
                regions["gauge_bounds"][role] = (ex, ey, ew, eh)
                # Text-safe area is the inner circle of the gauge
                inner_radius = radius * 0.7
                regions["text_safe_areas"].append((cx - inner_radius, cy - inner_radius, inner_radius * 2, inner_radius * 2))
            
            elif role.endswith("_history") or element.type in {"line_graph", "area_graph"}:
                regions["history_areas"].append((ex, ey, ew, eh))
            
            elif role in {"artwork", "image", "icon"} and ew > 100 and eh > 100:
                regions["decorative_areas"].append((ex, ey, ew, eh))
            
            elif role in {"memory", "vram", "fps", "clock", "date", "fan", "cpu_fan", "gpu_fan"}:
                # These are typically panel-based elements
                regions["panel_areas"].append((ex, ey, ew, eh))
            
            elif element.type in {"sensor_value", "sensor_label", "sensor_label_value", "value_unit", "text", "clock", "date", "fps", "frametime"}:
                # Text elements define text-safe areas
                regions["text_safe_areas"].append((ex, ey, ew, eh))
        
        # Add canvas margins as reserved spacing
        margin = min(canvas_w, canvas_h) * 0.02
        regions["reserved_spacing"].extend([
            (0, 0, canvas_w, margin),                    # Top
            (0, canvas_h - margin, canvas_w, margin),    # Bottom
            (0, 0, margin, canvas_h),                    # Left
            (canvas_w - margin, 0, margin, canvas_h),    # Right
        ])
        
        return regions

    def _find_smart_targets(self, element: ThemeElement) -> list[tuple[str, str, float]]:
        """
        Find compatible target regions for an element.
        Returns list of (target_id, reason, confidence) sorted by confidence.
        """
        if not self.theme:
            return []
        
        role = self._element_semantic_role(element)
        regions = self._detect_visual_regions()
        targets = []
        
        # Direct gauge association for sensor values
        if role in {"cpu_temperature", "cpu_usage", "cpu_clock", "cpu_fan"}:
            gauge_role = "cpu_gauge"
            if gauge_role in regions["gauge_centers"]:
                cx, cy, radius = regions["gauge_centers"][gauge_role]
                # Find the actual gauge element
                for e in self.theme.elements:
                    if self._element_semantic_role(e) == "cpu_gauge":
                        targets.append((e.id, f"CPU gauge center for {role}", 0.95))
                        break
        
        elif role in {"gpu_temperature", "gpu_usage", "gpu_clock", "gpu_fan"}:
            gauge_role = "gpu_gauge"
            if gauge_role in regions["gauge_centers"]:
                for e in self.theme.elements:
                    if self._element_semantic_role(e) == "gpu_gauge":
                        targets.append((e.id, f"GPU gauge center for {role}", 0.95))
                        break
        
        # History graphs for usage/clock values (alternative placement)
        if role in {"cpu_usage", "cpu_clock"}:
            for e in self.theme.elements:
                if self._element_semantic_role(e) == "cpu_history":
                    targets.append((e.id, f"CPU history graph for {role}", 0.7))
        
        if role in {"gpu_usage", "gpu_clock"}:
            for e in self.theme.elements:
                if self._element_semantic_role(e) == "gpu_history":
                    targets.append((e.id, f"GPU history graph for {role}", 0.7))
        
        # Panel areas for memory, vram, fps, clock, date, fan
        if role in {"memory", "vram", "fps", "clock", "date", "fan", "cpu_fan", "gpu_fan"}:
            for i, (px, py, pw, ph) in enumerate(regions["panel_areas"]):
                # Find element covering this panel area
                for e in self.theme.elements:
                    if (e.x <= px and e.y <= py and 
                        e.x + e.width >= px + pw and e.y + e.height >= py + ph):
                        targets.append((e.id, f"Panel area for {role}", 0.8))
                        break
        
        # Fallback: any gauge for temperature/usage/clock
        if role.endswith("_temperature") or role.endswith("_usage") or role.endswith("_clock"):
            for e in self.theme.elements:
                if e.type in {"arc_gauge", "ring_gauge"} and e.id not in [t[0] for t in targets]:
                    targets.append((e.id, f"Fallback gauge for {role}", 0.5))
        
        # Canvas center as last resort
        if not targets:
            targets.append(("canvas_center", "Canvas center (fallback)", 0.3))
        
        return targets

    def smart_align_preview(self, element_ids: Iterable[str]) -> dict[str, tuple[float, float, str, float]]:
        """
        Calculate smart alignment positions for selected elements without applying.
        Returns dict of {element_id: (new_x, new_y, target_id, confidence)}.
        """
        if not self.theme:
            return {}
        
        selected_ids = set(element_ids)
        selected = [item for item in self.theme.elements if item.id in selected_ids]
        if not selected:
            return {}
        
        results = {}
        for element in selected:
            targets = self._find_smart_targets(element)
            if not targets:
                results[element.id] = (element.x, element.y, "none", 0.0)
                continue
            
            best_target_id, reason, confidence = targets[0]
            
            if best_target_id == "canvas_center":
                cx = self.theme.canvas.width / 2
                cy = self.theme.canvas.height / 2
                new_x = cx - element.width / 2
                new_y = cy - element.height / 2
            else:
                target = next((e for e in self.theme.elements if e.id == best_target_id), None)
                if target:
                    # Center in target by default for sensor values
                    if element.type in {"sensor_value", "sensor_label", "sensor_label_value", "value_unit", "text", "clock", "date", "fps", "frametime"}:
                        new_x = target.x + target.width / 2 - element.width / 2
                        new_y = target.y + target.height / 2 - element.height / 2
                    else:
                        new_x = target.x + target.width / 2 - element.width / 2
                        new_y = target.y + target.height / 2 - element.height / 2
                else:
                    new_x, new_y = element.x, element.y
            
            results[element.id] = (round(new_x, 1), round(new_y, 1), best_target_id, confidence)
        
        return results

    def smart_align(self, element_ids: Iterable[str], *, apply: bool = True) -> dict[str, tuple[float, float, str, float]]:
        """
        Perform smart alignment on selected elements.
        If apply=True, actually moves the elements. If apply=False, returns preview only.
        Returns dict of {element_id: (new_x, new_y, target_id, confidence)}.
        """
        preview = self.smart_align_preview(element_ids)
        
        if not apply:
            return preview
        
        if not self.theme or not preview:
            return preview
        
        def apply_changes(_theme: SensorTheme) -> None:
            for element_id, (new_x, new_y, target_id, confidence) in preview.items():
                element = next((e for e in _theme.elements if e.id == element_id), None)
                if element:
                    # Clamp to canvas bounds
                    max_x = max(0, _theme.canvas.width - element.width)
                    max_y = max(0, _theme.canvas.height - element.height)
                    element.x = max(0, min(max_x, new_x))
                    element.y = max(0, min(max_y, new_y))
        
        self.mutate(apply_changes)
        return preview

    def show_detected_regions(self) -> dict:
        """Return visual region data for debugging/visualization."""
        return self._detect_visual_regions()

    def get_element_center(self, element_id: str) -> tuple[float, float] | None:
        """Get the center coordinates of an element."""
        element = self.element(element_id)
        if not element:
            return None
        return (element.x + element.width / 2, element.y + element.height / 2)

    def get_target_center(self, target_id: str) -> tuple[float, float] | None:
        """Get the center coordinates of a target element."""
        if target_id == "canvas_center" and self.theme:
            return (self.theme.canvas.width / 2, self.theme.canvas.height / 2)
        return self.get_element_center(target_id)

    def set_flag(self, element_ids: Iterable[str], name: str, value: bool) -> bool:
        selected = set(element_ids)
        return self.mutate(lambda theme: [setattr(item, name, bool(value)) for item in theme.elements if item.id in selected])

    def group(self, element_ids: Iterable[str], group_id: str | None = None) -> str:
        selected=set(element_ids)
        if not self.theme or len(selected)<2:return ""
        if group_id is None:
            existing={item.group_id for item in self.theme.elements if item.group_id};index=1;group_id="group"
            while group_id in existing:index+=1;group_id=f"group-{index}"
        self.mutate(lambda theme:[setattr(item,"group_id",group_id) for item in theme.elements if item.id in selected])
        return group_id

    def ungroup(self, element_ids: Iterable[str]) -> bool:
        selected=set(element_ids)
        return self.mutate(lambda theme:[setattr(item,"group_id","") for item in theme.elements if item.id in selected])

    def group_members(self, element_id: str) -> list[str]:
        element=self.element(element_id)
        if not element or not element.group_id:return [element_id] if element else []
        return [item.id for item in self.theme.elements if item.group_id==element.group_id]

    def transform_group(self, element_ids: Iterable[str], *, dx: float = 0, dy: float = 0, scale: float = 1.0) -> bool:
        selected=set(element_ids)
        if not self.theme or scale<=0:return False
        members=[item for item in self.theme.elements if item.id in selected or (item.group_id and any(other.id in selected and other.group_id==item.group_id for other in self.theme.elements))]
        if not members:return False
        left=min(item.x for item in members);top=min(item.y for item in members)
        def apply(_theme: SensorTheme) -> None:
            for item in members:
                item.x=left+(item.x-left)*scale+dx;item.y=top+(item.y-top)*scale+dy
                item.width*=scale;item.height*=scale
        return self.mutate(apply)

    def create_template(self, element_ids: Iterable[str], name: str) -> dict[str, object]:
        selected=set(element_ids);elements=[item for item in self.theme.elements if item.id in selected] if self.theme else []
        if not elements:raise ThemeValidationError("a template requires at least one element")
        left=min(item.x for item in elements);top=min(item.y for item in elements)
        raw=[]
        for element in elements:
            value=element.to_dict();value["x"]=float(value["x"])-left;value["y"]=float(value["y"])-top;raw.append(value)
        return {"name":str(name)[:128],"elements":raw}

    def insert_template(self, template: dict[str, object], position: tuple[float,float]=(0,0)) -> list[str]:
        if not self.theme:return []
        used_groups={item.group_id for item in self.theme.elements if item.group_id}
        group_id=self._unique_element_id("group");index=2
        while group_id in used_groups:group_id=f"group-{index}";index+=1
        created=[]
        for source in template.get("elements",[]):
            raw=deepcopy(source);raw["id"]=self._unique_element_id(str(raw.get("id","element")));raw["group_id"]=group_id
            raw["x"]=float(raw.get("x",0))+position[0];raw["y"]=float(raw.get("y",0))+position[1];created.append(ThemeElement.from_dict(raw))
        self.mutate(lambda theme:theme.elements.extend(created));return [item.id for item in created]

    def insert_component(self, key: str, position: tuple[float, float] | None = None) -> list[str]:
        """Insert a ready-made sensor component as one grouped, undoable step (centred when no position is given)."""
        if self.theme is None:
            return []
        if key not in COMPONENTS:
            raise ThemeValidationError(f"unknown component: {key}")
        canvas = (self.theme.canvas.width, self.theme.canvas.height)
        template = component_template(key, canvas[1])
        return self.insert_template(template, position if position is not None else anchored_position(template, canvas, .5, .5))

    def new_from_media(self, path: Path, preset: str = "0416:5408", name: str | None = None,
                       components: Iterable[tuple[str, float, float]] = MEDIA_PROJECT_LAYOUT) -> SensorTheme:
        """New project whose background is the chosen photo, GIF or video, with a starter set of live sensor components."""
        path = Path(path)
        if not media_background_kind(path.name):
            raise ThemeValidationError("choose a photo, GIF or video file")
        title = name or path.stem.replace("_", " ").replace("-", " ").strip().title() or "Media Project"
        self.new(title, preset)
        self.import_background(path)
        canvas = (self.theme.canvas.width, self.theme.canvas.height)
        for key, fx, fy in components:
            template = component_template(key, canvas[1])
            self.insert_template(template, anchored_position(template, canvas, fx, fy))
        return self.theme

    def change_canvas(self, preset: str, *, width: int | None = None, height: int | None = None, scale: bool = True) -> bool:
        if self.theme is None:
            return False
        if preset in DISPLAY_PRESETS:
            width, height = DISPLAY_PRESETS[preset]
        if width is None or height is None:
            raise ThemeValidationError("custom canvas requires width and height")
        old_width, old_height = self.theme.canvas.width, self.theme.canvas.height
        def apply(theme: SensorTheme) -> None:
            if scale:
                sx, sy = width / old_width, height / old_height
                for item in theme.elements:
                    item.x *= sx; item.y *= sy; item.width *= sx; item.height *= sy
                    if item.type in {"text", "sensor_value", "sensor_label", "clock", "date"}:
                        item.font_size = max(1, item.font_size * min(sx, sy))
            theme.canvas = ThemeCanvas(width, height, preset, theme.canvas.scale_mode)
        return self.mutate(apply)

    def _copy_resources(self, destination: Path) -> None:
        if self.theme is None:
            return
        references = {value for element in self.theme.elements for value in (element.asset, element.font_file) if value}
        if self.theme.background_asset: references.add(self.theme.background_asset)
        if self.theme.background_media: references.add(self.theme.background_media)
        for reference in references:
            source = self.asset_root.joinpath(*reference.split("/")) if self.asset_root else None
            target = destination.joinpath(*reference.split("/"))
            if (source is None or not source.is_file()) and reference == self.theme.background_media:
                continue  # missing media is reported by the editor and can be relinked; it must not block saving
            if source is None or not source.is_file():
                raise ThemeValidationError(f"referenced theme resource is missing: {reference}")
            if source.resolve() == target.resolve():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

    def save(self) -> Path:
        if self.theme is None:
            raise ThemeValidationError("no theme is open")
        if self.built_in:
            raise ThemeValidationError("built-in themes require Save As")
        destination = self.store.user_directory / self.theme.id
        self._copy_resources(destination)
        target = self.store.save(self.theme)
        self.asset_root = destination
        self._saved_signature = _theme_signature(self.theme)
        self._saved_raw = deepcopy(self.theme.to_dict())
        self.discard_recovery()
        self._emit_state()
        return target

    def save_as(self, name: str) -> Path:
        if self.theme is None:
            raise ThemeValidationError("no theme is open")
        identity = self.store.create(name, preset=self.theme.canvas.preset, width=self.theme.canvas.width, height=self.theme.canvas.height)
        raw = self.theme.to_dict(); raw["id"] = identity.id; raw["name"] = name
        replacement = SensorTheme.from_dict(raw)
        destination = self.store.user_directory / replacement.id
        old_theme, old_root = self.theme, self.asset_root
        self.theme = replacement
        try:
            self.asset_root = old_root
            self._copy_resources(destination)
            target = self.store.save(replacement)
        except Exception:
            self.theme, self.asset_root = old_theme, old_root
            raise
        self.asset_root = destination
        self.built_in = False
        self._history = [deepcopy(replacement.to_dict())]
        self._history_index = 0
        self._saved_signature = _theme_signature(replacement)
        self._saved_raw = deepcopy(replacement.to_dict())
        self.themeChanged.emit(replacement)
        self._emit_state()
        return target

    def duplicate_theme(self, name: str) -> Path:
        return self.save_as(name)

    def rename(self, name: str) -> SensorTheme:
        if self.theme is None or self.built_in:
            raise ThemeValidationError("only user themes can be renamed")
        renamed = self.store.rename(self.theme.id, name)
        self.load(self.store.get(renamed.id))
        return renamed

    def delete_theme(self) -> None:
        if self.theme is None:
            return
        self.store.delete(self.theme.id)

    def import_package(self, path: Path) -> SensorTheme:
        imported = self.store.import_package(path)
        self.load(self.store.get(imported.id))
        return imported

    def export_package(self, path: Path, renderer: SensorThemeRenderer | None = None) -> Path:
        if self.theme is None:
            raise ThemeValidationError("no theme is open")
        preview = (renderer or SensorThemeRenderer()).thumbnail(self.theme, SAMPLE_SENSOR_VALUES, asset_root=self.asset_root)
        return export_theme_package(self.theme, path, asset_root=self.asset_root, preview=preview)

    def import_json(self, path: Path) -> SensorTheme:
        path=Path(path)
        if not path.is_file() or path.stat().st_size>2*1024*1024:raise ThemeValidationError("layout JSON is missing or exceeds 2 MB")
        try:raw=json.loads(path.read_text(encoding="utf-8"))
        except (OSError,UnicodeError,json.JSONDecodeError) as exc:raise ThemeValidationError(f"invalid layout JSON: {exc}") from exc
        theme=SensorTheme.from_dict(raw);self.theme=theme;self.asset_root=path.parent;self.built_in=False
        snapshot=theme.to_dict();self._history=[deepcopy(snapshot)];self._history_index=0;self._saved_signature=_theme_signature(theme);self._saved_raw=deepcopy(snapshot);self.themeChanged.emit(theme);self._emit_state();return theme

    def export_json(self, path: Path) -> Path:
        if self.theme is None:
            raise ThemeValidationError("no layout is open")
        target = Path(path)
        if target.suffix.casefold() != ".json":
            target = target.with_suffix(".json")
        target.parent.mkdir(parents=True, exist_ok=True)
        self._copy_resources(target.parent)
        target.write_text(json.dumps(self.theme.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        return target

    def import_background(self, path: Path) -> str:
        """A still picture becomes the classic background image; an animated GIF or a video becomes the media background."""
        path = Path(path)
        if media_background_kind(path.name) == "video" or (media_background_kind(path.name) == "gif" and _is_animated(path)):
            return self.set_media_background(path)
        relative=self.add_resource_file(path)
        self.mutate(lambda theme:(setattr(theme,"background_asset",relative),setattr(theme,"background_locked",True)))
        return relative

    # ---- media background (photo / GIF / video under the sensor layers) ---------------------------
    def _add_media_file(self, source: Path) -> str:
        source = Path(source)
        if not source.is_file():
            raise ThemeValidationError("selected media file does not exist")
        if not media_background_kind(source.name):
            raise ThemeValidationError("choose a photo, GIF or video file")
        folder = self._resource_root_for_edit() / "media"
        folder.mkdir(parents=True, exist_ok=True)
        stem = "".join(character if character.isalnum() or character in "-_" else "-" for character in source.stem)[:48] or "media"
        destination = folder / f"{stem}{source.suffix.casefold()}"
        index = 2
        while destination.exists() and destination.resolve() != source.resolve() and not _same_file(destination, source):
            destination = folder / f"{stem}-{index}{source.suffix.casefold()}"; index += 1
        if destination.resolve() != source.resolve() and not destination.exists():
            shutil.copy2(source, destination)
        return f"media/{destination.name}"

    def set_media_background(self, path: Path) -> str:
        relative = self._add_media_file(path)
        def apply(theme: SensorTheme) -> None:
            theme.background_media = relative
            engine = dict(theme.metadata.get("oni_engine") or {})
            capabilities = [item for item in engine.get("capabilities", []) if isinstance(item, str)]
            if MEDIA_BACKGROUND_CAPABILITY not in capabilities: capabilities.append(MEDIA_BACKGROUND_CAPABILITY)
            engine["capabilities"] = capabilities
            engine["minimum_version"] = max(int(engine.get("minimum_version", 1) or 1), MEDIA_BACKGROUND_ENGINE_VERSION)
            theme.metadata = {**theme.metadata, "oni_engine": engine}
        self.mutate(apply)
        return relative

    def clear_media_background(self) -> bool:
        def apply(theme: SensorTheme) -> None:
            theme.background_media = ""
            engine = dict(theme.metadata.get("oni_engine") or {})
            if engine:
                engine["capabilities"] = [item for item in engine.get("capabilities", []) if item != MEDIA_BACKGROUND_CAPABILITY]
                if engine.get("minimum_version", 1) == MEDIA_BACKGROUND_ENGINE_VERSION:
                    engine["minimum_version"] = 2 if any(item in engine["capabilities"] for item in ("custom-fonts", "animations", "gradients", "groups")) else 1
                theme.metadata = {**theme.metadata, "oni_engine": engine}
        return self.mutate(apply)

    @property
    def missing_media(self) -> str:
        return missing_media(self.theme, self.asset_root) if self.theme is not None else ""

    def relink_media(self, path: Path) -> str:
        """Point a theme whose media file disappeared at a replacement file (copied into the theme)."""
        return self.set_media_background(path)

    # ---- autosave / crash recovery ------------------------------------------------------------------
    @property
    def recovery_path(self) -> Path | None:
        return self.store.user_directory / ".recovery" / f"{self.theme.id}.json" if self.theme is not None else None

    def autosave(self) -> Path | None:
        """Write unsaved edits to a recovery file (never touches the theme itself). None when nothing to save."""
        if self.theme is None or not self.dirty:
            return None
        target = self.recovery_path; target.parent.mkdir(parents=True, exist_ok=True)
        payload = {"theme": self.theme.to_dict(), "asset_root": str(self.asset_root) if self.asset_root else "",
                   "built_in": self.built_in, "saved_at": datetime.now().isoformat(timespec="seconds")}
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8"); os.replace(temporary, target)
        return target

    def recovery_available(self) -> dict | None:
        """The recovery record for the open theme when it is newer than the saved theme and differs from it."""
        path = self.recovery_path
        if path is None or not path.is_file():
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            SensorTheme.from_dict(record["theme"])
        except Exception:
            return None
        if record["theme"] == (self._saved_raw or {}):
            return None
        return record

    def restore_recovery(self) -> bool:
        record = self.recovery_available()
        if record is None:
            return False
        before = deepcopy(self.theme.to_dict())
        self.theme = SensorTheme.from_dict(record["theme"])
        if record.get("asset_root"): self.asset_root = Path(record["asset_root"])
        return self._record(before)

    def discard_recovery(self) -> None:
        path = self.recovery_path
        if path is not None and path.is_file():
            path.unlink()
