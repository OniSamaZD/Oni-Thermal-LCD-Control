"""Windows SCSI pass-through adapter for reference-defined USBLCD panels."""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as w
from .devices.thermalright_reference import build_scsi_cdb,detect_model,frame_packets
from .devices.thermalright import scsi as scsi_family
from .devices.thermalright.common import DeviceBooting
from .encoder import EncodedFrame

IOCTL_SCSI_PASS_THROUGH_DIRECT=0x4D014;GENERIC_READ=0x80000000;GENERIC_WRITE=0x40000000

def enumerate_scsi_candidates(api=None):
    """Enumerate SCSI-backed USBLCD disks without CIM or a shell process."""
    from .windows_metadata import CtypesWindowsMetadataApi
    out=[]
    for item in (api or CtypesWindowsMetadataApi()).enumerate_disk_interfaces():
        pnp=str(item.get("pnp") or "").lower();model=str(item.get("model") or "")
        vp=next((x for x in ("87cd:70db","0402:3922","0416:5406") if f"vid_{x[:4]}&pid_{x[5:]}" in pnp),None)
        if vp and "usblcd" in model.lower() and str(item.get("status") or "OK").upper()=="OK":out.append((str(item["path"]),vp))
    return tuple(out)

class CtypesScsiApi:
    def __init__(self):
        self.k=c.WinDLL("kernel32",use_last_error=True);self.k.CreateFileW.restype=w.HANDLE
    def open(self,path):
        h=self.k.CreateFileW(path,GENERIC_READ|GENERIC_WRITE,3,None,3,0,None)
        if h==c.c_void_p(-1).value:raise OSError(c.get_last_error(),"SCSI CreateFile")
        return h
    def command(self,handle,cdb,data,direction):
        buf=c.create_string_buffer(data if direction==0 else len(data));ptr=c.addressof(buf);s=c.create_string_buffer(92)
        c.memset(s,0,92);c.c_ushort.from_buffer(s,0).value=56;s[6]=len(cdb);s[7]=32;s[8]=direction
        c.c_uint.from_buffer(s,12).value=len(data);c.c_uint.from_buffer(s,16).value=10;c.c_void_p.from_buffer(s,24).value=ptr;c.c_uint.from_buffer(s,32).value=60
        if len(cdb)>16:raise ValueError("SCSI CDB longer than 16 bytes")
        c.memmove(c.addressof(s)+36,cdb,len(cdb));returned=w.DWORD()
        if not self.k.DeviceIoControl(handle,IOCTL_SCSI_PASS_THROUGH_DIRECT,s,92,s,92,c.byref(returned),None):raise OSError(c.get_last_error(),"SCSI pass-through")
        return bytes(buf)
    def close(self,handle):self.k.CloseHandle(handle)

class ScsiPanelConnection:
    def __init__(self,path,vid_pid,api=None,max_frame_writes=4096):self.path=path;self.vid_pid=vid_pid;self.api=api or CtypesScsiApi();self.handle=None;self.model=None;self.writes=0;self.limit=max_frame_writes
    def open(self):
        if self.handle:return self.model
        self.handle=self.api.open(self.path)
        try:
            poll_cmd=scsi_family.ADAPTER.poll_command()
            poll=self.api.command(self.handle,poll_cmd.cdb,poll_cmd.data,poll_cmd.direction)
            if len(poll)>=8 and poll[4:8]==b"\xa1\xa2\xa3\xa4":raise DeviceBooting("SCSI panel is still booting; retry after ~3 s")
            self.model=detect_model(self.vid_pid,"scsi",poll)
            if self.model is None:raise RuntimeError("SCSI poll did not identify one supported model")
            init=scsi_family.ADAPTER.init_command()
            self.api.command(self.handle,init.cdb,init.data,init.direction);return self.model
        except Exception:self.close();raise
    def __call__(self,frame:EncodedFrame):
        model=self.open()
        if frame.vid_pid!=model.key or frame.dimensions!=model.render_size:raise RuntimeError("SCSI frame/model mismatch")
        if self.writes+len(frame.writes)>self.limit:raise RuntimeError("SCSI write budget exceeded")
        total=0
        try:
            for packet in frame.writes:
                cdb,data=packet[:scsi_family.CDB_LENGTH],packet[scsi_family.CDB_LENGTH:];self.api.command(self.handle,cdb,data,0);self.writes+=1;total+=len(data)
        except Exception:
            # A failed pass-through (e.g. the disk vanished) must not leave a
            # stale handle; the next frame reopens, re-polls and re-inits.
            self.close();raise
        return total
    def close(self,*_):
        if self.handle:self.api.close(self.handle);self.handle=None
