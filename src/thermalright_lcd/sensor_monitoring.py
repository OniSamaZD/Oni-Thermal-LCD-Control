"""Bounded, read-only telemetry history for the Hardware Monitor page.

Acquisition remains owned by CachedSensorService.  This module only consumes
already available snapshots and never opens a provider or display session.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
from typing import Iterable

from .sensors.models import SensorValue


MAX_TRACKED_SENSORS = 8
MAX_HISTORY_SECONDS = 3600


@dataclass(frozen=True, slots=True)
class HistoryStats:
    minimum: float | None
    maximum: float | None
    average: float | None
    count: int


class SensorHistory:
    """One-hour, selected-sensor-only history with bounded storage."""

    def __init__(self, *, capacity: int = MAX_HISTORY_SECONDS, max_sensors: int = MAX_TRACKED_SENSORS) -> None:
        self.capacity = max(2, min(MAX_HISTORY_SECONDS, int(capacity)))
        self.max_sensors = max(1, min(MAX_TRACKED_SENSORS, int(max_sensors)))
        self._selected: tuple[str, ...] = ()
        self._series: dict[str, deque[tuple[float, float]]] = {}
        self._last_timestamp: float | None = None

    @property
    def selected(self) -> tuple[str, ...]:
        return self._selected

    def select(self, qualified_ids: Iterable[str]) -> None:
        selected = tuple(dict.fromkeys(str(qid) for qid in qualified_ids if qid))[: self.max_sensors]
        self._selected = selected
        self._series = {qid: self._series.get(qid, deque(maxlen=self.capacity)) for qid in selected}

    def append(self, values: Iterable[SensorValue], timestamp: float) -> bool:
        timestamp = float(timestamp)
        if self._last_timestamp is not None and timestamp <= self._last_timestamp:
            return False
        self._last_timestamp = timestamp
        if not self._selected:
            return False
        chosen = set(self._selected)
        changed = False
        for reading in values:
            qid = reading.definition.qualified_id
            if qid not in chosen or not reading.is_usable(now=timestamp):
                continue
            try:
                value = float(reading.value)
            except (TypeError, ValueError):
                continue
            if math.isfinite(value):
                self._series[qid].append((timestamp, value))
                changed = True
        return changed

    def samples(self, qualified_id: str, *, now: float, seconds: int) -> tuple[tuple[float, float], ...]:
        cutoff = float(now) - max(1, min(MAX_HISTORY_SECONDS, int(seconds)))
        return tuple(point for point in self._series.get(qualified_id, ()) if point[0] >= cutoff)

    def stats(self, qualified_id: str, *, now: float, seconds: int) -> HistoryStats:
        points = self.samples(qualified_id, now=now, seconds=seconds)
        if not points:
            return HistoryStats(None, None, None, 0)
        numbers = [value for _, value in points]
        return HistoryStats(min(numbers), max(numbers), sum(numbers) / len(numbers), len(numbers))

    @property
    def sample_count(self) -> int:
        return sum(map(len, self._series.values()))
