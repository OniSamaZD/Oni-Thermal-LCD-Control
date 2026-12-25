//! Per-display live runtime for data-driven themes (port of `sensor_theme_runtime.py`).
//!
//! Transport agnostic: it renders at most one image when a display is due; the caller owns the timer, the sensor
//! service, the encoder and the device session, so a runtime can never open a USB session or a polling thread.
//! Classic sensor themes and Studio 2 documents share the scheduling, history and output handling.

use std::collections::{BTreeMap, HashMap, VecDeque};
use std::path::PathBuf;
use std::time::Instant;

use chrono::{DateTime, Local, Timelike};
use image::RgbaImage;

use crate::render::{History, HistorySample, RenderDiagnostics, RenderOptions, SensorThemeRenderer};
use crate::sensor::{ResolvedSensor, SensorScalar, SensorSource};
use crate::studio2::Studio2Theme;
use crate::studio2::render::{Studio2Diagnostics, Studio2RenderOptions, Studio2Renderer};
use crate::text::FontLibrary;
use crate::theme::{SensorTheme, display_preset};

pub const SENSOR_THEME_FPS: [u32; 6] = [1, 2, 5, 10, 15, 30];
pub const MAX_HISTORY_SAMPLES: usize = 36_000;

/// The theme a display is showing, with its own renderer.
pub enum RuntimeTheme {
    Sensor { theme: SensorTheme, renderer: SensorThemeRenderer },
    Studio2 { theme: Studio2Theme, renderer: Studio2Renderer },
}

impl RuntimeTheme {
    pub fn id(&self) -> &str {
        match self {
            Self::Sensor { theme, .. } => &theme.id,
            Self::Studio2 { theme, .. } => &theme.id,
        }
    }
    pub fn engine(&self) -> &'static str {
        match self {
            Self::Sensor { .. } => "classic",
            Self::Studio2 { .. } => "studio2",
        }
    }
}

