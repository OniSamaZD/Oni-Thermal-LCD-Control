//! Windows-only readers: named shared memory (read-only), basic counters, NVML, PDH.
#![allow(unsafe_code)]

use std::ffi::c_void;
use std::ptr::{null, null_mut};

use windows_sys::Win32::Foundation::*;
use windows_sys::Win32::System::LibraryLoader::*;
use windows_sys::Win32::System::Memory::*;
use windows_sys::Win32::System::Performance::*;
use windows_sys::Win32::System::Registry::*;
use windows_sys::Win32::System::SystemInformation::*;
use windows_sys::Win32::System::Threading::GetSystemTimes;

use crate::model::{SensorDefinition, SensorValue, Value, now_seconds};
use crate::provider::{PollError, Source};
use crate::providers::{SnapshotReader, SystemInfo};

fn wide(s: &str) -> Vec<u16> { s.encode_utf16().chain(std::iter::once(0)).collect() }

/// OpenFileMapping (never creates a mapping) + MapViewOfFile(FILE_MAP_READ, whole object), copy at
/// most `size` bytes of the mapped region, unmap and close immediately.
pub struct NamedMemoryReader {
    name: Vec<u16>,
    display: String,
    size: usize,
}

impl NamedMemoryReader {
    pub fn new(name: &str, size: usize) -> Self { Self { name: wide(name), display: name.into(), size } }
}

impl SnapshotReader for NamedMemoryReader {
    fn read(&mut self) -> Result<Vec<u8>, PollError> {
        unsafe {
            let h = OpenFileMappingW(FILE_MAP_READ, 0, self.name.as_ptr());
            if h.is_null() {
                return Err(PollError::NotFound(format!("shared memory {:?} unavailable (Windows error {})", self.display, GetLastError())));
            }
            let view = MapViewOfFile(h, FILE_MAP_READ, 0, 0, 0);
            if view.Value.is_null() {
                let e = GetLastError();
                CloseHandle(h);
                return Err(PollError::NotFound(format!("shared memory {:?} unavailable (Windows error {e})", self.display)));
            }
            let mut info: MEMORY_BASIC_INFORMATION = std::mem::zeroed();
            let n = VirtualQuery(view.Value, &mut info, std::mem::size_of::<MEMORY_BASIC_INFORMATION>());
            let len = if n == 0 { 0 } else { self.size.min(info.RegionSize) };
            let data = std::slice::from_raw_parts(view.Value as *const u8, len).to_vec();
            UnmapViewOfFile(view);
            CloseHandle(h);
            Ok(data)
        }
    }
}

fn ft(f: &FILETIME) -> u64 { ((f.dwHighDateTime as u64) << 32) | f.dwLowDateTime as u64 }

pub fn system_info() -> Result<SystemInfo, PollError> {
    unsafe {
        let (mut idle, mut kernel, mut user) = (std::mem::zeroed::<FILETIME>(), std::mem::zeroed::<FILETIME>(), std::mem::zeroed::<FILETIME>());
        let times = (GetSystemTimes(&mut idle, &mut kernel, &mut user) != 0).then(|| (ft(&idle), ft(&kernel) + ft(&user))); // kernel time includes idle
        let mut mem: MEMORYSTATUSEX = std::mem::zeroed();
        mem.dwLength = std::mem::size_of::<MEMORYSTATUSEX>() as u32;
        if GlobalMemoryStatusEx(&mut mem) == 0 {
            return Err(PollError::Other("GlobalMemoryStatusEx failed".into()));
        }
        let used = mem.ullTotalPhys.saturating_sub(mem.ullAvailPhys);
        Ok(SystemInfo { cpu_idle_total: times, memory_percent: (used as f64 * 1000.0 / mem.ullTotalPhys.max(1) as f64).round() / 10.0, memory_total_bytes: mem.ullTotalPhys })
    }
}

