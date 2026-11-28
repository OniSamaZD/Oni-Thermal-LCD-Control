"""LY / LY1 chunked bulk — VID/PID 0416:5408 (LY) and 0416:5409 (LY1).

Handshake: header ``02 FF 00 00 00 00 00 00 01`` padded with zeros — 2048
bytes on LY, 512 bytes on LY1.  The reply (512 bytes on LY, 511 on LY1) is
valid when it starts ``03 FF`` and carries ``0x01`` at offset 8.  The 4-byte
identifier is ``reply[16:20]``.

PM/SUB derivation (vendor USBLCDNEW):
  LY   PM = 64 + reply[20], where reply[20] <= 3 counts as 1;  SUB = reply[22] + 1
  LY1  PM = 49 + reply[20];                                    SUB = reply[22]
The PM then resolves through the same ladder as ChiZhu bulk panels.

Frame: the JPEG/RGB565 payload is cut into 496-byte slices, each behind a
16-byte header ``01 FF <total:u32> <slice:u16> <kind> <count:u16> <index:u16>
00 00 00`` (kind 1 on LY, 2 on LY1).  ``count = len // 496 + 1``.  LY pads
the chunk list with empty 512-byte blocks to a multiple of four and writes
4096-byte bursts; LY1 streams its chunks unpadded.  Both read an ACK
(512 bytes LY, 511 bytes LY1) that starts ``03 FF``.

The physically verified Trofeo Vision 9.16" (0416:5408) uses ONI's reviewed
encoder in ``encoder.encode_5408``; this adapter builds byte-identical chunks.
"""
from __future__ import annotations

import struct

from .common import AckError, FamilyAdapter, FramePlan, HandshakeRejected, PanelIdentity, UnknownPanel
from .profiles import bulk_profile

LY = "0416:5408"
LY1 = "0416:5409"
SLICE = 496
BLOCK = 512
BURST = 4096


def _is_ly1(vid_pid: str) -> bool:
    return vid_pid.lower() == LY1


def derive_pm_sub(vid_pid: str, response: bytes) -> tuple[int, int]:
    raw_pm, raw_sub = response[20], response[22]
    if _is_ly1(vid_pid):
        return 49 + raw_pm, raw_sub
    return 64 + (1 if raw_pm <= 3 else raw_pm), raw_sub + 1


class LyBulkAdapter(FamilyAdapter):
    family = "ly-bulk"
    transport = "winusb"

    def handshake_request(self, vid_pid: str) -> bytes:
        packet = bytearray(BLOCK if _is_ly1(vid_pid) else 2048)
        packet[0], packet[1], packet[8] = 0x02, 0xFF, 0x01
        return bytes(packet)

    def read_size(self, vid_pid: str) -> int:
        return 511 if _is_ly1(vid_pid) else 512

    def parse_handshake(self, vid_pid: str, response: bytes) -> PanelIdentity:
        if len(response) < 23 or response[:2] != b"\x03\xff" or response[8] != 0x01:
            raise HandshakeRejected("LY reply lacks 03 FF .. 01 status")
        pm, sub = derive_pm_sub(vid_pid, response)
        profile = bulk_profile(pm, sub)
        if profile is None:
            raise UnknownPanel(f"LY PM={pm} SUB={sub} is not a published panel")
        family = "ly1-bulk" if _is_ly1(vid_pid) else "ly-bulk"
        return PanelIdentity(family, vid_pid.lower(), profile, pm=pm, sub=sub,
                             serial=response[16:20].hex().upper(),
                             details=(("raw_20", response[20]), ("raw_22", response[22])))

    def build_frame(self, identity: PanelIdentity, payload: bytes) -> FramePlan:
        self.check_payload(identity, payload)
        ly1 = _is_ly1(identity.vid_pid)
        count = len(payload) // SLICE + 1
        kind = 2 if ly1 else 1
        blocks = []
        for index in range(count):
            body = payload[index * SLICE:(index + 1) * SLICE]
            header = b"\x01\xff" + struct.pack("<IH", len(payload), len(body)) + bytes([kind]) \
                + struct.pack("<HH", count, index) + bytes(3)
            blocks.append(header + body.ljust(SLICE, b"\0"))
        if ly1:
            # The vendor hands the whole buffer to one write; 512-byte bulk
            # writes produce the identical sequence of USB packets.
            return FramePlan(tuple(blocks), 511, len(payload))
        blocks.extend([bytes(BLOCK)] * ((-len(blocks)) % 4))
        stream = b"".join(blocks)
        return FramePlan(tuple(stream[i:i + BURST] for i in range(0, len(stream), BURST)), 512, len(payload))

    def validate_ack(self, identity: PanelIdentity, ack: bytes) -> None:
        if len(ack) < 2 or ack[:2] != b"\x03\xff":
            raise AckError("LY acknowledgement does not start with 03 FF")


ADAPTER = LyBulkAdapter()
