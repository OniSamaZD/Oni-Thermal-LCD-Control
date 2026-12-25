//! `settings.py`: the persisted application settings, read and written in exactly the same
//! `settings.json` format (`%LOCALAPPDATA%\OniThermalLcd\settings.json`) so the Python and Rust
//! versions can replace each other without losing anything.
//!
//! Loading is lenient like the Python store: a missing or malformed field falls back to its default
//! (the Python dataclass accepted any value; here a wrongly typed value becomes the default instead
//! of breaking the whole file), the same normalisations are applied, and a broken file loads as
//! defaults. Keys this version does not know are kept and written back after the known ones.

use std::path::{Path, PathBuf};

use indexmap::IndexMap;
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};

use crate::json_py::dumps_indent2;
use crate::themes::normalize_theme_name;

pub const DEVICE_5408: &str = "0416:5408";
pub const DEVICE_5302: &str = "0416:5302";

/// Per-display, per-profile state (`DisplayProfile`). Field order = Python dataclass order.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct DisplayProfile {
    pub media: String,
    pub fit_mode: String,
    pub rotation: i64,
    pub fps: String,
    pub playing: bool,
    pub pan_x: i64,
    pub pan_y: i64,
    pub zoom: f64,
    pub quality: String,
    pub brightness: i64,
    pub desired_playback_state: String,
    pub output_mode: String,
    pub sensor_template: String,
    pub preview_scale: i64,
    pub media_type: String,
    pub media_by_type: IndexMap<String, String>,
    pub sensor_theme_id: String,
    pub sensor_theme_fps: i64,
    pub theme_overlay_opacity: f64,
}

impl Default for DisplayProfile {
    fn default() -> Self {
        Self {
            media: String::new(), fit_mode: "Fit".into(), rotation: 0, fps: "Auto".into(), playing: false, pan_x: 0, pan_y: 0, zoom: 1.0,
            quality: "Balanced".into(), brightness: 100, desired_playback_state: String::new(), output_mode: "media".into(), sensor_template: String::new(),
            preview_scale: 100, media_type: String::new(), media_by_type: IndexMap::new(), sensor_theme_id: String::new(), sensor_theme_fps: 2, theme_overlay_opacity: 1.0,
        }
    }
}

