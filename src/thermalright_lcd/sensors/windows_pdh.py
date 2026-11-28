"""Read-only Windows Performance Data Helper counters.

PDH counters are independent of the application's existing Windows Basic
provider.  Rate counters are unavailable until Windows supplies two samples.
"""

from __future__ import annotations

import ctypes
from ctypes import byref, c_double, c_long, c_void_p
import math
import os
import time

from .models import SensorDefinition, SensorValue
from .provider import SensorProvider, UnsupportedHardwareError


class _FormattedValue(ctypes.Structure):
    _fields_ = (("status", ctypes.c_uint32), ("value", c_double))


_COUNTERS = (
    (r"\Processor(_Total)\% Processor Time", "CPU Utilization", "CPU", "%", "cpu.usage"),
    (r"\Memory\Available MBytes", "Available RAM", "Memory", "MB", "ram.available"),
)


class PdhReader:
    def __init__(self) -> None:
        if os.name != "nt":
            raise UnsupportedHardwareError("Windows PDH requires Windows")
        self.lib = ctypes.WinDLL("pdh.dll", winmode=0x00000800)
        self._bind("PdhOpenQueryW", (ctypes.c_wchar_p, ctypes.c_size_t, ctypes.POINTER(c_void_p)))
        self._bind("PdhAddEnglishCounterW", (c_void_p, ctypes.c_wchar_p, ctypes.c_size_t, ctypes.POINTER(c_void_p)))
        self._bind("PdhCollectQueryData", (c_void_p,))
        self._bind("PdhGetFormattedCounterValue", (c_void_p, ctypes.c_uint32, c_void_p, ctypes.POINTER(_FormattedValue)))
        self._bind("PdhCloseQuery", (c_void_p,))
        self.query = c_void_p()
        self.counters = []
        if self.lib.PdhOpenQueryW(None, 0, byref(self.query)):
            raise FileNotFoundError("Windows PDH query could not be opened")
        try:
            for path, name, category, unit, canonical in _COUNTERS:
                handle = c_void_p()
                if self.lib.PdhAddEnglishCounterW(self.query, path, 0, byref(handle)) == 0:
                    self.counters.append((handle, name, category, unit, canonical))
            if not self.counters:
                raise FileNotFoundError("Windows PDH counters are unavailable")
        except Exception:
            self.close()
            raise

    def _bind(self, name: str, args: tuple) -> None:
        method = getattr(self.lib, name)
        method.argtypes = args
        method.restype = c_long

    def read(self) -> list[dict]:
        if self.lib.PdhCollectQueryData(self.query):
            raise FileNotFoundError("Windows PDH sample is unavailable")
        records = []
        for handle, name, category, unit, canonical in self.counters:
            value = _FormattedValue()
            if self.lib.PdhGetFormattedCounterValue(handle, 0x00000200, None, byref(value)):
                continue
            if value.status not in (0, 1) or not math.isfinite(value.value):
                continue
            records.append({"id": canonical, "name": name, "category": category,
                            "unit": unit, "canonical_key": canonical, "value": value.value})
        return records

    def close(self) -> None:
        if self.query:
            self.lib.PdhCloseQuery(self.query)
            self.query = c_void_p()


class WindowsPdhProvider(SensorProvider):
    name = "Windows PDH"

    def __init__(self, reader=None) -> None:
        super().__init__()
        self.reader = reader
        self._retry_at = 0.0

    def _read_values(self) -> tuple[SensorValue, ...]:
        if self.reader is None:
            if time.monotonic() < self._retry_at:
                raise FileNotFoundError("Windows PDH is unavailable")
            try:
                self.reader = PdhReader()
            except UnsupportedHardwareError:
                raise
            except (FileNotFoundError, OSError, AttributeError) as exc:
                self._retry_at = time.monotonic() + 30.0
                raise FileNotFoundError(str(exc)) from exc
        rows = self.reader.read()
        stamp = time.time()
        return tuple(SensorValue(
            SensorDefinition(row["id"], self.name, row["name"], row["category"],
                             row["unit"], row["canonical_key"]), row["value"], stamp,
        ) for row in rows)

    def close(self) -> None:
        if self.reader is not None:
            self.reader.close()
            self.reader = None
