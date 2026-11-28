"""Offline protocol-capture assistance for community hardware evidence.

This module never opens a display or imports an ONI output/session adapter.
It detects optional capture tools, prepares deterministic assets, imports an
existing capture, and analyzes the file without replaying any packet.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from enum import Enum
import hashlib
import json
from pathlib import Path
import struct
import time

from PIL import Image, ImageDraw

from .pcapng import packets
from .usbpcap import decode

CAPTURE_SCHEMA = "oni-protocol-capture/1"


class CapabilityState(str, Enum):
    AVAILABLE="AVAILABLE";NOT_INSTALLED="NOT_INSTALLED";REQUIRES_ADMIN="REQUIRES_ADMIN";INCOMPATIBLE="INCOMPATIBLE";BUSY="BUSY";UNAVAILABLE="UNAVAILABLE"
class AssociationState(str, Enum):
    KNOWN="KNOWN";CAPTURE_ASSOCIATION_UNCERTAIN="CAPTURE_ASSOCIATION_UNCERTAIN"
class Sufficiency(str, Enum):
    CAPTURE_SUFFICIENT_FOR_IMPLEMENTATION="CAPTURE_SUFFICIENT_FOR_IMPLEMENTATION";CAPTURE_PARTIAL="CAPTURE_PARTIAL";CAPTURE_TARGET_UNCERTAIN="CAPTURE_TARGET_UNCERTAIN";CAPTURE_INVALID="CAPTURE_INVALID";CAPTURE_NOT_AVAILABLE="CAPTURE_NOT_AVAILABLE"


@dataclass(frozen=True,slots=True)
class CaptureCapability:
    backend:str;state:CapabilityState;executable:str="";reason:str="";driver_install_attempted:bool=False


class CaptureBackend:
    name="capture-backend"
    def capability(self)->CaptureCapability:raise NotImplementedError


class UsbPcapBackend(CaptureBackend):
    name="USBPcap"
    def __init__(self,roots=()):
        self.roots=tuple(Path(value) for value in roots) or (Path(r"C:\Program Files\USBPcap\USBPcapCMD.exe"),Path(r"C:\Program Files\Wireshark\dumpcap.exe"))
    def capability(self):
        executable=next((path for path in self.roots if path.is_file()),None)
        return CaptureCapability(self.name,CapabilityState.AVAILABLE,str(executable),"Existing capture infrastructure detected; no installation was attempted.") if executable else CaptureCapability(self.name,CapabilityState.NOT_INSTALLED,reason="USBPcap/Wireshark capture infrastructure was not detected. ONI will not install a driver.")


@dataclass(frozen=True,slots=True)
class TimelineEvent:
    elapsed_seconds:float;event:str;confirmed_by_user:bool;note:str=""


class ActionTimeline:
    def __init__(self,clock=time.monotonic):self._clock=clock;self._origin=clock();self._events=[]
    def record(self,event,*,confirmed=False,note=""):
        value=TimelineEvent(round(self._clock()-self._origin,3),event,bool(confirmed),note);self._events.append(value);return value
    @property
    def events(self):return tuple(self._events)
    def as_dict(self):return {"schema":CAPTURE_SCHEMA,"events":[asdict(item) for item in self.events]}
    def as_text(self):return "\n".join(f"T+{item.elapsed_seconds:07.3f} {item.event}"+(" [user confirmed]" if item.confirmed_by_user else " [not confirmed]")+(f" — {item.note}" if item.note else "") for item in self.events)+"\n"


@dataclass(frozen=True,slots=True)
class CaptureAsset:
    name:str;width:int;height:int;sha256:str;parameters:str;data:bytes


def generate_test_assets(size:tuple[int,int]|None=None)->tuple[CaptureAsset,...]:
    width,height=size or (640,480);width=max(64,min(4096,int(width)));height=max(64,min(4096,int(height)))
    assets=[]
    for name in ("A","B","C"):
        image=Image.new("RGB",(width,height),(12,18,30));draw=ImageDraw.Draw(image)
        if name=="A":draw.rectangle((0,0,width-1,height-1),fill=(0,180,255));parameters="solid cyan"
        elif name=="B":
            step=max(8,min(width,height)//12)
            for y in range(0,height,step):
                for x in range(0,width,step):draw.rectangle((x,y,min(width-1,x+step-1),min(height-1,y+step-1)),fill=(245,50,90) if (x//step+y//step)%2 else (5,10,20))
            parameters=f"checkerboard step={step}"
        else:
            draw.rectangle((0,0,width//2,height-1),fill=(20,220,90));draw.rectangle((width//2,0,width-1,height-1),fill=(150,40,230));draw.line((0,0,width-1,height-1),fill="white",width=max(2,width//160));parameters="split green/purple with white diagonal"
        from io import BytesIO
        output=BytesIO();image.save(output,"PNG",optimize=False,compress_level=9);data=output.getvalue()
        assets.append(CaptureAsset(f"ONI_CAPTURE_{name}.png",width,height,hashlib.sha256(data).hexdigest(),parameters,data))
    return tuple(assets)


def write_test_assets(directory:Path,size:tuple[int,int]|None=None)->tuple[CaptureAsset,...]:
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True);assets=generate_test_assets(size)
    manifest={"schema":CAPTURE_SCHEMA,"assets":[]}
    for item in assets:
        (directory/item.name).write_bytes(item.data)
        manifest["assets"].append({"name":item.name,"width":item.width,"height":item.height,"sha256":item.sha256,"parameters":item.parameters})
    (directory/"ONI_CAPTURE_ASSETS.json").write_text(json.dumps(manifest,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    return assets


@dataclass(frozen=True,slots=True)
class CaptureAnalysis:
    schema:str;valid:bool;file_type:str;association:AssociationState;sufficiency:Sufficiency;capture_sha256:str
    packet_count:int;duration_seconds:float;endpoints:tuple[dict,...];repeated_lengths:tuple[dict,...]
    observations:tuple[str,...];hypotheses:tuple[str,...];correlation:str;privacy_warning:str;errors:tuple[str,...]=()


def _capture_type(data:bytes)->str:
    if data.startswith(b"\x0a\x0d\x0d\x0a"):return "pcapng"
    if data[:4] in {b"\xd4\xc3\xb2\xa1",b"\xa1\xb2\xc3\xd4",b"\x4d\x3c\xb2\xa1",b"\xa1\xb2\x3c\x4d"}:return "pcap"
    return "unknown"


def analyze_capture(path:Path,*,association=AssociationState.CAPTURE_ASSOCIATION_UNCERTAIN,assets=())->CaptureAnalysis:
    path=Path(path);data=path.read_bytes() if path.is_file() else b"";digest=hashlib.sha256(data).hexdigest();kind=_capture_type(data)
    if kind=="unknown":return CaptureAnalysis(CAPTURE_SCHEMA,False,kind,association,Sufficiency.CAPTURE_INVALID,digest,0,0,(),(),(),(),"NO_CORRELATION","Capture may include unrelated USB traffic; no packet rewriting was performed.",( "Unrecognized or corrupt PCAP/PCAPNG file.",))
    if kind=="pcap":return CaptureAnalysis(CAPTURE_SCHEMA,True,kind,association,Sufficiency.CAPTURE_TARGET_UNCERTAIN,digest,0,0,(),(),("Classic PCAP container recognized.",),("USB transfer decoding requires a compatible USBPcap link type."),"NO_CORRELATION","Capture scope cannot be proven target-specific; review before public sharing.")
    try:transfers=[decode(packet) for packet in packets(path)]
    except (ValueError,struct.error) as exc:return CaptureAnalysis(CAPTURE_SCHEMA,False,kind,association,Sufficiency.CAPTURE_INVALID,digest,0,0,(),(),(),(),"NO_CORRELATION","Capture may include unrelated USB traffic.",(type(exc).__name__,))
    endpoint_counts=Counter((value.endpoint,value.direction,value.transfer_name) for value in transfers);lengths=Counter(len(value.payload) for value in transfers if value.payload)
    endpoints=tuple({"address":address,"direction":direction,"transfer_type":transfer,"count":count} for (address,direction,transfer),count in sorted(endpoint_counts.items()))
    repeated=tuple({"length":length,"count":count,"classification":"OBSERVED"} for length,count in lengths.most_common(12) if count>1)
    payload=b"".join(value.payload for value in transfers);jpeg=payload.count(b"\xff\xd8");png=payload.count(b"\x89PNG\r\n\x1a\n")
    observations=[f"Observed {len(transfers)} USB transfer records."]
    if jpeg:observations.append(f"Observed {jpeg} JPEG SOI marker candidate(s) in concatenated payload bytes.")
    if png:observations.append(f"Observed {png} PNG signature candidate(s) in payload bytes.")
    hypotheses=[]
    if repeated:hypotheses.append("HYPOTHESIS: repeated transfer sizes may indicate chunking or recurring command records.")
    if any(value.direction=="IN" and value.payload for value in transfers):hypotheses.append("HYPOTHESIS: short IN payloads may contain ACK/status responses; semantics are not proven.")
    correlation="DIRECT_JPEG_MATCH" if any(asset.data in payload for asset in assets) else ("TRANSCODED_JPEG_CANDIDATE" if jpeg else "NO_CORRELATION")
    duration=max(0,transfers[-1].timestamp-transfers[0].timestamp) if transfers else 0
    sufficient=association is AssociationState.KNOWN and bool(jpeg) and any(value.direction=="OUT" for value in transfers) and any(value.direction=="IN" and value.payload for value in transfers) and len(repeated)>=1
    status=Sufficiency.CAPTURE_SUFFICIENT_FOR_IMPLEMENTATION if sufficient else (Sufficiency.CAPTURE_TARGET_UNCERTAIN if association is not AssociationState.KNOWN else Sufficiency.CAPTURE_PARTIAL)
    return CaptureAnalysis(CAPTURE_SCHEMA,True,kind,association,status,digest,len(transfers),duration,endpoints,repeated,tuple(observations),tuple(hypotheses),correlation,"Raw capture may contain unrelated sensitive USB traffic. ONI does not rewrite packets or claim automatic sanitization.")


@dataclass(frozen=True,slots=True)
class CaptureBundle:
    capture_path:Path;analysis:CaptureAnalysis;timeline:dict;timeline_text:str;assets:tuple[CaptureAsset,...];scope:str;association_evidence:str="";managed_metadata:dict|None=None

    def package_files(self,*,public=True)->dict[str,bytes]:
        managed=dict(self.managed_metadata or {}) if self.managed_metadata is not None else None
        if public and managed is not None:managed.pop("private_address_evidence",None)
        manifest={"schema":CAPTURE_SCHEMA,"capture_file":"capture/capture"+self.capture_path.suffix.lower(),"capture_sha256":self.analysis.capture_sha256,"association":self.analysis.association.value,"association_evidence":self.association_evidence,"sufficiency":self.analysis.sufficiency.value,"scope":self.scope,"privacy_warning":self.analysis.privacy_warning,"managed_capture":managed,"assets":[{"name":item.name,"width":item.width,"height":item.height,"sha256":item.sha256,"parameters":item.parameters} for item in self.assets]}
        files={manifest["capture_file"]:self.capture_path.read_bytes(),"capture/capture_manifest.json":_json(manifest),"capture/capture_timeline.json":_json(self.timeline),"capture/CAPTURE-TIMELINE.txt":self.timeline_text.encode(),"capture/analysis.json":_json(asdict(self.analysis)),"capture/ANALYSIS.txt":_analysis_text(self.analysis).encode()}
        files.update({f"capture/assets/{item.name}":item.data for item in self.assets});return files


def import_capture(path:Path,*,association=AssociationState.CAPTURE_ASSOCIATION_UNCERTAIN,association_evidence="",timeline:ActionTimeline|None=None,size=None,scope="external capture; target scope not independently proven")->CaptureBundle:
    if association is AssociationState.KNOWN and not association_evidence:
        association=AssociationState.CAPTURE_ASSOCIATION_UNCERTAIN
    assets=generate_test_assets(size);analysis=analyze_capture(Path(path),association=association,assets=assets)
    if not analysis.valid:raise ValueError("capture is invalid or unsupported")
    timeline=timeline or ActionTimeline();return CaptureBundle(Path(path),analysis,timeline.as_dict(),timeline.as_text(),assets,scope,association_evidence)


def _json(value)->bytes:return (json.dumps(value,indent=2,sort_keys=True,default=lambda item:item.value if isinstance(item,Enum) else str(item))+"\n").encode()
def _analysis_text(value):
    return "CAPTURE ANALYSIS\n\nOBSERVED\n"+"\n".join("- "+line for line in value.observations or ("No decoded observations",))+"\n\nHYPOTHESES\n"+"\n".join("- "+line for line in value.hypotheses or ("None",))+f"\n\nSUFFICIENCY\n{value.sufficiency.value}\n\nASSOCIATION\n{value.association.value}\n\nPRIVACY\n{value.privacy_warning}\n"
