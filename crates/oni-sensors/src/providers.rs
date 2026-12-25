//! Concrete providers. Shared-memory providers read a snapshot through a [`SnapshotReader`]
//! (the Windows named-mapping reader in the app, fixtures in tests).

use crate::decode::{self, Record};
use crate::model::{SensorDefinition, SensorValue, Value, now_seconds};
use crate::provider::{PollError, SensorProvider, Source};

/// One bounded read of a snapshot.
pub trait SnapshotReader: Send {
    fn read(&mut self) -> Result<Vec<u8>, PollError>;
}

/// Fixed bytes (tests, diagnostics).
pub struct FixtureReader(pub Vec<u8>);
impl SnapshotReader for FixtureReader {
    fn read(&mut self) -> Result<Vec<u8>, PollError> { Ok(self.0.clone()) }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Kind {
    Hwinfo,
    Afterburner,
    Rtss,
    Aida64,
    CoreTemp,
}

impl Kind {
    pub fn name(self) -> &'static str {
        match self { Self::Hwinfo => "HWiNFO", Self::Afterburner => "MSI Afterburner", Self::Rtss => "RTSS", Self::Aida64 => "AIDA64", Self::CoreTemp => "Core Temp" }
    }
    pub fn mapping(self) -> (&'static str, usize) {
        match self {
            Self::Hwinfo => (r"Global\HWiNFO_SENS_SM2", 4 * 1024 * 1024),
            Self::Afterburner => ("MAHMSharedMemory", 1024 * 1024),
            Self::Rtss => ("RTSSSharedMemoryV2", 2 * 1024 * 1024),
            Self::Aida64 => ("AIDA64_SensorValues", 1024 * 1024),
            Self::CoreTemp => ("CoreTempMappingObjectEx", decode::CORE_TEMP_SIZE),
        }
    }
}

pub struct MemorySource {
    pub kind: Kind,
    reader: Box<dyn SnapshotReader>,
    pub version: String,
    pub mapped_sensor_count: usize,
    pub mapped_reading_count: usize,
}

impl MemorySource {
    pub fn new(kind: Kind, reader: Box<dyn SnapshotReader>) -> Self { Self { kind, reader, version: "unknown".into(), mapped_sensor_count: 0, mapped_reading_count: 0 } }

    /// Windows named shared memory (read-only), or a provider that reports "unavailable" elsewhere.
    pub fn system(kind: Kind) -> Self {
        #[cfg(windows)]
        {
            let (name, size) = kind.mapping();
            Self::new(kind, Box::new(crate::windows::NamedMemoryReader::new(name, size)))
        }
        #[cfg(not(windows))]
        {
            struct Absent;
            impl SnapshotReader for Absent {
                fn read(&mut self) -> Result<Vec<u8>, PollError> { Err(PollError::NotFound("Windows named shared memory is unavailable".into())) }
            }
            Self::new(kind, Box::new(Absent))
        }
    }

    fn decode(&mut self, data: &[u8]) -> Result<Vec<Record>, PollError> {
        // Non-binary snapshots (JSON fixtures) are accepted by every provider.
        let looks_json = data.iter().find(|b| !b.is_ascii_whitespace()).is_some_and(|b| *b == b'{' || *b == b'[');
        if looks_json && self.kind != Kind::Aida64 {
            let text = std::str::from_utf8(data.split(|&b| b == 0).next().unwrap_or(&[])).map_err(|e| PollError::Other(e.to_string()))?;
            return decode::structured(&serde_json::from_str(text.trim()).map_err(|e| PollError::Other(e.to_string()))?);
        }
        match self.kind {
            Kind::Hwinfo => {
                let (r, v, s, n) = decode::hwinfo(data)?;
                self.version = v;
                self.mapped_sensor_count = s;
                self.mapped_reading_count = n;
                Ok(r)
            }
            Kind::Afterburner => decode::afterburner(data),
            Kind::Rtss => decode::rtss(data),
            Kind::Aida64 => decode::aida64(&String::from_utf8_lossy(data)),
            Kind::CoreTemp => decode::core_temp(data),
        }
    }
}

impl Source for MemorySource {
    fn name(&self) -> &str { self.kind.name() }
    fn read(&mut self) -> Result<Vec<SensorValue>, PollError> {
        let data = self.reader.read()?;
        let records = self.decode(&data)?;
        Ok(decode::to_values(self.kind.name(), records, now_seconds()))
    }
    fn version(&self) -> String { self.version.clone() }
}

/// "Windows Basic": CPU usage, memory usage/total, CPU and GPU model names.
pub struct BasicSource {
    cpu: CpuTimes,
    identity: Option<(String, String)>,
}

#[derive(Default)]
struct CpuTimes {
    last: Option<(u64, u64)>, // (idle, total)
}

impl CpuTimes {
    /// Percent busy since the previous call (0 on the first call, like psutil.cpu_percent(None)).
    fn percent(&mut self, idle: u64, total: u64) -> f64 {
        let r = match self.last {
            Some((i0, t0)) if total > t0 => 100.0 * (1.0 - (idle.saturating_sub(i0)) as f64 / (total - t0) as f64),
            _ => 0.0,
        };
        self.last = Some((idle, total));
        (r * 10.0).round() / 10.0
    }
}

