"""WYSIWYG canvas: element items, scene (live preview + media frame) and the zoom/pan view."""

from __future__ import annotations

from datetime import datetime
import math
from typing import Callable, Iterable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal, QObject
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame, QGraphicsItem,
    QGraphicsRectItem, QGraphicsScene, QGraphicsView, QWidget,
)

from ..sensor_theme import (
    ThemeElement,
)
from ..sensor_theme_renderer import SensorThemeRenderer
from ..theme_media import missing_media
from .common import SAMPLE_HISTORY, SAMPLE_SENSOR_VALUES, _active_theme_tokens, _image_to_pixmap
from .document import SensorThemeDocument

class SensorThemeElementItem(QGraphicsRectItem):
    HANDLE_SIZE = 20
    ROTATE_OFFSET = 32

    def __init__(self, element: ThemeElement, editor_scene: "SensorThemeScene") -> None:
        super().__init__(0, 0, element.width, element.height)
        self.element = element
        self.editor_scene = editor_scene
        self.active_handle: str | None = None
        self.drag_origin: tuple[QPointF, QRectF, QPointF] | None = None
        self.setPos(element.x, element.y)
        self.setZValue(element.z_index)
        self.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges | QGraphicsItem.ItemIsFocusable)
        self.setFlag(QGraphicsItem.ItemIsMovable, not element.locked)
        self.setVisible(element.visible)
        self.setToolTip("Drag to move · drag a handle to resize · top handle rotates")

    def _handles(self) -> dict[str, QRectF]:
        r, size = self.rect(), self.HANDLE_SIZE
        half = size / 2
        points = {
            "nw": r.topLeft(), "n": QPointF(r.center().x(), r.top()), "ne": r.topRight(),
            "e": QPointF(r.right(), r.center().y()), "se": r.bottomRight(),
            "s": QPointF(r.center().x(), r.bottom()), "sw": r.bottomLeft(),
            "w": QPointF(r.left(), r.center().y()),
            "rotate": QPointF(r.center().x(), r.top() - self.ROTATE_OFFSET),
        }
        return {name: QRectF(point.x() - half, point.y() - half, size, size) for name, point in points.items()}

    def boundingRect(self) -> QRectF:
        return self.rect().adjusted(-self.HANDLE_SIZE, -self.ROTATE_OFFSET - self.HANDLE_SIZE, self.HANDLE_SIZE, self.HANDLE_SIZE)

    def shape(self) -> QPainterPath:
        path=QPainterPath();path.addRect(self.boundingRect());return path

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.Antialiasing)
        selected = self.isSelected()
        if not selected and not self.element.locked:
            return
        painter.setBrush(Qt.NoBrush);tokens=_active_theme_tokens()
        painter.setPen(QPen(QColor(tokens.focus if selected else tokens.warning), 3 if selected else 1, Qt.SolidLine if selected else Qt.DashLine))
        painter.drawRect(self.rect())
        if self.element.locked:
            painter.setPen(QColor(tokens.warning)); painter.drawText(self.rect().adjusted(5, 5, -5, -5), Qt.AlignRight | Qt.AlignTop, "LOCKED")
        if selected and not self.element.locked:
            painter.setPen(QPen(QColor(tokens.focus), 2)); painter.drawLine(self.rect().center().x(), self.rect().top(), self.rect().center().x(), self.rect().top() - self.ROTATE_OFFSET)
            for name, handle in self._handles().items():
                painter.setBrush(QColor(tokens.warning if name == "rotate" else tokens.text_primary))
                painter.setPen(QPen(QColor(tokens.accent_pressed), 1)); painter.drawEllipse(handle) if name == "rotate" else painter.drawRect(handle)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange and self.scene() and not self.element.locked:
            point = self.editor_scene.snap_position(self, QPointF(value))
            point.setX(max(0, min(self.editor_scene.document.theme.canvas.width - self.element.width, point.x())))
            point.setY(max(0, min(self.editor_scene.document.theme.canvas.height - self.element.height, point.y())))
            return point
        if change == QGraphicsItem.ItemPositionHasChanged and self.scene():
            self.element.x, self.element.y = round(self.pos().x(), 3), round(self.pos().y(), 3)
            self.editor_scene.mark_preview_dirty()
            self.editor_scene.document.preview_changed()
        if change == QGraphicsItem.ItemSelectedHasChanged:
            QTimer.singleShot(0, self.editor_scene.emit_selection)
        return super().itemChange(change, value)

    def mousePressEvent(self, event) -> None:
        self.editor_scene.document.begin_interaction()
        if not self.element.locked and self.isSelected():
            self.active_handle = next((name for name, area in self._handles().items() if area.contains(event.pos())), None)
        if self.active_handle:
            self.drag_origin = (event.scenePos(), QRectF(self.rect()), QPointF(self.pos()))
            event.accept(); return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if not self.active_handle or self.drag_origin is None:
            super().mouseMoveEvent(event); return
        start, original_rect, original_pos = self.drag_origin
        delta = event.scenePos() - start
        if self.active_handle == "rotate":
            center = self.mapToScene(original_rect.center())
            self.element.rotation = round(math.degrees(math.atan2(event.scenePos().y() - center.y(), event.scenePos().x() - center.x())) + 90, 1)
        else:
            left, top, right, bottom = 0.0, 0.0, original_rect.width(), original_rect.height()
            if "w" in self.active_handle: left = min(right - 10, delta.x())
            if "e" in self.active_handle: right = max(left + 10, original_rect.width() + delta.x())
            if "n" in self.active_handle: top = min(bottom - 10, delta.y())
            if "s" in self.active_handle: bottom = max(top + 10, original_rect.height() + delta.y())
            grid = self.editor_scene.grid_size if self.editor_scene.snap_enabled else 1
            left, top, right, bottom = (round(value / grid) * grid for value in (left, top, right, bottom))
            new_x, new_y = original_pos.x() + left, original_pos.y() + top
            max_width = self.editor_scene.document.theme.canvas.width - new_x
            max_height = self.editor_scene.document.theme.canvas.height - new_y
            width, height = max(10, min(max_width, right - left)), max(10, min(max_height, bottom - top))
            self.prepareGeometryChange(); self.setRect(0, 0, width, height); self.setPos(new_x, new_y)
            self.element.width, self.element.height = round(width, 3), round(height, 3)
        self.editor_scene.mark_preview_dirty(); self.editor_scene.document.preview_changed(); self.update(); event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self.active_handle:
            self.active_handle = None; self.drag_origin = None; event.accept()
        else:
            super().mouseReleaseEvent(event)
        self.editor_scene.guides = []; self.editor_scene.update()
        self.editor_scene.document.end_interaction()


