from thermalright_lcd.diagnostics import CatalogMatch,HardwareFingerprint,InterfaceFingerprint,MatchState,ScanResult
from thermalright_lcd.display_candidates import (CandidateConfidence,DisplayCandidateClass,
    assess_display_candidate)
from thermalright_lcd.managed_capture import CaptureSource
from thermalright_lcd.usb_address import UsbAddressConfidence,UsbTopologyNode,UsbTransientAddressResolver


def result(*,vid=0x1234,pid=0x5678,description="Unknown USB device",cls="USB",service="usbccgp",transports=("hid",),interfaces=(),candidates=(),statuses=(),state=MatchState.UNKNOWN):
    fp=HardwareFingerprint(vid,pid,None,fr"USB\VID_{vid:04X}&PID_{pid:04X}\A",(),(),"USB\\ROOT","{C}",cls,service,"","Vendor",description,"",tuple(transports),tuple(interfaces),{})
    return ScanResult(fp,CatalogMatch(state,tuple(candidates),tuple(statuses),(),"REQUIRED",()))


def iface(identity,*,cls="USB",service="USBHUB3",transport="generic-usb",usage_page=None):
    return InterfaceFingerprint(instance_id=identity,class_name=cls,service=service,transport=transport,usage_page=usage_page)


def test_verified_5302_and_5408_and_catalog_community_displays_are_always_selectable():
    known_5302=result(vid=0x0416,pid=0x5302,candidates=("trofeo-vision-686",),statuses=("Verified",),state=MatchState.EXACT_IDENTITY_MATCH)
    known_5408=result(vid=0x0416,pid=0x5408,candidates=("trofeo-vision-916",),statuses=("Verified",),state=MatchState.EXACT_IDENTITY_MATCH)
    community=result(vid=0x87AD,pid=0x70DB,candidates=("peerless-vision-360",),statuses=("Experimental",),state=MatchState.POSSIBLE_FAMILY_MATCH)
    a,b,c=assess_display_candidate(known_5302),assess_display_candidate(known_5408),assess_display_candidate(community)
    assert a.classification is DisplayCandidateClass.KNOWN_ONI_DISPLAY and a.selectable
    assert b.classification is DisplayCandidateClass.KNOWN_ONI_DISPLAY and b.selectable
    assert c.classification is DisplayCandidateClass.KNOWN_COMMUNITY_DISPLAY and c.selectable


def test_ambiguous_or_unknown_plausible_display_is_not_silently_hidden():
    vendor=iface("HID-VENDOR",cls="HIDClass",service="HidUsb",transport="hid",usage_page=0xFF00)
    value=assess_display_candidate(result(interfaces=(vendor,)))
    assert value.classification is DisplayCandidateClass.PLAUSIBLE_LCD_CANDIDATE and value.selectable
    unknown=assess_display_candidate(result(transports=("generic-usb",)))
    assert unknown.classification is DisplayCandidateClass.UNCERTAIN_LCD_CANDIDATE and unknown.selectable


def test_structural_topology_support_is_suppressed_without_name_or_vid_rules():
    hubs=(iface("HUB-A"),iface("HUB-B"))
    value=assess_display_candidate(result(description="Could be anything",transports=("winusb","generic-usb"),interfaces=hubs))
    assert value.classification is DisplayCandidateClass.TOPOLOGY_SUPPORT_DEVICE
    assert not value.selectable and value.confidence is CandidateConfidence.HIGH
    assert "multiple distinct" in value.exclusion_reason


def test_friendly_name_or_vid_pid_alone_cannot_suppress():
    named=assess_display_candidate(result(description="PH-HUB",transports=("winusb",)))
    vid_only=assess_display_candidate(result(vid=0x0CF2,pid=0xB201,description="Monitor",transports=("winusb",)))
    assert named.selectable and vid_only.selectable


def test_same_vid_pid_remains_topology_sensitive():
    ordinary=result(vid=0x9999,pid=1,transports=("winusb",))
    topology=result(vid=0x9999,pid=1,transports=("winusb",),interfaces=(iface("H1"),iface("H2")))
    assert assess_display_candidate(ordinary).selectable
    assert not assess_display_candidate(topology).selectable


def test_suppressed_node_remains_usable_by_transient_address_resolver():
    selected=result(transports=("winusb",),interfaces=(iface("H1"),iface("H2")))
    assert not assess_display_candidate(selected).selectable
    class Api:
        def target_driver_keys(self,_instance):return ("driver",)
        def enumerate_source(self,_source,_hub):return (UsbTopologyNode("USBPcap2","hub",(4,2),17,"driver"),)
    source=CaptureSource("USBPcap2","USB\\ROOT",("hub",))
    resolved=UsbTransientAddressResolver(lambda:Api(),lambda:1.).resolve(selected.fingerprint,source)
    assert resolved.confidence is UsbAddressConfidence.EXACT and resolved.device_address==17


def test_standard_non_lcd_class_requires_structural_class_evidence():
    value=assess_display_candidate(result(cls="Keyboard",service="kbdhid"))
    assert value.classification is DisplayCandidateClass.KNOWN_NON_LCD_DEVICE and not value.selectable
