"""Bounded USBPcap process management for passively observing vendor traffic.

This module deliberately has no dependency on display sessions or output
transports.  It never sends a command to an LCD and never installs a driver.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
import ctypes
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid
from typing import Iterable

from .capture_assistant import ActionTimeline, AssociationState, CaptureBundle, import_capture
from .capture_recorder import RecorderError, UsbPcapRecorder
from .usb_address import UsbAddressConfidence,UsbAddressResolution,UsbTransientAddressResolver


class MappingState(str,Enum):
    EXACT_TARGET_SOURCE="EXACT_TARGET_SOURCE";CONTROLLER_ONLY="CONTROLLER_ONLY";AMBIGUOUS="AMBIGUOUS";UNAVAILABLE="UNAVAILABLE"
class CaptureScope(str,Enum):
    TARGET_SPECIFIC="TARGET_SPECIFIC";ROOT_HUB="ROOT_HUB";CONTROLLER="CONTROLLER";BROAD="BROAD";UNKNOWN="UNKNOWN"
class ManagedCaptureState(str,Enum):
    IDLE="IDLE";PREPARING="PREPARING";READY="READY";STARTING="STARTING";CAPTURING="CAPTURING";STOPPING="STOPPING";ANALYZING="ANALYZING";COMPLETE="COMPLETE";FAILED="FAILED";CANCELLING="CANCELLING";CLEANUP="CLEANUP"


@dataclass(frozen=True,slots=True)
class UsbPcapCapabilities:
    executable:str;version:str;device_option:bool;output_option:bool;address_filter:bool;capture_all:bool;inject_descriptors:bool
    @property
    def supported(self):return self.device_option and self.output_option and self.inject_descriptors and (self.address_filter or self.capture_all)

    @classmethod
    def parse(cls,executable:Path,help_text:str,version=""):
        text=help_text.casefold()
        return cls(str(executable),version,"--device" in text or "-d <device>" in text,"--output" in text or "-o <file>" in text,
                   "--devices" in text,"--capture-from-all-devices" in text or "-a," in text,"--inject-descriptors" in text)


def inspect_usbpcap(executable:Path,runner=subprocess.run)->UsbPcapCapabilities:
    executable=Path(executable)
    if not executable.is_file():return UsbPcapCapabilities(str(executable),"",False,False,False,False,False)
    result=runner([str(executable),"--help"],capture_output=True,text=True,timeout=5)
    return UsbPcapCapabilities.parse(executable,(result.stdout or "")+(result.stderr or ""),_file_version(executable))


def _file_version(path:Path)->str:
    # Version lookup is optional; command capability, not version guessing, gates use.
    try:
        class FixedInfo(ctypes.Structure):
            _fields_=[("signature",ctypes.c_uint32),("struct_version",ctypes.c_uint32),("file_ms",ctypes.c_uint32),("file_ls",ctypes.c_uint32),
                ("product_ms",ctypes.c_uint32),("product_ls",ctypes.c_uint32),("mask",ctypes.c_uint32),("flags",ctypes.c_uint32),("os",ctypes.c_uint32),
                ("type",ctypes.c_uint32),("subtype",ctypes.c_uint32),("date_ms",ctypes.c_uint32),("date_ls",ctypes.c_uint32)]
        version=ctypes.windll.version;dummy=ctypes.c_ulong();size=version.GetFileVersionInfoSizeW(str(path),ctypes.byref(dummy))
        if not size:return ""
        data=ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(str(path),0,size,data):return ""
        pointer=ctypes.c_void_p();length=ctypes.c_uint()
        if not version.VerQueryValueW(data,"\\",ctypes.byref(pointer),ctypes.byref(length)):return ""
        info=ctypes.cast(pointer,ctypes.POINTER(FixedInfo)).contents
        return ".".join(map(str,(info.file_ms>>16,info.file_ms&65535,info.file_ls>>16,info.file_ls&65535)))
    except Exception:return ""


@dataclass(frozen=True,slots=True)
class CaptureSource:
    controller:str
    root_hub_instance_id:str=""
    topology_ids:tuple[str,...]=()
    device_addresses:tuple[tuple[str,int],...]=()


@dataclass(frozen=True,slots=True)
class CaptureTargetMapping:
    state:MappingState;scope:CaptureScope;source:CaptureSource|None=None;device_address:int|None=None;reason:str=""


def enumerate_usbpcap_sources(query=None)->tuple[CaptureSource,...]:
    """Enumerate only control-device names; no topology is inferred or guessed."""
    if os.name!="nt":return ()
    query=query or ctypes.windll.kernel32.QueryDosDeviceW
    values=[]
    for number in range(1,65):
        buffer=ctypes.create_unicode_buffer(4096)
        if query(f"USBPcap{number}",buffer,len(buffer)):
            controller=f"USBPcap{number}";hub_path=_usbpcap_hub_symlink(controller);hub_id=_hub_path_to_instance_id(hub_path)
            values.append(CaptureSource(controller,hub_id,(hub_path,) if hub_path else ()))
    return tuple(values)


def _usbpcap_hub_symlink(controller:str)->str:
    """Use USBPcap's documented read-only hub-symlink IOCTL; never starts filtering."""
    if os.name!="nt" or not re.fullmatch(r"USBPcap[1-9][0-9]*",controller):return ""
    kernel=ctypes.windll.kernel32;invalid=ctypes.c_void_p(-1).value
    kernel.CreateFileW.restype=ctypes.c_void_p
    handle=kernel.CreateFileW(rf"\\.\{controller}",0,0,None,3,0,None)
    if handle==invalid:return ""
    try:
        output=ctypes.create_unicode_buffer(1024);returned=ctypes.c_ulong()
        ok=kernel.DeviceIoControl(handle,0x22200C,None,0,output,1024,ctypes.byref(returned),None)
        return output.value if ok and returned.value else ""
    finally:kernel.CloseHandle(handle)


