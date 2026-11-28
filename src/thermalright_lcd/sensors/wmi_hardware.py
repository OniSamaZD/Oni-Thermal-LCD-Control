"""Optional, read-only WMI adapters for running hardware-monitor apps.

No process is launched and no WMI setting or hardware control is modified.
The optional `wmi` package and the publisher's Sensor namespace must exist.
"""

from __future__ import annotations

import math
import time

from .models import SensorDefinition, SensorValue
from .provider import MissingSoftwareError, SensorProvider


SENSOR_UNITS = {
    "Temperature": "°C", "Load": "%", "Clock": "MHz",
    "Fan": "RPM", "Power": "W", "Voltage": "V",
    "Current": "A", "Frequency": "Hz", "Throughput": "B/s",
}


class WmiHardwareReader:
    def __init__(self, namespace: str) -> None:
        try:
            import wmi
        except ImportError as exc:
            raise MissingSoftwareError("optional WMI adapter package is not installed") from exc
        try:
            self.client = wmi.WMI(namespace=namespace)
        except Exception as exc:
            raise FileNotFoundError(f"{namespace} is unavailable: {exc}") from exc

    def read(self):
        try:
            return self.client.Sensor()
        except Exception as exc:
            raise FileNotFoundError(f"WMI sensor namespace is unavailable: {exc}") from exc


class _WmiHardwareProvider(SensorProvider):
    namespace = ""

    def __init__(self, reader=None) -> None:
        super().__init__()
        self.reader = reader

    def _read_values(self) -> tuple[SensorValue, ...]:
        if self.reader is None:
            self.reader = WmiHardwareReader(self.namespace)
        stamp = time.time()
        values = []
        for row in self.reader.read():
            get = (lambda field: row.get(field)) if isinstance(row, dict) else (lambda field: getattr(row, field, None))
            identifier = str(get("Identifier") or "").strip()
            name = str(get("Name") or "").strip()
            sensor_type = str(get("SensorType") or "").strip()
            raw = get("Value")
            if not identifier or not name or raw is None:
                continue
            try:
                number = float(raw)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(number):
                continue
            unit = SENSOR_UNITS.get(sensor_type, "")
            parent = str(get("Parent") or sensor_type or "Hardware")
            values.append(SensorValue(
                SensorDefinition(identifier, self.name, name, parent, unit, name.casefold()),
                number, stamp,
            ))
        return tuple(values)


class LibreHardwareMonitorProvider(_WmiHardwareProvider):
    name = "Libre Hardware Monitor"
    namespace = r"root\LibreHardwareMonitor"


class OpenHardwareMonitorProvider(_WmiHardwareProvider):
    name = "Open Hardware Monitor"
    namespace = r"root\OpenHardwareMonitor"