fn reg_string(root: HKEY, path: &str, value: &str) -> Option<String> {
    unsafe {
        let (p, v) = (wide(path), wide(value));
        let mut size = 0u32;
        if RegGetValueW(root, p.as_ptr(), v.as_ptr(), RRF_RT_REG_SZ, null_mut(), null_mut(), &mut size) != ERROR_SUCCESS || size == 0 {
            return None;
        }
        let mut buf = vec![0u16; size as usize / 2 + 1];
        if RegGetValueW(root, p.as_ptr(), v.as_ptr(), RRF_RT_REG_SZ, null_mut(), buf.as_mut_ptr().cast(), &mut size) != ERROR_SUCCESS {
            return None;
        }
        let s = String::from_utf16_lossy(&buf[..buf.iter().position(|&c| c == 0).unwrap_or(buf.len())]);
        Some(s.rsplit(';').next().unwrap_or("").trim().to_string()).filter(|s| !s.is_empty())
    }
}

/// CPU marketing name and the preferred display adapter (discrete GPUs first).
pub fn hardware_names() -> (String, String) {
    let cpu = reg_string(HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString").unwrap_or_default();
    let class = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}";
    let mut adapters: Vec<String> = (0..16).filter_map(|i| reg_string(HKEY_LOCAL_MACHINE, &format!(r"{class}\{i:04}"), "DriverDesc")).filter(|n| !n.to_lowercase().contains("microsoft basic display")).collect();
    adapters.sort_by_key(|n| { let l = n.to_lowercase(); (!["nvidia", "geforce", "radeon rx", "intel arc"].iter().any(|t| l.contains(t)), l) });
    adapters.dedup();
    (cpu, adapters.into_iter().next().unwrap_or_default())
}

// ---- NVML ----------------------------------------------------------------------------------

#[repr(C)]
struct NvUtil { gpu: u32, memory: u32 }
#[repr(C)]
struct NvMem { total: u64, free: u64, used: u64 }

type FnInit = unsafe extern "C" fn() -> i32;
type FnCount = unsafe extern "C" fn(*mut u32) -> i32;
type FnHandle = unsafe extern "C" fn(u32, *mut *mut c_void) -> i32;
type FnName = unsafe extern "C" fn(*mut c_void, *mut u8, u32) -> i32;
type FnU32Arg = unsafe extern "C" fn(*mut c_void, u32, *mut u32) -> i32;
type FnUtil = unsafe extern "C" fn(*mut c_void, *mut NvUtil) -> i32;
type FnMemInfo = unsafe extern "C" fn(*mut c_void, *mut NvMem) -> i32;
type FnPower = unsafe extern "C" fn(*mut c_void, *mut u32) -> i32;

struct Nvml {
    lib: HMODULE,
    shutdown: FnInit,
    count: FnCount,
    handle: FnHandle,
    name: FnName,
    temperature: FnU32Arg,
    clock: FnU32Arg,
    util: FnUtil,
    mem: FnMemInfo,
    power: FnPower,
}

unsafe impl Send for Nvml {}

impl Nvml {
    fn load() -> Result<Self, PollError> {
        unsafe {
            // System32 only: never an untrusted cwd/PATH DLL. Only query entry points are bound.
            let lib = LoadLibraryExW(wide("nvml.dll").as_ptr(), null_mut(), LOAD_LIBRARY_SEARCH_SYSTEM32);
            if lib.is_null() {
                return Err(PollError::NotFound("NVML driver not available".into()));
            }
            macro_rules! sym { ($n:literal, $t:ty) => {{ let p = GetProcAddress(lib, concat!($n, "\0").as_ptr()); match p { Some(f) => std::mem::transmute::<unsafe extern "system" fn() -> isize, $t>(f), None => { FreeLibrary(lib); return Err(PollError::NotFound(concat!("NVML lacks ", $n).into())) } } }} }
            let init = sym!("nvmlInit_v2", FnInit);
            let nv = Self {
                lib, shutdown: sym!("nvmlShutdown", FnInit), count: sym!("nvmlDeviceGetCount_v2", FnCount), handle: sym!("nvmlDeviceGetHandleByIndex_v2", FnHandle),
                name: sym!("nvmlDeviceGetName", FnName), temperature: sym!("nvmlDeviceGetTemperature", FnU32Arg), clock: sym!("nvmlDeviceGetClockInfo", FnU32Arg),
                util: sym!("nvmlDeviceGetUtilizationRates", FnUtil), mem: sym!("nvmlDeviceGetMemoryInfo", FnMemInfo), power: sym!("nvmlDeviceGetPowerUsage", FnPower),
            };
            let rc = init();
            if rc != 0 {
                FreeLibrary(lib);
                return Err(PollError::NotFound(format!("NVML initialize failed (code {rc})")));
            }
            Ok(nv)
        }
    }
}