impl DisplayProfile {
    pub const FIELDS: [&'static str; 19] = ["media", "fit_mode", "rotation", "fps", "playing", "pan_x", "pan_y", "zoom", "quality", "brightness", "desired_playback_state", "output_mode", "sensor_template", "preview_scale", "media_type", "media_by_type", "sensor_theme_id", "sensor_theme_fps", "theme_overlay_opacity"];

    /// Lenient per-field load; "0.2" FPS migrates to "0.1" (retired row), like the Python store.
    pub fn from_value(v: &Value) -> Self {
        let d = Self::default();
        let empty = Map::new();
        let m = v.as_object().unwrap_or(&empty);
        let mut p = Self {
            media: field(m, "media", d.media), fit_mode: field(m, "fit_mode", d.fit_mode), rotation: int_field(m, "rotation", d.rotation),
            fps: field(m, "fps", d.fps), playing: field(m, "playing", d.playing), pan_x: int_field(m, "pan_x", d.pan_x), pan_y: int_field(m, "pan_y", d.pan_y),
            zoom: field(m, "zoom", d.zoom), quality: field(m, "quality", d.quality), brightness: int_field(m, "brightness", d.brightness),
            desired_playback_state: field(m, "desired_playback_state", d.desired_playback_state), output_mode: field(m, "output_mode", d.output_mode),
            sensor_template: field(m, "sensor_template", d.sensor_template), preview_scale: int_field(m, "preview_scale", d.preview_scale),
            media_type: field(m, "media_type", d.media_type), media_by_type: field(m, "media_by_type", d.media_by_type),
            sensor_theme_id: field(m, "sensor_theme_id", d.sensor_theme_id), sensor_theme_fps: int_field(m, "sensor_theme_fps", d.sensor_theme_fps),
            theme_overlay_opacity: field(m, "theme_overlay_opacity", d.theme_overlay_opacity),
        };
        if p.fps.trim() == "0.2" {
            p.fps = "0.1".into();
        }
        p
    }

    pub fn to_value(&self) -> Value {
        let v = serde_json::to_value(self).expect("serializable");
        debug_assert_eq!(v.as_object().unwrap().len(), Self::FIELDS.len());
        v
    }
}

/// `AppSettings`. Field order = Python dataclass order (that is the order written to the file).
#[derive(Debug, Clone, PartialEq)]
pub struct AppSettings {
    pub start_minimized: bool,
    pub close_to_tray: bool,
    pub close_button_behavior: String,
    pub start_with_windows: bool,
    pub minimize_to_tray: bool,
    pub restore_previous_media: bool,
    pub auto_reconnect: bool,
    pub remember_window_position: bool,
    pub default_fps: String,
    pub default_display_mode: String,
    pub stale_frame_dropping: bool,
    pub resume_playback: bool,
    pub hardware_decode: bool,
    pub effects_enabled: bool,
    pub theme_name: String,
    pub classic_layout: bool,
    pub celestial_motion: String,
    pub performance_mode: String,
    pub sensor_interval_ms: i64,
    pub last_media_directory: String,
    pub media_library: Vec<String>,
    pub sensor_favorites: Vec<String>,
    pub recent_sensors: Vec<String>,
    pub sensor_theme_favorites: Vec<String>,
    pub recent_sensor_themes: Vec<String>,
    pub monitor_layouts: Value,
    pub monitor_layout_library: Value,
    pub monitor_theme_bindings: Value,
    pub designer_geometry: Vec<i64>,
    pub window_geometry: Vec<i64>,
    pub window_maximized: bool,
    pub sidebar_expanded: bool,
    pub display_layout: String,
    pub display_order: Vec<String>,
    pub splitter_sizes: Vec<i64>,
    pub preview_scales: IndexMap<String, i64>,
    pub advanced_expanded: IndexMap<String, bool>,
    pub active_profile: String,
    pub display_sync: bool,
    pub unified_sync_view: bool,
    pub link_brightness: bool,
    pub output_modes: IndexMap<String, String>,
    pub monitor_templates: IndexMap<String, String>,
    pub sensor_theme_ids: IndexMap<String, String>,
    pub sensor_theme_fps: IndexMap<String, i64>,
    pub sensor_theme_overlay_opacity: IndexMap<String, f64>,
    pub profiles: IndexMap<String, IndexMap<String, DisplayProfile>>,
    /// Keys from a newer version, written back unchanged after the known keys.
    pub extra: Map<String, Value>,
}

fn two<T: Clone>(a: T, b: T) -> IndexMap<String, T> { IndexMap::from([(DEVICE_5408.to_string(), a), (DEVICE_5302.to_string(), b)]) }

impl Default for AppSettings {
    fn default() -> Self {
        Self {
            start_minimized: false, close_to_tray: true, close_button_behavior: "minimize_to_tray".into(), start_with_windows: false, minimize_to_tray: false,
            restore_previous_media: true, auto_reconnect: true, remember_window_position: true, default_fps: "Auto".into(), default_display_mode: "Fit".into(),
            stale_frame_dropping: true, resume_playback: true, hardware_decode: false, effects_enabled: true, theme_name: "ONI Blue".into(), classic_layout: false,
            celestial_motion: String::new(), performance_mode: "Normal".into(), sensor_interval_ms: 500, last_media_directory: String::new(),
            media_library: vec![], sensor_favorites: vec![], recent_sensors: vec![], sensor_theme_favorites: vec![], recent_sensor_themes: vec![],
            monitor_layouts: json!({}), monitor_layout_library: json!({}), monitor_theme_bindings: json!({}), designer_geometry: vec![], window_geometry: vec![],
            window_maximized: false, sidebar_expanded: true, display_layout: "stacked".into(), display_order: vec![DEVICE_5408.into(), DEVICE_5302.into()],
            splitter_sizes: vec![], preview_scales: two(100, 100), advanced_expanded: IndexMap::new(), active_profile: "Default".into(), display_sync: false,
            unified_sync_view: false, link_brightness: false, output_modes: two("stopped".to_string(), "stopped".to_string()), monitor_templates: IndexMap::new(),
            sensor_theme_ids: IndexMap::new(), sensor_theme_fps: two(2, 2), sensor_theme_overlay_opacity: IndexMap::new(),
            profiles: IndexMap::from([("Default".to_string(), two(DisplayProfile::default(), DisplayProfile::default()))]),
            extra: Map::new(),
        }
    }
}

fn field<T: DeserializeOwned>(m: &Map<String, Value>, key: &str, default: T) -> T {
    m.get(key).and_then(|v| serde_json::from_value(v.clone()).ok()).unwrap_or(default)
}

/// Integers that older builds may have written as floats (e.g. pan 12.0) still load.
fn int_field(m: &Map<String, Value>, key: &str, default: i64) -> i64 {
    match m.get(key) {
        Some(Value::Number(n)) => n.as_i64().or_else(|| n.as_f64().filter(|f| f.is_finite()).map(|f| f.trunc() as i64)).unwrap_or(default),
        Some(Value::Bool(b)) => *b as i64,
        _ => default,
    }
}

fn object_field(m: &Map<String, Value>, key: &str) -> Value {
    match m.get(key) {
        Some(v @ Value::Object(_)) => v.clone(),
        _ => json!({}),
    }
}

impl AppSettings {
    pub const KNOWN_KEYS: [&'static str; 47] = [
        "start_minimized", "close_to_tray", "close_button_behavior", "start_with_windows", "minimize_to_tray", "restore_previous_media", "auto_reconnect",
        "remember_window_position", "default_fps", "default_display_mode", "stale_frame_dropping", "resume_playback", "hardware_decode", "effects_enabled",
        "theme_name", "classic_layout", "celestial_motion", "performance_mode", "sensor_interval_ms", "last_media_directory", "media_library", "sensor_favorites",
        "recent_sensors", "sensor_theme_favorites", "recent_sensor_themes", "monitor_layouts", "monitor_layout_library", "monitor_theme_bindings",
        "designer_geometry", "window_geometry", "window_maximized", "sidebar_expanded", "display_layout", "display_order", "splitter_sizes", "preview_scales",
        "advanced_expanded", "active_profile", "display_sync", "unified_sync_view", "link_brightness", "output_modes", "monitor_templates", "sensor_theme_ids",
        "sensor_theme_fps", "sensor_theme_overlay_opacity", "profiles",
    ];

