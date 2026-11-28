import json
from pathlib import Path

import pytest

from thermalright_lcd.managed_capture import (CaptureScope,CaptureSource,ManagedCaptureController,ManagedCaptureError,
    ManagedCaptureLimits,ManagedCaptureState,MappingState,UsbPcapCapabilities,_hub_path_to_instance_id,map_capture_source,stale_capture_sessions)
from thermalright_lcd.usb_address import UsbAddressConfidence,UsbAddressResolution


class Target:
    instance_id="USB\\VID_1234&PID_5678\\ONE"
    parent_instance_id="USB\\ROOT_HUB30\\ROOT"
    container_id="{TARGET}"
    child_instance_ids=()
    def deterministic_id(self):return "fingerprint-id"


def capability(_path):return UsbPcapCapabilities("USBPcapCMD.exe","1.5.4.0",True,True,True,True,True)


class FakeManagedProcess:
    def __init__(self):self.returncode=None;self.pid=4242
    def poll(self):return self.returncode


class Recorder:
    instances=[]
    def __init__(self,_exe):
        self.process=FakeManagedProcess();self.started=None;self.stop_count=0;Recorder.instances.append(self)
    def start(self,controller,output,**kwargs):
        self.started=(controller,output,kwargs);output.write_bytes(b"\xd4\xc3\xb2\xa1"+b"\0"*40)
    def stop(self):self.stop_count+=1;self.process.returncode=0


def source(address=True):
    return CaptureSource("USBPcap2","USB\\ROOT_HUB30\\ROOT",("USB\\VID_1234&PID_5678\\ONE",))


class Resolver:
    def __init__(self,exact=True,address=9,token="topology"):self.exact=exact;self.address=address;self.token=token
    def resolve(self,_target,source):
        return UsbAddressResolution(source.controller,self.address if self.exact else None,UsbAddressConfidence.EXACT if self.exact else UsbAddressConfidence.UNAVAILABLE,
            ("selected device instance","hub port connection"),10.,self.token,(3,),"" if self.exact else "address unavailable",self.exact,{"driver_key":"private"} if self.exact else None)


class SequenceResolver:
    def __init__(self,*values):self.values=iter(values)
    def resolve(self,_target,_source):return next(self.values)


def controller(tmp_path,sources,address_resolver=None,**kwargs):
    tmp_path.mkdir(parents=True,exist_ok=True)
    exe=tmp_path/"USBPcapCMD.exe";exe.write_bytes(b"exe")
    return ManagedCaptureController(executable=exe,source_provider=lambda:tuple(sources),recorder_factory=Recorder,
        capability_provider=capability,target_context=lambda _target:(True,()),address_resolver=address_resolver or Resolver(),is_admin=lambda:True,temp_root=tmp_path/"managed",**kwargs)


def test_mapping_uses_topology_and_address_not_friendly_name_or_vid_pid():
    exact=map_capture_source(Target(),(source(),))
    assert exact.state is MappingState.CONTROLLER_ONLY and exact.scope is CaptureScope.ROOT_HUB
    controller_only=map_capture_source(Target(),(source(False),))
    assert controller_only.state is MappingState.CONTROLLER_ONLY and controller_only.scope is CaptureScope.ROOT_HUB
    unrelated=CaptureSource("USBPcap1","OTHER",("USB\\VID_1234&PID_5678\\TWO",))
    assert map_capture_source(Target(),(unrelated,)).state is MappingState.UNAVAILABLE
    via_ancestor=map_capture_source(Target(),(CaptureSource("USBPcap4","USB\\ROOT_HUB30\\ANCESTOR"),),("USB\\ROOT_HUB30\\ANCESTOR",))
    assert via_ancestor.state is MappingState.CONTROLLER_ONLY


def test_usbpcap_hub_path_normalizes_to_observed_windows_instance_id():
    assert _hub_path_to_instance_id(r"\??\USB#ROOT_HUB30#4&ABC&0&0#{f18a0e88-c30c-11d0-8815-00a0c906bed8}")==r"USB\ROOT_HUB30\4&ABC&0&0"
    assert _hub_path_to_instance_id("friendly USB hub") == ""


