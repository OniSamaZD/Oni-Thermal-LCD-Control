"""Read-only Hardware Monitor views backed by the existing sensor service."""

from __future__ import annotations

import csv
from datetime import datetime
import math
from pathlib import Path
import time

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QSortFilterProxyModel, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QProgressBar, QPushButton, QScrollArea, QTableView, QVBoxLayout, QWidget,
)

from .sensor_monitoring import SensorHistory
from .sensors.provider import ProviderHealth


OVERVIEW = (
    ("CPU temperature", "cpu_temp"), ("CPU utilization", "cpu_usage"),
    ("CPU clock", "cpu_clock"), ("CPU power", "cpu_power"),
    ("GPU temperature", "gpu_temp"), ("GPU utilization", "gpu_usage"),
    ("GPU clock", "gpu_clock"), ("GPU hotspot", "gpu_hotspot"),
    ("GPU power", "gpu_power"), ("RAM usage", "ram_usage"),
    ("RAM capacity", "ram_total"), ("VRAM used", "vram_used"),
    ("VRAM capacity", "vram_total"), ("FPS", "fps"),
    ("Frame time", "frametime"), ("Storage temperature", "ssd_temp"),
    ("Fan", "fan_rpm"),
)

SUMMARY_GROUPS = (
    ("CPU", ("cpu_temp", "cpu_usage", "cpu_clock", "cpu_power"), "cpu_usage"),
    ("GPU", ("gpu_temp", "gpu_usage", "gpu_clock", "gpu_hotspot", "gpu_power"), "gpu_usage"),
    ("MEMORY", ("ram_usage", "ram_total"), None),
    ("GRAPHICS MEMORY", ("vram_used", "vram_total"), None),
    ("STORAGE", ("ssd_temp",), None),
    ("SYSTEM", ("fps", "frametime", "fan_rpm"), None),
)
OVERVIEW_NAMES = {key: label for label, key in OVERVIEW}


def _reading_text(reading) -> str:
    if reading is None or reading.value is None:
        return "--"
    value = reading.value
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        body = f"{value:.1f}" if isinstance(value, float) else str(value)
    else:
        body = str(value)
    return f"{body} {reading.unit}".strip()


class SensorTableModel(QAbstractTableModel):
    HEADERS = ("★", "Hardware / Category", "Sensor", "Current", "Min", "Max", "Avg", "Unit", "Source", "Updated")
    def __init__(self, favorites, parent=None):
        super().__init__(parent)
        self.favorites = favorites
        self.rows = ()
        self.stats = {}
        self.index_by_id = {}
        self.primary_ids = set()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        return self.HEADERS[section] if role == Qt.DisplayRole and orientation == Qt.Horizontal else None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        reading = self.rows[index.row()]
        qid = reading.definition.qualified_id
        if role == Qt.UserRole:
            return qid
        if role == Qt.ToolTipRole:
            return f"{reading.category} · {reading.name}\n{reading.provider} · {qid}"
        if role != Qt.DisplayRole:
            return None
        stats = self.stats.get(qid)
        numeric = lambda value: "--" if value is None else f"{value:.1f}"
        return (
            "★" if qid in self.favorites else "☆", reading.category, reading.name,
            _reading_text(reading), numeric(stats[0]) if stats else "--",
            numeric(stats[1]) if stats else "--", numeric(stats[2] / stats[3]) if stats else "--",
            reading.unit, reading.provider,
            datetime.fromtimestamp(reading.timestamp).strftime("%H:%M:%S"),
        )[index.column()]

    def update_snapshot(self, readings, favorites, *, accumulate=True):
        preferred = {}
        for reading in readings:
            # Only collapse an exact hardware/category/label/unit match. A
            # shared semantic key alone must not merge two different GPUs.
            identity = (reading.category.casefold(), reading.name.casefold(), reading.unit)
            preferred.setdefault(identity, reading.definition.qualified_id)
        self.primary_ids = set(preferred.values())
        readings = tuple(sorted(readings, key=lambda value: value.definition.qualified_id))
        identities = tuple(item.definition.qualified_id for item in readings)
        if identities != tuple(self.index_by_id):
            self.beginResetModel()
            self.rows = readings
            self.index_by_id = {qid: index for index, qid in enumerate(identities)}
            self.stats = {qid: self.stats[qid] for qid in identities if qid in self.stats}
            self.favorites = set(favorites)
            self.endResetModel()
        else:
            self.rows = readings
            self.favorites = set(favorites)
        for reading in readings if accumulate else ():
            if not isinstance(reading.value, (float, int)) or isinstance(reading.value, bool):
                continue
            number = float(reading.value)
            if not math.isfinite(number):
                continue
            qid = reading.definition.qualified_id
            minimum, maximum, total, count = self.stats.get(qid, (number, number, 0.0, 0))
            self.stats[qid] = (min(minimum, number), max(maximum, number), total + number, count + 1)
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(self.HEADERS) - 1))


class SensorFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.needle = ""
        self.group = "All"
        self.favorites_only = False
        self.show_duplicates = False

    def filterAcceptsRow(self, row, parent):
        source = self.sourceModel()
        reading = source.rows[row]
        qid = reading.definition.qualified_id
        if self.favorites_only and qid not in source.favorites:
            return False
        if not self.show_duplicates and qid not in source.primary_ids:
            return False
        if self.group != "All" and reading.category != self.group:
            return False
        return self.needle in f"{reading.name} {reading.category} {reading.provider} {reading.unit} {qid}".casefold()


class HistoryChart(QWidget):
    def __init__(self, history, parent=None):
        super().__init__(parent)
        self.history = history
        self.keys = ()
        self.now = 0.0
        self.seconds = 60
        self.unit = ""
        self.legend = ()
        self.setMinimumHeight(250)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#10131a"))
        painter.setRenderHint(QPainter.Antialiasing)
        bounds = self.rect().adjusted(76, 34, -24, -52)
        if bounds.width() < 30 or bounds.height() < 30:
            painter.end()
            return
        painter.setPen(QPen(QColor("#46505f"), 1))
        painter.drawRect(bounds)
        colors = ("#e8b95f", "#6ecff6", "#e277be", "#8bd28a")
        series = [self.history.samples(key, now=self.now, seconds=self.seconds) for key in self.keys]
        all_values = [value for points in series for _, value in points]
        if not all_values:
            painter.setPen(QColor("#9eafc4"))
            painter.drawText(bounds, Qt.AlignCenter, "Waiting for selected sensor history")
            painter.end()
            return
        bottom, top = min(all_values), max(all_values)
        span = max(top - bottom, abs(top) * 0.02, 1.0)
        bottom -= span * 0.12
        top += span * 0.12
        painter.setPen(QColor("#a9bdd5"))
        painter.drawText(bounds.left(), 20, "  ·  ".join(self.legend))
        for index in range(5):
            y = bounds.top() + bounds.height() * index / 4
            painter.setPen(QPen(QColor("#354253"), 1))
            painter.drawLine(bounds.left(), round(y), bounds.right(), round(y))
            painter.setPen(QColor("#a9bdd5"))
            painter.drawText(5, round(y) - 9, 64, 18, Qt.AlignRight | Qt.AlignVCenter,
                             f"{top - (top - bottom) * index / 4:.1f} {self.unit}")
        for index in range(5):
            x = bounds.left() + bounds.width() * index / 4
            stamp = self.now - self.seconds * (1 - index / 4)
            painter.drawText(round(x) - 40, bounds.bottom() + 10, 80, 22,
                             Qt.AlignCenter, datetime.fromtimestamp(stamp).strftime("%H:%M:%S"))
        for index, key in enumerate(self.keys):
            points = series[index]
            if len(points) < 2:
                continue
            # At most one point per horizontal pixel; long-range graphs do not
            # paint thousands of invisible subpixel segments.
            stride = max(1, len(points) // max(1, bounds.width()))
            path = QPainterPath()
            for offset, (stamp, value) in enumerate(points[::stride]):
                x = bounds.left() + bounds.width() * (stamp - (self.now - self.seconds)) / self.seconds
                y = bounds.bottom() - bounds.height() * (value - bottom) / (top - bottom)
                if offset == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            painter.setPen(QPen(QColor(colors[index % len(colors)]), 2))
            painter.drawPath(path)
        painter.end()


class MiniHistory(QWidget):
    """Small bounded trend for a resolved overview reading."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.points = ()
        self.setFixedHeight(35)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor("#101c2b"))
        if len(self.points) >= 2:
            values = [value for _, value in self.points]
            low, high = min(values), max(values)
            span = max(1.0, high - low)
            path = QPainterPath()
            for index, (_, value) in enumerate(self.points):
                x = 3 + (self.width() - 6) * index / (len(self.points) - 1)
                y = self.height() - 4 - (self.height() - 8) * (value - low) / span
                if index == 0: path.moveTo(x, y)
                else: path.lineTo(x, y)
            painter.setPen(QPen(QColor("#45c8e9"), 2))
            painter.drawPath(path)
        painter.end()


class HardwareMonitorViews(QWidget):
    """Overview, explorer and history; one timer, one existing cached service."""

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner
        self.history = SensorHistory()
        self.overview_history = SensorHistory(max_sensors=6)
        self.generation = -1
        self.last_snapshot = None
        self.pages = {}
        self._make_overview()
        self._make_sensors()
        self._make_history()
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()

    def _make_overview(self):
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setFrameShape(QScrollArea.NoFrame)
        body = QWidget()
        page.setWidget(body)
        self.overview_page = body
        body.installEventFilter(self)
        layout = QVBoxLayout(body)
        layout.setSpacing(14)
        self.source = QLabel("Waiting for sensor provider")
        self.source.setWordWrap(True)
        self.source.setStyleSheet("color:#a9bdd5; font-size:14px; padding:10px 14px; background:#172436; border-radius:8px;")
        layout.addWidget(self.source)
        grid = QGridLayout()
        grid.setSpacing(12)
        self.overview_grid = grid
        self.overview_cells = []
        self.overview_values = {}
        self.overview_bars = {}
        self.overview_graphs = {}
        for title, keys, progress_key in SUMMARY_GROUPS:
            card = QWidget()
            card.setStyleSheet("background:#172436; border:1px solid #29425f; border-radius:10px;")
            content = QVBoxLayout(card)
            content.setContentsMargins(18, 14, 18, 14)
            content.setSpacing(8)
            heading = QLabel(title)
            heading.setStyleSheet("border:0; color:#81d8f4; font-size:14px; font-weight:700;")
            content.addWidget(heading)
            for index, key in enumerate(keys):
                row = QHBoxLayout()
                name = QLabel(OVERVIEW_NAMES[key])
                name.setStyleSheet("border:0; color:#a9bdd5; font-size:13px;")
                value = QLabel("--")
                value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                value.setStyleSheet("border:0; color:#f0f5fc; font-size:%dpx; font-weight:700;" % (23 if index == 0 else 17))
                value.setToolTip("Unavailable until a supported provider reports this reading")
                row.addWidget(name, 1)
                row.addWidget(value, 1)
                content.addLayout(row)
                self.overview_values[key] = value
            if progress_key:
                bar = QProgressBar()
                bar.setRange(0, 100)
                bar.setTextVisible(False)
                bar.setFixedHeight(8)
                bar.setStyleSheet("QProgressBar{background:#0e1928;border:0;border-radius:4px;} QProgressBar::chunk{background:#32badd;border-radius:4px;}")
                content.addWidget(bar)
                self.overview_bars[progress_key] = bar
            if title in ("CPU", "GPU", "MEMORY", "GRAPHICS MEMORY"):
                graph = MiniHistory()
                content.addWidget(graph)
                self.overview_graphs[keys[0]] = graph
            card.setMinimumHeight(150)
            self.overview_cells.append(card)
        layout.addLayout(grid)
        self._layout_overview()
        layout.addStretch()
        self.pages["Overview"] = page

    def eventFilter(self, watched, event):
        if watched is getattr(self, "overview_page", None) and event.type() == QEvent.Resize:
            QTimer.singleShot(0, self._layout_overview)
        return super().eventFilter(watched, event)

    def _layout_overview(self):
        width = self.overview_page.width()
        columns = 3 if width >= 1050 else 2 if width >= 650 else 1
        if columns == getattr(self, "_overview_columns", None):
            return
        self._overview_columns = columns
        for index, card in enumerate(self.overview_cells):
            row, col = divmod(index, columns)
            self.overview_grid.addWidget(card, row, col)
        for col in range(3):
            self.overview_grid.setColumnStretch(col, 1 if col < columns else 0)

    def _make_sensors(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        controls = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search sensor, hardware, source or unit")
        self.group = QComboBox()
        self.group.addItem("All")
        self.favorites_only = QCheckBox("Favorites")
        self.all_sources = QCheckBox("Show duplicate sources")
        controls.addWidget(self.search, 2)
        controls.addWidget(self.group)
        controls.addWidget(self.favorites_only)
        controls.addWidget(self.all_sources)
        layout.addLayout(controls)
        self.model = SensorTableModel(set(self.owner.settings.sensor_favorites), page)
        self.proxy = SensorFilter(page)
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setSelectionMode(QTableView.SingleSelection)
        self.table.setWordWrap(False)
        self.table.setStyleSheet("QTableView{font-size:13px;gridline-color:#263c55;} QHeaderView::section{font-size:13px;padding:7px;}")
        self.table.verticalHeader().setDefaultSectionSize(34)
        header = self.table.horizontalHeader()
        for column in range(self.model.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.Stretch if column in (1, 2) else QHeaderView.ResizeToContents)
        header.setMinimumSectionSize(36)
        layout.addWidget(self.table, 1)
        hint = QLabel("Double-click a row to pin or unpin it. Missing readings are shown as unavailable.")
        layout.addWidget(hint)
        self.search.textChanged.connect(self._filter)
        self.group.currentTextChanged.connect(self._filter)
        self.favorites_only.toggled.connect(self._filter)
        self.all_sources.toggled.connect(self._filter)
        self.table.doubleClicked.connect(self._toggle_favorite)
        self.pages["Sensors"] = page

    def _make_history(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        row = QHBoxLayout()
        self.primary = QComboBox()
        self.compare = QComboBox()
        self.range = QComboBox()
        for minutes in (1, 5, 15, 60):
            self.range.addItem(f"{minutes} min", minutes * 60)
        self.paused = QCheckBox("Pause chart")
        self.export_button = QPushButton("Export CSV")
        row.addWidget(QLabel("Sensor"))
        row.addWidget(self.primary, 2)
        row.addWidget(QLabel("Compare"))
        row.addWidget(self.compare, 2)
        layout.addLayout(row)
        options = QHBoxLayout()
        options.addWidget(self.range)
        options.addWidget(self.paused)
        options.addStretch()
        options.addWidget(self.export_button)
        layout.addLayout(options)
        self.chart = HistoryChart(self.history)
        self.chart.setMaximumHeight(420)
        layout.addWidget(self.chart, 1)
        self.statistics = QLabel("Select a numeric sensor to start bounded history collection.")
        layout.addWidget(self.statistics)
        self.primary.currentIndexChanged.connect(self._history_selection)
        self.compare.currentIndexChanged.connect(self._history_selection)
        self.range.currentIndexChanged.connect(self._draw_history)
        self.export_button.clicked.connect(self._export_csv)
        self.pages["History"] = page

    def _filter(self, *_args):
        self.proxy.needle = self.search.text().casefold()
        self.proxy.group = self.group.currentText()
        self.proxy.favorites_only = self.favorites_only.isChecked()
        self.proxy.show_duplicates = self.all_sources.isChecked()
        self.proxy.beginFilterChange()
        self.proxy.endFilterChange()

    def _toggle_favorite(self, index):
        qid = self.proxy.data(self.proxy.index(index.row(), 0), Qt.UserRole)
        if not qid:
            return
        favorites = self.owner.settings.sensor_favorites
        if qid in favorites:
            favorites.remove(qid)
        else:
            favorites.append(qid)
        self.owner.store.save(self.owner.settings)
        self.model.favorites = set(favorites)
        self.model.dataChanged.emit(self.model.index(0, 0), self.model.index(max(0, self.model.rowCount() - 1), 0))
        self.proxy.beginFilterChange()
        self.proxy.endFilterChange()

    def _history_selection(self, *_args):
        primary = self.primary.currentData()
        secondary = self.compare.currentData()
        by_id = {} if self.last_snapshot is None else self.last_snapshot.by_id()
        keys = [primary] if primary else []
        if secondary and secondary != primary and primary in by_id and secondary in by_id and by_id[primary].unit == by_id[secondary].unit:
            keys.append(secondary)
        self.history.select(keys)
        self._draw_history()

    def _draw_history(self, *_args):
        if self.paused.isChecked():
            return
        self.chart.keys = self.history.selected
        self.chart.seconds = self.range.currentData() or 60
        self.chart.now = self.last_snapshot.timestamp if self.last_snapshot else time.time()
        self.chart.update()
        parts = []
        by_id = {} if self.last_snapshot is None else self.last_snapshot.by_id()
        self.chart.unit = by_id[self.history.selected[0]].unit if self.history.selected and self.history.selected[0] in by_id else ""
        self.chart.legend = tuple(by_id[key].name if key in by_id else key for key in self.history.selected)
        for key in self.history.selected:
            stats = self.history.stats(key, now=self.chart.now, seconds=self.chart.seconds)
            name = by_id[key].name if key in by_id else key
            parts.append(f"{name}: min {stats.minimum:.1f} · max {stats.maximum:.1f} · avg {stats.average:.1f}" if stats.count else f"{name}: --")
        self.statistics.setText("  |  ".join(parts) if parts else "Select a numeric sensor to start bounded history collection.")

    def _export_csv(self):
        if not self.history.selected:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export sensor history", "sensor-history.csv", "CSV (*.csv)")
        if not path:
            return
        with Path(path).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(("timestamp", "sensor_id", "value"))
            for key in self.history.selected:
                writer.writerows((datetime.fromtimestamp(stamp).isoformat(), key, value) for stamp, value in self.history.samples(key, now=self.chart.now, seconds=self.chart.seconds))

    def refresh(self, *, force=False):
        if not any(page.isVisible() for page in self.pages.values()):
            return
        try:
            snapshot = self.owner.monitor_service.poll()
        except Exception as exc:
            self.source.setText(f"Sensor service unavailable: {exc}")
            return
        self.last_snapshot = snapshot
        diagnostics = self.owner.monitor_service.diagnostics()
        generation = diagnostics["generation"]
        fresh = generation != self.generation
        if not fresh and not force:
            return
        self.generation = generation
        status_labels = {
            ProviderHealth.AVAILABLE.value: "Connected",
            ProviderHealth.RECONNECTING.value: "Disconnected / reconnecting",
            ProviderHealth.MISSING_SOFTWARE.value: "Missing software",
            ProviderHealth.UNSUPPORTED.value: "Unsupported hardware",
            ProviderHealth.ERROR.value: "Error",
            ProviderHealth.STALE.value: "Stale",
            ProviderHealth.UNAVAILABLE.value: "Unavailable / not running",
        }
        grouped = {}
        for status in snapshot.provider_status:
            label = status_labels.get(status.health, "Unavailable / not running")
            grouped.setdefault(label, []).append(f"{status.name} ({status.values_read})" if status.available else status.name)
        last = datetime.fromtimestamp(diagnostics["last_success_timestamp"]).strftime("%H:%M:%S") if diagnostics["last_success_timestamp"] else "never"
        lines = [f"{len(snapshot.provider_status)} independent sources · {len(snapshot.values)} readings · last successful update {last}"]
        lines.extend(f"{label}: {', '.join(names)}" for label, names in grouped.items())
        self.source.setText("\n".join(lines))
        self.source.setToolTip("\n".join(f"{status.name}: {status.health}"
                                           + (f" — {status.last_error}" if status.last_error else "")
                                           for status in snapshot.provider_status))
        self.history.append(snapshot.values, snapshot.timestamp)
        resolved = self.owner.semantic_resolver.resolve({key: key for _, key in OVERVIEW}, snapshot.values)
        overview_ids = tuple(reading.definition.qualified_id for key in self.overview_graphs
                             if (reading := resolved.get(key)) is not None)
        self.overview_history.select(overview_ids)
        self.overview_history.append(snapshot.values, snapshot.timestamp)
        for key, graph in self.overview_graphs.items():
            reading = resolved.get(key)
            graph.points = self.overview_history.samples(reading.definition.qualified_id, now=snapshot.timestamp, seconds=60) if reading else ()
            graph.update()
        for _, key in OVERVIEW:
            reading = resolved[key]
            label = self.overview_values[key]
            text = _reading_text(reading)
            if label.text() != text:
                label.setText(text)
            label.setToolTip(f"{reading.provider} · {reading.name} · {datetime.fromtimestamp(reading.timestamp).strftime('%H:%M:%S')}" if reading else "Unavailable")
            if key in self.overview_bars:
                try:
                    number = float(reading.value) if reading is not None else 0.0
                except (TypeError, ValueError):
                    number = 0.0
                self.overview_bars[key].setValue(round(max(0, min(100, number))) if math.isfinite(number) else 0)
        if self.pages["Sensors"].isVisible():
            self.model.update_snapshot(snapshot.values, self.owner.settings.sensor_favorites, accumulate=fresh)
            groups = sorted({value.category for value in snapshot.values})
            if [self.group.itemText(i) for i in range(1, self.group.count())] != groups:
                current = self.group.currentText()
                self.group.blockSignals(True)
                self.group.clear()
                self.group.addItems(["All", *groups])
                self.group.setCurrentText(current if current in groups else "All")
                self.group.blockSignals(False)
                self._filter()
        if self.pages["History"].isVisible():
            ids = tuple(value.definition.qualified_id for value in snapshot.values if isinstance(value.value, (float, int)))
            if ids != tuple(self.primary.itemData(i) for i in range(self.primary.count())):
                for combo in (self.primary, self.compare):
                    old = combo.currentData()
                    combo.blockSignals(True)
                    combo.clear()
                    combo.addItem("None", None) if combo is self.compare else None
                    for value in snapshot.values:
                        if value.definition.qualified_id in ids:
                            combo.addItem(f"{value.name} ({value.unit})", value.definition.qualified_id)
                    combo.setCurrentIndex(max(0, combo.findData(old)))
                    combo.blockSignals(False)
                self._history_selection()
            if not self.paused.isChecked():
                self._draw_history()
