"""Read-only community display diagnostics and portable support packages.

This module intentionally has no dependency on output transports.  SafeScanner
accepts metadata/descriptor readers only; it cannot initialize a protocol,
write a report/pipe/serial port, reset a device, or create an output session.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
from typing import Callable, Iterable, Mapping
import zipfile
import ctypes
from ctypes import wintypes

from . import __version__
from .devices.catalog import catalog_models
from .windows_metadata import WindowsDeviceMetadata, WindowsMetadataSnapshot, collect_windows_metadata_snapshot

SCHEMA_VERSION = "oni-support-package/2"
LEGACY_SCHEMA_VERSION = "oni-support-package/1"
MAX_PACKAGE_BYTES = 256 * 1024 * 1024
MAX_MEMBER_BYTES = 192 * 1024 * 1024
MAX_MEMBERS = 32


class Evidence(str, Enum):
    OBSERVED_WINDOWS = "OBSERVED_WINDOWS"
    OBSERVED_DESCRIPTOR = "OBSERVED_DESCRIPTOR"
    CATALOG_REFERENCE = "CATALOG_REFERENCE"
    USER_SUPPLIED = "USER_SUPPLIED"
    UNKNOWN = "UNKNOWN"


class MatchState(str, Enum):
    EXACT_IDENTITY_MATCH = "EXACT_IDENTITY_MATCH"
    POSSIBLE_FAMILY_MATCH = "POSSIBLE_FAMILY_MATCH"
    AMBIGUOUS = "AMBIGUOUS"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class ObservedValue:
    value: object
    provenance: Evidence


@dataclass(frozen=True, slots=True)
class EndpointFingerprint:
    address: int
    direction: str
    transfer_type: str
    maximum_packet_size: int | None = None


@dataclass(frozen=True, slots=True)
class InterfaceFingerprint:
    instance_id: str = ""
    path: str = ""
    guid: str = ""
    number: int | None = None
    class_code: int | None = None
    subclass: int | None = None
    protocol: int | None = None
    transport: str = "unknown"
    endpoints: tuple[EndpointFingerprint, ...] = ()
    usage_page: int | None = None
    usage: int | None = None
    input_report_length: int | None = None
    output_report_length: int | None = None
    feature_report_length: int | None = None
    report_ids: tuple[int, ...] = ()
    access_error: str = ""
    parent_instance_id: str = ""
    container_id: str = ""
    class_name: str = ""
    service: str = ""
    description: str = ""


@dataclass(frozen=True, slots=True)
class HardwareFingerprint:
    vid: int
    pid: int
    revision: int | None
    instance_id: str
    hardware_ids: tuple[str, ...]
    compatible_ids: tuple[str, ...]
    parent_instance_id: str
    container_id: str
    class_name: str
    service: str
    driver_inf: str
    manufacturer: str
    description: str
    location: str
    transport_types: tuple[str, ...]
    interfaces: tuple[InterfaceFingerprint, ...]
    provenance: Mapping[str, str] = field(default_factory=dict)
    child_instance_ids: tuple[str, ...] = ()

    @property
    def vid_pid(self) -> str:
        return f"{self.vid:04x}:{self.pid:04x}"

    def protocol_identity(self) -> dict:
        """Stable identity fields only; excludes paths, serials, ports and GUIDs."""
        return {
            "vid_pid": self.vid_pid,
            "revision": self.revision,
            "service": self.service.casefold(),
            "transports": list(self.transport_types),
            "interfaces": [{
                "number": item.number, "class": item.class_code,
                "subclass": item.subclass, "protocol": item.protocol,
                "transport": item.transport,
                "endpoints": [asdict(ep) for ep in item.endpoints],
                "usage_page": item.usage_page, "usage": item.usage,
                "input_report_length": item.input_report_length,
                "output_report_length": item.output_report_length,
                "feature_report_length": item.feature_report_length,
            } for item in self.interfaces],
        }

    def deterministic_id(self) -> str:
        raw = json.dumps(self.protocol_identity(), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True)
class CatalogMatch:
    state: MatchState
    candidates: tuple[str, ...]
    support_statuses: tuple[str, ...]
    possible_protocol_families: tuple[str, ...]
    protocol_verification: str
    evidence: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ScanResult:
    fingerprint: HardwareFingerprint
    match: CatalogMatch
    warnings: tuple[str, ...] = ()


_KNOWN_VENDORS = {0x0416, 0x87AD, 0x87CD, 0x0402, 0x0418, 0x4E58, 0x33C3, 0x264A, 0x26CE, 0x1CBE, 0x345F, 0x1A86, 0x1908}
_EXCLUDED_CLASSES = {"keyboard", "mouse", "camera", "audioendpoint", "media", "biometric", "bluetooth"}


def _identity(instance_id: str) -> tuple[int, int, int | None] | None:
    match = re.search(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})(?:&REV_([0-9A-F]{4}))?", instance_id, re.I)
    if not match:
        return None
    return int(match[1], 16), int(match[2], 16), int(match[3], 16) if match[3] else None


def _mi(instance_id: str) -> int | None:
    match = re.search(r"&MI_([0-9A-F]{2})", instance_id, re.I)
    return int(match[1], 16) if match else None


def _transport(record: WindowsDeviceMetadata) -> str:
    service, cls = record.service.casefold(), record.class_name.casefold()
    if "hid" in service or cls == "hidclass": return "hid"
    if "winusb" in service: return "winusb"
    if cls in {"ports", "modem"} or "usbser" in service: return "serial"
    if cls in {"diskdrive", "scsiadapter"} or "usbstor" in service: return "mass-storage/scsi"
    if cls == "usb" or "usb" in service: return "generic-usb"
    return "unknown"


def _candidate(record: WindowsDeviceMetadata, catalog_ids: set[str]) -> bool:
    ident = _identity(record.instance_id)
    if not ident or record.class_name.casefold() in _EXCLUDED_CLASSES:
        return False
    if "billboard" in " ".join((record.description, record.manufacturer)).casefold():
        return False
    vid_pid = f"{ident[0]:04x}:{ident[1]:04x}"
    known = vid_pid in catalog_ids or ident[0] in _KNOWN_VENDORS
    display_hint = any(token in " ".join((record.class_name, record.service, record.description, record.manufacturer)).casefold()
                       for token in ("display", "lcd", "winusb", "usbdk"))
    return known or display_hint


def match_catalog(fingerprint: HardwareFingerprint, resolved_catalog_key: str = "") -> CatalogMatch:
    matches = tuple(model for model in catalog_models() if fingerprint.vid_pid in {value.casefold() for value in model.identifiers})
    if not matches:
        return CatalogMatch(MatchState.UNKNOWN, (), (), (), "REQUIRED", ("No catalog identity matched.",))
    if resolved_catalog_key:
        resolved = next((model for model in matches if model.key.casefold() == resolved_catalog_key.casefold()), None)
        if resolved is not None:
            return CatalogMatch(MatchState.EXACT_IDENTITY_MATCH, (resolved.key,), (resolved.status,),
                                (resolved.connection_type.casefold(),), "VERIFIED_BY_EXISTING_ONI_EVIDENCE",
                                (f"Active ONI lifecycle resolved this physical identity as {resolved.key}.",
                                 "Safe Scan reused the existing resolved identity and sent no device commands."))
    keys = tuple(model.key for model in matches)
    statuses = tuple(dict.fromkeys(model.status for model in matches))
    protocols = tuple(dict.fromkeys(model.connection_type.casefold() for model in matches))
    verified = tuple(model for model in matches if model.status.casefold() == "verified")
    if len(matches) == 1 and len(verified) == 1:
        state, verification = MatchState.EXACT_IDENTITY_MATCH, "VERIFIED_BY_EXISTING_ONI_EVIDENCE"
    elif len(matches) == 1:
        state, verification = MatchState.POSSIBLE_FAMILY_MATCH, "REQUIRED"
    elif len({model.family for model in matches}) == 1:
        state, verification = MatchState.POSSIBLE_FAMILY_MATCH, "REQUIRED"
    else:
        state, verification = MatchState.AMBIGUOUS, "REQUIRED"
    return CatalogMatch(state, keys, statuses, protocols, verification,
                        (f"VID/PID {fingerprint.vid_pid} matched {len(matches)} catalog reference(s).",
                         "Catalog identity does not independently prove protocol compatibility."))


def _same_physical_device(left: WindowsDeviceMetadata, right: WindowsDeviceMetadata) -> bool:
    """Join only reliable Windows topology relationships; names are never evidence."""
    if left.container_id and right.container_id and left.container_id.casefold() == right.container_id.casefold():
        return True
    left_id, right_id = left.instance_id.casefold(), right.instance_id.casefold()
    return bool((left.parent and left.parent.casefold() == right_id)
                or (right.parent and right.parent.casefold() == left_id))


def _physical_groups(candidates: tuple[WindowsDeviceMetadata, ...]) -> tuple[tuple[WindowsDeviceMetadata, ...], ...]:
    groups: list[list[WindowsDeviceMetadata]] = []
    for candidate in candidates:
        related = [index for index, group in enumerate(groups)
                   if any(_same_physical_device(candidate, member) for member in group)]
        if not related:
            groups.append([candidate]); continue
        primary = related[0]; groups[primary].append(candidate)
        for index in reversed(related[1:]):
            groups[primary].extend(groups.pop(index))
    return tuple(tuple(group) for group in groups)


def _resolved_key(group: tuple[WindowsDeviceMetadata, ...], identities: tuple[object, ...]) -> str:
    observed = {item.instance_id.casefold() for item in group}
    for identity in identities:
        stable_id = str(getattr(identity, "stable_id", "") or "").casefold()
        catalog_key = str(getattr(identity, "catalog_key", "") or "")
        if stable_id and catalog_key and stable_id in observed:
            return catalog_key
    return ""


class SafeScanner:
    """Explicitly invoked descriptor scanner with no writable dependency surface."""
    def __init__(self, snapshot_supplier: Callable[[], WindowsMetadataSnapshot] | None = None,
                 hid_enumerator: Callable[[], Iterable[str]] | None = None,
                 hid_inspector: Callable[[str], object] | None = None,
                 usb_descriptor_reader: Callable[[WindowsDeviceMetadata], Iterable[InterfaceFingerprint]] | None = None,
                 resolved_identities: Iterable[object] = ()):
        self._snapshot_supplier = snapshot_supplier or (lambda:collect_windows_metadata_snapshot(diagnostic_candidates=True))
        self._hid_enumerator = hid_enumerator
        self._hid_inspector = hid_inspector
        self._usb_descriptor_reader = usb_descriptor_reader
        self._resolved_identities = tuple(resolved_identities)

    def candidates(self) -> tuple[WindowsDeviceMetadata, ...]:
        snapshot = self._snapshot_supplier()
        catalog_ids = {identifier.casefold() for model in catalog_models() for identifier in model.identifiers}
        return tuple(item for item in snapshot.devices if _candidate(item, catalog_ids))

    def scan(self, selected_instance_id: str | None = None) -> tuple[ScanResult, ...]:
        snapshot = self._snapshot_supplier(); catalog_ids = {identifier.casefold() for model in catalog_models() for identifier in model.identifiers}
        candidates = tuple(item for item in snapshot.devices if _candidate(item, catalog_ids))
        groups = _physical_groups(candidates)
        if selected_instance_id:
            selected = next((item for item in candidates if item.instance_id.casefold() == selected_instance_id.casefold()), None)
            if selected is None: raise ValueError("selected target is not a Safe Scan candidate")
            groups = tuple(group for group in groups if selected in group)
        results=[]
        for group in groups:
            resolved_key = _resolved_key(group, self._resolved_identities)
            stable_ids = {str(getattr(item, "stable_id", "") or "").casefold() for item in self._resolved_identities}
            root=min(group,key=lambda item:(item.instance_id.casefold() not in stable_ids,
                                            -sum(member.parent.casefold()==item.instance_id.casefold() for member in group),
                                            "&mi_" in item.instance_id.casefold(),
                                            _transport(item) not in {"hid","winusb"},len(item.instance_id)))
            ident=_identity(root.instance_id)
            if not ident: continue
            revision=ident[2]
            if revision is None:
                revision=next((parsed[2] for value in root.hardware_ids if (parsed:=_identity(value)) and parsed[2] is not None),None)
            members=tuple(item for item in snapshot.devices if item in group
                          or any(_same_physical_device(item, member) for member in group))
            interfaces=[InterfaceFingerprint(instance_id=item.instance_id,number=_mi(item.instance_id),transport=_transport(item),
                        parent_instance_id=item.parent,container_id=item.container_id,class_name=item.class_name,
                        service=item.service,description=item.description)
                        for item in members if item.instance_id.casefold()!=root.instance_id.casefold()]
            warnings=[]
            if self._hid_enumerator and self._hid_inspector:
                for path in self._hid_enumerator():
                    if f"vid_{ident[0]:04x}&pid_{ident[1]:04x}" not in path.casefold(): continue
                    try:
                        info=self._hid_inspector(path)
                        interfaces.append(InterfaceFingerprint(path=path,number=_mi(path),transport="hid",
                            usage_page=getattr(info,"usage_page",None),usage=getattr(info,"usage",None),
                            input_report_length=getattr(info,"input_report_bytes",None),
                            output_report_length=getattr(info,"output_report_bytes",None),
                            feature_report_length=getattr(info,"feature_report_bytes",None)))
                    except (OSError, PermissionError) as exc:
                        interfaces.append(InterfaceFingerprint(path=path,number=_mi(path),transport="hid",access_error=type(exc).__name__))
                        warnings.append(f"HID metadata partial: {type(exc).__name__}")
            if self._usb_descriptor_reader:
                try: interfaces.extend(self._usb_descriptor_reader(root))
                except (OSError, PermissionError) as exc: warnings.append(f"USB metadata partial: {type(exc).__name__}")
            transports=tuple(dict.fromkeys([_transport(item) for item in members]+[item.transport for item in interfaces]))
            fp=HardwareFingerprint(ident[0],ident[1],revision,root.instance_id,root.hardware_ids,root.compatible_ids,
                root.parent,root.container_id,root.class_name,root.service,root.driver_inf,root.manufacturer,
                root.description,root.location,transports,tuple(interfaces),{
                    "identity":Evidence.OBSERVED_WINDOWS.value,"topology":Evidence.OBSERVED_WINDOWS.value,
                    "interfaces":Evidence.OBSERVED_DESCRIPTOR.value if any(item.path for item in interfaces) else Evidence.OBSERVED_WINDOWS.value},
                tuple(item.instance_id for item in members if item.instance_id.casefold()!=root.instance_id.casefold()))
            results.append(ScanResult(fp,match_catalog(fp,resolved_key),tuple(warnings)))
        return tuple(results)


def default_safe_scanner(resolved_identities: Iterable[object] = ()) -> SafeScanner:
    """Build the production Safe Scan reader set without output-capable adapters."""
    from .windows_hid import enumerate_paths, inspect_path
    return SafeScanner(
        hid_enumerator=enumerate_paths,
        hid_inspector=inspect_path,
        usb_descriptor_reader=read_only_winusb_interfaces,
        resolved_identities=resolved_identities,
    )


def read_only_winusb_interfaces(record: WindowsDeviceMetadata) -> tuple[InterfaceFingerprint, ...]:
    """Query WinUSB descriptors using GENERIC_READ; no transfer API is loaded."""
    if os.name!="nt" or record.service.casefold()!="winusb":return ()
    from .windows_usb import enumerate_registered_winusb_paths
    paths=tuple(path for vid_pid,path in enumerate_registered_winusb_paths((record.vid_pid,)) if vid_pid==record.vid_pid)
    if not paths:return ()
    kernel=ctypes.WinDLL("kernel32",use_last_error=True);winusb=ctypes.WinDLL("winusb",use_last_error=True)
    kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE];kernel.CreateFileW.restype=wintypes.HANDLE
    kernel.CloseHandle.argtypes=[wintypes.HANDLE];kernel.CloseHandle.restype=wintypes.BOOL
    winusb.WinUsb_Initialize.argtypes=[wintypes.HANDLE,ctypes.POINTER(ctypes.c_void_p)];winusb.WinUsb_Initialize.restype=wintypes.BOOL
    class Descriptor(ctypes.Structure):_fields_=[("Length",ctypes.c_ubyte),("DescriptorType",ctypes.c_ubyte),("InterfaceNumber",ctypes.c_ubyte),("AlternateSetting",ctypes.c_ubyte),("NumEndpoints",ctypes.c_ubyte),("InterfaceClass",ctypes.c_ubyte),("InterfaceSubClass",ctypes.c_ubyte),("InterfaceProtocol",ctypes.c_ubyte),("Interface",ctypes.c_ubyte)]
    class Pipe(ctypes.Structure):_fields_=[("PipeType",ctypes.c_int),("PipeId",ctypes.c_ubyte),("MaximumPacketSize",ctypes.c_ushort),("Interval",ctypes.c_ubyte)]
    output=[];type_names={0:"control",1:"isochronous",2:"bulk",3:"interrupt"}
    for path in paths:
        handle=kernel.CreateFileW(path,0x80000000,0x3,None,3,0x40000000,None);usb=ctypes.c_void_p()
        if handle==ctypes.c_void_p(-1).value:raise PermissionError(ctypes.get_last_error(),"read-only WinUSB descriptor open")
        try:
            if not winusb.WinUsb_Initialize(handle,ctypes.byref(usb)):raise OSError(ctypes.get_last_error(),"WinUsb_Initialize read-only descriptor query")
            descriptor=Descriptor()
            if not winusb.WinUsb_QueryInterfaceSettings(usb,0,ctypes.byref(descriptor)):raise OSError(ctypes.get_last_error(),"WinUsb_QueryInterfaceSettings")
            endpoints=[]
            for index in range(descriptor.NumEndpoints):
                pipe=Pipe()
                if not winusb.WinUsb_QueryPipe(usb,0,index,ctypes.byref(pipe)):raise OSError(ctypes.get_last_error(),"WinUsb_QueryPipe")
                endpoints.append(EndpointFingerprint(pipe.PipeId,"in" if pipe.PipeId&0x80 else "out",type_names.get(pipe.PipeType,"unknown"),pipe.MaximumPacketSize))
            output.append(InterfaceFingerprint(path=path,number=descriptor.InterfaceNumber,class_code=descriptor.InterfaceClass,
                subclass=descriptor.InterfaceSubClass,protocol=descriptor.InterfaceProtocol,transport="winusb",endpoints=tuple(endpoints)))
        finally:
            if usb:winusb.WinUsb_Free(usb)
            kernel.CloseHandle(handle)
    return tuple(output)


class Redactor:
    def __init__(self): self._values: dict[str,str]={}; self._counts: dict[str,int]={}
    def token(self, kind: str, value: str) -> str:
        if not value:return value
        key=f"{kind}:{value.casefold()}"
        if key not in self._values:
            self._counts[kind]=self._counts.get(kind,0)+1; self._values[key]=f"TARGET_{kind}_{chr(64+self._counts[kind])}"
        return self._values[key]

    def public_fingerprint(self, fingerprint: HardwareFingerprint) -> dict:
        value=asdict(fingerprint)
        value["instance_id"]=self.token("INSTANCE",fingerprint.instance_id)
        value["parent_instance_id"]=self.token("PARENT",fingerprint.parent_instance_id)
        value["container_id"]=self.token("CONTAINER",fingerprint.container_id)
        value["location"]=self.token("LOCATION",fingerprint.location)
        value["child_instance_ids"]=[self.token("CHILD",item) for item in fingerprint.child_instance_ids]
        for interface in value["interfaces"]:
            interface["instance_id"]=self.token("INTERFACE",interface["instance_id"])
            interface["path"]=self.token("PATH",interface["path"])
            interface["parent_instance_id"]=self.token("PARENT",interface["parent_instance_id"])
            interface["container_id"]=self.token("CONTAINER",interface["container_id"])
        return value


def _result_dict(result: ScanResult, *, public: bool, redactor: Redactor | None = None) -> dict:
    fingerprint=(redactor or Redactor()).public_fingerprint(result.fingerprint) if public else asdict(result.fingerprint)
    return {"fingerprint":fingerprint,"fingerprint_id":result.fingerprint.deterministic_id(),
            "catalog_match":asdict(result.match),"warnings":list(result.warnings)}


def export_support_package(results: Iterable[ScanResult], output_dir: Path, *, include_private: bool = False,
                           now: datetime | None = None, oni_version: str = __version__, capture_bundle=None) -> Path:
    from .display_discovery import DiscoverySnapshot, assess_result, assessment_dict
    snapshot=results if isinstance(results,DiscoverySnapshot) else None
    items=tuple(snapshot.results if snapshot is not None else results)
    if not items: raise ValueError("at least one selected target is required")
    now=(now or datetime.now(timezone.utc)).astimezone(timezone.utc); stamp=now.strftime("%Y%m%d-%H%M%S")
    output_dir.mkdir(parents=True,exist_ok=True); path=output_dir/f"ONI-Support-Package-{stamp}.zip"
    redactor=Redactor(); public={"schema":SCHEMA_VERSION,"targets":[_result_dict(item,public=True,redactor=redactor) for item in items]}
    assessments=tuple(item.assessment for item in snapshot.evidence) if snapshot is not None else tuple(assess_result(item) for item in items)
    developer={"schema":SCHEMA_VERSION,"engine_schema":getattr(snapshot,"schema","oni-display-discovery/1"),
               "targets":[{"fingerprint_id":item.fingerprint.deterministic_id(),"assessment":assessment_dict(assessment)} for item,assessment in zip(items,assessments)],
               "capture_evidence":[] if capture_bundle is None else [{"association":capture_bundle.analysis.association.value,"sufficiency":capture_bundle.analysis.sufficiency.value,"sha256":capture_bundle.analysis.capture_sha256}],"intentional_device_writes":0,
               "safety_policy":"NO_INTENTIONAL_DEVICE_WRITES_FOR_UNKNOWN_HARDWARE"}
    manifest={"schema":SCHEMA_VERSION,"oni_version":oni_version,"windows_version":platform.platform(),
              "scan_timestamp":now.isoformat(),"safe_scan":True,"target_count":len(items),
              "selected_target_identity":[item.fingerprint.vid_pid for item in items],
              "catalog_match_state":[item.match.state.value for item in items],
              "possible_protocol_families":[list(item.match.possible_protocol_families) for item in items],
              "protocol_verification_state":[item.match.protocol_verification for item in items],
              "active_write_operations_performed":False,"private_report_included":bool(include_private),
              "engine_session_completed_cleanly":bool(getattr(snapshot,"completed_cleanly",True)),
              "readiness":[assessment.readiness.value for assessment in assessments],"capture_included":capture_bundle is not None}
    reports=[]
    for item,assessment in zip(items,assessments):
        fp=item.fingerprint
        capture_plan=assessment.capture_plan or ("No protocol capture requested by this assessment.",)
        reports.append(f"DEVICE\n{fp.description or fp.manufacturer or 'USB Display'}\nVID:PID {fp.vid_pid.upper()}\n\nWHAT WE OBSERVED\nWindows identity, topology and passive interface metadata only.\nTransports: {', '.join(fp.transport_types) or 'unknown'}\n\nWHAT IS ONLY CATALOG REFERENCE\n{', '.join(item.match.candidates) or 'No catalog candidate'}\n\nPROTOCOL ANALYSIS\n{', '.join(candidate.family for candidate in assessment.protocol_candidates) or 'No passive candidate'}\n\nIMPLEMENTATION READINESS\n{assessment.readiness.value}: {assessment.reason}\n\nMISSING INFORMATION\n"+"\n".join(f"- {value}" for value in assessment.missing_evidence or ("None",))+"\n\nNEXT STEP\n"+"\n".join(f"{index}. {value}" for index,value in enumerate(capture_plan,1))+"\n\nSAFETY NOTES\nNo intentional device writes were performed. Catalog similarity did not authorize protocol traffic.\n")
    files={"manifest.json":json.dumps(manifest,indent=2,sort_keys=True)+"\n",
           "public_report.json":json.dumps(public,indent=2,sort_keys=True)+"\n",
           "developer_assessment.json":json.dumps(developer,indent=2,sort_keys=True)+"\n",
           "DEVELOPER-REPORT.txt":"\n\n".join(reports),
           "raw-evidence.json":json.dumps(public,indent=2,sort_keys=True)+"\n",
           "README.txt":"ONI Display Discovery Engine evidence. This package does not prove protocol compatibility.\nNo intentional device-write operation was performed.\nSchema v2 adds developer assessment while v1 packages remain inspectable.\n"}
    if include_private: files["private_report.json"]=json.dumps({"schema":SCHEMA_VERSION,"targets":[_result_dict(x,public=False) for x in items]},indent=2,sort_keys=True)+"\n"
    if capture_bundle is not None:files.update(capture_bundle.package_files(public=not include_private))
    encoded={name:(data.encode() if isinstance(data,str) else data) for name,data in files.items()}
    files["checksums.sha256"]="".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name,data in sorted(encoded.items()))
    with zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED) as archive:
        for name,data in sorted(files.items()):
            info=zipfile.ZipInfo(name,(1980,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o600<<16
            archive.writestr(info,data.encode() if isinstance(data,str) else data)
    return path


def inspect_support_package(path: Path) -> dict:
    if path.stat().st_size>MAX_PACKAGE_BYTES:raise ValueError("support package exceeds size limit")
    with zipfile.ZipFile(path) as archive:
        infos=archive.infolist()
        if len(infos)>MAX_MEMBERS:raise ValueError("support package has too many members")
        for info in infos:
            pure=PurePosixPath(info.filename)
            if pure.is_absolute() or ".." in pure.parts or "\\" in info.filename:raise ValueError("unsafe ZIP member path")
            if info.file_size>MAX_MEMBER_BYTES:raise ValueError("support package member exceeds size limit")
        names={info.filename for info in infos}
        required={"manifest.json","public_report.json","README.txt","checksums.sha256"}
        if not required.issubset(names):raise ValueError("support package is incomplete")
        raw={name:archive.read(name) for name in names}
    expected={line.split("  ",1)[1]:line.split("  ",1)[0] for line in raw["checksums.sha256"].decode().splitlines() if "  " in line}
    if set(expected)!=(set(raw)-{"checksums.sha256"}):raise ValueError("checksum index does not cover every evidence file")
    for name,digest in expected.items():
        if name not in raw or hashlib.sha256(raw[name]).hexdigest()!=digest:raise ValueError(f"checksum mismatch: {name}")
    try: manifest=json.loads(raw["manifest.json"]);report=json.loads(raw["public_report.json"])
    except (UnicodeDecodeError,json.JSONDecodeError) as exc:raise ValueError("malformed support package JSON") from exc
    schema=manifest.get("schema")
    if schema not in {SCHEMA_VERSION,LEGACY_SCHEMA_VERSION} or report.get("schema")!=schema:raise ValueError("unsupported diagnostic schema")
    if schema==SCHEMA_VERSION:
        required_v2={"developer_assessment.json","DEVELOPER-REPORT.txt","raw-evidence.json"}
        if not required_v2.issubset(raw):raise ValueError("support package is incomplete")
        try: developer=json.loads(raw["developer_assessment.json"])
        except (UnicodeDecodeError,json.JSONDecodeError) as exc:raise ValueError("malformed developer assessment") from exc
        if developer.get("schema")!=SCHEMA_VERSION or developer.get("intentional_device_writes")!=0:raise ValueError("invalid developer assessment")
        if manifest.get("capture_included"):
            capture_required={"capture/capture_manifest.json","capture/capture_timeline.json","capture/CAPTURE-TIMELINE.txt","capture/analysis.json","capture/ANALYSIS.txt"}
            if not capture_required.issubset(raw):raise ValueError("capture evidence is incomplete")
            try:
                capture_manifest=json.loads(raw["capture/capture_manifest.json"]);timeline=json.loads(raw["capture/capture_timeline.json"]);analysis=json.loads(raw["capture/analysis.json"])
            except (UnicodeDecodeError,json.JSONDecodeError) as exc:raise ValueError("malformed capture evidence") from exc
            capture_name=capture_manifest.get("capture_file","")
            if capture_name not in raw or hashlib.sha256(raw[capture_name]).hexdigest()!=capture_manifest.get("capture_sha256"):raise ValueError("capture hash mismatch")
            if timeline.get("schema")!="oni-protocol-capture/1" or analysis.get("schema")!="oni-protocol-capture/1":raise ValueError("unsupported capture schema")
            for asset in capture_manifest.get("assets",()):
                name="capture/assets/"+asset.get("name","")
                if name not in raw or hashlib.sha256(raw[name]).hexdigest()!=asset.get("sha256"):raise ValueError("capture asset hash mismatch")
    if manifest.get("active_write_operations_performed") is not False:raise ValueError("package is not a Safe Scan report")
    targets=report.get("targets")
    if not isinstance(targets,list) or len(targets)!=manifest.get("target_count"):raise ValueError("target count mismatch")
    reconstructed=[]
    for target in targets:
        fp=target.get("fingerprint",{}); interfaces=[]
        for raw_interface in fp.get("interfaces",[]):
            endpoints=tuple(EndpointFingerprint(**endpoint) for endpoint in raw_interface.get("endpoints",[]))
            interfaces.append(InterfaceFingerprint(**{**raw_interface,"endpoints":endpoints}))
        try:
            rebuilt=HardwareFingerprint(**{**fp,"hardware_ids":tuple(fp.get("hardware_ids",())),
                "compatible_ids":tuple(fp.get("compatible_ids",())),"transport_types":tuple(fp.get("transport_types",())),
                "interfaces":tuple(interfaces)})
        except (TypeError,ValueError) as exc:raise ValueError("invalid fingerprint schema") from exc
        rebuilt_id=rebuilt.deterministic_id()
        if rebuilt_id!=target.get("fingerprint_id"):raise ValueError("fingerprint reconstruction mismatch")
        reconstructed.append(rebuilt_id)
    return {"manifest":manifest,"targets":targets,"interpretation":[target.get("catalog_match",{}) for target in targets],
            "developer_assessment":developer if schema==SCHEMA_VERSION else None,
            "reconstructed_fingerprint_ids":reconstructed}


def peerless_vision_fixture() -> ScanResult:
    fp=HardwareFingerprint(0x87AD,0x70DB,None,"REFERENCE:PEERLESS-VISION-360",(),(),"","","USB","WINUSB","","Thermalright","SSCRM-V1","",("winusb",),(),{
        "identity":Evidence.CATALOG_REFERENCE.value,"reference_identifier":Evidence.CATALOG_REFERENCE.value,
        "reference_resolution":Evidence.CATALOG_REFERENCE.value,"physical_resolution":Evidence.UNKNOWN.value})
    match=match_catalog(fp)
    return ScanResult(fp,match,("Reference resolution 480x480; physical resolution NOT VERIFIED.","Possible protocol ChiZhu; verification REQUIRED."))
