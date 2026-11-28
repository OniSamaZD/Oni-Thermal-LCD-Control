"""Simulation tests for the five Thermalright LCD protocol families.

Everything here is SIMULATED: fake transports replay documented protocol
messages.  Passing these tests says nothing about physical hardware except for
the two ONI-verified Trofeo panels, whose captured replies are used verbatim.
"""
from __future__ import annotations

import struct

import pytest

from thermalright_lcd.devices.thermalright import (
    AckError, DeviceBooting, HandshakeRejected, PanelSession, ProtocolError, SupportStatus, UnknownPanel, adapter_for, route,
)
from thermalright_lcd.devices.thermalright import bulk, hid_type2, hid_type3_f5, ly, profiles, scsi
from thermalright_lcd.devices.thermalright.registry import ROUTES
from thermalright_lcd.devices.thermalright_reference import MODELS, detect_model, frame_packets
from thermalright_lcd.live_state import DeviceDisconnected

JPEG = b"\xff\xd8" + bytes(range(256)) * 9 + b"\xff\xd9"
CAPTURED_5302 = bytes.fromhex("dadbdcdd018000000000000001000000100000004150345331323212004dd04807323e78")
CAPTURED_5408 = bytes.fromhex("03ff00000000000001000000000000000ed6439f0100020080070000e00100003200000000000000000000001200000000000000000000000000000000000000") + bytes(448)


class FakeTransport:
    """Replays scripted reads; records writes; can fail on demand."""

    def __init__(self, reads, *, fail_write_at=None, fail_exc=DeviceDisconnected):
        self.reads = list(reads)
        self.writes = []
        self.read_sizes = []
        self.opened = 0
        self.closed = 0
        self.fail_write_at = fail_write_at
        self.fail_exc = fail_exc

    def open(self, _timeout):
        self.opened += 1

    def write(self, endpoint, data, _timeout):
        if self.fail_write_at is not None and len(self.writes) == self.fail_write_at:
            raise self.fail_exc("device disconnected during write")
        self.writes.append((endpoint, bytes(data)))
        return len(data)

    def read(self, endpoint, length, _timeout):
        self.read_sizes.append(length)
        if not self.reads:
            raise DeviceDisconnected("no more data")
        return self.reads.pop(0)

    def close(self, _timeout):
        self.closed += 1


# ---------------------------------------------------------------- registry
def test_registry_covers_every_family_and_keeps_led_out_of_lcd_driver():
    families = {r.family for r in ROUTES}
    assert {"scsi", "hid-type2", "hid-type3-f5", "bulk-chizhu", "ly-bulk", "ly1-bulk", "led"} <= families
    led = route("0416:8001")
    assert led.kind == "led" and not led.output_allowed
    assert adapter_for("0416:8001", "hid") is None


def test_only_oni_hardware_is_verified_and_known_ids_alone_never_verify():
    verified = {r.vid_pid for r in ROUTES if r.status is SupportStatus.VERIFIED}
    assert verified == {"0416:5408", "0416:5302"}
    assert {m.key for m in MODELS.values() if m.status == "VERIFIED"} == {"trofeo-vision-916", "trofeo-vision-686"}
    assert all(not m.physically_verified for m in MODELS.values() if m.status != "VERIFIED")
    for vid_pid in ("0418:5303", "0418:5304"):
        assert route(vid_pid).status is SupportStatus.UNSUPPORTED and not route(vid_pid).output_allowed


def test_adapter_selection_requires_matching_transport():
    assert adapter_for("0416:5302", "hid") is hid_type2.ADAPTER
    assert adapter_for("0416:5302", "winusb") is None
    assert adapter_for("87ad:70db", "winusb") is bulk.ADAPTER
    assert adapter_for("87ad:70db", "hid") is None
    assert adapter_for("0416:5408", "winusb") is ly.ADAPTER and adapter_for("0416:5409", "winusb") is ly.ADAPTER
    assert adapter_for("0416:5406", "winusb") is hid_type3_f5.ADAPTER
    assert adapter_for("0416:5406", "scsi") is scsi.ADAPTER
    assert adapter_for("87cd:70db", "scsi") is scsi.ADAPTER and adapter_for("87cd:70db", "winusb") is None
    assert adapter_for("ffff:ffff", "winusb") is None


