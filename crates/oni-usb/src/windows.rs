//! Windows WinUSB / HID links and read-only PnP discovery (no handle is opened during discovery
//! except a zero-access HID capability query).
#![allow(unsafe_code)]

use std::ffi::c_void;
use std::ptr::{null, null_mut};

use oni_protocol::{DeviceSpec, Transport};
use windows_sys::Win32::Devices::DeviceAndDriverInstallation::*;
use windows_sys::Win32::Devices::HumanInterfaceDevice::*;
use windows_sys::Win32::Devices::Properties::*;
use windows_sys::Win32::Devices::Usb::*;
use windows_sys::Win32::Foundation::*;
use windows_sys::Win32::Storage::FileSystem::*;
use windows_sys::Win32::System::Diagnostics::ToolHelp::*;
use windows_sys::Win32::System::IO::*;
use windows_sys::Win32::System::Threading::*;
use windows_sys::core::GUID;

use crate::{Link, LinkFactory, Timeouts, UsbError};

const HID_GUID: &str = "{4d1e55b2-f16f-11cf-88cb-001111000030}";
const ERROR_SEM_TIMEOUT_: u32 = 121;
const ERROR_GEN_FAILURE_: u32 = 31;
const ERROR_DEVICE_NOT_CONNECTED_: u32 = 1167;
const ERROR_OPERATION_ABORTED_: u32 = 995;
const ERROR_IO_PENDING_: u32 = 997;
const GENERIC_READ_WRITE: u32 = 0xC000_0000;

fn wide(s: &str) -> Vec<u16> { s.encode_utf16().chain(std::iter::once(0)).collect() }

fn parse_guid(text: &str) -> Option<GUID> {
    let t = text.trim_matches(|c| c == '{' || c == '}');
    let p: Vec<&str> = t.split('-').collect();
    if p.len() != 5 || p[3].len() != 4 || p[4].len() != 12 {
        return None;
    }
    let mut data4 = [0u8; 8];
    let tail = format!("{}{}", p[3], p[4]);
    for (i, b) in data4.iter_mut().enumerate() {
        *b = u8::from_str_radix(&tail[i * 2..i * 2 + 2], 16).ok()?;
    }
    Some(GUID { data1: u32::from_str_radix(p[0], 16).ok()?, data2: u16::from_str_radix(p[1], 16).ok()?, data3: u16::from_str_radix(p[2], 16).ok()?, data4 })
}

fn format_guid(g: &GUID) -> String {
    format!("{{{:08X}-{:04X}-{:04X}-{:02X}{:02X}-{}}}", g.data1, g.data2, g.data3, g.data4[0], g.data4[1], g.data4[2..].iter().map(|b| format!("{b:02X}")).collect::<String>())
}

fn last_error() -> u32 { unsafe { GetLastError() } }

fn classify(code: u32, op: &str) -> UsbError {
    match code {
        ERROR_SEM_TIMEOUT_ => UsbError::Timeout(op.into()),
        ERROR_DEVICE_NOT_CONNECTED_ => UsbError::Disconnected(op.into()),
        ERROR_GEN_FAILURE_ => UsbError::Stall(op.into()),
        ERROR_OPERATION_ABORTED_ => UsbError::Timeout(format!("{op} cancelled")),
        _ => UsbError::Transport(format!("{op} failed with Windows error {code}")),
    }
}

/// Present device-interface paths of one interface class.
fn interface_paths(class: &GUID) -> Vec<String> {
    unsafe {
        let mut len = 0u32;
        if CM_Get_Device_Interface_List_SizeW(&mut len, class, null(), CM_GET_DEVICE_INTERFACE_LIST_PRESENT) != CR_SUCCESS || len == 0 {
            return Vec::new();
        }
        let mut buf = vec![0u16; len as usize];
        if CM_Get_Device_Interface_ListW(class, null(), buf.as_mut_ptr(), len, CM_GET_DEVICE_INTERFACE_LIST_PRESENT) != CR_SUCCESS {
            return Vec::new();
        }
        buf.split(|&c| c == 0).filter(|s| !s.is_empty()).map(String::from_utf16_lossy).collect()
    }
}

