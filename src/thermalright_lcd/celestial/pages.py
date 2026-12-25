"""ONI Celestial pages: Home, Media Library, Themes, Profiles, Hardware Monitor, Performance, Settings, and the host
page that shows the remaining classic pages (Display controls, Diagnostics) inside the Celestial frame.

Pages are Celestial-native layouts that call the same application functions as the classic pages (settings,
media library, sensor theme store, profiles, runtime diagnostics, display cards); nothing here owns device state.
Each page is a responsive grid: columns follow the available width in reference pixels (narrow / normal / wide),
content is centred with a maximum width, and timers run only while the page is visible."""

from __future__ import annotations

import os
import time
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
    QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import fps_profiles
from .kit import (tint, ACCENT_2, ACCENT_HI, BAD, BORDER, FAINT, GOOD, MUTED, SCALE, TEXT, WARN, ElidedLabel, IconTile, MetricTile, ResizeWatcher, button, celestial_icon, label, panel, px,
                  section_header)

MAX_CONTENT = 2600   # reference px: beyond this the page content is centred (no stretched, empty panels)


def _title_html(first: str, second: str = "") -> str:
    return f"{first} <span style='color:{ACCENT_2}'>{second}</span>" if second else first


class CelestialPage(QWidget):
    """Common frame: scrollable, centred content with a maximum width; banner content; visible-only timers."""
    TITLE = ("", ""); SUBTITLE = ""; FULL_BANNER = False; REFRESH_MS = 0

    def __init__(self, window, controller):
        super().__init__(); self.window = window; self.controller = controller; self.setProperty("cel", True); self.setProperty("celbg", True); self.setAttribute(Qt.WA_StyledBackground, True)
        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea(); self.scroll.setObjectName("celScroll"); self.scroll.setWidgetResizable(True); self.scroll.setFrameShape(QFrame.NoFrame); self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget(); holder_row = QHBoxLayout(holder); holder_row.setContentsMargins(px(16), px(8), px(16), px(16)); holder_row.addStretch(0)
        self.content = QWidget(); self.content.setMaximumWidth(px(MAX_CONTENT)); self.body = QVBoxLayout(self.content); self.body.setContentsMargins(0, 0, 0, 0); self.body.setSpacing(px(14))
        holder_row.addWidget(self.content, 1); holder_row.addStretch(0); self.scroll.setWidget(holder); outer.addWidget(self.scroll)
        self._actions: list[QPushButton] = []; self._mode = None
        self.timer = QTimer(self); self.timer.timeout.connect(self._tick)
        if self.REFRESH_MS: self.timer.setInterval(self.REFRESH_MS)
        self._banner_card = None

    # banner ---------------------------------------------------------------------------------------------------------
    def actions(self) -> list[QPushButton]: return []

    def banner_spec(self) -> dict:
        if self._banner_card is None: self._banner_card = self._build_banner_card()
        return {"title_card": self._banner_card, "right": self._banner_right(), "full": self.FULL_BANNER}

    def _banner_right(self): return None

    def _build_banner_card(self) -> QWidget:
        card = QFrame(); card.setObjectName("celTitleCard" if self.FULL_BANNER else "celBannerText"); card.setStyleSheet("" if self.FULL_BANNER else "QFrame#celBannerText { background: transparent; border: none; }")
        layout = QVBoxLayout(card); layout.setContentsMargins(px(24), px(10), px(24), px(12)) if self.FULL_BANNER else layout.setContentsMargins(0, 0, 0, 0); layout.setSpacing(px(2))
        title = label(_title_html(*self.TITLE), 42 if self.FULL_BANNER else 34, 800, "white", rich=True); layout.addWidget(title)
        subtitle = label(self.SUBTITLE, 13 if self.FULL_BANNER else 14, 400, "#d9cff5" if not self.FULL_BANNER else MUTED, wrap=True); subtitle.setMaximumWidth(px(620)); layout.addWidget(subtitle)
        row = QHBoxLayout(); row.setSpacing(px(12)); self._actions = self.actions()
        for action in self._actions: row.addWidget(action)
        if self._actions: layout.addSpacing(px(10)); row.addStretch(1); layout.addLayout(row)
        return card

    # responsive grid ------------------------------------------------------------------------------------------------
    def width_units(self) -> float:
        return self.scroll.viewport().width() / max(.1, SCALE.value)

    def mode(self) -> str:
        units = self.width_units()
        return "wide" if units >= 2150 else "normal" if units >= 1150 else "narrow"

    def resizeEvent(self, event):
        super().resizeEvent(event); mode = self.mode()
        if mode != self._mode: self._mode = mode; self.relayout(mode)

    def relayout(self, mode: str): pass

    def banner_inset(self) -> int:
        """Extra left/right offset so the banner title lines up with the centred content column."""
        free = self.scroll.viewport().width() - 2 * px(16) - px(MAX_CONTENT)
        return max(0, free // 2)

    # visible-only refresh ---------------------------------------------------------------------------------------------
    def showEvent(self, event):
        super().showEvent(event); self.refresh()
        if self.REFRESH_MS: self.timer.start()
        mode = self.mode()
        if mode != self._mode: self._mode = mode; self.relayout(mode)

    def hideEvent(self, event):
        self.timer.stop(); super().hideEvent(event)

    def _tick(self):
        # minimizing the window sends no hide event to the page, so the periodic refresh checks it: nothing on screen
        # needs updating, and the first tick after the window is restored catches up
        top = QWidget.window(self)   # (self.window is the MainWindow attribute of every Celestial page)
        if not top.isMinimized(): self.refresh()

    def refresh(self): pass

    @staticmethod
    def place(grid: QGridLayout, widgets: list[tuple[QWidget, int, int, int, int]], columns: int):
        while grid.count(): grid.takeAt(0)
        for column in range(6): grid.setColumnStretch(column, 0)
        for widget, row, column, rows, cols in widgets: grid.addWidget(widget, row, column, rows, cols)
        for column in range(columns): grid.setColumnStretch(column, 1)


def _card(title: str, icon: str, *actions: QWidget) -> tuple[QFrame, QVBoxLayout]:
    frame = panel("celPanel"); layout = QVBoxLayout(frame); layout.setContentsMargins(px(16), px(14), px(16), px(16)); layout.setSpacing(px(10))
    layout.addLayout(section_header(title, *actions, icon=icon)); return frame, layout


def _link(text: str, slot) -> QPushButton:
    widget = QPushButton(text); widget.setObjectName("celLink"); widget.setCursor(Qt.PointingHandCursor); widget.clicked.connect(lambda _=False: slot()); return widget


def _empty(text: str, detail: str, action: QPushButton | None = None) -> QWidget:
    box = QWidget(); layout = QVBoxLayout(box); layout.setContentsMargins(px(8), px(18), px(8), px(18)); layout.setSpacing(px(6))
    head = label(text, 16, 600); head.setAlignment(Qt.AlignCenter); sub = label(detail, 13, 400, MUTED, wrap=True); sub.setAlignment(Qt.AlignCenter)
    layout.addStretch(1); layout.addWidget(head); layout.addWidget(sub)
    if action is not None:
        row = QHBoxLayout(); row.addStretch(1); row.addWidget(action); row.addStretch(1); layout.addSpacing(px(6)); layout.addLayout(row)
    layout.addStretch(1); return box


def _grid_list() -> QListWidget:
    listing = QListWidget(); listing.setObjectName("celGrid"); listing.setViewMode(QListWidget.IconMode); listing.setMovement(QListWidget.Static); listing.setResizeMode(QListWidget.Adjust)
    listing.setSelectionMode(QAbstractItemView.SingleSelection); listing.setWordWrap(True); listing.setUniformItemSizes(True); listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); listing.setSpacing(px(6))
    return listing


_THEME_CACHE: dict = {"sig": None, "builtin": [], "user": []}


def theme_lists(window):
    """Built-in and user sensor themes, re-read from disk only when a theme.json was added, removed or changed.
    (Parsing ~100 theme files took 40-85 ms on every page show; a directory stat pass takes a few ms.)"""
    store = window._sensor_theme_store(); stamps = []
    for directory in (store.builtin_directory, store.user_directory):
        try: stamps.extend((str(path), path.stat().st_mtime_ns) for path in directory.glob("*/theme.json"))
        except OSError: pass
    sig = (id(store), str(store.builtin_directory), str(store.user_directory), tuple(sorted(stamps)))
    if sig != _THEME_CACHE["sig"]: _THEME_CACHE.update(sig=sig, builtin=store.list_builtin(), user=store.list_user())
    return _THEME_CACHE["builtin"], _THEME_CACHE["user"]


def theme_by_id(window, theme_id):
    builtin, user = theme_lists(window)
    for stored in user + builtin:
        if stored.theme.id == theme_id: return stored
    return window._sensor_theme_store().get(theme_id)


_THUMBS: "OrderedDict[tuple, QPixmap]" = OrderedDict()