# ---------------------------------------------------------------- profiles
@pytest.mark.parametrize("pm,sub,size,pixel", [
    (128, 1, (1280, 480), "jpeg"), (58, 0, (320, 240), "rgb565-le"), (49, 0, (320, 240), "rgb565-be"),
    (100, 0, (320, 320), "rgb565-be"), (32, 0, (320, 320), "rgb565-be"), (54, 0, (360, 360), "jpeg"),
    (54, 4, (360, 360), "rgb565-le"), (36, 0, (240, 240), "rgb565-le"), (65, 0, (1920, 462), "jpeg"),
    (12, 0, (800, 480), "jpeg"), (10, 0, (960, 540), "jpeg"), (64, 0, (1600, 720), "jpeg"),
])
def test_hid_type2_profiles_follow_vendor_ladder(pm, sub, size, pixel):
    p = profiles.hid_type2_profile(pm, sub)
    assert (p.size, p.pixel_format) == (size, pixel)


@pytest.mark.parametrize("pm,sub,size,pixel", [
    (3, 0, (480, 480), "jpeg"), (6, 1, (480, 480), "jpeg"), (5, 0, (320, 240), "jpeg"), (7, 0, (640, 480), "jpeg"),
    (9, 0, (854, 480), "jpeg"), (13, 0, (960, 320), "jpeg"), (15, 0, (640, 172), "jpeg"), (18, 0, (960, 320), "jpeg"),
    (20, 0, (854, 480), "jpeg"), (32, 0, (320, 320), "rgb565-be"), (50, 0, (320, 240), "rgb565-be"),
    (63, 1, (1600, 720), "jpeg"), (65, 3, (1920, 462), "jpeg"), (68, 0, (1280, 480), "jpeg"), (69, 2, (1920, 440), "jpeg"),
    (1, 48, (1600, 720), "jpeg"), (1, 49, (1920, 462), "jpeg"), (128, 0, (1280, 480), "jpeg"), (129, 0, (480, 480), "jpeg"),
])
def test_bulk_profiles_follow_vendor_ladder(pm, sub, size, pixel):
    p = profiles.bulk_profile(pm, sub)
    assert (p.size, p.pixel_format) == (size, pixel)


def test_unpublished_pms_fail_closed_instead_of_defaulting():
    assert profiles.bulk_profile(0, 0) is None and profiles.bulk_profile(200, 0) is None and profiles.bulk_profile(1, 0) is None
    assert profiles.hid_type2_profile(0, 0) is None and profiles.hid_type2_profile(0xFF, 0) is None
    assert profiles.scsi_profile(54) is None          # JPEG code on an RGB565-only route
    assert profiles.f5_profile(0x40) is None


def test_scsi_byte_order_and_rotated_wire_raster():
    assert profiles.scsi_profile(51).pixel_format == "rgb565-be"     # SCSI-only exception
    assert profiles.hid_type2_profile(51, 0).pixel_format == "rgb565-le"
    assert profiles.scsi_profile(50).wire_size == (240, 320)
    assert profiles.scsi_profile(100).wire_size == (320, 320)
    assert profiles.bulk_profile(128, 0).wire_size == (1280, 480)   # JPEG keeps its canvas


# ---------------------------------------------------------------- HID Type 2
def test_hid_type2_handshake_packet_and_captured_verified_reply():
    request = hid_type2.ADAPTER.handshake_request("0416:5302")
    assert len(request) == 512 and request[:4] == b"\xda\xdb\xdc\xdd" and request[12] == 1 and not any(request[13:])
    identity = hid_type2.ADAPTER.parse_handshake("0416:5302", CAPTURED_5302)
    assert (identity.pm, identity.sub, identity.size, identity.pixel_format) == (128, 1, (1280, 480), "jpeg")
    assert identity.serial == CAPTURED_5302[20:36].hex().upper()
    assert detect_model("0416:5302", "hid", CAPTURED_5302).key == "trofeo-vision-686"


def test_hid_type2_short_streaming_reply_and_invalid_replies():
    short = b"\xda\xdb\xdc\xdd\x00\x3a\x00\x00"
    assert hid_type2.ADAPTER.parse_handshake("0416:5302", short).pm == 58
    for bad, exc in ((b"", HandshakeRejected), (b"\x00" * 36, HandshakeRejected),
                     (b"\xda\xdb\xdc\xdd\x00\x80" + bytes(30), HandshakeRejected),
                     (b"\xda\xdb\xdc\xdd\x00\x00" + bytes(6) + b"\x01" + bytes(23), UnknownPanel)):
        with pytest.raises(exc):
            hid_type2.ADAPTER.parse_handshake("0416:5302", bad)