fn interface_string_property(path: &str, key: &DEVPROPKEY) -> Option<String> {
    unsafe {
        let p = wide(path);
        let mut ty: DEVPROPTYPE = 0;
        let mut size = 0u32;
        CM_Get_Device_Interface_PropertyW(p.as_ptr(), key, &mut ty, null_mut(), &mut size, 0);
        if size == 0 {
            return None;
        }
        let mut buf = vec![0u8; size as usize];
        if CM_Get_Device_Interface_PropertyW(p.as_ptr(), key, &mut ty, buf.as_mut_ptr(), &mut size, 0) != CR_SUCCESS {
            return None;
        }
        let w: Vec<u16> = buf.as_chunks::<2>().0.iter().map(|c| u16::from_le_bytes(*c)).take_while(|&c| c != 0).collect();
        Some(String::from_utf16_lossy(&w))
    }
}

fn devnode_property(devinst: u32, key: &DEVPROPKEY) -> Option<(DEVPROPTYPE, Vec<u8>)> {
    unsafe {
        let mut ty: DEVPROPTYPE = 0;
        let mut size = 0u32;
        CM_Get_DevNode_PropertyW(devinst, key, &mut ty, null_mut(), &mut size, 0);
        if size == 0 {
            return None;
        }
        let mut buf = vec![0u8; size as usize];
        (CM_Get_DevNode_PropertyW(devinst, key, &mut ty, buf.as_mut_ptr(), &mut size, 0) == CR_SUCCESS).then_some((ty, buf))
    }
}

fn utf16_bytes(buf: &[u8]) -> String {
    let w: Vec<u16> = buf.as_chunks::<2>().0.iter().map(|c| u16::from_le_bytes(*c)).take_while(|&c| c != 0).collect();
    String::from_utf16_lossy(&w)
}

/// One present, started device interface for a reviewed panel.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Discovered {
    pub path: String,
    pub instance_id: String,
    pub container_id: String,
    pub location: String,
    pub service: String,
}

impl Discovered {
    pub fn generation(&self) -> String { format!("{}|{}|{}", self.container_id, self.location, self.path.to_lowercase()) }
}

fn describe(path: &str) -> Result<Discovered, UsbError> {
    let instance_id = interface_string_property(path, &DEVPKEY_Device_InstanceId).ok_or_else(|| UsbError::Safety("device instance is unavailable".into()))?;
    let mut devinst = 0u32;
    let id = wide(&instance_id);
    if unsafe { CM_Locate_DevNodeW(&mut devinst, id.as_ptr(), CM_LOCATE_DEVNODE_NORMAL) } != CR_SUCCESS {
        return Err(UsbError::Disconnected("CM_Locate_DevNode".into()));
    }
    let (mut status, mut problem) = (0u32, 0u32);
    if unsafe { CM_Get_DevNode_Status(&mut status, &mut problem, devinst, 0) } != CR_SUCCESS || status & DN_STARTED == 0 || problem != 0 {
        return Err(UsbError::Disconnected("device status is not OK".into()));
    }
    let container_id = devnode_property(devinst, &DEVPKEY_Device_ContainerId)
        .filter(|(_, b)| b.len() >= 16)
        .map(|(_, b)| format_guid(&GUID { data1: u32::from_le_bytes([b[0], b[1], b[2], b[3]]), data2: u16::from_le_bytes([b[4], b[5]]), data3: u16::from_le_bytes([b[6], b[7]]), data4: b[8..16].try_into().unwrap() }))
        .ok_or_else(|| UsbError::Safety("container identity is unavailable".into()))?;
    let location = devnode_property(devinst, &DEVPKEY_Device_LocationInfo).map(|(_, b)| utf16_bytes(&b)).unwrap_or_default();
    let service = devnode_property(devinst, &DEVPKEY_Device_Service).map(|(_, b)| utf16_bytes(&b)).unwrap_or_default();
    Ok(Discovered { path: path.to_string(), instance_id, container_id, location, service })
}