    /// `SettingsStore._load` on an already-parsed document.
    pub fn from_value(raw: &Value) -> Self {
        let d = Self::default();
        let Some(m) = raw.as_object() else { return d };
        let mut profiles: IndexMap<String, IndexMap<String, DisplayProfile>> = IndexMap::new();
        if let Some(Value::Object(ps)) = m.get("profiles") {
            for (name, devices) in ps {
                let mut map = IndexMap::new();
                if let Value::Object(devs) = devices {
                    for (pid, value) in devs {
                        map.insert(pid.clone(), DisplayProfile::from_value(value));
                    }
                }
                profiles.insert(name.clone(), map);
            }
        }
        let mut s = Self {
            start_minimized: field(m, "start_minimized", d.start_minimized),
            close_to_tray: d.close_to_tray,
            close_button_behavior: d.close_button_behavior.clone(),
            start_with_windows: field(m, "start_with_windows", d.start_with_windows),
            minimize_to_tray: field(m, "minimize_to_tray", d.minimize_to_tray),
            restore_previous_media: field(m, "restore_previous_media", d.restore_previous_media),
            auto_reconnect: field(m, "auto_reconnect", d.auto_reconnect),
            remember_window_position: field(m, "remember_window_position", d.remember_window_position),
            default_fps: field(m, "default_fps", d.default_fps.clone()),
            default_display_mode: field(m, "default_display_mode", d.default_display_mode.clone()),
            stale_frame_dropping: field(m, "stale_frame_dropping", d.stale_frame_dropping),
            resume_playback: field(m, "resume_playback", d.resume_playback),
            hardware_decode: field(m, "hardware_decode", d.hardware_decode),
            effects_enabled: field(m, "effects_enabled", d.effects_enabled),
            theme_name: normalize_theme_name(&field::<String>(m, "theme_name", d.theme_name.clone())).to_string(),
            classic_layout: matches!(m.get("classic_layout"), Some(Value::Bool(true))),
            celestial_motion: field(m, "celestial_motion", d.celestial_motion.clone()),
            performance_mode: field(m, "performance_mode", d.performance_mode.clone()),
            sensor_interval_ms: int_field(m, "sensor_interval_ms", d.sensor_interval_ms),
            last_media_directory: field(m, "last_media_directory", d.last_media_directory.clone()),
            media_library: field(m, "media_library", vec![]),
            sensor_favorites: field(m, "sensor_favorites", vec![]),
            recent_sensors: field(m, "recent_sensors", vec![]),
            sensor_theme_favorites: field(m, "sensor_theme_favorites", vec![]),
            recent_sensor_themes: field(m, "recent_sensor_themes", vec![]),
            monitor_layouts: object_field(m, "monitor_layouts"),
            monitor_layout_library: object_field(m, "monitor_layout_library"),
            monitor_theme_bindings: object_field(m, "monitor_theme_bindings"),
            designer_geometry: field(m, "designer_geometry", vec![]),
            window_geometry: field(m, "window_geometry", vec![]),
            window_maximized: field(m, "window_maximized", d.window_maximized),
            sidebar_expanded: field(m, "sidebar_expanded", d.sidebar_expanded),
            display_layout: field(m, "display_layout", d.display_layout.clone()),
            // Python keeps a present-but-invalid display_order as [] and a missing one as the default.
            display_order: match m.get("display_order") {
                None => d.display_order.clone(),
                Some(v) => serde_json::from_value(v.clone()).unwrap_or_default(),
            },
            splitter_sizes: field(m, "splitter_sizes", vec![]),
            preview_scales: field(m, "preview_scales", d.preview_scales.clone()),
            advanced_expanded: field(m, "advanced_expanded", IndexMap::new()),
            active_profile: field(m, "active_profile", d.active_profile.clone()),
            display_sync: field(m, "display_sync", d.display_sync),
            unified_sync_view: field(m, "unified_sync_view", d.unified_sync_view),
            link_brightness: field(m, "link_brightness", d.link_brightness),
            output_modes: field(m, "output_modes", d.output_modes.clone()),
            monitor_templates: field(m, "monitor_templates", IndexMap::new()),
            sensor_theme_ids: field(m, "sensor_theme_ids", IndexMap::new()),
            sensor_theme_fps: field(m, "sensor_theme_fps", d.sensor_theme_fps.clone()),
            sensor_theme_overlay_opacity: field(m, "sensor_theme_overlay_opacity", IndexMap::new()),
            profiles: if profiles.is_empty() { d.profiles.clone() } else { profiles },
            extra: m.iter().filter(|(k, _)| !Self::KNOWN_KEYS.contains(&k.as_str())).map(|(k, v)| (k.clone(), v.clone())).collect(),
        };
        if !["", "Full Cinematic", "Balanced", "Reduced Motion", "Off"].contains(&s.celestial_motion.as_str()) {
            s.celestial_motion.clear();
        }
        if !["side_by_side", "stacked"].contains(&s.display_layout.as_str()) {
            s.display_layout = "stacked".into();
        }
        // Old builds persisted a false-by-default checkbox even when the user never chose an exit
        // policy, so the explicit preference defaults to tray unless the new key is present.
        let behavior = m.get("close_button_behavior").and_then(Value::as_str).unwrap_or("minimize_to_tray");
        s.close_button_behavior = if behavior == "exit_application" { behavior.into() } else { "minimize_to_tray".into() };
        s.close_to_tray = s.close_button_behavior == "minimize_to_tray";
        if s.default_fps.trim() == "0.2" {
            s.default_fps = "0.1".into();
        }
        s
    }

