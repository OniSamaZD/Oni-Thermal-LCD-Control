//! `sensors/manager.py`: poll providers independently, merge by priority, drop stale/invalid
//! readings, deduplicate, and resolve curated semantic aliases (cpu_temp, gpu_usage, fps...).

#![allow(clippy::type_complexity)]

use std::collections::{HashMap, HashSet};
use std::time::{Duration, Instant};

use crate::model::{SensorValue, now_seconds};
use crate::provider::{ProviderHealth, ProviderStatus, SensorProvider};

pub const PRIORITY: [&str; 11] = ["HWiNFO", "NVIDIA NVML", "Core Temp", "Libre Hardware Monitor", "Open Hardware Monitor", "MSI Afterburner", "RTSS", "AIDA64", "Windows Basic", "Windows PDH", "Windows Storage Reliability"];

#[derive(Debug, Clone, PartialEq)]
pub struct SensorSnapshot {
    pub timestamp: f64,
    pub values: Vec<SensorValue>,
    pub provider_status: Vec<ProviderStatus>,
}

impl SensorSnapshot {
    pub fn by_id(&self) -> HashMap<String, &SensorValue> { self.values.iter().map(|v| (v.definition.qualified_id(), v)).collect() }
}

pub struct SensorManager {
    pub providers: Vec<SensorProvider>,
    pub priority: Vec<String>,
    pub include_duplicates: bool,
    pub stale_after_seconds: f64,
    selected: HashSet<String>,
}

impl SensorManager {
    pub fn new(providers: Vec<SensorProvider>, include_duplicates: bool, stale_after_seconds: f64) -> Self {
        Self { providers, priority: PRIORITY.iter().map(|s| s.to_string()).collect(), include_duplicates, stale_after_seconds: stale_after_seconds.max(0.1), selected: HashSet::new() }
    }
    pub fn select(&mut self, ids: impl IntoIterator<Item = String>) { self.selected = ids.into_iter().collect(); }

    pub fn poll(&mut self) -> SensorSnapshot {
        let rank: HashMap<&str, usize> = self.priority.iter().enumerate().map(|(i, n)| (n.as_str(), i)).collect();
        let now = now_seconds();
        let mut collected = Vec::new();
        let mut statuses = Vec::new();
        for p in &mut self.providers {
            let readings = p.poll();
            let fresh: Vec<SensorValue> = readings.iter().filter(|v| v.is_usable(now, self.stale_after_seconds)).cloned().collect();
            if !readings.is_empty() && fresh.is_empty() {
                p.status.available = false;
                p.status.health = ProviderHealth::Stale;
                p.status.last_error = "sensor readings are stale".into();
            }
            collected.extend(fresh);
            statuses.push(p.status.clone());
        }
        collected.sort_by(|a, b| {
            let ra = rank.get(a.provider()).copied().unwrap_or(rank.len());
            let rb = rank.get(b.provider()).copied().unwrap_or(rank.len());
            ra.cmp(&rb).then_with(|| a.definition.qualified_id().cmp(&b.definition.qualified_id()))
        });
        let mut seen = HashSet::new();
        let values = collected
            .into_iter()
            .filter(|v| v.valid)
            .filter(|v| self.selected.is_empty() || self.selected.contains(&v.definition.qualified_id()))
            .filter(|v| self.include_duplicates || seen.insert(v.definition.dedup_key()))
            .collect();
        SensorSnapshot { timestamp: now, values, provider_status: statuses }
    }
}

/// Persistent provider owner with a minimum poll interval (`CachedSensorService`).
pub struct CachedSensorService {
    pub manager: SensorManager,
    pub minimum_interval: Duration,
    snapshot: Option<SensorSnapshot>,
    last_poll: Option<Instant>,
    pub poll_count: u64,
    pub generation: u64,
    pub last_poll_ms: f64,
    pub last_success_timestamp: f64,
}

impl CachedSensorService {
    pub fn new(providers: Vec<SensorProvider>, minimum_interval: Duration, include_duplicates: bool, stale_after_seconds: f64) -> Self {
        Self { manager: SensorManager::new(providers, include_duplicates, stale_after_seconds), minimum_interval: minimum_interval.max(Duration::from_millis(100)), snapshot: None, last_poll: None, poll_count: 0, generation: 0, last_poll_ms: 0.0, last_success_timestamp: 0.0 }
    }

