"""Explicit offline QA values; these are never runtime sensor readings."""

from __future__ import annotations

from types import MappingProxyType


QA_DATASETS = MappingProxyType({
    "NORMAL": MappingProxyType({
        "cpu.model": "AMD Ryzen 9 9950X3D", "gpu.model": "NVIDIA GeForce RTX 5080",
        "cpu.temperature": 64.2, "cpu.usage": 57.0, "cpu.clock": 5125,
        "gpu.temperature": 70.5, "gpu.usage": 76.0, "gpu.clock": 2670,
        "memory.usage": 62.0, "memory.total": 64.0,
        "gpu.memory_usage": 44.0, "gpu.memory_total": 24.0, "game.fps": 142.0,
    }),
    "WORST_CASE": MappingProxyType({
        "cpu.model": "AMD Ryzen Threadripper PRO 7995WX 96-Cores Processor",
        "gpu.model": "NVIDIA GeForce RTX 5090 Professional Graphics Adapter",
        "cpu.temperature": 999.9, "cpu.usage": 100.0, "cpu.clock": 99999,
        "gpu.temperature": 999.9, "gpu.usage": 100.0, "gpu.clock": 99999,
        "memory.usage": 100.0, "memory.total": 1024.0,
        "gpu.memory_usage": 100.0, "gpu.memory_total": 128.0, "game.fps": 9999.0,
    }),
    "MISSING": MappingProxyType({}),
    "LONG": MappingProxyType({
        "cpu.model": "AMD Ryzen Threadripper PRO 7995WX 96-Cores Processor",
        "gpu.model": "NVIDIA GeForce RTX 5090 Professional Graphics Adapter with Extended Name",
        "cpu.temperature": 64.2, "cpu.usage": 57.0, "cpu.clock": 5125,
        "gpu.temperature": 70.5, "gpu.usage": 76.0, "gpu.clock": 2670,
        "memory.usage": 62.0, "memory.total": 64.0,
        "gpu.memory_usage": 44.0, "gpu.memory_total": 24.0, "game.fps": 142.0,
    }),
})

QA_HISTORY = MappingProxyType({
    "cpu.usage": tuple(35 + ((index * 7) % 45) for index in range(60)),
    "gpu.usage": tuple(42 + ((index * 11) % 50) for index in range(60)),
})