struct HidCaps { vid: u16, pid: u16, input: u16, output: u16 }

fn hid_caps(path: &str) -> Option<HidCaps> {
    unsafe {
        let p = wide(path);
        let h = CreateFileW(p.as_ptr(), 0, FILE_SHARE_READ | FILE_SHARE_WRITE, null(), OPEN_EXISTING, 0, null_mut());
        if h == INVALID_HANDLE_VALUE {
            return None;
        }
        let mut attr: HIDD_ATTRIBUTES = std::mem::zeroed();
        attr.Size = std::mem::size_of::<HIDD_ATTRIBUTES>() as u32;
        let mut prep: PHIDP_PREPARSED_DATA = 0;
        let mut caps: HIDP_CAPS = std::mem::zeroed();
        let ok = HidD_GetAttributes(h, &mut attr) != 0 && HidD_GetPreparsedData(h, &mut prep) != 0 && HidP_GetCaps(prep, &mut caps) >= 0;
        if prep != 0 {
            HidD_FreePreparsedData(prep);
        }
        CloseHandle(h);
        ok.then_some(HidCaps { vid: attr.VendorID, pid: attr.ProductID, input: caps.InputReportByteLength, output: caps.OutputReportByteLength })
    }
}

/// Fresh read-only discovery of the single present interface for `spec`.
pub fn discover(spec: &DeviceSpec) -> Result<Discovered, UsbError> {
    match spec.transport {
        Transport::WinUsb { interface_guid, .. } => {
            let guid = parse_guid(interface_guid).expect("valid GUID");
            let tag = format!("vid_{:04x}&pid_{:04x}", spec.id.vid, spec.id.pid);
            let paths: Vec<String> = interface_paths(&guid).into_iter().filter(|p| p.to_lowercase().contains(&tag)).collect();
            if paths.len() != 1 {
                return Err(UsbError::Safety(format!("expected one reviewed {} device, found {}", spec.id, paths.len())));
            }
            let d = describe(&paths[0])?;
            if !d.service.eq_ignore_ascii_case("WINUSB") {
                return Err(UsbError::Safety(format!("{} requires an OK WinUSB device", spec.id)));
            }
            Ok(d)
        }
        Transport::Hid { interface_tag, input_report_bytes, output_report_bytes } => {
            let guid = parse_guid(HID_GUID).unwrap();
            let mut found = Vec::new();
            for path in interface_paths(&guid) {
                if !path.to_lowercase().contains(interface_tag) {
                    continue;
                }
                if let Some(c) = hid_caps(&path)
                    && (c.vid, c.pid) == (spec.id.vid, spec.id.pid)
                {
                    if (c.input, c.output) != (input_report_bytes, output_report_bytes) {
                        return Err(UsbError::Safety("HID report capability mismatch".into()));
                    }
                    found.push(path);
                }
            }
            if found.len() != 1 {
                return Err(UsbError::Safety(format!("expected one exact {} MI_00 HID interface, found {}", spec.id, found.len())));
            }
            describe(&found[0])
        }
    }
}

/// Running Thermalright Control Center processes (TRCC, USBLCD, USBLCDNEW) that would fight over a panel.
pub fn thermalright_conflicts() -> Vec<String> {
    const NAMES: [&str; 3] = ["trcc", "usblcd", "usblcdnew"];
    let mut out = Vec::new();
    unsafe {
        let snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if snap == INVALID_HANDLE_VALUE {
            return out;
        }
        let mut e: PROCESSENTRY32W = std::mem::zeroed();
        e.dwSize = std::mem::size_of::<PROCESSENTRY32W>() as u32;
        let mut ok = Process32FirstW(snap, &mut e) != 0;
        while ok {
            let len = e.szExeFile.iter().position(|&c| c == 0).unwrap_or(e.szExeFile.len());
            let name = String::from_utf16_lossy(&e.szExeFile[..len]);
            let stem = name.rsplit_once('.').map(|(s, _)| s).unwrap_or(&name).to_lowercase();
            if NAMES.contains(&stem.as_str()) {
                out.push(format!("{name} ({})", e.th32ProcessID));
            }
            ok = Process32NextW(snap, &mut e) != 0;
        }
        CloseHandle(snap);
    }
    out
}