class SensorThemeScene(QGraphicsScene):
    selectionIdsChanged = Signal(object)

    def __init__(self, document: SensorThemeDocument, parent: QObject | None = None, *, now_provider: Callable[[], datetime] | None = None) -> None:
        super().__init__(parent)
        self.document = document
        self.renderer = SensorThemeRenderer()
        self.values: object = SAMPLE_SENSOR_VALUES
        self.history = SAMPLE_HISTORY
        self.now_provider = now_provider
        self.items_by_id: dict[str, SensorThemeElementItem] = {}
        self.grid_enabled = True
        self.snap_enabled = True
        self.grid_size = 40
        self.alignment_guides = True
        self.guides: list[tuple[str, float]] = []
        self._preview_cache: QImage | None = None
        # Media background: the newest decoded frame (already fitted to the canvas) is drawn underneath the sensor
        # layers, which are rendered with a transparent background and cached until values or the theme change.
        self.media_frame: QImage | None = None
        self.media_frames_drawn = 0
        self.reload()

    def reload(self, selected_ids: Iterable[str] = ()) -> None:
        selected = set(selected_ids)
        self.clear(); self.items_by_id = {}; self._preview_cache = None
        if self.document.theme is None:
            return
        canvas = self.document.theme.canvas
        self.setSceneRect(0, 0, canvas.width, canvas.height)
        for element in self.document.theme.elements:
            item = SensorThemeElementItem(element, self)
            self.addItem(item); self.items_by_id[element.id] = item
            item.setSelected(element.id in selected)
        self.invalidate(self.sceneRect(), QGraphicsScene.BackgroundLayer)

    def selected_ids(self) -> list[str]:
        return [item.element.id for item in self.selectedItems() if isinstance(item, SensorThemeElementItem)]

    def select_ids(self, element_ids: Iterable[str]) -> None:
        selected = set(element_ids)
        for element_id, item in self.items_by_id.items(): item.setSelected(element_id in selected)
        self.emit_selection()

    def emit_selection(self) -> None:
        self.selectionIdsChanged.emit(self.selected_ids())

    def mark_preview_dirty(self) -> None:
        self._preview_cache = None
        self.invalidate(self.sceneRect(), QGraphicsScene.BackgroundLayer)
        self.update()

    def set_values(self, values: object) -> None:
        self.values = values; self.mark_preview_dirty()

    def set_media_frame(self, frame: QImage | None) -> None:
        """New media frame only: the cached sensor overlay is reused, so video and sensors update independently."""
        had_frame = self.media_frame is not None
        self.media_frame = frame
        if had_frame != (frame is not None):
            self._preview_cache = None  # switch between opaque render and transparent overlay
        self.invalidate(self.sceneRect(), QGraphicsScene.BackgroundLayer)

    def snap_position(self, item: SensorThemeElementItem, point: QPointF) -> QPointF:
        self.guides = []
        if not self.snap_enabled:
            return point
        if self.grid_enabled and self.grid_size > 1:
            point.setX(round(point.x() / self.grid_size) * self.grid_size)
            point.setY(round(point.y() / self.grid_size) * self.grid_size)
        threshold = max(3, self.grid_size * .6)
        width, height = item.element.width, item.element.height
        canvas = self.document.theme.canvas
        x_targets = [(0, "edge"), ((canvas.width - width) / 2, "center"), (canvas.width - width, "edge")]
        y_targets = [(0, "edge"), ((canvas.height - height) / 2, "center"), (canvas.height - height, "edge")]
        for other in self.items_by_id.values():
            if other is item or not other.element.visible: continue
            box = other.sceneBoundingRect()
            x_targets.extend(((box.left(), "edge"), (box.center().x() - width / 2, "center"), (box.right() - width, "edge")))
            y_targets.extend(((box.top(), "edge"), (box.center().y() - height / 2, "center"), (box.bottom() - height, "edge")))
        closest_x = min(x_targets, key=lambda target: abs(point.x() - target[0]))
        closest_y = min(y_targets, key=lambda target: abs(point.y() - target[0]))
        if abs(point.x() - closest_x[0]) <= threshold:
            point.setX(closest_x[0]); self.guides.append(("v", point.x() + width / 2 if closest_x[1] == "center" else point.x()))
        if abs(point.y() - closest_y[0]) <= threshold:
            point.setY(closest_y[0]); self.guides.append(("h", point.y() + height / 2 if closest_y[1] == "center" else point.y()))
        return point

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        if self.document.theme is None:
            return
        theme = self.document.theme
        live_media = bool(theme.background_media) and self.media_frame is not None and not self.media_frame.isNull()
        if self._preview_cache is None:
            try:
                image = self.renderer.render(
                    theme, self.values, history=self.history,
                    asset_root=self.document.asset_root,
                    now=self.now_provider() if self.now_provider else None,
                    transparent_background=live_media,
                )
                if live_media:
                    self._preview_cache = QImage(image.tobytes("raw", "RGBA"), image.width, image.height, QImage.Format_RGBA8888).copy()
                else:
                    self._preview_cache = _image_to_pixmap(image).toImage()
                image.close()
            except Exception as exc:
                self._preview_cache = QImage(theme.canvas.width, theme.canvas.height, QImage.Format_RGB32)
                self._preview_cache.fill(QColor(_active_theme_tokens().error))
                painter.drawText(self.sceneRect(), Qt.AlignCenter, f"Preview error: {exc}")
        if live_media:
            painter.fillRect(self.sceneRect(), QColor(theme.background_color[:7]) if theme.background_color.startswith("#") else QColor(0, 0, 0))
            painter.drawImage(self.sceneRect(), self.media_frame); self.media_frames_drawn += 1
        painter.drawImage(self.sceneRect(), self._preview_cache)
        missing = missing_media(theme, self.document.asset_root)
        if missing:
            painter.setPen(QPen(QColor(_active_theme_tokens().error), 4, Qt.DashLine)); painter.drawRect(self.sceneRect().adjusted(6, 6, -6, -6))
            font = painter.font(); font.setPointSize(max(14, int(theme.canvas.height / 18))); painter.setFont(font)
            painter.drawText(self.sceneRect(), Qt.AlignCenter, f"Media missing: {missing}\nUse Relink media to choose the file again")
        if self.grid_enabled and self.grid_size > 1:
            painter.setPen(QPen(QColor(50, 183, 232, 42), 0))
            canvas_rect = rect.intersected(self.sceneRect())
            x = math.floor(canvas_rect.left() / self.grid_size) * self.grid_size
            while x <= canvas_rect.right(): painter.drawLine(QPointF(x, canvas_rect.top()), QPointF(x, canvas_rect.bottom())); x += self.grid_size
            y = math.floor(canvas_rect.top() / self.grid_size) * self.grid_size
            while y <= canvas_rect.bottom(): painter.drawLine(QPointF(canvas_rect.left(), y), QPointF(canvas_rect.right(), y)); y += self.grid_size
        painter.setBrush(Qt.NoBrush); painter.setPen(QPen(QColor(_active_theme_tokens().focus), 3)); painter.drawRect(self.sceneRect())

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        if not self.alignment_guides:
            return
        painter.setPen(QPen(QColor(_active_theme_tokens().focus), 2, Qt.DashLine))
        for orientation, position in self.guides:
            painter.drawLine(QPointF(position, 0), QPointF(position, self.sceneRect().height())) if orientation == "v" else painter.drawLine(QPointF(0, position), QPointF(self.sceneRect().width(), position))

    def keyPressEvent(self, event) -> None:
        selected = self.selected_ids()
        if event.matches(QKeySequence.Copy): self.document.copy(selected); event.accept(); return
        if event.matches(QKeySequence.Paste):
            created = self.document.paste(); QTimer.singleShot(0, lambda: self.select_ids(created)); event.accept(); return
        if event.key() == Qt.Key_Delete: self.document.delete(selected); event.accept(); return
        if event.key() == Qt.Key_D and event.modifiers() & Qt.ControlModifier:
            created = self.document.duplicate_elements(selected); QTimer.singleShot(0, lambda: self.select_ids(created)); event.accept(); return
        movement = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(event.key())
        if movement and selected:
            step = 10 if event.modifiers() & Qt.ShiftModifier else 1
            self.document.begin_interaction()
            canvas = self.document.theme.canvas
            for element_id in selected:
                item = self.items_by_id.get(element_id)
                if item is None or item.element.locked: continue
                point = QPointF(item.pos().x() + movement[0] * step, item.pos().y() + movement[1] * step)
                if self.snap_enabled:
                    point = self.snap_position(item, point)
                point.setX(max(0, min(canvas.width - item.element.width, point.x())))
                point.setY(max(0, min(canvas.height - item.element.height, point.y())))
                item.setPos(round(point.x(), 3), round(point.y(), 3))
            self.document.end_interaction(); event.accept(); return
        super().keyPressEvent(event)


