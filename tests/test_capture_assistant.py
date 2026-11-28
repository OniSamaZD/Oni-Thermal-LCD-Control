import hashlib
import json
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
import struct
import zipfile

import pytest
from PySide6.QtWidgets import QApplication,QPushButton

from thermalright_lcd.capture_assistant import ActionTimeline,AssociationState,CapabilityState,Sufficiency,UsbPcapBackend,analyze_capture,generate_test_assets,import_capture,write_test_assets
from thermalright_lcd.capture_assistant_dialog import ProtocolCaptureAssistantDialog
from thermalright_lcd.diagnostics import CatalogMatch,HardwareFingerprint,MatchState,ScanResult,export_support_package,inspect_support_package

_APP=QApplication.instance() or QApplication([])


def _block(kind,body):
    length=12+len(body);return struct.pack("<II",kind,length)+body+struct.pack("<I",length)
def _transfer(endpoint,payload,timestamp):
    raw=struct.pack("<HQIHBHHBBI",27,1,0,9,0,1,2,endpoint,3,len(payload))+payload
    padded=raw+b"\0"*((4-len(raw)%4)%4);epb=struct.pack("<IIIII",0,0,timestamp,len(raw),len(raw))+padded
    return _block(6,epb)
def pcapng(path):
    shb=_block(0x0A0D0D0A,struct.pack("<IHHq",0x1A2B3C4D,1,0,-1));idb=_block(1,struct.pack("<HHI",249,0,65535))
    data=shb+idb+_transfer(1,b"HDR\xff\xd8frame-a\xff\xd9",1_000_000)+_transfer(1,b"HDR\xff\xd8frame-b\xff\xd9",2_000_000)+_transfer(0x81,b"ACK",3_000_000)
    path.write_bytes(data);return path


def scan_result():
    fp=HardwareFingerprint(0x1234,0x5678,None,"I",(),(),"P","C","USB","WinUSB","","M","D","L",("winusb",),(),{})
    return ScanResult(fp,CatalogMatch(MatchState.AMBIGUOUS,("x",),("Experimental",),("winusb",),"REQUIRED",()))


def test_backend_detection_never_installs_driver(tmp_path):
    missing=UsbPcapBackend((tmp_path/"missing.exe",)).capability();assert missing.state is CapabilityState.NOT_INSTALLED and not missing.driver_install_attempted
    exe=tmp_path/"USBPcapCMD.exe";exe.write_bytes(b"x");found=UsbPcapBackend((exe,)).capability();assert found.state is CapabilityState.AVAILABLE and not found.driver_install_attempted


def test_assets_are_deterministic_and_described():
    left=generate_test_assets((320,240));right=generate_test_assets((320,240))
    assert [item.sha256 for item in left]==[item.sha256 for item in right]
    assert len({item.sha256 for item in left})==3 and all((item.width,item.height)==(320,240) for item in left)


def test_unknown_resolution_uses_documented_neutral_size():
    assert {(item.width,item.height) for item in generate_test_assets()}=={(640,480)}


def test_assets_can_be_saved_for_manufacturer_application(tmp_path):
    assets=write_test_assets(tmp_path,(480,480))
    assert all((tmp_path/item.name).read_bytes()==item.data for item in assets)
    manifest=json.loads((tmp_path/"ONI_CAPTURE_ASSETS.json").read_text(encoding="utf-8"))
    assert [item["sha256"] for item in manifest["assets"]]==[item.sha256 for item in assets]


def test_timeline_only_marks_explicit_confirmations():
    values=iter((10.0,11.25,13.0));timeline=ActionTimeline(lambda:next(values))
    timeline.record("instructions_shown");timeline.record("asset_A_selected",confirmed=True)
    assert timeline.events[0].confirmed_by_user is False and timeline.events[1].confirmed_by_user is True
    assert [item.elapsed_seconds for item in timeline.events]==[1.25,3.0]


def test_valid_pcap_is_imported_but_association_stays_uncertain(tmp_path):
    path=tmp_path/"external.pcap";path.write_bytes(b"\xd4\xc3\xb2\xa1"+b"\0"*40)
    bundle=import_capture(path)
    assert bundle.analysis.valid and bundle.analysis.file_type=="pcap"
    assert bundle.analysis.sufficiency is Sufficiency.CAPTURE_TARGET_UNCERTAIN


def test_corrupt_capture_is_rejected(tmp_path):
    path=tmp_path/"bad.pcapng";path.write_bytes(b"broken")
    with pytest.raises(ValueError):import_capture(path)