/// Owned overlapped I/O: one manual-reset event, one heap OVERLAPPED, one transfer in flight at a time.
///
/// The OVERLAPPED and the data buffer must stay valid until the kernel completes the request. After a
/// timeout the request is cancelled and its completion awaited; if it still has not completed (a stuck
/// driver), the OVERLAPPED, the buffer and the event are deliberately leaked (a few KB, bounded by the
/// session closing the link) instead of being freed under an in-flight transfer.
struct Overlapped {
    event: HANDLE,
    ov: Box<OVERLAPPED>,
    leaked_transfers: u32,
}

/// Wait used after CancelIoEx for the cancelled request to complete (Python waited 1000 ms).
const CANCEL_COMPLETION_MS: u32 = 1000;
/// WinUSB enforces the pipe's PIPE_TRANSFER_TIMEOUT itself and completes the request with
/// ERROR_SEM_TIMEOUT. Waiting a little longer than that lets the driver finish the request instead of
/// racing it with CancelIoEx (the 1 ms "pending input" probe otherwise hit the cancel path every frame,
/// costing up to a timer tick of ~15 ms). The cancel path stays as the backstop.
const WINUSB_WAIT_GRACE_MS: u32 = 250;

impl Overlapped {
    fn new() -> Result<Self, UsbError> {
        let event = unsafe { CreateEventW(null(), 1, 0, null()) };
        if event.is_null() {
            Err(classify(last_error(), "CreateEvent"))
        } else {
            Ok(Self { event, ov: Box::new(unsafe { std::mem::zeroed() }), leaked_transfers: 0 })
        }
    }

    /// Submit a transfer on `buf[..len]`, wait up to `timeout_ms`, cancel on timeout, then fetch the result.
    /// `submit(buffer, overlapped)` starts the request; `finish(overlapped, &mut n)` reads its result.
    fn run(
        &mut self,
        op: &str,
        file: HANDLE,
        timeout_ms: u32,
        buf: &mut Vec<u8>,
        submit: impl FnOnce(*mut u8, *mut OVERLAPPED) -> bool,
        finish: impl FnOnce(*const OVERLAPPED, &mut u32) -> bool,
    ) -> Result<u32, UsbError> {
        if self.event.is_null() {
            return Err(UsbError::Disconnected(format!("{op}: no I/O event")));
        }
        unsafe {
            if ResetEvent(self.event) == 0 {
                return Err(classify(last_error(), "ResetEvent"));
            }
            *self.ov = std::mem::zeroed();
            self.ov.hEvent = self.event;
            let ov: *mut OVERLAPPED = &mut *self.ov;
            if !submit(buf.as_mut_ptr(), ov) {
                let code = last_error();
                if code != ERROR_IO_PENDING_ {
                    return Err(classify(code, op));
                }
            }
            let wait = WaitForSingleObject(self.event, timeout_ms);
            if wait == WAIT_TIMEOUT {
                CancelIoEx(file, ov);
                if WaitForSingleObject(self.event, CANCEL_COMPLETION_MS) != WAIT_OBJECT_0 {
                    self.abandon(buf);
                    return Err(UsbError::Disconnected(format!("{op}: cancelled transfer did not finish")));
                }
                return Err(UsbError::Timeout(op.into()));
            }
            if wait != WAIT_OBJECT_0 {
                // the request may still be in flight: never reuse its memory
                CancelIoEx(file, ov);
                if WaitForSingleObject(self.event, CANCEL_COMPLETION_MS) != WAIT_OBJECT_0 {
                    self.abandon(buf);
                }
                return Err(UsbError::Transport(format!("{op} wait failed: {wait}")));
            }
            let mut n = 0u32;
            if !finish(ov, &mut n) {
                return Err(classify(last_error(), op));
            }
            Ok(n)
        }
    }

