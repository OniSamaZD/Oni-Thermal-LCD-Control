"""ONI Celestial window shell: navigation rail, shared artwork banner, Celestial page stack and window chrome.

The shell replaces the approved classic shell only while the "ONI Celestial" theme is active. The classic sidebar is
hidden (never destroyed) and the classic page stack is kept, untouched and hidden, inside the shell: the Celestial
pages call into its page objects (settings, diagnostics, monitor layouts), so every page has a Celestial layout.
Switching the theme only rebuilds widgets: LCD sessions, decoders and overlays keep running.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QButtonGroup, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton, QSizeGrip, QStackedWidget, QVBoxLayout, QWidget

from .motion import MOTION
from .kit import (tint, themed_pixmap, ACCENT_2, BAD, BORDER, CARD_FACE, GOOD, MUTED, SCALE, ArtLabel, BannerArt, NavButton, ResizeWatcher, TitleControls, WindowDrag, asset_path,
                  button, celestial_icon, label, px, scale_css, scale_for, stylesheet)


class CelestialRail(QFrame):
    """Navigation rail: brand, eleven destinations, artwork card and display connection status."""
    navigate = Signal(str)
    ITEMS = (("home", "Home", "Dashboard & Overview"), ("studio", "Display Studio", "Design • Edit • Create"), ("studio2", "Sensor Studio 2", "Widgets • Gauges • HWiNFO"),
             ("displays", "Display Controls", "Media • Output • FPS"), ("devices", "Supported Devices", "Models • Status • Rates"),
             ("media", "Media Library", "Images • Videos • GIFs"), ("themes", "Themes", "Browse • Import • Export"),
             ("profiles", "Profiles", "Layouts & Presets"), ("monitor", "Hardware Monitor", "CPU • GPU • RAM • Sensors"),
             ("performance", "Performance", "FPS • Usage • Frame Time"), ("settings", "Settings", "App • Devices • Options"))

    def __init__(self, version: str, parent=None):
        super().__init__(parent); self.setObjectName("celestialRail"); self.setProperty("cel", True); self.setProperty("celbg", True); self.setFixedWidth(px(250))
        root = QVBoxLayout(self); root.setContentsMargins(px(17), px(16), px(13), px(12)); root.setSpacing(px(6))
        self.brand = QWidget(); self.brand.setFixedHeight(px(140)); brand = QHBoxLayout(self.brand); brand.setContentsMargins(px(10), 0, 0, 0); brand.setSpacing(px(6))
        mask = QLabel(); logo = themed_pixmap((asset_path("logo-mask.png"))); mask.setPixmap(logo.scaledToHeight(px(120), Qt.SmoothTransformation)); mask.setFixedWidth(px(94)); mask.setAlignment(Qt.AlignTop); brand.addWidget(mask)
        words = QVBoxLayout(); words.setSpacing(0); words.setContentsMargins(0, 0, 0, 0)
        words.addWidget(label("ONI", 54, 800, ACCENT_2)); words.addWidget(label("THERMALRIGHT\nLCD CONTROL", 13, 500, "#ece6ff"))
        badge = label(f"{version} Studio", 12, 400, "white"); badge.setAlignment(Qt.AlignCenter); badge.setFixedHeight(px(24))
        badge.setStyleSheet(f"font-size: {px(12)}px; color: white; border: 1px solid {BORDER}; border-radius: {px(7)}px; padding: 0 {px(10)}px; background: {tint('#160d2e')};")
        words.addSpacing(px(8)); words.addWidget(badge, 0, Qt.AlignLeft); words.addStretch(1); brand.addLayout(words, 1)
        root.addWidget(self.brand); root.addSpacing(px(10))
        # Animated selection: one glow slides between destinations instead of each button switching its own background.
        self.glow = QFrame(self); self.glow.setObjectName("celNavGlow"); self.glow.setAttribute(Qt.WA_TransparentForMouseEvents); self.glow.hide()
        self._glow_anim = QPropertyAnimation(self.glow, b"geometry", self); self._glow_anim.setEasingCurve(QEasingCurve.OutCubic); self._current = None
        self.buttons: dict[str, NavButton] = {}; self.group = QButtonGroup(self); self.group.setExclusive(True)
        for key, title, subtitle in self.ITEMS:
            nav = NavButton(key, title, subtitle); self.group.addButton(nav); self.buttons[key] = nav; root.addWidget(nav)
            nav.clicked.connect(lambda _=False, k=key: self.navigate.emit(k))
        root.addStretch(1)
        self.art = ArtLabel("sidebar-card.png", radius=px(14), focus=CARD_FACE); self.art.setFixedHeight(px(156)); root.addWidget(self.art)
        status = QFrame(); status.setObjectName("celCard"); row = QHBoxLayout(status); row.setContentsMargins(px(12), px(8), px(8), px(8))
        texts = QVBoxLayout(); texts.setSpacing(0); self.status_title = label("", 13, 600, "white", rich=True); self.status_detail = label("Connected (0)", 12, 400, MUTED)
        texts.addWidget(self.status_title); texts.addWidget(self.status_detail); row.addLayout(texts, 1)
        self.settings_button = QPushButton(); self.settings_button.setObjectName("celFlat"); self.settings_button.setFixedSize(px(34), px(34)); self.settings_button.setIcon(celestial_icon("settings", px(18)))
        self.settings_button.setIconSize(QSize(px(18), px(18))); self.settings_button.setToolTip("Settings"); self.settings_button.clicked.connect(lambda: self.navigate.emit("settings")); row.addWidget(self.settings_button)
        root.addWidget(status)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # The artwork card yields to the navigation when the window is short, and below that the destinations become
        # one-line rows, so all ten stay reachable (e.g. 1280x800 with the taskbar).
        self.art.setVisible(self.height() >= px(1060))
        compact = self.height() < px(900)
        for nav in self.buttons.values(): nav.set_compact(compact)
        QTimer.singleShot(0, self, lambda: self._place_glow(animate=False))

    def _place_glow(self, animate: bool):
        nav = self.buttons.get(self._current) if self._current else None
        if nav is None or not nav.isVisible() or nav.geometry().isEmpty(): self.glow.hide(); return
        target = nav.geometry(); self.glow.lower()
        if animate and MOTION.ui_ms and self.glow.isVisible() and self.glow.geometry() != target:
            self._glow_anim.stop(); self._glow_anim.setDuration(MOTION.ui_ms); self._glow_anim.setStartValue(self.glow.geometry()); self._glow_anim.setEndValue(target); self._glow_anim.start()
        else: self._glow_anim.stop(); self.glow.setGeometry(target)
        self.glow.show()

    def set_current(self, key: str | None):
        self._current = key if key in self.buttons else None
        if key is None:
            self.group.setExclusive(False)
            for nav in self.buttons.values(): nav.setChecked(False)
            self.group.setExclusive(True); self.glow.hide(); return
        nav = self.buttons.get(key)
        if nav is not None and not nav.isChecked(): nav.setChecked(True)
        self._place_glow(animate=True)

    def set_connection(self, count: int):
        self.status_detail.setText(f"Connected ({count})" if count else "Not connected")
        self.status_title.setText(f"<span style='color:{GOOD if count else BAD}'>●</span>&nbsp; Thermalright LCD")


class Banner(QWidget):
    """Shared banner: the artwork layer plus the current page's banner content.

    full    (Home, Display Studio): 350 reference px; title card and right panel overlap the bottom of the artwork,
            exactly like the reference (the face stays above them).
    compact (other pages): 200 reference px; title on the left and page actions on the right, both clear of the face."""
    def __init__(self, parent=None):
        super().__init__(parent); self.setProperty("cel", True); self.art = BannerArt(px(190), self)
        self.overlay = QWidget(self); self.overlay.setAttribute(Qt.WA_TranslucentBackground); self.row = QHBoxLayout(); self.row.setSpacing(px(12))
        layout = QVBoxLayout(self.overlay); layout.setContentsMargins(px(4), 0, px(16), px(4)); layout.addStretch(1); layout.addLayout(self.row)
        self._held: list[QWidget] = []; self.full = True; self.inset = 0; self.setFixedHeight(px(350))

    def show_spec(self, spec: dict):
        for widget in self._held:
            self.row.removeWidget(widget); widget.hide(); widget.setParent(None)
        while self.row.count():
            item = self.row.takeAt(0)
            if item.widget() is not None: item.widget().deleteLater()
        self._held = []; self.full = bool(spec.get("full")); self.setFixedHeight(px(350) if self.full else px(200))
        self.setVisible(not spec.get("hidden"))   # the cinematic Home draws its own scrolling hero
        left, right = spec.get("title_card"), spec.get("right")
        if left is not None: self.row.addWidget(left, 0, Qt.AlignBottom); self._held.append(left); left.show()
        self.row.addStretch(1)
        if right is not None: self.row.addWidget(right, 0, Qt.AlignBottom); self._held.append(right); right.show()
        self.row.addSpacing(px(4)); self.art.compact = not self.full; self.art.update(); self._apply_margins()

    def set_inset(self, inset: int):
        """Align the banner content with the page content column (centred on very wide windows)."""
        if inset != self.inset: self.inset = inset; self.art.inset = inset; self.art.update(); self._apply_margins()

    def _apply_margins(self):
        self.overlay.layout().setContentsMargins((px(4) if self.full else px(28)) + self.inset, 0, px(16) + self.inset, px(4) if self.full else px(22))

    def resizeEvent(self, event):
        super().resizeEvent(event); self.art.setGeometry(0, 0, self.width(), self.height()); self.overlay.setGeometry(0, 0, self.width(), self.height())


class CelestialShell(QWidget):
    """Rail + (banner over a stack of Celestial pages)."""
    def __init__(self, window, version: str):
        super().__init__(); self.setObjectName("celestialShell"); self.setProperty("celbg", True); self.setAttribute(Qt.WA_StyledBackground, True)
        row = QHBoxLayout(self); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(0)
        self.rail = CelestialRail(version); row.addWidget(self.rail)
        column = QWidget(); column.setProperty("celbg", True); column.setAttribute(Qt.WA_StyledBackground, True); col = QVBoxLayout(column); col.setContentsMargins(0, 0, 0, 0); col.setSpacing(0); self.column = column
        self.banner = Banner(); col.addWidget(self.banner); self.stack = QStackedWidget(); col.addWidget(self.stack, 1); row.addWidget(column, 1)


_INTERACTIVE = ("QAbstractButton", "QComboBox", "QLineEdit", "QAbstractSlider", "QAbstractSpinBox", "QAbstractItemView", "QTextEdit", "QPlainTextEdit", "QScrollBar", "QTabBar")


def is_drag_surface(widget) -> bool:
    """True for the decorative title area (banner artwork, banner text, rail brand, cinematic hero): pressing there moves
    the window natively. Any control on the way up keeps normal client behaviour."""
    while widget is not None:
        if any(widget.inherits(name) for name in _INTERACTIVE): return False
        if widget.property("celDrag"): return True
        widget = widget.parentWidget()
    return False


class CelestialController:
    """Installs / removes the Celestial shell on a MainWindow and rebuilds it when the window changes scale bucket."""
    # Celestial page key -> classic page index (used for the classic stack's own navigation and the host page)
    CLASSIC_INDEX = {"home": 0, "media": 1, "themes": 2, "profiles": 3, "monitor": 4, "performance": 5, "settings": 6, "diagnostics": 7, "displays": 8}
    HOSTED: dict = {}   # every page is Celestial-native; the classic stack stays hidden (and intact) while Celestial is active
    NAV_PAGES = {"home": 0, "displays": 8, "devices": None, "media": 1, "themes": 2, "profiles": 3, "monitor": 4, "performance": 5, "settings": 6}

    def __init__(self, window):
        self.window = window; self.active = False; self.shell = None; self.pages = {}; self.current = "home"
        self.controls = None; self.grip = None; self.drag = None; self.watch = None; self._frameless_before = None; self.scale = 1.0; self.native = None
        self._was_maximized = None; self.transition = None
        self._rebuild = QTimer(); self._rebuild.setSingleShot(True); self._rebuild.setInterval(250); self._rebuild.timeout.connect(self._rebuild_if_needed)
        self._syncing = False; self._selected_display = ""

    # ---- current display (shared by Home, Display Controls and Supported Devices; survives scale rebuilds) -------------
    def selected_display(self) -> str:
        cards = getattr(self.window, "card_by_id", {})
        if self._selected_display in cards: return self._selected_display
        return next(iter(cards), "")

    def select_display(self, device_id: str):
        """Selecting a display is a UI choice only: it never starts, stops or re-sends LCD output."""
        if device_id in getattr(self.window, "card_by_id", {}): self._selected_display = device_id

    # ---- install / remove -----------------------------------------------------------------------------------------
    def activate(self):
        if self.active: return
        from .pages import CelestialHostPage, build_pages
        from .studio import CelestialStudio
        w = self.window; SCALE.value = self.scale = scale_for(w.width(), w.height())
        from .motion import resolve
        MOTION.mode = resolve(getattr(w.settings, "celestial_motion", ""))
        shell_layout = w.pages.parentWidget().layout(); self._pages_index = shell_layout.indexOf(w.pages)
        version = w.version_lbl.text() if hasattr(w, "version_lbl") else ""
        self.shell = CelestialShell(w, version); self.shell.setStyleSheet(stylesheet())
        self.studio = CelestialStudio(w); self._scale_inline_css(self.studio, self.studio.title_card, self.studio.target_panel)
        self.pages = build_pages(w, self); self.pages["studio"] = self.studio; self.host = CelestialHostPage(w)
        for key, page in self.pages.items(): self.shell.stack.addWidget(page)
        self.shell.stack.addWidget(self.host)
        w.sidebar.hide(); shell_layout.removeWidget(w.pages); self.host.adopt(w.pages)
        shell_layout.insertWidget(self._pages_index, self.shell, 1)
        w.celestial_rail = self.shell.rail; w.celestial_studio = self.studio; w.celestial_shell = self.shell
        self.shell.rail.navigate.connect(self.navigate); w.pages.currentChanged.connect(self._classic_page_changed)
        self.active = True; self._install_chrome(); self.shell.rail.set_connection(len(getattr(w, "cards", ())))
        self.navigate(self.current if self.current in self.pages or self.current in self.HOSTED else "home")

    def deactivate(self, *, keep_chrome: bool = False):
        if not self.active: return
        self._finish_transition(); w = self.window
        try: w.pages.currentChanged.disconnect(self._classic_page_changed)
        except (RuntimeError, TypeError): pass
        if not keep_chrome: self._remove_chrome()
        self.studio.release()
        for page in self.pages.values():
            if hasattr(page, "release"): page.release()
        shell_layout = self.shell.parentWidget().layout(); self.host.release_pages()
        shell_layout.removeWidget(self.shell); self.shell.hide()
        shell_layout.insertWidget(self._pages_index, w.pages, 1); w.pages.show(); w.sidebar.show()
        self.shell.deleteLater(); self.shell = None; self.pages = {}; self.active = False
        for name in ("celestial_rail", "celestial_studio", "celestial_shell"):
            if hasattr(w, name): delattr(w, name)
        if not keep_chrome:
            # Land on the classic equivalent of the Celestial page that was open (Display Studio -> the classic editor).
            target = 2 if self.current == "studio" else self.CLASSIC_INDEX.get(self.current, 0)
            if self.current == "studio": w.sensor_theme_workspace.stack.setCurrentWidget(w.sensor_theme_editor)
            if w.pages.currentWidget() is w.sensor_theme_workspace and target != 2: w.pages.setCurrentIndex(target)   # already left in Celestial: no second prompt
            w.select_page(target, open_dialog=False)

    def reload(self):
        """Rebuild the Celestial widgets in place (e.g. after the motion mode changed); LCD output is untouched."""
        if not self.active: return
        w = self.window; w.setUpdatesEnabled(False)
        try: current = self.current; self.deactivate(keep_chrome=True); self._remove_chrome_widgets(); self.current = current; self.activate()
        finally: w.setUpdatesEnabled(True)

    def _scale_inline_css(self, *roots):
        """The Studio's inline stylesheets are written in reference pixels: convert them once at build time."""
        for root in roots:
            for widget in [root, *root.findChildren(QWidget)]:
                css = widget.styleSheet()
                if "px" in css: widget.setStyleSheet(scale_css(css))

    # ---- responsive rebuild ---------------------------------------------------------------------------------------
    def _align_banner(self):
        if self.shell is None: return
        page = self.shell.stack.currentWidget(); inset = page.banner_inset() if hasattr(page, "banner_inset") else 0
        self.shell.banner.set_inset(inset)

    def _window_resized(self):
        self.place_chrome(); QTimer.singleShot(0, self._align_banner); QTimer.singleShot(0, self._place_layout_tip)
        try: maximized = self.window.isMaximized()
        except RuntimeError: return
        state_changed = self._was_maximized is not None and maximized != self._was_maximized; self._was_maximized = maximized
        if state_changed and self.controls is not None: self.controls.sync()   # maximize <-> restore icon follows the window at once
        if self.active and scale_for(self.window.width(), self.window.height()) != self.scale:
            # Maximize / restore is one step: rebuild for the new scale right away (no 250 ms with the old layout
            # stretched to the new size). Free resizing is debounced as before.
            if state_changed: self._rebuild.stop(); QTimer.singleShot(0, self._rebuild_if_needed)
            else: self._rebuild.start()

    def _rebuild_if_needed(self):
        if not self.active or scale_for(self.window.width(), self.window.height()) == self.scale: return
        w = self.window; w.setUpdatesEnabled(False)   # one repaint of the finished layout, no half-built frames
        try:
            current = self.current; self.deactivate(keep_chrome=True); self._remove_chrome_widgets(); self.current = current; self.activate()
            if self.current == "studio" and self.studio is not None and w.isVisible(): self.studio.ensure_borrowed()   # the new shell may not have received its show event yet
        finally: w.setUpdatesEnabled(True)

    # ---- navigation -----------------------------------------------------------------------------------------------
    def navigate(self, key: str):
        if not self.active: return
        w = self.window
        if key in self.HOSTED:
            title, subtitle = self.HOSTED[key]; self.host.set_title(title, subtitle)
            self._syncing = True
            try: w.select_page(self.CLASSIC_INDEX[key], open_dialog=False)
            finally: self._syncing = False
            self._show(key, self.host); return
        page = self.pages.get(key)
        if page is None: return
        self._show(key, page)

    ORDER = ("home", "studio", "studio2", "displays", "devices", "media", "themes", "profiles", "monitor", "performance", "settings", "diagnostics")

    def _show(self, key, page):
        previous = self.current; stack = self.shell.stack; changing = stack.currentWidget() is not page
        overlay = self._snapshot() if changing and MOTION.transition_ms and self.shell.isVisible() and self.window.isVisible() else None
        self.current = key
        if changing: stack.setCurrentWidget(page)
        self.shell.banner.show_spec(page.banner_spec()); self._align_banner()
        self.shell.rail.set_current(key if key in self.shell.rail.buttons else None)
        if self.controls is not None: self.controls.raise_()
        if page is self.studio and page.isVisible(): page.ensure_borrowed()
        if overlay is not None:
            order = self.ORDER; forward = (order.index(key) if key in order else 0) >= (order.index(previous) if previous in order else 0)
            self._play_transition(overlay, 1 if forward else -1)

    # ---- page transitions: the previous page fades (and drifts) away over the new one; no widget is rebuilt -----------
    def _snapshot(self):
        self._finish_transition()
        column = self.shell.column
        try: pixmap = column.grab()
        except RuntimeError: return None
        overlay = QLabel(column); overlay.setAttribute(Qt.WA_TransparentForMouseEvents); overlay.setPixmap(pixmap); overlay.setGeometry(column.rect()); overlay.show(); overlay.raise_()
        return overlay

    def _play_transition(self, overlay, direction):
        effect = QGraphicsOpacityEffect(overlay); overlay.setGraphicsEffect(effect)
        animation = QVariantAnimation(overlay); animation.setDuration(MOTION.transition_ms); animation.setStartValue(0.0); animation.setEndValue(1.0); animation.setEasingCurve(QEasingCurve.OutCubic)
        slide = px(MOTION.slide)
        def step(t):
            effect.setOpacity(1.0 - float(t))
            if slide: overlay.move(round(-direction * slide * float(t)), 0)
        animation.valueChanged.connect(step); animation.finished.connect(self._finish_transition)
        self.transition = (overlay, animation); animation.start()

    def _finish_transition(self):
        current, self.transition = self.transition, None
        if current is None: return
        overlay, animation = current
        try: animation.stop(); overlay.hide(); overlay.deleteLater()
        except RuntimeError: pass

    def _classic_page_changed(self, index):
        """The classic stack still drives some flows (e.g. 'New Project' opens the editor): mirror them here."""
        if self._syncing or not self.active: return
        w = self.window
        if index == 2 and w.sensor_theme_workspace.stack.currentWidget() is w.sensor_theme_editor: self.navigate("studio"); return
        key = next((k for k, v in self.CLASSIC_INDEX.items() if v == index), None)
        if key is not None: self.navigate(key)

    # ---- frameless window chrome ----------------------------------------------------------------------------------
    def _install_chrome(self):
        w = self.window; central = w.centralWidget()
        if self._frameless_before is None:
            self._frameless_before = bool(w.windowFlags() & Qt.FramelessWindowHint)
            if not self._frameless_before:
                visible = w.isVisible(); maximized = w.isMaximized(); geometry = w.geometry()
                w.setWindowFlag(Qt.FramelessWindowHint, True)
                if visible: (w.showMaximized() if maximized else (w.setGeometry(geometry), w.show()))
        self.drag = WindowDrag(w)
        for widget in (self.shell.rail.brand, self.shell.banner.art, self.shell.banner.overlay): widget.installEventFilter(self.drag)
        for widget in (self.shell.rail.brand, self.shell.banner): widget.setProperty("celDrag", True)
        self.controls = TitleControls(w, central, lambda: self.navigate("diagnostics")); self.controls.setStyleSheet(stylesheet()); self.controls.setProperty("celDrag", True)   # gaps between the window buttons move the window
        if self.native is None:
            from .winframe import NativeFrame
            native = NativeFrame(w, is_drag_surface, lambda: self.controls.maximize if self.controls is not None else None)
            if native.attach(): self.native = native
        self.drag.native = self.native is not None
        self.grip = QSizeGrip(central); self.grip.setFixedSize(px(16), px(16)); self.grip.setToolTip("Resize")
        if self.watch is None: self.watch = ResizeWatcher(self._window_resized); central.installEventFilter(self.watch)
        self.place_chrome(); self.controls.show(); self.grip.show(); self.controls.raise_(); self.grip.raise_()

    def _remove_chrome_widgets(self):
        for item in (self.controls, self.grip):
            if item is not None: item.hide(); item.deleteLater()
        self.controls = self.grip = None
        if self.drag is not None: self.drag.deleteLater(); self.drag = None
        if self.native is not None and self.drag is None: pass   # the native frame filter survives scale rebuilds

    def _remove_chrome(self):
        w = self.window; central = w.centralWidget()
        if self.native is not None: self.native.detach(); self.native = None
        if self.watch is not None: central.removeEventFilter(self.watch); self.watch = None
        self._remove_chrome_widgets()
        if self._frameless_before is False:
            visible = w.isVisible(); maximized = w.isMaximized(); geometry = w.geometry()
            w.setWindowFlag(Qt.FramelessWindowHint, False)
            if visible: (w.showMaximized() if maximized else (w.setGeometry(geometry), w.show()))
        self._frameless_before = None

    def place_chrome(self):
        try: central = self.window.centralWidget()
        except RuntimeError: return
        if central is None: return
        left, top, right, bottom = self._taskbar_insets()
        if self.shell is not None:
            m = self.shell.contentsMargins()
            if (m.left(), m.top(), m.right(), m.bottom()) != (left, top, right, bottom): self.shell.setContentsMargins(left, top, right, bottom)
        if self.controls is not None: self.controls.move(central.width() - right - self.controls.width() - px(10), top + px(8)); self.controls.raise_()
        if self.grip is not None: self.grip.move(central.width() - right - self.grip.width(), central.height() - bottom - self.grip.height()); self.grip.raise_()
        self._place_layout_tip()

    def _taskbar_insets(self):
        """A frameless window maximized by Windows covers the whole monitor, including the taskbar, which then hides
        the status bar. While maximized (not full screen), keep the content inside the screen's available area."""
        try:
            w = self.window
            if not w.isMaximized() or w.isFullScreen() or w.screen() is None: return 0, 0, 0, 0
            g = w.geometry(); a = w.screen().availableGeometry()
        except RuntimeError: return 0, 0, 0, 0
        return max(0, a.left() - g.left()), max(0, a.top() - g.top()), max(0, g.right() - a.right()), max(0, g.bottom() - a.bottom())

    def _place_layout_tip(self):
        """The classic "use Oni maximized" tip is pinned to the window's top-right corner, where the Celestial frameless
        window keeps its own minimize/maximize/close buttons: move it just below them so they stay clickable."""
        try: tip = getattr(self.window, "layout_tip", None)
        except RuntimeError: return
        if not self.active or tip is None or not tip.isVisible() or self.controls is None: return
        bottom = self.controls.mapTo(self.window, self.controls.rect().bottomLeft()).y()
        tip.move(tip.x(), bottom + px(8)); tip.raise_()

    def sync_chrome(self):
        if self.controls is not None: self.controls.sync()