def test_duplicate_topology_is_ambiguous_and_never_starts(tmp_path):
    c=controller(tmp_path,(source(),CaptureSource("USBPcap3",topology_ids=(Target.instance_id,))))
    with pytest.raises(ManagedCaptureError,match="identified safely"):c.prepare(Target())
    assert not Recorder.instances or Recorder.instances[-1].started is None
    assert c.state is ManagedCaptureState.IDLE


def test_controller_scope_requires_privacy_acknowledgement(tmp_path):
    c=controller(tmp_path,(source(False),),Resolver(False))
    with pytest.raises(ManagedCaptureError,match="privacy acknowledgement"):c.prepare(Target())
    assert c.state is ManagedCaptureState.IDLE


def test_missing_admin_fails_closed_without_silent_elevation(tmp_path):
    exe=tmp_path/"USBPcapCMD.exe";exe.write_bytes(b"exe")
    c=ManagedCaptureController(executable=exe,source_provider=lambda:(source(),),recorder_factory=Recorder,capability_provider=capability,target_context=lambda _target:(True,()),address_resolver=Resolver(),is_admin=lambda:False,temp_root=tmp_path/"m")
    with pytest.raises(ManagedCaptureError,match="did not elevate silently"):c.prepare(Target())


def test_managed_exact_capture_uses_existing_analysis_and_metadata(tmp_path):
    c=controller(tmp_path,(source(),));mapping=c.prepare(Target());assert mapping.scope is CaptureScope.TARGET_SPECIFIC
    c.start();assert c.state is ManagedCaptureState.CAPTURING
    recorder=Recorder.instances[-1];assert recorder.started[2]["device_addresses"]==(9,) and recorder.started[2]["capture_all"] is False
    bundle=c.stop();assert c.state is ManagedCaptureState.COMPLETE and bundle.managed_metadata["intentional_device_writes"]==0
    assert bundle.managed_metadata["executable_name"]=="USBPcapCMD.exe" and "C:\\" not in json.dumps(bundle.managed_metadata)
    manifest=json.loads(bundle.package_files()["capture/capture_manifest.json"])
    assert manifest["managed_capture"]["mapping_confidence"]==MappingState.EXACT_TARGET_SOURCE.value
    assert manifest["managed_capture"]["transient_device_address"]==9 and manifest["managed_capture"]["address_revalidation_result"]=="EXACT_REVALIDATED"
    assert "private_address_evidence" not in manifest["managed_capture"]
    private=json.loads(bundle.package_files(public=False)["capture/capture_manifest.json"])
    assert private["managed_capture"]["private_address_evidence"]["driver_key"]=="private"
    assert [event["event"] for event in bundle.timeline["events"] if not event["confirmed_by_user"]][:3]==["capture_prepared","capture_started","capture_process_exited"]


def test_broad_capture_is_honest_and_association_remains_uncertain(tmp_path):
    c=controller(tmp_path,(source(False),),Resolver(False));c.prepare(Target(),privacy_acknowledged=True);c.start();bundle=c.stop()
    assert Recorder.instances[-1].started[2]["capture_all"] is True
    assert bundle.managed_metadata["privacy_warning_shown"] is True and bundle.managed_metadata["privacy_acknowledged"] is True
    assert bundle.analysis.association.value=="CAPTURE_ASSOCIATION_UNCERTAIN"


def test_stale_or_changed_address_is_never_reused(tmp_path):
    exact=Resolver().resolve(Target(),source());changed=Resolver(address=12,token="changed").resolve(Target(),source())
    c=controller(tmp_path,(source(),),SequenceResolver(exact,changed));c.prepare(Target())
    with pytest.raises(ManagedCaptureError,match="revalidation failed"):c.start()
    assert c.state is ManagedCaptureState.IDLE


