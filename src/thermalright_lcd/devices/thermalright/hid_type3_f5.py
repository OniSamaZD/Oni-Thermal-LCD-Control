"""HID Type 3 / F5 — 0416:5406 (WinUSB on Windows) and 0418:5303 / 0418:5304.

Handshake: 1040 bytes = 16-byte header ``F5 00 01 00 BC FF B6 C8 00 00 00 00
00 04 00 00`` + 1024 zero bytes; the reply is 1024 bytes.  ``reply[0]`` is the
panel identity: ``0x36`` (320x240, 153 600-byte frames), ``0x65`` / ``0x66``
(320x320, 204 800-byte frames).  The 4-byte serial is ``reply[10:14]``.

Frame: 16-byte header ``F5 01 01 00 BC FF B6 C8 00 00 00 00 <len:u32>`` and
the raw RGB565 payload in ONE write, followed by a 16-byte acknowledgement.
The ``BC FF B6 C8`` constant is not a checksum.
"""
from __future__ import annotations

import struct

from .common import FamilyAdapter, FramePlan, HandshakeRejected, PanelIdentity, UnknownPanel
from .profiles import F5_IDENTITIES, f5_profile

COMMAND_PREFIX = bytes.fromhex("f5000100bcffb6c8")
FRAME_PREFIX = bytes.fromhex("f5010100bcffb6c8")
RESPONSE = 1024
ACK = 16


class HidType3F5Adapter(FamilyAdapter):
    family = "hid-type3-f5"
    transport = "winusb"
    handshake_read_size = RESPONSE

    def handshake_request(self, vid_pid: str) -> bytes:
        return COMMAND_PREFIX + bytes(4) + struct.pack("<I", RESPONSE) + bytes(RESPONSE)

    def parse_handshake(self, vid_pid: str, response: bytes) -> PanelIdentity:
        if len(response) < 14:
            raise HandshakeRejected("F5 reply is shorter than 14 bytes")
        if response[0] not in F5_IDENTITIES:
            raise UnknownPanel(f"F5 identity 0x{response[0]:02x} is not a published panel")
        profile = f5_profile(response[0])
        if profile is None:  # pragma: no cover - table invariant
            raise UnknownPanel("F5 identity has no profile")
        return PanelIdentity(self.family, vid_pid.lower(), profile, code=response[0],
                             serial=response[10:14].hex().upper(), details=(("reply_1", response[1]),))

    def build_frame(self, identity: PanelIdentity, payload: bytes) -> FramePlan:
        self.check_payload(identity, payload)
        header = FRAME_PREFIX + bytes(4) + struct.pack("<I", len(payload))
        return FramePlan((header + payload,), ACK, len(payload))

    def validate_ack(self, identity: PanelIdentity, ack: bytes) -> None:
        if len(ack) < ACK:
            from .common import AckError
            raise AckError("F5 acknowledgement shorter than 16 bytes")


ADAPTER = HidType3F5Adapter()