def test_offline_analysis_separates_observations_and_hypotheses(tmp_path):
    analysis=analyze_capture(pcapng(tmp_path/"known.pcapng"),association=AssociationState.KNOWN)
    assert analysis.valid and analysis.packet_count==3
    assert any("JPEG" in value for value in analysis.observations)
    assert all(value.startswith("HYPOTHESIS:") for value in analysis.hypotheses)
    assert analysis.sufficiency is Sufficiency.CAPTURE_SUFFICIENT_FOR_IMPLEMENTATION


def test_uncertain_target_never_upgrades_readiness(tmp_path):
    analysis=analyze_capture(pcapng(tmp_path/"unknown.pcapng"))
    assert analysis.sufficiency is Sufficiency.CAPTURE_TARGET_UNCERTAIN


def test_known_association_requires_recorded_evidence(tmp_path):
    bundle=import_capture(pcapng(tmp_path/"capture.pcapng"),association=AssociationState.KNOWN)
    assert bundle.analysis.association is AssociationState.CAPTURE_ASSOCIATION_UNCERTAIN


def test_one_zip_contains_capture_timeline_assets_analysis_and_checksums(tmp_path):
    capture=pcapng(tmp_path/"capture.pcapng");timeline=ActionTimeline();timeline.record("asset_A_selected",confirmed=True)
    bundle=import_capture(capture,association=AssociationState.KNOWN,association_evidence="target-specific backend filter",timeline=timeline)
    package=export_support_package((scan_result(),),tmp_path,capture_bundle=bundle);checked=inspect_support_package(package)
    assert checked["manifest"]["capture_included"] is True
    with zipfile.ZipFile(package) as archive:
        names=set(archive.namelist());assert "capture/capture.pcapng" in names and "capture/capture_timeline.json" in names and "capture/analysis.json" in names
        assert len([name for name in names if name.startswith("capture/assets/")])==3


def test_incomplete_declared_capture_is_rejected(tmp_path):
    bundle=import_capture(pcapng(tmp_path/"capture.pcapng"),association=AssociationState.KNOWN,association_evidence="target-specific backend filter")
    package=export_support_package((scan_result(),),tmp_path,capture_bundle=bundle)
    with zipfile.ZipFile(package) as source:files={name:source.read(name) for name in source.namelist() if name!="capture/analysis.json"}
    evidence={name:data for name,data in files.items() if name!="checksums.sha256"}
    files["checksums.sha256"]="".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name,data in sorted(evidence.items())).encode()
    broken=tmp_path/"incomplete.zip"
    with zipfile.ZipFile(broken,"w") as target:
        for name,data in files.items():target.writestr(name,data)
    with pytest.raises(ValueError,match="capture evidence is incomplete"):inspect_support_package(broken)


def test_v1_package_remains_inspectable(tmp_path):
    package=export_support_package((scan_result(),),tmp_path)
    with zipfile.ZipFile(package) as source:files={name:source.read(name) for name in source.namelist() if name in {"manifest.json","public_report.json","README.txt"}}
    for name in ("manifest.json","public_report.json"):
        value=json.loads(files[name]);value["schema"]="oni-support-package/1";files[name]=(json.dumps(value)+"\n").encode()
    files["checksums.sha256"]="".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name,data in sorted(files.items())).encode()
    legacy=tmp_path/"legacy.zip"
    with zipfile.ZipFile(legacy,"w") as target:
        for name,data in files.items():target.writestr(name,data)
    assert inspect_support_package(legacy)["developer_assessment"] is None


def test_capture_dialog_exposes_simple_import_and_return_flow():
    dialog=ProtocolCaptureAssistantDialog(target_name="Community LCD")
    labels={button.text() for button in dialog.findChildren(QPushButton)}
    assert {"Start Managed Capture","Stop Capture","Save Test Images","Import Existing Capture","Return to Support Package","A Selected","B Selected","C Selected"}.issubset(labels)
    assert "resolved and revalidated" in dialog.status.text()
    from thermalright_lcd.managed_capture import CaptureScope
    assert "Selected display only" in dialog._capture_status(CaptureScope.TARGET_SPECIFIC)
    fallback=dialog._capture_status(CaptureScope.ROOT_HUB)
    assert "USB root hub" in fallback and "other USB devices" in fallback
    assert dialog.details_toggle.isCheckable() and not dialog.scope_details.isVisible()
    assert dialog.details_toggle.accessibleName()
    assert dialog.bundle is None;dialog.close()