    /// `asdict(value)` in field order, plus unknown keys.
    pub fn to_value(&self) -> Value {
        let mut m = Map::new();
        macro_rules! put { ($($f:ident),*) => { $( m.insert(stringify!($f).to_string(), serde_json::to_value(&self.$f).expect("serializable")); )* } }
        put!(start_minimized, close_to_tray, close_button_behavior, start_with_windows, minimize_to_tray, restore_previous_media, auto_reconnect,
             remember_window_position, default_fps, default_display_mode, stale_frame_dropping, resume_playback, hardware_decode, effects_enabled, theme_name,
             classic_layout, celestial_motion, performance_mode, sensor_interval_ms, last_media_directory, media_library, sensor_favorites, recent_sensors,
             sensor_theme_favorites, recent_sensor_themes, monitor_layouts, monitor_layout_library, monitor_theme_bindings, designer_geometry, window_geometry,
             window_maximized, sidebar_expanded, display_layout, display_order, splitter_sizes, preview_scales, advanced_expanded, active_profile, display_sync,
             unified_sync_view, link_brightness, output_modes, monitor_templates, sensor_theme_ids, sensor_theme_fps, sensor_theme_overlay_opacity);
        let profiles: Map<String, Value> = self.profiles.iter().map(|(n, devs)| (n.clone(), Value::Object(devs.iter().map(|(pid, p)| (pid.clone(), p.to_value())).collect()))).collect();
        m.insert("profiles".into(), Value::Object(profiles));
        for (k, v) in &self.extra {
            m.entry(k.clone()).or_insert_with(|| v.clone());
        }
        Value::Object(m)
    }

