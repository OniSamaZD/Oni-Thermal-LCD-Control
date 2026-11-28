"""SCSI LCD (USBLCD mass-storage pass-through) — 87CD:70DB, 0402:3922, 0416:5406.

Every command is a 16-byte vendor CDB: ``<command:u32> 00*8 <length:u32>``.
There is no CRC: an older community reference appended a CRC32 as bytes
16..19, but a CDB in SCSI_PASS_THROUGH is at most 16 bytes and the
hardware-tested Linux implementation sends exactly 16.

Sequence:
  1. poll  ``F5 00 00 00`` READ 0xE100 bytes.  ``poll[0]`` is the FBL
     (``$``=240x240, ``2``/``3``=320x240, ``d``/``e``/``f``=320x320);
     ``A1 A2 A3 A4`` at 4..7 means booting (wait ~3 s, re-poll).
  2. init  ``F5 01 00 00`` WRITE 0xE100 zero bytes — once per connection.
  3. frame ``F5 01 01 <chunk>`` WRITE, raw RGB565 in 64 KiB chunks
     (0xE100-byte chunks on panels of 76 800 pixels or fewer).
Display clear is ``F5 01 04 00`` (0xE100 bytes).  Flash/firmware commands
(F5 02/04/05) are deliberately not implemented.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from .common import BOOT_SIGNATURE, DeviceBooting, FamilyAdapter, FramePlan, HandshakeRejected, PanelIdentity, UnknownPanel
from .profiles import scsi_profile

CDB_LENGTH = 16
POLL = 0x000000F5
INIT = 0x000001F5
FRAME = 0x000101F5
CLEAR = 0x000401F5
POLL_SIZE = 0xE100
DATA_IN, DATA_OUT = 1, 0


@dataclass(frozen=True, slots=True)
class ScsiCommand:
    cdb: bytes
    data: bytes
    direction: int


def build_cdb(command: int, length: int) -> bytes:
    return struct.pack("<I", command) + bytes(8) + struct.pack("<I", length)


def chunk_size(identity: PanelIdentity) -> int:
    w, h = identity.size
    return 0xE100 if w * h <= 76800 else 0x10000


class ScsiAdapter(FamilyAdapter):
    family = "scsi"
    transport = "scsi"
    handshake_read_size = POLL_SIZE

    def handshake_request(self, vid_pid: str) -> bytes:
        return build_cdb(POLL, POLL_SIZE)

    def poll_command(self) -> ScsiCommand:
        return ScsiCommand(build_cdb(POLL, POLL_SIZE), bytes(POLL_SIZE), DATA_IN)

    def init_command(self) -> ScsiCommand:
        return ScsiCommand(build_cdb(INIT, POLL_SIZE), bytes(POLL_SIZE), DATA_OUT)

    def clear_command(self) -> ScsiCommand:
        return ScsiCommand(build_cdb(CLEAR, POLL_SIZE), bytes(POLL_SIZE), DATA_OUT)

    def parse_handshake(self, vid_pid: str, response: bytes) -> PanelIdentity:
        if len(response) < 8:
            raise HandshakeRejected("SCSI poll returned fewer than 8 bytes")
        if response[4:8] == BOOT_SIGNATURE:
            raise DeviceBooting("SCSI panel is still booting")
        profile = scsi_profile(response[0])
        if profile is None:
            raise UnknownPanel(f"SCSI poll code {response[0]} is not a published panel")
        return PanelIdentity(self.family, vid_pid.lower(), profile, code=response[0])

    def frame_commands(self, identity: PanelIdentity, payload: bytes) -> tuple[ScsiCommand, ...]:
        self.check_payload(identity, payload)
        size = chunk_size(identity)
        return tuple(ScsiCommand(build_cdb(FRAME | (index << 24), len(chunk)), chunk, DATA_OUT)
                     for index, chunk in enumerate(payload[i:i + size] for i in range(0, len(payload), size)))

    def build_frame(self, identity: PanelIdentity, payload: bytes) -> FramePlan:
        """Flattened representation (CDB || data) for ONI's EncodedFrame."""
        commands = self.frame_commands(identity, payload)
        return FramePlan(tuple(c.cdb + c.data for c in commands), None, len(payload))


ADAPTER = ScsiAdapter()