def media_thumbnail(path: Path, width: int, height: int) -> QPixmap:
    """Cover-cropped thumbnail of a photo, GIF (first frame) or video (first frame); cached by file identity."""
    try: stat = path.stat()
    except OSError: return QPixmap()
    key = (str(path), stat.st_mtime_ns, stat.st_size, width, height)
    cached = _THUMBS.get(key)
    if cached is not None: _THUMBS.move_to_end(key); return cached
    from ..theme_media import poster_frame
    image = poster_frame(path); pixmap = QPixmap()
    if image is not None:
        image.thumbnail((width * 2, height * 2)); data = image.convert("RGB").tobytes("raw", "RGB")
        pixmap = QPixmap.fromImage(QImage(data, image.width, image.height, image.width * 3, QImage.Format_RGB888).copy()).scaled(width, height, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        pixmap = pixmap.copy((pixmap.width() - width) // 2, (pixmap.height() - height) // 2, width, height); image.close()
    _THUMBS[key] = pixmap
    while len(_THUMBS) > 160: _THUMBS.popitem(last=False)
    return pixmap


# ===================================================================================================================
def _tile_reading(binding, value, unit):
    """Number for a sensor tile, or None. A reading in another unit than the tile shows is never printed as if it
    were that unit (Afterburner reports RAM in MB, which used to appear as "23073%"); RAM % then comes from Windows."""
    if value is None or not value.available: return None
    try: number = float(value.value)
    except (TypeError, ValueError): return None
    got = (value.unit or "").strip().replace(" ", "").casefold(); want = unit.strip().casefold()
    if want == "%" and got and got != "%":
        if binding == "memory.usage":
            try:
                import psutil
                return float(psutil.virtual_memory().percent)
            except Exception: return None
        return None
    return number


class HomePage(CelestialPage):
    TITLE = ("ONI", "Dashboard"); SUBTITLE = "Your displays, live sensors and recent work at a glance."; FULL_BANNER = True; REFRESH_MS = 1000
    SENSORS = (("CPU Temp", "cpu.temperature", "thermo", "°C", 100), ("GPU Temp", "gpu.temperature", "thermo", "°C", 100), ("CPU Load", "cpu.usage", "performance", "%", 100),
               ("GPU Load", "gpu.usage", "monitor", "%", 100), ("RAM", "memory.usage", "layers", "%", 100), ("FPS", "game.fps", "graph", "", 240))

    def __init__(self, window, controller):
        super().__init__(window, controller); self.selected = ""; self._preview_dirty = True; self._display_signature = None; self._recent_signature = None
        # Cinematic Home: the Celestial artwork is a parallax layer behind the page and the panels are frosted glass
        # passing over it (cinematic.py). The title area scrolls with the page instead of living in the shell banner.
        from .cinematic import CinematicScene, glass_card
        self.scene = CinematicScene(self); _card = lambda title, icon, *actions: glass_card(self.scene, title, icon, *actions)
        self.hero = self.scene.hero(); hero_row = self.hero.layout(); hero_row.addWidget(self._build_banner_card(), 0, Qt.AlignBottom); hero_row.addStretch(1); hero_row.addWidget(self._banner_right(), 0, Qt.AlignBottom)
        self.body.addWidget(self.hero)
        self.grid = QGridLayout(); self.grid.setSpacing(px(14)); self.body.addLayout(self.grid); self.body.addStretch(1)
        # current output
        self.output, out = _card("Current LCD Output", "monitor-screen")
        self.display_chips = QHBoxLayout(); self.display_chips.setSpacing(px(8)); out.addLayout(self.display_chips)
        current = lambda: window.card_by_id.get(self.selected) if self.selected else None
        self.preview = MediaStage(current); self.preview.setMinimumHeight(px(170)); self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding); out.addWidget(self.preview, 1)
        self.framing = FramingBar(current); out.addWidget(self.framing)
        foot = QHBoxLayout(); foot.setSpacing(px(8)); self.preview_status = label("", 12, 400, MUTED); self.preview_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred); foot.addWidget(self.preview_status, 1)
        self.play_toggle = button("Pause", "pause", slot=self._toggle_play); foot.addWidget(self.play_toggle)
        foot.addWidget(button("Choose Photo or Video", "folder", kind="celPrimary", slot=self._choose_media)); out.addLayout(foot)
        # live sensors
        self.sensors, sens = _card("Live Sensors", "pulse", _link("Hardware Monitor", lambda: controller.navigate("monitor")))
        self.sensor_grid = QGridLayout(); self.sensor_grid.setSpacing(px(10)); self.tiles = {}
        for title, binding, icon, unit, scale in self.SENSORS:
            self.tiles[binding] = (MetricTile(title, icon), unit, scale)
        sens.addLayout(self.sensor_grid)
        # displays
        self.displays, disp = _card("Connected Displays", "monitor", _link("Scan", window.scan_for_displays))
        self.display_box = QVBoxLayout(); self.display_box.setSpacing(px(8)); disp.addLayout(self.display_box); disp.addStretch(1)
        # recent themes / media
        self.themes, th = _card("Recent Sensor Themes", "themes", _link("View all", lambda: controller.navigate("themes")))
        self.theme_list = _grid_list(); self.theme_list.setIconSize(QSize(px(200), px(66))); self.theme_list.setGridSize(QSize(px(220), px(110))); self.theme_list.setMinimumHeight(px(130))
        self.theme_list.itemActivated.connect(self._open_theme); self.theme_list.itemDoubleClicked.connect(self._open_theme); th.addWidget(self.theme_list)
        self.media, me = _card("Recent Media", "media", _link("View all", lambda: controller.navigate("media")))
        self.media_list = _grid_list(); self.media_list.setIconSize(QSize(px(160), px(90))); self.media_list.setGridSize(QSize(px(180), px(130))); self.media_list.setMinimumHeight(px(150))
        self.media_list.itemClicked.connect(self._show_recent); self.media_list.itemActivated.connect(self._show_recent); self.media_stack = QStackedWidget()
        self.media_list.setToolTip("Click a picture to show it on the selected display")
        self.media_stack.addWidget(_empty("No recent media", "Pick a photo, video or GIF — it goes straight to the selected display.", button("Choose Photo or Video", "plus", kind="celPrimary", slot=self._choose_media)))
        self.media_stack.addWidget(self.media_list); me.addWidget(self.media_stack)
        for card in getattr(window, "cards", ()): card.previewUpdated.connect(self._preview_updated)
        self.preview_timer = QTimer(self); self.preview_timer.setInterval(50); self.preview_timer.timeout.connect(self._refresh_preview)

    def _current_card(self):
        return self.window.card_by_id.get(self.selected) if self.selected else None

    def _remember(self, path):
        w = self.window; value = str(path)
        if value in w.settings.media_library: w.settings.media_library.remove(value)
        w.settings.media_library.insert(0, value); w.store.save(w.settings); self._recent_signature = None

    def _choose_media(self):
        """File dialog for the selected display; the pick is shown immediately and added to the library."""
        card = self._current_card()
        if card is None: self.controller.navigate("media"); return
        from PySide6.QtWidgets import QFileDialog
        from ..media_types import media_filter
        start = card.media_directory_provider() if card.media_directory_provider else ""
        picked, _ = QFileDialog.getOpenFileName(self, "Choose a photo, video or GIF", start, media_filter(None))
        if picked and card.show_media(Path(picked)):
            if card.media_directory_selected: card.media_directory_selected(Path(picked).parent)
            self._remember(picked); self._preview_dirty = True; self.refresh()

    def _show_recent(self, item):
        card = self._current_card(); path = item.data(Qt.UserRole) or item.toolTip()
        if card is None or not path: self.controller.navigate("media"); return
        if card.show_media(Path(path)): self._preview_dirty = True; self.preview_status.setText(f"Showing {Path(path).name}")

    def _toggle_play(self):
        card = self._current_card()
        if card is None or not card.path: self._choose_media(); return
        if card.playing: card.pause()
        else: card.start_media_output()
        self._sync_play()

    def _sync_play(self):
        card = self._current_card(); playing = bool(card is not None and card.playing)
        self.play_toggle.setText("Pause" if playing else "Play"); self.play_toggle.setIcon(celestial_icon("pause" if playing else "play", px(18), "#ffffff")); self.play_toggle.setEnabled(card is not None and bool(card.path))

    def banner_spec(self) -> dict:
        return {"hidden": True}   # the hero inside the page replaces the shell banner

    def actions(self):
        studio = lambda: self.controller.navigate("studio")
        return [button("New Project", "plus", kind="celPrimary", slot=lambda: (studio(), self.window.sensor_theme_editor.new_theme())),
                button("From Media", "image", slot=lambda: (studio(), self.window.sensor_theme_editor.new_project_from_media())),
                button("Media Library", "media", slot=lambda: self.controller.navigate("media")),
                button("Display Controls", "sliders", slot=lambda: self.controller.navigate("displays"))]

    def relayout(self, mode):
        tiles = [tile for tile, _unit, _scale in self.tiles.values()]; columns = 3 if mode == "wide" else 2
        while self.sensor_grid.count(): self.sensor_grid.takeAt(0)
        for index, tile in enumerate(tiles): self.sensor_grid.addWidget(tile, index // columns, index % columns)
        if mode == "wide":
            self.place(self.grid, [(self.output, 0, 0, 1, 2), (self.sensors, 0, 2, 1, 1), (self.displays, 1, 0, 1, 1), (self.themes, 1, 1, 1, 1), (self.media, 1, 2, 1, 1)], 3)
        elif mode == "normal":
            self.place(self.grid, [(self.output, 0, 0, 1, 1), (self.sensors, 0, 1, 1, 1), (self.displays, 1, 0, 1, 1), (self.themes, 1, 1, 1, 1), (self.media, 2, 0, 1, 2)], 2)
        else:
            self.place(self.grid, [(w, i, 0, 1, 1) for i, w in enumerate((self.output, self.sensors, self.displays, self.themes, self.media))], 1)
        self._preview_dirty = True

    def showEvent(self, event):
        super().showEvent(event); self.preview_timer.start()

    def hideEvent(self, event):
        self.preview_timer.stop(); super().hideEvent(event)

    def _preview_updated(self, *_args): self._preview_dirty = True

    def refresh(self):
        w = self.window; cards = list(getattr(w, "cards", ())); self.selected = self.controller.selected_display()
        signature = tuple((c.device_id, c.connection.text(), c.output_ownership.lease().mode.value, bool(c.hardware_sender.enabled)) for c in cards) + (self.selected,)
        if signature != self._display_signature: self._display_signature = signature; self._rebuild_displays(cards)
        self._refresh_sensors(); self._refresh_recent(); self._sync_play(); self.framing.sync(); self._preview_dirty = True
        if self.controller.shell is not None: self.controller.shell.rail.set_connection(len(cards))

    def _rebuild_displays(self, cards):
        for layout in (self.display_chips, self.display_box):
            while layout.count():
                item = layout.takeAt(0)
                if item.widget() is not None: item.widget().deleteLater()
        if not cards:
            self.display_box.addWidget(_empty("No LCD connected", "Connect a supported Thermalright LCD, then scan again.", button("Scan for Displays", "monitor", slot=self.window.scan_for_displays))); return
        for card in cards:
            definition = self.window._definition_for_card(card); chip = QPushButton(definition.model); chip.setObjectName("celChip"); chip.setCheckable(True); chip.setChecked(card.device_id == self.selected)
            chip.clicked.connect(lambda _=False, d=card.device_id: self._select(d)); self.display_chips.addWidget(chip)
            tile = QFrame(); tile.setObjectName("celTileActive" if card.device_id == self.selected else "celTile"); row = QHBoxLayout(tile); row.setContentsMargins(px(12), px(10), px(12), px(10)); row.setSpacing(px(12))
            row.addWidget(IconTile("monitor-screen", px(36))); texts = QVBoxLayout(); texts.setSpacing(px(2))
            sending = bool(card.hardware_sender.enabled); mode = card.output_ownership.lease().mode.value.replace("_", " ").title()
            texts.addWidget(label(definition.model, 14, 600)); texts.addWidget(label(f"{definition.encoded_size[0]} × {definition.encoded_size[1]} · {mode}", 12, 400, MUTED))
            texts.addWidget(label(f"<span style='color:{GOOD if sending else WARN}'>●</span> {card.connection.text()}", 12, 400, MUTED, rich=True)); row.addLayout(texts, 1)
            manage = button("Manage", kind="celButton", slot=lambda d=card.device_id: (self._select(d), self.controller.navigate("displays"))); row.addWidget(manage)
            self.display_box.addWidget(tile)
        self.display_chips.addStretch(1)

    def _select(self, device_id):
        self.controller.select_display(device_id); self.selected = device_id; self._display_signature = None; self.refresh()

    def _refresh_preview(self):
        if not self._preview_dirty or not self.isVisible(): return
        self._preview_dirty = False; card = self.window.card_by_id.get(self.selected) if self.selected else None
        if card is None: self.preview.setPixmap(QPixmap()); self.preview.setText("No display selected"); self.preview_status.setText(""); return
        source = getattr(card, "_preview_source_image", None)
        if source is None or source.isNull():
            pixmap = card.preview.pixmap(); source = pixmap if pixmap is not None and not pixmap.isNull() else None
        mode = card.output_ownership.lease().mode.value.replace("_", " ").title(); self.preview_status.setText(f"{mode} · {card.actual_fps():.1f} FPS preview · {card.connection.text()}")
        if source is None: self.preview.setPixmap(QPixmap()); self.preview.setText("Nothing on this display yet — choose a photo or video below"); return
        area = self.preview.contentsRect().size() - QSize(px(16), px(16)); aspect = card.size_target[0] / max(1, card.size_target[1])
        width = max(1, min(area.width(), round(area.height() * aspect))); height = max(1, round(width / aspect))
        scaled = source.scaled(QSize(width, height), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setPixmap(scaled if isinstance(scaled, QPixmap) else QPixmap.fromImage(scaled))

    def _refresh_sensors(self):
        try: values = self.window.monitor_service.poll().values
        except Exception: values = ()
        from ..sensor_theme import SensorBindingResolver
        resolved = SensorBindingResolver().resolve_many(tuple(self.tiles), values)
        for binding, (tile, unit, top) in self.tiles.items():
            number = _tile_reading(binding, resolved.get(binding), unit)
            if number is None: tile.set("—"); continue
            tile.set(f"{number:.0f}{unit}", "", max(0.0, min(100.0, number / top * 100)))

    def _refresh_recent(self):
        w = self.window; media = [Path(v) for v in w.settings.media_library if Path(v).is_file()][:8]
        try: builtin, user = theme_lists(w); recent_ids = list(getattr(w.settings, "recent_sensor_themes", []))
        except Exception: builtin = user = None; recent_ids = []
        themes = []
        if builtin is not None:
            for theme_id in recent_ids:
                try: themes.append(theme_by_id(w, theme_id))
                except Exception: pass
            if len(themes) < 6: themes += [s for s in user + builtin if s.theme.id not in recent_ids][: 6 - len(themes)]
        signature = (tuple(str(p) for p in media), tuple(s.theme.id for s in themes))
        if signature == self._recent_signature: return
        self._recent_signature = signature; self.media_list.clear(); self.theme_list.clear()
        for path in media:
            item = QListWidgetItem(QIcon(media_thumbnail(path, px(160), px(90))), path.name); item.setToolTip(str(path)); item.setData(Qt.UserRole, str(path)); self.media_list.addItem(item)
        self.media_stack.setCurrentIndex(1 if media else 0)
        browser = w.sensor_theme_workspace.browser
        for stored in themes:
            item = QListWidgetItem(browser._icon(stored), stored.theme.name); item.setData(Qt.UserRole, stored.theme.id); self.theme_list.addItem(item)

    def _open_theme(self, item):
        theme_id = item.data(Qt.UserRole)
        if theme_id and self.window.sensor_theme_editor.load_theme(theme_id): self.controller.navigate("studio")

    def _banner_right(self):
        if getattr(self, "_right", None) is None:
            frame = panel("celPanel"); grid = QVBoxLayout(frame); grid.setContentsMargins(px(18), px(12), px(18), px(14)); grid.setSpacing(px(8))
            head = QHBoxLayout(); head.setSpacing(px(8)); icon = QLabel(); icon.setPixmap(celestial_icon("monitor-screen", px(18), "#e9e2ff").pixmap(px(18), px(18))); head.addWidget(icon)
            head.addWidget(label("Quick Start", 14, 600)); head.addStretch(1); grid.addLayout(head)
            row = QHBoxLayout(); row.setSpacing(px(12))
            row.addWidget(button("Themes", "themes", kind="celDeep", slot=lambda: self.controller.navigate("themes")))
            row.addWidget(button("Open Display Studio", "studio", kind="celPrimary", slot=lambda: self.controller.navigate("studio"))); grid.addLayout(row)
            self._right = frame
        return self._right


# ===================================================================================================================
class MediaPage(CelestialPage):
    TITLE = ("Media", "Library"); SUBTITLE = "Photos, videos and GIFs for every connected display."

    def __init__(self, window, controller):
        super().__init__(window, controller); self._signature = None
        tools = QHBoxLayout(); tools.setSpacing(px(10)); self.search = QLineEdit(); self.search.setPlaceholderText("Search media…"); self.search.setClearButtonEnabled(True); tools.addWidget(self.search, 1)
        self.filters = {}
        for name in ("All", "Images", "Video", "GIF"):
            chip = QPushButton(name); chip.setObjectName("celChip"); chip.setCheckable(True); chip.setChecked(name == "All"); chip.clicked.connect(lambda _=False, n=name: self._filter(n)); tools.addWidget(chip); self.filters[name] = chip
        self.target = QComboBox(); self.target.setMinimumWidth(px(220)); tools.addWidget(label("Target", 13, 600, MUTED)); tools.addWidget(self.target); self.body.addLayout(tools)
        self.grid = QGridLayout(); self.grid.setSpacing(px(14)); self.body.addLayout(self.grid, 1)
        self.library, lib = _card("All Media", "media"); self.listing = _grid_list(); self.listing.setIconSize(QSize(px(220), px(124))); self.listing.setGridSize(QSize(px(244), px(170))); self.listing.setMinimumHeight(px(360))
        self.stack = QStackedWidget(); self.stack.addWidget(_empty("No media yet", "Add photos, videos or GIFs to use them on your LCD.", button("Add Media", "plus", kind="celPrimary", slot=self.add_media)))
        self.stack.addWidget(self.listing); lib.addWidget(self.stack, 1); self.listing.currentItemChanged.connect(lambda *_: self._details()); self.listing.itemClicked.connect(lambda _i: self.use_selected())
        self.listing.setToolTip("Click a picture to show it on the target display")
        self.detail, det = _card("Selected", "image"); self.detail_image = QLabel(); self.detail_image.setAlignment(Qt.AlignCenter); self.detail_image.setMinimumHeight(px(170))
        self.detail_image.setStyleSheet(f"background: {tint('#07040f')}; border: 1px solid {BORDER}; border-radius: {px(10)}px;"); det.addWidget(self.detail_image)
        self.detail_name = label("Nothing selected", 15, 600, wrap=True); self.detail_info = label("", 12, 400, MUTED, wrap=True); det.addWidget(self.detail_name); det.addWidget(self.detail_info)
        self.use_button = button("Show on Display", "check", kind="celPrimary", slot=self.use_selected); self.studio_button = button("New Project from Media", "studio", slot=self.project_from_selected)
        self.remove_button = button("Remove from Library", kind="celDanger", slot=self.remove_selected)
        for widget in (self.use_button, self.studio_button, self.remove_button): det.addWidget(widget)
        det.addStretch(1); self.search.textChanged.connect(lambda *_: self.refresh(force=True))

    def actions(self):
        return [button("Add Media", "plus", kind="celPrimary", slot=self.add_media), button("Display Controls", "sliders", slot=lambda: self.controller.navigate("displays"))]

    def relayout(self, mode):
        if mode == "narrow": self.place(self.grid, [(self.library, 0, 0, 1, 1), (self.detail, 1, 0, 1, 1)], 1)
        else:
            self.place(self.grid, [(self.library, 0, 0, 1, 1), (self.detail, 0, 1, 1, 1)], 1); self.grid.setColumnStretch(0, 3 if mode == "wide" else 2); self.grid.setColumnStretch(1, 1)
            self.detail.setMaximumWidth(px(460))

    def _filter(self, name):
        for key, chip in self.filters.items(): chip.setChecked(key == name)
        self.refresh(force=True)

    def _kind(self):
        return next((key for key, chip in self.filters.items() if chip.isChecked()), "All")

    def refresh(self, force: bool = False):
        from ..media_types import MediaKind, detect_media_kind
        w = self.window; current_target = self.target.currentData() or self.controller.selected_display(); self.target.blockSignals(True); self.target.clear()
        for card in w.cards: self.target.addItem(w._definition_for_card(card).model, card.device_id)
        self.target.setCurrentIndex(max(0, self.target.findData(current_target))); self.target.blockSignals(False)
        if not getattr(self, '_target_hooked', False): self._target_hooked = True; self.target.activated.connect(lambda _i: self.controller.select_display(self.target.currentData()))
        signature = (tuple(w.settings.media_library), self.search.text(), self._kind())
        if signature == self._signature and not force: return
        self._signature = signature; selected = self.listing.currentItem().data(Qt.UserRole) if self.listing.currentItem() else None
        self.listing.clear(); needle = self.search.text().casefold(); wanted = {"Images": MediaKind.PHOTO, "Video": MediaKind.VIDEO, "GIF": MediaKind.GIF}.get(self._kind())
        for raw in w.settings.media_library:
            path = Path(raw); kind = detect_media_kind(path) if path.is_file() else None
            if kind is None or (needle and needle not in path.name.casefold()) or (wanted is not None and kind is not wanted): continue
            item = QListWidgetItem(QIcon(media_thumbnail(path, px(220), px(124))), f"{path.name}\n{kind.value}"); item.setData(Qt.UserRole, str(path)); item.setToolTip(str(path)); self.listing.addItem(item)
            if str(path) == selected: self.listing.setCurrentItem(item)
        if self.listing.count() and self.listing.currentRow() < 0: self.listing.setCurrentRow(0)
        self.stack.setCurrentIndex(1 if self.listing.count() else 0); self._details()

    def _selected_path(self):
        item = self.listing.currentItem(); return Path(item.data(Qt.UserRole)) if item is not None else None

    def _details(self):
        path = self._selected_path(); enabled = path is not None
        for widget in (self.use_button, self.studio_button, self.remove_button): widget.setEnabled(enabled)
        if path is None: self.detail_name.setText("Nothing selected"); self.detail_info.setText(""); self.detail_image.setPixmap(QPixmap()); return
        self.detail_name.setText(path.name)
        try: size = path.stat().st_size / 1048576
        except OSError: size = 0
        self.detail_info.setText(f"{path.parent}\n{size:.1f} MB"); self.detail_image.setPixmap(media_thumbnail(path, px(400), px(170)))

    def add_media(self):
        """Add files to the library; the first new one goes straight to the target display."""
        before = set(self.window.settings.media_library); self.window.media_page.add_media(); self._signature = None; self.refresh()
        added = [value for value in self.window.settings.media_library if value not in before]
        if not added: return
        for row in range(self.listing.count()):
            if self.listing.item(row).data(Qt.UserRole) == added[0]: self.listing.setCurrentRow(row); self.use_selected(); break

    def use_selected(self) -> bool:
        path = self._selected_path(); card = self.window.card_by_id.get(self.target.currentData())
        shown = bool(path and card and card.show_media(path))
        if shown: self.detail_info.setText(f"Showing on {self.target.currentText()}\n{path.parent}")
        return shown

    def project_from_selected(self):
        path = self._selected_path()
        if path is None: return
        preset = self.target.currentData() or None
        self.controller.navigate("studio"); self.window.sensor_theme_editor.new_project_from_media(path, preset)

    def remove_selected(self):
        path = self._selected_path()
        if path is not None and str(path) in self.window.settings.media_library:
            self.window.settings.media_library.remove(str(path)); self.window.store.save(self.window.settings); self.refresh(force=True)


# ===================================================================================================================
class ThemesPage(CelestialPage):
    TITLE = ("Sensor", "Themes"); SUBTITLE = "Browse, apply, import and export live sensor dashboards."

    def __init__(self, window, controller):
        super().__init__(window, controller); self._signature = None; self._pending: list = []
        tools = QHBoxLayout(); tools.setSpacing(px(10)); self.search = QLineEdit(); self.search.setPlaceholderText("Search themes…"); self.search.setClearButtonEnabled(True); tools.addWidget(self.search, 1)
        self.origins = {}
        for name in ("All", "Built-in", "Custom", "Favorites"):
            chip = QPushButton(name); chip.setObjectName("celChip"); chip.setCheckable(True); chip.setChecked(name == "All"); chip.clicked.connect(lambda _=False, n=name: self._origin(n)); tools.addWidget(chip); self.origins[name] = chip
        self.target = QComboBox(); self.target.setMinimumWidth(px(220)); tools.addWidget(label("Display", 13, 600, MUTED)); tools.addWidget(self.target); self.body.addLayout(tools)
        self.grid = QGridLayout(); self.grid.setSpacing(px(14)); self.body.addLayout(self.grid, 1)
        self.gallery, gal = _card("Gallery", "themes"); self.listing = _grid_list(); self.listing.setIconSize(QSize(px(260), px(86))); self.listing.setGridSize(QSize(px(284), px(140))); self.listing.setMinimumHeight(px(380))
        gal.addWidget(self.listing, 1); self.listing.currentItemChanged.connect(lambda *_: self._details()); self.listing.itemDoubleClicked.connect(lambda _i: self.edit())
        self.detail, det = _card("Selected Theme", "studio"); self.detail_image = QLabel(); self.detail_image.setAlignment(Qt.AlignCenter); self.detail_image.setMinimumHeight(px(150))
        self.detail_image.setStyleSheet(f"background: {tint('#07040f')}; border: 1px solid {BORDER}; border-radius: {px(10)}px;"); det.addWidget(self.detail_image)
        self.detail_name = label("", 16, 600, wrap=True); self.detail_info = label("", 12, 400, MUTED, wrap=True); det.addWidget(self.detail_name); det.addWidget(self.detail_info)
        self.edit_button = button("Edit in Display Studio", "studio", kind="celPrimary", slot=self.edit)
        self.apply_button = button("Apply to Display", "check", kind="celDeep", slot=lambda: self._browser("apply"), tip="Sends the theme to the selected LCD")
        self.overlay_button = button("Apply over Media", "layers", slot=lambda: self._browser("apply_overlay"), tip="Live sensor layer over the display's current media")
        row = QHBoxLayout(); row.setSpacing(px(8))
        for name, method in (("Favorite", "toggle_favorite"), ("Duplicate", "duplicate"), ("Export", "export"), ("Delete", "delete")):
            row.addWidget(button(name, kind="celDanger" if method == "delete" else "celButton", slot=lambda m=method: self._browser(m)))
        for widget in (self.edit_button, self.apply_button, self.overlay_button): det.addWidget(widget)
        det.addLayout(row); det.addStretch(1)
        self.search.textChanged.connect(lambda *_: self.refresh(force=True)); self.target.currentIndexChanged.connect(lambda *_: self.refresh(force=True))
        self.thumb_timer = QTimer(self); self.thumb_timer.setInterval(0); self.thumb_timer.timeout.connect(self._render_next)

    def actions(self):
        return [button("New Theme", "plus", kind="celPrimary", slot=lambda: (self.controller.navigate("studio"), self.window.sensor_theme_editor.new_theme())),
                button("Import", "folder", slot=lambda: (self.window.sensor_theme_workspace.browser.import_theme(), self.refresh(force=True)))]

    def relayout(self, mode):
        if mode == "narrow": self.place(self.grid, [(self.gallery, 0, 0, 1, 1), (self.detail, 1, 0, 1, 1)], 1)
        else:
            self.place(self.grid, [(self.gallery, 0, 0, 1, 1), (self.detail, 0, 1, 1, 1)], 1); self.grid.setColumnStretch(0, 3 if mode == "wide" else 2); self.grid.setColumnStretch(1, 1); self.detail.setMaximumWidth(px(480))

    def _origin(self, name):
        for key, chip in self.origins.items(): chip.setChecked(key == name)
        self.refresh(force=True)

    def refresh(self, force: bool = False):
        w = self.window; current_target = self.target.currentData() or getattr(w.home_page, "selected_device_id", None); self.target.blockSignals(True); self.target.clear()
        for card in w.cards: self.target.addItem(w._definition_for_card(card).model, card.device_id)
        self.target.setCurrentIndex(max(0, self.target.findData(current_target))); self.target.blockSignals(False)
        if not getattr(self, '_target_hooked', False): self._target_hooked = True; self.target.activated.connect(lambda _i: self.controller.select_display(self.target.currentData()))
        builtin, user = theme_lists(w); themes = builtin + user; origin = next((k for k, c in self.origins.items() if c.isChecked()), "All")
        signature = (tuple((s.theme.id, s.theme.name) for s in themes), self.search.text(), origin, self.target.currentData())
        if signature == self._signature and not force: return
        self._signature = signature; selected = self.listing.currentItem().data(Qt.UserRole) if self.listing.currentItem() else w.settings.sensor_theme_ids.get(self.target.currentData() or "", "")
        self.listing.clear(); needle = self.search.text().casefold(); favorites = set(getattr(w.settings, "sensor_theme_favorites", [])); target = self.target.currentData(); self._pending = []
        for stored in themes:
            if target and stored.theme.canvas.preset != target: continue
            if needle and needle not in f"{stored.theme.name} {stored.theme.description}".casefold(): continue
            if origin == "Built-in" and not stored.built_in or origin == "Custom" and stored.built_in or origin == "Favorites" and stored.theme.id not in favorites: continue
            item = QListWidgetItem(self._placeholder(), stored.theme.name); item.setData(Qt.UserRole, stored.theme.id); self.listing.addItem(item); self._pending.append((item, stored))
            if stored.theme.id == selected: self.listing.setCurrentItem(item)
        if self.listing.count() and self.listing.currentRow() < 0: self.listing.setCurrentRow(0)
        self.thumb_timer.start(); self._details()

    def _placeholder(self) -> QIcon:
        """Icon-sized blank so uniform item sizes are measured with the icon, not text-only (thumbnails arrive later)."""
        if getattr(self, "_blank", None) is None:
            blank = QPixmap(self.listing.iconSize()); blank.fill(QColor(tint("#0b0718"))); self._blank = QIcon(blank)
        return self._blank

    def _render_next(self):
        """Thumbnails are rendered a few per event-loop turn (cached by the browser), so the page never freezes."""
        browser = self.window.sensor_theme_workspace.browser
        for _ in range(3):
            if not self._pending: self.thumb_timer.stop(); return
            item, stored = self._pending.pop(0)
            try: item.setIcon(browser._icon(stored))
            except RuntimeError: pass

    def _selected(self):
        item = self.listing.currentItem()
        if item is None: return None
        try: return theme_by_id(self.window, item.data(Qt.UserRole))
        except Exception: return None

    def _details(self):
        stored = self._selected()
        for widget in (self.edit_button, self.apply_button, self.overlay_button): widget.setEnabled(stored is not None and bool(self.target.currentData()) or widget is self.edit_button and stored is not None)
        if stored is None: self.detail_name.setText("No theme selected"); self.detail_info.setText(""); self.detail_image.setPixmap(QPixmap()); return
        canvas = stored.theme.canvas; active = stored.theme.id in self.window.settings.sensor_theme_ids.values()
        self.detail_name.setText(stored.theme.name + ("  ·  Active" if active else ""))
        self.detail_info.setText(f"{canvas.width} × {canvas.height} · {'Built-in' if stored.built_in else 'Custom'} · {len(stored.theme.elements)} layers\n{stored.theme.description}")
        icon = self.window.sensor_theme_workspace.browser._icon(stored); self.detail_image.setPixmap(icon.pixmap(QSize(px(420), px(140))))

    def edit(self):
        stored = self._selected()
        if stored is not None and self.window.sensor_theme_editor.load_theme(stored.theme.id): self.controller.navigate("studio")

    def _browser(self, method: str):
        """Run one of the existing gallery actions (with its dialogs and safety checks) on the selected theme."""
        stored = self._selected()
        if stored is None: return
        browser = self.window.sensor_theme_workspace.browser; index = browser.target.findData(self.target.currentData())
        if index >= 0: browser.target.setCurrentIndex(index)
        browser.search.setText(""); browser.origin.setCurrentIndex(0); browser.category.setCurrentIndex(0); browser.refresh()
        for row in range(browser.list.count()):
            if browser.list.item(row).data(Qt.UserRole) == stored.theme.id: browser.list.setCurrentRow(row); break
        else: return
        getattr(browser, method)(); self.refresh(force=True)


# ===================================================================================================================
class ProfilesPage(CelestialPage):
    TITLE = ("Display", "Profiles"); SUBTITLE = "Saved media, output mode and brightness for each display."

    def __init__(self, window, controller):
        super().__init__(window, controller); self._signature = None
        self.flow = QGridLayout(); self.flow.setSpacing(px(14)); self.body.addLayout(self.flow); self.body.addStretch(1); self.cards = []

    def actions(self):
        return [button("Manage / Import / Export", "profiles", kind="celPrimary", slot=lambda: (self.window.open_profile_manager(), self.refresh(force=True)))]

    def relayout(self, mode): self._signature = None; self.refresh()

    def refresh(self, force: bool = False):
        settings = self.window.settings; signature = (tuple(sorted((n, tuple(sorted(d))) for n, d in settings.profiles.items())), settings.active_profile, self._mode)
        if signature == self._signature and not force: return
        self._signature = signature
        while self.flow.count():
            item = self.flow.takeAt(0)
            if item.widget() is not None: item.widget().deleteLater()
        columns = {"wide": 3, "normal": 2}.get(self._mode, 1); names = sorted(settings.profiles)
        if not names: self.flow.addWidget(_empty("No saved profiles", "Save a display profile from Display Controls to see it here."), 0, 0); return
        for index, name in enumerate(names):
            active = name == settings.active_profile; frame = QFrame(); frame.setObjectName("celTileActive" if active else "celTile"); layout = QVBoxLayout(frame); layout.setContentsMargins(px(16), px(14), px(16), px(14)); layout.setSpacing(px(6))
            head = QHBoxLayout(); head.addWidget(IconTile("profiles", px(34))); head.addWidget(label(name, 16, 600)); head.addStretch(1)
            if active: head.addWidget(label("ACTIVE", 11, 700, ACCENT_HI))
            layout.addLayout(head)
            for device_id, profile in settings.profiles[name].items():
                layout.addWidget(label(f"{device_id} · {profile.output_mode.replace('_', ' ').title()} · {profile.brightness}% brightness", 12, 400, MUTED, wrap=True))
            row = QHBoxLayout(); row.addStretch(1); row.addWidget(button("Apply", "check", kind="celPrimary" if not active else "celButton", slot=lambda n=name: self.apply(n))); layout.addLayout(row)
            self.flow.addWidget(frame, index // columns, index % columns)
        for column in range(columns): self.flow.setColumnStretch(column, 1)

    def apply(self, name: str):
        w = self.window; w.settings.active_profile = name
        for device_id, card in w.card_by_id.items():
            profile = w.settings.profiles.get(name, {}).get(device_id)
            if profile: card.apply_profile(profile)
        w.store.save(w.settings); self.refresh(force=True)


# ===================================================================================================================
class MonitorPage(CelestialPage):
    TITLE = ("Hardware", "Monitor"); SUBTITLE = "Every live sensor, grouped by device, with short history."; REFRESH_MS = 1000
    KEY = (("CPU Temp", "cpu.temperature", "thermo", "°C", 100), ("CPU Load", "cpu.usage", "performance", "%", 100), ("CPU Clock", "cpu.clock", "pulse", " MHz", 6000),
           ("GPU Temp", "gpu.temperature", "thermo", "°C", 100), ("GPU Load", "gpu.usage", "monitor", "%", 100), ("GPU Clock", "gpu.clock", "pulse", " MHz", 3500),
           ("RAM", "memory.usage", "layers", "%", 100), ("VRAM", "gpu.memory_usage", "layers", "%", 100), ("FPS", "game.fps", "graph", "", 240))

    def __init__(self, window, controller):
        super().__init__(window, controller)
        self.tiles = {binding: (MetricTile(title, icon), unit, top) for title, binding, icon, unit, top in self.KEY}
        self.key_grid = QGridLayout(); self.key_grid.setSpacing(px(12)); self.body.addLayout(self.key_grid)
        self.layouts = _monitor_layouts_card(self); self.body.addWidget(self.layouts)
        self.all, lay = _card("All Sensors", "monitor")
        self.groups = QGridLayout(); self.groups.setSpacing(px(12)); lay.addLayout(self.groups); self.body.addWidget(self.all); self.body.addStretch(1)
        self._group_labels: dict[str, QLabel] = {}; self._group_signature = None

    def actions(self):
        return [button("HWiNFO Sensors", "thermo", slot=self.window.open_hwinfo_sensors), button("Open Designer", "layouts", kind="celPrimary", slot=self.window.open_monitor_designer)]

    def showEvent(self, event):
        # The classic layout list + preview render costs ~0.2 s: show the page first, refresh it after the switch has
        # painted, and at most every few seconds when the user flips back and forth between pages.
        super().showEvent(event); QTimer.singleShot(0, self, self.sync_layouts)
        now = time.monotonic()
        if now - getattr(self, "_classic_refreshed", 0.0) > 5.0:
            self._classic_refreshed = now; QTimer.singleShot(30, self, lambda: (self.window.hardware_monitor_page.refresh(), self.sync_layouts()))

    def relayout(self, mode):
        columns = {"wide": 9, "normal": 5}.get(mode, 3)
        while self.key_grid.count(): self.key_grid.takeAt(0)
        for index, (tile, _u, _t) in enumerate(self.tiles.values()): self.key_grid.addWidget(tile, index // columns, index % columns)
        for column in range(9): self.key_grid.setColumnStretch(column, 1 if column < columns else 0)
        self._group_signature = None
        if self.isVisible(): QTimer.singleShot(0, self, self.refresh)

    def refresh(self):
        try: values = tuple(self.window.monitor_service.poll().values)
        except Exception: values = ()
        from ..sensor_theme import SensorBindingResolver
        resolved = SensorBindingResolver().resolve_many(tuple(self.tiles), values)
        for binding, (tile, unit, top) in self.tiles.items():
            number = _tile_reading(binding, resolved.get(binding), unit)
            if number is None: tile.set("—"); continue
            tile.set(f"{number:.0f}{unit}", "", max(0.0, min(100.0, number / top * 100)))
        groups: dict[str, list] = {}
        for item in values:
            if getattr(item, "valid", True) and item.value is not None: groups.setdefault(item.category or "Other", []).append(item)
        signature = (tuple(sorted(groups)), self._mode)
        if signature != self._group_signature:
            self._group_signature = signature
            while self.groups.count():
                entry = self.groups.takeAt(0)
                if entry.widget() is not None: entry.widget().deleteLater()
            self._group_labels = {}; columns = {"wide": 4, "normal": 2}.get(self._mode, 1)
            for index, name in enumerate(sorted(groups)):
                frame = QFrame(); frame.setObjectName("celTile"); layout = QVBoxLayout(frame); layout.setContentsMargins(px(14), px(12), px(14), px(12)); layout.setSpacing(px(4))
                head = ElidedLabel(name); head.setStyleSheet(f"color: {ACCENT_HI}; font-size: {px(14)}px; font-weight: 600;"); layout.addWidget(head)
                body = label("", 12, 400, TEXT, rich=True); body.setWordWrap(True); body.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # long sensor names wrap instead of widening the page
                body.setTextInteractionFlags(Qt.TextSelectableByMouse); layout.addWidget(body); layout.addStretch(1)
                self._group_labels[name] = body; self.groups.addWidget(frame, index // columns, index % columns)
            for column in range(columns): self.groups.setColumnStretch(column, 1)
        for name, items in groups.items():
            body = self._group_labels.get(name)
            if body is None: continue
            rows = []
            for item in sorted(items, key=lambda v: v.name)[:14]:
                try: shown = f"{float(item.value):.1f}".rstrip("0").rstrip(".")
                except (TypeError, ValueError): shown = str(item.value)
                rows.append(f"<span style='color:{MUTED}'>{item.name}</span>&nbsp;&nbsp;<b>{shown}</b> {item.unit}")
            body.setText("<br>".join(rows))


# ===================================================================================================================
class PerformancePage(CelestialPage):
    TITLE = ("Performance", ""); SUBTITLE = "Live CPU, memory and frame rates of ONI and every LCD session."; REFRESH_MS = 2000

    def __init__(self, window, controller):
        super().__init__(window, controller)
        from ..modes import MODES
        self.tiles = {key: MetricTile(key, icon, spark=key in {"CPU", "Memory", "LCD FPS"}) for key, icon in (("CPU", "performance"), ("Memory", "layers"), ("LCD FPS", "monitor-screen"),
                      ("Preview FPS", "play"), ("Sessions", "monitor"), ("Workers", "settings"), ("Decoders", "video"), ("Timers", "clock"))}
        self.tile_grid = QGridLayout(); self.tile_grid.setSpacing(px(12)); self.body.addLayout(self.tile_grid)
        self.policy, pol = _card("Resource Profile", "sliders"); self.mode_box = QComboBox(); self.mode_box.addItems(MODES); self.mode_box.setCurrentText(window.settings.performance_mode)
        self.mode_box.currentTextChanged.connect(window.apply_resource_mode); pol.addWidget(self.mode_box); self.policy_text = label("", 13, 400, MUTED, wrap=True); pol.addWidget(self.policy_text); pol.addStretch(1)
        self.sessions, ses = _card("Per-Display Runtime", "monitor"); self.session_text = label("", 13, 400, TEXT, wrap=True, rich=True); ses.addWidget(self.session_text); ses.addStretch(1)
        self.detail_grid = QGridLayout(); self.detail_grid.setSpacing(px(14)); self.body.addLayout(self.detail_grid); self.body.addStretch(1)

    def relayout(self, mode):
        columns = {"wide": 4, "normal": 4}.get(mode, 2)
        while self.tile_grid.count(): self.tile_grid.takeAt(0)
        for index, tile in enumerate(self.tiles.values()): self.tile_grid.addWidget(tile, index // columns, index % columns)
        self.place(self.detail_grid, [(self.policy, 0, 0, 1, 1), (self.sessions, 0, 1, 1, 1)] if mode != "narrow" else [(self.policy, 0, 0, 1, 1), (self.sessions, 1, 0, 1, 1)], 2 if mode != "narrow" else 1)

    def refresh(self):
        from ..modes import resource_mode
        w = self.window
        try: data = w.runtime_diagnostics()
        except Exception: return
        lcd = data.get("physical_lcd_completed_fps", []) or []; preview = data.get("gui_preview_presented_fps", []) or []
        self.tiles["CPU"].set(f"{data.get('total_oni_cpu_percent_normalized', 0)}%", "ONI process tree", float(data.get("total_oni_cpu_percent_normalized", 0)))
        self.tiles["Memory"].set(f"{data.get('total_oni_ram_mb', 0):.0f} MB", "", min(100.0, float(data.get("total_oni_ram_mb", 0)) / 10))
        self.tiles["LCD FPS"].set(" / ".join(f"{v:.0f}" if isinstance(v, (int, float)) else str(v) for v in lcd) or "0", "per display", float(max([v for v in lcd if isinstance(v, (int, float))] or [0])) / .6)
        self.tiles["Preview FPS"].set(" / ".join(f"{v:.0f}" if isinstance(v, (int, float)) else str(v) for v in preview) or "0")
        for key, field in (("Sessions", "active_display_sessions"), ("Workers", "active_playback_workers"), ("Decoders", "active_decoders"), ("Timers", "active_timers")): self.tiles[key].set(str(data.get(field, 0)))
        mode = resource_mode(w.settings.performance_mode); self.policy_text.setText(f"{mode.description}\nSensor refresh {mode.sensor_interval_ms} ms · Diagnostics {mode.diagnostics_interval_ms} ms")
        rows = []
        for card in w.cards:
            definition = w._definition_for_card(card); mode_name = card.output_ownership.lease().mode.value.replace("_", " ").title(); sent = card.session.metrics.actual_fps if card.hardware_sender.enabled else 0
            rows.append(f"<b>{definition.model}</b><br><span style='color:{MUTED}'>{mode_name} · LCD {sent:.1f} FPS · preview {card.actual_fps():.1f} FPS · session {card.session.state.value}</span>")
        self.session_text.setText("<br><br>".join(rows) if rows else "No display sessions.")


# ===================================================================================================================
class SettingsPage(CelestialPage):
    TITLE = ("Settings", ""); SUBTITLE = "Startup, playback, sensors, appearance and defaults."

    def __init__(self, window, controller):
        super().__init__(window, controller); classic = window.settings_page; self.checks = {}
        self.grid = QGridLayout(); self.grid.setSpacing(px(14)); self.body.addLayout(self.grid); self.body.addStretch(1); self.cards = []
        from ..themes import THEME_NAMES
        for title, icon, fields in (("General & Startup", "home", classic.FIELDS[:5]), ("Media & Playback", "media", classic.FIELDS[5:])):
            frame, layout = _card(title, icon)
            for field, text in fields:
                box = QCheckBox(text); box.setChecked(bool(getattr(window.settings, field))); self.checks[field] = box; layout.addWidget(box)
            layout.addStretch(1); self.cards.append(frame)
        frame, layout = _card("Appearance", "themes"); self.theme = QComboBox(); self.theme.addItems(THEME_NAMES); self.theme.setCurrentText(window.settings.theme_name)
        self.effects = QComboBox(); self.effects.addItem("On", True); self.effects.addItem("Off", False); self.effects.setCurrentIndex(0 if window.settings.effects_enabled else 1)
        from .motion import MODES
        self.motion = QComboBox(); self.motion.addItem("Automatic (Windows setting)", "")
        for mode in MODES: self.motion.addItem(mode, mode)
        self.motion.setCurrentIndex(max(0, self.motion.findData(getattr(window.settings, "celestial_motion", ""))))
        self.motion.setToolTip("Interface animation: parallax, glass reveals, page transitions. Automatic follows Windows' Animation effects setting.")
        self.layout_style = QComboBox(); self.layout_style.addItem("Modern", False); self.layout_style.addItem("Classic", True); self.layout_style.setCurrentIndex(1 if getattr(window.settings, "classic_layout", False) else 0)
        self.layout_style.setToolTip("Modern is the current ONI layout for every theme. Classic keeps the older sidebar layout.")
        self.layout_style.currentIndexChanged.connect(lambda _i: QTimer.singleShot(0, lambda: window.set_classic_layout(bool(self.layout_style.currentData()), persist=True)))
        for text, control in (("Theme", self.theme), ("Layout", self.layout_style), ("Interaction effects", self.effects), ("Motion", self.motion)): layout.addWidget(label(text, 12, 600, MUTED)); layout.addWidget(control)
        layout.addStretch(1); self.cards.append(frame)
        frame, layout = _card("Displays, Sensors & Defaults", "settings"); self.sensor_interval = QComboBox(); self.sensor_interval.addItems(("250", "500", "1000", "2000")); self.sensor_interval.setCurrentText(str(window.settings.sensor_interval_ms))
        self.close_behavior = QComboBox(); self.close_behavior.addItem("Minimize to tray", "minimize_to_tray"); self.close_behavior.addItem("Exit application", "exit_application"); self.close_behavior.setCurrentIndex(max(0, self.close_behavior.findData(window.settings.close_button_behavior)))
        self.default_fps = QComboBox(); self.default_fps.addItems(("Auto", "1", "2", "5", "10", "15", "30")); self.default_fps.setCurrentText(window.settings.default_fps)
        self.default_mode = QComboBox(); self.default_mode.addItems(("Fit", "Fill", "Stretch", "Center")); self.default_mode.setCurrentText(window.settings.default_display_mode)
        for text, control in (("Sensor polling interval (ms)", self.sensor_interval), ("Close button", self.close_behavior), ("Default output FPS", self.default_fps), ("Default media fit", self.default_mode)):
            layout.addWidget(label(text, 12, 600, MUTED)); layout.addWidget(control)
        layout.addStretch(1); self.cards.append(frame)
        # Theme and effects apply immediately (like the classic page); switching away from Celestial rebuilds the shell,
        # so it is deferred until this slot has returned.
        self.theme.currentTextChanged.connect(lambda name: QTimer.singleShot(0, lambda: window.set_theme(name, persist=True)))
        self.effects.currentIndexChanged.connect(lambda _i: window.set_effects_enabled(bool(self.effects.currentData()), persist=True))
        self.motion.currentIndexChanged.connect(lambda _i: QTimer.singleShot(0, lambda: self.set_motion(self.motion.currentData())))
        self.status = label("", 12, 400, GOOD)

    def set_motion(self, value: str):
        """Saved immediately (like theme and effects); the Celestial widgets are rebuilt in place, LCD output continues."""
        w = self.window
        if getattr(w.settings, "celestial_motion", "") == value: return
        w.settings.celestial_motion = value; w.store.save(w.settings); self.controller.reload()

    def actions(self):
        return [button("Save Settings", "check", kind="celPrimary", slot=self.save)]

    def relayout(self, mode):
        columns = {"wide": 4, "normal": 2}.get(mode, 1)
        self.place(self.grid, [(card, index // columns, index % columns, 1, 1) for index, card in enumerate(self.cards)], columns)

    def save(self):
        """Hands the values to the classic Settings page's save(), so both pages share one tested code path."""
        classic = self.window.settings_page
        for field, box in self.checks.items(): classic.checks[field].setChecked(box.isChecked())
        classic.sensor_interval.setCurrentText(self.sensor_interval.currentText()); classic.close_behavior.setCurrentIndex(self.close_behavior.currentIndex())
        classic.default_fps.setCurrentText(self.default_fps.currentText()); classic.default_mode.setCurrentText(self.default_mode.currentText())
        classic.theme.blockSignals(True); classic.theme.setCurrentText(self.window.settings.theme_name); classic.theme.blockSignals(False)
        classic.effects.blockSignals(True); classic.effects.setCurrentIndex(self.effects.currentIndex()); classic.effects.blockSignals(False)
        classic.save()


# ===================================================================================================================
class _Chips(QWidget):
    """A row of exclusive chips; on_pick(value) is called on click."""
    def __init__(self, items, on_pick):
        super().__init__(); row = QHBoxLayout(self); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(px(6)); self.buttons = {}
        for text, value in items:
            chip = QPushButton(text); chip.setObjectName("celChip"); chip.setCheckable(True); chip.setCursor(Qt.PointingHandCursor); chip.setMinimumHeight(px(34))
            chip.clicked.connect(lambda _=False, v=value: on_pick(v)); row.addWidget(chip, 1); self.buttons[value] = chip

    def set(self, value):
        for key, chip in self.buttons.items(): chip.setChecked(key == value)


def _slider_row(text: str, on_change) -> tuple[QHBoxLayout, "QSlider", QLabel]:
    from PySide6.QtWidgets import QSlider
    row = QHBoxLayout(); row.setSpacing(px(10)); row.addWidget(label(text, 13, 600, MUTED)); slider = QSlider(Qt.Horizontal); slider.setObjectName("celSlider"); slider.setRange(0, 100)
    value = label("100%", 13, 600); value.setFixedWidth(px(48)); value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    slider.valueChanged.connect(lambda v: (value.setText(f"{v}%"), on_change(v))); row.addWidget(slider, 1); row.addWidget(value); return row, slider, value


class MediaStage(QLabel):
    """The LCD preview you can work on directly: drag to move the picture, scroll to zoom, arrow keys to nudge
    (Shift = 10 px), double-click to reset, right-click for fit and rotation. `card` is a callable so Home can
    follow the selected display."""
    HINT = "Drag to move · scroll to zoom · arrows nudge (Shift ×10) · double-click resets · right-click for fit and rotation"

    def __init__(self, card, empty_text: str = ""):
        super().__init__(); self._card = card if callable(card) else (lambda: card); self._drag = None; self.empty_text = empty_text
        self.setAlignment(Qt.AlignCenter); self.setFocusPolicy(Qt.StrongFocus); self.setToolTip(self.HINT); self.setCursor(Qt.OpenHandCursor)
        self.setStyleSheet(f"background: {tint('#07040f')}; border: 1px solid {BORDER}; border-radius: {px(10)}px; color: {MUTED}; font-size: {px(14)}px;")

    def card(self):
        card = self._card(); return card if card is not None and getattr(card, "path", None) else None

    def _shown(self) -> QSize:
        pixmap = self.pixmap(); return pixmap.size() if pixmap is not None and not pixmap.isNull() else self.size()

    def wheelEvent(self, event):
        card = self.card(); steps = event.angleDelta().y() / 120
        if card is None or not steps: return super().wheelEvent(event)
        card.adjust_zoom((1.02 if event.modifiers() & Qt.ControlModifier else 1.1) ** steps); event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.card() is not None:
            self.setFocus(Qt.MouseFocusReason); self._drag = event.position(); self.setCursor(Qt.ClosedHandCursor); event.accept(); return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        card = self.card()
        if self._drag is not None and card is not None:
            delta = event.position() - self._drag; self._drag = event.position(); shown = self._shown()
            card.adjust_pan(delta.x(), delta.y(), shown.width(), shown.height()); event.accept(); return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag = None; self.setCursor(Qt.OpenHandCursor); super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        card = self.card()
        if card is not None: card.reset_transform(); event.accept(); return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        card = self.card()
        if card is None: return super().keyPressEvent(event)
        step = 10 if event.modifiers() & Qt.ShiftModifier else 1
        move = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, -step), Qt.Key_Down: (0, step)}.get(event.key())
        if move: card.adjust_pan_native(*move)
        elif event.key() in (Qt.Key_Plus, Qt.Key_Equal): card.adjust_zoom(1.1)
        elif event.key() == Qt.Key_Minus: card.adjust_zoom(1 / 1.1)
        elif event.key() == Qt.Key_0: card.reset_transform()
        elif event.key() == Qt.Key_R: card.rotate_media(1)
        else: return super().keyPressEvent(event)
        event.accept()

    def contextMenuEvent(self, event):
        card = self.card()
        if card is None: return
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        for mode in ("Fit", "Fill", "Stretch", "Center"):
            action = menu.addAction(mode); action.setCheckable(True); action.setChecked(card.mode.currentText() == mode); action.triggered.connect(lambda _=False, m=mode: card.mode.setCurrentText(m))
        menu.addSeparator(); menu.addAction("Rotate 90°", lambda: card.rotate_media(1)); menu.addAction("Center picture", card.center_media); menu.addAction("Reset position and zoom", card.reset_transform)
        menu.exec(event.globalPos())


class FramingBar(QWidget):
    """Zoom slider and position buttons for one display: the same values the preview drag/scroll changes."""
    def __init__(self, card):
        super().__init__(); from PySide6.QtWidgets import QSlider
        self._card = card if callable(card) else (lambda: card)
        rows = QVBoxLayout(self); rows.setContentsMargins(0, 0, 0, 0); rows.setSpacing(px(6))
        zoom_row = QHBoxLayout(); zoom_row.setSpacing(px(8)); move_row = QHBoxLayout(); move_row.setSpacing(px(6)); rows.addLayout(zoom_row); rows.addLayout(move_row)
        def small(text, tip, slot=None, icon=None):
            b = button(text, icon, tip=tip, slot=(lambda: self._do(slot)) if slot else None); b.setMinimumHeight(px(34))
            if not text: b.setMinimumWidth(px(40)); b.setMaximumWidth(px(48))
            return b
        zoom_row.addWidget(label("ZOOM", 11, 700, FAINT)); zoom_row.addWidget(small("", "Zoom out (−)", lambda c: c.adjust_zoom(1 / 1.1), "minus"))
        self.zoom = QSlider(Qt.Horizontal); self.zoom.setObjectName("celSlider"); self.zoom.setRange(10, 800); self.zoom.setValue(100); self.zoom.setMinimumWidth(px(160)); self.zoom.setToolTip("Zoom (10–800 %)")
        self.zoom.valueChanged.connect(lambda v: self._do(lambda c: c.set_zoom(v / 100))); zoom_row.addWidget(self.zoom, 1)
        zoom_row.addWidget(small("", "Zoom in (+)", lambda c: c.adjust_zoom(1.1), "plus"))
        self.zoom_value = label("100%", 13, 600); self.zoom_value.setFixedWidth(px(52)); self.zoom_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter); zoom_row.addWidget(self.zoom_value)
        move_row.addWidget(label("MOVE", 11, 700, FAINT))
        for text, tip, dx, dy in (("◀", "Move left · Shift: 1 px", -10, 0), ("▶", "Move right · Shift: 1 px", 10, 0), ("▲", "Move up · Shift: 1 px", 0, -10), ("▼", "Move down · Shift: 1 px", 0, 10)):
            b = small(text, tip); b.setMinimumWidth(px(44)); b.clicked.connect(lambda _=False, x=dx, y=dy: self._nudge(x, y)); b.setAutoRepeat(True); b.setAutoRepeatDelay(350); b.setAutoRepeatInterval(60); move_row.addWidget(b)
        move_row.addStretch(1)
        move_row.addWidget(small("Center", "Put the picture back in the middle", lambda c: c.center_media()))
        move_row.addWidget(small("", "Rotate 90°", lambda c: c.rotate_media(1), "redo"))
        move_row.addWidget(small("Reset", "Back to the original position and size", lambda c: c.reset_transform()))

    def _do(self, action):
        card = self._card()
        if card is not None and action is not None: action(card)

    def _nudge(self, dx, dy):
        from PySide6.QtWidgets import QApplication
        fine = QApplication.keyboardModifiers() & Qt.ShiftModifier
        self._do(lambda c: c.adjust_pan_native(dx // 10 if fine else dx, dy // 10 if fine else dy))

    def sync(self):
        card = self._card(); enabled = card is not None and bool(getattr(card, "path", None)); self.setEnabled(enabled)
        if card is None: return
        value = round(card.zoom_box.value() * 100)
        if self.zoom.value() != value: self.zoom.blockSignals(True); self.zoom.setValue(value); self.zoom.blockSignals(False)
        self.zoom_value.setText(f"{value}%"); self.zoom_value.setToolTip(f"Zoom {value}% · X {card.pan_x_box.value()} px · Y {card.pan_y_box.value()} px")


class DisplayPanel(QFrame):
    """Celestial controls for one LCD. Every control drives the display card's own widgets, so playback, output
    ownership, safety gates and persistence stay in the existing, tested code paths."""
    OUTPUTS = (("Media", "media"), ("Sensor Theme", "hardware_monitor"), ("Sensor + Media", "media_with_sensor_overlay"), ("Off", "stopped"))

    def __init__(self, page, card):
        super().__init__(); self.page = page; self.card = card; self.setObjectName("celPanel"); w = page.window; definition = w._definition_for_card(card)
        from ..media_types import MediaKind
        outer = QVBoxLayout(self); outer.setContentsMargins(px(16), px(14), px(16), px(16)); outer.setSpacing(px(12))
        head = QHBoxLayout(); head.setSpacing(px(12)); head.addWidget(IconTile("monitor-screen", px(40)))
        names = QVBoxLayout(); names.setSpacing(px(2)); names.addWidget(label(definition.model, 18, 700)); self.subtitle = label("", 12, 400, MUTED); names.addWidget(self.subtitle); head.addLayout(names, 1)
        self.connection = label("", 13, 600, GOOD, rich=True); head.addWidget(self.connection); outer.addLayout(head)
        body = QGridLayout(); body.setHorizontalSpacing(px(16)); body.setVerticalSpacing(px(10)); outer.addLayout(body, 1); self.body = body
        self.preview = MediaStage(card); self.preview.setMinimumHeight(px(150)); self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.framing = FramingBar(card)
        self.status = label("", 12, 400, MUTED, wrap=True)
        transport = QHBoxLayout(); transport.setSpacing(px(8))
        for text, icon, kind, slot in (("Play", "play", "celPrimary", lambda: card.play()), ("Pause", "pause", "celButton", lambda: card.pause()), ("Stop", "square", "celButton", lambda: card.stop()), ("Clear", "win-close", "celDanger", lambda: card.clear())):
            transport.addWidget(button(text, icon, kind=kind, slot=slot))
        left = QVBoxLayout(); left.setSpacing(px(8)); left.addWidget(self.preview, 1); left.addWidget(self.framing); left.addWidget(self.status); left.addLayout(transport); left.addStretch(0); self.left = QWidget(); self.left.setLayout(left)
        controls = QVBoxLayout(); controls.setSpacing(px(8))
        controls.addWidget(label("MEDIA", 11, 700, FAINT)); self.kinds = _Chips((("Photo", MediaKind.PHOTO), ("Video", MediaKind.VIDEO), ("GIF", MediaKind.GIF)), self._kind); controls.addWidget(self.kinds)
        media_row = QHBoxLayout(); media_row.setSpacing(px(8)); self.filename = label("", 13, 600); self.filename.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred); media_row.addWidget(self.filename, 1)
        media_row.addWidget(button("Choose…", "folder", slot=lambda: card.choose())); media_row.addWidget(button("Library", "media", slot=lambda: page.controller.navigate("media"))); controls.addLayout(media_row)
        controls.addWidget(label("OUTPUT", 11, 700, FAINT)); self.outputs = _Chips(self.OUTPUTS, self._output); controls.addWidget(self.outputs)
        controls.addWidget(label("FIT", 11, 700, FAINT)); self.fits = _Chips((("Fit", "Fit"), ("Fill", "Fill"), ("Stretch", "Stretch"), ("Center", "Center")), lambda v: card.mode.setCurrentText(v)); controls.addWidget(self.fits)
        combos = QGridLayout(); combos.setHorizontalSpacing(px(10)); combos.setVerticalSpacing(px(6)); self.fps = QComboBox(); self.quality = QComboBox()
        for index in range(card.quality_box.count()): self.quality.addItem(card.quality_box.itemText(index), card.quality_box.itemData(index))
        self.fps.activated.connect(self._fps_chosen); self.quality.currentTextChanged.connect(self._quality_chosen); self._fps_key = None; self._fill_fps()
        combos.addWidget(label("Frame rate", 12, 600, MUTED), 0, 0); combos.addWidget(self.fps, 1, 0); combos.addWidget(label("Quality", 12, 600, MUTED), 0, 1); combos.addWidget(self.quality, 1, 1); controls.addLayout(combos)
        self.rate_line = label("", 11, 500, MUTED, wrap=True); controls.addWidget(self.rate_line)
        row, self.brightness, _value = _slider_row("Brightness", lambda v: card.brightness_slider.setValue(v)); controls.addLayout(row); controls.addStretch(1)
        self.right = QWidget(); self.right.setLayout(controls); self.right.setMinimumWidth(px(360)); self.right.setMaximumWidth(px(520))
        self._dirty = True; card.previewUpdated.connect(self._preview_updated)
        self._watch = ResizeWatcher(self._fit_preview); self._watch.setParent(self); self.preview.installEventFilter(self._watch); self.sync()

    def _fit_preview(self):
        """The preview box keeps the panel's own aspect (a 1920x462 LCD gets a wide, short box), so ultrawide windows
        do not grow a tall empty black area; the controls column then sets the panel height."""
        aspect = self.card.size_target[0] / max(1, self.card.size_target[1]); limit = max(px(150), round(self.preview.width() / aspect) + px(16))
        if self.preview.maximumHeight() != limit: self.preview.setMaximumHeight(limit); self._dirty = True; QTimer.singleShot(0, self, self.refresh_preview)

    def arrange(self, stacked: bool):
        while self.body.count(): self.body.takeAt(0)
        if stacked: self.body.addWidget(self.left, 0, 0); self.body.addWidget(self.right, 1, 0); self.right.setMaximumWidth(16777215)
        else: self.body.addWidget(self.left, 0, 0); self.body.addWidget(self.right, 0, 1); self.body.setColumnStretch(0, 1); self.right.setMaximumWidth(px(520))

    def _fill_fps(self):
        """Per-panel, measured frame-rate menu (rebuilt only when the panel's quality or saved target changes)."""
        card = self.card; quality = card.quality_box.currentText(); current = card.fps.currentText(); key = (quality, current)
        if key == self._fps_key: return
        self._fps_key = key; self.fps.blockSignals(True); self.fps.clear()
        for index, choice in enumerate(fps_profiles.choices(card.device_id, quality, current)):
            self.fps.addItem(choice.text, choice.label); self.fps.setItemData(index, choice.tip, Qt.ToolTipRole)
            if not choice.verified: self.fps.setItemData(index, QColor(WARN), Qt.ForegroundRole)
        self.fps.setCurrentIndex(max(0, self.fps.findData(current))); self.fps.blockSignals(False)

    def _fps_chosen(self, index):
        value = self.fps.itemData(index)
        if value and self.card.fps.currentText() != value: self.card.fps.setCurrentText(value)
        self.sync()

    def _quality_chosen(self, text):
        self.card.quality_box.setCurrentText(text); self.sync()

    def _kind(self, kind):
        self.card.select_media_kind(kind); self.sync()

    def _output(self, value):
        index = self.card.output_selector.findData(value)
        if index >= 0: self.card.output_selector.setCurrentIndex(index)
        self.sync()

    def _preview_updated(self, *_args): self._dirty = True

    def sync(self):
        card = self.card; definition = self.page.window._definition_for_card(card); mode = card.output_ownership.lease().mode.value
        sending = bool(card.hardware_sender.enabled)
        self.subtitle.setText(f"{definition.encoded_size[0]} × {definition.encoded_size[1]} · {mode.replace('_', ' ').title()} · {card.actual_fps():.1f} FPS preview")
        self.connection.setText(f"<span style='color:{GOOD if sending else WARN}'>●</span> {card.connection.text()}")
        self.status.setText(card.status.text()); self.filename.setText(card.path.name if card.path else "No media selected"); self.filename.setToolTip(str(card.path or ""))
        self.kinds.set(card.selected_media_kind); self.outputs.set(card.output_selector.currentData()); self.fits.set("Fill" if card.mode.currentText() == "Crop" else card.mode.currentText()); self.framing.sync()
        if self.quality.currentText() != card.quality_box.currentText(): self.quality.blockSignals(True); self.quality.setCurrentText(card.quality_box.currentText()); self.quality.blockSignals(False)
        self._fill_fps()
        playing = bool(card.playing and card.hardware_started) and mode in ("media", "media_with_sensor_overlay")
        self.rate_line.setText(fps_profiles.rate_summary(card.device_id, card.quality_box.currentText(), card.fps.currentText(), card.actual_fps(), playing))
        if self.brightness.value() != card.brightness_slider.value(): self.brightness.blockSignals(True); self.brightness.setValue(card.brightness_slider.value()); self.brightness.blockSignals(False)
        self.refresh_preview()

    def refresh_preview(self):
        if not self._dirty or not self.isVisible(): return
        self._dirty = False; card = self.card; source = getattr(card, "_preview_source_image", None)
        if source is None or source.isNull():
            pixmap = card.preview.pixmap(); source = pixmap if pixmap is not None and not pixmap.isNull() else None
        if source is None: self.preview.setPixmap(QPixmap()); self.preview.setText("No picture yet — choose a photo or video, it shows right away"); return
        area = self.preview.contentsRect().size() - QSize(px(16), px(16)); aspect = card.size_target[0] / max(1, card.size_target[1])
        width = max(1, min(area.width(), round(area.height() * aspect))); height = max(1, round(width / aspect))
        scaled = source.scaled(QSize(width, height), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setPixmap(scaled if isinstance(scaled, QPixmap) else QPixmap.fromImage(scaled))


class DisplayControlsPage(CelestialPage):
    TITLE = ("Display", "Controls"); SUBTITLE = "Media, output mode, fit, frame rate and brightness for every connected LCD."; REFRESH_MS = 500

    def __init__(self, window, controller):
        super().__init__(window, controller); self.panels: dict[str, DisplayPanel] = {}; self._signature = None
        bar = panel("celBar"); row = QHBoxLayout(bar); row.setContentsMargins(px(16), px(10), px(16), px(10)); row.setSpacing(px(16))
        brightness_row, self.global_brightness, _v = _slider_row("Global brightness", lambda v: window.global_brightness.setValue(v)); row.addLayout(brightness_row, 2)
        self.sync = QCheckBox("Sync displays"); self.sync.setToolTip("Play, pause and stop all displays together"); self.sync.toggled.connect(lambda on: window.sync_toggle.setChecked(on)); row.addWidget(self.sync)
        row.addWidget(button("Scan for Displays", "monitor", slot=window.scan_for_displays)); self.body.addWidget(bar)
        self.grid = QGridLayout(); self.grid.setSpacing(px(14)); self.body.addLayout(self.grid, 1); self.empty = _empty("No LCD connected", "Connect a supported Thermalright LCD, then scan again.")
        self.preview_timer = QTimer(self); self.preview_timer.setInterval(50); self.preview_timer.timeout.connect(lambda: [p.refresh_preview() for p in self.panels.values()])

    def actions(self):
        return [button("Media Library", "media", kind="celPrimary", slot=lambda: self.controller.navigate("media")), button("Open Display Studio", "studio", slot=lambda: self.controller.navigate("studio"))]

    def showEvent(self, event):
        super().showEvent(event); self.preview_timer.start()
        panel_ = self.panels.get(self.controller.selected_display())   # opened for a display (e.g. from Supported Devices): bring it into view
        if panel_ is not None: QTimer.singleShot(0, self, lambda: self.scroll.ensureWidgetVisible(panel_, 0, px(16)))

    def hideEvent(self, event):
        self.preview_timer.stop(); super().hideEvent(event)

    def relayout(self, mode):
        self._signature = None; self.refresh()

    def refresh(self):
        w = self.window; cards = list(w.cards); signature = (tuple(c.device_id for c in cards), self._mode)
        if signature != self._signature:
            self._signature = signature
            while self.grid.count(): self.grid.takeAt(0)
            for device_id in [d for d in self.panels if d not in w.card_by_id]: self.panels.pop(device_id).deleteLater()
            if not cards: self.grid.addWidget(self.empty, 0, 0)
            columns = 2 if self._mode == "wide" and len(cards) > 1 else 1
            for index, card in enumerate(cards):
                panel_ = self.panels.get(card.device_id) or DisplayPanel(self, card); self.panels[card.device_id] = panel_
                panel_.arrange(stacked=self._mode == "narrow"); self.grid.addWidget(panel_, index // columns, index % columns, Qt.AlignTop)
            for column in range(2): self.grid.setColumnStretch(column, 1 if column < columns else 0)
        selected = self.controller.selected_display()
        for device_id, panel_ in self.panels.items():
            panel_.sync()
            if bool(panel_.property("selected")) != (device_id == selected):
                panel_.setProperty("selected", device_id == selected); panel_.style().unpolish(panel_); panel_.style().polish(panel_)
        if self.global_brightness.value() != w.global_brightness.value(): self.global_brightness.blockSignals(True); self.global_brightness.setValue(w.global_brightness.value()); self.global_brightness.blockSignals(False)
        if self.sync.isChecked() != w.sync_toggle.isChecked(): self.sync.blockSignals(True); self.sync.setChecked(w.sync_toggle.isChecked()); self.sync.blockSignals(False)


# ===================================================================================================================
class DiagnosticsPage(CelestialPage):
    TITLE = ("Diagnostics", ""); SUBTITLE = "Devices, sessions, workers, decoders, providers and application paths."; REFRESH_MS = 3000

    def __init__(self, window, controller):
        super().__init__(window, controller)
        self.tiles = {key: MetricTile(title, icon, spark=False) for key, title, icon in (("ram", "Memory", "layers"), ("threads", "Threads", "settings"), ("sessions", "Display sessions", "monitor"),
                      ("workers", "Playback workers", "play"), ("decoders", "Decoders", "video"), ("timers", "Timers", "clock"))}
        self.tile_grid = QGridLayout(); self.tile_grid.setSpacing(px(12)); self.body.addLayout(self.tile_grid)
        self.details, lay = _card("System Details", "monitor")
        self.text = label("", 13, 400, TEXT, wrap=True); self.text.setTextInteractionFlags(Qt.TextSelectableByMouse); self.text.setStyleSheet(self.text.styleSheet() + " font-family: Consolas, 'Cascadia Mono', monospace;")
        lay.addWidget(self.text); self.body.addWidget(self.details); self.body.addStretch(1)

    def actions(self):
        return [button("Refresh", "loop", kind="celPrimary", slot=self.refresh), button("Open Logs", "folder", slot=self.window._open_logs), button("Copy Report", "layers", slot=self.copy)]

    def relayout(self, mode):
        columns = {"wide": 6, "normal": 3}.get(mode, 2)
        while self.tile_grid.count(): self.tile_grid.takeAt(0)
        for index, tile in enumerate(self.tiles.values()): self.tile_grid.addWidget(tile, index // columns, index % columns)

    def refresh(self):
        w = self.window
        try: data = w.runtime_diagnostics()
        except Exception: data = {}
        for key, field, suffix in (("ram", "total_oni_ram_mb", " MB"), ("threads", "process_tree_thread_count", ""), ("sessions", "active_display_sessions", ""), ("workers", "active_playback_workers", ""),
                                   ("decoders", "active_decoders", ""), ("timers", "active_timers", "")):
            self.tiles[key].set(f"{data.get(field, '—')}{suffix if field in data else ''}")
        classic = w.diagnostics_page; classic.refresh(); self.text.setText(classic.summary.text())

    def copy(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.text.text())


def _monitor_layouts_card(page) -> QFrame:
    """LCD layouts & bindings for the Hardware Monitor page: drives the existing layout controller (preview, apply,
    sensor + media, stop) so output safety stays in one place."""
    w = page.window; classic = w.hardware_monitor_page
    frame, lay = _card("LCD Layouts", "monitor-screen")
    row = QHBoxLayout(); row.setSpacing(px(10)); page.layout_target = QComboBox(); page.layout_choice = QComboBox(); page.layout_choice.setMinimumWidth(px(260))
    row.addWidget(label("Display", 12, 600, MUTED)); row.addWidget(page.layout_target, 1); row.addWidget(label("Theme / layout", 12, 600, MUTED)); row.addWidget(page.layout_choice, 2); lay.addLayout(row)
    page.layout_preview = QLabel(); page.layout_preview.setAlignment(Qt.AlignCenter); page.layout_preview.setFixedHeight(px(170))
    page.layout_preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)  # the pixmap must never widen the page (it fed back into its own size)
    page.layout_preview.setStyleSheet(f"background: {tint('#07040f')}; border: 1px solid {BORDER}; border-radius: {px(10)}px; color: {MUTED}; font-size: {px(13)}px;"); lay.addWidget(page.layout_preview)
    page.layout_status = label("", 12, 400, MUTED, wrap=True); lay.addWidget(page.layout_status)
    actions = QHBoxLayout(); actions.addStretch(1)
    for text, icon, kind, slot in (("Apply to LCD", "check", "celPrimary", classic.play), ("Sensor + Media", "layers", "celDeep", classic.overlay), ("Stop", "square", "celDanger", classic.stop)):
        actions.addWidget(button(text, icon, kind=kind, slot=lambda s=slot: (s(), page.sync_layouts())))
    lay.addLayout(actions)

    def mirror_targets():
        page.layout_target.blockSignals(True); page.layout_target.clear()
        for index in range(classic.target.count()): page.layout_target.addItem(classic.target.itemText(index), classic.target.itemData(index))
        page.layout_target.setCurrentIndex(classic.target.currentIndex()); page.layout_target.blockSignals(False)

    def mirror_layouts():
        page.layout_choice.blockSignals(True); page.layout_choice.clear()
        for index in range(classic.layout.count()): page.layout_choice.addItem(classic.layout.itemText(index), classic.layout.itemData(index))
        page.layout_choice.setCurrentIndex(classic.layout.currentIndex()); page.layout_choice.blockSignals(False)

    def sync():
        mirror_targets(); mirror_layouts(); pixmap = classic._preview_pixmap
        if pixmap is not None and not pixmap.isNull():
            page.layout_preview.setPixmap(pixmap.scaled(page.layout_preview.contentsRect().size() - QSize(px(12), px(12)), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else: page.layout_preview.setPixmap(QPixmap()); page.layout_preview.setText(classic.preview.text())
        page.layout_status.setText(classic.status.text())

    page.sync_layouts = sync
    page.layout_target.currentIndexChanged.connect(lambda i: (classic.target.setCurrentIndex(i), QTimer.singleShot(0, page, sync)))
    page.layout_choice.currentIndexChanged.connect(lambda i: (classic.layout.setCurrentIndex(i), QTimer.singleShot(0, page, sync)))
    return frame


# ===================================================================================================================
class CelestialHostPage(QWidget):
    """Shows the classic page stack (unchanged) inside a Celestial frame for pages without a native version."""
    def __init__(self, window):
        super().__init__(); self.window = window; self.setProperty("celbg", True); self.setAttribute(Qt.WA_StyledBackground, True); self.title = ("", ""); self.subtitle = ""
        outer = QVBoxLayout(self); outer.setContentsMargins(px(16), px(8), px(16), px(16)); self.frame = QFrame(); self.frame.setObjectName("celHost")
        self.inner = QVBoxLayout(self.frame); self.inner.setContentsMargins(px(6), px(6), px(6), px(6)); outer.addWidget(self.frame); self._pages = None; self._card = None

    def adopt(self, pages):
        self._pages = pages; self.inner.addWidget(pages); pages.show()

    def release_pages(self):
        if self._pages is not None: self.inner.removeWidget(self._pages); self._pages = None

    def set_title(self, title: str, subtitle: str):
        self.title = (title, ""); self.subtitle = subtitle; self._card = None

    def banner_spec(self):
        if self._card is None:
            card = QFrame(); card.setObjectName("celBannerText"); card.setStyleSheet("QFrame#celBannerText { background: transparent; border: none; }"); layout = QVBoxLayout(card); layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(label(self.title[0], 34, 800, "white")); sub = label(self.subtitle, 14, 400, "#d9cff5", wrap=True); sub.setMaximumWidth(px(620)); layout.addWidget(sub); self._card = card
        return {"title_card": self._card, "right": None, "full": False}


class Studio2Page(CelestialPage):
    """Sensor Studio 2 (second theme engine) inside Celestial; the editor is created on first visit."""
    TITLE = ("Sensor", "Studio 2"); SUBTITLE = "Visual widgets, gauges, graphs and HWiNFO sensors for each LCD."

    def __init__(self, window, controller):
        super().__init__(window, controller); self.editor = None; self.content.setMaximumWidth(16777215)

    def actions(self):
        return [button("HWiNFO Sensors", "thermo", slot=self.window.open_hwinfo_sensors)]

    def refresh(self):
        if self.editor is not None: return
        from ..studio2.editor import Studio2EditorPage
        live = lambda: self.window.monitor_service.poll() if hasattr(self.window, "monitor_service") else {}
        store = self.window._studio2_store() if hasattr(self.window, "_studio2_store") else None
        self.editor = Studio2EditorPage(self.window, store, live_value_provider=live); self.editor.setMinimumHeight(px(860))
        self.body.addWidget(self.editor, 1)


def build_pages(window, controller) -> dict:
    return {"studio2": Studio2Page(window, controller), "home": HomePage(window, controller), "media": MediaPage(window, controller), "themes": ThemesPage(window, controller), "profiles": ProfilesPage(window, controller),
            "monitor": MonitorPage(window, controller), "performance": PerformancePage(window, controller), "settings": SettingsPage(window, controller),
            "displays": DisplayControlsPage(window, controller), "diagnostics": DiagnosticsPage(window, controller), "devices": _devices_page(window, controller)}


def _devices_page(window, controller):
    from .devices import SupportedDevicesPage   # imports this module (CelestialPage)
    return SupportedDevicesPage(window, controller)