impl Default for BasicSource {
    fn default() -> Self { Self { cpu: CpuTimes::default(), identity: None } }
}

pub struct SystemInfo {
    pub cpu_idle_total: Option<(u64, u64)>,
    pub memory_percent: f64,
    pub memory_total_bytes: u64,
}

#[cfg(not(windows))]
fn system_info() -> Result<SystemInfo, PollError> {
    let stat = std::fs::read_to_string("/proc/stat").map_err(|e| PollError::NotFound(e.to_string()))?;
    let cpu: Vec<u64> = stat.lines().next().unwrap_or("").split_whitespace().skip(1).filter_map(|x| x.parse().ok()).collect();
    let idle = cpu.get(3).copied().unwrap_or(0) + cpu.get(4).copied().unwrap_or(0);
    let total = cpu.iter().sum();
    let mem = std::fs::read_to_string("/proc/meminfo").map_err(|e| PollError::NotFound(e.to_string()))?;
    let kb = |k: &str| mem.lines().find(|l| l.starts_with(k)).and_then(|l| l.split_whitespace().nth(1)).and_then(|v| v.parse::<u64>().ok()).unwrap_or(0) * 1024;
    let (total_mem, avail) = (kb("MemTotal:"), kb("MemAvailable:"));
    Ok(SystemInfo { cpu_idle_total: Some((idle, total)), memory_percent: if total_mem > 0 { ((total_mem - avail) as f64 * 1000.0 / total_mem as f64).round() / 10.0 } else { 0.0 }, memory_total_bytes: total_mem })
}

#[cfg(windows)]
fn system_info() -> Result<SystemInfo, PollError> { crate::windows::system_info() }

fn hardware_names() -> (String, String) {
    #[cfg(windows)]
    {
        crate::windows::hardware_names()
    }
    #[cfg(not(windows))]
    {
        let cpu = std::fs::read_to_string("/proc/cpuinfo").ok().and_then(|t| t.lines().find(|l| l.starts_with("model name")).and_then(|l| l.split(':').nth(1)).map(|s| s.trim().to_string())).unwrap_or_default();
        (cpu, String::new())
    }
}

impl Source for BasicSource {
    fn name(&self) -> &str { "Windows Basic" }
    fn read(&mut self) -> Result<Vec<SensorValue>, PollError> {
        let info = system_info()?;
        let now = now_seconds();
        let n = self.name().to_string();
        let mut out = Vec::new();
        let cpu = info.cpu_idle_total.map(|(i, t)| self.cpu.percent(i, t)).unwrap_or(0.0);
        out.push(SensorValue::at(SensorDefinition::new("cpu.total", &n, "CPU Usage", "CPU", "%", "cpu.usage"), Value::Number(cpu), now));
        out.push(SensorValue::at(SensorDefinition::new("memory.used", &n, "Memory Usage", "Memory", "%", "memory.usage"), Value::Number(info.memory_percent), now));
        if info.memory_total_bytes > 0 {
            let gb = (info.memory_total_bytes as f64 / (1024f64.powi(3)) * 10.0).round() / 10.0;
            out.push(SensorValue::at(SensorDefinition::new("memory.total", &n, "System Memory Total", "Memory", "GB", "memory.total"), Value::Number(gb), now));
        }
        let (cpu_name, gpu_name) = self.identity.get_or_insert_with(hardware_names).clone();
        if !cpu_name.is_empty() {
            out.push(SensorValue::at(SensorDefinition::new("cpu.model", &n, "CPU Model", "CPU", "", "cpu.model"), Value::Text(cpu_name), now));
        }
        if !gpu_name.is_empty() {
            out.push(SensorValue::at(SensorDefinition::new("gpu.model", &n, "GPU Model", "GPU", "", "gpu.model"), Value::Text(gpu_name), now));
        }
        Ok(out)
    }
}

/// The production provider set in the Python order: HWiNFO, Afterburner, RTSS, AIDA64, Windows
/// Basic, NVML, PDH, Core Temp. (Libre/Open Hardware Monitor WMI and storage reliability are not
/// ported yet; HWiNFO already covers those readings on the target PC.)
pub fn standard_providers() -> Vec<SensorProvider> {
    let mut v: Vec<SensorProvider> = [Kind::Hwinfo, Kind::Afterburner, Kind::Rtss, Kind::Aida64].into_iter().map(|k| SensorProvider::new(Box::new(MemorySource::system(k)))).collect();
    v.push(SensorProvider::new(Box::new(BasicSource::default())));
    #[cfg(windows)]
    {
        v.push(SensorProvider::new(Box::new(crate::windows::NvmlSource::default())));
        v.push(SensorProvider::new(Box::new(crate::windows::PdhSource::default())));
    }
    v.push(SensorProvider::new(Box::new(MemorySource::system(Kind::CoreTemp))));
    v
}
