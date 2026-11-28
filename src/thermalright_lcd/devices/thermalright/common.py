"""Shared abstractions for the Thermalright LCD protocol families.

Every family adapter is a stateless translator between protocol bytes and
:class:`PanelIdentity` / :class:`FramePlan`.  Adapters never enumerate USB,
never open handles and never sleep; :class:`PanelSession` drives an injected,
identity-validated transport.  That keeps protocol logic testable offline and
lets the existing ONI transports (WinUSB, HID, SCSI pass-through) stay the only
code that touches hardware.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum

from .profiles import PanelProfile


class SupportStatus(str, Enum):
    VERIFIED = "VERIFIED"          # physically validated on ONI hardware
    EXPERIMENTAL = "EXPERIMENTAL"  # complete protocol, simulation-tested, needs hardware
    UNSUPPORTED = "UNSUPPORTED"    # identity known, protocol/transport incomplete or conflicting


class ProtocolError(RuntimeError):
    """A device answered, but not with a valid protocol message."""


class HandshakeRejected(ProtocolError):
    pass


class DeviceBooting(ProtocolError):
    """The panel reported its boot signature; retry later, never send frames."""


class UnknownPanel(ProtocolError):
    """Valid handshake, but PM/SUB/identity is not on the published ladder."""


class AckError(ProtocolError):
    pass


BOOT_SIGNATURE = b"\xa1\xa2\xa3\xa4"


@dataclass(frozen=True, slots=True)
class PanelIdentity:
    family: str
    vid_pid: str
    profile: PanelProfile
    pm: int | None = None
    sub: int | None = None
    serial: str = ""
    code: int | None = None          # SCSI poll byte / F5 identity byte
    details: tuple[tuple[str, int], ...] = ()

    @property
    def size(self) -> tuple[int, int]:
        return self.profile.size

    @property
    def wire_size(self) -> tuple[int, int]:
        return self.profile.wire_size

    @property
    def pixel_format(self) -> str:
        return self.profile.pixel_format


@dataclass(frozen=True, slots=True)
class FramePlan:
    """Everything a session must do to deliver one frame."""
    writes: tuple[bytes, ...]
    ack_size: int | None = None
    payload_bytes: int = 0
    notes: tuple[str, ...] = field(default=())

    @property
    def total_bytes(self) -> int:
        return sum(len(item) for item in self.writes)


class FamilyAdapter(ABC):
    """One protocol family.  Subclasses hold constants only."""
    family: str = ""
    transport: str = ""                 # "winusb" | "hid" | "scsi"
    handshake_read_size: int = 0

    @abstractmethod
    def handshake_request(self, vid_pid: str) -> bytes: ...

    @abstractmethod
    def parse_handshake(self, vid_pid: str, response: bytes) -> PanelIdentity: ...

    @abstractmethod
    def build_frame(self, identity: PanelIdentity, payload: bytes) -> FramePlan: ...

    def validate_ack(self, identity: PanelIdentity, ack: bytes) -> None:
        return None

    def read_size(self, vid_pid: str) -> int:
        return self.handshake_read_size

    @staticmethod
    def check_payload(identity: PanelIdentity, payload: bytes) -> None:
        if not payload:
            raise ValueError("frame payload is empty")
        if identity.pixel_format.startswith("rgb565"):
            if len(payload) != identity.profile.rgb565_bytes:
                raise ValueError(f"RGB565 payload must be exactly {identity.profile.rgb565_bytes} bytes")
        elif payload[:2] != b"\xff\xd8":
            raise ValueError("JPEG payload must start with an SOI marker")


class PanelSession:
    """Generic bounded session over an injected WinUSB/HID transport.

    ``transport`` follows ONI's UsbTransport contract (``open``, ``write``,
    ``read``, ``close``; optional ``discover``/``revalidate``).  Any transport
    exception closes the session before it propagates, so a disconnect can
    never leave a half-open handle behind.
    """

    def __init__(self, adapter: FamilyAdapter, vid_pid: str, transport, out_endpoint: str, in_endpoint: str,
                 *, timeout_ms: int = 5000, max_frame_writes: int = 4096):
        self.adapter = adapter
        self.vid_pid = vid_pid.lower()
        self.transport = transport
        self.out_endpoint = out_endpoint
        self.in_endpoint = in_endpoint
        self.timeout_ms = timeout_ms
        self.max_frame_writes = max_frame_writes
        self.identity: PanelIdentity | None = None
        self.writes = 0
        self._opened = False

    def open(self) -> PanelIdentity:
        if self._opened and self.identity is not None:
            return self.identity
        discover = getattr(self.transport, "discover", None)
        if discover:
            found = discover()
            revalidate = getattr(self.transport, "revalidate", None)
            if revalidate:
                revalidate(found)
        self.transport.open(self.timeout_ms)
        try:
            request = self.adapter.handshake_request(self.vid_pid)
            if self.transport.write(self.out_endpoint, request, self.timeout_ms) < len(request):
                raise ProtocolError("short handshake write")
            response = self.transport.read(self.in_endpoint, self.adapter.read_size(self.vid_pid), self.timeout_ms)
            self.identity = self.adapter.parse_handshake(self.vid_pid, bytes(response or b""))
            self._opened = True
            return self.identity
        except BaseException:
            self._safe_close()
            raise

    def send(self, payload: bytes) -> int:
        identity = self.open()
        return self.deliver(self.adapter.build_frame(identity, payload))

    def deliver(self, plan: FramePlan) -> int:
        identity = self.open()
        if self.writes + len(plan.writes) > self.max_frame_writes:
            raise ProtocolError("panel write budget exceeded")
        total = 0
        try:
            for packet in plan.writes:
                written = self.transport.write(self.out_endpoint, packet, self.timeout_ms)
                if written < len(packet):
                    raise ProtocolError("short frame write")
                total += len(packet)
                self.writes += 1
            if plan.ack_size:
                ack = self.transport.read(self.in_endpoint, plan.ack_size, self.timeout_ms)
                if not ack:
                    raise AckError("missing frame acknowledgement")
                self.adapter.validate_ack(identity, bytes(ack))
        except BaseException:
            self._safe_close()
            raise
        return total

    def _safe_close(self) -> None:
        self._opened = False
        try:
            self.transport.close(self.timeout_ms)
        except Exception:
            pass

    def close(self) -> None:
        if self._opened:
            self.transport.close(self.timeout_ms)
        self._opened = False
