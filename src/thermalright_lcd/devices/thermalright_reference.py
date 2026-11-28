"""Thermalright panel models and the compatibility facade over the protocol families.

Protocol logic lives in :mod:`thermalright_lcd.devices.thermalright`, one
isolated adapter per family (SCSI, HID Type 2, HID Type 3 / F5, ChiZhu bulk,
LY / LY1).  This module keeps ONI's established API — ``MODELS``,
``detect_model``, ``build_probe``, ``frame_packets`` and
``ReferencePanelConnection`` — and maps a handshake-derived
:class:`~thermalright_lcd.devices.thermalright.PanelIdentity` onto exactly one
named model.  Nothing here enumerates USB or owns a handle.

Every geometry comes from the published vendor resolution ladder
(``thermalright.profiles``); names come from community hardware reports and the
InfoPanel database.  Only ONI's own 0416:5408 and 0416:5302 Trofeo panels are
physically verified.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
import struct
from ..live_state import DeviceDisconnected, SafetyError
from .thermalright import ProtocolError, SupportStatus, adapter_for, route
from .thermalright.common import PanelIdentity
from .thermalright.profiles import PanelProfile, bulk_profile, f5_profile, hid_type2_profile, scsi_profile
from .thermalright import scsi as _scsi
from .thermalright.ly import derive_pm_sub as _ly_pm_sub

_PROTOCOL = {"hid-type2": "trofeo", "bulk-chizhu": "chizhu", "ly-bulk": "trofeo-bulk", "ly1-bulk": "trofeo-bulk-ly1",
             "hid-type3-f5": "ali", "scsi": "scsi"}
_FAMILY = {value: key for key, value in _PROTOCOL.items()}


@dataclass(frozen=True, slots=True)
class ThermalrightPanelModel:
    key: str
    name: str
    vid_pid: str
    native_size: tuple[int, int]
    render_size: tuple[int, int]
    transport: str
    protocol: str
    pixel_format: str = "jpeg"
    pm: int | None = None
    sub: int | None = None
    identifier: str = ""
    physically_verified: bool = False
    reference_output: bool = True
    community_validated: bool = False
    evidence_source: str = ""
    family: str = ""
    status: str = SupportStatus.EXPERIMENTAL.value
    selector: int | None = None     # LY raw byte 20 / SCSI poll code / F5 identity
    fbl: int | None = None
    rotate_on_wire: bool = False
    generic: bool = False           # generated from the published ladder, no product name yet


_models: list[ThermalrightPanelModel] = []


def _add(key, name, vid_pid, family, profile: PanelProfile, *, pm=None, sub=None, identifier="", selector=None,
         native=None, render=None, verified=False, community=False, evidence="", generic=False):
    if profile is None:
        raise ValueError(f"model {key} has no published profile")
    if any(m.key == key for m in _models):
        return
    transport = route(vid_pid).windows_transport if family != "scsi" else "scsi"
    if vid_pid in ("0418:5303", "0418:5304"):
        transport = "hid"
    status = (SupportStatus.VERIFIED if verified else
              SupportStatus.EXPERIMENTAL if route(vid_pid) and route(vid_pid).output_allowed or family == "scsi" else
              SupportStatus.UNSUPPORTED).value
    _models.append(ThermalrightPanelModel(
        key, name, vid_pid, native or profile.size, render or profile.wire_size, transport, _PROTOCOL[family],
        profile.pixel_format, pm, sub, identifier, verified, True, community, evidence, family, status, selector,
        profile.fbl, profile.pixel_format.startswith("rgb565") and profile.rotate, generic))


# --- 0416:5302 HID Type 2 (PM at reply[5], SUB at reply[4]) -------------------
_HID2 = (
    (0x80, None, "trofeo-vision-686", 'Trofeo Vision 6.86"'),
    (0x3A, 0, "frozen-warframe-se", "Frozen Warframe SE"), (0x3A, None, "lm26", "LM26"),
    (0x20, None, "trofeo-vision-320", "Trofeo Vision 320x320"), (0x40, None, "trofeo-vision-1600x720", "Trofeo Vision 1600x720"),
    (0x0A, None, "trofeo-vision-960x540", "Trofeo Vision 960x540"), (0x0C, None, "trofeo-vision-800x480", "Trofeo Vision 800x480"),
    (0x24, None, "assassin-spirit-120-vision", 'Assassin Spirit 120 Vision 1.54"'),
    (0x31, None, "frozen-warframe-49", "Frozen Warframe (FBL 49)"), (0x32, None, "frozen-warframe", "Frozen Warframe (FBL 50)"),
    (0x33, None, "frozen-warframe-portrait", "Frozen Warframe (FBL 51)"), (0x34, None, "ba120-vision", 'BA120 Vision 2.4"'),
    (0x35, None, "lf20", "LF20"), (0x36, None, "lc5", "LC5"), (0x41, None, "elite-vision-916", 'Elite Vision 9.16"'),
    (0x64, None, "frozen-warframe-pro", "Frozen Warframe Pro (HID)"), (0x65, None, "elite-vision-hid", "Elite Vision (HID)"),
)
for pm, sub, key, name in _HID2:
    verified = key == "trofeo-vision-686"
    _add(key, name, "0416:5302", "hid-type2", hid_type2_profile(pm, sub if sub is not None else 0), pm=pm, sub=sub,
         identifier="BP21940" if verified else "", verified=verified)
for pm in (36, 37, 49, 50, 51, 52, 53, 54, 58, 60, 64, 72, 100, 101, 102, 114, 128, 129, 192, 224,
           5, 7, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 20, 32, 63, 65, 66, 68, 69):
    profile = hid_type2_profile(pm, 0)
    if profile is not None and not any(m.vid_pid == "0416:5302" and m.pm == pm for m in _models):
        w, h = profile.size
        _add(f"hid2-pm{pm}-{w}x{h}", f"Thermalright HID panel {w}x{h} (PM {pm})", "0416:5302", "hid-type2", profile, pm=pm, generic=True)

# --- 0416:5408 LY (raw reply byte 20 selects the variant) --------------------
_LY_113 = PanelProfile(192, (1920, 400), "jpeg", True)   # see docs: conflicting PM-69 evidence
_add("trofeo-vision-916", 'Trofeo Vision 9.16"', "0416:5408", "ly-bulk", bulk_profile(65, 0), pm=65, selector=1,
     native=(1920, 480), render=(1920, 462), verified=True)
_add("trofeo-vision-916-v2", 'Trofeo Vision 9.16" v2', "0416:5408", "ly-bulk", bulk_profile(65, 0), pm=65, selector=2,
     native=(1920, 480), render=(1920, 462))
_add("trofeo-vision-113", 'Trofeo Vision 11.3"', "0416:5408", "ly-bulk", _LY_113, pm=69, selector=5,
     native=(1920, 400), render=(1920, 400), evidence="manufacturer 1920x400; InfoPanel reply[20]=5")
_add("trofeo-ly-1280x480", "Trofeo LY panel 1280x480 (PM 68)", "0416:5408", "ly-bulk", bulk_profile(68, 0), pm=68, selector=4)
_LY_SELECT = {1: "trofeo-vision-916", 2: "trofeo-vision-916-v2", 3: "trofeo-vision-916-v2", 4: "trofeo-ly-1280x480", 5: "trofeo-vision-113"}

# --- 0416:5409 LY1 (PM = 49 + reply[20]) -------------------------------------
_add("trofeo-vision-916-ly1", 'Trofeo Vision 9.16" LY1', "0416:5409", "ly1-bulk", bulk_profile(65, 0), pm=65)
for pm in (63, 64, 66, 68, 69):
    p = bulk_profile(pm, 0)
    _add(f"ly1-pm{pm}-{p.size[0]}x{p.size[1]}", f"Trofeo LY1 panel {p.size[0]}x{p.size[1]} (PM {pm})", "0416:5409", "ly1-bulk", p, pm=pm, generic=True)

# --- 0416:5406 / 0418:530x HID Type 3 / F5 ----------------------------------
_add("ali-vision-320x240", "ALi Vision 320x240 (F5)", "0416:5406", "hid-type3-f5", f5_profile(0x36), selector=0x36)
_add("ali-vision-320x320", "ALi Vision 320x320 (F5)", "0416:5406", "hid-type3-f5", f5_profile(0x65), selector=0x65)
_add("ali-vision-320x320-f", "ALi Vision 320x320 (F5, 0x66)", "0416:5406", "hid-type3-f5", f5_profile(0x66), selector=0x66)
for vp in ("0418:5303", "0418:5304"):
    for code in (0x36, 0x65, 0x66):
        p = f5_profile(code)
        _add(f"taran-arms-{vp[5:]}-{code:02x}", f"TARAN ARMS {vp} {p.size[0]}x{p.size[1]}", vp, "hid-type3-f5", p, selector=code, generic=True)

# --- SCSI (poll byte 0 is the FBL) ------------------------------------------
_SCSI_NAMES = {"0402:3922": ("elite-vision-scsi", 'Frozen Warframe / Elite Vision 360 2.73"'),
               "87cd:70db": ("thermalright-scsi", "Thermalright LCD (SCSI)"),
               "0416:5406": ("winbond-scsi", "Thermalright AIO LCD (SCSI)")}
for vp, (base, label) in _SCSI_NAMES.items():
    for code in sorted(_scsi_codes := (36, 37, 50, 51, 52, 53, 58, 100, 101, 102)):
        p = scsi_profile(code)
        key = base if code == 100 else f"{base}-{code}"
        _add(key, f"{label} {p.size[0]}x{p.size[1]}" if code != 100 else label, vp, "scsi", p, selector=code, generic=code != 100)

# --- 87AD:70DB ChiZhu bulk (PM reply[24], SUB reply[36]) --------------------
_IDENTIFIED = (   # strict firmware-identifier + SUB names
    ("peerless-vision-360", "Grand / Hydro / Hyper / Peerless Vision 240/360", "SSCRM-V1", None, 4),
    ("wonder-vision-360", 'Wonder Vision 360 6.67"', "SSCRM-V3", 1, 64),
    ("wonder-vision-360-v2", 'Wonder Vision 360 6.67"', "SSCRM-V3", 0x20, 64),
    ("rainbow-vision-360", 'Rainbow Vision 360 6.67"', "SSCRM-V3", 2, 64),
    ("levita-vision-360", 'Levita Vision 360 6.67"', "SSCRM-V3", 3, 64),
    ("tl-m10-vision", "TL-M10 Vision", "SSCRM-V4", None, 65),
    ("elite-vision-360", "Thermalright 320x320 (SPISCRM-V2)", "SPISCRM-V2", 0x20, 32),
)
for key, name, ident, sub, pm in _IDENTIFIED:
    p = bulk_profile(pm, sub or 0)
    native = (2400, 1080) if ident == "SSCRM-V3" else None
    _add(key, name, "87ad:70db", "bulk-chizhu", p, pm=None, sub=sub, identifier=ident, native=native)

_chizhu = {
    (3,None):("core-vision","Core Vision"), (4,1):("hyper-vision","Hyper Vision"), (4,2):("rp130-vision","RP130 Vision"),
    (4,3):("lm16-se","LM16 SE"), (4,4):("lf10v","LF10V"), (4,5):("lm19-se","LM19 SE"),
    (4,0x2E):("phantom-spirit-120-vision","Phantom Spirit 120 Vision EVO"), (5,None):("mjolnir-vision","Mjolnir Vision"),
    (6,1):("frozen-warframe-ultra","Frozen Warframe Ultra"), (6,None):("frozen-vision-v2","Frozen Vision V2"),
    (7,1):("stream-vision","Stream Vision"), (7,2):("mjolnir-vision-pro","Mjolnir Vision Pro"), (7,None):("stream-vision","Stream Vision"),
    (9,None):("lc2jd","LC2JD"), (10,5):("lf16","LF16"), (10,6):("lf18","LF18"), (10,7):("ld6","LD6"), (10,None):("lc3","LC3"),
    (11,6):("ld8","LD8"), (11,None):("lf19","LF19"), (12,None):("lf17","LF17"), (13,None):("pc1","PC1"),
    (14,1):("stream-vision","Stream Vision"), (14,2):("mjolnir-vision-pro","Mjolnir Vision Pro"), (14,None):("stream-vision","Stream Vision"),
    (15,1):("lc7","LC7"), (15,None):("lc8","LC8"), (16,None):("cz2","CZ2"), (17,2):("lc9","LC9"), (17,None):("pc1","PC1"),
    (32,None):("chizhu-vision-320x320","ChiZhu Vision 320x320"),
    (63,1):("lm22","LM22"), (63,2):("lm27","LM27"), (63,3):("lm30","LM30"),
    (64,1):("lm22","LM22"), (64,2):("lm27","LM27"), (64,3):("lm30","LM30"),
    (65,1):("lf14","LF14"), (65,2):("lf14","LF14"), (65,3):("ld7","LD7"), (65,5):("ld7","LD7"), (65,4):("ld10","LD10"),
    (66,1):("lf14","LF14"), (66,2):("lf14","LF14"), (66,3):("ld7","LD7"), (66,4):("ld7","LD7"),
    (68,None):("lm24","LM24"), (69,2):("ld9","LD9"),
    (128,None):("lm24b","LM24"), (129,None):("grand-vision","Grand Vision"),
    (1,48):("lm22","LM22"), (1,49):("lf14","LF14"),
}
for (pm, sub), (key, name) in _chizhu.items():
    community = key == "frozen-warframe-ultra"
    _add(key, name, "87ad:70db", "bulk-chizhu", bulk_profile(pm, sub or 0), pm=pm, sub=sub, community=community,
         evidence="hstones community physical capture" if community else "")
for pm in (18, 20, 50):
    p = bulk_profile(pm, 0)
    _add(f"chizhu-pm{pm}-{p.size[0]}x{p.size[1]}", f"ChiZhu panel {p.size[0]}x{p.size[1]} (PM {pm})", "87ad:70db", "bulk-chizhu", p, pm=pm, generic=True)

MODELS = {model.key: model for model in _models}
SUPPORTED_VID_PIDS = frozenset(model.vid_pid for model in MODELS.values()) | {"0418:5303", "0418:5304"}


@dataclass(frozen=True, slots=True)
class ConnectedPanelCandidate:
    instance_id: str
    vid_pid: str
    service: str
    status: str
    container_id: str = ""
    interface_guid: str = ""
    device_path: str = ""


def parse_connected_candidates(payload: str) -> tuple[ConnectedPanelCandidate, ...]:
    """Filter a Windows PnP snapshot to physically present catalog identities."""
    raw=json.loads(payload or "[]")
    if isinstance(raw,dict):raw=[raw]
    found=[]
    for item in raw:
        instance=str(item.get("instance_id") or "")
        lowered=instance.lower();vid_pid=""
        for known in SUPPORTED_VID_PIDS:
            vid,pid=known.split(":")
            if f"vid_{vid}&pid_{pid}" in lowered:vid_pid=known;break
        if vid_pid and str(item.get("status") or "").upper()=="OK":
            found.append(ConnectedPanelCandidate(instance,vid_pid,str(item.get("service") or ""),"connected",str(item.get("container_id") or ""),str(item.get("interface_guid") or ""),str(item.get("device_path") or "")))
    return tuple(found)


def _instance_id_from_interface_path(path: str) -> str | None:
    match=re.search(r"usb#(vid_[0-9a-f]{4}&pid_[0-9a-f]{4}(?:&mi_[0-9a-f]{2})?)#([^#]+)#",path,re.I)
    return f"USB\\{match.group(1)}\\{match.group(2)}".upper() if match else None


def enumerate_connected_candidates(path_enumerator=None, snapshot=None) -> tuple[ConnectedPanelCandidate, ...]:
    """Enumerate only registered interfaces for supported WinUSB identities.

    The old implementation queried properties for every USB PnP node and asked
    for a device-interface property on device objects.  On some Windows hosts
    that query never completes.  Interface enumeration is native and bounded;
    PnP metadata comes from the transaction-scoped native snapshot.
    """
    from ..windows_usb import enumerate_registered_winusb_paths
    supported=("87ad:70db","0416:5409","0416:5406")
    paths=(path_enumerator or enumerate_registered_winusb_paths)(supported)
    if snapshot is None:
        from ..windows_metadata import collect_windows_metadata_snapshot
        snapshot=collect_windows_metadata_snapshot()
    found=[]
    for vid_pid,path in paths:
        instance=_instance_id_from_interface_path(path)
        if not instance:continue
        try:data=snapshot.exact(instance)
        except (DeviceDisconnected,SafetyError):continue
        if data.status.upper()!="OK" or not data.container_id:continue
        guid_match=re.search(r"(#\{[0-9a-f-]+\})$",path,re.I);guid=guid_match.group(1)[1:] if guid_match else ""
        found.append(ConnectedPanelCandidate(instance,vid_pid,data.service,"connected",data.container_id,guid,path))
    return tuple(found)


@dataclass(frozen=True, slots=True)
class ChiZhuInitResponse:
    """Structured ChiZhu init response without conflating firmware layouts.

    Existing reference fixtures use the low byte at offset 28 as a legacy
    discriminator.  The hstones Frozen Warframe Ultra capture instead carries
    a distinct value of 32 there and its variant discriminator at offset 32.
    Both fields remain explicit so other shared-VID/PID models retain their
    established fail-closed behavior.
    """
    identifier: str
    magic_valid: bool
    signature: int
    pm: int
    field_28: int
    variant: int
    field_36: int
    field_40: int
    ready: int


def parse_chizhu_init_response(response: bytes) -> ChiZhuInitResponse | None:
    if len(response) < 60:
        return None
    if response[4:8] == b"\xa1\xa2\xa3\xa4":
        return None
    identifier=response[4:20].rstrip(b"\0").decode("ascii","ignore")
    values=struct.unpack_from("<7I",response,20)
    return ChiZhuInitResponse(identifier,response[:4] == b"\x12\x34\x56\x78",*values[:6],struct.unpack_from("<I",response,56)[0])


def _captured_frozen_warframe_ultra(response: ChiZhuInitResponse) -> bool:
    """Match only the complete, real community-captured firmware signature."""
    return (
        response.magic_valid and response.identifier == "SSCRM-V1" and response.pm == 6 and
        response.field_28 == 32 and response.variant == 1 and
        response.field_36 == 1 and response.field_40 == 2 and response.ready == 1
    )


def _only(candidates: list[ThermalrightPanelModel]) -> ThermalrightPanelModel | None:
    unique = {item.key: item for item in candidates}
    return next(iter(unique.values())) if len(unique) == 1 else None


def identify(vid_pid: str, transport: str, response: bytes) -> PanelIdentity | None:
    """Protocol-level identity for a handshake reply, or ``None`` (fail-closed)."""
    adapter = adapter_for(vid_pid, transport)
    if adapter is None:
        return None
    try:
        return adapter.parse_handshake(vid_pid, bytes(response or b""))
    except ProtocolError:
        return None


def _model_for(identity: PanelIdentity, response: bytes) -> ThermalrightPanelModel | None:
    vp = identity.vid_pid
    if identity.family == "scsi":
        return _only([m for m in MODELS.values() if m.vid_pid == vp and m.family == "scsi" and m.selector == identity.code])
    if identity.family == "hid-type3-f5":
        return _only([m for m in MODELS.values() if m.vid_pid == vp and m.family == identity.family and m.selector == identity.code])
    if identity.family == "hid-type2":
        pool = [m for m in MODELS.values() if m.vid_pid == vp and m.family == identity.family and m.pm == identity.pm]
        exact = [m for m in pool if m.sub == identity.sub]
        return _only(exact) or _only([m for m in pool if m.sub is None])
    if identity.family == "ly-bulk":
        raw = dict(identity.details).get("raw_20")
        key = _LY_SELECT.get(raw)
        if key is None:
            return None
        model = MODELS[key]
        return model if model.pm == identity.pm else None
    if identity.family == "ly1-bulk":
        return _only([m for m in MODELS.values() if m.vid_pid == vp and m.family == identity.family and m.pm == identity.pm])
    if identity.family == "bulk-chizhu":
        parsed = parse_chizhu_init_response(response)
        if identity.pm == 6 and parsed is not None and parsed.field_28 == 32:
            # Observed firmware layout: only the complete community capture is
            # authorized; altered evidence must not fall through to PM 6 wildcards.
            return MODELS["frozen-warframe-ultra"] if _captured_frozen_warframe_ultra(parsed) else None
        if identity.pm == 6 and identity.sub == 1:
            return None   # Ultra is authorized only through its complete captured signature
        strict = [m for m in MODELS.values() if m.vid_pid == vp and m.identifier and m.identifier == identity.serial
                  and m.sub == identity.sub and m.render_size == identity.wire_size]
        if strict:
            return _only(strict)
        loose = [m for m in MODELS.values() if m.vid_pid == vp and m.identifier and m.identifier == identity.serial
                 and m.sub is None and m.render_size == identity.wire_size]
        entry = _chizhu.get((identity.pm, identity.sub)) or _chizhu.get((identity.pm, None))
        if identity.pm == 9 and (identity.sub or 0) >= 5:
            entry = ("lf19", "LF19")
        if entry:
            return MODELS[entry[0]]
        if loose:
            return _only(loose)
        return _only([m for m in MODELS.values() if m.vid_pid == vp and m.pm == identity.pm and m.identifier == ""])
    return None


def detect_model(vid_pid: str, transport: str, response: bytes) -> ThermalrightPanelModel | None:
    """Return one exact model or ``None``; never guesses on shared identifiers.

    Models on UNSUPPORTED routes are never returned, so the catalog alone can
    not authorise output for them.
    """
    identity = identify(vid_pid, transport, response)
    if identity is None:
        return None
    model = _model_for(identity, bytes(response or b""))
    if model is None or model.status == SupportStatus.UNSUPPORTED.value:
        return None
    return model


def build_probe(vid_pid: str, transport: str) -> bytes:
    adapter = adapter_for(vid_pid, transport)
    if adapter is None or adapter.family == "scsi":
        raise ValueError("no reviewed probe for VID/PID and transport")
    return adapter.handshake_request(vid_pid)


def identity_for_model(model: ThermalrightPanelModel) -> PanelIdentity:
    """The protocol identity a model frames with (size = transmitted raster)."""
    profile = PanelProfile(model.fbl or 0, model.render_size, model.pixel_format, False)
    return PanelIdentity(model.family, model.vid_pid, profile, pm=model.pm, sub=model.sub, code=model.selector)


def frame_packets(model: ThermalrightPanelModel, payload: bytes) -> tuple[bytes, ...]:
    """Construct wire frames after the caller validated payload format/size."""
    adapter = adapter_for(model.vid_pid, model.transport)
    if adapter is None:
        raise ValueError(f"frame construction is not defined for {model.protocol}")
    return adapter.build_frame(identity_for_model(model), payload).writes


def build_scsi_cdb(command: int, data_size: int) -> bytes:
    """16-byte USBLCD vendor CDB (no CRC; see thermalright.scsi)."""
    return _scsi.build_cdb(command, data_size)


def ack_size_for(model: ThermalrightPanelModel) -> int | None:
    return {"trofeo-bulk": 512, "trofeo-bulk-ly1": 511, "ali": 16}.get(model.protocol)


class ReferencePanelConnection:
    """Bounded protocol session over an already identity-validated transport.

    The transport is injected: enumeration must first prove that a physical
    interface exists and bind its stable identity.  Construction never opens a
    handle and the catalog alone can never create a session.  Any transport
    failure (including a disconnect) closes the session before propagating.
    """

    def __init__(self, vid_pid: str, transport_name: str, transport, out_endpoint: str, in_endpoint: str,
                 *, timeout_ms: int = 5000, max_frame_writes: int = 4096):
        self.vid_pid=vid_pid.lower();self.transport_name=transport_name.lower();self.transport=transport
        self.out_endpoint=out_endpoint;self.in_endpoint=in_endpoint;self.timeout_ms=timeout_ms
        self.max_frame_writes=max_frame_writes;self.model=None;self._opened=False;self._writes=0

    def _close_quietly(self):
        self._opened=False
        try:self.transport.close(self.timeout_ms)
        except Exception:pass

    def open(self):
        if self._opened:return self.model
        adapter=adapter_for(self.vid_pid,self.transport_name)
        if adapter is None:raise RuntimeError("no protocol adapter for this VID/PID and transport")
        discover=getattr(self.transport,"discover",None)
        if discover:
            identity=discover();revalidate=getattr(self.transport,"revalidate",None)
            if revalidate:revalidate(identity)
        self.transport.open(self.timeout_ms)
        try:
            probe=adapter.handshake_request(self.vid_pid)
            if self.transport.write(self.out_endpoint,probe,self.timeout_ms)<len(probe):raise RuntimeError("short initialization write")
            response=self.transport.read(self.in_endpoint,adapter.read_size(self.vid_pid),self.timeout_ms)
            self.model=detect_model(self.vid_pid,self.transport_name,response)
            if self.model is None:raise RuntimeError("initialization response did not identify one supported model")
            self._opened=True;return self.model
        except Exception:
            self._close_quietly();raise

    def _deliver(self,model,packets):
        if self._writes+len(packets)>self.max_frame_writes:raise RuntimeError("reference panel write budget exceeded")
        total=0
        try:
            for packet in packets:
                written=self.transport.write(self.out_endpoint,packet,self.timeout_ms)
                if written<len(packet):raise RuntimeError("short frame write")
                total+=len(packet);self._writes+=1
            ack_size=ack_size_for(model)
            if ack_size:
                ack=self.transport.read(self.in_endpoint,ack_size,self.timeout_ms)
                if not ack:raise RuntimeError("missing frame acknowledgement")
                if model.family.startswith("ly") and bytes(ack[:2])!=b"\x03\xff":raise RuntimeError("invalid LY frame acknowledgement")
        except (DeviceDisconnected,SafetyError):
            self._close_quietly();raise
        except Exception:
            self._close_quietly();raise
        return total

    def send(self,payload: bytes) -> int:
        model=self.open();return self._deliver(model,frame_packets(model,payload))

    def send_encoded(self, encoded) -> int:
        model=self.open()
        if encoded.dimensions != model.render_size or encoded.vid_pid != model.key:
            raise RuntimeError("encoded frame does not match detected reference model")
        return self._deliver(model,encoded.writes)

    __call__ = send_encoded

    def close(self):
        if self._opened:self.transport.close(self.timeout_ms)
        self._opened=False
