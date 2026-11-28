"""Lifecycle-managed, read-only evidence analysis for unsupported displays.

The engine deliberately accepts only the SafeScanner surface.  It has no
dependency on sessions, encoders, output transports, or protocol writers.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
import threading
from typing import Callable

from .diagnostics import MatchState, ScanResult
from .devices.catalog import catalog_models


ENGINE_SCHEMA_VERSION = "oni-display-discovery/1"


class EngineState(str, Enum):
    OFF = "OFF"
    STARTING = "STARTING"
    DISCOVERING = "DISCOVERING"
    ANALYZING = "ANALYZING"
    PACKAGING = "PACKAGING"
    COMPLETE = "COMPLETE"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class Readiness(str, Enum):
    IMPLEMENTATION_READY = "IMPLEMENTATION_READY"
    IDENTITY_READY_PROTOCOL_MISSING = "IDENTITY_READY_PROTOCOL_MISSING"
    CAPTURE_REQUIRED = "CAPTURE_REQUIRED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


@dataclass(frozen=True, slots=True)
class ProtocolCandidate:
    family: str
    confidence: str
    evidence: tuple[str, ...]
    missing_proof: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ResolutionEvidence:
    width: int
    height: int
    confidence: str
    source: str


@dataclass(frozen=True, slots=True)
class CapabilityAssessment:
    readiness: Readiness
    reason: str
    catalog_classification: str
    protocol_candidates: tuple[ProtocolCandidate, ...]
    resolution_evidence: tuple[ResolutionEvidence, ...]
    missing_evidence: tuple[str, ...]
    capture_required: bool
    capture_plan: tuple[str, ...]
    safety_restrictions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DiscoveryEvidence:
    result: ScanResult
    assessment: CapabilityAssessment


@dataclass(frozen=True, slots=True)
class DiscoverySnapshot:
    schema: str
    evidence: tuple[DiscoveryEvidence, ...]
    stages: tuple[str, ...]
    completed_cleanly: bool
    intentional_device_writes: int = 0

    @property
    def results(self) -> tuple[ScanResult, ...]:
        return tuple(item.result for item in self.evidence)


@dataclass(frozen=True, slots=True)
class EngineDiagnostics:
    state: EngineState
    active_workers: int
    active_handles: int
    active_timers: int
    transitions: tuple[str, ...]


_PROHIBITED = (
    "No HID, control, bulk, serial, SCSI, framebuffer, JPEG, brightness, reset, firmware, or bootloader writes.",
    "No guessed initialization, protocol replay, fuzzing, driver changes, or USB mode switching.",
    "Catalog similarity never authorizes device traffic.",
)


def _protocol_candidates(result: ScanResult) -> tuple[ProtocolCandidate, ...]:
    fp = result.fingerprint
    candidates: list[ProtocolCandidate] = []
    families = tuple(dict.fromkeys(result.match.possible_protocol_families))
    for family in families:
        evidence = [f"Catalog associates {fp.vid_pid.upper()} with {family}."]
        if family in fp.transport_types:
            evidence.append(f"Windows observed the matching {family} transport.")
        endpoints = [ep for interface in fp.interfaces for ep in interface.endpoints]
        if endpoints:
            evidence.append("Read-only descriptor metadata exposed endpoint topology.")
        candidates.append(ProtocolCandidate(
            family=family, confidence="HIGH" if result.match.protocol_verification != "REQUIRED" else "MEDIUM",
            evidence=tuple(evidence),
            missing_proof=() if result.match.protocol_verification != "REQUIRED" else
                ("model-specific initialization/startup response", "frame command and payload format", "ACK/status behavior"),
        ))
    return tuple(candidates)


def assess_result(result: ScanResult) -> CapabilityAssessment:
    candidates = _protocol_candidates(result)
    by_key = {model.key: model for model in catalog_models()}
    resolution: list[ResolutionEvidence] = []
    for key in result.match.candidates:
        model = by_key.get(key)
        if model is not None:
            confidence = "EXISTING_ONI_VERIFIED" if result.match.state is MatchState.EXACT_IDENTITY_MATCH and model.status == "Verified" else "CATALOG_REFERENCE"
            resolution.extend(ResolutionEvidence(width, height, confidence, key) for width, height in model.resolutions)
    if result.match.state is MatchState.EXACT_IDENTITY_MATCH and result.match.protocol_verification != "REQUIRED":
        readiness = Readiness.IMPLEMENTATION_READY
        reason = "Existing ONI lifecycle evidence uniquely identifies an already implemented device contract."
        missing: tuple[str, ...] = ()
    elif result.match.state is MatchState.EXACT_IDENTITY_MATCH:
        readiness = Readiness.IDENTITY_READY_PROTOCOL_MISSING
        reason = "Identity is unique, but safe output protocol evidence is incomplete."
        missing = ("validated initialization sequence", "frame/payload contract", "ACK/status behavior")
    elif candidates:
        readiness = Readiness.CAPTURE_REQUIRED
        reason = "Passive evidence suggests a protocol family but cannot prove a safe output contract."
        missing = tuple(dict.fromkeys(part for item in candidates for part in item.missing_proof))
    else:
        readiness = Readiness.INSUFFICIENT_EVIDENCE
        reason = "Passive identity and descriptor evidence does not identify a protocol family."
        missing = ("unique model identity", "transport/protocol family", "native render geometry", "frame and ACK contract")
    capture = readiness in {Readiness.IDENTITY_READY_PROTOCOL_MISSING, Readiness.CAPTURE_REQUIRED}
    plan = (
        "Close ONI output sessions and the manufacturer's application.",
        "Start a trusted USB capture tool manually; ONI does not install capture drivers.",
        "Open the manufacturer's official application and display one known static image.",
        "Wait several seconds, change to a second known image, then stop output.",
        "Stop capture and include the PCAP/PCAPNG plus application version and action timeline.",
        "Redact usernames, serial numbers, host paths, and unrelated USB traffic before public sharing.",
    ) if capture else ()
    classification = {
        MatchState.EXACT_IDENTITY_MATCH: "EXACT_MATCH",
        MatchState.POSSIBLE_FAMILY_MATCH: "STRONG_CANDIDATE",
        MatchState.AMBIGUOUS: "AMBIGUOUS",
        MatchState.UNKNOWN: "NO_MATCH",
    }[result.match.state]
    return CapabilityAssessment(readiness, reason, classification, candidates, tuple(resolution), missing, capture, plan, _PROHIBITED)


class DisplayDiscoveryEngine:
    """One bounded scan session. Completed evidence is immutable; resources are not."""
    def __init__(self, scanner, *, stage_callback: Callable[[EngineState], None] | None = None):
        self._scanner = scanner
        self._stage_callback = stage_callback
        self._state = EngineState.OFF
        self._cancel = threading.Event()
        self._running = False
        self._transitions: list[str] = [EngineState.OFF.value]
        self._lock = threading.Lock()

    @property
    def state(self) -> EngineState:
        return self._state

    @property
    def diagnostics(self) -> EngineDiagnostics:
        return EngineDiagnostics(self._state, int(self._running), 0, 0, tuple(self._transitions))

    def _transition(self, state: EngineState) -> None:
        self._state = state
        self._transitions.append(state.value)
        if self._stage_callback:
            self._stage_callback(state)

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> DiscoverySnapshot | None:
        with self._lock:
            if self._running:
                raise RuntimeError("discovery engine session is already active")
            self._running = True
        try:
            self._transition(EngineState.STARTING)
            if self._cancel.is_set(): return self._cancelled()
            self._transition(EngineState.DISCOVERING)
            results = tuple(self._scanner.scan())
            if self._cancel.is_set(): return self._cancelled()
            self._transition(EngineState.ANALYZING)
            evidence = tuple(DiscoveryEvidence(item, assess_result(item)) for item in results)
            if self._cancel.is_set(): return self._cancelled()
            self._transition(EngineState.PACKAGING)
            stages = tuple(self._transitions + [EngineState.COMPLETE.value, EngineState.OFF.value])
            snapshot = DiscoverySnapshot(ENGINE_SCHEMA_VERSION, evidence, stages, True)
            self._transition(EngineState.COMPLETE)
            return snapshot
        except Exception:
            self._transition(EngineState.FAILED)
            raise
        finally:
            self._running = False
            self._transition(EngineState.OFF)

    def _cancelled(self) -> None:
        self._transition(EngineState.CANCELLED)
        return None


def assessment_dict(value: CapabilityAssessment) -> dict:
    data = asdict(value)
    data["readiness"] = value.readiness.value
    return data
