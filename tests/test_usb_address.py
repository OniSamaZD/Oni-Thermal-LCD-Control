from thermalright_lcd.managed_capture import CaptureSource
from thermalright_lcd.usb_address import UsbAddressConfidence,UsbTopologyNode,UsbTransientAddressResolver


class Target:
    instance_id=r"USB\VID_1234&PID_5678\A"


class Api:
    def __init__(self,keys=("driver-a",),nodes=()):self.keys=keys;self.nodes=nodes
    def target_driver_keys(self,_instance):return self.keys
    def enumerate_source(self,_source,_hub):return self.nodes


def resolver(api):return UsbTransientAddressResolver(lambda:api,lambda:123.0)
def source():return CaptureSource("USBPcap2",r"USB\ROOT_HUB30\ROOT",(r"\??\USB#ROOT_HUB30#ROOT#{GUID}",))
def node(address=7,key="driver-a",ports=(3,2)):return UsbTopologyNode("USBPcap2",source().topology_ids[0],ports,address,key)


def test_exact_driver_key_root_hub_port_and_address_resolution():
    value=resolver(Api(nodes=(node(),))).resolve(Target(),source())
    assert value.confidence is UsbAddressConfidence.EXACT and value.device_address==7
    assert value.port_chain==(3,2) and value.stable_for_session and value.topology_token


def test_unavailable_and_ambiguous_addresses_fail_closed():
    assert resolver(Api(nodes=())).resolve(Target(),source()).confidence is UsbAddressConfidence.UNAVAILABLE
    value=resolver(Api(nodes=(node(7),node(8,ports=(4,1))))).resolve(Target(),source())
    assert value.confidence is UsbAddressConfidence.AMBIGUOUS and value.device_address is None


def test_duplicate_vid_pid_or_friendly_name_never_participates_in_resolution():
    # Only the selected instance's driver-key ancestry is compared.
    first=resolver(Api(keys=("driver-a",),nodes=(node(7,"driver-a",(1,)),node(8,"driver-b",(2,))))).resolve(Target(),source())
    second=resolver(Api(keys=("driver-b",),nodes=(node(7,"driver-a",(1,)),node(8,"driver-b",(2,))))).resolve(Target(),source())
    assert (first.device_address,second.device_address)==(7,8)


def test_composite_interfaces_with_common_physical_parent_resolve_once():
    value=resolver(Api(keys=("hid-interface","physical-parent"),nodes=(node(11,"physical-parent"),))).resolve(Target(),source())
    assert value.confidence is UsbAddressConfidence.EXACT and value.device_address==11


def test_closest_driver_key_wins_over_a_matching_ancestor_hub():
    value=resolver(Api(keys=("selected-device","ancestor-hub"),nodes=(
        node(4,"ancestor-hub",(15,)),node(11,"selected-device",(15,2))))).resolve(Target(),source())
    assert value.confidence is UsbAddressConfidence.EXACT
    assert (value.device_address,value.port_chain)==(11,(15,2))


def test_wrong_root_hub_or_missing_source_evidence_is_rejected():
    missing=CaptureSource("USBPcap9")
    assert resolver(Api(nodes=(node(),))).resolve(Target(),missing).confidence is UsbAddressConfidence.UNAVAILABLE