    /// Give the in-flight request its memory for good and start over with fresh objects.
    fn abandon(&mut self, buf: &mut Vec<u8>) {
        std::mem::forget(std::mem::take(buf));
        let fresh: Box<OVERLAPPED> = Box::new(unsafe { std::mem::zeroed() });
        Box::leak(std::mem::replace(&mut self.ov, fresh));
        // the late completion would still signal the old event: never wait on it again
        self.event = unsafe { CreateEventW(null(), 1, 0, null()) };
        self.leaked_transfers += 1;
    }
}

impl Drop for Overlapped {
    fn drop(&mut self) {
        // events abandoned with a stuck transfer stay open on purpose; only the current one is closed
        if !self.event.is_null() {
            unsafe { CloseHandle(self.event); }
        }
    }
}

/// PID 5408: WinUSB bulk OUT 0x09 / IN 0x81 on interface 0.
pub struct WinUsbLink {
    file: HANDLE,
    usb: WINUSB_INTERFACE_HANDLE,
    out_ep: u8,
    in_ep: u8,
    io: Overlapped,
    generation: String,
    timeout_set: [u32; 2],
    write_buf: Vec<u8>,
    read_buf: Vec<u8>,
}

// SAFETY: the handles are owned by this value and only used through &mut self.
unsafe impl Send for WinUsbLink {}

impl WinUsbLink {
    fn open(d: &Discovered, out_ep: u8, in_ep: u8, timeout_ms: u32) -> Result<Self, UsbError> {
        unsafe {
            let p = wide(&d.path);
            let file = CreateFileW(p.as_ptr(), GENERIC_READ_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, null(), OPEN_EXISTING, FILE_FLAG_OVERLAPPED, null_mut());
            if file == INVALID_HANDLE_VALUE {
                return Err(classify(last_error(), "CreateFile"));
            }
            let io = match Overlapped::new() {
                Ok(io) => io,
                Err(e) => {
                    CloseHandle(file);
                    return Err(e);
                }
            };
            let mut usb: WINUSB_INTERFACE_HANDLE = null_mut();
            if WinUsb_Initialize(file, &mut usb) == 0 {
                let e = classify(last_error(), "WinUsb_Initialize");
                CloseHandle(file);
                return Err(e);
            }
            let mut link = Self { file, usb, out_ep, in_ep, io, generation: d.generation(), timeout_set: [u32::MAX; 2], write_buf: Vec::with_capacity(4096), read_buf: Vec::with_capacity(512) };
            for ep in [out_ep, in_ep] {
                link.check_pipe(ep)?;
                link.set_timeout(ep, timeout_ms)?;
                // a canceled/stalled transfer can leave the pipe halted across reopen; reset is host-side recovery
                if WinUsb_ResetPipe(link.usb, ep) == 0 {
                    return Err(classify(last_error(), "WinUsb_ResetPipe"));
                }
            }
            Ok(link)
        }
    }

    fn check_pipe(&self, ep: u8) -> Result<(), UsbError> {
        unsafe {
            for i in 0..32u8 {
                let mut info: WINUSB_PIPE_INFORMATION = std::mem::zeroed();
                if WinUsb_QueryPipe(self.usb, 0, i, &mut info) == 0 {
                    let code = last_error();
                    if code == 259 {
                        break;
                    }
                    return Err(classify(code, "WinUsb_QueryPipe"));
                }
                if info.PipeId == ep {
                    if info.PipeType != UsbdPipeTypeBulk || info.MaximumPacketSize == 0 {
                        return Err(UsbError::Safety("endpoint/transfer type mismatch".into()));
                    }
                    return Ok(());
                }
            }
        }
        Err(UsbError::Transport(format!("endpoint 0x{ep:02x} not exposed")))
    }

