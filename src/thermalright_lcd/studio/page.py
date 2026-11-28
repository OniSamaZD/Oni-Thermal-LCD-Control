"""The embedded ONI Sensor Studio page that ties document, canvas and inspector together."""

from __future__ import annotations

from copy import deepcopy
from collections import OrderedDict, deque
from datetime import datetime
import hashlib
import json
from pathlib import Path
import time
from typing import Callable, Iterable

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QGroupBox, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QMessageBox, QPushButton, QSpinBox, QSplitter, QStackedWidget,
    QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from ..sensor_theme import (
    SUPPORTED_SENSOR_BINDINGS, SensorBindingResolver, SensorTheme,
    ThemeValidationError, applicable_element_fields,
)
from ..sensor_theme_renderer import SensorThemeRenderer
from ..sensor_theme_store import SensorThemeStore
from ..dialog_paths import safe_dialog_directory
from ..themes import theme_tokens
from ..theme_media import MediaBackgroundPlayer
from .common import (
    DISPLAY_LABELS, FRIENDLY_ELEMENT_NAMES, FRIENDLY_SENSOR_NAMES, SAMPLE_HISTORY, SAMPLE_SENSOR_VALUES, _MEDIA_FILTER, _image_to_pixmap,
)
from .document import SensorThemeDocument
from .canvas import SensorThemeCanvasView, SensorThemeScene
from .inspector import ElementPalette, SensorThemeProperties
from .media_panel import StudioMediaMixin
from .components import COMPONENTS

