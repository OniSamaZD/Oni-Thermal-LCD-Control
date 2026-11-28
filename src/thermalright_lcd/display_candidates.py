"""Conservative, read-only classification for Help Add My Display.

Raw Safe Scan results remain untouched.  This layer only decides which
physical observations belong in the default user-facing candidate list.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .diagnostics import MatchState, ScanResult


class DisplayCandidateClass(str, Enum):
    KNOWN_ONI_DISPLAY="KNOWN_ONI_DISPLAY"
    KNOWN_COMMUNITY_DISPLAY="KNOWN_COMMUNITY_DISPLAY"
    PLAUSIBLE_LCD_CANDIDATE="PLAUSIBLE_LCD_CANDIDATE"
    UNCERTAIN_LCD_CANDIDATE="UNCERTAIN_LCD_CANDIDATE"
    TOPOLOGY_SUPPORT_DEVICE="TOPOLOGY_SUPPORT_DEVICE"
    KNOWN_NON_LCD_DEVICE="KNOWN_NON_LCD_DEVICE"
    INSUFFICIENT_EVIDENCE="INSUFFICIENT_EVIDENCE"


class CandidateConfidence(str, Enum):
    HIGH="HIGH";MEDIUM="MEDIUM";LOW="LOW"


@dataclass(frozen=True, slots=True)
class DisplayCandidateAssessment:
    classification:DisplayCandidateClass
    selectable:bool
    confidence:CandidateConfidence
    reasons:tuple[str,...]
    evidence:tuple[str,...]
    exclusion_reason:str=""


_NON_LCD_CLASSES={"keyboard","mouse","audioendpoint","media","camera","biometric","bluetooth","monitor"}


def _hub_nodes(result:ScanResult):
    return tuple(item for item in result.fingerprint.interfaces
                 if item.service.casefold()=="usbhub3" or item.class_code==9)


def assess_display_candidate(result:ScanResult)->DisplayCandidateAssessment:
    """Classify without VID/PID/name blacklists or active device probing."""
    fp=result.fingerprint
    evidence=(f"Windows class={fp.class_name or 'unknown'}",f"service={fp.service or 'unknown'}",
              "transports="+("/".join(fp.transport_types) or "unknown"),
              f"catalog match={result.match.state.value}")
    if result.match.candidates:
        exact_verified=(result.match.state is MatchState.EXACT_IDENTITY_MATCH
                        and "Verified" in result.match.support_statuses)
        classification=DisplayCandidateClass.KNOWN_ONI_DISPLAY if exact_verified else DisplayCandidateClass.KNOWN_COMMUNITY_DISPLAY
        return DisplayCandidateAssessment(classification,True,CandidateConfidence.HIGH,
            ("Existing ONI catalog/lifecycle display evidence takes priority over generic USB heuristics.",),evidence)

    root_class=fp.class_name.casefold();root_service=fp.service.casefold();hubs=_hub_nodes(result)
    if root_service=="usbhub3" or (root_class=="usb" and root_service in {"usbhub","usbhub3"}):
        reason="The physical observation is itself a Windows USB hub node."
        return DisplayCandidateAssessment(DisplayCandidateClass.TOPOLOGY_SUPPORT_DEVICE,False,CandidateConfidence.HIGH,
            (reason,),evidence+(f"hub nodes={len(hubs)}",),reason)
    # Multiple distinct hub devnodes in one physical group are strong
    # structural evidence of an integrated hub/control topology.  One parent
    # hub alone is not sufficient: many real auxiliary LCDs sit behind hubs.
    distinct_hubs={item.instance_id.casefold() for item in hubs if item.instance_id}
    if len(distinct_hubs)>=2:
        reason="The observation groups multiple distinct Windows USB hub nodes and primarily represents integrated topology/control infrastructure."
        return DisplayCandidateAssessment(DisplayCandidateClass.TOPOLOGY_SUPPORT_DEVICE,False,CandidateConfidence.HIGH,
            (reason,),evidence+(f"distinct hub nodes={len(distinct_hubs)}",),reason)
    if root_class in _NON_LCD_CLASSES:
        reason=f"Windows identifies the physical device as the standard non-auxiliary-display class {fp.class_name}."
        return DisplayCandidateAssessment(DisplayCandidateClass.KNOWN_NON_LCD_DEVICE,False,CandidateConfidence.HIGH,
            (reason,),evidence,reason)

    vendor_hid=any(item.transport=="hid" and item.usage_page is not None and item.usage_page>=0xFF00 for item in fp.interfaces)
    data_transport=any(value in {"winusb","serial","mass-storage/scsi"} for value in fp.transport_types)
    if vendor_hid or data_transport:
        reasons=[]
        if vendor_hid:reasons.append("A vendor-defined HID interface could belong to an auxiliary display controller.")
        if data_transport:reasons.append("A passive data transport compatible with community display controllers was observed.")
        return DisplayCandidateAssessment(DisplayCandidateClass.PLAUSIBLE_LCD_CANDIDATE,True,CandidateConfidence.MEDIUM,tuple(reasons),evidence)

    # Unknown is deliberately selectable.  False negatives would prevent a
    # community owner from collecting the evidence needed to add support.
    return DisplayCandidateAssessment(DisplayCandidateClass.UNCERTAIN_LCD_CANDIDATE,True,CandidateConfidence.LOW,
        ("Passive evidence is insufficient to prove either an LCD or a non-display role; kept visible conservatively.",),evidence)


def candidate_label(value:DisplayCandidateAssessment)->str:
    return {
        DisplayCandidateClass.KNOWN_ONI_DISPLAY:"Known ONI display",
        DisplayCandidateClass.KNOWN_COMMUNITY_DISPLAY:"Known community display family",
        DisplayCandidateClass.PLAUSIBLE_LCD_CANDIDATE:"Possible display",
        DisplayCandidateClass.UNCERTAIN_LCD_CANDIDATE:"Unclassified USB display candidate",
        DisplayCandidateClass.TOPOLOGY_SUPPORT_DEVICE:"Topology/support device — not normally a display candidate",
        DisplayCandidateClass.KNOWN_NON_LCD_DEVICE:"Non-display USB device",
        DisplayCandidateClass.INSUFFICIENT_EVIDENCE:"Insufficient passive evidence",
    }[value.classification]