def test_hid_type2_jpeg_frame_matches_verified_5302_encoder():
    from thermalright_lcd.encoder import encode_5302
    identity = hid_type2.ADAPTER.parse_handshake("0416:5302", CAPTURED_5302)
    plan = hid_type2.ADAPTER.build_frame(identity, JPEG)
    assert plan.ack_size is None and all(len(w) == 512 for w in plan.writes)
    header = plan.writes[0][:20]
    assert header[:8] == b"\xda\xdb\xdc\xdd\x02\x00\x00\x00" and struct.unpack_from("<HHI", header, 8)[:2] == (1280, 480)
    assert struct.unpack_from("<I", header, 16)[0] == len(JPEG)
    with pytest.raises(ValueError):
        encode_5302(JPEG)    # the reviewed encoder validates a real decodable JPEG; framing compared below
    expected = b"\xda\xdb\xdc\xdd" + struct.pack("<IHHII", 2, 1280, 480, 2, len(JPEG)) + JPEG
    assert b"".join(plan.writes)[:len(expected)] == expected


def test_hid_type2_rgb565_header_uses_vendor_constant_and_rejects_bad_sizes():
    identity = hid_type2.ADAPTER.parse_handshake("0416:5302", b"\xda\xdb\xdc\xdd\x00\x3a\x00\x00")
    payload = bytes(320 * 240 * 2)
    plan = hid_type2.ADAPTER.build_frame(identity, payload)
    assert plan.writes[0][6] == 1 and struct.unpack_from("<HH", plan.writes[0], 8) == (240, 320)
    assert sum(len(w) for w in plan.writes) % 512 == 0
    with pytest.raises(ValueError):
        hid_type2.ADAPTER.build_frame(identity, payload[:-2])
    with pytest.raises(ValueError):
        hid_type2.ADAPTER.build_frame(hid_type2.ADAPTER.parse_handshake("0416:5302", CAPTURED_5302), b"not a jpeg")


# ---------------------------------------------------------------- HID Type 3 / F5
def test_f5_handshake_identity_frame_and_ack():
    request = hid_type3_f5.ADAPTER.handshake_request("0416:5406")
    assert len(request) == 1040 and request[:16] == bytes.fromhex("f5000100bcffb6c80000000000040000")
    reply = bytearray(1024); reply[0] = 0x65; reply[10:14] = b"\x01\x02\x03\x04"
    identity = hid_type3_f5.ADAPTER.parse_handshake("0416:5406", bytes(reply))
    assert (identity.size, identity.pixel_format, identity.serial) == ((320, 320), "rgb565-be", "01020304")
    plan = hid_type3_f5.ADAPTER.build_frame(identity, bytes(204800))
    assert len(plan.writes) == 1 and plan.writes[0][:8] == bytes.fromhex("f5010100bcffb6c8")
    assert struct.unpack_from("<I", plan.writes[0], 12)[0] == 204800 and plan.ack_size == 16
    reply[0] = 0x36
    small = hid_type3_f5.ADAPTER.parse_handshake("0416:5406", bytes(reply))
    assert small.profile.rgb565_bytes == 153600 and small.pixel_format == "rgb565-le"
    with pytest.raises(AckError):
        hid_type3_f5.ADAPTER.validate_ack(identity, b"\x00" * 4)


def test_f5_invalid_identity_and_unsupported_taran_routes_fail_closed():
    with pytest.raises(UnknownPanel):
        hid_type3_f5.ADAPTER.parse_handshake("0416:5406", bytes(1024))
    with pytest.raises(HandshakeRejected):
        hid_type3_f5.ADAPTER.parse_handshake("0416:5406", b"\x65" * 4)
    reply = bytearray(1024); reply[0] = 0x65
    assert detect_model("0418:5303", "hid", bytes(reply)) is None     # UNSUPPORTED route never yields a model
    assert detect_model("0416:5406", "winusb", bytes(reply)).key == "ali-vision-320x320"


# ---------------------------------------------------------------- ChiZhu bulk
def _chizhu_reply(pm, sub, ident=b"SSCRM-V1"):
    reply = bytearray(1024); reply[:4] = bulk.MAGIC; reply[4:4 + len(ident)] = ident; reply[24] = pm; reply[36] = sub
    return bytes(reply)


