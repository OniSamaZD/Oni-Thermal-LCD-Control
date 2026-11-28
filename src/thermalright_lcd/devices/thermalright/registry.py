"""Shared Thermalright device registry: USB identity -> protocol family.

One row per VID/PID (plus the SCSI alternate route of 0416:5406).  The row
says *how* to talk to a device; which panel it is comes only from the
handshake.  Status is per VID/PID route and is deliberately conservative:

VERIFIED      physically validated with ONI on real hardware.
EXPERIMENTAL  protocol fully specified and simulation-tested, community
              hardware reports exist, ONI hardware validation pending.
UNSUPPORTED   identity known but the Windows transport or the protocol
              evidence is incomplete or contradictory; output disabled.

LED controllers (0416:8001) are listed so discovery can recognise and ignore
them; the LED protocol is intentionally not part of the LCD driver.
"""
from __future__ import annotations

from dataclasses import dataclass

from .common import FamilyAdapter, SupportStatus
from . import bulk, hid_type2, hid_type3_f5, ly, scsi

V, E, U = SupportStatus.VERIFIED, SupportStatus.EXPERIMENTAL, SupportStatus.UNSUPPORTED


@dataclass(frozen=True, slots=True)
class UsbRoute:
    vid_pid: str
    family: str
    windows_transport: str          # winusb | hid | scsi | none
    out_endpoint: str | None
    in_endpoint: str | None
    status: SupportStatus
    kind: str = "lcd"               # lcd | led
    products: tuple[str, ...] = ()
    evidence: str = ""

    @property
    def output_allowed(self) -> bool:
        return self.kind == "lcd" and self.status in (SupportStatus.VERIFIED, SupportStatus.EXPERIMENTAL)


ROUTES: tuple[UsbRoute, ...] = (
    UsbRoute("0416:5408", "ly-bulk", "winusb", "0x09", "0x81", V,
             products=("Trofeo Vision 9.16\" LCD",),
             evidence="ONI physical validation; vendor USBLCDNEW LY worker; Open-Trofeo-LCD capture"),
    UsbRoute("0416:5302", "hid-type2", "hid", "0x02", "0x83", V,
             products=("Trofeo Vision 6.86\" LCD", "Frozen Warframe SE", "Assassin Spirit 120 Vision", "BA120 Vision", "Elite Vision 9.16\"", "LC5"),
             evidence="ONI physical validation (PM 128); vendor USBLCDNEW H worker; community reports"),
    UsbRoute("87ad:70db", "bulk-chizhu", "winusb", None, None, E,
             products=("Grand / Hyper / Peerless / Mjolnir / Wonder / Rainbow / Levita Vision 360", "Frozen Warframe Pro / Ultra",
                       "Phantom Spirit 120 Vision EVO", "TL-M10 Vision", "LC/LD/LF/LM/PC panel families"),
             evidence="vendor USBLCDNEW bulk worker; trcc-linux + trvision hardware reports; hstones capture"),
    UsbRoute("0416:5409", "ly1-bulk", "winusb", "0x02", "0x81", E,
             products=("LY1 revision of the Trofeo bulk panel",),
             evidence="vendor USBLCDNEW LY1 worker only; no public hardware report"),
    UsbRoute("0416:5406", "hid-type3-f5", "winusb", "0x02", "0x81", E,
             products=("Elite Vision 360 ARGB", "LC1 / LC2 / LC3 / LC5 (F5)"),
             evidence="vendor USBLCDNEW ALi worker; trcc-linux hardware reports"),
    UsbRoute("0418:5303", "hid-type3-f5", "none", None, None, U,
             products=("TARAN ARMS",),
             evidence="F5 protocol assumed by trcc-linux; no Windows transport contract or hardware report"),
    UsbRoute("0418:5304", "hid-type3-f5", "none", None, None, U,
             products=("TARAN ARMS",),
             evidence="F5 protocol assumed by trcc-linux; no Windows transport contract or hardware report"),
    UsbRoute("87cd:70db", "scsi", "scsi", None, None, E,
             products=("Frozen Horizon Pro", "Frozen Magic Pro", "Frozen Vision V2 (SCSI)"),
             evidence="vendor USBLCD.exe; trcc-linux hardware reports"),
    UsbRoute("0402:3922", "scsi", "scsi", None, None, E,
             products=("Frozen Warframe", "Frozen Warframe 240", "Elite Vision 360 ARGB Black"),
             evidence="vendor USBLCD.exe; trcc-linux hardware reports"),
    UsbRoute("0416:8001", "led", "hid", None, None, U, kind="led",
             products=("Digital series LED + segment controllers",),
             evidence="separate 64-byte HID LED protocol; out of LCD-driver scope"),
)

# 0416:5406 may also enumerate as a USBLCD SCSI disk (USBLCD.exe route).
SCSI_ALTERNATES = frozenset({"0416:5406"})

ADAPTERS: dict[str, FamilyAdapter] = {
    "hid-type2": hid_type2.ADAPTER,
    "hid-type3-f5": hid_type3_f5.ADAPTER,
    "bulk-chizhu": bulk.ADAPTER,
    "ly-bulk": ly.ADAPTER,
    "ly1-bulk": ly.ADAPTER,
    "scsi": scsi.ADAPTER,
}

_BY_ID = {route.vid_pid: route for route in ROUTES}


def route(vid_pid: str) -> UsbRoute | None:
    return _BY_ID.get(vid_pid.lower())


def adapter_for(vid_pid: str, transport: str) -> FamilyAdapter | None:
    """The adapter for a VID/PID reached over ``transport``; ``None`` if the
    combination is not a known LCD route (fail-closed)."""
    vid_pid, transport = vid_pid.lower(), transport.lower()
    if transport == "scsi":
        entry = route(vid_pid)
        if vid_pid in SCSI_ALTERNATES or (entry and entry.family == "scsi"):
            return scsi.ADAPTER
        return None
    entry = route(vid_pid)
    if entry is None or entry.kind != "lcd" or entry.family == "scsi":
        return None
    adapter = ADAPTERS[entry.family]
    expected = "hid" if entry.family == "hid-type2" else "winusb"
    if entry.vid_pid in ("0418:5303", "0418:5304"):
        expected = "hid"
    return adapter if transport == expected else None


def lcd_vid_pids() -> frozenset[str]:
    return frozenset(r.vid_pid for r in ROUTES if r.kind == "lcd")