def test_failed_revalidation_can_only_widen_with_prior_privacy_ack(tmp_path):
    exact=Resolver().resolve(Target(),source());missing=Resolver(False).resolve(Target(),source())
    c=controller(tmp_path,(source(),),SequenceResolver(exact,missing));c.prepare(Target(),privacy_acknowledged=True);c.start()
    assert Recorder.instances[-1].started[2]["capture_all"] is True and Recorder.instances[-1].started[2]["device_addresses"]==()
    bundle=c.stop();assert bundle.managed_metadata["fallback_reason"] and bundle.managed_metadata["transient_device_address"] is None


def test_cancel_stops_only_owned_process_and_returns_idle(tmp_path):
    c=controller(tmp_path,(source(),));c.prepare(Target());c.start();owned=Recorder.instances[-1];c.cancel()
    assert owned.stop_count==1 and c.state is ManagedCaptureState.IDLE


def test_zero_byte_capture_is_rejected_and_cleaned(tmp_path):
    class EmptyRecorder(Recorder):
        def start(self,controller,output,**kwargs):self.started=(controller,output,kwargs);output.write_bytes(b"")
    exe=tmp_path/"USBPcapCMD.exe";exe.write_bytes(b"exe")
    c=ManagedCaptureController(executable=exe,source_provider=lambda:(source(),),recorder_factory=EmptyRecorder,capability_provider=capability,target_context=lambda _target:(True,()),address_resolver=Resolver(),is_admin=lambda:True,temp_root=tmp_path/"m")
    c.prepare(Target());c.start()
    with pytest.raises(ManagedCaptureError,match="missing or empty"):c.stop()
    assert c.state is ManagedCaptureState.IDLE


def test_duration_and_file_limits_are_bounded(tmp_path):
    now=[0.];c=controller(tmp_path,(source(),),monotonic=lambda:now[0],limits=ManagedCaptureLimits(1,2,1024))
    c.prepare(Target());c.start();now[0]=5.;result=c.enforce_limits()
    assert result is not None and result.managed_metadata["stop_reason"]=="hard_duration_limit"


def test_stale_session_is_reported_never_acted_on(tmp_path):
    path=tmp_path/"old";path.mkdir();(path/"session.json").write_text(json.dumps({"status":"active","pid":42,"executable_name":"USBPcapCMD.exe"}))
    assert stale_capture_sessions(tmp_path)[0]["pid"]==42


def test_target_must_still_exist(tmp_path):
    exe=tmp_path/"USBPcapCMD.exe";exe.write_bytes(b"exe")
    c=ManagedCaptureController(executable=exe,source_provider=lambda:(source(),),recorder_factory=Recorder,capability_provider=capability,target_context=lambda _target:(False,()),is_admin=lambda:True,temp_root=tmp_path/"m")
    with pytest.raises(ManagedCaptureError,match="no longer present"):c.prepare(Target())


def test_second_owned_session_is_rejected_and_unexpected_exit_is_cleaned(tmp_path):
    first=controller(tmp_path/"a",(source(),));second=controller(tmp_path/"b",(source(),))
    first.prepare(Target());first.start()
    with pytest.raises(ManagedCaptureError,match="another ONI-managed"):second.prepare(Target())
    first.recorder.process.returncode=9
    with pytest.raises(ManagedCaptureError,match="unexpectedly"):first.enforce_limits()
    assert first.state is ManagedCaptureState.IDLE


def test_capability_contract_rejects_unsupported_command_surface(tmp_path):
    exe=tmp_path/"USBPcapCMD.exe";exe.write_bytes(b"exe")
    unsupported=lambda _path:UsbPcapCapabilities(str(exe),"old",True,True,False,False,False)
    c=ManagedCaptureController(executable=exe,source_provider=lambda:(source(),),recorder_factory=Recorder,capability_provider=unsupported,target_context=lambda _target:(True,()),is_admin=lambda:True,temp_root=tmp_path/"m")
    with pytest.raises(ManagedCaptureError,match="incompatible"):c.prepare(Target())