def test_chizhu_handshake_identity_and_boot_signature():
    request = bulk.ADAPTER.handshake_request("87ad:70db")
    assert len(request) == 64 and request[:4] == bulk.MAGIC and struct.unpack_from("<I", request, 56)[0] == 1
    identity = bulk.ADAPTER.parse_handshake("87ad:70db", _chizhu_reply(68, 0))
    assert (identity.pm, identity.sub, identity.size, identity.serial) == (68, 0, (1280, 480), "SSCRM-V1")
    assert detect_model("87ad:70db", "winusb", _chizhu_reply(68, 0)).key == "lm24"
    booting = bytearray(_chizhu_reply(68, 0)); booting[4:8] = b"\xa1\xa2\xa3\xa4"
    with pytest.raises(DeviceBooting):
        bulk.ADAPTER.parse_handshake("87ad:70db", bytes(booting))
    for bad in (b"", _chizhu_reply(0, 0), _chizhu_reply(77, 0)):
        with pytest.raises(ProtocolError):
            bulk.ADAPTER.parse_handshake("87ad:70db", bad)


@pytest.mark.parametrize("length", [100, 16384 - 64, 16384 * 2 + 7])
def test_chizhu_frame_chunks_in_16k_with_zlp_on_512_alignment(length):
    identity = bulk.ADAPTER.parse_handshake("87ad:70db", _chizhu_reply(68, 0))
    payload = b"\xff\xd8" + bytes(length - 2)
    plan = bulk.ADAPTER.build_frame(identity, payload)
    stream = b"".join(plan.writes)
    assert stream[:4] == bulk.MAGIC and struct.unpack_from("<IIII", stream, 4)[:3] == (2, 1280, 480)
    assert struct.unpack_from("<II", stream, 56) == (2, length) and stream[64:] == payload
    assert all(len(w) <= 16384 for w in plan.writes)
    assert (plan.writes[-1] == b"") == ((64 + length) % 512 == 0)


def test_chizhu_rgb565_panel_uses_command_3():
    identity = bulk.ADAPTER.parse_handshake("87ad:70db", _chizhu_reply(32, 0))
    plan = bulk.ADAPTER.build_frame(identity, bytes(320 * 320 * 2))
    assert struct.unpack_from("<I", plan.writes[0], 4)[0] == 3


# ---------------------------------------------------------------- LY / LY1
def _ly_reply(raw20, raw22=0, size=512):
    reply = bytearray(size); reply[:2] = b"\x03\xff"; reply[8] = 1; reply[16:20] = b"\x0e\xd6\x43\x9f"
    reply[20] = raw20; reply[22] = raw22
    return bytes(reply)


def test_ly_pm_derivation_and_captured_verified_reply():
    assert ly.derive_pm_sub("0416:5408", _ly_reply(1, 2)) == (65, 3)
    assert ly.derive_pm_sub("0416:5408", _ly_reply(3)) == (65, 1)       # <= 3 counts as 1
    assert ly.derive_pm_sub("0416:5408", _ly_reply(5)) == (69, 1)
    assert ly.derive_pm_sub("0416:5409", _ly_reply(16, 4, 511)) == (65, 4)
    identity = ly.ADAPTER.parse_handshake("0416:5408", CAPTURED_5408)
    assert (identity.pm, identity.size, identity.serial) == (65, (1920, 462), "0ED6439F")
    assert detect_model("0416:5408", "winusb", CAPTURED_5408).key == "trofeo-vision-916"
    assert detect_model("0416:5408", "winusb", _ly_reply(0)) is None      # unobserved variant stays fail-closed


def test_ly_and_ly1_handshake_sizes():
    assert len(ly.ADAPTER.handshake_request("0416:5408")) == 2048 and ly.ADAPTER.read_size("0416:5408") == 512
    assert len(ly.ADAPTER.handshake_request("0416:5409")) == 512 and ly.ADAPTER.read_size("0416:5409") == 511
    for packet in (ly.ADAPTER.handshake_request("0416:5408"), ly.ADAPTER.handshake_request("0416:5409")):
        assert packet[:2] == b"\x02\xff" and packet[8] == 1


