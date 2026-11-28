"""Read-only NVIDIA Management Library sensor provider.

The driver DLL is loaded from Windows System32 only.  No NVML setter or
device-control entry point is bound, and unsupported readings are omitted.
"""

from __future__ import annotations

import ctypes
from ctypes import byref, c_char, c_uint, c_ulonglong, c_void_p
import os
import time

from .models import SensorDefinition, SensorValue
from .provider import SensorProvider, UnsupportedHardwareError


class _Utilization(ctypes.Structure):
    _fields_ = (("gpu", c_uint), ("memory", c_uint))


class _Memory(ctypes.Structure):
    _fields_ = (("total", c_ulonglong), ("free", c_ulonglong), ("used", c_ulonglong))


class NvmlReader:
    """Small NVML query boundary; library lifetime is process-local."""

    def __init__(self) -> None:
        if os.name != "nt":
            raise UnsupportedHardwareError("NVIDIA NVML requires Windows")
        # LOAD_LIBRARY_SEARCH_SYSTEM32 prevents an untrusted cwd/PATH DLL.
        self.lib = ctypes.WinDLL("nvml.dll", winmode=0x00000800)
        self._bind("nvmlInit_v2", ())
        self._bind("nvmlShutdown", ())
        self._bind("nvmlDeviceGetCount_v2", (ctypes.POINTER(c_uint),))
        self._bind("nvmlDeviceGetHandleByIndex_v2", (c_uint, ctypes.POINTER(c_void_p)))
        self._bind("nvmlDeviceGetName", (c_void_p, ctypes.POINTER(c_char), c_uint))
        self._bind("nvmlDeviceGetTemperature", (c_void_p, c_uint, ctypes.POINTER(c_uint)))
        self._bind("nvmlDeviceGetUtilizationRates", (c_void_p, ctypes.POINTER(_Utilization)))
        self._bind("nvmlDeviceGetClockInfo", (c_void_p, c_uint, ctypes.POINTER(c_uint)))
        self._bind("nvmlDeviceGetMemoryInfo", (c_void_p, ctypes.POINTER(_Memory)))
        self._bind("nvmlDeviceGetPowerUsage", (c_void_p, ctypes.POINTER(c_uint)))
        self._initialized = False
        self._check(self.lib.nvmlInit_v2(), "initialize")
        self._initialized = True

    def _bind(self, name: str, arguments: tuple) -> None:
        function = getattr(self.lib, name)
        function.argtypes = arguments
        function.restype = ctypes.c_int

    @staticmethod
    def _check(result: int, operation: str) -> None:
        if result:
            raise OSError(f"NVML {operation} failed (code {result})")

    def read(self) -> list[dict]:
        count = c_uint()
        self._check(self.lib.nvmlDeviceGetCount_v2(byref(count)), "device count")
        if count.value == 0:
            raise UnsupportedHardwareError("NVIDIA NVML found no supported GPU")
        records: list[dict] = []
        for index in range(min(count.value, 16)):
            handle = c_void_p()
            if self.lib.nvmlDeviceGetHandleByIndex_v2(index, byref(handle)):
                continue
            name_buffer = ctypes.create_string_buffer(128)
            name = f"NVIDIA GPU {index}"
            if self.lib.nvmlDeviceGetName(handle, name_buffer, len(name_buffer)) == 0:
                name = name_buffer.value.decode("utf-8", "replace").strip() or name
            prefix = f"gpu.{index}"
            records.append({"id": f"{prefix}.model", "name": "GPU Model", "category": name,
                            "unit": "", "value": name, "canonical_key": "gpu.model"})

            def scalar(function_name: str, label: str, canonical: str, unit: str, *arguments) -> None:
                value = c_uint()
                function = getattr(self.lib, function_name)
                if function(handle, *arguments, byref(value)) == 0:
                    records.append({"id": f"{prefix}.{canonical}", "name": label, "category": name,
                                    "unit": unit, "value": value.value, "canonical_key": canonical})

            scalar("nvmlDeviceGetTemperature", "GPU Temperature", "gpu.temperature", "°C", 0)
            scalar("nvmlDeviceGetClockInfo", "GPU Core Clock", "gpu.clock", "MHz", 0)
            scalar("nvmlDeviceGetClockInfo", "GPU Memory Clock", "gpu.memory_clock", "MHz", 2)
            utilization = _Utilization()
            if self.lib.nvmlDeviceGetUtilizationRates(handle, byref(utilization)) == 0:
                records.append({"id": f"{prefix}.usage", "name": "GPU Utilization", "category": name,
                                "unit": "%", "value": utilization.gpu, "canonical_key": "gpu.usage"})
            memory = _Memory()
            if self.lib.nvmlDeviceGetMemoryInfo(handle, byref(memory)) == 0:
                for label, field, canonical in (("VRAM Used", memory.used, "gpu.memory_used"),
                                                ("VRAM Total", memory.total, "gpu.memory_total")):
                    records.append({"id": f"{prefix}.{canonical}", "name": label, "category": name,
                                    "unit": "GB", "value": round(field / (1024 ** 3), 2), "canonical_key": canonical})
            power = c_uint()
            if self.lib.nvmlDeviceGetPowerUsage(handle, byref(power)) == 0:
                records.append({"id": f"{prefix}.power", "name": "GPU Power", "category": name,
                                "unit": "W", "value": round(power.value / 1000, 2), "canonical_key": "gpu.power"})
        return records

    def close(self) -> None:
        if self._initialized:
            self.lib.nvmlShutdown()
            self._initialized = False


class NvmlProvider(SensorProvider):
    name = "NVIDIA NVML"

    def __init__(self, reader=None) -> None:
        super().__init__()
        self.reader = reader
        self._retry_at = 0.0

    def _read_values(self) -> tuple[SensorValue, ...]:
        if self.reader is None:
            if time.monotonic() < self._retry_at:
                raise FileNotFoundError("NVML driver not available")
            try:
                self.reader = NvmlReader()
            except UnsupportedHardwareError:
                raise
            except (OSError, AttributeError) as exc:
                self._retry_at = time.monotonic() + 30.0
                raise FileNotFoundError(f"NVML driver not available: {exc}") from exc
        try:
            records = self.reader.read()
        except OSError:
            self.reader.close()
            self.reader = None
            raise
        stamp = time.time()
        return tuple(SensorValue(
            SensorDefinition(str(row["id"]), self.name, str(row["name"]),
                             str(row["category"]), str(row["unit"]), str(row["canonical_key"])),
            row["value"], stamp,
        ) for row in records)

    def close(self) -> None:
        if self.reader is not None:
            self.reader.close()
            self.reader = None
