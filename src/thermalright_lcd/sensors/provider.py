from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
import time

from .models import SensorValue


class ProviderHealth(str, Enum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    STALE = "stale"
    RECONNECTING = "reconnecting"
    ERROR = "error"
    MISSING_SOFTWARE = "missing_software"
    UNSUPPORTED = "unsupported"


class MissingSoftwareError(FileNotFoundError):
    """A required driver, package, or companion application is absent."""


class UnsupportedHardwareError(FileNotFoundError):
    """The API is present but this device cannot supply the requested data."""


@dataclass(frozen=True, slots=True)
class ProviderStatus:
    name: str
    available: bool
    last_error: str = ""
    latency_ms: float = 0.0
    values_read: int = 0
    health: str = ProviderHealth.UNAVAILABLE.value
    last_success_timestamp: float = 0.0


class SensorProvider(ABC):
    """Failure-containing boundary for a read-only sensor source."""

    name = "unknown"

    def __init__(self) -> None:
        self.status = ProviderStatus(self.name, False)
        self._ever_available = False

    def poll(self) -> tuple[SensorValue, ...]:
        started = time.perf_counter()
        try:
            values = tuple(self._read_values())
            latency = (time.perf_counter() - started) * 1000
            succeeded_at = time.time();self._ever_available = True
            self.status = ProviderStatus(self.name, True, latency_ms=latency, values_read=len(values), health=ProviderHealth.AVAILABLE.value, last_success_timestamp=succeeded_at)
            return values
        except MissingSoftwareError as exc:
            self.status = ProviderStatus(self.name, False, str(exc),
                                         (time.perf_counter() - started) * 1000,
                                         health=ProviderHealth.MISSING_SOFTWARE.value,
                                         last_success_timestamp=self.status.last_success_timestamp)
            return ()
        except UnsupportedHardwareError as exc:
            self.status = ProviderStatus(self.name, False, str(exc),
                                         (time.perf_counter() - started) * 1000,
                                         health=ProviderHealth.UNSUPPORTED.value,
                                         last_success_timestamp=self.status.last_success_timestamp)
            return ()
        except (FileNotFoundError, PermissionError) as exc:
            health=ProviderHealth.RECONNECTING.value if self._ever_available else ProviderHealth.UNAVAILABLE.value
            self.status = ProviderStatus(self.name, False, str(exc), (time.perf_counter() - started) * 1000, health=health, last_success_timestamp=self.status.last_success_timestamp)
            return ()
        except Exception as exc:  # provider corruption must not affect another provider/media
            self.status = ProviderStatus(self.name, False, f"{type(exc).__name__}: {exc}", (time.perf_counter() - started) * 1000, health=ProviderHealth.ERROR.value, last_success_timestamp=self.status.last_success_timestamp)
            return ()

    @abstractmethod
    def _read_values(self) -> tuple[SensorValue, ...] | list[SensorValue]: ...