def _hub_path_to_instance_id(path:str)->str:
    value=str(path or "").strip().replace("/","\\")
    if value.startswith("\\??\\"):value=value[4:]
    elif value.startswith("\\\\?\\"):value=value[4:]
    parts=value.split("#")
    return "\\".join(parts[:3]) if len(parts)>=3 and parts[0].casefold()=="usb" else ""


def map_capture_source(target,sources:Iterable[CaptureSource],additional_identities=())->CaptureTargetMapping:
    """Map using exact instance/container/parent topology, never name or VID/PID."""
    identities={str(value).casefold() for value in (getattr(target,"instance_id",""),getattr(target,"parent_instance_id",""),getattr(target,"container_id","")) if value}
    identities.update(str(value).casefold() for value in getattr(target,"child_instance_ids",()) if value)
    identities.update(str(value).casefold() for value in additional_identities if value)
    matches=[]
    for source in sources:
        evidence={value.casefold() for value in (source.root_hub_instance_id,*source.topology_ids) if value}
        if identities & evidence:matches.append(source)
    if not matches:return CaptureTargetMapping(MappingState.UNAVAILABLE,CaptureScope.UNKNOWN,reason="No USBPcap source has matching observed topology evidence.")
    if len(matches)!=1:return CaptureTargetMapping(MappingState.AMBIGUOUS,CaptureScope.UNKNOWN,reason="Multiple USBPcap sources match the selected physical topology.")
    source=matches[0];address_matches=[address for identity,address in source.device_addresses if identity.casefold() in identities]
    if len(set(address_matches))==1:
        return CaptureTargetMapping(MappingState.EXACT_TARGET_SOURCE,CaptureScope.TARGET_SPECIFIC,source,address_matches[0],"Exact topology and transient USB address matched.")
    if len(set(address_matches))>1:return CaptureTargetMapping(MappingState.AMBIGUOUS,CaptureScope.UNKNOWN,reason="Target maps to multiple transient USB addresses.")
    return CaptureTargetMapping(MappingState.CONTROLLER_ONLY,CaptureScope.ROOT_HUB,source,None,"Root-hub topology matched; capture includes the whole source.")


@dataclass(frozen=True,slots=True)
class ManagedCaptureLimits:
    recommended_seconds:int=60;hard_seconds:int=180;maximum_bytes:int=256*1024*1024