    pub fn poll(&mut self, force: bool) -> &SensorSnapshot {
        let due = force || self.snapshot.is_none() || self.last_poll.is_none_or(|t| t.elapsed() >= self.minimum_interval);
        if due {
            let started = Instant::now();
            let snap = self.manager.poll();
            self.last_poll_ms = started.elapsed().as_secs_f64() * 1000.0;
            self.last_poll = Some(started);
            self.poll_count += 1;
            self.generation += 1;
            if snap.provider_status.iter().any(|s| s.available) {
                self.last_success_timestamp = snap.timestamp;
            }
            self.snapshot = Some(snap);
        }
        self.snapshot.as_ref().unwrap()
    }

    pub fn rescan(&mut self) -> &SensorSnapshot { self.poll(true) }

    pub fn close(&mut self) {
        for p in &mut self.manager.providers {
            p.source.close();
        }
    }
}

impl Drop for CachedSensorService {
    fn drop(&mut self) { self.close(); }
}

pub const SEMANTIC_ALIASES: &[(&str, &[&str])] = &[
    ("cpu_model", &["cpumodel", "processorname", "processor model"]),
    ("gpu_model", &["gpumodel", "displayadapter", "graphicsadapter"]),
    ("fps", &["frameratepresentedavg", "frameratedisplayedavg", "fps", "framerate", "framespersecond"]),
    ("fps_1low", &["1%low", "1percentlow", "fps1low"]),
    ("cpu_usage", &["cpuusage", "totalcpuusage"]),
    ("cpu_temp", &["cputctltdie", "cpudieaverage", "cpuccdtemperature", "cputemperature"]),
    ("gpu_usage", &["gpucoreload", "gpuusage", "gpuutilization", "gpud3dusage"]),
    ("gpu_temp", &["gputemperature", "gputemp"]),
    ("gpu_power", &["gpupower", "totalboardpower", "boardpower"]),
    ("vram_used", &["vramused", "gpumemoryused"]),
    ("vram_total", &["vramtotal", "gpumemorytotal"]),
    ("network_download", &["networkdownload", "downloadrate", "receivedbytes"]),
    ("network_upload", &["networkupload", "uploadrate", "sentbytes"]),
    ("cpu_clock", &["averageeffectiveclock", "coreeffectiveclock", "cpuclock", "coreclock"]),
    ("cpu_power", &["cpupackagepower", "cputotalpower", "cpuppt"]),
    ("gpu_hotspot", &["gpuhotspottemperature", "gpuhotspot"]),
    ("gpu_clock", &["gpuclock", "gpucoreclock"]),
    ("gpu_memory_clock", &["gpumemoryclock", "videomemoryclock"]),
    ("vram_usage", &["gpumemoryusage", "vramusage"]),
    ("ram_usage", &["physicalmemoryload", "memoryusage", "ramusage"]),
    ("ram_total", &["systemmemorytotal", "physicalmemorytotal", "ramtotal"]),
    ("ssd_temp", &["drivetemperature", "ssdtemperature"]),
    ("frametime", &["frametimepresentedavg", "frametimedisplayedavg", "frametime", "frametimeaverage"]),
    ("fan_rpm", &["fanrpm", "cpufan", "gpufan"]),
    ("pump_rpm", &["pumpspeed", "pumprpm", "pumpsys"]),
];

fn aliases(alias: &str) -> Vec<String> {
    SEMANTIC_ALIASES.iter().find(|(a, _)| *a == alias).map(|(_, n)| n.iter().map(|s| s.to_string()).collect()).unwrap_or_else(|| vec![alias.to_string()])
}

/// `_semantic_clean`: casefold, keep [a-z0-9%].
pub fn semantic_clean(text: &str) -> String { text.to_lowercase().chars().filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == '%').collect() }

