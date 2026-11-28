"""Standard USB Bulk ("ChiZhu", magic 0x12345678) — VID/PID 87AD:70DB.

Handshake: 64 bytes, ``12 34 56 78`` at 0 and ``u32 1`` at 56; the reply is
up to 1024 bytes.  PM is ``reply[24]`` (0 = no panel) and SUB ``reply[36]``.
``reply[4:20]`` holds an ASCII firmware identifier such as ``SSCRM-V1``;
``A1 A2 A3 A4`` there means the panel is still booting.

SUB offset: the vendor's USBLCDNEW worker forwards ``reply[36]`` as SUB.  An
older community reference read offset 28; the real Frozen Warframe Ultra
capture (offset 36 = 1, i.e. PM 6 / SUB 1 = "Frozen Warframe Ultra") and the
independent trvision project both confirm 36.

Frame: 64-byte header — magic, command (2 JPEG / 3 RGB565), width, height,
``u32 2`` at 56, payload length at 60 — then the payload, written in 16 KiB
pieces with a zero-length packet when the total is a multiple of 512.  The
firmware blanks the panel when frames stop, so callers must keep streaming.
"""
from __future__ import annotations

import struct

from .common import BOOT_SIGNATURE, DeviceBooting, FamilyAdapter, FramePlan, HandshakeRejected, PanelIdentity, UnknownPanel
from .profiles import bulk_profile

MAGIC = b"\x12\x34\x56\x78"
HEADER = 64
WRITE_SIZE = 16 * 1024
MIN_REPLY = 41


class ChiZhuBulkAdapter(FamilyAdapter):
    family = "bulk-chizhu"
    transport = "winusb"
    handshake_read_size = 1024

    def handshake_request(self, vid_pid: str) -> bytes:
        packet = bytearray(HEADER)
        packet[:4] = MAGIC
        struct.pack_into("<I", packet, 56, 1)
        return bytes(packet)

    @staticmethod
    def identifier(response: bytes) -> str:
        return response[4:20].split(b"\0", 1)[0].decode("ascii", "ignore")

    def parse_handshake(self, vid_pid: str, response: bytes) -> PanelIdentity:
        if len(response) >= 8 and response[4:8] == BOOT_SIGNATURE:
            raise DeviceBooting("ChiZhu panel is still booting")
        if len(response) < MIN_REPLY:
            raise HandshakeRejected(f"ChiZhu reply too short ({len(response)} bytes)")
        pm, sub = response[24], response[36]
        if pm == 0:
            raise HandshakeRejected("ChiZhu reply carries PM=0 (no panel)")
        profile = bulk_profile(pm, sub)
        if profile is None:
            raise UnknownPanel(f"ChiZhu PM={pm} SUB={sub} is not a published panel")
        details = (("field_28", response[28]), ("field_32", response[32]), ("field_40", response[40]),
                   ("magic_valid", int(response[:4] == MAGIC)))
        return PanelIdentity(self.family, vid_pid.lower(), profile, pm=pm, sub=sub,
                             serial=self.identifier(response), details=details)

    def build_frame(self, identity: PanelIdentity, payload: bytes) -> FramePlan:
        self.check_payload(identity, payload)
        rgb = identity.pixel_format.startswith("rgb565")
        width, height = identity.wire_size
        header = bytearray(HEADER)
        header[:4] = MAGIC
        struct.pack_into("<IIII", header, 4, 3 if rgb else 2, width, height, 0)
        struct.pack_into("<II", header, 56, 2, len(payload))
        stream = bytes(header) + payload
        writes = [stream[i:i + WRITE_SIZE] for i in range(0, len(stream), WRITE_SIZE)]
        if len(stream) % 512 == 0:
            writes.append(b"")
        return FramePlan(tuple(writes), None, len(payload), ("zlp" if len(stream) % 512 == 0 else "",))


ADAPTER = ChiZhuBulkAdapter()