impl Drop for Nvml {
    fn drop(&mut self) { unsafe { (self.shutdown)(); FreeLibrary(self.lib); } }
}

#[derive(Default)]
pub struct NvmlSource {
    nvml: Option<Nvml>,
    retry_at: Option<std::time::Instant>,
}

impl Source for NvmlSource {
    fn name(&self) -> &str { "NVIDIA NVML" }
    fn read(&mut self) -> Result<Vec<SensorValue>, PollError> {
        if self.nvml.is_none() {
            if self.retry_at.is_some_and(|t| std::time::Instant::now() < t) {
                return Err(PollError::NotFound("NVML driver not available".into()));
            }
            match Nvml::load() {
                Ok(n) => self.nvml = Some(n),
                Err(e) => { self.retry_at = Some(std::time::Instant::now() + std::time::Duration::from_secs(30)); return Err(e) }
            }
        }
        let nv = self.nvml.as_ref().unwrap();
        let stamp = now_seconds();
        let mut out = Vec::new();
        unsafe {
            let mut count = 0u32;
            if (nv.count)(&mut count) != 0 {
                self.nvml = None;
                return Err(PollError::NotFound("NVML device count failed".into()));
            }
            if count == 0 {
                return Err(PollError::Unsupported("NVIDIA NVML found no supported GPU".into()));
            }
            for index in 0..count.min(16) {
                let mut h = null_mut();
                if (nv.handle)(index, &mut h) != 0 { continue; }
                let mut buf = [0u8; 128];
                let name = if (nv.name)(h, buf.as_mut_ptr(), 128) == 0 { crate::decode::cstring(&buf) } else { String::new() };
                let name = if name.is_empty() { format!("NVIDIA GPU {index}") } else { name };
                let prefix = format!("gpu.{index}");
                // ids exactly as the Python provider (saved theme bindings refer to them)
                let mut push = |suffix: &str, canonical: &str, label: &str, unit: &str, v: Value| out.push(SensorValue::at(SensorDefinition::new(&format!("{prefix}.{suffix}"), "NVIDIA NVML", label, &name, unit, canonical), v, stamp));
                push("model", "gpu.model", "GPU Model", "", Value::Text(name.clone()));
                let mut v = 0u32;
                if (nv.temperature)(h, 0, &mut v) == 0 { push("gpu.temperature", "gpu.temperature", "GPU Temperature", "°C", Value::Number(v as f64)); }
                if (nv.clock)(h, 0, &mut v) == 0 { push("gpu.clock", "gpu.clock", "GPU Core Clock", "MHz", Value::Number(v as f64)); }
                if (nv.clock)(h, 2, &mut v) == 0 { push("gpu.memory_clock", "gpu.memory_clock", "GPU Memory Clock", "MHz", Value::Number(v as f64)); }
                let mut u = NvUtil { gpu: 0, memory: 0 };
                if (nv.util)(h, &mut u) == 0 { push("usage", "gpu.usage", "GPU Utilization", "%", Value::Number(u.gpu as f64)); }
                let mut m = NvMem { total: 0, free: 0, used: 0 };
                if (nv.mem)(h, &mut m) == 0 {
                    let gb = |b: u64| (b as f64 / 1024f64.powi(3) * 100.0).round() / 100.0;
                    push("gpu.memory_used", "gpu.memory_used", "VRAM Used", "GB", Value::Number(gb(m.used)));
                    push("gpu.memory_total", "gpu.memory_total", "VRAM Total", "GB", Value::Number(gb(m.total)));
                }
                if (nv.power)(h, &mut v) == 0 { push("power", "gpu.power", "GPU Power", "W", Value::Number((v as f64 / 1000.0 * 100.0).round() / 100.0)); }
            }
        }
        Ok(out)
    }
    fn close(&mut self) { self.nvml = None; }
}

