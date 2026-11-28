"""Fail-closed capability audit and explicit community-device activation."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import threading


class RuntimeEligibility(str, Enum):
    VERIFIED="VERIFIED"
    EXPERIMENTAL_OPT_IN="EXPERIMENTAL_OPT_IN"
    CATALOG_ONLY="CATALOG_ONLY"
    UNSUPPORTED="UNSUPPORTED"


@dataclass(frozen=True, slots=True)
class RuntimeCapability:
    model_key:str
    vid_pids:tuple[str,...]
    discriminator:str
    transport:str
    commands:str
    encoder:str
    session:str
    confidence:str
    missing_pieces:str
    eligibility:RuntimeEligibility
    safety_risks:str

    @property
    def runtime_eligible(self)->bool:
        return self.eligibility in {RuntimeEligibility.VERIFIED,RuntimeEligibility.EXPERIMENTAL_OPT_IN}


def _experimental_contract(model)->tuple[str,str,str,str]:
    key=model.key
    if key.startswith("beada-"):
        return ("STATUS-LINK model byte + reported resolution + protocol version", "STATUS-LINK query; PANEL-LINK start; full frame", "RGB565 BGR little-endian", "community WinUSB session")
    if key=="jl":return ("validated getDeviceInfo JSON response with bounded geometry", "device-info; JPEG start/frame/finish; bounded close", "JPEG", "community serial session")
    if key=="jonsbo-ds916":return ("exact serial identity response + 462x1920 geometry", "identity query; raw JPEG frame", "JPEG", "community serial session")
    if key in {"thermaltake-6","asrock-pg360"}:return ("unique VID/PID + 1025-byte HID reports + HTTP 200 handshake", "connection/realtime-display handshake; chunked frame; bounded stop", "JPEG", "community HID session")
    if key.startswith("lianli-"):return ("unique VID/PID + WinUSB pipe + version/stop acknowledgements", "version; stop-media; encrypted frame; bounded stop", "JPEG", "community WinUSB session")
    if key.startswith("turzx-"):return ("unique VID/PID + WinUSB pipe + version/stop acknowledgements", "version; stop-media; encrypted frame; bounded stop", "JPEG", "community WinUSB session")
    if key in {"jonsbo-ds339","vmax-46"}:return ("unambiguous HID/bulk pair + valid EDID preferred timing", "EDID query; MS9132 start/frame/stop", "BGR888", "composite HID + WinUSB session")
    if key.startswith("usbpc-"):return ("exact six-byte HELLO model response", "HELLO; window command; bounded RGB565 rows", "RGB565 RGB little-endian", "community serial session")
    return ("exact protocol-specific initialization response", "model-specific init; full frame; acknowledgement where defined", "protocol model pixel format", "reference runtime session")


def capability_matrix(models=None)->tuple[RuntimeCapability,...]:
    """Audit every catalog row against the concrete runtime implementation."""
    from .devices.community_panels import BEADA_MODEL_SIZES,MODELS as community_models
    from .devices.thermalright_reference import MODELS as thermalright_models
    if models is None:
        from .devices.catalog import catalog_models
        models=catalog_models()
    implemented={f"beada-{key}" for key in BEADA_MODEL_SIZES}
    implemented.update(key for key in community_models if key!="beada")
    implemented.update(key for key,value in thermalright_models.items()
                       if value.reference_output and value.protocol in {"trofeo","chizhu","trofeo-bulk","trofeo-bulk-ly1","ali","scsi"})
    # Family-level ladder rows: the exact handshake selects one generated model.
    implemented.update(f"thermalright-{value.family}-{value.vid_pid.replace(':','-')}-ladder"
                       for value in thermalright_models.values() if value.generic and value.status=="EXPERIMENTAL")
    result=[]
    for model in models:
        if model.status=="Verified":
            result.append(RuntimeCapability(model.key,model.identifiers,"reviewed exact physical identity and protocol response",model.connection_type,"reviewed initialization, full-frame output and ACK contract","reviewed JPEG encoder","reviewed DisplaySession","HIGH","",RuntimeEligibility.VERIFIED,"bounded reviewed transport only"));continue
        if model.status=="Experimental" and model.key in implemented:
            if model.key in thermalright_models:
                runtime=thermalright_models[model.key]
                fields=[]
                if runtime.identifier:fields.append(f"identifier={runtime.identifier}")
                if runtime.pm is not None:fields.append(f"PM=0x{runtime.pm:02x}")
                if runtime.sub is not None:fields.append(f"SUB=0x{runtime.sub:02x}")
                discriminator=f"exact {runtime.transport} initialization response"+(" ("+", ".join(fields)+")" if fields else "")
                commands=f"{runtime.protocol} initialization; full frame; bounded acknowledgement where defined"
                encoder=runtime.pixel_format;session="reference runtime session"
            else:discriminator,commands,encoder,session=_experimental_contract(model)
            shared=len(model.identifiers)!=1 or model.identifiers[0] in {"0416:5302","0416:5408","0416:5406","87ad:70db","345f:9132","1a86:5722","4e58:1001","4e58:1002"}
            risk="shared identity; exact response must select one variant before frame output" if shared else "community hardware validation is still required"
            result.append(RuntimeCapability(model.key,model.identifiers,discriminator,model.connection_type,commands,encoder,session,"MEDIUM" if shared else "HIGH","physical hardware validation",RuntimeEligibility.EXPERIMENTAL_OPT_IN,risk));continue
        eligibility=RuntimeEligibility.UNSUPPORTED if model.status=="Unsupported / Incomplete" else RuntimeEligibility.CATALOG_ONLY
        result.append(RuntimeCapability(model.key,model.identifiers,"no complete reliable runtime discriminator",model.connection_type,"none authorized","none authorized","no runtime session","LOW",model.notes,eligibility,"writes prohibited"))
    return tuple(result)


def capability_for_model(model_key:str)->RuntimeCapability|None:
    return next((item for item in capability_matrix() if item.model_key==model_key),None)


class CommunityActivationRegistry:
    """Process-local consent bound to one stable identity and capability key."""
    def __init__(self):
        self._lock=threading.RLock();self._approved={};self._active={};self._activating=set()
    def approve(self,stable_id:str,activation_key:str)->None:
        if not stable_id or not activation_key:raise ValueError("stable identity and activation key are required")
        with self._lock:self._approved[stable_id.casefold()]=activation_key.casefold()
    def approved(self,stable_id:str,activation_key:str)->bool:
        with self._lock:return self._approved.get(stable_id.casefold())==activation_key.casefold()
    def begin(self,stable_id:str,activation_key:str)->bool:
        key=stable_id.casefold()
        with self._lock:
            if self._approved.get(key)!=activation_key.casefold() or key in self._activating:return False
            self._activating.add(key);return True
    def complete(self,stable_id:str,activation_key:str,observation)->None:
        key=stable_id.casefold()
        with self._lock:self._activating.discard(key);self._active[key]=(activation_key.casefold(),observation)
    def fail(self,stable_id:str)->None:
        key=stable_id.casefold()
        with self._lock:self._activating.discard(key);self._approved.pop(key,None);self._active.pop(key,None)
    def active(self,stable_id:str,activation_key:str):
        with self._lock:
            value=self._active.get(stable_id.casefold())
            return value[1] if value and value[0]==activation_key.casefold() else None
    def reconcile_present(self,stable_ids)->None:
        present={str(value).casefold() for value in stable_ids}
        with self._lock:
            for key in tuple(set(self._approved)|set(self._active)):
                if key not in present:self._approved.pop(key,None);self._active.pop(key,None);self._activating.discard(key)


COMMUNITY_ACTIVATIONS=CommunityActivationRegistry()