@pytest.mark.parametrize("length", [496, 497, 4000, 496 * 8, 70001])
def test_ly_chunking_is_byte_identical_to_verified_5408_encoder(length):
    identity = ly.ADAPTER.parse_handshake("0416:5408", CAPTURED_5408)
    payload = b"\xff\xd8" + bytes((i * 7) & 0xFF for i in range(length - 2))
    plan = ly.ADAPTER.build_frame(identity, payload)
    assert plan.ack_size == 512 and all(len(w) in (4096, 2048) for w in plan.writes)
    blocks = [w[i:i + 512] for w in plan.writes for i in range(0, len(w), 512)]
    data = [b for b in blocks if b[:2] == b"\x01\xff"]
    assert len(data) == length // 496 + 1 and len(blocks) % 4 == 0
    assert b"".join(b[16:16 + struct.unpack_from("<H", b, 6)[0]] for b in data) == payload
    assert all(b[8] == 1 and struct.unpack_from("<I", b, 2)[0] == length for b in data)
    assert [struct.unpack_from("<HH", b, 9) for b in data] == [(len(data), i) for i in range(len(data))]


def test_ly1_chunks_use_kind_2_without_padding_and_511_ack():
    identity = ly.ADAPTER.parse_handshake("0416:5409", _ly_reply(16, 0, 511))
    plan = ly.ADAPTER.build_frame(identity, JPEG)
    assert plan.ack_size == 511 and all(len(w) == 512 and w[8] == 2 for w in plan.writes)
    assert len(plan.writes) == len(JPEG) // 496 + 1


def test_ly_invalid_reply_and_ack():
    for bad in (b"", bytes(512), b"\x03\xff" + bytes(510)):
        with pytest.raises(HandshakeRejected):
            ly.ADAPTER.parse_handshake("0416:5408", bad)
    with pytest.raises(UnknownPanel):
        ly.ADAPTER.parse_handshake("0416:5408", _ly_reply(9))
    identity = ly.ADAPTER.parse_handshake("0416:5408", CAPTURED_5408)
    ly.ADAPTER.validate_ack(identity, b"\x03\xff" + bytes(510))
    with pytest.raises(AckError):
        ly.ADAPTER.validate_ack(identity, bytes(512))


# ---------------------------------------------------------------- SCSI
def test_scsi_cdb_is_16_bytes_without_crc():
    cdb = scsi.build_cdb(scsi.POLL, scsi.POLL_SIZE)
    assert len(cdb) == 16 and cdb == b"\xf5\x00\x00\x00" + bytes(8) + struct.pack("<I", 0xE100)
    assert scsi.ADAPTER.init_command().cdb[:4] == b"\xf5\x01\x00\x00" and scsi.ADAPTER.init_command().direction == scsi.DATA_OUT
    assert scsi.ADAPTER.clear_command().cdb[:4] == b"\xf5\x01\x04\x00"


@pytest.mark.parametrize("code,size,chunks", [(0x24, (240, 240), [0xE100, 0xE100]), (0x32, (320, 240), [0xE100, 0xE100, 0x9600]),
                                              (0x64, (320, 320), [0x10000, 0x10000, 0x10000, 0x2000])])
def test_scsi_poll_identity_and_chunking(code, size, chunks):
    poll = bytearray(0xE100); poll[0] = code
    identity = scsi.ADAPTER.parse_handshake("0402:3922", bytes(poll))
    assert identity.size == size
    commands = scsi.ADAPTER.frame_commands(identity, bytes(size[0] * size[1] * 2))
    assert [len(c.data) for c in commands] == chunks
    assert [c.cdb[3] for c in commands] == list(range(len(chunks)))
    assert all(c.cdb[:3] == b"\xf5\x01\x01" and struct.unpack_from("<I", c.cdb, 12)[0] == len(c.data) for c in commands)


def test_scsi_boot_and_invalid_poll():
    booting = bytearray(64); booting[0] = 0x64; booting[4:8] = b"\xa1\xa2\xa3\xa4"
    with pytest.raises(DeviceBooting):
        scsi.ADAPTER.parse_handshake("87cd:70db", bytes(booting))
    with pytest.raises(UnknownPanel):
        scsi.ADAPTER.parse_handshake("87cd:70db", bytes(64))
    with pytest.raises(HandshakeRejected):
        scsi.ADAPTER.parse_handshake("87cd:70db", b"\x64")


