"""Thermalright panel geometry and pixel-format profiles.

Pure data and pure functions: no USB, no handles.  Every value here is a
protocol *fact* taken from public interoperability documentation of the
vendor's Windows application (TRCC ``FormCZTV`` resolution ladder as published
by the thermalright-trcc-linux project, GPL-3.0) and cross-checked against the
independent InfoPanel, trvision (MIT) and Open-Trofeo-LCD write-ups.  The code
is ONI's own; no third-party source is copied.

Identification is *strict*: a handshake whose PM/SUB is not on the published
ladder resolves to ``None`` (fail-closed).  The vendor application would fall
back to a 480x480 default for bulk panels; ONI never guesses geometry.

Terminology
-----------
PM   "product mode" byte reported by HID Type 2, ChiZhu bulk and LY handshakes.
SUB  secondary byte that distinguishes product variants sharing a PM.
FBL  the vendor's internal resolution code.  SCSI and F5 panels report it
     directly; PM-based panels are mapped PM -> FBL first.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PanelProfile:
    """Geometry and wire encoding of one panel resolution.

    ``size`` is the landscape canvas the vendor application composes on.
    ``wire_size`` is the raster actually transmitted: RGB565 panels flagged
    ``rotate`` are sent rotated by 90 degrees (the vendor's ImageTo565 path),
    so their raster is portrait.  JPEG panels carry their own dimensions in
    the frame header and are sent at ``size``.
    """
    fbl: int
    size: tuple[int, int]
    pixel_format: str            # "jpeg" | "rgb565-le" | "rgb565-be"
    rotate: bool = False

    @property
    def wire_size(self) -> tuple[int, int]:
        w, h = self.size
        if self.pixel_format.startswith("rgb565") and self.rotate and w > h:
            return (h, w)
        return self.size

    @property
    def rgb565_bytes(self) -> int:
        w, h = self.size
        return w * h * 2


# FBL -> (size, pixel format for the PM/HID route, rotate flag)
_FBL: dict[int, tuple[tuple[int, int], str, bool]] = {
    36: ((240, 240), "rgb565-le", False),
    37: ((240, 240), "rgb565-le", False),
    49: ((320, 240), "rgb565-be", True),
    50: ((320, 240), "rgb565-le", True),
    51: ((320, 240), "rgb565-le", True),
    52: ((320, 240), "rgb565-le", True),
    53: ((320, 240), "rgb565-le", True),
    54: ((360, 360), "jpeg", False),
    58: ((320, 240), "rgb565-le", True),
    60: ((320, 176), "rgb565-le", True),
    64: ((640, 480), "jpeg", True),
    72: ((480, 480), "jpeg", False),
    100: ((320, 320), "rgb565-be", False),
    101: ((320, 320), "rgb565-be", False),
    102: ((320, 320), "rgb565-be", False),
    114: ((1600, 720), "jpeg", True),
    128: ((1280, 480), "jpeg", True),
    129: ((480, 480), "jpeg", False),
    192: ((1920, 462), "jpeg", True),
    224: ((854, 480), "jpeg", True),
}

# PM values whose FBL differs from the PM itself.
PM_TO_FBL: dict[int, int] = {
    5: 50, 7: 64, 9: 224, 10: 224, 11: 224, 12: 224, 13: 224, 14: 64, 15: 224,
    16: 224, 17: 224, 18: 224, 20: 224, 32: 100, 50: 50, 63: 114, 64: 114,
    65: 192, 66: 192, 68: 192, 69: 192,
}
PM_SUB_TO_FBL: dict[tuple[int, int], int] = {(1, 48): 114, (1, 49): 192}

# Shared FBL codes are disambiguated by PM.
_FBL_224_BY_PM = {9: (854, 480), 10: (960, 540), 11: (854, 480), 12: (800, 480), 13: (960, 320),
                  15: (640, 172), 16: (960, 540), 17: (960, 320), 18: (960, 320), 20: (854, 480)}
_FBL_192_BY_PM = {1: (1920, 462), 65: (1920, 462), 66: (1920, 462), 68: (1280, 480), 69: (1920, 440)}

# Bulk (ChiZhu) and LY panels: every PM encodes JPEG except these RGB565 PMs.
BULK_RGB565_PMS = {32: "rgb565-be", 50: "rgb565-be"}

# Bulk / LY panels whose PM is not on the ladder but the vendor app still
# serves at its 480x480 base (named, community-reported square coolers).
BULK_SQUARE_PMS = frozenset({3, 4, 6, 129})

# SCSI-only byte order exception: FBL 51 is big-endian on the SCSI wire.
_SCSI_BIG_ENDIAN = frozenset({51})

# FBLs a SCSI poll may report.  JPEG codes are excluded: USBLCD.exe streams
# raw RGB565 only.
SCSI_POLL_CODES = frozenset({36, 37, 50, 51, 52, 53, 58, 100, 101, 102})

# F5 (HID Type 3) identity byte -> FBL is identity - 1.
F5_IDENTITIES = {0x36: 53, 0x65: 100, 0x66: 101}


def _profile(fbl: int, size: tuple[int, int] | None = None, pixel: str | None = None) -> PanelProfile | None:
    row = _FBL.get(fbl)
    if row is None:
        return None
    base_size, base_pixel, rotate = row
    return PanelProfile(fbl, size or base_size, pixel or base_pixel, rotate)


def fbl_for_pm(pm: int, sub: int, *, pm_is_fbl: bool) -> int | None:
    """Map a PM/SUB pair to an FBL; ``None`` when the pair is not published."""
    if (pm, sub) in PM_SUB_TO_FBL:
        return PM_SUB_TO_FBL[(pm, sub)]
    if pm in PM_TO_FBL:
        return PM_TO_FBL[pm]
    if pm_is_fbl and pm in _FBL:
        return pm
    return None


def _disambiguate(fbl: int, pm: int) -> tuple[int, int] | None:
    if fbl == 224:
        return _FBL_224_BY_PM.get(pm, (854, 480))
    if fbl == 192:
        return _FBL_192_BY_PM.get(pm, (1920, 462))
    return None


def hid_type2_profile(pm: int, sub: int) -> PanelProfile | None:
    """HID Type 2 (0416:5302): PM equals FBL unless overridden."""
    if pm == 0:
        return None
    fbl = fbl_for_pm(pm, sub, pm_is_fbl=True)
    if fbl is None:
        return None
    profile = _profile(fbl, _disambiguate(fbl, pm))
    if profile is not None and fbl == 54 and sub == 4:
        profile = PanelProfile(54, profile.size, "rgb565-le", profile.rotate)
    return profile


def bulk_profile(pm: int, sub: int) -> PanelProfile | None:
    """ChiZhu bulk (87AD:70DB) and LY: PM ladder, JPEG except RGB565 PMs."""
    if pm == 0:
        return None
    fbl = fbl_for_pm(pm, sub, pm_is_fbl=False)
    if fbl is None:
        if pm in BULK_SQUARE_PMS:
            fbl = 72
        elif pm in _FBL and pm in (128,):
            fbl = pm
        else:
            return None
    base = _profile(fbl, _disambiguate(fbl, pm))
    if base is None:
        return None
    pixel = BULK_RGB565_PMS.get(pm, "jpeg")
    return PanelProfile(fbl, base.size, pixel, base.rotate)


def scsi_profile(poll_code: int) -> PanelProfile | None:
    """SCSI (USBLCD.exe): poll byte 0 is the FBL; always raw RGB565."""
    if poll_code not in SCSI_POLL_CODES:
        return None
    base = _profile(poll_code)
    if base is None:
        return None
    pixel = "rgb565-be" if poll_code in _SCSI_BIG_ENDIAN else base.pixel_format
    return PanelProfile(base.fbl, base.size, pixel, base.rotate)


def f5_profile(identity: int) -> PanelProfile | None:
    """HID Type 3 / F5: identity byte -> FBL (identity - 1)."""
    fbl = F5_IDENTITIES.get(identity)
    return _profile(fbl) if fbl is not None else None


def known_resolutions() -> tuple[tuple[int, int], ...]:
    sizes = {row[0] for row in _FBL.values()} | set(_FBL_224_BY_PM.values()) | set(_FBL_192_BY_PM.values())
    return tuple(sorted(sizes))