    fn set_timeout(&mut self, ep: u8, ms: u32) -> Result<(), UsbError> {
        let slot = usize::from(ep & 0x80 != 0);
        if self.timeout_set[slot] == ms {
            return Ok(());
        }
        if unsafe { WinUsb_SetPipePolicy(self.usb, ep, PIPE_TRANSFER_TIMEOUT, 4, (&ms as *const u32).cast::<c_void>()) } == 0 {
            return Err(classify(last_error(), "WinUsb_SetPipePolicy"));
        }
        self.timeout_set[slot] = ms;
        Ok(())
    }

    fn read_raw(&mut self, len: usize, timeout_ms: u32) -> Result<Vec<u8>, UsbError> {
        self.set_timeout(self.in_ep, timeout_ms)?;
        self.read_buf.clear();
        self.read_buf.resize(len, 0);
        let (usb, ep) = (self.usb, self.in_ep);
        let n = self.io.run(
            "WinUSB read",
            self.file,
            timeout_ms.max(1) + WINUSB_WAIT_GRACE_MS,
            &mut self.read_buf,
            |ptr, ov| unsafe { WinUsb_ReadPipe(usb, ep, ptr, len as u32, null_mut(), ov) != 0 },
            |ov, n| unsafe { WinUsb_GetOverlappedResult(usb, ov, n, 0) != 0 },
        )?;
        Ok(self.read_buf[..(n as usize).min(len)].to_vec())
    }
}

impl Link for WinUsbLink {
    fn write(&mut self, payload: &[u8], timeout_ms: u32) -> Result<usize, UsbError> {
        self.set_timeout(self.out_ep, timeout_ms)?;
        // the kernel reads from an owned buffer, so a stuck transfer can never see freed frame memory
        self.write_buf.clear();
        self.write_buf.extend_from_slice(payload);
        let (usb, ep, len) = (self.usb, self.out_ep, payload.len() as u32);
        let n = self.io.run(
            "WinUSB write",
            self.file,
            timeout_ms + WINUSB_WAIT_GRACE_MS,
            &mut self.write_buf,
            |ptr, ov| unsafe { WinUsb_WritePipe(usb, ep, ptr, len, null_mut(), ov) != 0 },
            |ov, n| unsafe { WinUsb_GetOverlappedResult(usb, ov, n, 0) != 0 },
        )?;
        Ok(n as usize)
    }
    fn read(&mut self, len: usize, timeout_ms: u32) -> Result<Vec<u8>, UsbError> {
        let data = self.read_raw(len, timeout_ms)?;
        if data.len() != len { Err(UsbError::Transport("short read".into())) } else { Ok(data) }
    }
    /// 1 ms read on the response pipe: data means an unexpected response; a timeout means none; any
    /// other error propagates (like `RealUsbTransport.pending_input`).
    fn pending_input(&mut self) -> Result<bool, UsbError> {
        match self.read_raw(512, 1) {
            Ok(d) => Ok(!d.is_empty()),
            Err(UsbError::Timeout(_)) => Ok(false),
            Err(e) => Err(e),
        }
    }
    fn generation(&self) -> &str { &self.generation }
    fn close(&mut self) {
        unsafe {
            if !self.usb.is_null() {
                WinUsb_Free(self.usb);
                self.usb = null_mut();
            }
            if self.file != INVALID_HANDLE_VALUE && !self.file.is_null() {
                CloseHandle(self.file);
                self.file = INVALID_HANDLE_VALUE;
            }
        }
    }
}

impl Drop for WinUsbLink {
    fn drop(&mut self) { self.close() }
}

/// PID 5302: HID MI_00, report ID 0 added on write (513 bytes) and stripped on read (37 bytes).
pub struct HidLink {
    file: HANDLE,
    io: Overlapped,
    generation: String,
    report: Vec<u8>,
    read_buf: Vec<u8>,
}

// SAFETY: the handle is owned by this value and only used through &mut self.
unsafe impl Send for HidLink {}

