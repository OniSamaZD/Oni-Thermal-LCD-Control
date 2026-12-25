"""ONI Celestial "Supported Devices" page.

A Celestial-native view of the displays ONI supports. It owns no device data: models come from the existing catalog
(`devices.catalog.catalog_models`, the same rows the classic Supported Displays dialog uses), live state from the
window's discovery lifecycle (`MainWindow._supported_display_live_states` + `supported_displays.catalog_live_states`),
geometry/transport from the device registry (`devices.registry.DEVICES`), and frame rates from `fps_profiles`.

Only physically verified models are presented as supported. Anything else that discovery reports is shown as
"detected, not verified" with output disabled. Opening the page, refreshing, selecting a display or jumping to its
Display Controls never starts, stops or re-sends LCD output.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QLineF, QPoint, QRect, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from .. import fps_profiles
from ..devices.catalog import catalog_models
from ..devices.registry import DEVICES
from ..supported_displays import catalog_live_states, filter_catalog_states, match_catalog_model
from .kit import tint, tc, ACCENT_HI, BORDER, FAINT, GOOD, MUTED, WARN, IconTile, ResizeWatcher, button, label, panel, px, section_header
from .pages import CelestialPage, _empty

QUALITIES = ("Quality", "Balanced", "Performance", "Extreme FPS")
TRANSPORT_NAMES = {"winusb": "WinUSB", "windows-hid": "HID", "hid": "HID", "scsi": "SCSI", "serial": "Serial"}


def verified_models():
    """Catalog rows ONI presents as supported: physically verified models with a registered device definition."""
    return tuple(model for model in catalog_models() if model.status == "Verified" and any(identifier in DEVICES for identifier in model.identifiers))


def device_id_for(model) -> str:
    return next(identifier for identifier in model.identifiers if identifier in DEVICES)


def transport_name(definition) -> str:
    return TRANSPORT_NAMES.get(definition.backend, definition.backend.upper())


def screen_size_text(definition) -> str:
    inches = definition.physical_diagonal_inches
    return f"{inches:.2f}″" if inches else "Unknown size"


def feature_list(definition) -> list[str]:
    """Only features the output pipeline implements for every registered (verified) display."""
    features = ["Photo", "Video", "Animated GIF", "Sensor themes", "Sensor + Media overlay", "Display Studio projects", "Restore on restart"]
    features.append("Hardware brightness" if definition.brightness_support == "hardware" else "Software brightness")
    if definition.frame_ack_required: features.append("Per-frame ACK")
    return features


def fps_rows(device_id: str) -> list[tuple[str, list[str], float]]:
    """Verified frame-rate presets per quality profile; profiles with identical results are merged into one row."""
    rows: list[tuple[list[str], list[str], float]] = []
    for quality in QUALITIES:
        ceiling = fps_profiles.measured_ceiling(device_id, quality)
        if ceiling is None: continue
        presets = [choice.label.replace(" FPS", "") for choice in fps_profiles.choices(device_id, quality) if choice.verified and choice.label != fps_profiles.AUTO_LABEL]
        for row in rows:
            if row[1] == presets and abs(row[2] - ceiling) < .05: row[0].append(quality); break
        else: rows.append(([quality], presets, ceiling))
    return [("All quality profiles" if len(names) == len(QUALITIES) else " · ".join(names), presets, ceiling) for names, presets, ceiling in rows]


class FlowLayout(QLayout):
    """Wrapping row of small widgets (feature and frame-rate pills)."""
    def __init__(self, spacing: int):
        super().__init__(); self._items = []; self._spacing = spacing; self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item): self._items.append(item)
    def count(self): return len(self._items)
    def itemAt(self, index): return self._items[index] if 0 <= index < len(self._items) else None
    def takeAt(self, index): return self._items.pop(index) if 0 <= index < len(self._items) else None
    def expandingDirections(self): return Qt.Orientations(0)
    def hasHeightForWidth(self): return True
    def heightForWidth(self, width): return self._arrange(QRect(0, 0, width, 0), apply=False)
    def setGeometry(self, rect): super().setGeometry(rect); self._arrange(rect, apply=True)
    def sizeHint(self): return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items: size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, rect, apply):
        x, y, line = rect.x(), rect.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            if x + hint.width() > rect.right() + 1 and line > 0: x = rect.x(); y += line + self._spacing; line = 0
            if apply: item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._spacing; line = max(line, hint.height())
        return y + line - rect.y()


def pill(text: str, strong: bool = False) -> QWidget:
    """Small rounded tag. Styled by the Celestial stylesheet (QLabel#celPill / #celPillStrong), not a per-widget style
    sheet: dozens of per-widget style sheets made every global theme repolish noticeably slower."""
    widget = QLabel(text); widget.setObjectName("celPillStrong" if strong else "celPill"); return widget


class ScreenArt(QWidget):
    """The LCD drawn at its real aspect ratio: live output when the panel is active, otherwise a soft violet glass."""
    def __init__(self, resolution: tuple[int, int], parent=None):
        super().__init__(parent); self.resolution = resolution; self.connected = False; self.selected = False; self.frame: QPixmap | None = None
        self.setMinimumHeight(px(120)); self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed); self.setFixedHeight(px(150))

    def set_state(self, connected: bool, selected: bool, frame: QPixmap | None):
        if (connected, selected, frame) != (self.connected, self.selected, self.frame): self.connected = connected; self.selected = selected; self.frame = frame; self.update()

    def screen_rect(self) -> QRectF:
        area = QRectF(self.rect()).adjusted(px(14), px(14), -px(14), -px(26)); aspect = self.resolution[0] / max(1, self.resolution[1])
        width = min(area.width(), area.height() * aspect); height = width / aspect
        return QRectF(area.center().x() - width / 2, area.center().y() - height / 2, width, height)

    def paintEvent(self, _event):
        painter = QPainter(self); painter.setRenderHint(QPainter.Antialiasing); painter.setRenderHint(QPainter.SmoothPixmapTransform)
        screen = self.screen_rect(); radius = px(8)
        if self.connected:   # soft glow behind a live panel
            glow = QRadialGradient(screen.center(), max(screen.width(), screen.height()) * .62); glow.setColorAt(0, tc(168, 85, 247, 95 if self.selected else 60)); glow.setColorAt(1, tc(168, 85, 247, 0))
            painter.fillRect(self.rect(), glow)
        bezel = screen.adjusted(-px(5), -px(5), px(5), px(5)); painter.setPen(QPen(QColor(ACCENT_HI if self.selected else BORDER), 1.2)); painter.setBrush(QColor(tint("#0a0616"))); painter.drawRoundedRect(bezel, radius + px(3), radius + px(3))
        clip = QPainterPath(); clip.addRoundedRect(screen, radius, radius); painter.setClipPath(clip)
        if self.frame is not None and not self.frame.isNull():
            painter.drawPixmap(screen.toRect(), self.frame)
        else:
            glass = QLinearGradient(screen.topLeft(), screen.bottomRight())
            glass.setColorAt(0, QColor(tint("#2e1065" if self.connected else "#1a1230"))); glass.setColorAt(.55, QColor(tint("#4c1d95" if self.connected else "#201634"))); glass.setColorAt(1, QColor(tint("#130a2a")))
            painter.fillRect(screen, glass); painter.setPen(QPen(tc(255, 255, 255, 18), 1))
            step = max(px(18), screen.height() / 5)
            y = screen.top() + step
            while y < screen.bottom(): painter.drawLine(QLineF(screen.left(), y, screen.right(), y)); y += step
            painter.setPen(tc(255, 255, 255, 170 if self.connected else 90)); font = painter.font(); font.setPixelSize(px(15)); font.setWeight(QFont.DemiBold); painter.setFont(font)
            painter.drawText(screen, Qt.AlignCenter, f"{self.resolution[0]} × {self.resolution[1]}")
        painter.setClipping(False)
        sheen = QLinearGradient(screen.topLeft(), screen.bottomLeft()); sheen.setColorAt(0, tc(255, 255, 255, 26)); sheen.setColorAt(.4, tc(255, 255, 255, 0))
        painter.setPen(Qt.NoPen); painter.setBrush(sheen); painter.drawRoundedRect(screen, radius, radius)
        stand = QRectF(screen.center().x() - px(28), bezel.bottom() + px(6), px(56), px(4)); painter.setBrush(QColor(BORDER)); painter.drawRoundedRect(stand, px(2), px(2)); painter.end()


class StatusDot(QWidget):
    """Status light; a connected display breathes gently (animated only while visible)."""
    def __init__(self, parent=None):
        super().__init__(parent); self.color = QColor(FAINT); self.live = False; self.phase = 0.0; self.setFixedSize(px(18), px(18))
        self.anim = QVariantAnimation(self); self.anim.setStartValue(0.0); self.anim.setEndValue(1.0); self.anim.setDuration(2200); self.anim.setLoopCount(-1)
        self.anim.setEasingCurve(QEasingCurve.InOutSine); self.anim.valueChanged.connect(self._tick)

    def set_state(self, color: str, live: bool):
        self.color = QColor(color); self.live = live; self._sync(); self.update()

    def _tick(self, value): self.phase = float(value); self.update()

    def _sync(self):
        if self.live and self.isVisible():
            if self.anim.state() != QVariantAnimation.Running: self.anim.start()
        else: self.anim.stop(); self.phase = 0.0

    def showEvent(self, event): super().showEvent(event); self._sync()
    def hideEvent(self, event): self.anim.stop(); super().hideEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self); painter.setRenderHint(QPainter.Antialiasing); c = QRectF(self.rect()).center(); r = self.width() / 2
        if self.live:
            pulse = abs(self.phase - .5) * 2; halo = QColor(self.color); halo.setAlpha(int(40 + 70 * (1 - pulse)))
            painter.setPen(Qt.NoPen); painter.setBrush(halo); painter.drawEllipse(c, r * (.62 + .36 * (1 - pulse)), r * (.62 + .36 * (1 - pulse)))
        painter.setPen(Qt.NoPen); painter.setBrush(self.color); painter.drawEllipse(c, r * .38, r * .38); painter.end()


class DeviceCard(QFrame):
    """One supported model: artwork, live status, specification, verified frame rates, features and actions."""
    def __init__(self, page, model):
        super().__init__(); self.page = page; self.model = model; self.device_id = device_id_for(model); self.definition = DEVICES[self.device_id]
        self.setObjectName("celDevice"); self.setAttribute(Qt.WA_StyledBackground, True); self._layout_mode = None; self._signature = None
        d = self.definition; resolution = d.encoded_size
        self.art = ScreenArt(resolution)
        self.dot = StatusDot(); self.status = label("", 13, 700, MUTED); self.status_detail = label("", 12, 400, MUTED, wrap=True)
        self.selected_badge = pill("Selected", strong=True); self.selected_badge.hide()
        name = model.model.replace(" LCD", "").replace("LCD ", "").strip(); name += "″" if name[-1:].isdigit() else ""
        self.title = label(f"{model.manufacturer} {name}", 19, 700, "white", wrap=True)
        self.subtitle = label(f"{screen_size_text(d)} · {resolution[0]} × {resolution[1]} · Physically verified", 13, 400, MUTED, wrap=True)
        # specification
        self.spec = QGridLayout(); self.spec.setHorizontalSpacing(px(18)); self.spec.setVerticalSpacing(px(8)); self.spec_values = {}
        for row, (key, name) in enumerate((("size", "Screen size"), ("resolution", "Native resolution"), ("connection", "Connection"), ("usb", "USB VID:PID"),
                                           ("output", "Current output"), ("firmware", "Firmware"))):
            caption = label(name.upper(), 10, 700, FAINT); value = label("", 14, 600, "white", wrap=True); self.spec_values[key] = (caption, value)
        self.spec_values["size"][1].setText(screen_size_text(d)); self.spec_values["resolution"][1].setText(f"{resolution[0]} × {resolution[1]} px")
        self.spec_values["usb"][1].setText(f"{self.device_id}  ·  verified")
        # frame rates
        self.fps_box = QVBoxLayout(); self.fps_box.setSpacing(px(8))
        for profile, presets, ceiling in fps_rows(self.device_id):
            head = QHBoxLayout(); head.setSpacing(px(8)); head.addWidget(label(profile, 12, 600, "#ddd3fb")); head.addStretch(1); head.addWidget(label(f"max ~{ceiling:.1f} FPS measured", 12, 500, MUTED)); self.fps_box.addLayout(head)
            flow = FlowLayout(px(6))
            for value in presets: flow.addWidget(pill(f"{value} FPS"))
            holder = QWidget(); holder.setLayout(flow); self.fps_box.addWidget(holder)
        evidence = label(fps_profiles.EVIDENCE.get(self.device_id, ""), 11, 400, FAINT, wrap=True); self.fps_box.addWidget(evidence)
        # features
        self.features = QWidget(); flow = FlowLayout(px(6)); self.features.setLayout(flow)
        for feature in feature_list(d): flow.addWidget(pill(feature))
        # actions
        self.select_button = button("Select", "check", kind="celPrimary", slot=lambda: page.select(self.device_id))
        self.controls_button = button("Display Controls", "sliders", slot=lambda: page.open_controls(self.device_id))
        self.root = QGridLayout(self); self.root.setContentsMargins(px(18), px(16), px(18), px(18)); self.root.setHorizontalSpacing(px(22)); self.root.setVerticalSpacing(px(12))
        self._head = QWidget(); head = QHBoxLayout(self._head); head.setContentsMargins(0, 0, 0, 0); head.setSpacing(px(12)); head.addWidget(IconTile("monitor-screen", px(44)), 0, Qt.AlignTop)
        names = QVBoxLayout(); names.setSpacing(px(2)); names.addWidget(self.title); names.addWidget(self.subtitle); head.addLayout(names, 1); head.addWidget(self.selected_badge, 0, Qt.AlignTop)
        self._state = QWidget(); state = QHBoxLayout(self._state); state.setContentsMargins(0, 0, 0, 0); state.setSpacing(px(8)); state.addWidget(self.dot, 0, Qt.AlignTop); texts = QVBoxLayout(); texts.setSpacing(0)
        texts.addWidget(self.status); texts.addWidget(self.status_detail); state.addLayout(texts, 1)
        self._actions = QWidget(); actions = QHBoxLayout(self._actions); actions.setContentsMargins(0, 0, 0, 0); actions.setSpacing(px(10)); actions.addWidget(self.select_button); actions.addWidget(self.controls_button); actions.addStretch(1)
        self._specs = QWidget(); self._specs.setLayout(self.spec)
        self._fps = QWidget(); fps_layout = QVBoxLayout(self._fps); fps_layout.setContentsMargins(0, 0, 0, 0); fps_layout.setSpacing(px(8)); fps_layout.addWidget(label("VERIFIED FRAME RATES", 10, 700, FAINT)); fps_layout.addLayout(self.fps_box)
        self._feat = QWidget(); feat_layout = QVBoxLayout(self._feat); feat_layout.setContentsMargins(0, 0, 0, 0); feat_layout.setSpacing(px(8)); feat_layout.addWidget(label("SUPPORTED FEATURES", 10, 700, FAINT)); feat_layout.addWidget(self.features)
        self.arrange(False)

    def arrange(self, side_by_side: bool):
        """Side by side: artwork, status and actions on the left; specification, frame rates and features on the right.
        Stacked (narrow windows): one column. Columns are rebuilt from the same widgets, never duplicated."""
        if side_by_side == self._layout_mode: return
        self._layout_mode = side_by_side
        while self.root.count(): self.root.takeAt(0)
        for column in range(2): self.root.setColumnStretch(column, 0)
        self._place_specs(3 if side_by_side else 2)
        old = getattr(self, "_columns", [])
        if side_by_side:
            groups = ((self.art, self._state, self._actions), (self._specs, self._fps, self._feat))
        else:
            groups = ((self.art, self._state, self._specs, self._fps, self._feat, self._actions),)
        self._columns = []
        for widgets in groups:
            column = QWidget(); layout = QVBoxLayout(column); layout.setContentsMargins(0, 0, 0, 0); layout.setSpacing(px(16))
            for widget in widgets: layout.addWidget(widget)
            layout.addStretch(1); self._columns.append(column)
        for column in old: column.deleteLater()
        self.root.addWidget(self._head, 0, 0, 1, len(self._columns))
        for index, column in enumerate(self._columns): self.root.addWidget(column, 1, index)
        if side_by_side: self.art.setMinimumWidth(px(380)); self.root.setColumnStretch(0, 4); self.root.setColumnStretch(1, 6)
        else: self.art.setMinimumWidth(0); self.root.setColumnStretch(0, 1)
        self.root.setRowStretch(1, 1)

    def _place_specs(self, columns: int):
        while self.spec.count(): self.spec.takeAt(0)
        visible = [key for key in ("size", "resolution", "connection", "usb", "output", "firmware") if key != "firmware" or self.spec_values[key][1].text()]
        for index, key in enumerate(visible):
            caption, value = self.spec_values[key]; row, column = divmod(index, columns)
            self.spec.addWidget(caption, row * 2, column); self.spec.addWidget(value, row * 2 + 1, column); caption.show(); value.show()
        for key in set(self.spec_values) - set(visible):
            for widget in self.spec_values[key]: widget.hide()
        for column in range(3): self.spec.setColumnStretch(column, 1 if column < columns else 0)

    def update_state(self, state, selected: bool):
        """state: CatalogDisplayState for this model. Reads card state only; never changes output."""
        card = self.page.window.card_by_id.get(self.device_id) if state.connected else None
        mode = card.output_ownership.lease().mode.value.replace("_", " ").title() if card is not None else "—"
        sending = bool(card is not None and card.hardware_sender.enabled)
        frame = None
        if card is not None and state.active:
            source = getattr(card, "_preview_source_image", None)
            if source is None or source.isNull():
                pixmap = card.preview.pixmap(); source = pixmap if pixmap is not None and not pixmap.isNull() else None
            if source is not None:
                screen = self.art.screen_rect().size().toSize()
                scaled = source.scaled(screen, Qt.IgnoreAspectRatio, Qt.SmoothTransformation); frame = scaled if isinstance(scaled, QPixmap) else QPixmap.fromImage(scaled)
        still = card is not None and getattr(card.media_kind, "value", "").lower() == "photo" and mode == "Media"
        if state.connected and state.active: text, color, detail = "Connected · output active", GOOD, (f"{mode} · still image, panel refreshed every ~2 s" if still else f"{mode} · {card.actual_fps():.1f} FPS on the panel") if card is not None else mode
        elif state.connected: text, color, detail = "Connected", GOOD if sending else WARN, ("Ready — nothing is sent until you choose output" if sending else "Detected · output locked by the safety gate")
        else: text, color, detail = "Disconnected", FAINT, "Not detected on USB. Connect the display, then scan again."
        signature = (text, color, detail, mode, selected, state.connected)
        if signature != self._signature:
            self._signature = signature
            self.status.setText(text); self.status.setStyleSheet(f"font-size: {px(13)}px; font-weight: 700; color: {color}; background: transparent;"); self.status_detail.setText(detail)
            self.dot.set_state(color, state.connected)
            self.spec_values["connection"][1].setText(f"{transport_name(self.definition)}  ·  {'detected' if state.connected else 'expected'}")
            self.spec_values["output"][1].setText(mode if state.connected else "Not connected")
            self.selected_badge.setVisible(selected); self.setProperty("selected", selected); self.setProperty("offline", not state.connected)
            self.style().unpolish(self); self.style().polish(self)
            self.select_button.setEnabled(state.connected and not selected); self.select_button.setText("Selected" if selected else "Select")
            self.select_button.setToolTip("This display is selected" if selected else ("Select this display (no content is sent)" if state.connected else "Connect the display to select it"))
            self.controls_button.setEnabled(state.connected); self.controls_button.setToolTip("Open this display's controls" if state.connected else "Available when the display is connected")
        self.art.set_state(state.connected, selected, frame)


class UnverifiedCard(QFrame):
    """A USB display discovery reported that is not a verified model: shown, never offered for output."""
    def __init__(self, item):
        super().__init__(); self.setObjectName("celDevice"); self.setProperty("offline", True); self.setAttribute(Qt.WA_StyledBackground, True)
        row = QHBoxLayout(self); row.setContentsMargins(px(18), px(14), px(18), px(14)); row.setSpacing(px(14)); row.addWidget(IconTile("monitor", px(40)), 0, Qt.AlignTop)
        texts = QVBoxLayout(); texts.setSpacing(px(3)); name = item.model or "Unrecognized USB display"
        texts.addWidget(label(f"{name} — detected, not verified", 15, 700, "white", wrap=True))
        texts.addWidget(label(f"Identifier {item.device_id}" + (" · connected" if item.connected else " · not connected"), 12, 500, MUTED, wrap=True))
        texts.addWidget(label("ONI keeps output disabled for displays that have not been physically verified. Use “Help Add My Display” below to share a privacy-safe report.", 12, 400, FAINT, wrap=True))
        row.addLayout(texts, 1); badge = pill("Unsupported"); row.addWidget(badge, 0, Qt.AlignTop)


STATUSES = ("All", "Verified", "Experimental", "Unsupported / Incomplete")


def catalog_details(state) -> str:
    """The same facts the classic Supported Displays dialog shows for a catalog row, read from the same backend."""
    from ..community_activation import RuntimeEligibility, capability_for_model
    from ..physical_display import geometry_status_text, profile_for_catalog_model
    model = state.model
    resolutions = ", ".join(f"{w} × {h}" for w, h in model.resolutions) or "Model dependent"
    ids = ", ".join(model.identifiers) or "Model-specific identity"
    live = "Active · connected" if state.active else "Connected" if state.connected else "Not currently detected"
    capability = capability_for_model(model.key); eligibility = capability.eligibility if capability else RuntimeEligibility.UNSUPPORTED
    runtime = ("Verified runtime" if eligibility is RuntimeEligibility.VERIFIED else "Experimental available — explicit confirmation required" if eligibility is RuntimeEligibility.EXPERIMENTAL_OPT_IN
               else "Catalog only — output unavailable" if eligibility is RuntimeEligibility.CATALOG_ONLY else "Unsupported — output unavailable")
    profile = profile_for_catalog_model(model)
    explanation = ("Physically validated by the ONI project." if model.status == "Verified" else
                   "End-to-end display output is implemented, but this physical model has not yet been validated by the ONI project." if model.status == "Experimental" else
                   "Output support is currently incomplete for this device. ONI will not send display frames until a safe implementation is available.")
    rows = [("Status", f"{model.status} · {live}"), ("Manufacturer", model.manufacturer)]
    if model.family_level or model.family != model.model: rows.append(("Device family", model.family))
    rows += [("Resolution / render sizes", resolutions), ("Physical screen size", geometry_status_text(profile))]
    if profile.excluded_rows: rows.append(("Excluded render rows", str(profile.excluded_rows)))
    rows += [("Connection / protocol", model.connection_type), ("VID:PID / identifiers", ids), ("Runtime capability", runtime)]
    if capability: rows.append(("Identification", capability.discriminator))
    notes = model.notes.strip(); tail = explanation if not notes or notes.casefold() == explanation.casefold() else explanation + "\n\n" + notes
    return "\n\n".join(f"{name.upper()}\n{value}" for name, value in rows) + "\n\n" + tail


class CatalogBrowser(QFrame):
    """Every model in ONI's support catalog (verified, experimental and incomplete), searchable like the classic
    Supported Displays dialog, plus its tools: Help Add My Display (safe scan + privacy-safe report) and
    Add / Connect Display (discovery list with the explicit Experimental activation). Owns no device data."""
    def __init__(self, page):
        super().__init__(); self.page = page; self.setObjectName("celPanel"); self._rows = (); self._signature = None
        layout = QVBoxLayout(self); layout.setContentsMargins(px(18), px(16), px(18), px(16)); layout.setSpacing(px(12))
        self.help_button = button("Help Add My Display", "plus", kind="celPrimary", slot=self.help_add, tip="Safely scan a USB display and create a privacy-safe support package")
        self.connect_button = button("Add / Connect Display", "monitor", slot=self.add_connect, tip="Detected displays, scan, and explicit activation of Experimental displays")
        layout.addLayout(section_header("All Known Models", self.connect_button, self.help_button, icon="monitor"))
        self.summary = label("", 12, 500, MUTED, wrap=True); layout.addWidget(self.summary)
        filters = QHBoxLayout(); filters.setSpacing(px(10))
        self.search = QLineEdit(); self.search.setPlaceholderText("Search model, manufacturer, VID:PID or protocol…"); self.search.setClearButtonEnabled(True)
        self.status_filter = QComboBox(); self.status_filter.addItems(STATUSES)
        self.brand_filter = QComboBox(); self.brand_filter.addItem("All manufacturers")
        self.connected_only = QCheckBox("Connected only")
        filters.addWidget(self.search, 1); filters.addWidget(self.status_filter); filters.addWidget(self.brand_filter); filters.addWidget(self.connected_only); layout.addLayout(filters)
        body = QHBoxLayout(); body.setSpacing(px(14))
        self.list = QListWidget(); self.list.setObjectName("celList"); self.list.setWordWrap(True); self.list.setMinimumHeight(px(380)); self.list.setMinimumWidth(px(300))
        font = QFont(self.list.font()); font.setPixelSize(px(13)); self.list.setFont(font)   # scale with the Celestial UI (no per-widget style sheet)
        self.details = label("", 12, 400, "white", wrap=True); self.details.setAlignment(Qt.AlignTop | Qt.AlignLeft); self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        details_panel = panel("celPanel"); dl = QVBoxLayout(details_panel); dl.setContentsMargins(px(16), px(14), px(16), px(14)); dl.addWidget(self.details); dl.addStretch(1)
        body.addWidget(self.list, 3); body.addWidget(details_panel, 2); layout.addLayout(body)
        self.search.textChanged.connect(self._rebuild); self.status_filter.currentTextChanged.connect(self._rebuild)
        self.brand_filter.currentTextChanged.connect(self._rebuild); self.connected_only.toggled.connect(self._rebuild); self.list.currentItemChanged.connect(self._show)
        models = catalog_models(); manufacturers = sorted({model.manufacturer for model in models}, key=str.casefold); self.brand_filter.addItems(manufacturers)
        totals = {name: sum(model.status == name for model in models) for name in STATUSES[1:]}
        self._totals = f"{len(models)} catalog models · Verified {totals['Verified']} · Experimental {totals['Experimental']} · Incomplete {totals['Unsupported / Incomplete']}"
        self.update_live(())

    def update_live(self, live):
        """Called by the page's refresh with the window's discovery snapshot; rebuilds only when something changed."""
        signature = tuple((item.stable_id, item.device_id, item.model, item.connected, item.active, item.catalog_key) for item in live)
        if signature == self._signature: return
        self._signature = signature; self._live = tuple(live); self._rows = catalog_live_states(catalog_models(), self._live); self._rebuild()

    def _rebuild(self):
        current = self.list.currentItem(); keep = current.data(Qt.UserRole).model.key if current is not None else None
        rows = filter_catalog_states(self._rows, self.search.text(), self.status_filter.currentText(), self.connected_only.isChecked())
        brand = self.brand_filter.currentText()
        if brand != "All manufacturers": rows = tuple(row for row in rows if row.model.manufacturer == brand)
        rows = tuple(sorted(rows, key=lambda row: (not row.active, not row.connected, STATUSES.index(row.model.status) if row.model.status in STATUSES else 9, row.model.manufacturer.casefold(), row.model.model.casefold())))
        self.list.blockSignals(True); self.list.clear(); select = 0
        for index, state in enumerate(rows):
            model = state.model; live = "  ·  ACTIVE" if state.active else "  ·  CONNECTED" if state.connected else ""
            ids = ", ".join(model.identifiers) or "model-specific identity"
            item = QListWidgetItem(f"{model.model}\n{model.manufacturer}  ·  {model.status}{live}\n{ids}  ·  {model.connection_type}")
            item.setData(Qt.UserRole, state); item.setToolTip(model.notes); item.setSizeHint(QSize(0, px(78))); self.list.addItem(item)
            if model.key == keep: select = index
        self.list.blockSignals(False)
        self.summary.setText(f"{self._totals}  ·  showing {len(rows)}")
        if rows: self.list.setCurrentRow(select); self._show(self.list.currentItem())
        else: self.details.setText("No model matches this search.")

    def _show(self, current, _previous=None):
        if current is not None: self.details.setText(catalog_details(current.data(Qt.UserRole)))

    def help_add(self):
        from ..help_add_display import HelpAddDisplayDialog
        resolved = tuple(self.page.live_states())
        (HelpAddDisplayDialog(self.page.window, resolved_identities=resolved) if resolved else HelpAddDisplayDialog(self.page.window)).exec()

    def add_connect(self):
        self.page.window.open_display_manager()


class SupportedDevicesPage(CelestialPage):
    TITLE = ("Supported", "Devices"); SUBTITLE = "Verified LCDs with live state and measured frame rates, plus every model in ONI's support catalog."; REFRESH_MS = 1000

    def __init__(self, window, controller):
        super().__init__(window, controller); self.cards: dict[str, DeviceCard] = {}; self.unverified: list[QWidget] = []; self._unverified_signature = None
        bar = panel("celBar"); row = QHBoxLayout(bar); row.setContentsMargins(px(18), px(12), px(18), px(12)); row.setSpacing(px(18))
        self.summary = label("", 14, 600, "white", wrap=True, rich=True); row.addWidget(self.summary, 1)   # wraps: never widens the page
        self.scan_button = button("Scan for Displays", "loop", slot=self.scan); row.addWidget(self.scan_button); self.body.addWidget(bar)
        self.grid = QGridLayout(); self.grid.setHorizontalSpacing(px(16)); self.grid.setVerticalSpacing(px(16)); self.body.addLayout(self.grid)
        for model in verified_models(): self.cards[device_id_for(model)] = DeviceCard(self, model)
        self.other_head = label("OTHER DETECTED DISPLAYS", 11, 700, FAINT); self.other_box = QVBoxLayout(); self.other_box.setSpacing(px(10))
        self.body.addWidget(self.other_head); self.body.addLayout(self.other_box)
        experimental = sum(1 for model in catalog_models() if model.status == "Experimental")
        self.note = label(f"Only physically verified models are listed as supported. {experimental} further catalog models are implemented from protocol references but stay experimental until they are verified on real hardware — all of them are listed under All Known Models.", 12, 400, FAINT, wrap=True)
        self.body.addWidget(self.note); self.catalog = CatalogBrowser(self); self.body.addWidget(self.catalog); self.body.addStretch(1)
        # The card layout follows the scroll viewport (the page itself may be sized before the viewport settles).
        self._watch = ResizeWatcher(self._arrange_cards); self._watch.setParent(self); self.scroll.viewport().installEventFilter(self._watch)

    def actions(self):
        return [button("Scan for Displays", "loop", kind="celPrimary", slot=self.scan), button("Display Controls", "sliders", slot=lambda: self.controller.navigate("displays"))]

    # selection / navigation -----------------------------------------------------------------------------------------
    def selected(self) -> str:
        return self.controller.selected_display()

    def select(self, device_id: str):
        """Mark a connected display as the current one. Nothing is sent to the LCD."""
        if device_id in self.window.card_by_id: self.controller.select_display(device_id); self.refresh()

    def open_controls(self, device_id: str):
        self.select(device_id); self.controller.navigate("displays")

    def scan(self):
        self.window.scan_for_displays()

    # layout -----------------------------------------------------------------------------------------------------------
    SIDE_BY_SIDE_UNITS = 1250   # reference px a card needs for the two-column card layout

    def relayout(self, mode):
        columns = 2 if mode == "wide" else 1
        while self.grid.count(): self.grid.takeAt(0)
        for index, card in enumerate(self.cards.values()): self.grid.addWidget(card, index // columns, index % columns, Qt.AlignTop)
        for column in range(2): self.grid.setColumnStretch(column, 1 if column < columns else 0)
        self._columns = columns; self._arrange_cards()

    def _arrange_cards(self):
        columns = max(1, getattr(self, "_columns", 1)); side = self.width_units() / columns >= self.SIDE_BY_SIDE_UNITS
        for card in self.cards.values(): card.arrange(side)
        # Cards that share a row get the same height (each sizes to its own content otherwise).
        for card in self.cards.values(): card.setMinimumHeight(0)
        if columns > 1:
            width = max(1, (self.scroll.viewport().width() - 2 * px(16) - self.grid.horizontalSpacing()) // columns)
            height = max(card.heightForWidth(width) if card.hasHeightForWidth() else card.sizeHint().height() for card in self.cards.values())
            for card in self.cards.values(): card.setMinimumHeight(height)

    def showEvent(self, event):
        super().showEvent(event); self._arrange_cards()

    # live state -------------------------------------------------------------------------------------------------------
    def live_states(self):
        try: return tuple(self.window._supported_display_live_states())
        except Exception: return ()

    def refresh(self):
        live = self.live_states(); models = [card.model for card in self.cards.values()]
        rows = {device_id_for(state.model): state for state in catalog_live_states(models, live)}
        selected = self.selected()
        for device_id, card in self.cards.items(): card.update_state(rows[device_id], device_id == selected)
        connected = sum(1 for state in rows.values() if state.connected); active = sum(1 for state in rows.values() if state.active)
        others = [item for item in live if not any(match_catalog_model(model, item) for model in models)]
        self.summary.setText(f"<span style='color:{ACCENT_HI}'>{len(self.cards)}</span> verified models &nbsp;·&nbsp; <span style='color:{GOOD if connected else MUTED}'>{connected}</span> connected"
                             f" &nbsp;·&nbsp; <span style='color:{GOOD if active else MUTED}'>{active}</span> with active output" + (f" &nbsp;·&nbsp; <span style='color:{WARN}'>{len(others)}</span> not verified" if others else ""))
        signature = tuple((item.stable_id, item.device_id, item.model, item.connected) for item in others)
        if signature != self._unverified_signature:
            self._unverified_signature = signature
            for widget in self.unverified: self.other_box.removeWidget(widget); widget.deleteLater()
            self.unverified = [UnverifiedCard(item) for item in others]
            if not self.unverified and not connected:
                self.unverified = [_empty("No supported LCD connected", "Connect a Trofeo Vision 9.16″ or 6.86″ display, then scan again.", button("Scan for Displays", "loop", slot=self.scan))]
            for widget in self.unverified: self.other_box.addWidget(widget)
            self.other_head.setVisible(bool(others))
        self.catalog.update_live(live)
        if self.controller.shell is not None: self.controller.shell.rail.set_connection(len(getattr(self.window, "cards", ())))
