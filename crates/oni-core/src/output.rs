//! Output ownership, rates and the measured per-panel FPS data. FPS behaviour is ported unchanged
//! from `output_mode.py`, `output_rate.py`, `persistence.py`, `fps_profiles.py` and `modes.py`.

use std::sync::Mutex;

use crate::settings::{DEVICE_5302, DEVICE_5408};

// ---- output_mode.py ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default)]
pub enum OutputMode {
    #[default]
    Stopped,
    Media,
    HardwareMonitor,
    MediaWithSensorOverlay,
}

impl OutputMode {
    pub fn as_str(self) -> &'static str {
        match self { Self::Stopped => "stopped", Self::Media => "media", Self::HardwareMonitor => "hardware_monitor", Self::MediaWithSensorOverlay => "media_with_sensor_overlay" }
    }
    pub fn parse(s: &str) -> Option<Self> {
        Some(match s { "stopped" => Self::Stopped, "media" => Self::Media, "hardware_monitor" => Self::HardwareMonitor, "media_with_sensor_overlay" => Self::MediaWithSensorOverlay, _ => return None })
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct OutputLease {
    pub mode: OutputMode,
    pub generation: u64,
}

/// Atomic per-display final-frame producer ownership: a generation invalidates work prepared
/// before a mode transition, so media and monitor producers never alternately feed one display.
#[derive(Debug, Default)]
pub struct OutputOwnership {
    inner: Mutex<(OutputMode, u64)>,
}

impl OutputOwnership {
    pub fn transition(&self, mode: OutputMode) -> OutputLease {
        let mut g = self.inner.lock().unwrap();
        if g.0 != mode {
            g.1 += 1;
            g.0 = mode;
        }
        OutputLease { mode: g.0, generation: g.1 }
    }
    pub fn lease(&self) -> OutputLease { let g = self.inner.lock().unwrap(); OutputLease { mode: g.0, generation: g.1 } }
    pub fn accepts(&self, lease: OutputLease, modes: &[OutputMode]) -> bool {
        let g = self.inner.lock().unwrap();
        lease.generation == g.1 && g.0 == lease.mode && modes.contains(&g.0)
    }
}

// ---- persistence.py ---------------------------------------------------------------------------

/// Evidence-backed cached-frame refresh policy.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct PersistencePolicy {
    pub device_id: &'static str,
    pub requested_fps: f64,
    pub observed_fps: f64,
    pub interval_seconds: f64,
    pub requires_continuous_frames: bool,
    /// 0.5 FPS is continuously visible on both panels; 0.2 FPS and below flicker.
    pub keepalive_interval_seconds: f64,
}

pub const POLICY_5408: PersistencePolicy = PersistencePolicy { device_id: DEVICE_5408, requested_fps: 6.0, observed_fps: 6.405121282275257, interval_seconds: 1.0 / 6.0, requires_continuous_frames: true, keepalive_interval_seconds: 2.0 };
pub const POLICY_5302: PersistencePolicy = PersistencePolicy { device_id: DEVICE_5302, requested_fps: 11.696248631841662, observed_fps: 11.696248631841662, interval_seconds: 0.08549749851226807, requires_continuous_frames: true, keepalive_interval_seconds: 2.0 };

pub fn persistence_policy(device_id: &str) -> Option<&'static PersistencePolicy> {
    match device_id { DEVICE_5408 => Some(&POLICY_5408), DEVICE_5302 => Some(&POLICY_5302), _ => None }
}

/// Measured Auto target for time-based media; quality affects report-bound PID 5302.
pub fn video_transport_target(device_id: &str, quality_profile: &str) -> f64 {
    if device_id == DEVICE_5302 {
        return match quality_profile { "Quality" => 20.0, "Balanced" => 30.0, "Performance" => 43.0, "Extreme FPS" => 54.0, _ => 30.0 };
    }
    45.0
}

// ---- output_rate.py ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OutputRateKind {
    Automatic,
    EventDriven,
    Fixed,
    Maximum,
}

#[derive(Debug, Clone, PartialEq)]
pub struct OutputRate {
    pub label: String,
    pub kind: OutputRateKind,
    pub fps: Option<f64>,
}

impl OutputRate {
    pub fn interval_seconds(&self) -> Option<f64> { self.fps.map(|f| 1.0 / f) }
}

pub const RATE_LABELS: [&str; 10] = ["Auto (Recommended)", "10", "15", "20", "24", "25", "30", "40", "50", "60"];