class SensorThemeCanvasView(QGraphicsView):
    elementDropped = Signal(str, object)
    zoomChanged = Signal(float)

    def __init__(self, scene: SensorThemeScene, parent: QWidget | None = None) -> None:
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.Antialiasing)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setAcceptDrops(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setBackgroundBrush(QColor(_active_theme_tokens().app_background))
        self.setMinimumSize(520, 280)
        
        # Professional zoom/pan settings
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        
        # Zoom state
        self._manual_zoom = False
        self._zoom_factor = 1.0
        self._min_zoom = 0.1
        self._max_zoom = 10.0
        self._pan_start = None
        self._space_pressed = False

    def fit_canvas(self) -> None:
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)
        self._zoom_factor = self.transform().m11()
        self._manual_zoom = False
        self.zoomChanged.emit(self._zoom_factor * 100)

    def zoom(self, factor: float) -> None:
        new_factor = self._zoom_factor * factor
        if new_factor < self._min_zoom:
            factor = self._min_zoom / self._zoom_factor
        elif new_factor > self._max_zoom:
            factor = self._max_zoom / self._zoom_factor
        self.scale(factor, factor)
        self._zoom_factor = self.transform().m11()
        self.zoomChanged.emit(self._zoom_factor * 100)

    def set_zoom(self, percent: float) -> None:
        """Set absolute zoom percentage (e.g., 100 for 100%)."""
        target_factor = percent / 100.0
        current_factor = self._zoom_factor
        if current_factor > 0:
            self.zoom(target_factor / current_factor)

    def zoom_in(self) -> None:
        self.zoom(1.25)

    def zoom_out(self) -> None:
        self.zoom(1 / 1.25)

    def reset_zoom(self) -> None:
        self.fit_canvas()

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        self.scene().drawBackground(painter, rect)

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        self.scene().drawForeground(painter, rect)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Only auto-fit on initial load, not on every resize after manual zoom
        if not self._manual_zoom and self._zoom_factor == 1.0:
            self.fit_canvas()

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.ControlModifier:
            # Ctrl+Wheel = zoom anchored under mouse (AnchorUnderMouse handles this)
            self._manual_zoom = True
            factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            self.zoom(factor)
        else:
            # Normal wheel = scroll
            super().wheelEvent(event)
        event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MiddleButton:
            self._pan_start = event.position()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        if event.button() == Qt.LeftButton and self._space_pressed:
            self._pan_start = event.position()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._pan_start is not None:
            delta = event.position() - self._pan_start
            self._pan_start = event.position()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - round(delta.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - round(delta.y()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() in (Qt.MiddleButton, Qt.LeftButton) and self._pan_start is not None:
            self._pan_start = None
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._space_pressed = True
            self.setDragMode(QGraphicsView.ScrollHandDrag)
            event.accept()
            return
        if event.key() == Qt.Key_0 and event.modifiers() & Qt.ControlModifier:
            self.reset_zoom()
            event.accept()
            return
        if event.key() == Qt.Key_Plus and event.modifiers() & Qt.ControlModifier:
            self.zoom_in()
            event.accept()
            return
        if event.key() == Qt.Key_Minus and event.modifiers() & Qt.ControlModifier:
            self.zoom_out()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._space_pressed = False
            self.setDragMode(QGraphicsView.RubberBandDrag)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.setFocus()

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat("application/x-oni-sensor-element"): event.acceptProposedAction()
        else: super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat("application/x-oni-sensor-element"): event.acceptProposedAction()
        else: super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        if event.mimeData().hasFormat("application/x-oni-sensor-element"):
            kind = bytes(event.mimeData().data("application/x-oni-sensor-element")).decode("utf-8")
            point = self.mapToScene(event.position().toPoint())
            self.elementDropped.emit(kind, (point.x(), point.y())); event.acceptProposedAction(); return
        super().dropEvent(event)
