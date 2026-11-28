"""ONI Celestial Display Studio page (toolbar, widget palette, canvas, transport, inspector, status bar).

It owns no document state: every control drives the shared SensorThemeEditorPage, whose live widgets (canvas,
layers, properties, palettes) are borrowed while the page is visible and returned when it is hidden."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QPixmap
from PySide6.QtWidgets import (
    QBoxLayout, QButtonGroup, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider, QSplitter, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import fps_profiles
from .kit import (ACCENT_2, ACCENT_HI, BORDER, DISPLAY_SHORT, MUTED, PANEL_2, TEXT, THERMO, ElidedLabel, IconTile, celestial_icon, grid_tile, media_path_for, px,
                  scale_css)

WIDGET_TYPES = (("text", "Sensor (Text)", "CPU, GPU, RAM, etc.", "sensor_value"), ("gauge", "Gauge", "Circular / Arc / Ring", "ring_gauge"),
                ("graph", "Graph", "History / Line / Area", "area_graph"), ("clock", "Clock & Date", "Time, Date", "clock"),
                ("text", "Text", "Custom text / Style", "text"), ("image", "Image", "PNG, JPG, WebP", "image"),
                ("video", "Video / GIF", "MP4, GIF, WebM", "@media"), ("shape", "Shape", "Rectangle, Panel", "@shape"))


class CelestialStudio(QFrame):
    """Display Studio page. Owns no document state: every control drives the shared SensorThemeEditorPage.
    Its title card and Target Display panel are shown in the shell's shared banner (banner_spec)."""
    def __init__(self, window, parent=None):
        super().__init__(parent); self.window = window; self.editor = window.sensor_theme_editor; self.setObjectName("celestialStudio"); self.setProperty("cel", True); self.setProperty("celbg", True)
        self._borrowed: list[tuple] = []; self._started = time.monotonic(); self._resolver = None
        root = QVBoxLayout(self); root.setContentsMargins(px(16), px(8), px(16), px(12)); root.setSpacing(px(10))
        # ---- banner content (hosted by the shell's shared banner while this page is shown) -------------------------
        title_card = QFrame(); title_card.setObjectName("celTitleCard"); tc = QVBoxLayout(title_card); tc.setContentsMargins(px(24), px(10), px(24), px(12)); tc.setSpacing(px(2))
        title = QLabel(f"Display <span style='color:{ACCENT_2}'>Studio</span>"); title.setTextFormat(Qt.RichText); title.setStyleSheet("font-size: 42px; font-weight: 800; color: white;")
        subtitle = QLabel("Create and customize your LCD display with photos, videos, GIFs and live sensors."); subtitle.setObjectName("celMuted"); subtitle.setStyleSheet("font-size: 13px;"); self.subtitle = subtitle
        tc.addWidget(title); tc.addWidget(subtitle); tc.addSpacing(px(10))
        actions = QHBoxLayout(); actions.setSpacing(px(12))
        self.new_project = self._button("New Project", "plus", primary=True); self.from_media = self._button("From Media", "image")
        self.from_template = self._button("From Template", "template"); self.open_project = self._button("Open Project", "folder")
        for button in (self.new_project, self.from_media, self.from_template, self.open_project): actions.addWidget(button)
        tc.addLayout(actions); self.title_card = title_card
        target = QFrame(); target.setObjectName("celPanel"); tg = QGridLayout(target); tg.setContentsMargins(px(18), px(10), px(14), px(12)); tg.setHorizontalSpacing(px(14)); tg.setVerticalSpacing(px(6))
        target_title = QWidget(); target_title.setStyleSheet("background: transparent;"); tt = QHBoxLayout(target_title); tt.setContentsMargins(0, 0, 0, 0); tt.setSpacing(px(8))
        target_icon = QLabel(); target_icon.setPixmap(celestial_icon("monitor-screen", px(18), "#e9e2ff").pixmap(px(18), px(18))); tt.addWidget(target_icon)
        target_text = QLabel("Target Display"); target_text.setStyleSheet("font-size: 14px; font-weight: 600;"); tt.addWidget(target_text); tt.addStretch(1)
        self.target = QComboBox(); self.target.setMinimumWidth(px(240)); self.target.setIconSize(QSize(px(16), px(16)))
        from ..capabilities import DEVICES
        for index in range(self.editor.apply_target.count()):
            ids = self.editor.apply_target.itemData(index); label = self.editor.apply_target.itemText(index)
            if len(ids) == 1 and ids[0] in DEVICES: label += " ({} × {})".format(*DEVICES[ids[0]].encoded_size)
            self.target.addItem(celestial_icon("monitor-screen", px(16), ACCENT_HI), label, ids)
        self.preview_button = self._button("Preview", "play", deep=True); self.apply_button = self._button("Apply to Display", "check", primary=True)
        self.preview_button.setCheckable(True)
        tg.addWidget(target_title, 0, 0); tg.addWidget(self.target, 1, 0); tg.addWidget(self.preview_button, 0, 1, 2, 1); tg.addWidget(self.apply_button, 0, 2, 2, 1)
        self.target_panel = target
        main = QHBoxLayout(); main.setSpacing(px(14)); work = QVBoxLayout(); work.setSpacing(px(8)); main.addLayout(work, 1)
        # ---- toolbar: workspace tabs + history / zoom ------------------------------------------------------------
        bar = QFrame(); bar.setObjectName("celBar"); br = QHBoxLayout(bar); br.setContentsMargins(px(4), px(4), px(8), px(4)); br.setSpacing(px(2)); bar.setFixedHeight(px(50))
        self.tab_group = QButtonGroup(self); self.tabs: dict[str, QPushButton] = {}
        for key, label in (("canvas", "Canvas"), ("widgets", "Widgets"), ("layers", "Layers"), ("layouts", "Layouts"), ("effects", "Effects"), ("animations", "Animations")):
            button = QPushButton(label); button.setObjectName("celTab"); button.setCheckable(True); button.setIcon(celestial_icon(key, px(16), MUTED)); button.setIconSize(QSize(px(16), px(16)))
            button.setIconSize(QSize(px(18), px(18))); button.setMinimumHeight(px(40))
            if self.tabs: br.addWidget(self._separator())
            self.tab_group.addButton(button); self.tabs[key] = button; br.addWidget(button); button.clicked.connect(lambda _=False, k=key: self.show_tab(k))
        br.addWidget(self._separator()); br.addStretch(1)
        self.undo = self._tool("undo", "Undo (Ctrl+Z)", flat=True); self.redo = self._tool("redo", "Redo (Ctrl+Y)", flat=True)
        self.zoom_out = self._tool("minus", "Zoom out", flat=True); self.zoom_label = QLabel("100%"); self.zoom_label.setFixedWidth(px(50)); self.zoom_label.setAlignment(Qt.AlignCenter)
        self.zoom_in = self._tool("plus", "Zoom in", flat=True); self.fit = self._tool("fit", "Fit canvas"); self.grid = self._tool("grid", "Show grid"); self.grid.setCheckable(True)
        self.inspector_toggle = self._tool("sliders", "Show inspector"); self.inspector_toggle.hide()
        history = self._group(self.undo, self.redo); zoom = self._group(self.zoom_out, self.zoom_label, self.zoom_in)
        for widget in (history, zoom, self.fit, self.grid, self.inspector_toggle): br.addWidget(widget); br.addSpacing(px(4))
        work.addWidget(bar)
        # ---- body: left tool panel | canvas + transport | inspector -----------------------------------------------
        body = QHBoxLayout(); body.setSpacing(px(10))
        self.left = QFrame(); self.left.setObjectName("celPanel"); self.left.setFixedWidth(px(212)); left = QVBoxLayout(self.left); left.setContentsMargins(px(12), px(12), px(12), px(12)); left.setSpacing(px(8))
        self.left_title = QLabel("Add Widget"); self.left_title.setObjectName("celSection"); left.addWidget(self.left_title)
        self.left_stack = QStackedWidget(); left.addWidget(self.left_stack, 1)
        add_page = QWidget(); ap = QVBoxLayout(add_page); ap.setContentsMargins(0, 0, 0, 0); ap.setSpacing(px(8))
        self.search = QLineEdit(); self.search.setPlaceholderText("Search widgets..."); ap.addWidget(self.search)
        self.widget_list = QListWidget(); self.widget_list.setObjectName("celList"); self.widget_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for icon, title, subtitle, kind in WIDGET_TYPES:
            item = QListWidgetItem(); item.setData(Qt.UserRole, kind); item.setData(Qt.UserRole + 1, f"{title} {subtitle}".casefold()); item.setToolTip(f"{title} — {subtitle}")
            item.setSizeHint(QSize(px(180), px(54))); self.widget_list.addItem(item); self.widget_list.setItemWidget(item, self._widget_row(icon, title, subtitle))
        ap.addWidget(self.widget_list, 1); self.left_stack.addWidget(add_page)
        self.left_host = {k: self._host() for k in ("widgets", "layers", "layouts", "effects", "animations")}
        for host in self.left_host.values(): self.left_stack.addWidget(host)
        body.addWidget(self.left)
        center = QVBoxLayout(); center.setSpacing(px(10))
        self.canvas_frame = QFrame(); self.canvas_frame.setObjectName("celPanel"); self.canvas_host = QVBoxLayout(self.canvas_frame); self.canvas_host.setContentsMargins(px(8), px(8), px(8), px(8))
        center.addWidget(self.canvas_frame, 1)
        transport = QFrame(); transport.setObjectName("celBar"); tr = QHBoxLayout(transport); tr.setContentsMargins(px(12), px(6), px(12), px(6)); tr.setSpacing(px(12))
        self.play = self._tool("play", "Play / pause media", flat=True); self.step = self._tool("step", "Next frame (pause)", flat=True)
        self.progress = QSlider(Qt.Horizontal); self.progress.setObjectName("celSlider"); self.progress.setRange(0, 1000); self.progress.setEnabled(False)
        self.progress.setToolTip("Playback position (the background plays continuously; seeking is not available)")
        self.time_label = QLabel("00:00 / 00:00"); self.time_label.setStyleSheet("font-size: 13px;")
        for widget in (self.play, self.step): tr.addWidget(widget)
        self.loop_button = self._tool("loop", "Loop: repeat the background in the editor and on the LCD", flat=True); self.loop_button.setCheckable(True); self.loop_button.setChecked(True)
        # No volume control: ONI decodes video frames only and has no audio output, so a sound button would do nothing.
        tr.addWidget(self.progress, 1); tr.addWidget(self.time_label); tr.addSpacing(px(6)); tr.addWidget(self.loop_button); center.addWidget(transport)
        transport.setFixedHeight(px(48))
        body.addLayout(center, 1); work.addLayout(body, 1)
        self.inspector = QFrame(); self.inspector.setObjectName("celPanel"); self.inspector.setFixedWidth(px(306)); ins = QVBoxLayout(self.inspector); ins.setContentsMargins(px(12), px(12), px(12), px(12)); ins.setSpacing(px(8))
        head = QHBoxLayout(); head.setSpacing(px(8)); head_icon = QLabel(); head_icon.setPixmap(celestial_icon("sliders", px(18), "#e9e2ff").pixmap(px(18), px(18)))
        head_text = QLabel("Inspector"); head_text.setObjectName("celSection"); self.inspector_close = self._tool("win-close", "Hide inspector", flat=True); self.inspector_close.setFixedSize(px(26), px(26))
        head.addWidget(head_icon); head.addWidget(head_text); head.addStretch(1); head.addWidget(self.inspector_close); ins.addLayout(head)
        tabs = QHBoxLayout(); tabs.setSpacing(px(4)); self.inspector_group = QButtonGroup(self); self.inspector_tabs = {}
        for key, label in (("properties", "Properties"), ("style", "Style"), ("animation", "Animation")):
            button = QPushButton(label); button.setObjectName("celTab"); button.setCheckable(True); self.inspector_group.addButton(button); self.inspector_tabs[key] = button; tabs.addWidget(button)
            button.clicked.connect(lambda _=False, k=key: self.show_inspector(k))
        ins.addLayout(tabs)
        self.inspector_stack = QStackedWidget(); ins.addWidget(self.inspector_stack, 1)
        self.media_panel = self._media_panel(); self.media_scroll = QScrollArea(); self.media_scroll.setWidget(self.media_panel); self.media_scroll.setWidgetResizable(True)
        self.media_scroll.setFrameShape(QFrame.NoFrame); self.media_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.media_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.inspector_stack.addWidget(self.media_scroll)   # short windows scroll instead of squeezing rows together
        self.properties_host = self._host(); self.inspector_stack.addWidget(self.properties_host)
        self.style_host = self._host(); self.inspector_stack.addWidget(self.style_host)
        self.animation_host = self._animation_panel(); self.inspector_stack.addWidget(self.animation_host)
        main.addWidget(self.inspector); root.addLayout(main, 1)
        # ---- status bar: live sensors, project, autosave ---------------------------------------------------------
        status = QFrame(); status.setObjectName("celBar"); st = QHBoxLayout(status); st.setContentsMargins(px(12), px(6), px(14), px(6)); st.setSpacing(px(18))
        self.sensor_mode = QComboBox(); self.sensor_mode.setFixedWidth(px(150)); self.sensor_mode.setIconSize(QSize(px(18), px(18)))
        for mode in ("Live Sensors", "Sample Data", "Missing Data"): self.sensor_mode.addItem(celestial_icon("pulse", px(18), ACCENT_HI), mode)
        st.addWidget(self.sensor_mode); st.addSpacing(px(18))
        self.meters = {}
        for key, label in (("cpu", "CPU"), ("gpu", "GPU"), ("ram", "RAM"), ("fps", "FPS")):
            box = QVBoxLayout(); box.setSpacing(px(3)); text = QLabel(f"<b>{label}</b>  --"); text.setTextFormat(Qt.RichText); bar_ = QProgressBar(); bar_.setObjectName("celMeter"); bar_.setTextVisible(False); bar_.setRange(0, 100); bar_.setMinimumWidth(px(80)); bar_.setMaximumWidth(px(150))
            box.addWidget(text); box.addWidget(bar_); st.addLayout(box); self.meters[key] = (label, text, bar_)
        st.addStretch(1); self.project_label = QLabel("Project: —"); self.autosave_label = QLabel("Auto Save: --:--"); self.autosave_label.setTextFormat(Qt.RichText); st.setSpacing(px(24)); self.autosave_ok = QLabel(); self.autosave_ok.setPixmap(celestial_icon("check", px(16), "#4ade80").pixmap(px(16), px(16)))
        for widget in (self.project_label, self.autosave_label, self.autosave_ok): st.addWidget(widget)
        root.addWidget(status)
        self._wire(); self.status_timer = QTimer(self); self.status_timer.setInterval(500); self.status_timer.timeout.connect(self.refresh_status)
        self.tabs["canvas"].setChecked(True); self.inspector_tabs["properties"].setChecked(True)
        # The canvas is re-fitted after layout changes (show, window resize), debounced so resizing stays smooth.
        self._refit = QTimer(self); self._refit.setSingleShot(True); self._refit.setInterval(120); self._refit.timeout.connect(self.editor.fit_canvas)
        self._sync_timer = QTimer(self); self._sync_timer.setSingleShot(True); self._sync_timer.setInterval(0); self._sync_timer.timeout.connect(self.sync_from_document)
        self._compact = None; self._header_buttons = (self.new_project, self.from_media, self.from_template, self.open_project, self.preview_button, self.apply_button)
        self._labels = {button: button.text() for button in (*self._header_buttons, *self.tabs.values())}

    def _widget_row(self, icon, title, subtitle):
        row = QWidget(); row.setAttribute(Qt.WA_TransparentForMouseEvents); layout = QHBoxLayout(row); layout.setContentsMargins(px(8), px(4), px(6), px(4)); layout.setSpacing(px(10))
        layout.addWidget(IconTile(icon, px(32)))
        texts = QVBoxLayout(); texts.setSpacing(0); name = QLabel(title); name.setStyleSheet("font-size: 13px; font-weight: 600; color: white;")
        detail = QLabel(subtitle); detail.setStyleSheet(f"font-size: 11px; color: {MUTED};"); texts.addWidget(name); texts.addWidget(detail); layout.addLayout(texts, 1)
        return row

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.isVisible(): self._refit.start()
        compact = self.width() < px(1360)
        if compact == self._compact: return
        self._compact = compact
        # Narrow windows: tabs show icons only and header actions drop their icons, so no label is ever clipped.
        for button in self.tabs.values():
            button.setText("" if compact else self._labels[button]); button.setToolTip(self._labels[button])
        for button in self._header_buttons:
            button.setIconSize(QSize(0, 0) if compact else QSize(px(18), px(18)))
            button.setStyleSheet(scale_css("padding: 6px 8px; font-size: 12px;") if compact else "")
        self.subtitle.setVisible(not compact)
    # ---- small builders ----------------------------------------------------------------------------------------
    def _button(self, text, icon, *, primary=False, deep=False):
        button = QPushButton(text); button.setObjectName("celPrimary" if primary else "celDeep" if deep else "celButton"); button.setCursor(Qt.PointingHandCursor)
        button.setIcon(celestial_icon(icon, px(18), "#ffffff")); button.setIconSize(QSize(px(18), px(18))); button.setMinimumHeight(px(44)); return button

    @staticmethod
    def _separator():
        line = QFrame(); line.setObjectName("celSep"); line.setFixedSize(px(1), px(26)); return line

    @staticmethod
    def _group(*widgets):
        frame = QFrame(); frame.setObjectName("celGroup"); row = QHBoxLayout(frame); row.setContentsMargins(px(2), px(2), px(2), px(2)); row.setSpacing(0)
        for widget in widgets: row.addWidget(widget)
        return frame

    def _tool(self, icon, tip, flat=False):
        button = QPushButton(); button.setObjectName("celFlat" if flat else "celTool"); button.setIcon(celestial_icon(icon, px(18), TEXT)); button.setIconSize(QSize(px(18), px(18))); button.setToolTip(tip); button.setAccessibleName(tip); button.setFixedSize(px(36), px(34)) if flat else button.setFixedSize(px(38), px(34)); button.setCursor(Qt.PointingHandCursor); return button

    @staticmethod
    def _host():
        host = QWidget(); layout = QVBoxLayout(host); layout.setContentsMargins(0, 0, 0, 0); return host

    def _media_panel(self):
        panel = QWidget(); grid = QGridLayout(panel); grid.setContentsMargins(0, px(6), 0, 0); grid.setVerticalSpacing(px(9)); grid.setHorizontalSpacing(px(10)); grid.setColumnStretch(1, 1)
        title = QLabel("Media Source"); title.setStyleSheet("font-weight: 600;"); grid.addWidget(title, 0, 0, 1, 2)
        card = QFrame(); card.setObjectName("celCard"); card.setMinimumHeight(px(58)); cr = QHBoxLayout(card); cr.setContentsMargins(px(6), px(6), px(8), px(6)); cr.setSpacing(px(10))
        self.media_thumb = QLabel(); self.media_thumb.setFixedSize(px(56), px(40)); self.media_thumb.setStyleSheet(f"border-radius: 6px; background: {PANEL_2};")
        texts = QVBoxLayout(); texts.setSpacing(px(1)); self.media_name = ElidedLabel("No media"); self.media_name.setStyleSheet("font-weight: 600;"); self.media_info = QLabel("Choose a photo, GIF or video"); self.media_info.setObjectName("celFaint")
        self.media_info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # long file names never widen the inspector
        texts.addWidget(self.media_name); texts.addWidget(self.media_info)
        self.media_browse = self._tool("folder", "Choose photo, GIF or video")
        cr.addWidget(self.media_thumb); cr.addLayout(texts, 1); cr.addWidget(self.media_browse); grid.addWidget(card, 1, 0, 1, 2)
        grid.addWidget(QLabel("Fit Mode"), 2, 0); self.fit_mode = QComboBox()
        for label, value in (("Cover (Fill)", "cover"), ("Contain (Fit)", "contain"), ("Stretch", "stretch"), ("Center", "center")): self.fit_mode.addItem(label, value)
        grid.addWidget(self.fit_mode, 2, 1)
        grid.addWidget(QLabel("Opacity"), 3, 0); orow = QHBoxLayout(); self.opacity = QSlider(Qt.Horizontal); self.opacity.setObjectName("celSlider"); self.opacity.setRange(0, 100)
        self.opacity_label = QLabel("100%"); self.opacity_label.setFixedWidth(px(46)); self.opacity_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter); orow.addWidget(self.opacity, 1); orow.addWidget(self.opacity_label); grid.addLayout(orow, 3, 1)
        grid.addWidget(QLabel("Loop"), 4, 0); self.loop = QCheckBox(); self.loop.setObjectName("celSwitch"); self.loop.setChecked(True)
        self.loop.setToolTip("Repeat the background. Saved with the theme and used by the editor and by the LCD output.\nOff: the clip plays once and its last frame stays.")
        grid.addWidget(self.loop, 4, 1, Qt.AlignRight)
        grid.addWidget(QLabel("Preview FPS"), 5, 0); self.playback_fps = QComboBox()
        self.playback_fps.setToolTip("How often the editor redraws the background (editor only).\nThe LCD plays every frame at the media's own rate, up to the panel's limit; its live rate is shown below.")
        grid.addWidget(self.playback_fps, 5, 1)
        for combo in (self.fit_mode, self.playback_fps): combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); combo.setMinimumContentsLength(8)
        self.lcd_rate = QLabel("LCD: not playing this background"); self.lcd_rate.setObjectName("celFaint"); self.lcd_rate.setWordWrap(True); grid.addWidget(self.lcd_rate, 6, 0, 1, 2)
        self.media_relink = QPushButton("Relink missing media"); self.media_relink.setObjectName("celPrimary"); grid.addWidget(self.media_relink, 7, 0, 1, 2)
        self.section_rows = {}
        for row, (key, icon, label) in enumerate((("transform", "move", "Transform"), ("border", "square", "Border && Shadow"), ("color", "sparkle", "Color && Effects")), start=8):
            button = QPushButton(label); button.setObjectName("celRow"); button.setIcon(celestial_icon(icon, px(16), ACCENT_HI)); button.setIconSize(QSize(px(16), px(16))); button.setLayoutDirection(Qt.LeftToRight)
            chevron = QLabel(button); chevron.setPixmap(celestial_icon("chevron-right", px(14), "#e9e2ff").pixmap(px(14), px(14))); chevron.setAttribute(Qt.WA_TransparentForMouseEvents); self.section_rows[key] = (button, chevron)
            button.installEventFilter(self); grid.addWidget(button, row, 0, 1, 2)
        grid.setRowStretch(11, 1); return panel

    def _animation_panel(self):
        panel = QWidget(); grid = QGridLayout(panel); grid.setContentsMargins(0, px(6), 0, 0); grid.setVerticalSpacing(px(12)); grid.setHorizontalSpacing(px(10)); grid.setColumnStretch(1, 1)
        title = QLabel("Live Updates"); title.setStyleSheet("font-weight: 600;"); grid.addWidget(title, 0, 0, 1, 2)
        grid.addWidget(QLabel("Sensor refresh"), 1, 0); self.refresh_rate = QComboBox()
        for index in range(self.editor.apply_fps.count()): self.refresh_rate.addItem(self.editor.apply_fps.itemText(index), self.editor.apply_fps.itemData(index))
        grid.addWidget(self.refresh_rate, 1, 1)
        note = QLabel("How often sensor layers are redrawn on the LCD. The media background keeps its own frame rate."); note.setObjectName("celFaint"); note.setWordWrap(True); grid.addWidget(note, 2, 0, 1, 2)
        grid.setRowStretch(3, 1); return panel

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            for button, chevron in getattr(self, "section_rows", {}).values():
                if obj is button: chevron.move(button.width() - px(28), (button.height() - px(14)) // 2)
        return super().eventFilter(obj, event)

    def _media_fps_choices(self):
        """Preview FPS for the editor: the source rate (capped at 60) plus common lower rates."""
        theme = self.editor.document.theme; source = 0.0
        path = media_path_for(theme, self.editor.document.asset_root)
        if path is not None and path.is_file():
            try:
                from ..theme_media import media_background_kind
                if media_background_kind(path.name) == "video":
                    import cv2
                    capture = cv2.VideoCapture(str(path)); source = capture.get(cv2.CAP_PROP_FPS) or 0.0; capture.release()
                elif media_background_kind(path.name) == "gif":
                    from ..theme_media import media_duration
                    from PIL import Image
                    with Image.open(path) as image: frames = getattr(image, "n_frames", 1)
                    duration = media_duration(path); source = frames / duration if duration else 0.0
            except Exception: source = 0.0
        self._source_fps = round(min(60.0, source)) if source else 0
        choices = ([(f"{self._source_fps} FPS (Source)", float(self._source_fps))] if self._source_fps else []) + [(f"{v} FPS", float(v)) for v in (60, 30, 24, 15) if v != self._source_fps]
        current = getattr(self.editor, "media_preview_fps", 24.0)
        self.playback_fps.blockSignals(True); self.playback_fps.clear()
        for label, value in choices: self.playback_fps.addItem(label, value)
        index = next((i for i, (_l, v) in enumerate(choices) if abs(v - current) < .5), -1)
        if index < 0: self.playback_fps.addItem(f"{current:g} FPS", current); index = self.playback_fps.count() - 1
        self.playback_fps.setCurrentIndex(index); self.playback_fps.blockSignals(False)

    # ---- wiring to the shared editor -----------------------------------------------------------------------------
    def _wire(self):
        e = self.editor
        # Lambdas (not bound methods) so every click reaches the editor's current implementation.
        self.new_project.clicked.connect(lambda: e.new_theme()); self.from_media.clicked.connect(lambda: e.new_project_from_media())
        self.from_template.clicked.connect(lambda: (self.tabs["layouts"].setChecked(True), self.show_tab("layouts")))
        self.open_project.clicked.connect(lambda: e.open_theme())
        self.target.currentIndexChanged.connect(self._target_changed)
        # Editor signals go to bound methods so they are disconnected automatically when this page is destroyed.
        e.apply_target.currentIndexChanged.connect(self._editor_target_changed)
        self.preview_button.toggled.connect(self._preview)
        self.apply_button.clicked.connect(self._apply)
        self.undo.clicked.connect(e.document.undo); self.redo.clicked.connect(e.document.redo)
        self.zoom_in.clicked.connect(e.canvas.zoom_in); self.zoom_out.clicked.connect(e.canvas.zoom_out); self.fit.clicked.connect(e.fit_canvas)
        self.grid.setChecked(e.grid_toggle.isChecked()); self.grid.toggled.connect(e.grid_toggle.setChecked)
        self.widget_list.itemDoubleClicked.connect(self._add_widget); self.widget_list.itemActivated.connect(self._add_widget)
        self.search.textChanged.connect(self._filter_widgets)
        self.play.clicked.connect(lambda: e.media_play.setChecked(not e.media_play.isChecked()))
        self.step.clicked.connect(self._step)
        self.media_browse.clicked.connect(lambda: e.import_background()); self.media_relink.clicked.connect(lambda: e.relink_media())
        self.loop.toggled.connect(self._set_loop); self.loop_button.toggled.connect(self.loop.setChecked)
        self.playback_fps.currentIndexChanged.connect(self._set_playback_fps)
        self.section_rows["transform"][0].clicked.connect(lambda: self._open_section("style")); self.section_rows["border"][0].clicked.connect(lambda: self._open_section("style"))
        self.section_rows["color"][0].clicked.connect(lambda: (self.tabs["effects"].setChecked(True), self.show_tab("effects")))
        self.inspector_close.clicked.connect(lambda: self._set_inspector(False)); self.inspector_toggle.clicked.connect(lambda: self._set_inspector(True))
        self.fit_mode.currentIndexChanged.connect(lambda _i: e.background_fit.setCurrentText(self.fit_mode.currentData()))
        self.opacity.valueChanged.connect(lambda value: (self.opacity_label.setText(f"{value}%"), e.background_opacity.setValue(value)))
        self.refresh_rate.currentIndexChanged.connect(lambda index: e.apply_fps.setCurrentIndex(index))
        self.sensor_mode.currentTextChanged.connect(e.preview_mode.setCurrentText)
        e.scene.selectionIdsChanged.connect(self._editor_selection_changed)
        e.document.historyChanged.connect(self._editor_history_changed)
        e.document.themeChanged.connect(self._editor_theme_changed)

    def _target_changed(self, index):
        """The Target Display also chooses the canvas: picking the other panel switches the project to its size
        (the editor asks whether to scale the layout or keep coordinates; Cancel keeps the current panel)."""
        e = self.editor; e.apply_target.setCurrentIndex(index); ids = self.target.itemData(index) or ()
        if len(ids) == 1 and e.document.theme is not None and e.document.theme.canvas.preset != ids[0]:
            preset = e.preset.findData(ids[0])
            if preset >= 0: e.preset.setCurrentIndex(preset)

    def _editor_target_changed(self, index):
        if self.target.currentIndex() != index: self.target.setCurrentIndex(index)

    def _editor_selection_changed(self, _ids): self._selection_changed()

    def _editor_history_changed(self, can_undo, can_redo): self.undo.setEnabled(can_undo); self.redo.setEnabled(can_redo)

    def _editor_theme_changed(self, _theme): self._sync_timer.start()

    def _set_loop(self, on):
        self.loop_button.blockSignals(True); self.loop_button.setChecked(on); self.loop_button.blockSignals(False)
        document = self.editor.document
        if document.theme is not None and document.theme.background_media and document.theme.background_media_loop != on:
            document.mutate(lambda theme: setattr(theme, "background_media_loop", bool(on)))
            QTimer.singleShot(0, self.editor.sync_media)

    def _set_playback_fps(self, _index):
        value = self.playback_fps.currentData()
        if value: self.editor.media_preview_fps = float(value); self.editor.sync_media()

    def _open_section(self, key):
        self.inspector_tabs[key].setChecked(True); self.show_inspector(key)

    def _set_inspector(self, visible):
        self.inspector.setVisible(visible); self.inspector_toggle.setVisible(not visible); self._refit.start()

    def _preview(self, on):
        e = self.editor
        if on: e.preview_mode.setCurrentText("Live Sensors"); e.media_play.setChecked(False)
        else: e.media_play.setChecked(True)
        self.preview_button.setText("Stop Preview" if on else "Preview")

    def _apply(self):
        self.editor.apply_target.setCurrentIndex(self.target.currentIndex()); self.editor.apply_fps.setCurrentIndex(self.refresh_rate.currentIndex()); self.editor.apply_to_display()

    def _add_widget(self, item):
        kind = item.data(Qt.UserRole)
        if kind == "@media": self.editor.import_background(); return
        if self.editor.document.theme is None: return
        if kind == "@shape": self._add_shape(); return
        self.editor.add_element(kind)

    def _add_shape(self):
        """A rounded panel: a text element with no text, a fill and a border (the renderer's panel primitive)."""
        from ..sensor_theme import ThemeElement
        document = self.editor.document; theme = document.theme
        element = ThemeElement.from_dict({"id": document._unique_element_id("text"), "name": "Shape", "type": "text", "text": "",
                                          "x": round(theme.canvas.width * .1), "y": round(theme.canvas.height * .15), "width": min(320, theme.canvas.width), "height": min(140, theme.canvas.height),
                                          "background_color": "#2A1650", "border_color": "#8B5CF6", "border_width": 2, "corner_radius": 18})
        document.mutate(lambda current: current.elements.append(element))
        QTimer.singleShot(0, lambda: self.editor.scene.select_ids([element.id]))

    def _filter_widgets(self, text):
        needle = text.casefold()
        for index in range(self.widget_list.count()):
            item = self.widget_list.item(index); item.setHidden(bool(needle) and needle not in str(item.data(Qt.UserRole + 1)))

    def _step(self):
        e = self.editor; e.media_play.setChecked(True)
        player = e._media_player
        if player is not None and player._scheduler is not None:
            player.resume(); QTimer.singleShot(60, player.pause)

    def show_tab(self, key):
        titles = {"canvas": "Add Widget", "widgets": "Components", "layers": "Layers", "layouts": "Layouts", "effects": "Background & Effects", "animations": "Animation"}
        self.left_title.setText(titles[key]); self.left_stack.setCurrentIndex(0 if key == "canvas" else 1 + list(self.left_host).index(key))

    def show_inspector(self, key):
        if key == "properties": self._selection_changed()
        else: self.inspector_stack.setCurrentWidget(self.style_host if key == "style" else self.animation_host)

    def _selection_changed(self):
        if not self.inspector_tabs["properties"].isChecked(): return
        selected = self.editor.selected_ids()
        self.inspector_stack.setCurrentWidget(self.properties_host if selected else self.media_scroll)

    def sync_from_document(self):
        e = self.editor; theme = e.document.theme
        if theme is None: return
        for widget in (self.fit_mode, self.opacity, self.refresh_rate, self.sensor_mode, self.loop): widget.blockSignals(True)
        self.loop.setChecked(theme.background_media_loop); self.loop_button.blockSignals(True); self.loop_button.setChecked(theme.background_media_loop); self.loop_button.blockSignals(False)
        index = self.fit_mode.findData(theme.background_fit); self.fit_mode.setCurrentIndex(max(0, index))
        self.opacity.setValue(round(theme.background_opacity * 100)); self.opacity_label.setText(f"{round(theme.background_opacity * 100)}%")
        self.refresh_rate.setCurrentIndex(e.apply_fps.currentIndex()); self.sensor_mode.setCurrentText(e.preview_mode.currentText())
        for widget in (self.fit_mode, self.opacity, self.refresh_rate, self.sensor_mode, self.loop): widget.blockSignals(False)
        self._media_fps_choices()
        media = theme.background_media or theme.background_asset
        self.media_name.setText(Path(media).name if media else "No media")
        missing = e.document.missing_media
        self.media_relink.setVisible(bool(missing)); animated = bool(theme.background_media) and not missing
        for widget in (self.loop, self.loop_button, self.playback_fps, self.play, self.step): widget.setEnabled(animated)
        self.media_info.setText("Missing — relink the file" if missing else f"{theme.canvas.width} × {theme.canvas.height}" + (f" · {self._source_fps} FPS" if animated and getattr(self, "_source_fps", 0) else ""))
        self.project_label.setText(f"Project: {theme.name}")
        thumb = QPixmap()
        if e.scene.media_frame is not None: thumb = QPixmap.fromImage(e.scene.media_frame)
        elif theme.background_asset and e.document.asset_root: thumb = QPixmap(str(Path(e.document.asset_root).joinpath(*theme.background_asset.split("/"))))
        self.media_thumb.setPixmap(thumb.scaled(px(56), px(40), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation) if not thumb.isNull() else QPixmap())

    def refresh_status(self):
        e = self.editor; self.zoom_label.setText(e.zoom_label.text()); self._update_lcd_rate()
        if self.media_thumb.pixmap().isNull() and e.scene.media_frame is not None:
            self.media_thumb.setPixmap(QPixmap.fromImage(e.scene.media_frame).scaled(px(56), px(40), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
        player = e._media_player
        playing = player is not None and player.animated and not e.media_play.isChecked()
        self.play.setIcon(celestial_icon("pause" if playing else "play", px(18), TEXT))
        if player is not None and player.duration_seconds > 0:
            position = player.position_seconds % player.duration_seconds
            self.progress.setValue(int(position / player.duration_seconds * 1000)); self.time_label.setText(f"{self._clock(position)} / {self._clock(player.duration_seconds)}")
        else: self.progress.setValue(0); self.time_label.setText("00:00 / 00:00")
        values = e.scene.values if e.scene.values is not None else {}
        if self._resolver is None:
            from ..sensor_theme import SensorBindingResolver
            self._resolver = SensorBindingResolver()
        try: resolved = self._resolver.resolve_many(("cpu.usage", "cpu.temperature", "gpu.usage", "gpu.temperature", "memory.usage", "game.fps"), values)
        except Exception: resolved = {}
        for key, binding, extra in (("cpu", "cpu.usage", "cpu.temperature"), ("gpu", "gpu.usage", "gpu.temperature"), ("ram", "memory.usage", None), ("fps", "game.fps", None)):
            label, text, bar = self.meters[key]; value = resolved.get(binding); temp = resolved.get(extra) if extra else None
            if value is None: text.setText(f"<b>{label}</b>&nbsp;&nbsp;--"); bar.setValue(0); continue
            if value.available:
                from .pages import _tile_reading
                number = _tile_reading(binding, value, "" if key == "fps" else "%")
                if number is None: text.setText(f"<b>{label}</b>&nbsp;&nbsp;--"); bar.setValue(0); continue
                shown = f"{number:.0f}" if key == "fps" else f"{number:.0f}%"
                text.setText(f"<b>{label}</b>&nbsp;&nbsp;{shown}" + (f"&nbsp;&nbsp;&nbsp;<img src='{THERMO}' width='{px(14)}' height='{px(14)}'>&nbsp;<span style='color:#d8d0f0'>{self._number(temp.value):.0f}°C</span>" if temp is not None and temp.available else ""))
                bar.setValue(int(max(0, min(100, number if key != "fps" else number / 2.4))))
            else: text.setText(f"<b>{label}</b>&nbsp;&nbsp;--"); bar.setValue(0)
        remaining = e.autosave_timer.remainingTime() if e.autosave_timer.isActive() else -1
        self.autosave_label.setText(f"Auto Save:&nbsp; <b>{self._clock(remaining / 1000)}</b>" if remaining >= 0 else "Auto Save: off")
        self.window.celestial_controller.sync_chrome()
        self.window.celestial_rail.set_connection(len(getattr(self.window, "cards", ())))

    def _update_lcd_rate(self):
        """What the selected LCD is really doing with this background (the editor preview rate does not change it)."""
        theme = self.editor.document.theme; path = media_path_for(theme, self.editor.document.asset_root) if theme is not None and theme.background_media else None
        if path is None: self.lcd_rate.setText(""); return
        parts = []
        for device_id in self.target.currentData() or ():
            card = self.window.card_by_id.get(device_id)
            scheduler = getattr(card, "scheduler", None)
            if card is None or card.path is None or Path(card.path) != path or scheduler is None or not scheduler.is_active: continue
            sending = bool(getattr(card.hardware_sender, "enabled", False))
            ceiling = fps_profiles.measured_ceiling(device_id, card.quality_box.currentText())
            limit = f" of ~{ceiling:.0f} max" if ceiling else ""
            parts.append(f"{DISPLAY_SHORT.get(device_id, device_id)} {card.session.metrics.actual_fps:.0f} FPS{limit}" if sending else f"{DISPLAY_SHORT.get(device_id, device_id)} preview only")
        loop = "loops" if theme.background_media_loop else "plays once"
        self.lcd_rate.setText(("LCD output: " + " · ".join(parts) + f" · {loop}") if parts else f"LCD: not playing this background yet (Apply to Display) · {loop}")

    @staticmethod
    def _number(value):
        try: return float(value)
        except (TypeError, ValueError): return 0.0

    @staticmethod
    def _clock(seconds):
        seconds = max(0, int(seconds)); return f"{seconds // 60:02d}:{seconds % 60:02d}"

    # ---- borrowing the editor's live widgets while the Studio is visible -------------------------------------------
    def _borrow(self, widget, host_layout):
        parent_layout = None; index = -1; splitter = None
        container = widget.parentWidget()
        if isinstance(container, QSplitter): splitter = container; index = container.indexOf(widget)
        elif container is not None and container.layout() is not None:
            parent_layout = self._find_layout(container.layout(), widget)
            if parent_layout is not None: index = parent_layout.indexOf(widget)
        self._borrowed.append((widget, parent_layout, splitter, index, container, widget.isVisible(), widget.minimumSize()))
        widget.setMinimumSize(0, 0)   # the Celestial column decides the size; the original minimum is restored on return
        host_layout.addWidget(widget); widget.show()

    def _find_layout(self, layout, widget):
        if layout.indexOf(widget) >= 0: return layout
        for i in range(layout.count()):
            child = layout.itemAt(i).layout()
            if child is not None:
                found = self._find_layout(child, widget)
                if found is not None: return found
        return None

    def _give_back(self):
        if self._borrowed and getattr(self, "_canvas_brush", None) is not None: self.editor.canvas.setBackgroundBrush(self._canvas_brush); self._canvas_brush = None
        for widget, layout, splitter, index, container, visible, minimum in reversed(self._borrowed):
            widget.setMinimumSize(minimum)
            if splitter is not None: splitter.insertWidget(index, widget)
            elif isinstance(layout, QBoxLayout): layout.insertWidget(index, widget)
            elif layout is not None: layout.addWidget(widget)
            else: widget.setParent(container)
            widget.setVisible(visible)
        self._borrowed.clear()

    def showEvent(self, event):
        super().showEvent(event); self.ensure_borrowed()
        if self.editor.preview_mode.currentText() == "Live Sensors": self.editor.live_timer.start()
        self.sync_from_document(); self.status_timer.start(); self.editor.sync_media(); self._refit.start()

    def ensure_borrowed(self):
        """Take the editor's live widgets if this Studio does not hold them (idempotent; also called by the shell
        after a scale rebuild, so the canvas is never left with the hidden classic page)."""
        if self._borrowed and not self.isAncestorOf(self.editor.canvas): self._give_back()   # stale: something took it back
        if not self._borrowed:
            e = self.editor
            self._borrow(e.canvas, self.canvas_host); self._borrow(e.properties, self.properties_host.layout())
            self._borrow(e.components, self.left_host["widgets"].layout()); self._borrow(e.layers, self.left_host["layers"].layout())
            self._borrow(e.theme_list, self.left_host["layouts"].layout())
            bg = e.background_fit.parentWidget()
            if bg is not None: self._borrow(bg, self.left_host["effects"].layout())
            e.properties.show()
            self._canvas_brush = e.canvas.backgroundBrush(); e.canvas.setBackgroundBrush(QBrush(grid_tile()))

    def hideEvent(self, event):
        # Like the classic editor page: a hidden Studio keeps no decoder or live-sensor timer running.
        self.status_timer.stop(); self._give_back(); self.editor.live_timer.stop(); self.editor.stop_media(); super().hideEvent(event)

    def release(self):
        self.status_timer.stop(); self._give_back()



    # ---- shell integration ------------------------------------------------------------------------------------------
    def banner_spec(self):
        return {"title_card": self.title_card, "right": self.target_panel, "full": True}
