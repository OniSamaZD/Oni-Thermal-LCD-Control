import zipfile

import pytest

from thermalright_lcd.diagnostics import CatalogMatch, HardwareFingerprint, InterfaceFingerprint, EndpointFingerprint, MatchState, ScanResult, export_support_package, inspect_support_package
from thermalright_lcd.display_discovery import DisplayDiscoveryEngine, EngineState, Readiness, assess_result


def result(state=MatchState.UNKNOWN, *, transport="winusb", verification="REQUIRED", candidates=()):
    fp=HardwareFingerprint(0x1234,0x5678,0x0100,"INSTANCE",(),(),"PARENT","CONTAINER","USB","WinUSB","oem.inf","Maker","Panel","Port",(transport,),
        (InterfaceFingerprint(path="PATH",number=0,transport=transport,endpoints=(EndpointFingerprint(1,"out","bulk",512),)),),{"identity":"OBSERVED_WINDOWS"})
    match=CatalogMatch(state,tuple(candidates),("Experimental",) if candidates else (), (transport,) if candidates else (),verification,("passive fixture",))
    return ScanResult(fp,match)


class Scanner:
    def __init__(self,items):self.items=tuple(items);self.calls=0
    def scan(self):self.calls+=1;return self.items


def test_engine_is_off_until_explicit_run_and_releases_resources():
    scanner=Scanner((result(),));engine=DisplayDiscoveryEngine(scanner)
    assert engine.state is EngineState.OFF and scanner.calls==0
    snapshot=engine.run()
    assert scanner.calls==1 and snapshot.completed_cleanly and snapshot.intentional_device_writes==0
    assert engine.state is EngineState.OFF and engine.diagnostics.active_workers==engine.diagnostics.active_handles==engine.diagnostics.active_timers==0
    assert snapshot.stages==("OFF","STARTING","DISCOVERING","ANALYZING","PACKAGING","COMPLETE","OFF")


def test_scan_again_is_fresh_and_no_duplicate_start():
    scanner=Scanner((result(),));engine=DisplayDiscoveryEngine(scanner)
    engine.run();engine.run();assert scanner.calls==2
    engine._running=True
    with pytest.raises(RuntimeError):engine.run()


def test_cancelled_session_is_not_complete():
    engine=DisplayDiscoveryEngine(Scanner((result(),)));engine.cancel()
    assert engine.run() is None and engine.state is EngineState.OFF
    assert "CANCELLED" in engine.diagnostics.transitions


@pytest.mark.parametrize("state,verification,expected",[
    (MatchState.EXACT_IDENTITY_MATCH,"VERIFIED_BY_EXISTING_ONI_EVIDENCE",Readiness.IMPLEMENTATION_READY),
    (MatchState.EXACT_IDENTITY_MATCH,"REQUIRED",Readiness.IDENTITY_READY_PROTOCOL_MISSING),
    (MatchState.AMBIGUOUS,"REQUIRED",Readiness.CAPTURE_REQUIRED),
    (MatchState.UNKNOWN,"REQUIRED",Readiness.INSUFFICIENT_EVIDENCE),
])
def test_readiness_classes(state,verification,expected):
    value=assess_result(result(state,verification=verification,candidates=("candidate",) if state is not MatchState.UNKNOWN else ()))
    assert value.readiness is expected
    assert value.capture_required is (expected in {Readiness.IDENTITY_READY_PROTOCOL_MISSING,Readiness.CAPTURE_REQUIRED})


def test_capture_plan_is_precise_and_does_not_authorize_commands():
    value=assess_result(result(MatchState.AMBIGUOUS,candidates=("candidate",)))
    assert any("PCAP" in line for line in value.capture_plan)
    assert any("never authorizes" in line.lower() for line in value.safety_restrictions)


def test_resolution_is_catalog_reference_not_observed_fact():
    value=assess_result(result(MatchState.AMBIGUOUS,candidates=("trofeo-vision-686",)))
    assert value.resolution_evidence[0].confidence=="CATALOG_REFERENCE"
    assert (value.resolution_evidence[0].width,value.resolution_evidence[0].height)==(1280,480)


def test_engine_has_no_write_or_output_surface():
    engine=DisplayDiscoveryEngine(Scanner(()))
    forbidden={"write_report","write_pipe","serial_write","scsi_command","send_frame","brightness","initialize","reset"}
    assert forbidden.isdisjoint(dir(engine))


def test_v2_package_contains_developer_evidence_and_validates(tmp_path):
    snapshot=DisplayDiscoveryEngine(Scanner((result(MatchState.AMBIGUOUS,candidates=("candidate",)),))).run()
    path=export_support_package(snapshot,tmp_path);inspected=inspect_support_package(path)
    assert inspected["manifest"]["engine_session_completed_cleanly"] is True
    assert inspected["developer_assessment"]["intentional_device_writes"]==0
    with zipfile.ZipFile(path) as archive:
        assert {"developer_assessment.json","DEVELOPER-REPORT.txt","raw-evidence.json"}.issubset(archive.namelist())
        assert b"CAPTURE_REQUIRED" in archive.read("DEVELOPER-REPORT.txt")


def test_corrupt_v2_developer_evidence_is_rejected(tmp_path):
    path=export_support_package((result(),),tmp_path)
    with zipfile.ZipFile(path) as source:files={name:source.read(name) for name in source.namelist()}
    files["developer_assessment.json"]=b"{}"
    broken=tmp_path/"broken.zip"
    with zipfile.ZipFile(broken,"w") as target:
        for name,data in files.items():target.writestr(name,data)
    with pytest.raises(ValueError):inspect_support_package(broken)
