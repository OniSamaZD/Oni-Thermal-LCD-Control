"""Read-only Core Temp shared-memory adapter, per the publisher's v2 SDK.

Core Temp is optional. A missing mapping, invalid structure, or unsupported
field never becomes a synthetic live sensor value.
"""

from __future__ import annotations

import ctypes
import math
import time

from .models import SensorDefinition, SensorValue
from .provider import SensorProvider
from .shared_memory import ReadOnlyNamedMemoryReader


class _CoreTempData(ctypes.Structure):
    _pack_ = 4
    _fields_ = (
        ("load", ctypes.c_uint32 * 256), ("tj_max", ctypes.c_uint32 * 128),
        ("core_count", ctypes.c_uint32), ("cpu_count", ctypes.c_uint32),
        ("temperature", ctypes.c_float * 256), ("vid", ctypes.c_float),
        ("cpu_speed", ctypes.c_float), ("fsb_speed", ctypes.c_float),
        ("multiplier", ctypes.c_float), ("cpu_name", ctypes.c_char * 100),
        ("fahrenheit", ctypes.c_uint8), ("delta_to_tjmax", ctypes.c_uint8),
        ("tdp_supported", ctypes.c_uint8), ("power_supported", ctypes.c_uint8),
        ("structure_version", ctypes.c_uint32),
        ("tdp", ctypes.c_uint32 * 128), ("power", ctypes.c_float * 128),
        ("multipliers", ctypes.c_float * 256),
    )


class CoreTempReader:
    def __init__(self, reader=None) -> None:
        self.reader = reader or ReadOnlyNamedMemoryReader(
            "CoreTempMappingObjectEx", ctypes.sizeof(_CoreTempData))

    def read(self) -> list[dict]:
        raw = self.reader.read()
        if len(raw) < ctypes.sizeof(_CoreTempData):
            raise FileNotFoundError("Core Temp shared-memory structure is incomplete")
        data = _CoreTempData.from_buffer_copy(raw)
        if data.structure_version != 2 or not 1 <= data.core_count <= 256 or not 1 <= data.cpu_count <= 128:
            raise FileNotFoundError("Core Temp shared-memory layout is unsupported")
        output = []
        def add(key, name, value, unit):
            if isinstance(value, (float, int)) and math.isfinite(value):
                output.append({"id": key, "name": name, "category": "CPU",
                               "unit": unit, "canonical_key": key, "value": value})

        model = bytes(data.cpu_name).split(b"\0", 1)[0].decode("utf-8", "replace").strip()
        if model:
            output.append({"id": "cpu.model", "name": "CPU Model", "category": "CPU",
                           "unit": "", "canonical_key": "cpu.model", "value": model})
        count = min(data.core_count * data.cpu_count, 256)
        temperatures = []
        loads = []
        for index in range(count):
            temperature = float(data.temperature[index])
            if data.delta_to_tjmax:
                temperature = float(data.tj_max[min(index // data.core_count, 127)]) - temperature
            elif data.fahrenheit:
                temperature = (temperature - 32.0) * 5.0 / 9.0
            if math.isfinite(temperature) and -20 <= temperature <= 150:
                temperatures.append(temperature)
            if 0 <= data.load[index] <= 100:
                loads.append(data.load[index])
        if temperatures:
            add("cpu.temperature", "CPU Temperature", round(sum(temperatures) / len(temperatures), 2), "°C")
        if loads:
            add("cpu.usage", "CPU Utilization", round(sum(loads) / len(loads), 2), "%")
        if 0 < data.cpu_speed < 100000:
            add("cpu.clock", "CPU Clock", round(float(data.cpu_speed), 2), "MHz")
        if data.power_supported and 0 <= data.power[0] < 10000:
            add("cpu.power", "CPU Power", round(float(data.power[0]), 2), "W")
        return output


class CoreTempProvider(SensorProvider):
    name = "Core Temp"

    def __init__(self, reader=None) -> None:
        super().__init__()
        self.reader = reader or CoreTempReader()

    def _read_values(self) -> tuple[SensorValue, ...]:
        stamp = time.time()
        return tuple(SensorValue(
            SensorDefinition(row["id"], self.name, row["name"], row["category"],
                             row["unit"], row["canonical_key"]), row["value"], stamp,
        ) for row in self.reader.read())