#[derive(Debug, Clone, PartialEq, Eq, thiserror::Error)]
pub enum RateError {
    #[error("output FPS must be positive")]
    NotPositive,
    #[error("invalid output FPS label: {0}")]
    Invalid(String),
}

/// Resolve a persisted UI label without integer truncation (`resolve_output_rate`).
pub fn resolve_output_rate(label: &str, device_id: &str, animated: bool, quality_profile: &str) -> Result<OutputRate, RateError> {
    let mut normalized = if label.trim().is_empty() { "Automatic".to_string() } else { label.trim().to_string() };
    if normalized.to_lowercase().ends_with(" fps") {
        normalized = normalized[..normalized.len() - 4].trim().to_string();
    }
    let mut folded = normalized.to_lowercase();
    if folded == "0.2" {
        normalized = "0.1".into();
        folded = "0.1".into();
    }
    if ["auto", "automatic", "auto (recommended)"].contains(&folded.as_str()) {
        let fps = if animated { video_transport_target(device_id, quality_profile) } else { persistence_policy(device_id).map(|p| p.requested_fps).unwrap_or(6.0) };
        return Ok(OutputRate { label: "Automatic".into(), kind: OutputRateKind::Automatic, fps: Some(fps) });
    }
    if ["event-driven", "event driven", "event_driven"].contains(&folded.as_str()) {
        return Ok(OutputRate { label: "Event-driven".into(), kind: OutputRateKind::EventDriven, fps: None });
    }
    if folded == "maximum" || folded == "max" {
        return Ok(OutputRate { label: "Maximum".into(), kind: OutputRateKind::Maximum, fps: Some(video_transport_target(device_id, quality_profile)) });
    }
    let fps = if folded == "custom" { 30.0 } else { normalized.parse::<f64>().map_err(|_| RateError::Invalid(normalized.clone()))? };
    if fps.is_nan() || fps <= 0.0 {
        return Err(RateError::NotPositive);
    }
    Ok(OutputRate { label: normalized, kind: OutputRateKind::Fixed, fps: Some(fps) })
}

// ---- fps_profiles.py --------------------------------------------------------------------------

pub const STABLE_STATIC_FLOOR_FPS: f64 = 0.5;
pub const UNSTABLE_AT_OR_BELOW_FPS: f64 = 0.2;
pub const LOW_POWER_FPS: u32 = 10;
pub const LOW_RATE_LABELS: [&str; 2] = ["1 FPS", "2 FPS"];
pub const PRESET_STEPS: [u32; 7] = [10, 15, 20, 24, 30, 40, 50];
pub const AUTO_LABEL: &str = "Auto (Recommended)";

/// Measured completed-transport ceilings (each panel alone, 2026-11-06).
pub fn measured_ceiling(device_id: &str, quality: &str) -> Option<f64> {
    match device_id {
        DEVICE_5408 => Some(42.4),
        DEVICE_5302 => Some(match quality { "Quality" => 20.333, "Performance" => 46.6, "Extreme FPS" => 52.8, _ => 34.0 }),
        _ => None,
    }
}

pub fn headline_ceiling(device_id: &str) -> Option<f64> { match device_id { DEVICE_5408 => Some(42.353), DEVICE_5302 => Some(53.325), _ => None } }

pub fn evidence(device_id: &str) -> &'static str {
    match device_id {
        DEVICE_5408 => "Physical test 2026-11-06: 10/15/20/24/30/40 FPS sustained exactly; 50 and Auto (45) complete ~42.4 FPS (exact ACK after each frame).",
        DEVICE_5302 => "Physical test 2026-11-06: Balanced 10–30 sustained, ceiling ~34; Performance 40 sustained, ceiling ~46.6; Extreme FPS 40/50 sustained, ceiling ~52.8; Quality ~20.3 (2026-08-27).",
        _ => "",
    }
}

fn verified_low_rate(device_id: &str, label: &str) -> bool { matches!(device_id, DEVICE_5408 | DEVICE_5302) && LOW_RATE_LABELS.contains(&label) }

#[derive(Debug, Clone, PartialEq)]
pub struct FpsChoice {
    pub text: String,
    pub label: String,
    pub verified: bool,
    pub tip: String,
}

