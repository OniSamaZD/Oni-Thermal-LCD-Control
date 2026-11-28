from collections import Counter

from thermalright_lcd.community_activation import (CommunityActivationRegistry,
    RuntimeEligibility,capability_matrix)
from thermalright_lcd.community_runtime import discover_community_displays
from thermalright_lcd.device_discovery import DisplayLifecycle,resolve_reference_candidates
from thermalright_lcd.devices.catalog import catalog_models
from thermalright_lcd.devices.thermalright_reference import ConnectedPanelCandidate,MODELS
from thermalright_lcd.reference_runtime import remove_reference_binding
from thermalright_lcd.windows_serial import SerialCandidate


class Serial:
    replies=[];instances=[]
    def __init__(self,*_args,**_kwargs):self.reply=self.replies.pop(0);self.writes=[];self.closed=False;self.dtr=self.rts=False;self.instances.append(self)
    def write(self,data):self.writes.append(bytes(data));return len(data)
    def read(self,size):value=self.reply[:size];self.reply=self.reply[size:];return value
    @property
    def in_waiting(self):return len(self.reply)
    def close(self):self.closed=True


def discover(registry,stable="serial-1",reply=b"VMAXB160462*1920S261301227"):
    Serial.replies=[reply];Serial.instances=[]
    return discover_community_displays(serial_candidates=[SerialCandidate("COM7",stable,"33c3:f101")],hid_paths=[],winusb_candidates=[],serial_factory=Serial,activation_registry=registry)[0]


def test_all_128_catalog_rows_have_an_explicit_capability_contract():
    rows=catalog_models();matrix=capability_matrix(rows)
    assert len(rows)==len(matrix)==128 and {item.model_key for item in matrix}=={item.key for item in rows}
    assert Counter(item.eligibility for item in matrix)=={
        RuntimeEligibility.VERIFIED:2,RuntimeEligibility.EXPERIMENTAL_OPT_IN:116,RuntimeEligibility.UNSUPPORTED:10}
    assert all(item.discriminator and item.transport and item.commands and item.encoder and item.session and item.confidence and item.safety_risks for item in matrix)


def test_catalog_only_and_unsupported_rows_never_become_runtime_eligible():
    matrix=capability_matrix()
    assert all(item.runtime_eligible==(item.eligibility in {RuntimeEligibility.VERIFIED,RuntimeEligibility.EXPERIMENTAL_OPT_IN}) for item in matrix)
    assert all(not item.runtime_eligible and item.commands=="none authorized" for item in matrix if item.eligibility is RuntimeEligibility.UNSUPPORTED)


def test_passive_discovery_requires_confirmation_and_performs_no_write():
    found=discover(CommunityActivationRegistry())
    assert found.status=="confirmation-required" and not found.connectable
    assert found.activation_key=="community:33c3:f101:serial"
    assert Serial.instances==[]


def test_exact_opt_in_allows_probe_then_runtime_and_wrong_key_does_not():
    registry=CommunityActivationRegistry();registry.approve("serial-1","wrong")
    assert discover(registry).status=="confirmation-required" and Serial.instances==[]
    registry.approve("serial-1","community:33c3:f101:serial")
    found=discover(registry)
    assert found.connectable and found.catalog_key=="jonsbo-ds916"
    assert Serial.instances[0].writes==[b"\xf0\xa5\x5a\x0f"]


def test_failed_identity_is_fail_closed_and_consumes_consent():
    registry=CommunityActivationRegistry();registry.approve("serial-1","community:33c3:f101:serial")
    found=discover(registry,reply=b"not a display")
    assert found.status=="blocked" and not found.connectable
    assert not registry.approved("serial-1","community:33c3:f101:serial")


def test_disconnect_revokes_consent_and_cached_runtime():
    registry=CommunityActivationRegistry();registry.approve("serial-1","community:33c3:f101:serial")
    assert discover(registry).connectable
    registry.reconcile_present(())
    assert discover(registry).status=="confirmation-required" and Serial.instances==[]


def test_lifecycle_never_creates_session_for_confirmation_or_duplicate_identity():
    created=[];destroyed=[];lifecycle=DisplayLifecycle(lambda item:created.append(item.stable_id) or item,lambda item:destroyed.append(item.stable_id))
    pending=discover(CommunityActivationRegistry())
    lifecycle.reconcile((pending,pending));assert created==[]
    registry=CommunityActivationRegistry();registry.approve("serial-1","community:33c3:f101:serial");active=discover(registry)
    lifecycle.reconcile((active,active));lifecycle.reconcile((active,));assert created==["serial-1"]
    lifecycle.clear();assert destroyed==["serial-1"]


def test_reference_candidate_is_never_probed_before_exact_opt_in():
    candidate=ConnectedPanelCandidate("physical-ly1","0416:5409","WINUSB","connected")
    opens=[]
    class Connection:
        def open(self):opens.append(1);return MODELS["trofeo-vision-916-ly1"]
        def close(self):pass
    registry=CommunityActivationRegistry()
    pending=resolve_reference_candidates((candidate,),lambda _item:Connection(),registry)[0]
    assert pending.status=="confirmation-required" and opens==[]
    registry.approve(candidate.instance_id,pending.activation_key)
    active=resolve_reference_candidates((candidate,),lambda _item:Connection(),registry)[0]
    assert active.connectable and active.catalog_key=="trofeo-vision-916-ly1" and opens==[1]
    remove_reference_binding(active.device_id)