@dataclass(frozen=True,slots=True)
class ManagedCaptureMetadata:
    backend:str;backend_version:str;executable_name:str;source:str;scope:str;mapping_confidence:str;target_fingerprint_id:str
    start_time:float;stop_time:float;stop_reason:str;process_exit_code:int|None;capture_sha256:str;association_state:str;sufficiency_state:str
    privacy_warning_shown:bool;privacy_acknowledged:bool;intentional_device_writes:int=0
    transient_device_address:int|None=None;address_confidence:str="UNAVAILABLE";address_provenance:tuple[str,...]=();address_resolution_timestamp:float=0.
    address_revalidation_result:str="NOT_ATTEMPTED";fallback_reason:str="";private_address_evidence:dict|None=None


class ManagedCaptureError(RuntimeError):pass


def _is_admin()->bool:
    if os.name!="nt":return False
    try:return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:return False


def _windows_target_context(target)->tuple[bool,tuple[str,...]]:
    """Fresh bounded Configuration Manager ancestry read; no device is opened."""
    if os.name!="nt":return False,()
    try:
        cfg=ctypes.windll.cfgmgr32;current=ctypes.c_ulong();instance=str(getattr(target,"instance_id",""))
        if not instance or cfg.CM_Locate_DevNodeW(ctypes.byref(current),ctypes.c_wchar_p(instance),0)!=0:return False,()
        values=[]
        for _ in range(32):
            parent=ctypes.c_ulong()
            if cfg.CM_Get_Parent(ctypes.byref(parent),current.value,0)!=0:break
            size=ctypes.c_ulong()
            if cfg.CM_Get_Device_ID_Size(ctypes.byref(size),parent.value,0)!=0:break
            buffer=ctypes.create_unicode_buffer(size.value+1)
            if cfg.CM_Get_Device_IDW(parent.value,buffer,size.value+1,0)!=0:break
            identity=buffer.value.casefold()
            if not identity or identity in values:break
            values.append(identity);current=parent
        return True,tuple(values)
    except Exception:return False,()


