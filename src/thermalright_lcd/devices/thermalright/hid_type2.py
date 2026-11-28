"""HID Type 2 ("H", DA DB DC DD) — VID/PID 0416:5302.

Handshake: 512-byte request ``DA DB DC DD`` + 8 zero bytes + command 1 at
offset 12.  A valid reply echoes the magic and carries ``0x01`` at offset 12;
SUB is byte 4 and PM byte 5.  ``0x10`` at offset 16 flags a 16-byte serial at
offsets 20..35.

Windows note: the HID stack strips report ID 0, so ONI reads the 36 protocol
bytes of the input report.  Short (8-byte) replies from streaming firmwares
still carry magic + PM/SUB and are accepted without the offset-12 check, but
an all-zero PM never identifies a panel.

Frame: 20-byte header ``DA DB DC DD 02 00 <fmt> 00 <w:u16> <h:u16> 02 00 00 00
<len:u32>`` + payload, zero-padded to a 512-byte multiple and written as
512-byte reports.  ``fmt`` is 0 for JPEG and 1 for RGB565; for RGB565 the
vendor application always writes 240x320 into the header.  No acknowledgement.
"""
from __future__ import annotations

import struct

from .common import FamilyAdapter, FramePlan, HandshakeRejected, PanelIdentity, UnknownPanel
from .profiles import hid_type2_profile

MAGIC = b"\xda\xdb\xdc\xdd"
REPORT = 512
HEADER = 20
RGB565_HEADER_SIZE = (240, 320)


class HidType2Adapter(FamilyAdapter):
    family = "hid-type2"
    transport = "hid"
    handshake_read_size = 36

    def handshake_request(self, vid_pid: str) -> bytes:
        return MAGIC + bytes(8) + b"\x01" + bytes(REPORT - 13)

    def parse_handshake(self, vid_pid: str, response: bytes) -> PanelIdentity:
        if len(response) < 6 or response[:4] != MAGIC:
            raise HandshakeRejected("HID Type 2 reply lacks DA DB DC DD magic")
        if len(response) >= 13 and response[12] != 0x01:
            raise HandshakeRejected("HID Type 2 reply status byte is not 0x01")
        sub, pm = response[4], response[5]
        profile = hid_type2_profile(pm, sub)
        if profile is None:
            raise UnknownPanel(f"HID Type 2 PM={pm} SUB={sub} is not a published panel")
        serial = response[20:36].hex().upper() if len(response) >= 36 and response[16] == 0x10 else ""
        return PanelIdentity(self.family, vid_pid.lower(), profile, pm=pm, sub=sub, serial=serial)

    def build_frame(self, identity: PanelIdentity, payload: bytes) -> FramePlan:
        self.check_payload(identity, payload)
        rgb = identity.pixel_format.startswith("rgb565")
        width, height = RGB565_HEADER_SIZE if rgb else identity.size
        header = MAGIC + b"\x02\x00" + bytes([1 if rgb else 0, 0]) + struct.pack("<HH", width, height) \
            + b"\x02\x00\x00\x00" + struct.pack("<I", len(payload))
        stream = header + payload
        stream += bytes((-len(stream)) % REPORT)
        writes = tuple(stream[i:i + REPORT] for i in range(0, len(stream), REPORT))
        return FramePlan(writes, None, len(payload))


ADAPTER = HidType2Adapter()
