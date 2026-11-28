"""Read-only Windows Storage Reliability WMI provider.

Uses Microsoft's MSFT_StorageReliabilityCounter class, not the Windows Basic
psutil source or the Windows PDH performance-counter source.  The optional
`wmi` package is loaded only if this provider is polled.
"""

from __future__ import annotations

import math
import time

from .models import SensorDefinition, SensorValue
from .provider import MissingSoftwareError, SensorProvider, UnsupportedHardwareError


_FIELDS = (
    ("Temperature", "Storage Temperature", "°C", "temperature", 0, 150),
    ("Wear", "Storage Wear", "%", "wear", 0, 100),
    ("PowerOnHours", "Storage Power-On Hours", "h", "power_on_hours", 0, None),
    ("ReadErrorsUncorrected", "Storage Uncorrected Read Errors", "", "read_errors", 0, None),
    ("WriteErrorsUncorrected", "Storage Uncorrected Write Errors", "", "write_errors", 0, None),
)


class WindowsStorageReader:
    def __init__(self) -> None:
        try:
            import wmi
        except ImportError as exc:
            raise MissingSoftwareError("optional WMI adapter package is not installed") from exc
        try:
            self.client = wmi.WMI(namespace=r"root\Microsoft\Windows\Storage")
        except Exception as exc:
            raise FileNotFoundError(f"Windows Storage WMI namespace is unavailable: {exc}") from exc

    def read(self):
        try:
            return self.client.MSFT_StorageReliabilityCounter()
        except Exception as exc:
            raise FileNotFoundError(f"Windows storage reliability counters are unavailable: {exc}") from exc


class WindowsStorageProvider(SensorProvider):
    name = "Windows Storage Reliability"

    def __init__(self, reader=None, *, minimum_interval: float = 4.0) -> None:
        super().__init__()
        self.reader = reader
        self.minimum_interval = max(0.5, float(minimum_interval))
        self._last_read = float("-inf")
        self._cached: tuple[SensorValue, ...] = ()

    def _read_values(self) -> tuple[SensorValue, ...]:
        now = time.monotonic()
        if now - self._last_read < self.minimum_interval:
            return self._cached
        if self.reader is None:
            self.reader = WindowsStorageReader()
        stamp = time.time()
        values = []
        for row in self.reader.read():
            get = (lambda field: row.get(field)) if isinstance(row, dict) else (lambda field: getattr(row, field, None))
            device_id = str(get("DeviceId") or "").strip()
            if not device_id or len(device_id) > 128:
                continue
            for field, label, unit, suffix, lower, upper in _FIELDS:
                raw = get(field)
                if raw is None or isinstance(raw, bool):
                    continue
                try:
                    value = float(raw)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(value) or value < lower or (upper is not None and value > upper):
                    continue
                values.append(SensorValue(
                    SensorDefinition(f"disk.{device_id}.{suffix}", self.name, label,
                                     f"Storage device {device_id}", unit,
                                     f"storage.{device_id}.{suffix}"), value, stamp,
                ))
        if not values:
            raise UnsupportedHardwareError("storage devices report no supported reliability counters")
        self._cached = tuple(values)
        self._last_read = now
        return self._cached
