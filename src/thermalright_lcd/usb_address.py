"""Read-only transient USB address resolution for one current topology snapshot."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import ctypes as c
from ctypes import wintypes as w
import hashlib
import os
import time


class UsbAddressConfidence(str,Enum):
    EXACT="EXACT";STRONG="STRONG";AMBIGUOUS="AMBIGUOUS";UNAVAILABLE="UNAVAILABLE"


@dataclass(frozen=True,slots=True)
class UsbTopologyNode:
    source:str;root_hub_path:str;port_chain:tuple[int,...];device_address:int;driver_key:str


@dataclass(frozen=True,slots=True)
class UsbAddressResolution:
    source:str;device_address:int|None;confidence:UsbAddressConfidence;provenance:tuple[str,...];resolved_at:float
    topology_token:str="";port_chain:tuple[int,...]=();reason:str="";stable_for_session:bool=False;private_evidence:dict|None=None


class _DeviceDescriptor(c.Structure):
    _pack_=1
    _fields_=[("Length",c.c_ubyte),("DescriptorType",c.c_ubyte),("Usb",c.c_ushort),("DeviceClass",c.c_ubyte),("DeviceSubClass",c.c_ubyte),
                  ("DeviceProtocol",c.c_ubyte),("MaxPacket",c.c_ubyte),("Vendor",c.c_ushort),("Product",c.c_ushort),("Device",c.c_ushort),
                  ("Manufacturer",c.c_ubyte),("ProductIndex",c.c_ubyte),("Serial",c.c_ubyte),("Configurations",c.c_ubyte)]


class _ConnectionInfo(c.Structure):
    _pack_=1
    _fields_=[("ConnectionIndex",w.ULONG),("Descriptor",_DeviceDescriptor),("Configuration",c.c_ubyte),("LowSpeed",c.c_ubyte),
                  ("IsHub",c.c_ubyte),("DeviceAddress",c.c_ushort),("OpenPipes",w.ULONG),("Status",c.c_int)]


class WindowsUsbTopologyApi:
    """Minimal Configuration Manager + USB hub IOCTL surface; it never writes."""
    _CM_DRP_DRIVER=0xA
    _IOCTL_NODE_INFORMATION=0x220408
    _IOCTL_CONNECTION_INFORMATION=0x22040C
    _IOCTL_CONNECTION_NAME=0x220414
    _IOCTL_DRIVERKEY_NAME=0x220420

    def __init__(self):
        if os.name!="nt":raise OSError("Windows USB topology is available only on Windows")
        self.cfg=c.WinDLL("cfgmgr32",use_last_error=True);self.kernel=c.WinDLL("kernel32",use_last_error=True)
        self.kernel.CreateFileW.restype=c.c_void_p

    def target_driver_keys(self,instance_id:str)->tuple[str,...]:
        current=w.DWORD()
        if not instance_id or self.cfg.CM_Locate_DevNodeW(c.byref(current),c.c_wchar_p(instance_id),0)!=0:return ()
        output=[]
        for _ in range(32):
            value=self._registry_string(current.value,self._CM_DRP_DRIVER)
            if value and value.casefold() not in {item.casefold() for item in output}:output.append(value)
            parent=w.DWORD()
            if self.cfg.CM_Get_Parent(c.byref(parent),current.value,0)!=0:break
            current=parent
        return tuple(output)

    def enumerate_source(self,source,hub_path:str)->tuple[UsbTopologyNode,...]:
        return tuple(self._enumerate_hub(source,hub_path,(),set()))

    def _registry_string(self,devinst:int,prop:int)->str:
        size=w.ULONG();kind=w.ULONG()
        result=self.cfg.CM_Get_DevNode_Registry_PropertyW(devinst,prop,c.byref(kind),None,c.byref(size),0)
        if result!=26 or not size.value:return "" # CR_BUFFER_SMALL
        buffer=c.create_unicode_buffer((size.value//2)+1)
        if self.cfg.CM_Get_DevNode_Registry_PropertyW(devinst,prop,c.byref(kind),buffer,c.byref(size),0)!=0:return ""
        return buffer.value

    def _open_hub(self,path:str):
        value=str(path)
        if value.startswith("\\??\\"):value="\\\\.\\"+value[4:]
        elif not value.startswith("\\"):value="\\\\.\\"+value
        # Metadata-only handle: no GENERIC_READ/WRITE access is requested.
        return self.kernel.CreateFileW(value,0,0x3,None,3,0,None)

    def _ioctl(self,handle,code,input_buffer,output_buffer,size):
        returned=w.DWORD()
        return bool(self.kernel.DeviceIoControl(handle,code,c.byref(input_buffer),size,c.byref(output_buffer),size,c.byref(returned),None))

    def _hub_port_count(self,handle)->int:
        # USB_NODE_INFORMATION is 76 bytes; byte 6 in its hub descriptor is bNumberOfPorts.
        data=(c.c_ubyte*76)();data[0]=0;returned=w.DWORD()
        if not self.kernel.DeviceIoControl(handle,self._IOCTL_NODE_INFORMATION,data,76,data,76,c.byref(returned),None):return 0
        return int(data[6])

    def _variable_name(self,handle,code:int,port:int)->str:
        # These hub IOCTLs do not reliably return ActualLength for an
        # intentionally undersized header (ERROR_INSUFFICIENT_BUFFER).  Use a
        # bounded output buffer, then validate the driver-reported length.
        capacity=65536;raw=(c.c_ubyte*capacity)();c.cast(raw,c.POINTER(w.ULONG))[0]=port;returned=w.DWORD()
        if not self.kernel.DeviceIoControl(handle,code,raw,capacity,raw,capacity,c.byref(returned),None):return ""
        length=int(c.cast(raw,c.POINTER(w.ULONG))[1])
        if length<=8 or length>capacity or returned.value<length:return ""
        return c.wstring_at(c.addressof(raw)+8)

    def _enumerate_hub(self,source,hub_path,chain,visited):
        key=str(hub_path).casefold()
        if not key or key in visited:return
        visited.add(key);handle=self._open_hub(hub_path);invalid=c.c_void_p(-1).value
        if handle==invalid:return
        try:
            for port in range(1,self._hub_port_count(handle)+1):
                info=_ConnectionInfo();info.ConnectionIndex=port;returned=w.DWORD()
                if not self.kernel.DeviceIoControl(handle,self._IOCTL_CONNECTION_INFORMATION,c.byref(info),c.sizeof(info),c.byref(info),c.sizeof(info),c.byref(returned),None):continue
                if int(info.Status)==0:continue # NoDeviceConnected
                driver=self._variable_name(handle,self._IOCTL_DRIVERKEY_NAME,port);current=chain+(port,)
                if driver and 1<=int(info.DeviceAddress)<=127:yield UsbTopologyNode(source,hub_path,current,int(info.DeviceAddress),driver)
                if info.IsHub:
                    child=self._variable_name(handle,self._IOCTL_CONNECTION_NAME,port)
                    if child:yield from self._enumerate_hub(source,child,current,visited)
        finally:self.kernel.CloseHandle(handle)


class UsbTransientAddressResolver:
    def __init__(self,api_factory=WindowsUsbTopologyApi,clock=time.time):self.api_factory=api_factory;self.clock=clock

    def resolve(self,target,source)->UsbAddressResolution:
        now=self.clock();provenance=("selected device instance","Configuration Manager parent chain","USBPcap root-hub symlink","hub port connection","transient address observation")
        if source is None or not source.root_hub_instance_id or not source.topology_ids:
            return UsbAddressResolution(source.controller if source else "",None,UsbAddressConfidence.UNAVAILABLE,provenance,now,reason="USBPcap root-hub evidence is unavailable")
        try:
            api=self.api_factory();keys=tuple(value.casefold() for value in api.target_driver_keys(getattr(target,"instance_id","")) if value)
            nodes=api.enumerate_source(source.controller,source.topology_ids[0])
        except (OSError,ValueError):
            return UsbAddressResolution(source.controller,None,UsbAddressConfidence.UNAVAILABLE,provenance,now,reason="read-only Windows USB topology enumeration failed")
        # target_driver_keys is ordered selected devnode -> root.  Prefer the
        # closest matching devnode: ancestor hub keys legitimately occur as
        # separate topology nodes and must not make a child device ambiguous.
        ranks={value:index for index,value in enumerate(keys)}
        ranked=[(ranks[node.driver_key.casefold()],node) for node in nodes if node.driver_key.casefold() in ranks]
        nearest=min((rank for rank,_node in ranked),default=None)
        matches=[node for rank,node in ranked if rank==nearest]
        unique={(node.device_address,node.port_chain,node.root_hub_path.casefold()) for node in matches}
        if not matches:return UsbAddressResolution(source.controller,None,UsbAddressConfidence.UNAVAILABLE,provenance,now,reason="selected device was not found in the mapped USBPcap topology")
        if len(unique)!=1:return UsbAddressResolution(source.controller,None,UsbAddressConfidence.AMBIGUOUS,provenance,now,reason="multiple transient address candidates matched the selected topology")
        node=matches[0];token=hashlib.sha256(f"{source.controller.casefold()}|{node.root_hub_path.casefold()}|{node.port_chain}|{node.driver_key.casefold()}|{node.device_address}".encode()).hexdigest()
        private={"root_hub_path":node.root_hub_path,"driver_key":node.driver_key,"port_chain":list(node.port_chain)}
        return UsbAddressResolution(source.controller,node.device_address,UsbAddressConfidence.EXACT,provenance,now,token,node.port_chain,"",True,private)