/// Auto, low rates and the fixed targets this panel sustains at this quality (`fps_profiles.choices`).
pub fn choices(device_id: &str, quality: &str, current_label: Option<&str>) -> Vec<FpsChoice> {
    let ceiling = measured_ceiling(device_id, quality);
    let mut result = Vec::new();
    match ceiling {
        None => result.push(FpsChoice { text: "Auto".into(), label: AUTO_LABEL.into(), verified: true, tip: "Automatic rate for this display".into() }),
        Some(c) => {
            result.push(FpsChoice { text: format!("Auto · up to ~{:.0} FPS", c), label: AUTO_LABEL.into(), verified: true, tip: format!("Plays at the media's own rate up to what this panel completes (~{c:.1} FPS measured at {quality}).\n{}", evidence(device_id)) });
            for low in LOW_RATE_LABELS {
                let ok = verified_low_rate(device_id, low);
                let text = if low == "1 FPS" { format!("{low} · lowest power") } else { low.to_string() };
                result.push(FpsChoice {
                    text: if ok { text } else { format!("{low} · experimental") }, label: low.into(), verified: ok,
                    tip: format!("Requested {low} for video/GIF (static and sensor content keep their own refresh).{}", if ok { "\nPhysically verified on this panel." } else { "\nNot yet physically verified on this panel." }),
                });
            }
            for fps in PRESET_STEPS {
                if fps as f64 > c + 0.05 {
                    continue;
                }
                let text = if fps == LOW_POWER_FPS { format!("Low power · {fps} FPS") } else { format!("{fps} FPS") };
                result.push(FpsChoice { text, label: fps.to_string(), verified: true, tip: format!("Requested {fps} FPS · measured sustainable on this panel at {quality} (ceiling ~{c:.1} FPS)") });
            }
        }
    }
    if let Some(current) = current_label {
        if result.iter().all(|c| c.label != current) {
            if let Ok(_value) = current.replace("FPS", "").trim().parse::<f64>() {
                let limit = ceiling.map(|c| format!("~{c:.0}")).unwrap_or_else(|| "unmeasured".into());
                result.push(FpsChoice {
                    text: format!("{current} FPS · above measured max ({limit})"), label: current.into(), verified: false,
                    tip: format!("Saved target {current} FPS is above what this panel completed in physical tests ({limit} FPS at {quality}).\nThe LCD will run at its real transport limit; the measured rate is shown separately."),
                });
            }
        }
    }
    result
}

/// "Target · Measured · Panel max" line.
pub fn rate_summary(device_id: &str, quality: &str, target_label: &str, measured_fps: f64, playing: bool) -> String {
    let ceiling = measured_ceiling(device_id, quality);
    let target = if [AUTO_LABEL, "Auto", "Automatic"].contains(&target_label) { "Auto".to_string() } else if target_label.ends_with("FPS") { target_label.to_string() } else { format!("{target_label} FPS") };
    let measured = if playing { format!("{measured_fps:.1} FPS") } else { "—".into() };
    let limit = ceiling.map(|c| format!("~{c:.1} FPS (measured, {quality})")).unwrap_or_else(|| "not measured".into());
    format!("Target {target} · Measured {measured} · Panel max {limit}")
}

// ---- modes.py ---------------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ResourceMode {
    pub name: &'static str,
    pub diagnostics_interval_ms: u32,
    pub sensor_interval_ms: u32,
    pub preview_when_hidden: bool,
    pub log_level: &'static str,
    pub description: &'static str,
}

pub const RESOURCE_MODES: [ResourceMode; 5] = [
    ResourceMode { name: "Ultra Low Resource", diagnostics_interval_ms: 2000, sensor_interval_ms: 1000, preview_when_hidden: false, log_level: "WARNING", description: "Static-first; minimum UI and sensor wakeups" },
    ResourceMode { name: "Low Resource", diagnostics_interval_ms: 1500, sensor_interval_ms: 1000, preview_when_hidden: false, log_level: "WARNING", description: "Reduced hidden preview and background work" },
    ResourceMode { name: "Normal", diagnostics_interval_ms: 500, sensor_interval_ms: 500, preview_when_hidden: false, log_level: "INFO", description: "Balanced desktop operation" },
    ResourceMode { name: "High FPS", diagnostics_interval_ms: 250, sensor_interval_ms: 250, preview_when_hidden: false, log_level: "INFO", description: "Faster media and monitor feedback" },
    ResourceMode { name: "Game Mode", diagnostics_interval_ms: 2000, sensor_interval_ms: 1000, preview_when_hidden: false, log_level: "WARNING", description: "Cached frames, low UI overhead, no process priority changes" },
];

pub fn resource_mode(name: &str) -> Option<&'static ResourceMode> { RESOURCE_MODES.iter().find(|m| m.name == name) }