/// The theme to apply.
pub enum ThemeInput<'a> {
    Sensor(&'a SensorTheme),
    Studio2(&'a Studio2Theme),
}

pub struct ActiveSensorTheme {
    pub device_id: String,
    pub theme: RuntimeTheme,
    pub asset_root: Option<PathBuf>,
    pub fps: u32,
    pub persisted_theme_id: String,
    pub output_mode: String,
    pub overlay_opacity: f64,
    /// binding -> (monotonic seconds, value), bounded like Python's deque(maxlen=...).
    pub history: BTreeMap<String, (VecDeque<(f64, f64)>, usize)>,
    pub history_durations: BTreeMap<String, f64>,
    pub bindings: Vec<String>,
    pub has_time: bool,
    pub has_animation: bool,
    pub next_frame_at: f64,
    last_signature: Option<Signature>,
    pub rendered_once: bool,
    pub render_count: u64,
    pub skipped_count: u64,
    pub error_count: u64,
    pub last_error: String,
}

#[derive(Debug, Clone, PartialEq)]
struct Signature {
    values: Vec<(String, bool, Option<SensorScalar>, String, String)>,
    time_key: Option<(i64, u32)>,
}

#[derive(Debug, Clone, PartialEq)]
pub enum RendererDiagnostics {
    Classic(RenderDiagnostics),
    Studio2(Studio2Diagnostics),
}

#[derive(Debug, Clone, PartialEq)]
pub struct DisplayDiagnostics {
    pub theme_id: String,
    pub output_mode: String,
    pub fps: u32,
    pub render_count: u64,
    pub skipped_count: u64,
    pub error_count: u64,
    pub last_error: String,
    pub history_samples: usize,
    pub element_count: usize,
    pub animated_elements: usize,
    pub resolver_hits: u64,
    pub resolver_misses: u64,
    pub renderer: RendererDiagnostics,
}

#[derive(Debug, thiserror::Error)]
pub enum RuntimeError {
    #[error("unsupported display: {0}")]
    Display(String),
    #[error("unsupported sensor theme FPS: {0}")]
    Fps(u32),
    #[error("{0}")]
    Theme(String),
}

pub struct SensorThemeOutputRuntime {
    clock: Box<dyn Fn() -> f64 + Send>,
    states: BTreeMap<String, ActiveSensorTheme>,
    order: Vec<String>,
    pub fonts: FontLibrary,
    pub resolver_hits: u64,
    pub resolver_misses: u64,
}

impl Default for SensorThemeOutputRuntime {
    fn default() -> Self {
        let start = Instant::now();
        Self::with_clock(Box::new(move || start.elapsed().as_secs_f64()))
    }
}

fn history_len(duration: f64, fps: u32) -> usize { MAX_HISTORY_SAMPLES.min(2usize.max((duration * fps as f64).ceil() as usize + 2)) }

impl SensorThemeOutputRuntime {
    /// `clock` returns monotonic seconds (Python: time.perf_counter).
    pub fn with_clock(clock: Box<dyn Fn() -> f64 + Send>) -> Self {
        Self { clock, states: BTreeMap::new(), order: Vec::new(), fonts: FontLibrary::new(), resolver_hits: 0, resolver_misses: 0 }
    }

    pub fn active_device_ids(&self) -> Vec<String> { self.order.clone() }
    pub fn state(&self, device_id: &str) -> Option<&ActiveSensorTheme> { self.states.get(device_id) }

    pub fn needs_updates(&self, device_id: &str) -> bool {
        let Some(state) = self.states.get(device_id) else { return false };
        if !state.rendered_once {
            return true;
        }
        match &state.theme {
            RuntimeTheme::Studio2 { theme, .. } => theme.needs_live_updates(),
            RuntimeTheme::Sensor { theme, .. } => theme.elements.iter().any(|e| {
                e.visible && (!e.sensor_binding.is_empty() || ["clock", "date", "line_graph", "area_graph"].contains(&e.r#type.as_str()) || e.animation != "none")
            }),
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn apply(
        &mut self, device_id: &str, theme: ThemeInput, asset_root: Option<PathBuf>, fps: u32, persisted_theme_id: Option<&str>, output_mode: &str, overlay_opacity: f64,
    ) -> Result<&ActiveSensorTheme, RuntimeError> {
        if display_preset(device_id).is_none() {
            return Err(RuntimeError::Display(device_id.into()));
        }
        if !SENSOR_THEME_FPS.contains(&fps) {
            return Err(RuntimeError::Fps(fps));
        }
        let (runtime_theme, durations, bindings, has_time, has_animation) = match theme {
            ThemeInput::Sensor(t) => {
                // runtime state is detached from the editor so unsaved edits keep rendering safely
                let t = t.revalidated().map_err(|e| RuntimeError::Theme(e.to_string()))?;
                let mut durations = BTreeMap::new();
                for e in &t.elements {
                    if e.visible && (e.r#type == "line_graph" || e.r#type == "area_graph") {
                        let d = durations.entry(e.sensor_binding.clone()).or_insert(0.0f64);
                        *d = d.max(e.history_duration);
                    }
                }
                let mut bindings: Vec<String> = t.elements.iter().filter(|e| e.visible && !e.sensor_binding.is_empty()).map(|e| e.sensor_binding.clone()).collect();
                bindings.sort();
                bindings.dedup();
                let has_time = t.elements.iter().any(|e| e.visible && (e.r#type == "clock" || e.r#type == "date"));
                let has_animation = t.elements.iter().any(|e| e.visible && e.animation != "none");
                (RuntimeTheme::Sensor { theme: t, renderer: SensorThemeRenderer::new(self.fonts.clone()) }, durations, bindings, has_time, has_animation)
            }
            ThemeInput::Studio2(t) => {
                let t = t.clone();
                let durations = t.history_durations();
                let bindings = t.bindings();
                let (has_time, has_animation) = (t.has_time(), t.has_animation());
                (RuntimeTheme::Studio2 { theme: t, renderer: Studio2Renderer::new(self.fonts.clone()) }, durations, bindings, has_time, has_animation)
            }
        };
        let history = durations.iter().map(|(b, d)| (b.clone(), (VecDeque::new(), history_len(*d, fps)))).collect();
        let persisted = persisted_theme_id.map(str::to_string).unwrap_or_else(|| runtime_theme.id().to_string());
        let state = ActiveSensorTheme {
            device_id: device_id.into(),
            theme: runtime_theme,
            asset_root,
            fps,
            persisted_theme_id: persisted,
            output_mode: output_mode.into(),
            overlay_opacity: overlay_opacity.clamp(0.0, 1.0),
            history,
            history_durations: durations,
            bindings,
            has_time,
            has_animation,
            next_frame_at: 0.0,
            last_signature: None,
            rendered_once: false,
            render_count: 0,
            skipped_count: 0,
            error_count: 0,
            last_error: String::new(),
        };
        if !self.order.iter().any(|d| d == device_id) {
            self.order.push(device_id.into());
        }
        self.states.insert(device_id.into(), state);
        Ok(&self.states[device_id])
    }

    pub fn stop(&mut self, device_id: &str) -> Option<ActiveSensorTheme> {
        self.order.retain(|d| d != device_id);
        self.states.remove(device_id)
    }

    pub fn clear(&mut self) {
        self.states.clear();
        self.order.clear();
    }

    /// Render the display if a frame is due (None when skipped, unchanged or on a render error).
    pub fn render_due(&mut self, device_id: &str, values: &dyn SensorSource, monotonic_now: Option<f64>, wall_time: Option<DateTime<Local>>) -> Option<RgbaImage> {
        let now = monotonic_now.unwrap_or_else(|| (self.clock)());
        let state = self.states.get_mut(device_id)?;
        let interval = 1.0 / state.fps as f64;
        // The timer fires a few ms early or late; a frame due within 15 % of an interval renders now instead of
        // waiting one more tick (that wait made 10 FPS themes deliver ~9.1 FPS).
        if now + 1e-9 < state.next_frame_at - interval * 0.15 {
            state.skipped_count += 1;
            return None;
        }
        if state.next_frame_at <= 0.0 {
            state.next_frame_at = now + interval;
        } else {
            let missed = ((now - state.next_frame_at) / interval).floor().max(0.0);
            state.next_frame_at += (missed + 1.0) * interval;
        }
        let mut resolved: HashMap<String, ResolvedSensor> = HashMap::new();
        for b in &state.bindings {
            resolved.insert(b.clone(), values.resolve(b));
            self.resolver_misses += 1;
        }
        // history sampling
        for (binding, (samples, maxlen)) in state.history.iter_mut() {
            let r = resolved.get(binding).cloned().unwrap_or_else(|| values.resolve(binding));
            if r.available {
                if let Some(v) = r.value.as_ref().and_then(sample_number) {
                    samples.push_back((now, v));
                    while samples.len() > *maxlen {
                        samples.pop_front();
                    }
                }
            }
            let cutoff = now - state.history_durations.get(binding).copied().unwrap_or(0.0);
            while samples.front().is_some_and(|s| s.0 < cutoff) {
                samples.pop_front();
            }
        }
        let wall = wall_time.unwrap_or_else(Local::now);
        let signature = Signature {
            values: state
                .bindings
                .iter()
                .map(|b| {
                    let r = &resolved[b];
                    (b.clone(), r.available, r.value.clone(), r.unit.clone(), r.label.clone())
                })
                .collect(),
            time_key: if state.has_time { Some((wall.timestamp(), wall.second())) } else { None },
        };
        let has_graph = !state.history.is_empty();
        if state.rendered_once && !has_graph && !state.has_time && !state.has_animation && state.last_signature.as_ref() == Some(&signature) {
            state.skipped_count += 1;
            return None;
        }
        let history: History = state.history.iter().map(|(b, (s, _))| (b.clone(), s.iter().map(|(t, v)| HistorySample::Timed(*t, *v)).collect())).collect();
        let size = display_preset(device_id);
        let transparent = state.output_mode == "media_with_sensor_overlay";
        let asset_root = state.asset_root.clone();
        let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| match &mut state.theme {
            RuntimeTheme::Sensor { theme, renderer } => renderer.render(
                theme,
                &resolved,
                &history,
                &RenderOptions { asset_root: asset_root.as_deref(), output_size: size, now: Some(wall), transparent_background: transparent, ..Default::default() },
            ),
            RuntimeTheme::Studio2 { theme, renderer } => renderer.render(
                &theme.doc,
                &resolved,
                &history,
                &Studio2RenderOptions { asset_root: asset_root.as_deref(), output_size: size, now: Some(wall), transparent_background: transparent, ..Default::default() },
            ),
        }));
        let mut image = match result {
            Ok(img) => img,
            Err(e) => {
                state.error_count += 1;
                state.last_error = e.downcast_ref::<String>().cloned().or_else(|| e.downcast_ref::<&str>().map(|s| s.to_string())).unwrap_or_else(|| "render failed".into());
                return None;
            }
        };
        if transparent && state.overlay_opacity < 1.0 {
            let o = state.overlay_opacity;
            for p in image.pixels_mut() {
                p.0[3] = crate::py::pyround(p.0[3] as f64 * o).clamp(0, 255) as u8;
            }
        }
        state.last_signature = Some(signature);
        state.rendered_once = true;
        state.render_count += 1;
        state.last_error.clear();
        Some(image)
    }

    pub fn diagnostics(&self) -> BTreeMap<String, DisplayDiagnostics> {
        self.order
            .iter()
            .filter_map(|id| self.states.get(id).map(|s| (id, s)))
            .map(|(id, state)| {
                let (element_count, animated, renderer) = match &state.theme {
                    RuntimeTheme::Studio2 { theme, renderer } => {
                        let layers = theme.doc["layers"].as_array().map(|a| a.as_slice()).unwrap_or(&[]);
                        (layers.len(), layers.iter().filter(|l| l["animation"] != "none").count(), RendererDiagnostics::Studio2(renderer.diagnostics()))
                    }
                    RuntimeTheme::Sensor { theme, renderer } => {
                        (theme.elements.len(), theme.elements.iter().filter(|e| e.animation != "none").count(), RendererDiagnostics::Classic(renderer.diagnostics()))
                    }
                };
                (
                    id.clone(),
                    DisplayDiagnostics {
                        theme_id: state.theme.id().to_string(),
                        output_mode: state.output_mode.clone(),
                        fps: state.fps,
                        render_count: state.render_count,
                        skipped_count: state.skipped_count,
                        error_count: state.error_count,
                        last_error: state.last_error.clone(),
                        history_samples: state.history.values().map(|(s, _)| s.len()).sum(),
                        element_count,
                        animated_elements: animated,
                        resolver_hits: self.resolver_hits,
                        resolver_misses: self.resolver_misses,
                        renderer,
                    },
                )
            })
            .collect()
    }
}

/// `float(resolved.value)` (numbers, booleans and numeric strings).
fn sample_number(v: &SensorScalar) -> Option<f64> {
    match v {
        SensorScalar::Int(i) => Some(*i as f64),
        SensorScalar::Float(f) => Some(*f),
        SensorScalar::Bool(b) => Some(*b as i64 as f64),
        SensorScalar::Text(t) => crate::py::py_float(&serde_json::Value::String(t.clone())),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::sensor::ValueMap;

    #[test]
    fn schedules_like_python() {
        let theme = crate::store::builtin_sensor_themes().iter().find(|t| t.canvas.preset == "0416:5302").unwrap().clone();
        let mut rt = SensorThemeOutputRuntime::with_clock(Box::new(|| 0.0));
        rt.fonts = FontLibrary::bundled_only();
        rt.apply("0416:5302", ThemeInput::Sensor(&theme), None, 10, None, "hardware_monitor", 1.0).unwrap();
        assert!(matches!(rt.apply("0416:5302", ThemeInput::Sensor(&theme), None, 7, None, "hardware_monitor", 1.0), Err(RuntimeError::Fps(7))));
        let mut values = ValueMap::new();
        values.set("cpu.temperature", 50.0);
        let img = rt.render_due("0416:5302", &values, Some(1.0), None).unwrap();
        assert_eq!(img.dimensions(), (1280, 480));
        // next frame at 1.1; 1.02 is too early, 1.086 is inside the 15 % window
        assert!(rt.render_due("0416:5302", &values, Some(1.02), None).is_none());
        assert_eq!(rt.state("0416:5302").unwrap().skipped_count, 1);
        let before = rt.state("0416:5302").unwrap().next_frame_at;
        let _ = rt.render_due("0416:5302", &values, Some(1.086), None);
        assert!((rt.state("0416:5302").unwrap().next_frame_at - (before + 0.1)).abs() < 1e-9);
        assert_eq!(rt.diagnostics()["0416:5302"].fps, 10);
    }
}