    pub fn to_json(&self) -> String { dumps_indent2(&self.to_value()) }

    /// The exact file text Python writes: `Path.write_text` is text mode, so on Windows every `\n`
    /// becomes `\r\n` (JSON strings never hold a raw newline, so the replacement is safe).
    pub fn to_file_text(&self) -> String { file_newlines(self.to_json(), cfg!(windows)) }

    /// The profile of `device` in the active profile (created from defaults when missing).
    pub fn display_profile(&mut self, device: &str) -> &mut DisplayProfile {
        let active = self.active_profile.clone();
        self.profiles.entry(active).or_default().entry(device.to_string()).or_default()
    }

    pub fn close_behavior(&self) -> CloseBehavior { if self.close_button_behavior == "exit_application" { CloseBehavior::Exit } else { CloseBehavior::MinimizeToTray } }
}

/// What the window's close button does (Settings → "Close button").
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CloseBehavior {
    MinimizeToTray,
    Exit,
}

/// `SettingsStore`: atomic save (write `.tmp`, then replace), defaults on any read/parse error.
#[derive(Debug, Clone)]
pub struct SettingsStore {
    pub path: PathBuf,
}

impl SettingsStore {
    pub fn new(path: impl Into<PathBuf>) -> Self { Self { path: path.into() } }

    /// `%LOCALAPPDATA%\OniThermalLcd\settings.json` (home directory when LOCALAPPDATA is unset;
    /// `ONI_LCD_SETTINGS_DIR` overrides the folder).
    pub fn default_path() -> PathBuf { app_data_dir().join("settings.json") }

    pub fn load(&self) -> AppSettings {
        match std::fs::read_to_string(&self.path) {
            Ok(text) => serde_json::from_str::<Value>(text.trim_start_matches('\u{feff}')).map(|v| AppSettings::from_value(&v)).unwrap_or_default(),
            Err(_) => AppSettings::default(),
        }
    }

    pub fn save(&self, value: &AppSettings) -> std::io::Result<()> {
        if let Some(parent) = self.path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let mut tmp = self.path.clone().into_os_string();
        tmp.push(".tmp");
        let tmp = PathBuf::from(tmp);
        std::fs::write(&tmp, value.to_file_text())?;
        std::fs::rename(&tmp, &self.path)
    }
}

/// `\n` → `\r\n` when `crlf` (Windows text-mode output), unchanged otherwise.
pub fn file_newlines(text: String, crlf: bool) -> String { if crlf { text.replace('\n', "\r\n") } else { text } }

/// First byte offset where `a` and `b` differ (None when equal), with up to 24 bytes of escaped
/// context from each side, for settings-check diagnostics.
pub fn first_difference(a: &str, b: &str) -> Option<(usize, String, String)> {
    let (x, y) = (a.as_bytes(), b.as_bytes());
    let i = x.iter().zip(y).position(|(p, q)| p != q).unwrap_or_else(|| x.len().min(y.len()));
    if i == x.len() && i == y.len() {
        return None;
    }
    let ctx = |s: &[u8]| s[i.min(s.len())..(i + 24).min(s.len())].escape_ascii().to_string();
    Some((i, ctx(x), ctx(y)))
}

/// `%LOCALAPPDATA%\OniThermalLcd` (logs, settings, themes live here).
/// `ONI_LCD_SETTINGS_DIR` replaces the whole folder (safe tests against a copy of real settings).
pub fn app_data_dir() -> PathBuf {
    if let Some(dir) = std::env::var_os("ONI_LCD_SETTINGS_DIR").filter(|d| !d.is_empty()) {
        return PathBuf::from(dir);
    }
    let base = std::env::var_os("LOCALAPPDATA").map(PathBuf::from).or_else(|| std::env::var_os("HOME").map(PathBuf::from)).unwrap_or_else(|| Path::new(".").to_path_buf());
    base.join("OniThermalLcd")
}
