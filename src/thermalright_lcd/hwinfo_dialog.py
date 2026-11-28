"""HWiNFO Sensors window: HWiNFO status, one-click activation, and every HWiNFO sensor with a "use in ONI" checkbox.

Checked sensors are stored in settings.sensor_favorites (qualified ids such as "HWiNFO:<id>"), the list the
Hardware Monitor, the Monitor Designer and Sensor Studio 2 already offer first, so a choice made here appears in
every ONI editor and in both application themes.
"""
from __future__ import annotations

import webbrowser

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import hwinfo_setup

MESSAGES = {
    "not_installed": "HWiNFO is not installed. Download it, install it, then press Activate again.",
    "already_active": "HWiNFO sensors are already active.",
    "started": "HWiNFO was started. Its sensors appear here in a few seconds.",
    "enabled_started": "Shared Memory Support was turned on and HWiNFO was started.",
    "enabled_restarted": "Shared Memory Support was turned on and HWiNFO was restarted.",
}


class HwinfoSensorsDialog(QDialog):
    def __init__(self, owner, parent=None) -> None:
        super().__init__(parent or (owner if isinstance(owner, QWidget) else None)); self.owner = owner; self.setObjectName("hwinfoSensorsDialog")
        self.setWindowTitle("HWiNFO Sensors"); self.resize(980, 680)
        self.favorites = set(getattr(owner.settings, "sensor_favorites", []) if owner is not None else [])
        root = QVBoxLayout(self); root.setContentsMargins(16, 14, 16, 14); root.setSpacing(10)
        title = QLabel("HWiNFO Sensors"); title.setObjectName("pageTitle"); root.addWidget(title)
        intro = QLabel("ONI reads temperatures, clocks, fans and power from HWiNFO (read-only). Tick the sensors you want to use; "
                       "they are offered first in Sensor Studio 2, the Monitor Designer and the Hardware Monitor.")
        intro.setWordWrap(True); intro.setObjectName("secondaryStatus"); root.addWidget(intro)

        status_row = QHBoxLayout(); self.status_dot = QLabel("●"); self.status_text = QLabel(); self.status_text.setObjectName("sectionTitle")
        status_row.addWidget(self.status_dot); status_row.addWidget(self.status_text, 1)
        self.activate_button = QPushButton("Activate HWiNFO sensors"); self.activate_button.setObjectName("primaryButton"); self.activate_button.clicked.connect(self.activate)
        self.download_button = QPushButton("Download HWiNFO"); self.download_button.clicked.connect(lambda: webbrowser.open(hwinfo_setup.DOWNLOAD_URL))
        refresh = QPushButton("Refresh"); refresh.clicked.connect(self.refresh)
        for w in (self.activate_button, self.download_button, refresh):
            status_row.addWidget(w)
        root.addLayout(status_row)
        self.detail = QLabel(); self.detail.setObjectName("secondaryStatus"); self.detail.setWordWrap(True); root.addWidget(self.detail)

        filters = QHBoxLayout(); self.search = QLineEdit(); self.search.setPlaceholderText("Search sensors (e.g. CPU, Tdie, fan, VRM)"); self.search.textChanged.connect(self._filter)
        self.temps_only = QCheckBox("Temperatures only"); self.temps_only.toggled.connect(self._filter)
        self.checked_only = QCheckBox("Selected only"); self.checked_only.toggled.connect(self._filter)
        filters.addWidget(self.search, 1); filters.addWidget(self.temps_only); filters.addWidget(self.checked_only); root.addLayout(filters)

        self.table = QTableWidget(0, 5); self.table.setObjectName("hwinfoSensorTable")
        self.table.setHorizontalHeaderLabels(["Use", "Group", "Sensor", "Value", "Unit"]); self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers); self.table.setSelectionBehavior(QAbstractItemView.SelectRows); self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader(); header.setSectionResizeMode(0, QHeaderView.ResizeToContents); header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch); header.setSectionResizeMode(3, QHeaderView.ResizeToContents); header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.itemChanged.connect(self._item_changed); root.addWidget(self.table, 1)

        bottom = QHBoxLayout(); self.count = QLabel(); self.count.setObjectName("secondaryStatus"); bottom.addWidget(self.count, 1)
        close = QPushButton("Close"); close.clicked.connect(self.accept); bottom.addWidget(close); root.addLayout(bottom)
        self._rows: dict[str, int] = {}
        self.timer = QTimer(self); self.timer.timeout.connect(self._update_values); self.timer.start(1000)
        self.refresh()

    # ------------------------------------------------------------------ status
    def refresh(self) -> None:
        st = hwinfo_setup.status()
        colour = "#3ddc84" if st.ready else "#ffc04d" if st.installed else "#ff4d6a"
        self.status_dot.setStyleSheet(f"color:{colour};font-size:18px;"); self.status_text.setText(st.summary())
        parts = [f"Installed: {'yes' if st.installed else 'no'}", f"Running: {'yes' if st.running else 'no'}",
                 f"Shared Memory Support: {'on' if st.shared_memory_setting else 'off' if st.shared_memory_setting is False else 'unknown'}",
                 f"Sensors readable: {'yes' if st.shared_memory_live else 'no'}"]
        self.detail.setText("  ·  ".join(parts) + (f"\n{st.exe}" if st.exe else ""))
        self.activate_button.setVisible(st.installed and not st.ready); self.download_button.setVisible(not st.installed)
        self._reload()

    def activate(self) -> None:
        try:
            result = hwinfo_setup.activate()
        except PermissionError:
            QMessageBox.information(self, "HWiNFO", "Administrator permission was not granted, so HWiNFO's setting was not changed."); return
        except OSError as exc:
            QMessageBox.warning(self, "HWiNFO", f"Could not activate HWiNFO sensors: {exc}"); return
        self.status_text.setText(MESSAGES.get(result, result))
        if hasattr(self.owner, "monitor_service"):
            QTimer.singleShot(4000, self._rescan)
        QTimer.singleShot(4500, self.refresh)

    def _rescan(self) -> None:
        try:
            self.owner.rescan_sensors() if hasattr(self.owner, "rescan_sensors") else self.owner.monitor_service.rescan()
        except Exception:
            pass

    # ------------------------------------------------------------------ table
    def _hwinfo_values(self):
        service = getattr(self.owner, "monitor_service", None)
        if service is None:
            return ()
        try:
            values = service.poll().values
        except Exception:
            return ()
        return [v for v in values if getattr(v, "provider", "") == "HWiNFO"]

    def _reload(self) -> None:
        values = self._hwinfo_values(); self.table.blockSignals(True); self.table.setRowCount(len(values)); self._rows.clear()
        for row, value in enumerate(sorted(values, key=lambda v: (v.definition.category, v.definition.name))):
            qid = value.definition.qualified_id; self._rows[qid] = row
            use = QTableWidgetItem(); use.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable); use.setCheckState(Qt.Checked if qid in self.favorites else Qt.Unchecked); use.setData(Qt.UserRole, qid)
            self.table.setItem(row, 0, use); self.table.setItem(row, 1, QTableWidgetItem(value.definition.category))
            name = QTableWidgetItem(value.definition.name); name.setToolTip(qid); self.table.setItem(row, 2, name)
            self.table.setItem(row, 3, QTableWidgetItem(self._fmt(value))); self.table.setItem(row, 4, QTableWidgetItem(value.definition.unit))
        self.table.blockSignals(False); self._filter()

    @staticmethod
    def _fmt(value) -> str:
        if not value.valid or value.value is None:
            return "--"
        return f"{value.value:.1f}" if isinstance(value.value, float) else str(value.value)

    def _update_values(self) -> None:
        if not self.isVisible():
            return
        values = self._hwinfo_values()
        if len(values) != len(self._rows) or any(v.definition.qualified_id not in self._rows for v in values):
            self._reload(); return
        for value in values:
            item = self.table.item(self._rows[value.definition.qualified_id], 3)
            if item is not None:
                item.setText(self._fmt(value))

    def _filter(self) -> None:
        needle = self.search.text().strip().casefold(); shown = 0
        for row in range(self.table.rowCount()):
            name = (self.table.item(row, 2).text() + " " + self.table.item(row, 1).text()).casefold()
            unit = self.table.item(row, 4).text(); checked = self.table.item(row, 0).checkState() == Qt.Checked
            hide = (needle and needle not in name) or (self.temps_only.isChecked() and "°" not in unit and unit.upper() not in {"C", "F"}) or (self.checked_only.isChecked() and not checked)
            self.table.setRowHidden(row, bool(hide)); shown += not hide
        self.count.setText(f"{shown} of {self.table.rowCount()} HWiNFO sensors · {len(self.favorites)} selected for ONI")

    def _item_changed(self, item) -> None:
        if item.column() != 0:
            return
        qid = item.data(Qt.UserRole)
        if item.checkState() == Qt.Checked:
            self.favorites.add(qid)
        else:
            self.favorites.discard(qid)
        if self.owner is not None and hasattr(self.owner, "settings"):
            current = [x for x in self.owner.settings.sensor_favorites if x in self.favorites]
            current += [x for x in sorted(self.favorites) if x not in current]
            self.owner.settings.sensor_favorites = current
            if hasattr(self.owner, "store"):
                self.owner.store.save(self.owner.settings)
        self._filter()