impl HidLink {
    fn open(d: &Discovered) -> Result<Self, UsbError> {
        let p = wide(&d.path);
        let file = unsafe { CreateFileW(p.as_ptr(), GENERIC_READ_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, null(), OPEN_EXISTING, FILE_FLAG_OVERLAPPED, null_mut()) };
        if file == INVALID_HANDLE_VALUE {
            return Err(UsbError::Transport(format!("HID CreateFile failed: {}", last_error())));
        }
        let io = match Overlapped::new() {
            Ok(io) => io,
            Err(e) => {
                unsafe { CloseHandle(file) };
                return Err(e);
            }
        };
        Ok(Self { file, io, generation: d.generation(), report: Vec::with_capacity(513), read_buf: Vec::with_capacity(37) })
    }
}

impl Link for HidLink {
    fn write(&mut self, payload: &[u8], timeout_ms: u32) -> Result<usize, UsbError> {
        if payload.len() != 512 {
            return Err(UsbError::Safety("PID 5302 requires exact 512-byte reports".into()));
        }
        self.report.clear();
        self.report.push(0);
        self.report.extend_from_slice(payload);
        let file = self.file;
        let n = self.io.run(
            "HID write",
            file,
            timeout_ms,
            &mut self.report,
            |ptr, ov| unsafe { WriteFile(file, ptr, 513, null_mut(), ov) != 0 },
            |ov, n| unsafe { GetOverlappedResult(file, ov, n, 0) != 0 },
        )?;
        if n != 513 { Err(UsbError::Transport("short HID write".into())) } else { Ok(512) }
    }
    fn read(&mut self, len: usize, timeout_ms: u32) -> Result<Vec<u8>, UsbError> {
        self.read_buf.clear();
        self.read_buf.resize(len + 1, 0);
        let file = self.file;
        let n = self.io.run(
            "HID read",
            file,
            timeout_ms,
            &mut self.read_buf,
            |ptr, ov| unsafe { ReadFile(file, ptr, (len + 1) as u32, null_mut(), ov) != 0 },
            |ov, n| unsafe { GetOverlappedResult(file, ov, n, 0) != 0 },
        )?;
        if n as usize != len + 1 || self.read_buf.first() != Some(&0) {
            return Err(UsbError::Transport("short or malformed HID read".into()));
        }
        Ok(self.read_buf[1..].to_vec())
    }
    fn pending_input(&mut self) -> Result<bool, UsbError> { Ok(false) }
    fn generation(&self) -> &str { &self.generation }
    fn close(&mut self) {
        unsafe {
            if self.file != INVALID_HANDLE_VALUE && !self.file.is_null() {
                CancelIoEx(self.file, null());
                CloseHandle(self.file);
                self.file = INVALID_HANDLE_VALUE;
            }
        }
    }
}

impl Drop for HidLink {
    fn drop(&mut self) { self.close() }
}

/// The real Windows factory used by the app.
#[derive(Debug, Default, Clone, Copy)]
pub struct SystemLinkFactory;

impl LinkFactory for SystemLinkFactory {
    fn conflicts(&self) -> Vec<String> { thermalright_conflicts() }
    fn discover(&self, spec: &DeviceSpec) -> Result<String, UsbError> { discover(spec).map(|d| d.generation()) }
    fn open(&self, spec: &DeviceSpec, timeouts: &Timeouts) -> Result<Box<dyn Link>, UsbError> {
        let d = discover(spec)?;
        match spec.transport {
            Transport::WinUsb { out_endpoint, in_endpoint, .. } => Ok(Box::new(WinUsbLink::open(&d, out_endpoint, in_endpoint, timeouts.open_ms)?)),
            Transport::Hid { .. } => Ok(Box::new(HidLink::open(&d)?)),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn guid_round_trip() {
        let g = parse_guid("{3876E417-E089-4BCC-BBF8-47ABA55E46FB}").unwrap();
        assert_eq!(format_guid(&g), "{3876E417-E089-4BCC-BBF8-47ABA55E46FB}");
    }
}