class ManagedCaptureController:
    _active_owner=None
    def __init__(self,*,executable=Path(r"C:\Program Files\USBPcap\USBPcapCMD.exe"),source_provider=enumerate_usbpcap_sources,
                 recorder_factory=UsbPcapRecorder,capability_provider=inspect_usbpcap,target_context=_windows_target_context,
                 address_resolver=None,clock=time.time,monotonic=time.monotonic,is_admin=_is_admin,temp_root=None,limits=ManagedCaptureLimits()):
        self.executable=Path(executable);self.source_provider=source_provider;self.recorder_factory=recorder_factory;self.clock=clock;self.monotonic=monotonic;self.is_admin=is_admin
        self.capability_provider=capability_provider;self.target_context=target_context
        self.address_resolver=address_resolver or UsbTransientAddressResolver(clock=clock)
        self.temp_root=Path(temp_root) if temp_root else Path(tempfile.gettempdir())/"oni-managed-captures";self.limits=limits
        self.state=ManagedCaptureState.IDLE;self.mapping=None;self.target=None;self.timeline=ActionTimeline(monotonic);self.recorder=None;self.output=None;self.bundle=None
        self.started_monotonic=None;self.started_wall=0.;self.privacy_acknowledged=False;self.transitions=[self.state.value];self.stop_reason="";self.session_file=None
        self.address_resolution=None;self.address_revalidation_result="NOT_ATTEMPTED";self.fallback_reason=""

    def _state(self,value):self.state=value;self.transitions.append(value.value)
    @property
    def active(self):return self.state in {ManagedCaptureState.STARTING,ManagedCaptureState.CAPTURING,ManagedCaptureState.STOPPING,ManagedCaptureState.ANALYZING}

    def prepare(self,target,*,privacy_acknowledged=False):
        if self.state is not ManagedCaptureState.IDLE:raise ManagedCaptureError("a managed capture session is already active")
        if ManagedCaptureController._active_owner not in (None,self):raise ManagedCaptureError("another ONI-managed capture session is active")
        ManagedCaptureController._active_owner=self
        self._state(ManagedCaptureState.PREPARING);self.target=target;self.privacy_acknowledged=bool(privacy_acknowledged)
        try:
            exists,ancestry=self.target_context(target)
            if not exists:raise ManagedCaptureError("selected physical device is no longer present")
            capabilities=self.capability_provider(self.executable)
            if not capabilities.supported:raise ManagedCaptureError("installed USBPcap command capabilities are unavailable or incompatible")
            self.mapping=map_capture_source(target,self.source_provider(),ancestry)
            if self.mapping.state in {MappingState.AMBIGUOUS,MappingState.UNAVAILABLE}:raise ManagedCaptureError("Automatic capture source could not be identified safely.")
            if self.mapping.state is MappingState.CONTROLLER_ONLY:
                self.address_resolution=self.address_resolver.resolve(target,self.mapping.source)
                if self.address_resolution.confidence is UsbAddressConfidence.EXACT and self.address_resolution.device_address is not None:
                    self.mapping=CaptureTargetMapping(MappingState.EXACT_TARGET_SOURCE,CaptureScope.TARGET_SPECIFIC,self.mapping.source,self.address_resolution.device_address,"Exact root-hub, port, driver-key and transient address evidence matched.")
                else:self.fallback_reason=self.address_resolution.reason
            if self.mapping.scope is not CaptureScope.TARGET_SPECIFIC and not self.privacy_acknowledged:raise ManagedCaptureError("broad capture requires explicit privacy acknowledgement")
            if not self.is_admin():raise ManagedCaptureError("USBPcap capture requires administrator permission; ONI did not elevate silently")
            session_id=uuid.uuid4().hex;directory=self.temp_root/session_id;directory.mkdir(parents=True,exist_ok=False)
            self.output=directory/f"oni-capture-{session_id}.pcap";self.session_file=directory/"session.json"
            self.timeline.record("capture_prepared");self._state(ManagedCaptureState.READY);return self.mapping
        except Exception:
            self._state(ManagedCaptureState.FAILED);self._cleanup();raise

    def start(self):
        if self.state is not ManagedCaptureState.READY or not self.mapping or not self.mapping.source:raise ManagedCaptureError("capture is not ready")
        self._state(ManagedCaptureState.STARTING)
        try:
            if self.mapping.scope is CaptureScope.TARGET_SPECIFIC:
                current=self.address_resolver.resolve(self.target,self.mapping.source);previous=self.address_resolution
                exact=current.confidence is UsbAddressConfidence.EXACT and previous is not None and current.device_address==previous.device_address and current.topology_token==previous.topology_token
                if not exact:
                    self.address_revalidation_result="FAILED"
                    self.fallback_reason=current.reason or "transient USB address changed before capture"
                    self.address_resolution=current
                    self.mapping=CaptureTargetMapping(MappingState.CONTROLLER_ONLY,CaptureScope.ROOT_HUB,self.mapping.source,None,self.fallback_reason)
                    if not self.privacy_acknowledged:raise ManagedCaptureError("target address revalidation failed; root-hub fallback requires privacy acknowledgement")
                else:self.address_resolution=current;self.address_revalidation_result="EXACT_REVALIDATED"
            self.recorder=self.recorder_factory(self.executable);addresses=(self.mapping.device_address,) if self.mapping.device_address else ()
            self.recorder.start(self.mapping.source.controller,self.output,startup_wait=.35,device_addresses=addresses,capture_all=not bool(addresses))
            self.started_monotonic=self.monotonic();self.started_wall=self.clock();self._write_session("active")
            self.timeline.record("capture_started");self._state(ManagedCaptureState.CAPTURING)
        except Exception:
            self._state(ManagedCaptureState.FAILED);self._cleanup();raise

    def status(self):
        now=self.monotonic();started=now if self.started_monotonic is None else self.started_monotonic
        elapsed=max(0.,now-started);size=self.output.stat().st_size if self.output and self.output.exists() else 0
        warning=elapsed>=self.limits.recommended_seconds
        hard="duration" if elapsed>=self.limits.hard_seconds else ("file_size" if size>=self.limits.maximum_bytes else "")
        return {"state":self.state.value,"elapsed_seconds":elapsed,"bytes":size,"warning":warning,"hard_limit":hard}

    def enforce_limits(self):
        if self.state is ManagedCaptureState.CAPTURING and self.recorder and self.recorder.process.poll() is not None:
            code=self.recorder.process.returncode;self._state(ManagedCaptureState.FAILED);self._cleanup()
            raise ManagedCaptureError(f"USBPcapCMD exited unexpectedly with code {code}")
        value=self.status()
        if value["hard_limit"] and self.state is ManagedCaptureState.CAPTURING:return self.stop(f"hard_{value['hard_limit']}_limit")
        return None

    def stop(self,reason="user_stopped"):
        if self.state is not ManagedCaptureState.CAPTURING:raise ManagedCaptureError("capture is not active")
        self._state(ManagedCaptureState.STOPPING);self.stop_reason=reason
        try:
            self.recorder.stop();code=self.recorder.process.returncode if self.recorder and self.recorder.process else None
            if code not in (0,None):raise ManagedCaptureError(f"USBPcapCMD exited with code {code}")
            self.timeline.record("capture_process_exited",note=f"exit={code}");self.timeline.record("capture_stopped",note=reason)
            if not self.output or not self.output.is_file() or self.output.stat().st_size<=24:raise ManagedCaptureError("managed capture is missing or empty")
            self._state(ManagedCaptureState.ANALYZING);self.timeline.record("analysis_started")
            association=AssociationState.KNOWN if self.mapping.scope is CaptureScope.TARGET_SPECIFIC else AssociationState.CAPTURE_ASSOCIATION_UNCERTAIN
            evidence="Exact topology and transient USB address filter" if association is AssociationState.KNOWN else "Root-hub capture; packet ownership remains uncertain"
            base=import_capture(self.output,association=association,association_evidence=evidence,timeline=self.timeline,scope=self.mapping.scope.value)
            self.timeline.record("analysis_completed",note=base.analysis.sufficiency.value)
            metadata=ManagedCaptureMetadata("USBPcap",_file_version(self.executable),self.executable.name,self.mapping.source.controller,self.mapping.scope.value,self.mapping.state.value,
                getattr(self.target,"deterministic_id",lambda:"")(),self.started_wall,self.clock(),reason,code,base.analysis.capture_sha256,base.analysis.association.value,base.analysis.sufficiency.value,
                self.mapping.scope is not CaptureScope.TARGET_SPECIFIC,self.privacy_acknowledged,0,
                self.address_resolution.device_address if self.mapping.scope is CaptureScope.TARGET_SPECIFIC and self.address_resolution else None,
                self.address_resolution.confidence.value if self.address_resolution else UsbAddressConfidence.UNAVAILABLE.value,
                self.address_resolution.provenance if self.address_resolution else (),self.address_resolution.resolved_at if self.address_resolution else 0.,
                self.address_revalidation_result,self.fallback_reason,self.address_resolution.private_evidence if self.address_resolution else None)
            self.bundle=CaptureBundle(base.capture_path,base.analysis,self.timeline.as_dict(),self.timeline.as_text(),base.assets,base.scope,base.association_evidence,asdict(metadata))
            self._state(ManagedCaptureState.COMPLETE);self._write_session("complete");self.recorder=None;ManagedCaptureController._active_owner=None;return self.bundle
        except Exception:
            self._state(ManagedCaptureState.FAILED);self._cleanup();raise

    def cancel(self):
        if self.active or self.state is ManagedCaptureState.READY:
            self._state(ManagedCaptureState.CANCELLING)
            self._cleanup()

    def reset(self):
        if self.active:self.cancel()
        self.recorder=None;self.mapping=None;self.target=None;self._state(ManagedCaptureState.IDLE)

    def _cleanup(self):
        if self.recorder:
            try:self.recorder.stop()
            except RecorderError:pass
        self._write_session("ended_abnormally");self._state(ManagedCaptureState.CLEANUP);self._state(ManagedCaptureState.IDLE)
        if ManagedCaptureController._active_owner is self:ManagedCaptureController._active_owner=None

    def _write_session(self,status):
        if not self.session_file:return
        pid=self.recorder.process.pid if self.recorder and self.recorder.process and hasattr(self.recorder.process,"pid") else None
        self.session_file.write_text(json.dumps({"status":status,"pid":pid,"executable_name":self.executable.name,"started":self.started_wall},indent=2),encoding="utf-8")


def stale_capture_sessions(root:Path)->tuple[dict,...]:
    """Report stale evidence only.  PID reuse makes automatic killing unsafe."""
    found=[]
    for path in Path(root).glob("*/session.json"):
        try:value=json.loads(path.read_text(encoding="utf-8"))
        except (OSError,json.JSONDecodeError):continue
        if value.get("status")=="active":found.append({**value,"metadata_path":str(path)})
    return tuple(found)