/// Rank live values for a curated alias while keeping every raw sensor available.
pub fn rank_semantic_sensors<'a>(alias: &str, values: &'a [SensorValue]) -> Vec<&'a SensorValue> {
    let mut vals: Vec<&SensorValue> = values.iter().collect();
    if alias == "fps" || alias == "frametime" {
        // PresentMon also measures the compositor; never present dwm/explorer/ONI as game FPS.
        vals.retain(|v| {
            let c = v.category().to_lowercase();
            !(c.starts_with("presentmon [") && ["dwm.exe", "explorer.exe", "oni thermal lcd control.exe"].iter().any(|p| c.contains(p)))
        });
    }
    let needles: Vec<String> = aliases(alias).iter().map(|n| semantic_clean(n)).collect();
    let expected_unit = match alias { "cpu_temp" | "gpu_temp" | "gpu_hotspot" | "ssd_temp" => Some("c"), "cpu_power" | "gpu_power" => Some("w"), "gpu_usage" => Some("%"), "fan_rpm" | "pump_rpm" => Some("rpm"), "fps" => Some("fps"), "frametime" => Some("ms"), _ => None };
    let exclusions: &[&str] = match alias { "fps" | "frametime" => &["low", "high", "99%", "1%", "0.1%"], "cpu_temp" => &["power", "current"], "fan_rpm" | "pump_rpm" => &["%"], _ => &[] };
    let provider_rank: HashMap<&str, usize> = PRIORITY.iter().enumerate().map(|(i, n)| (*n, i)).collect();
    let score = |v: &SensorValue| {
        let canonical = semantic_clean(&v.definition.canonical_key);
        let hay = semantic_clean(&format!("{} {} {} {}", v.name(), v.category(), v.definition.canonical_key, v.id()));
        let unit = semantic_clean(v.unit());
        let bad = exclusions.iter().any(|x| { let x = semantic_clean(x); hay.contains(&x) || x == unit });
        let unit_bad = expected_unit.is_some_and(|u| !unit.contains(u));
        let cat = v.category().to_lowercase();
        let adapter = if alias.starts_with("gpu_") { if cat.contains("dgpu") { 0 } else if cat.contains("igpu") { 2 } else { 1 } } else { 1 };
        let exact = if needles.iter().any(|n| *n == hay || *n == canonical) { 0 } else { 1 };
        let partial = if needles.iter().any(|n| !n.is_empty() && hay.contains(n.as_str())) { 0 } else { 1 };
        (bad, unit_bad, adapter, exact, partial, provider_rank.get(v.provider()).copied().unwrap_or(99), v.name().to_lowercase())
    };
    vals.sort_by_cached_key(|v| score(v));
    vals
}

pub fn resolve_semantic_sensor<'a>(alias: &str, values: &'a [SensorValue]) -> Option<&'a SensorValue> {
    let candidate = *rank_semantic_sensors(alias, values).first()?;
    let hay = semantic_clean(&format!("{} {} {} {}", candidate.name(), candidate.category(), candidate.definition.canonical_key, candidate.id()));
    aliases(alias).iter().any(|t| hay.contains(&semantic_clean(t))).then_some(candidate)
}

/// Cache semantic ranking until the set of sensor definitions or roles changes.
#[derive(Default)]
pub struct SemanticResolverCache {
    key: Option<(Vec<String>, Vec<(String, String)>)>,
    qualified: HashMap<String, Option<String>>,
    pub rebuilds: u64,
}

impl SemanticResolverCache {
    pub fn resolve<'a>(&mut self, roles: &[(String, String)], values: &'a [SensorValue]) -> HashMap<String, Option<&'a SensorValue>> {
        let by_id: HashMap<String, &SensorValue> = values.iter().map(|v| (v.definition.qualified_id(), v)).collect();
        let mut ids: Vec<String> = by_id.keys().cloned().collect();
        ids.sort();
        let mut r = roles.to_vec();
        r.sort();
        let key = (ids, r);
        if self.key.as_ref() != Some(&key) {
            self.qualified = roles.iter().map(|(name, alias)| (name.clone(), resolve_semantic_sensor(alias, values).map(|v| v.definition.qualified_id()))).collect();
            self.key = Some(key);
            self.rebuilds += 1;
        }
        self.qualified.iter().map(|(n, q)| (n.clone(), q.as_ref().and_then(|q| by_id.get(q).copied()))).collect()
    }
}