class SensorThemeEditorPage(StudioMediaMixin, QWidget):
    """Complete embedded Sensor Themes page; never touches device/session state."""

    def __init__(
        self, store: SensorThemeStore | None = None, parent: QWidget | None = None,
        *, live_value_provider: Callable[[], object] | None = None,
        apply_handler: Callable[[SensorTheme, Path | None, tuple[str, ...], int], object] | None = None,
        deployment_handler: Callable[[str, SensorTheme | None, Path | None, str], object] | None = None,
        prompt_handler: Callable[[str], str] | None = None,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("oniSensorStudio")
        self.store = store or SensorThemeStore()
        self.document = SensorThemeDocument(self.store, self)
        self.live_value_provider = live_value_provider
        self.apply_handler = apply_handler
        self.deployment_handler = deployment_handler
        self.prompt_handler = prompt_handler
        self.now_provider = now_provider
        self._refresh_pending = False
        self._thumbnail_icons_ready = False
        self._thumbnail_cache: OrderedDict[str, QIcon] = OrderedDict()
        self._sensor_availability: dict[str, bool] = {}

        # Sensor Studio owns only editor state. Device sessions, transport and media
        # ownership remain in the main application/runtime.
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # ---- title / document state -------------------------------------------------
        header = QHBoxLayout()
        header.setSpacing(10)
        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        title = QLabel("ONI SENSOR STUDIO")
        title.setObjectName("studioTitle")
        subtitle = QLabel("Design the LCD exactly as it will appear on the panel")
        subtitle.setObjectName("studioMuted")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)
        self.dirty_label = QLabel("Saved")
        self.dirty_label.setObjectName("studioState")
        header.addWidget(self.dirty_label)
        root.addLayout(header)

        # ---- compact command bar ----------------------------------------------------
        command = QFrame()
        command.setObjectName("studioBar")
        command_layout = QHBoxLayout(command)
        command_layout.setContentsMargins(8, 7, 8, 7)
        command_layout.setSpacing(6)
        self.actions: dict[str, QPushButton] = {}
        for label, callback in (
            ("New", self.new_theme), ("Open", self.open_theme), ("Save", self.save),
            ("Save As", self.save_as), ("Import JSON", self.import_theme),
            ("Export JSON", self.export_theme), ("Undo", self.document.undo),
            ("Redo", self.document.redo),
        ):
            button = QPushButton(label)
            button.setObjectName("studioCommand")
            button.clicked.connect(callback)
            command_layout.addWidget(button)
            self.actions[label.replace(" JSON", "")] = button
        # Compatibility keys used by history_changed and older tests/callers.
        self.actions["Import"] = self.actions.get("Import", self.actions.get("Import JSON", button))
        self.actions["Export"] = self.actions.get("Export", self.actions.get("Export JSON", button))
        bg_button = QPushButton("Background")
        bg_button.setObjectName("studioAccent")
        bg_button.clicked.connect(self.import_background)
        command_layout.addWidget(bg_button)
        self.actions["Import Background"] = bg_button
        media_project = QPushButton("From Media…"); media_project.setObjectName("studioCommand"); media_project.setToolTip("New project from a photo, GIF or video with live sensor components")
        media_project.clicked.connect(self.new_project_from_media); command_layout.addWidget(media_project); self.actions["From Media"] = media_project
        command_layout.addStretch(1)
        self.preset = QComboBox()
        for key, label in DISPLAY_LABELS.items():
            self.preset.addItem(label, key)
        self.preset.setMinimumWidth(225)
        command_layout.addWidget(self.preset)
        self.preview_mode = QComboBox()
        self.preview_mode.addItems(("Sample Data", "Live Sensors", "Missing Data"))
        self.preview_mode.setMinimumWidth(125)
        command_layout.addWidget(self.preview_mode)
        root.addWidget(command)

        # ---- left toolbox: only things users add/manage -----------------------------
        self.left_tabs = QTabWidget()
        self.left_tabs.setObjectName("studioLeftTabs")
        self.left_tabs.setMinimumWidth(270)
        self.left_tabs.setMaximumWidth(330)

        sensors_page = QWidget()
        sensors_layout = QVBoxLayout(sensors_page)
        sensors_layout.setContentsMargins(8, 10, 8, 8)
        sensors_layout.setSpacing(7)
        sensors_layout.addWidget(QLabel("SENSORS"))
        sensor_help = QLabel("Search a sensor, then bind it to the selected widget.")
        sensor_help.setWordWrap(True); sensor_help.setObjectName("studioMuted")
        sensors_layout.addWidget(sensor_help)
        self.sensor_search = QLineEdit(); self.sensor_search.setPlaceholderText("Search CPU, GPU, FPS, temperature…")
        self.sensor_category = QComboBox(); self.sensor_category.addItems(("All", "CPU", "GPU", "Memory", "Storage", "Network", "Cooling", "Game/FPS"))
        self.sensor_list = QListWidget(); self.sensor_list.setObjectName("studioBrowser")
        self.sensor_bind_button = QPushButton("Bind sensor to selected widget"); self.sensor_bind_button.setObjectName("studioAccent")
        self.sensor_refresh_button = QPushButton("Refresh availability")
        sensors_layout.addWidget(self.sensor_search); sensors_layout.addWidget(self.sensor_category)
        sensors_layout.addWidget(self.sensor_list, 1); sensors_layout.addWidget(self.sensor_bind_button); sensors_layout.addWidget(self.sensor_refresh_button)

        elements_page = QWidget()
        elements_layout = QVBoxLayout(elements_page); elements_layout.setContentsMargins(8, 10, 8, 8); elements_layout.setSpacing(7)
        elements_layout.addWidget(QLabel("WIDGETS"))
        widget_help = QLabel("Drag a widget onto the LCD, or double-click to add it.")
        widget_help.setWordWrap(True); widget_help.setObjectName("studioMuted"); elements_layout.addWidget(widget_help)
        self.palette = ElementPalette(); self.palette.setObjectName("studioBrowser"); elements_layout.addWidget(self.palette, 1)
        add_button = QPushButton("Add selected widget"); add_button.setObjectName("studioAccent"); add_button.clicked.connect(self.add_selected_palette); elements_layout.addWidget(add_button)

        components_page = QWidget()
        components_layout = QVBoxLayout(components_page); components_layout.setContentsMargins(8, 10, 8, 8); components_layout.setSpacing(7)
        components_layout.addWidget(QLabel("COMPONENTS"))
        component_help = QLabel("Ready-made, pre-styled sensor blocks. Double-click to add; they arrive grouped and fully editable.")
        component_help.setWordWrap(True); component_help.setObjectName("studioMuted"); components_layout.addWidget(component_help)
        self.components = QListWidget(); self.components.setObjectName("studioBrowser")
        for component in COMPONENTS.values():
            item = QListWidgetItem(f"{component.name}\n    {component.description}"); item.setData(Qt.UserRole, component.key); self.components.addItem(item)
        self.components.itemDoubleClicked.connect(lambda _item: self.add_selected_component()); components_layout.addWidget(self.components, 1)
        add_component = QPushButton("Add component"); add_component.setObjectName("studioAccent"); add_component.clicked.connect(self.add_selected_component); components_layout.addWidget(add_component)

        layers_page = QWidget()
        layers_layout = QVBoxLayout(layers_page); layers_layout.setContentsMargins(8, 10, 8, 8); layers_layout.setSpacing(7)
        layers_layout.addWidget(QLabel("LAYERS"))
        self.layers = QListWidget(); self.layers.setObjectName("studioBrowser"); self.layers.setSelectionMode(QAbstractItemView.ExtendedSelection); layers_layout.addWidget(self.layers, 1)
        # Drag layers to restack them (top of the list = front); the drop becomes one undo step.
        self.layers.setDragDropMode(QAbstractItemView.InternalMove); self.layers.setDefaultDropAction(Qt.MoveAction)
        self.layers.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, self.layers_reordered))
        layer_actions = QHBoxLayout()
        for label, callback in (("Copy", self.copy_selected), ("Paste", self.paste), ("Delete", self.delete_selected)):
            b = QPushButton(label); b.clicked.connect(callback); layer_actions.addWidget(b)
        layers_layout.addLayout(layer_actions)
        order_actions = QHBoxLayout()
        for label, operation in (("Front", "front"), ("Forward", "forward"), ("Back", "back")):
            b = QPushButton(label); b.clicked.connect(lambda _checked=False, op=operation: self.reorder(op)); order_actions.addWidget(b)
        layers_layout.addLayout(order_actions)
        flags = QHBoxLayout()
        show_hide = QPushButton("Show / Hide"); show_hide.clicked.connect(self.toggle_visibility)
        lock_unlock = QPushButton("Lock / Unlock"); lock_unlock.clicked.connect(self.toggle_lock)
        flags.addWidget(show_hide); flags.addWidget(lock_unlock); layers_layout.addLayout(flags)
        grouping=QHBoxLayout();group_button=QPushButton("Group");group_button.clicked.connect(self.group_selected);ungroup_button=QPushButton("Ungroup");ungroup_button.clicked.connect(self.ungroup_selected);grouping.addWidget(group_button);grouping.addWidget(ungroup_button);layers_layout.addLayout(grouping)
        align_button = QToolButton(); align_button.setText("⚙ Auto Place / Smart Align ▾"); align_button.setPopupMode(QToolButton.InstantPopup); align_button.setToolTip("Automatically place sensors in their correct gauge/panel regions based on semantic analysis")
        align_menu = QMenu(align_button)
        # Primary smart actions
        smart_action = align_menu.addAction("🧠 Auto Place Selected")
        smart_action.setToolTip("Automatically place selected sensors in their correct gauge/panel regions")
        smart_action.triggered.connect(self.smart_align_selected)
        preview_action = align_menu.addAction("👁 Preview Smart Alignment")
        preview_action.setToolTip("Show where Smart Align would place elements without moving them")
        preview_action.triggered.connect(self.preview_smart_alignment)
        align_menu.addSeparator()
        # Basic alignment (submenu)
        basic_menu = align_menu.addMenu("📐 Basic Align / Distribute")
        for label, operation in (("Align left", "left"), ("Align centers", "hcenter"), ("Align right", "right"), ("Align top", "top"), ("Align middle", "vcenter"), ("Align bottom", "bottom"), ("Center on canvas H", "center_h"), ("Center on canvas V", "center_v"), ("Center on canvas", "center"), ("Distribute horizontally", "distribute_h"), ("Distribute vertically", "distribute_v")):
            basic_menu.addAction(label, lambda _checked=False, value=operation: self.align_selected(value))
        # Target-relative alignment (submenu)
        target_menu = align_menu.addMenu("🎯 Target-Relative Align")
        for label, operation in (("Center in target", "center_in_target"), ("Center in target H", "center_in_target_h"), ("Center in target V", "center_in_target_v"), ("Align to target left", "align_to_target_left"), ("Align to target right", "align_to_target_right"), ("Align to target top", "align_to_target_top"), ("Align to target bottom", "align_to_target_bottom"), ("Center on target", "center_on_target"), ("Center on target H", "center_on_target_h"), ("Center on target V", "center_on_target_v"), ("Align to target H-center", "align_to_target_hcenter"), ("Align to target V-center", "align_to_target_vcenter")):
            target_menu.addAction(label, lambda _checked=False, value=operation: self.prompt_and_align(value))
        align_menu.addSeparator()
        target_action = align_menu.addAction("Select alignment target…")
        target_action.setToolTip("Select a target element for target-relative alignment")
        target_action.triggered.connect(self.select_alignment_target)
        align_button.setMenu(align_menu); layers_layout.addWidget(align_button)
        self._alignment_target_id = None

        themes_page = QWidget()
        themes_layout = QVBoxLayout(themes_page); themes_layout.setContentsMargins(8, 10, 8, 8); themes_layout.setSpacing(7)
        themes_layout.addWidget(QLabel("LAYOUTS"))
        self.theme_list = QListWidget(); self.theme_list.setObjectName("studioBrowser")
        self.theme_list.setViewMode(QListWidget.IconMode); self.theme_list.setResizeMode(QListWidget.Adjust); self.theme_list.setMovement(QListWidget.Static)
        self.theme_list.setIconSize(QSize(220, 56)); self.theme_list.setGridSize(QSize(240, 116)); self.theme_list.setSpacing(5); themes_layout.addWidget(self.theme_list, 1)
        theme_buttons = QHBoxLayout()
        for label, callback in (("Open", self.open_selected_browser_theme), ("Rename", self.rename_theme), ("Delete", self.delete_theme)):
            b = QPushButton(label); b.clicked.connect(callback); theme_buttons.addWidget(b)
        themes_layout.addLayout(theme_buttons)

        self.left_tabs.addTab(sensors_page, "Sensors")
        self.left_tabs.addTab(elements_page, "Widgets")
        self.left_tabs.addTab(layers_page, "Layers")
        self.left_tabs.addTab(themes_page, "Layouts")
        self.left_tabs.addTab(components_page, "Components")

        # ---- center: the LCD is the workspace, not a tiny thumbnail -----------------
        center = QFrame(); center.setObjectName("studioCanvasPanel")
        center_layout = QVBoxLayout(center); center_layout.setContentsMargins(10, 10, 10, 8); center_layout.setSpacing(8)
        canvas_header = QHBoxLayout()
        canvas_header.addWidget(QLabel("LCD CANVAS"))
        self.selection_status = QLabel("No selection"); self.selection_status.setObjectName("studioMuted"); canvas_header.addWidget(self.selection_status)
        canvas_header.addStretch(1)
        self.grid_toggle = QCheckBox("Grid"); self.grid_toggle.setChecked(True)
        self.snap_toggle = QCheckBox("Snap"); self.snap_toggle.setChecked(True)
        self.guides_toggle = QCheckBox("Guides"); self.guides_toggle.setChecked(True)
        self.grid_size = QSpinBox(); self.grid_size.setRange(2, 200); self.grid_size.setValue(20); self.grid_size.setSuffix(" px")
        for widget in (self.grid_toggle, self.snap_toggle, self.guides_toggle, self.grid_size): canvas_header.addWidget(widget)
        center_layout.addLayout(canvas_header)
        self.scene = SensorThemeScene(self.document, self, now_provider=now_provider)
        self.canvas = SensorThemeCanvasView(self.scene); self.canvas.setObjectName("studioCanvas")
        self.canvas.zoomChanged.connect(self._update_zoom_label)
        center_layout.addWidget(self.canvas, 1)
        canvas_footer = QHBoxLayout()
        zoom_out_btn = QPushButton("−"); zoom_out_btn.setToolTip("Zoom out (Ctrl+-)")
        zoom_out_btn.clicked.connect(self.canvas.zoom_out)
        self.zoom_label = QLabel("100%"); self.zoom_label.setObjectName("studioMuted"); self.zoom_label.setMinimumWidth(55); self.zoom_label.setAlignment(Qt.AlignCenter)
        fit = QPushButton("Fit Canvas"); fit.setToolTip("Fit to view (Ctrl+0)")
        fit.clicked.connect(self.fit_canvas)
        zoom_in_btn = QPushButton("+"); zoom_in_btn.setToolTip("Zoom in (Ctrl++)")
        zoom_in_btn.clicked.connect(self.canvas.zoom_in)
        reset_100 = QPushButton("100%"); reset_100.setToolTip("Reset to 100%")
        reset_100.clicked.connect(lambda: self.canvas.set_zoom(100))
        canvas_footer.addStretch(1)
        canvas_footer.addWidget(zoom_out_btn)
        canvas_footer.addWidget(self.zoom_label)
        canvas_footer.addWidget(zoom_in_btn)
        canvas_footer.addWidget(fit)
        canvas_footer.addWidget(reset_100)
        center_layout.addLayout(canvas_footer)

        # ---- right: context-sensitive inspector + background + deploy ---------------
        right = QFrame(); right.setObjectName("studioInspectorPanel"); right.setMinimumWidth(350); right.setMaximumWidth(430)
        right_layout = QVBoxLayout(right); right_layout.setContentsMargins(10, 10, 10, 10); right_layout.setSpacing(9)
        right_layout.addWidget(QLabel("INSPECTOR"))
        self.properties = SensorThemeProperties(); self.properties.setObjectName("studioProperties"); right_layout.addWidget(self.properties, 1)

        bg_group = QGroupBox("Background")
        bg_form = QFormLayout(bg_group)
        self.background_fit = QComboBox(); self.background_fit.addItems(("cover", "contain", "stretch", "center", "native"))
        self.background_opacity = QSpinBox(); self.background_opacity.setRange(0, 100); self.background_opacity.setValue(100); self.background_opacity.setSuffix("%")
        self.background_gradient = QLineEdit(); self.background_gradient.setPlaceholderText('["#071522", "#163A5C"]')
        self.background_lock = QCheckBox("Lock background"); self.background_lock.setChecked(True)
        bg_form.addRow("Fit", self.background_fit); bg_form.addRow("Opacity", self.background_opacity); bg_form.addRow("Gradient", self.background_gradient); bg_form.addRow("", self.background_lock)
        # Media background: photo, GIF or video playing underneath the live sensor layers.
        self.media_status = QLabel("No media"); self.media_status.setObjectName("studioMuted"); self.media_status.setWordWrap(True)
        media_buttons = QHBoxLayout(); media_buttons.setSpacing(4)
        self.media_choose = QPushButton("Photo / GIF / Video…"); self.media_choose.clicked.connect(self.import_background)
        self.media_play = QPushButton("Pause"); self.media_play.setCheckable(True); self.media_play.toggled.connect(self.toggle_media_playback)
        self.media_relink = QPushButton("Relink media"); self.media_relink.setObjectName("studioAccent"); self.media_relink.clicked.connect(self.relink_media)
        self.media_remove = QPushButton("Remove"); self.media_remove.clicked.connect(self.remove_media_background)
        for button in (self.media_choose, self.media_play, self.media_relink, self.media_remove): media_buttons.addWidget(button)
        bg_form.addRow("Media", self.media_status); bg_form.addRow(media_buttons)
        right_layout.addWidget(bg_group)

        deploy_group = QGroupBox("Apply to LCD")
        deploy_form = QFormLayout(deploy_group)
        self.apply_target = QComboBox(); self.apply_target.addItem("Trofeo Vision 9.16", ("0416:5408",)); self.apply_target.addItem("Trofeo Vision 6.86", ("0416:5302",)); self.apply_target.addItem("Both displays", ("0416:5408", "0416:5302"))
        self.apply_fps = QComboBox()
        for fps in (1, 2, 5, 10, 15, 30): self.apply_fps.addItem(f"{fps} FPS", fps)
        self.apply_fps.setCurrentIndex(self.apply_fps.findData(2))
        self.apply_button = QPushButton("Apply to Display"); self.apply_button.setObjectName("studioAccent"); self.apply_button.clicked.connect(self.apply_to_display)
        self.active_status = QLabel("Not active"); self.active_status.setObjectName("studioMuted")
        deploy_form.addRow("Target", self.apply_target); deploy_form.addRow("Refresh", self.apply_fps); deploy_form.addRow(self.apply_button); deploy_form.addRow(self.active_status)
        right_layout.addWidget(deploy_group)

        self.splitter = QSplitter(Qt.Horizontal); self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.left_tabs); self.splitter.addWidget(center); self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 0); self.splitter.setStretchFactor(1, 1); self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([290, 1040, 390]); root.addWidget(self.splitter, 1)

        self.apply_application_theme("ONI Blue")

        # ---- wiring -----------------------------------------------------------------
        self.palette.addRequested.connect(self.add_element); self.canvas.elementDropped.connect(self.add_element)
        self.scene.selectionIdsChanged.connect(self.selection_changed); self.layers.itemSelectionChanged.connect(self.layer_selection_changed)
        self.layers.itemDoubleClicked.connect(lambda _item: self.layer_selection_changed())
        self.properties.propertyChanged.connect(self.apply_property); self.properties.resourceRequested.connect(self.choose_resource)
        self.document.themeChanged.connect(self.queue_document_refresh); self.document.dirtyChanged.connect(self.dirty_changed); self.document.historyChanged.connect(self.history_changed)
        self.preset.currentIndexChanged.connect(self.preset_changed); self.preview_mode.currentTextChanged.connect(self.preview_mode_changed)
        self.grid_toggle.toggled.connect(self.canvas_options_changed); self.snap_toggle.toggled.connect(self.canvas_options_changed); self.guides_toggle.toggled.connect(self.canvas_options_changed); self.grid_size.valueChanged.connect(self.canvas_options_changed)
        self.theme_list.itemDoubleClicked.connect(lambda _item: self.open_selected_browser_theme())
        self.sensor_search.textChanged.connect(self.refresh_sensor_browser); self.sensor_category.currentTextChanged.connect(self.refresh_sensor_browser)
        self.sensor_refresh_button.clicked.connect(self.refresh_sensor_availability); self.sensor_bind_button.clicked.connect(self.bind_selected_sensor); self.sensor_list.itemDoubleClicked.connect(lambda _item: self.bind_selected_sensor())
        self.background_fit.currentTextChanged.connect(self.background_options_changed); self.background_opacity.valueChanged.connect(self.background_options_changed); self.background_gradient.editingFinished.connect(self.background_options_changed); self.background_lock.toggled.connect(self.background_options_changed)
        self.live_timer = QTimer(self); self.live_timer.setInterval(1000); self.live_timer.timeout.connect(self.refresh_live_values)
        self._media_player: MediaBackgroundPlayer | None = None; self._media_key: tuple | None = None; self._media_serial = -1
        self.media_timer = QTimer(self); self.media_timer.setInterval(33); self.media_timer.timeout.connect(self.poll_media_frame)
        self.autosave_timer = QTimer(self); self.autosave_timer.setInterval(30_000); self.autosave_timer.timeout.connect(self.autosave); self.autosave_timer.start()
        QShortcut(QKeySequence.Undo, self, activated=self.document.undo); QShortcut(QKeySequence.Redo, self, activated=self.document.redo); QShortcut(QKeySequence.Save, self, activated=self.save)

        self.refresh_theme_browser(render_icons=False)
        available = self.store.list_builtin() + self.store.list_user(); initial = available[0] if available else None
        if initial: self.document.load(initial)
        else: self.document.new("Untitled Theme")
        self.refresh_sensor_browser()
        QTimer.singleShot(0, self.fit_canvas)

    def apply_application_theme(self, theme_name: str) -> None:
        from ..themes import sensor_studio_stylesheet
        self.setStyleSheet(sensor_studio_stylesheet(theme_name))
        if hasattr(self,"canvas"):
            self.canvas.setBackgroundBrush(QColor(theme_tokens(theme_name).app_background));self.canvas.viewport().update()

    def attach_navigation_guard(self, stack: QStackedWidget) -> None:
        self._navigation_stack = stack

    def request_leave(self) -> bool:
        """Resolve unsaved state before the page stack changes."""
        return self.confirm_unsaved("leave ONI Sensor Studio", revert_on_discard=True)

    def queue_document_refresh(self, _theme=None) -> None:
        if self._refresh_pending: return
        self._refresh_pending = True; QTimer.singleShot(0, self.refresh_document)

    def refresh_document(self) -> None:
        self._refresh_pending = False; selected = self.scene.selected_ids(); self.scene.reload(selected)
        self.refresh_layers(); self.selection_changed(selected); self._sync_preset(); self.sync_media()

    def _sync_preset(self) -> None:
        if self.document.theme is None: return
        self.preset.blockSignals(True); index = self.preset.findData(self.document.theme.canvas.preset); self.preset.setCurrentIndex(index if index >= 0 else self.preset.findData("custom")); self.preset.blockSignals(False)
        target_by_preset = {"0416:5408": ("0416:5408",), "0416:5302": ("0416:5302",)}
        target = target_by_preset.get(self.document.theme.canvas.preset)
        if target is not None:
            target_index = self.apply_target.findData(target)
            if target_index >= 0: self.apply_target.setCurrentIndex(target_index)
        for control in (self.background_fit,self.background_opacity,self.background_gradient,self.background_lock):control.blockSignals(True)
        self.background_fit.setCurrentText(self.document.theme.background_fit);self.background_opacity.setValue(round(self.document.theme.background_opacity*100));self.background_gradient.setText(json.dumps(self.document.theme.background_gradient));self.background_lock.setChecked(self.document.theme.background_locked)
        for control in (self.background_fit,self.background_opacity,self.background_gradient,self.background_lock):control.blockSignals(False)

    def background_options_changed(self, _value=None) -> None:
        if self.document.theme is None:return
        fit=self.background_fit.currentText();opacity=self.background_opacity.value()/100;locked=self.background_lock.isChecked()
        try:gradient=json.loads(self.background_gradient.text() or "[]")
        except json.JSONDecodeError:self._sync_preset();return
        try:self.document.mutate(lambda theme:(setattr(theme,"background_fit",fit),setattr(theme,"background_opacity",opacity),setattr(theme,"background_gradient",gradient),setattr(theme,"background_locked",locked)))
        except ThemeValidationError:self._sync_preset()

    def dirty_changed(self, dirty: bool) -> None:
        name = self.document.theme.name if self.document.theme else "No theme"
        self.dirty_label.setText(f"● Unsaved · {name}" if dirty else f"Saved · {name}")

    def history_changed(self, undo: bool, redo: bool) -> None:
        self.actions["Undo"].setEnabled(undo); self.actions["Redo"].setEnabled(redo)

    def selected_ids(self) -> list[str]:
        scene_ids = self.scene.selected_ids()
        return scene_ids or [item.data(Qt.UserRole) for item in self.layers.selectedItems()]

    def selection_changed(self, element_ids: Iterable[str]) -> None:
        ids = list(element_ids); element = self.document.element(ids[0]) if len(ids) == 1 else None; self.properties.set_element(element)
        self.selection_status.setText(f"X {element.x:g} · Y {element.y:g} · W {element.width:g} · H {element.height:g} · {element.sensor_binding or 'No sensor'}" if element else f"{len(ids)} selected" if ids else "No selection")
        self.layers.blockSignals(True)
        for index in range(self.layers.count()): self.layers.item(index).setSelected(self.layers.item(index).data(Qt.UserRole) in ids)
        self.layers.blockSignals(False)

    def refresh_layers(self) -> None:
        selected = set(self.scene.selected_ids()); self.layers.blockSignals(True); self.layers.clear()
        if self.document.theme:
            for element in sorted(self.document.theme.elements, key=lambda item: item.z_index, reverse=True):
                prefix = ("◉" if element.visible else "○") + (" 🔒" if element.locked else "")
                item = QListWidgetItem(f"{prefix}  {element.name}\n    {FRIENDLY_ELEMENT_NAMES[element.type]} · layer {element.z_index}")
                item.setData(Qt.UserRole, element.id); item.setToolTip("Select, reorder, show/hide or lock this layer"); self.layers.addItem(item); item.setSelected(element.id in selected)
        self.layers.blockSignals(False)

    def layers_reordered(self) -> None:
        order = [self.layers.item(index).data(Qt.UserRole) for index in range(self.layers.count())]
        selected = self.selected_ids()
        if self.document.set_layer_order(order): QTimer.singleShot(0, lambda: self.scene.select_ids(selected))

    def layer_selection_changed(self) -> None:
        ids = [item.data(Qt.UserRole) for item in self.layers.selectedItems()]
        self.scene.select_ids(ids)
        # Invisible items cannot join QGraphicsScene.selectedItems(); preserve
        # their Layers selection so users can always show them again.
        self.layers.blockSignals(True)
        for index in range(self.layers.count()): self.layers.item(index).setSelected(self.layers.item(index).data(Qt.UserRole) in ids)
        self.layers.blockSignals(False)
        if len(ids) == 1: self.properties.set_element(self.document.element(ids[0]))

    def refresh_theme_browser(self, *, render_icons: bool = True) -> None:
        current_id = self.document.theme.id if self.document.theme else None
        self.theme_list.blockSignals(True); self.theme_list.clear(); renderer = SensorThemeRenderer()
        for stored in self.store.list_builtin() + self.store.list_user():
            icon = QIcon()
            if render_icons:
                asset = stored.root.joinpath(*stored.theme.background_asset.split("/")) if stored.theme.background_asset else None
                stamp = (asset.stat().st_mtime_ns, asset.stat().st_size) if asset and asset.is_file() else None
                payload = json.dumps((stored.theme.to_dict(), stamp), sort_keys=True, separators=(",", ":")).encode("utf-8")
                key = hashlib.sha256(payload).hexdigest()
                cached = self._thumbnail_cache.get(key)
                if cached is not None:
                    icon = cached
                    self._thumbnail_cache.move_to_end(key)
                else:
                    try:
                        preview = renderer.render(stored.theme, SAMPLE_SENSOR_VALUES, history=SAMPLE_HISTORY, asset_root=stored.root, output_size=(210, 54), now=self.now_provider() if self.now_provider else None)
                        try: icon = QIcon(_image_to_pixmap(preview))
                        finally: preview.close()
                    except Exception: icon = QIcon()
                    self._thumbnail_cache[key] = icon
                    while len(self._thumbnail_cache) > 96: self._thumbnail_cache.popitem(last=False)
            canvas = stored.theme.canvas; origin = "Built-in" if stored.built_in else "User"
            item = QListWidgetItem(icon, f"{stored.theme.name}\n{origin} · {canvas.width}×{canvas.height}\n{stored.theme.author or 'Local theme'}")
            item.setData(Qt.UserRole, stored.theme.id); item.setData(Qt.UserRole + 1, stored.built_in); self.theme_list.addItem(item)
            if stored.theme.id == current_id: self.theme_list.setCurrentItem(item)
        self.theme_list.blockSignals(False)
        self._thumbnail_icons_ready = render_icons

    def refresh_sensor_browser(self, _value=None) -> None:
        needle=self.sensor_search.text().casefold() if hasattr(self,"sensor_search") else "";category=self.sensor_category.currentText() if hasattr(self,"sensor_category") else "All"
        self.sensor_list.clear()
        for binding,label in FRIENDLY_SENSOR_NAMES.items():
            prefix=binding.split(".",1)[0]
            group="Game/FPS" if prefix=="game" else prefix.upper() if prefix in {"cpu","gpu"} else prefix.title()
            if category!="All" and group!=category:continue
            if needle and needle not in f"{label} {binding}".casefold():continue
            availability=self._sensor_availability.get(binding)
            status="Available" if availability is True else "Unavailable" if availability is False else "Not checked"
            item=QListWidgetItem(f"{label}\n{binding} · {status}");item.setData(Qt.UserRole,binding);self.sensor_list.addItem(item)

    def refresh_sensor_availability(self) -> None:
        if self.live_value_provider is None:
            self._sensor_availability = {binding: False for binding in SUPPORTED_SENSOR_BINDINGS}
        else:
            try:
                supplied = self.live_value_provider(); values = supplied if isinstance(supplied, dict) else getattr(supplied, "values", supplied)
                resolver = SensorBindingResolver(); self._sensor_availability = {binding: resolver.resolve(binding, values).available for binding in SUPPORTED_SENSOR_BINDINGS}
            except Exception:
                self._sensor_availability = {binding: False for binding in SUPPORTED_SENSOR_BINDINGS}
        self.refresh_sensor_browser()

    def bind_selected_sensor(self) -> bool:
        item=self.sensor_list.currentItem();ids=self.selected_ids()
        if item is None or len(ids)!=1:return False
        element=self.document.element(ids[0])
        if element is None or "sensor_binding" not in applicable_element_fields(element.type):return False
        return self.document.set_property(element.id,"sensor_binding",item.data(Qt.UserRole))

    def confirm_unsaved(self, action: str, *, revert_on_discard: bool = False) -> bool:
        if not self.document.dirty: return True
        if self.prompt_handler: choice = self.prompt_handler(action)
        else:
            box = QMessageBox(QMessageBox.Warning, "Unsaved sensor theme", f"Save changes before you {action}?", parent=self)
            save = box.addButton("Save", QMessageBox.AcceptRole); discard = box.addButton("Discard", QMessageBox.DestructiveRole); cancel = box.addButton("Cancel", QMessageBox.RejectRole); box.exec()
            choice = "save" if box.clickedButton() is save else "discard" if box.clickedButton() is discard else "cancel"
        if choice == "cancel": return False
        if choice == "save": return self.save()
        if revert_on_discard and not self.document.discard_changes():
            builtins = self.store.list_builtin()
            if builtins: self.document.load(builtins[0])
        return True

    def new_theme(self) -> bool:
        if not self.confirm_unsaved("create a new theme"): return False
        name, ok = QInputDialog.getText(self, "New sensor theme", "Theme name:", text="My Sensor Theme")
        if not ok or not name.strip(): return False
        preset, ok = QInputDialog.getItem(self, "Target display", "Display:", list(DISPLAY_LABELS.values())[:2], 0, False)
        if not ok: return False
        key = next(key for key, label in DISPLAY_LABELS.items() if label == preset); self.document.new(name.strip(), key); return True

    def new_project_from_media(self, path: Path | str | None = None, preset: str | None = None) -> bool:
        """New project: choose a photo, GIF or video, the target display, and start with live sensor components on top."""
        if not self.confirm_unsaved("create a new project"): return False
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "New project from photo, GIF or video", safe_dialog_directory(self.store.user_directory), _MEDIA_FILTER)
            if not path: return False
        if preset is None:
            labels = list(DISPLAY_LABELS.values())[:2]
            current = self.apply_target.currentData(); default = 1 if current == ("0416:5302",) else 0
            label, ok = QInputDialog.getItem(self, "Target display", "Display:", labels, default, False)
            if not ok: return False
            preset = next(key for key, value in DISPLAY_LABELS.items() if value == label)
        try: self.document.new_from_media(Path(path), preset)
        except Exception as exc: QMessageBox.warning(self, "Could not create project", str(exc)); return False
        QTimer.singleShot(0, self.fit_canvas); return True

    def add_selected_component(self) -> list[str]:
        item = self.components.currentItem()
        if item is None or self.document.theme is None: return []
        try: created = self.document.insert_component(item.data(Qt.UserRole))
        except Exception as exc: QMessageBox.warning(self, "Could not add component", str(exc)); return []
        QTimer.singleShot(0, lambda: self.scene.select_ids(created)); return created

    def open_theme(self) -> bool:
        options = self.store.list_builtin() + self.store.list_user()
        labels = [f"{item.theme.name} ({'Built-in' if item.built_in else 'User'})" for item in options]
        selected, ok = QInputDialog.getItem(self, "Open sensor theme", "Theme:", labels, 0, False)
        if not ok: return False
        return self.load_theme(options[labels.index(selected)].theme.id)

    def load_theme(self, theme_id: str) -> bool:
        if not self.confirm_unsaved("open another theme"): return False
        self.document.load(self.store.get(theme_id)); self.offer_recovery(); return True

    def open_selected_browser_theme(self) -> bool:
        item = self.theme_list.currentItem(); return self.load_theme(item.data(Qt.UserRole)) if item else False

    def save(self) -> bool:
        previous_id = self.document.theme.id if self.document.theme else ""
        try:
            if self.document.built_in: return self.save_as()
            self.document.save(); self.refresh_theme_browser(); self._deployment_changed("saved", previous_id); return True
        except Exception as exc: QMessageBox.critical(self, "Could not save theme", str(exc)); return False

    def save_as(self) -> bool:
        current = self.document.theme.name if self.document.theme else "Theme"
        previous_id = self.document.theme.id if self.document.theme else ""
        name, ok = QInputDialog.getText(self, "Save sensor theme as", "Name:", text=f"{current} Copy" if self.document.built_in else current)
        if not ok or not name.strip(): return False
        try: self.document.save_as(name.strip()); self.refresh_theme_browser(); self._deployment_changed("saved", previous_id); return True
        except Exception as exc: QMessageBox.critical(self, "Could not save theme", str(exc)); return False

    def duplicate_theme(self) -> bool:
        current = self.document.theme.name if self.document.theme else "Theme"
        name, ok = QInputDialog.getText(self, "Duplicate sensor theme", "Copy name:", text=f"{current} Copy")
        if not ok or not name.strip(): return False
        try: self.document.duplicate_theme(name.strip()); self.refresh_theme_browser(); return True
        except Exception as exc: QMessageBox.critical(self, "Could not duplicate theme", str(exc)); return False

    def rename_theme(self) -> bool:
        if self.document.built_in: QMessageBox.information(self, "Built-in theme", "Duplicate the built-in theme before renaming it."); return False
        previous_id = self.document.theme.id
        name, ok = QInputDialog.getText(self, "Rename sensor theme", "Name:", text=self.document.theme.name)
        if not ok or not name.strip(): return False
        try: self.document.rename(name.strip()); self.refresh_theme_browser(); self._deployment_changed("saved", previous_id); return True
        except Exception as exc: QMessageBox.critical(self, "Could not rename theme", str(exc)); return False

    def delete_theme(self) -> bool:
        if self.document.built_in: QMessageBox.information(self, "Built-in theme", "Built-in themes cannot be deleted."); return False
        if QMessageBox.question(self, "Delete sensor theme", f"Delete '{self.document.theme.name}'?", QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes: return False
        deleted_id = self.document.theme.id
        try:
            self.document.delete_theme(); available = self.store.list_builtin() + self.store.list_user()
            if available: self.document.load(available[0])
            self.refresh_theme_browser(); self._deployment_changed("deleted", deleted_id); return True
        except Exception as exc: QMessageBox.critical(self, "Could not delete theme", str(exc)); return False

    def import_theme(self) -> bool:
        if not self.confirm_unsaved("import a theme"): return False
        path, _ = QFileDialog.getOpenFileName(self, "Import sensor layout", safe_dialog_directory(self.store.user_directory), "ONI Layout JSON (*.json);;Oni Sensor Theme (*.oni-theme)")
        if not path: return False
        try:
            if Path(path).suffix.casefold()==".json":self.document.import_json(Path(path))
            else:self.document.import_package(Path(path))
            self.refresh_theme_browser();return True
        except Exception as exc: QMessageBox.critical(self, "Could not import theme", str(exc)); return False

    def export_theme(self) -> bool:
        if self.document.theme is None: return False
        path, selected = QFileDialog.getSaveFileName(self, "Export sensor layout", str(Path(safe_dialog_directory(self.store.user_directory))/f"{self.document.theme.id}.json"), "ONI Layout JSON (*.json);;Oni Sensor Theme Package (*.oni-theme)")
        if not path: return False
        try:
            if Path(path).suffix.casefold()==".oni-theme" or "Package" in selected:self.document.export_package(Path(path),self.scene.renderer)
            else:self.document.export_json(Path(path))
            return True
        except Exception as exc: QMessageBox.critical(self, "Could not export theme", str(exc)); return False

    def import_background(self) -> bool:
        path,_=QFileDialog.getOpenFileName(self,"Choose background photo, GIF or video",safe_dialog_directory(self.store.user_directory),_MEDIA_FILTER)
        if not path:return False
        try:self.document.import_background(Path(path));return True
        except Exception as exc:QMessageBox.warning(self,"Could not import background",str(exc));return False

    def apply_to_display(self) -> bool:
        """Deploy a detached in-memory snapshot without implicitly saving it."""
        if self.document.theme is None or self.apply_handler is None:
            self.active_status.setText("Display output unavailable")
            return False
        theme = SensorTheme.from_dict(deepcopy(self.document.theme.to_dict()))
        targets = tuple(self.apply_target.currentData())
        fps = int(self.apply_fps.currentData())
        try:
            result = self.apply_handler(theme, self.document.asset_root, targets, fps)
        except Exception as exc:
            self.active_status.setText(f"Apply failed · {exc}")
            return False
        self.active_status.setText(str(result) if result else f"Active · {theme.name} · {fps} FPS")
        return True

    def set_active_status(self, text: str) -> None:
        self.active_status.setText(text)

    def _deployment_changed(self, event: str, previous_id: str) -> None:
        if self.deployment_handler is None:
            return
        theme = SensorTheme.from_dict(deepcopy(self.document.theme.to_dict())) if event == "saved" and self.document.theme else None
        try:
            result = self.deployment_handler(event, theme, self.document.asset_root if theme else None, previous_id)
            if result: self.active_status.setText(str(result))
        except Exception as exc:
            self.active_status.setText(f"Saved locally · active output update failed · {exc}")

    def add_selected_palette(self) -> None:
        item = self.palette.currentItem()
        if item: self.add_element(item.data(Qt.UserRole))

    def add_element(self, element_type: str, position: object = None) -> None:
        point = tuple(position) if isinstance(position, (tuple, list)) else None
        try:
            element = self.document.add_element(element_type, point)
            QTimer.singleShot(0, lambda: self.scene.select_ids([element.id]))
        except Exception as exc: QMessageBox.critical(self, "Could not add element", str(exc))

    def delete_selected(self) -> None: self.document.delete(self.selected_ids())
    def copy_selected(self) -> None: self.document.copy(self.selected_ids())
    def paste(self) -> None:
        created = self.document.paste(); QTimer.singleShot(0, lambda: self.scene.select_ids(created))
    def reorder(self, operation: str) -> None: self.document.reorder(self.selected_ids(), operation)
    def align_selected(self, operation: str, target_id: str | None = None) -> None: self.document.align(self.selected_ids(), operation, target_id)

    def prompt_and_align(self, operation: str) -> None:
        if not self._alignment_target_id:
            self.select_alignment_target()
            return
        self.align_selected(operation, self._alignment_target_id)

    def select_alignment_target(self) -> None:
        ids = self.selected_ids()
        if len(ids) != 1:
            QMessageBox.warning(self, "Select target", "Select exactly one element to align, then choose its alignment target.")
            return
        element = self.document.element(ids[0])
        if not element:
            return
        target, ok = QInputDialog.getItem(self, "Select Alignment Target", 
            f"Choose target for '{element.name}':",
            [e.id for e in self.document.theme.elements if e.id != ids[0]], 0, False)
        if ok and target:
            self._alignment_target_id = target
            self.align_selected("center_on_target", target)
            self.statusBar().showMessage(f"Aligned to {target}", 3000)

    def smart_align_selected(self) -> None:
        """Apply smart alignment to selected elements."""
        ids = self.selected_ids()
        if not ids:
            QMessageBox.information(self, "Smart Align", "Select one or more elements to smart-align.")
            return
        
        # Show preview first
        preview = self.document.smart_align_preview(ids)
        if not preview:
            QMessageBox.information(self, "Smart Align", "No smart alignment targets found for selected elements.")
            return
        
        # Build preview message
        msg_lines = ["Smart alignment preview:"]
        for eid, (nx, ny, target_id, conf) in preview.items():
            elem = self.document.element(eid)
            if elem:
                role = self.document._element_semantic_role(elem)
                msg_lines.append(f"  {elem.name} ({role}) → {target_id} @ ({nx}, {ny}) [confidence: {conf:.0%}]")
        
        msg_lines.append("\nApply this alignment?")
        msg = "\n".join(msg_lines)
        
        reply = QMessageBox.question(self, "Smart Align Preview", msg, QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if reply == QMessageBox.Yes:
            result = self.document.smart_align(ids, apply=True)
            self.scene.reload(self.selected_ids())
            self.queue_document_refresh()
            count = len(result)
            self.statusBar().showMessage(f"Smart aligned {count} element(s)", 3000)

    def preview_smart_alignment(self) -> None:
        """Show smart alignment preview without applying."""
        ids = self.selected_ids()
        if not ids:
            QMessageBox.information(self, "Smart Align Preview", "Select one or more elements to preview.")
            return
        
        preview = self.document.smart_align_preview(ids)
        if not preview:
            QMessageBox.information(self, "Smart Align Preview", "No smart alignment targets found for selected elements.")
            return
        
        # Visual preview: temporarily move elements to preview positions
        original_positions = {}
        for eid, (nx, ny, target_id, conf) in preview.items():
            elem = self.document.element(eid)
            if elem:
                original_positions[eid] = (elem.x, elem.y)
                elem.x, elem.y = nx, ny
        
        # Update scene to show preview
        self.scene.reload(self.selected_ids())
        self.queue_document_refresh()
        
        # Show info dialog
        msg_lines = ["Smart alignment preview (temporary):"]
        for eid, (nx, ny, target_id, conf) in preview.items():
            elem = self.document.element(eid)
            if elem:
                role = self.document._element_semantic_role(elem)
                msg_lines.append(f"  {elem.name} ({role}) → {target_id} @ ({nx}, {ny}) [confidence: {conf:.0%}]")
        msg_lines.append("\nClick OK to keep, Cancel to revert.")
        msg = "\n".join(msg_lines)
        
        reply = QMessageBox.question(self, "Smart Align Preview", msg, QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Ok)
        
        if reply == QMessageBox.Cancel:
            # Revert
            for eid, (ox, oy) in original_positions.items():
                elem = self.document.element(eid)
                if elem:
                    elem.x, elem.y = ox, oy
            self.scene.reload(self.selected_ids())
            self.queue_document_refresh()
            self.statusBar().showMessage("Smart align preview reverted", 3000)
        else:
            # Keep the changes - create history entry
            self.document.end_interaction()
            self.statusBar().showMessage("Smart alignment applied", 3000)

    def group_selected(self) -> None:
        group_id=self.document.group(self.selected_ids())
        if group_id:self.scene.select_ids([item.id for item in self.document.theme.elements if item.group_id==group_id])
    def ungroup_selected(self) -> None:self.document.ungroup(self.selected_ids())

    def toggle_visibility(self) -> None:
        selected = [self.document.element(item) for item in self.selected_ids()]
        if selected: self.document.set_flag((item.id for item in selected), "visible", not all(item.visible for item in selected))

    def toggle_lock(self) -> None:
        selected = [self.document.element(item) for item in self.selected_ids()]
        if selected: self.document.set_flag((item.id for item in selected), "locked", not all(item.locked for item in selected))

    def apply_property(self, name: str, value: object) -> None:
        ids = self.selected_ids()
        if len(ids) != 1: return
        try:
            self.document.set_property(ids[0], name, value)
            # Immediately update the corresponding QGraphicsItem geometry
            item = self.scene.items_by_id.get(ids[0])
            if item is not None:
                element = item.element
                # Update item geometry to match element
                item.prepareGeometryChange()
                item.setRect(0, 0, element.width, element.height)
                item.setPos(element.x, element.y)
                if hasattr(element, 'rotation'):
                    item.setRotation(element.rotation)
            # Invalidate preview and update selection
            self.scene.mark_preview_dirty()
            self.scene.update()
            QTimer.singleShot(0, lambda: self.scene.select_ids(ids))
        except Exception as exc:
            QMessageBox.warning(self, "Invalid property", str(exc))
            self.properties.set_element(self.document.element(ids[0]))

    def choose_resource(self, kind: str) -> None:
        ids = self.selected_ids()
        if len(ids) != 1: return
        title = "Choose packaged font" if kind == "font" else "Choose theme image"
        pattern = "Fonts (*.ttf *.otf)" if kind == "font" else "Images (*.png *.jpg *.jpeg *.webp *.gif)"
        path, _ = QFileDialog.getOpenFileName(self, title, safe_dialog_directory(self.store.user_directory), pattern)
        if not path: return
        try:
            relative = self.document.add_resource_file(Path(path), font=kind == "font")
            self.document.set_property(ids[0], "font_file" if kind == "font" else "asset", relative)
            QTimer.singleShot(0, lambda: self.scene.select_ids(ids))
        except Exception as exc: QMessageBox.warning(self, "Could not add resource", str(exc))

    def preset_changed(self, _index: int) -> None:
        if self.document.theme is None: return
        preset = self.preset.currentData()
        if preset == self.document.theme.canvas.preset: return
        width = height = None
        if preset == "custom":
            width, ok = QInputDialog.getInt(self, "Custom canvas", "Width:", self.document.theme.canvas.width, 1, 8192)
            if not ok: self._sync_preset(); return
            height, ok = QInputDialog.getInt(self, "Custom canvas", "Height:", self.document.theme.canvas.height, 1, 8192)
            if not ok: self._sync_preset(); return
        box = QMessageBox(QMessageBox.Question, "Change display canvas", "Scale the current layout proportionally for the new display?", parent=self)
        scale = box.addButton("Scale layout", QMessageBox.AcceptRole); keep = box.addButton("Keep coordinates", QMessageBox.ActionRole); cancel = box.addButton("Cancel", QMessageBox.RejectRole); box.exec()
        if box.clickedButton() is cancel: self._sync_preset(); return
        try: self.document.change_canvas(preset, width=width, height=height, scale=box.clickedButton() is scale)
        except Exception as exc: QMessageBox.warning(self, "Could not change canvas", str(exc)); self._sync_preset()

    def preview_mode_changed(self, mode: str) -> None:
        self.live_timer.stop()
        if mode == "Sample Data": self.scene.history = SAMPLE_HISTORY; self.scene.set_values(SAMPLE_SENSOR_VALUES)
        elif mode == "Missing Data": self.scene.history = {}; self.scene.set_values({})
        else: self._live_history = {}; self.scene.history = self._live_history; self.refresh_live_values(); self.live_timer.start()

    def refresh_live_values(self) -> None:
        if self.live_value_provider is None: self.scene.set_values({}); return
        try:
            value = self.live_value_provider()
            values = value if isinstance(value, dict) else getattr(value, "values", value)
        except Exception: values = {}
        self._sample_live_history(values)
        self.scene.set_values(values)

    def _sample_live_history(self, values) -> None:
        """Live mode: graphs show the real recent samples (same (time, value) form and window as the LCD runtime),
        not the canned sample curve, so the editor preview matches what the panel draws."""
        history = getattr(self, "_live_history", None)
        if history is None or self.document.theme is None: return
        now = time.monotonic(); resolver = SensorBindingResolver()
        durations: dict[str, float] = {}
        for element in self.document.theme.elements:
            if element.type in {"line_graph", "area_graph"} and element.sensor_binding:
                durations[element.sensor_binding] = max(durations.get(element.sensor_binding, 0), float(element.history_duration or 60))
        for binding in list(history):
            if binding not in durations: del history[binding]
        for binding, duration in durations.items():
            samples = history.setdefault(binding, deque(maxlen=1200))
            resolved = resolver.resolve(binding, values)
            if resolved.available:
                try: samples.append((now, float(resolved.value)))
                except (TypeError, ValueError): pass
            while samples and samples[0][0] < now - duration: samples.popleft()

    def canvas_options_changed(self, _value=None) -> None:
        self.scene.grid_enabled = self.grid_toggle.isChecked(); self.scene.snap_enabled = self.snap_toggle.isChecked(); self.scene.alignment_guides = self.guides_toggle.isChecked(); self.scene.grid_size = self.grid_size.value(); self.scene.update()

    def fit_canvas(self) -> None:
        self.canvas.fit_canvas()

    def _update_zoom_label(self, percent: float) -> None:
        self.zoom_label.setText(f"{percent:.0f}%")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._thumbnail_icons_ready: self.refresh_theme_browser()
        if self.preview_mode.currentText() == "Live Sensors": self.live_timer.start()
        QTimer.singleShot(0, self.fit_canvas); QTimer.singleShot(0, self.sync_media)

    def hideEvent(self, event) -> None:
        # A hidden editor must not keep decoding video in the background.
        self.live_timer.stop(); self.stop_media(); self.autosave(); super().hideEvent(event)