// ---- PDH -----------------------------------------------------------------------------------

const COUNTERS: [(&str, &str, &str, &str, &str); 2] = [
    (r"\Processor(_Total)\% Processor Time", "CPU Utilization", "CPU", "%", "cpu.usage"),
    (r"\Memory\Available MBytes", "Available RAM", "Memory", "MB", "ram.available"),
];

struct Pdh {
    query: PDH_HQUERY,
    counters: Vec<(PDH_HCOUNTER, usize)>,
}

unsafe impl Send for Pdh {}

impl Drop for Pdh {
    fn drop(&mut self) { unsafe { PdhCloseQuery(self.query); } }
}

#[derive(Default)]
pub struct PdhSource {
    pdh: Option<Pdh>,
    retry_at: Option<std::time::Instant>,
}

impl Source for PdhSource {
    fn name(&self) -> &str { "Windows PDH" }
    fn read(&mut self) -> Result<Vec<SensorValue>, PollError> {
        if self.pdh.is_none() {
            if self.retry_at.is_some_and(|t| std::time::Instant::now() < t) {
                return Err(PollError::NotFound("Windows PDH is unavailable".into()));
            }
            unsafe {
                let mut q: PDH_HQUERY = null_mut();
                if PdhOpenQueryW(null(), 0, &mut q) != 0 {
                    self.retry_at = Some(std::time::Instant::now() + std::time::Duration::from_secs(30));
                    return Err(PollError::NotFound("Windows PDH query could not be opened".into()));
                }
                let mut pdh = Pdh { query: q, counters: Vec::new() };
                for (i, c) in COUNTERS.iter().enumerate() {
                    let mut h: PDH_HCOUNTER = null_mut();
                    if PdhAddEnglishCounterW(q, wide(c.0).as_ptr(), 0, &mut h) == 0 {
                        pdh.counters.push((h, i));
                    }
                }
                if pdh.counters.is_empty() {
                    self.retry_at = Some(std::time::Instant::now() + std::time::Duration::from_secs(30));
                    return Err(PollError::NotFound("Windows PDH counters are unavailable".into()));
                }
                self.pdh = Some(pdh);
            }
        }
        let pdh = self.pdh.as_ref().unwrap();
        let stamp = now_seconds();
        let mut out = Vec::new();
        unsafe {
            if PdhCollectQueryData(pdh.query) != 0 {
                return Err(PollError::NotFound("Windows PDH sample is unavailable".into()));
            }
            for &(h, i) in &pdh.counters {
                let mut v: PDH_FMT_COUNTERVALUE = std::mem::zeroed();
                if PdhGetFormattedCounterValue(h, PDH_FMT_DOUBLE, null_mut(), &mut v) != 0 { continue; }
                let value = v.Anonymous.doubleValue;
                if v.CStatus > 1 || !value.is_finite() { continue; }
                let (_, name, cat, unit, canonical) = COUNTERS[i];
                out.push(SensorValue::at(SensorDefinition::new(canonical, "Windows PDH", name, cat, unit, canonical), Value::Number(value), stamp));
            }
        }
        Ok(out)
    }
    fn close(&mut self) { self.pdh = None; }
}