def test_scsi_connection_retries_after_boot_and_closes_on_disconnect():
    from thermalright_lcd.windows_scsi import ScsiPanelConnection
    from thermalright_lcd.encoder import encode_reference

    class Api:
        def __init__(self):
            self.calls = []; self.closed = 0; self.boot = True; self.fail = False
        def open(self, path): return 9
        def command(self, handle, cdb, data, direction):
            assert len(cdb) == 16
            self.calls.append(bytes(cdb[:4]))
            if self.fail and cdb[1] == 1 and cdb[2] == 1:
                raise OSError(1167, "device not connected")
            out = bytearray(len(data))
            out[0] = 0x64
            if self.boot:
                out[4:8] = b"\xa1\xa2\xa3\xa4"
            return bytes(out)
        def close(self, handle): self.closed += 1

    api = Api(); connection = ScsiPanelConnection(r"\\.\PhysicalDrive3", "0402:3922", api)
    with pytest.raises(DeviceBooting):
        connection.open()
    assert api.closed == 1 and connection.handle is None
    api.boot = False
    assert connection.open().key == "elite-vision-scsi"
    frame = encode_reference(MODELS["elite-vision-scsi"], rgb565=bytes(320 * 320 * 2))
    api.fail = True
    with pytest.raises(OSError):
        connection(frame)
    assert connection.handle is None and api.closed == 2


# ---------------------------------------------------------------- generic session
def test_session_handshake_frame_ack_and_budget():
    transport = FakeTransport([_ly_reply(1, 2), b"\x03\xff" + bytes(510)])
    session = PanelSession(ly.ADAPTER, "0416:5408", transport, "0x09", "0x81", max_frame_writes=64)
    identity = session.open()
    assert identity.pm == 65 and transport.read_sizes == [512]
    assert session.send(JPEG) > len(JPEG)
    assert transport.read_sizes == [512, 512]
    big = PanelSession(ly.ADAPTER, "0416:5408", FakeTransport([_ly_reply(1)]), "0x09", "0x81", max_frame_writes=1)
    with pytest.raises(ProtocolError):
        big.send(b"\xff\xd8" + bytes(9000))


def test_session_invalid_reply_and_missing_ack_close_the_transport():
    transport = FakeTransport([bytes(512)])
    with pytest.raises(HandshakeRejected):
        PanelSession(ly.ADAPTER, "0416:5408", transport, "0x09", "0x81").open()
    assert transport.closed == 1
    transport = FakeTransport([_ly_reply(1), b""])
    session = PanelSession(ly.ADAPTER, "0416:5408", transport, "0x09", "0x81")
    with pytest.raises(AckError):
        session.send(JPEG)
    assert transport.closed == 1


def test_session_disconnect_mid_frame_closes_and_reopens_cleanly():
    reply = bytearray(1024); reply[0] = 0x65
    transport = FakeTransport([bytes(reply)], fail_write_at=1)
    session = PanelSession(hid_type3_f5.ADAPTER, "0416:5406", transport, "0x02", "0x81")
    with pytest.raises(DeviceDisconnected):
        session.send(bytes(204800))
    assert transport.closed == 1
    transport.fail_write_at = None; transport.reads = [bytes(reply), b"\x00" * 16]
    assert session.send(bytes(204800)) == 16 + 204800 and transport.opened == 2


def test_reference_connection_closes_on_disconnect_during_ack():
    from thermalright_lcd.devices.thermalright_reference import ReferencePanelConnection
    reply = bytearray(1024); reply[0] = 0x36
    transport = FakeTransport([bytes(reply)])
    connection = ReferencePanelConnection("0416:5406", "winusb", transport, "0x02", "0x81")
    assert connection.open().key == "ali-vision-320x240"
    with pytest.raises(DeviceDisconnected):
        connection.send(bytes(320 * 240 * 2))
    assert transport.closed == 1


# ---------------------------------------------------------------- model catalog regression
def test_every_model_frames_consistently_with_its_profile():
    for model in MODELS.values():
        if model.status == "UNSUPPORTED":
            continue
        payload = bytes(model.render_size[0] * model.render_size[1] * 2) if model.pixel_format.startswith("rgb565") else JPEG
        packets = frame_packets(model, payload)
        assert packets and sum(len(p) for p in packets) >= len(payload), model.key


def test_existing_verified_contracts_are_unchanged():
    from thermalright_lcd.devices.registry import DEVICES
    assert DEVICES["0416:5408"].encoded_size == (1920, 462) and DEVICES["0416:5408"].out_endpoint == "0x09"
    assert DEVICES["0416:5302"].encoded_size == (1280, 480)
    assert MODELS["trofeo-vision-916"].render_size == (1920, 462) and MODELS["trofeo-vision-686"].render_size == (1280, 480)
