//! Data model and validation for data-driven sensor themes (`sensor_theme.py`).
//!
//! `theme.json` files read and write exactly as in the Python app: the same keys, the same key order
//! (dataclass field order), the same validation messages and limits, the schema-0 migration.

use std::collections::{BTreeSet, HashSet};
use std::sync::LazyLock;

use regex::Regex;
use serde_json::{Map, Value, json};

use crate::py::{is_nonintegral_float, num, py_float, py_int, py_str, truthy};

pub const THEME_FORMAT: &str = "oni-sensor-theme";
pub const SCHEMA_VERSION: i64 = 1;
pub const ENGINE_VERSION: i64 = 3;
pub const ENGINE_METADATA_KEY: &str = "oni_engine";
pub const SUPPORTED_CAPABILITIES: [&str; 8] = ["basic-elements", "graphs", "images", "custom-fonts", "animations", "gradients", "groups", "media-background"];
pub const MEDIA_BACKGROUND_CAPABILITY: &str = "media-background";
pub const MEDIA_BACKGROUND_ENGINE_VERSION: i64 = 3;
pub const MAX_ELEMENTS: usize = 512;
pub const MAX_CANVAS_EDGE: f64 = 8192.0;

pub const DISPLAY_PRESETS: [(&str, (u32, u32)); 4] = [
    ("0416:5408", (1920, 462)),
    ("0416:5302", (1280, 480)),
    ("trofeo_vision_9_16", (1920, 462)),
    ("trofeo_vision_6_86", (1280, 480)),
];

pub fn display_preset(name: &str) -> Option<(u32, u32)> { DISPLAY_PRESETS.iter().find(|(n, _)| *n == name).map(|(_, s)| *s) }

pub const ELEMENT_TYPES: [&str; 19] = [
    "text", "sensor_value", "sensor_label", "sensor_label_value", "value_unit", "image", "icon",
    "progress_bar", "horizontal_bar", "vertical_bar", "ring_gauge",
    "arc_gauge", "line_graph", "area_graph", "progress_indicator", "clock", "date", "fps", "frametime",
];

const TEXT_TYPES: [&str; 9] = ["text", "sensor_value", "sensor_label", "sensor_label_value", "value_unit", "clock", "date", "fps", "frametime"];
const SENSOR_TYPES: [&str; 14] = ["sensor_value", "sensor_label", "sensor_label_value", "value_unit", "fps", "frametime", "progress_bar", "progress_indicator", "horizontal_bar", "vertical_bar", "ring_gauge", "arc_gauge", "line_graph", "area_graph"];
const GAUGE_BAR_TYPES: [&str; 6] = ["progress_bar", "progress_indicator", "horizontal_bar", "vertical_bar", "ring_gauge", "arc_gauge"];

/// Photo, GIF or video stored under media/ and played underneath the sensor layers (engine 3).
pub fn media_background_kind(path: &str) -> &'static str {
    let name = path.rsplit('/').next().unwrap_or(path);
    let suffix = match name.rfind('.') { Some(i) if i > 0 => name[i..].to_lowercase(), _ => return "" };
    match suffix.as_str() {
        ".png" | ".jpg" | ".jpeg" | ".webp" | ".bmp" => "photo",
        ".gif" => "gif",
        ".mp4" | ".m4v" | ".mov" | ".mkv" | ".webm" | ".avi" => "video",
        _ => "",
    }
}

/// Logical binding -> sensor-manager alias.
pub const SUPPORTED_SENSOR_BINDINGS: [(&str, &str); 26] = [
    ("cpu.model", "cpu_model"), ("cpu.temperature", "cpu_temp"), ("cpu.usage", "cpu_usage"), ("cpu.clock", "cpu_clock"),
    ("cpu.package_power", "cpu_power"), ("gpu.model", "gpu_model"), ("gpu.temperature", "gpu_temp"), ("gpu.hotspot", "gpu_hotspot"),
    ("gpu.usage", "gpu_usage"), ("gpu.clock", "gpu_clock"), ("gpu.memory_clock", "gpu_memory_clock"), ("gpu.memory_usage", "vram_usage"),
    ("gpu.memory_used", "vram_used"), ("gpu.memory_total", "vram_total"), ("gpu.power", "gpu_power"), ("gpu.fan_speed", "fan_rpm"),
    ("memory.usage", "ram_usage"), ("memory.total", "ram_total"), ("storage.temperature", "ssd_temp"), ("network.download", "network_download"),
    ("network.upload", "network_upload"), ("game.fps", "fps"), ("game.fps_1_low", "fps_1low"), ("game.frametime", "frametime"),
    ("cooling.fan_speed", "fan_rpm"), ("cooling.pump_speed", "pump_rpm"),
];

pub fn binding_alias(binding: &str) -> Option<&'static str> { SUPPORTED_SENSOR_BINDINGS.iter().find(|(b, _)| *b == binding).map(|(_, a)| *a) }

#[derive(Debug, Clone, PartialEq, Eq, thiserror::Error)]
#[error("{0}")]
pub struct ThemeValidationError(pub String);

pub type Result<T> = std::result::Result<T, ThemeValidationError>;

fn err<T>(msg: impl Into<String>) -> Result<T> { Err(ThemeValidationError(msg.into())) }

static ID_RE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$").unwrap());
static COLOR_RE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$").unwrap());

pub fn valid_id(s: &str) -> bool { ID_RE.is_match(s) }

fn finite(v: &Value, field: &str) -> Result<f64> {
    let f = py_float(v).ok_or_else(|| ThemeValidationError(format!("{field} must be numeric")))?;
    if !f.is_finite() {
        return err(format!("{field} must be finite"));
    }
    Ok(f)
}

fn integer(v: &Value, field: &str) -> Result<i64> {
    if is_nonintegral_float(v) {
        return err(format!("{field} must be an integer"));
    }
    if let Value::String(s) = v {
        // int("5.0") raises in Python
        if s.trim().parse::<i64>().is_err() {
            return err(format!("{field} must be an integer"));
        }
    }
    py_int(v).ok_or_else(|| ThemeValidationError(format!("{field} must be an integer")))
}

/// `_color(value)`: "#RRGGBB", "#RRGGBBAA", "transparent" (or "" when allowed).
pub fn color(v: &Value, field: &str, allow_empty: bool) -> Result<String> {
    let s = py_str(v);
    if allow_empty && s.is_empty() {
        return Ok(s);
    }
    if s == "transparent" || COLOR_RE.is_match(&s) {
        return Ok(s);
    }
    err(format!("{field} must be #RRGGBB, #RRGGBBAA, or transparent"))
}

/// `_safe_member`: a relative POSIX path inside the theme folder, starting with `prefix`.
pub fn safe_member(value: &str, prefix: &str) -> Result<String> {
    if value.is_empty() {
        return Ok(String::new());
    }
    let parts: Vec<&str> = value.split('/').collect();
    if value.starts_with('/') || parts.contains(&"..") || value.contains('\\') || !value.starts_with(prefix) {
        return err(format!("unsafe theme resource path: {value}"));
    }
    Ok(value.to_string())
}

fn as_str<'a>(v: &'a Value, field: &str) -> Result<&'a str> {
    v.as_str().ok_or_else(|| ThemeValidationError(format!("{field} must be a string")))
}

// ---------------------------------------------------------------------------------------------- canvas

#[derive(Debug, Clone, PartialEq)]
pub struct ThemeCanvas {
    pub width: u32,
    pub height: u32,
    pub preset: String,
    pub scale_mode: String,
}

impl ThemeCanvas {
    pub fn new(width: i64, height: i64, preset: &str, scale_mode: &str) -> Result<Self> {
        if !(1..=MAX_CANVAS_EDGE as i64).contains(&width) || !(1..=MAX_CANVAS_EDGE as i64).contains(&height) {
            return err("canvas dimensions are outside supported limits");
        }
        if !matches!(scale_mode, "contain" | "cover" | "stretch") {
            return err("canvas scale_mode must be contain, cover, or stretch");
        }
        if preset != "custom" && display_preset(preset).is_none() {
            return err(format!("unknown display preset: {preset}"));
        }
        if let Some(size) = display_preset(preset) {
            if (width as u32, height as u32) != size {
                return err("canvas dimensions do not match its display preset");
            }
        }
        Ok(Self { width: width as u32, height: height as u32, preset: preset.into(), scale_mode: scale_mode.into() })
    }

    pub fn preset(preset: &str) -> Result<Self> {
        let (w, h) = display_preset(preset).ok_or_else(|| ThemeValidationError(format!("unknown display preset: {preset}")))?;
        Self::new(w as i64, h as i64, preset, "contain")
    }

    pub fn from_value(raw: &Value) -> Result<Self> {
        let obj = raw.as_object().ok_or_else(|| ThemeValidationError("canvas must be an object".into()))?;
        let unknown: BTreeSet<&str> = obj.keys().map(String::as_str).filter(|k| !["width", "height", "preset", "scale_mode"].contains(k)).collect();
        if !unknown.is_empty() {
            return err(format!("unknown canvas properties: {}", unknown.into_iter().collect::<Vec<_>>().join(", ")));
        }
        let preset = obj.get("preset").map(py_str).unwrap_or_else(|| "custom".into());
        let preset_size = display_preset(&preset);
        let width = obj.get("width").cloned().or_else(|| preset_size.map(|s| json!(s.0)));
        let height = obj.get("height").cloned().or_else(|| preset_size.map(|s| json!(s.1)));
        let (Some(width), Some(height)) = (width, height) else { return err("custom canvas requires width and height") };
        let scale_mode = obj.get("scale_mode").map(py_str).unwrap_or_else(|| "contain".into());
        Self::new(integer(&width, "canvas width")?, integer(&height, "canvas height")?, &preset, &scale_mode)
    }

    pub fn to_value(&self) -> Value { json!({"width": self.width, "height": self.height, "preset": self.preset, "scale_mode": self.scale_mode}) }
}

// ---------------------------------------------------------------------------------------------- element

/// One theme element. All fields exist on every element; `to_value` writes only those applicable to its type.
#[derive(Debug, Clone, PartialEq)]
pub struct ThemeElement {
    pub id: String,
    pub name: String,
    pub r#type: String,
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: f64,
    pub rotation: f64,
    pub opacity: f64,
    pub visible: bool,
    pub locked: bool,
    pub z_index: i64,

    pub text: String,
    pub font_family: String,
    pub font_file: String,
    pub font_size: f64,
    pub font_weight: i64,
    pub italic: bool,
    pub alignment: String,
    pub vertical_alignment: String,
    pub letter_spacing: f64,
    pub text_color: String,
    pub padding: f64,
    pub text_outline_color: String,
    pub text_outline_width: f64,

    pub foreground_color: String,
    pub background_color: String,
    pub border_color: String,
    pub border_width: f64,
    pub corner_radius: f64,
    pub shadow: bool,
    pub shadow_color: String,
    pub shadow_offset_x: f64,
    pub shadow_offset_y: f64,
    pub shadow_blur: f64,
    pub glow: bool,
    pub glow_color: String,
    pub glow_strength: f64,
    pub animation: String,
    pub animation_duration: f64,
    pub group_id: String,
    pub fill_gradient: Vec<String>,

    pub sensor_binding: String,
    pub unit: String,
    pub decimal_precision: i64,
    pub prefix: String,
    pub suffix: String,
    pub minimum: f64,
    pub maximum: f64,
    pub warning_threshold: Option<f64>,
    pub critical_threshold: Option<f64>,
    pub unavailable_text: String,

    pub thickness: f64,
    pub start_angle: f64,
    pub end_angle: f64,
    pub direction: String,
    pub track_color: String,
    pub value_color: String,
    pub warning_color: String,
    pub critical_color: String,

    pub history_duration: f64,
    pub line_width: f64,
    pub fill: bool,
    pub fill_color: String,
    pub smoothing: bool,
    pub automatic_scale: bool,
    pub scale_min: f64,
    pub scale_max: f64,

    pub asset: String,
    pub image_fit: String,
    pub crop: Vec<f64>,
    pub time_format: String,
    pub date_format: String,
}

/// Field names in dataclass order (serialization order).
pub const ELEMENT_FIELDS: [&str; 73] = [
    "id", "name", "type", "x", "y", "width", "height", "rotation", "opacity", "visible", "locked", "z_index",
    "text", "font_family", "font_file", "font_size", "font_weight", "italic", "alignment", "vertical_alignment", "letter_spacing", "text_color", "padding", "text_outline_color", "text_outline_width",
    "foreground_color", "background_color", "border_color", "border_width", "corner_radius", "shadow", "shadow_color", "shadow_offset_x", "shadow_offset_y", "shadow_blur", "glow", "glow_color", "glow_strength", "animation", "animation_duration", "group_id", "fill_gradient",
    "sensor_binding", "unit", "decimal_precision", "prefix", "suffix", "minimum", "maximum", "warning_threshold", "critical_threshold", "unavailable_text",
    "thickness", "start_angle", "end_angle", "direction", "track_color", "value_color", "warning_color", "critical_color",
    "history_duration", "line_width", "fill", "fill_color", "smoothing", "automatic_scale", "scale_min", "scale_max",
    "asset", "image_fit", "crop", "time_format", "date_format",
];

const COMMON_FIELDS: [&str; 29] = [
    "id", "name", "type", "x", "y", "width", "height", "rotation", "opacity", "visible", "locked", "z_index",
    "foreground_color", "background_color", "border_color", "border_width", "corner_radius",
    "shadow", "shadow_color", "shadow_offset_x", "shadow_offset_y", "shadow_blur",
    "glow", "glow_color", "glow_strength", "animation", "animation_duration", "group_id", "fill_gradient",
];
const TYPOGRAPHY_FIELDS: [&str; 13] = ["text", "font_family", "font_file", "font_size", "font_weight", "italic", "alignment", "vertical_alignment", "letter_spacing", "text_color", "padding", "text_outline_color", "text_outline_width"];
const SENSOR_FIELDS: [&str; 13] = ["sensor_binding", "unit", "decimal_precision", "prefix", "suffix", "minimum", "maximum", "warning_threshold", "critical_threshold", "unavailable_text", "value_color", "warning_color", "critical_color"];
const GAUGE_BAR_FIELDS: [&str; 5] = ["thickness", "start_angle", "end_angle", "direction", "track_color"];
const GRAPH_FIELDS: [&str; 8] = ["history_duration", "line_width", "fill", "fill_color", "smoothing", "automatic_scale", "scale_min", "scale_max"];
const IMAGE_FIELDS: [&str; 3] = ["asset", "image_fit", "crop"];

/// The editable schema fields applicable to an element type (`applicable_element_fields`).
pub fn applicable_element_fields(element_type: &str) -> Result<HashSet<&'static str>> {
    if !ELEMENT_TYPES.contains(&element_type) {
        return err(format!("unsupported element type: {element_type}"));
    }
    let mut allowed: HashSet<&'static str> = COMMON_FIELDS.iter().copied().collect();
    if TEXT_TYPES.contains(&element_type) {
        allowed.extend(TYPOGRAPHY_FIELDS);
    }
    if SENSOR_TYPES.contains(&element_type) {
        allowed.extend(SENSOR_FIELDS);
    }
    if GAUGE_BAR_TYPES.contains(&element_type) {
        allowed.extend(GAUGE_BAR_FIELDS);
    }
    if matches!(element_type, "line_graph" | "area_graph") {
        allowed.extend(GRAPH_FIELDS);
    }
    if matches!(element_type, "image" | "icon") {
        allowed.extend(IMAGE_FIELDS);
    }
    if element_type == "clock" {
        allowed.insert("time_format");
    }
    if element_type == "date" {
        allowed.insert("date_format");
    }
    Ok(allowed)
}

fn default_element_value(field: &str) -> Value {
    match field {
        "rotation" => json!(0.0), "opacity" => json!(1.0), "visible" => json!(true), "locked" => json!(false), "z_index" => json!(0),
        "text" => json!(""), "font_family" => json!("Segoe UI"), "font_file" => json!(""), "font_size" => json!(32.0), "font_weight" => json!(400),
        "italic" => json!(false), "alignment" => json!("left"), "vertical_alignment" => json!("middle"), "letter_spacing" => json!(0.0),
        "text_color" => json!("#F2F6FF"), "padding" => json!(0.0), "text_outline_color" => json!("transparent"), "text_outline_width" => json!(0.0),
        "foreground_color" => json!("#2BC8FF"), "background_color" => json!("transparent"), "border_color" => json!("transparent"),
        "border_width" => json!(0.0), "corner_radius" => json!(0.0), "shadow" => json!(false), "shadow_color" => json!("#00000080"),
        "shadow_offset_x" => json!(3.0), "shadow_offset_y" => json!(3.0), "shadow_blur" => json!(4.0), "glow" => json!(false),
        "glow_color" => json!("#2BC8FF80"), "glow_strength" => json!(6.0), "animation" => json!("none"), "animation_duration" => json!(0.5),
        "group_id" => json!(""), "fill_gradient" => json!([]),
        "sensor_binding" => json!(""), "unit" => json!(""), "decimal_precision" => json!(1), "prefix" => json!(""), "suffix" => json!(""),
        "minimum" => json!(0.0), "maximum" => json!(100.0), "warning_threshold" => Value::Null, "critical_threshold" => Value::Null,
        "unavailable_text" => json!("--"),
        "thickness" => json!(12.0), "start_angle" => json!(135.0), "end_angle" => json!(405.0), "direction" => json!("clockwise"),
        "track_color" => json!("#173047"), "value_color" => json!("#2BC8FF"), "warning_color" => json!("#FFB020"), "critical_color" => json!("#FF4D5A"),
        "history_duration" => json!(60.0), "line_width" => json!(3.0), "fill" => json!(false), "fill_color" => json!("#2BC8FF30"),
        "smoothing" => json!(false), "automatic_scale" => json!(false), "scale_min" => json!(0.0), "scale_max" => json!(100.0),
        "asset" => json!(""), "image_fit" => json!("contain"), "crop" => json!([0.0, 0.0, 1.0, 1.0]),
        "time_format" => json!("%H:%M"), "date_format" => json!("%A, %d %B"),
        _ => Value::Null,
    }
}

impl ThemeElement {
    /// `ThemeElement.from_dict` with full `__post_init__` validation.
    pub fn from_value(raw: &Value) -> Result<Self> {
        let obj = raw.as_object().ok_or_else(|| ThemeValidationError("theme element must be an object".into()))?;
        let unknown: BTreeSet<&str> = obj.keys().map(String::as_str).filter(|k| !ELEMENT_FIELDS.contains(k)).collect();
        if !unknown.is_empty() {
            return err(format!("unknown element properties: {}", unknown.into_iter().collect::<Vec<_>>().join(", ")));
        }
        for required in ["id", "name", "type", "x", "y", "width", "height"] {
            if !obj.contains_key(required) {
                return err(format!("element is missing a required property: ThemeElement.__init__() missing 1 required positional argument: '{required}'"));
            }
        }
        let get = |k: &str| obj.get(k).cloned().unwrap_or_else(|| default_element_value(k));
        let (id, name, kind) = (get("id"), get("name"), get("type"));
        let (Some(id), Some(name), Some(kind)) = (id.as_str(), name.as_str(), kind.as_str()) else {
            return err("element id, name, and type must be strings");
        };
        if !valid_id(id) {
            return err("element id must be a stable 1-64 character identifier");
        }
        if name.is_empty() || name.chars().count() > 128 {
            return err("element name is required and must be at most 128 characters");
        }
        if !ELEMENT_TYPES.contains(&kind) {
            return err(format!("unsupported element type: {kind}"));
        }
        let f = |k: &str| finite(&get(k), k);
        let mut e = ThemeElement {
            id: id.into(), name: name.into(), r#type: kind.into(),
            x: f("x")?, y: f("y")?, width: f("width")?, height: f("height")?, rotation: f("rotation")?, opacity: f("opacity")?,
            visible: false, locked: false, z_index: 0,
            text: String::new(), font_family: String::new(), font_file: String::new(), font_size: f("font_size")?, font_weight: 400,
            italic: false, alignment: String::new(), vertical_alignment: String::new(), letter_spacing: f("letter_spacing")?,
            text_color: String::new(), padding: f("padding")?, text_outline_color: String::new(), text_outline_width: f("text_outline_width")?,
            foreground_color: String::new(), background_color: String::new(), border_color: String::new(), border_width: f("border_width")?,
            corner_radius: f("corner_radius")?, shadow: false, shadow_color: String::new(), shadow_offset_x: f("shadow_offset_x")?,
            shadow_offset_y: f("shadow_offset_y")?, shadow_blur: f("shadow_blur")?, glow: false, glow_color: String::new(),
            glow_strength: f("glow_strength")?, animation: String::new(), animation_duration: f("animation_duration")?, group_id: String::new(),
            fill_gradient: Vec::new(), sensor_binding: String::new(), unit: String::new(), decimal_precision: 1, prefix: String::new(),
            suffix: String::new(), minimum: f("minimum")?, maximum: f("maximum")?, warning_threshold: None, critical_threshold: None,
            unavailable_text: String::new(), thickness: f("thickness")?, start_angle: f("start_angle")?, end_angle: f("end_angle")?,
            direction: String::new(), track_color: String::new(), value_color: String::new(), warning_color: String::new(),
            critical_color: String::new(), history_duration: f("history_duration")?, line_width: f("line_width")?, fill: false,
            fill_color: String::new(), smoothing: false, automatic_scale: false, scale_min: f("scale_min")?, scale_max: f("scale_max")?,
            asset: String::new(), image_fit: String::new(), crop: Vec::new(), time_format: String::new(), date_format: String::new(),
        };
        if e.width <= 0.0 || e.height <= 0.0 || e.width > MAX_CANVAS_EDGE || e.height > MAX_CANVAS_EDGE {
            return err("element dimensions must be positive and bounded");
        }
        if !(-MAX_CANVAS_EDGE..=MAX_CANVAS_EDGE).contains(&e.x) || !(-MAX_CANVAS_EDGE..=MAX_CANVAS_EDGE).contains(&e.y) {
            return err("element position is outside supported limits");
        }
        if !(0.0..=1.0).contains(&e.opacity) {
            return err("opacity must be between 0 and 1");
        }
        if e.padding < 0.0 || e.text_outline_width < 0.0 {
            return err("padding and text outline width cannot be negative");
        }
        e.font_weight = integer(&get("font_weight"), "font_weight")?;
        if !(1.0..=512.0).contains(&e.font_size) || !(100..=900).contains(&e.font_weight) {
            return err("font size or weight is outside supported limits");
        }
        e.z_index = integer(&get("z_index"), "z_index")?;
        if !(-1_000_000..=1_000_000).contains(&e.z_index) {
            return err("z_index is outside supported limits");
        }
        e.decimal_precision = integer(&get("decimal_precision"), "decimal_precision")?;
        if !(0..=8).contains(&e.decimal_precision) {
            return err("decimal_precision must be between 0 and 8");
        }
        if e.maximum <= e.minimum || e.scale_max <= e.scale_min {
            return err("maximum values must be greater than minimum values");
        }
        for (key, slot) in [("warning_threshold", &mut e.warning_threshold), ("critical_threshold", &mut e.critical_threshold)] {
            let v = get(key);
            if !v.is_null() {
                *slot = Some(finite(&v, key)?);
            }
        }
        let s = |k: &str| -> Result<String> { Ok(py_str(&get(k))) };
        e.alignment = s("alignment")?;
        if !matches!(e.alignment.as_str(), "left" | "center" | "right") || !get("alignment").is_string() {
            return err("invalid text alignment");
        }
        e.vertical_alignment = s("vertical_alignment")?;
        if !matches!(e.vertical_alignment.as_str(), "top" | "middle" | "bottom") || !get("vertical_alignment").is_string() {
            return err("invalid vertical text alignment");
        }
        e.direction = s("direction")?;
        if !matches!(e.direction.as_str(), "clockwise" | "counterclockwise" | "left_to_right" | "right_to_left" | "bottom_to_top" | "top_to_bottom") || !get("direction").is_string() {
            return err("invalid gauge/bar direction");
        }
        e.image_fit = s("image_fit")?;
        if !matches!(e.image_fit.as_str(), "contain" | "cover" | "stretch" | "crop") || !get("image_fit").is_string() {
            return err("invalid image_fit");
        }
        let animation = get("animation");
        e.animation = py_str(&animation);
        if !animation.is_string() || !matches!(e.animation.as_str(), "none" | "smooth" | "fade" | "pulse") || !(0.05..=10.0).contains(&e.animation_duration) {
            return err("invalid animation configuration");
        }
        let group = get("group_id");
        if truthy(&group) {
            match group.as_str() {
                Some(g) if valid_id(g) => e.group_id = g.to_string(),
                _ => return err("group_id must be a stable identifier"),
            }
        }
        let gradient = get("fill_gradient");
        let Some(list) = gradient.as_array().filter(|l| matches!(l.len(), 0 | 2 | 3 | 4)) else {
            return err("fill_gradient must be empty or contain 2-4 colors");
        };
        e.fill_gradient = list.iter().map(|c| color(c, "fill_gradient", false)).collect::<Result<_>>()?;
        for key in ["visible", "locked", "italic", "shadow", "glow", "fill", "smoothing", "automatic_scale"] {
            let Some(b) = get(key).as_bool() else { return err(format!("{key} must be true or false")) };
            match key {
                "visible" => e.visible = b, "locked" => e.locked = b, "italic" => e.italic = b, "shadow" => e.shadow = b,
                "glow" => e.glow = b, "fill" => e.fill = b, "smoothing" => e.smoothing = b, _ => e.automatic_scale = b,
            }
        }
        for key in ["text", "font_family", "font_file", "sensor_binding", "unit", "prefix", "suffix", "unavailable_text", "asset", "time_format", "date_format"] {
            let v = as_str(&get(key), key)?.to_string();
            match key {
                "text" => e.text = v, "font_family" => e.font_family = v, "font_file" => e.font_file = v, "sensor_binding" => e.sensor_binding = v,
                "unit" => e.unit = v, "prefix" => e.prefix = v, "suffix" => e.suffix = v, "unavailable_text" => e.unavailable_text = v,
                "asset" => e.asset = v, "time_format" => e.time_format = v, _ => e.date_format = v,
            }
        }
        let crop = get("crop");
        let Some(items) = crop.as_array().filter(|l| l.len() == 4) else { return err("crop must contain four normalized values") };
        let mut values = Vec::with_capacity(4);
        for item in items {
            let v = finite(item, "crop")?;
            if !(0.0..=1.0).contains(&v) {
                return err("crop must contain four normalized values");
            }
            values.push(v);
        }
        if values[2] <= values[0] || values[3] <= values[1] {
            return err("crop right/bottom must exceed left/top");
        }
        e.crop = values;
        for key in ["text_color", "text_outline_color", "foreground_color", "background_color", "border_color", "shadow_color", "glow_color", "track_color", "value_color", "warning_color", "critical_color", "fill_color"] {
            let v = color(&get(key), key, true)?;
            match key {
                "text_color" => e.text_color = v, "text_outline_color" => e.text_outline_color = v, "foreground_color" => e.foreground_color = v,
                "background_color" => e.background_color = v, "border_color" => e.border_color = v, "shadow_color" => e.shadow_color = v,
                "glow_color" => e.glow_color = v, "track_color" => e.track_color = v, "value_color" => e.value_color = v,
                "warning_color" => e.warning_color = v, "critical_color" => e.critical_color = v, _ => e.fill_color = v,
            }
        }
        e.asset = safe_member(&e.asset, "assets/")?;
        e.font_file = safe_member(&e.font_file, "fonts/")?;
        if SENSOR_TYPES.contains(&kind) && e.sensor_binding.is_empty() {
            return err(format!("{kind} requires sensor_binding"));
        }
        if matches!(kind, "image" | "icon") && e.asset.is_empty() {
            return err(format!("{kind} requires an asset"));
        }
        Ok(e)
    }

    /// Value of one field as JSON (Python attribute value).
    pub fn field_value(&self, field: &str) -> Value {
        match field {
            "id" => json!(self.id), "name" => json!(self.name), "type" => json!(self.r#type),
            "x" => num(self.x), "y" => num(self.y), "width" => num(self.width), "height" => num(self.height),
            "rotation" => num(self.rotation), "opacity" => num(self.opacity), "visible" => json!(self.visible), "locked" => json!(self.locked),
            "z_index" => json!(self.z_index), "text" => json!(self.text), "font_family" => json!(self.font_family), "font_file" => json!(self.font_file),
            "font_size" => num(self.font_size), "font_weight" => json!(self.font_weight), "italic" => json!(self.italic),
            "alignment" => json!(self.alignment), "vertical_alignment" => json!(self.vertical_alignment), "letter_spacing" => num(self.letter_spacing),
            "text_color" => json!(self.text_color), "padding" => num(self.padding), "text_outline_color" => json!(self.text_outline_color),
            "text_outline_width" => num(self.text_outline_width), "foreground_color" => json!(self.foreground_color),
            "background_color" => json!(self.background_color), "border_color" => json!(self.border_color), "border_width" => num(self.border_width),
            "corner_radius" => num(self.corner_radius), "shadow" => json!(self.shadow), "shadow_color" => json!(self.shadow_color),
            "shadow_offset_x" => num(self.shadow_offset_x), "shadow_offset_y" => num(self.shadow_offset_y), "shadow_blur" => num(self.shadow_blur),
            "glow" => json!(self.glow), "glow_color" => json!(self.glow_color), "glow_strength" => num(self.glow_strength),
            "animation" => json!(self.animation), "animation_duration" => num(self.animation_duration), "group_id" => json!(self.group_id),
            "fill_gradient" => json!(self.fill_gradient), "sensor_binding" => json!(self.sensor_binding), "unit" => json!(self.unit),
            "decimal_precision" => json!(self.decimal_precision), "prefix" => json!(self.prefix), "suffix" => json!(self.suffix),
            "minimum" => num(self.minimum), "maximum" => num(self.maximum),
            "warning_threshold" => self.warning_threshold.map(num).unwrap_or(Value::Null),
            "critical_threshold" => self.critical_threshold.map(num).unwrap_or(Value::Null),
            "unavailable_text" => json!(self.unavailable_text), "thickness" => num(self.thickness), "start_angle" => num(self.start_angle),
            "end_angle" => num(self.end_angle), "direction" => json!(self.direction), "track_color" => json!(self.track_color),
            "value_color" => json!(self.value_color), "warning_color" => json!(self.warning_color), "critical_color" => json!(self.critical_color),
            "history_duration" => num(self.history_duration), "line_width" => num(self.line_width), "fill" => json!(self.fill),
            "fill_color" => json!(self.fill_color), "smoothing" => json!(self.smoothing), "automatic_scale" => json!(self.automatic_scale),
            "scale_min" => num(self.scale_min), "scale_max" => num(self.scale_max), "asset" => json!(self.asset), "image_fit" => json!(self.image_fit),
            "crop" => Value::Array(self.crop.iter().map(|c| num(*c)).collect()), "time_format" => json!(self.time_format),
            "date_format" => json!(self.date_format),
            _ => Value::Null,
        }
    }

    /// Serialize only properties applicable to this element type (`to_dict`).
    pub fn to_value(&self) -> Value {
        let allowed = applicable_element_fields(&self.r#type).expect("validated type");
        let mut out = Map::new();
        for field in ELEMENT_FIELDS {
            if allowed.contains(field) {
                out.insert(field.to_string(), self.field_value(field));
            }
        }
        Value::Object(out)
    }

    /// Build from keyword values on top of defaults (like the Python constructor with keyword arguments).
    pub fn with(id: &str, name: &str, kind: &str, x: f64, y: f64, width: f64, height: f64, values: Value) -> Result<Self> {
        let mut raw = json!({"id": id, "name": name, "type": kind, "x": x, "y": y, "width": width, "height": height});
        if let (Some(map), Some(extra)) = (raw.as_object_mut(), values.as_object()) {
            for (k, v) in extra {
                map.insert(k.clone(), v.clone());
            }
        }
        Self::from_value(&raw)
    }
}

// ---------------------------------------------------------------------------------------------- theme

#[derive(Debug, Clone, PartialEq)]
pub struct SensorTheme {
    pub id: String,
    pub name: String,
    pub canvas: ThemeCanvas,
    pub elements: Vec<ThemeElement>,
    pub description: String,
    pub author: String,
    pub background_color: String,
    pub background_asset: String,
    pub background_fit: String,
    pub background_opacity: f64,
    pub background_locked: bool,
    pub background_gradient: Vec<String>,
    pub background_media: String,
    pub background_media_loop: bool,
    pub schema_version: i64,
    pub format: String,
    pub metadata: Map<String, Value>,
}

const THEME_FIELDS: [&str; 17] = ["id", "name", "canvas", "elements", "description", "author", "background_color", "background_asset", "background_fit", "background_opacity", "background_locked", "background_gradient", "background_media", "background_media_loop", "schema_version", "format", "metadata"];

impl SensorTheme {
    /// A new empty theme (what `SensorThemeStore.create` builds).
    pub fn new(id: &str, name: &str, canvas: ThemeCanvas) -> Result<Self> {
        let mut raw = Map::new();
        raw.insert("id".into(), json!(id));
        raw.insert("name".into(), json!(name));
        raw.insert("canvas".into(), canvas.to_value());
        Self::from_value(&Value::Object(raw))
    }

    /// `SensorTheme.from_dict`: migrate, then validate.
    pub fn from_value(raw: &Value) -> Result<Self> {
        let migrated = migrate_theme_value(raw)?;
        let obj = migrated.as_object().expect("migrated object");
        let unknown: BTreeSet<&str> = obj.keys().map(String::as_str).filter(|k| !THEME_FIELDS.contains(k)).collect();
        if !unknown.is_empty() {
            return err(format!("unknown theme properties: {}", unknown.into_iter().collect::<Vec<_>>().join(", ")));
        }
        for required in ["id", "name"] {
            if !obj.contains_key(required) {
                return err(format!("theme is missing a required property: SensorTheme.__init__() missing 1 required positional argument: '{required}'"));
            }
        }
        let canvas = ThemeCanvas::from_value(obj.get("canvas").unwrap_or(&json!({})))?;
        let elements = match obj.get("elements") {
            None => Vec::new(),
            Some(Value::Array(items)) => items.iter().map(ThemeElement::from_value).collect::<Result<Vec<_>>>()?,
            Some(_) => return err("theme element must be an object"),
        };
        let get = |k: &str, default: Value| obj.get(k).cloned().unwrap_or(default);
        let (id, name) = (get("id", Value::Null), get("name", Value::Null));
        let (Some(id), Some(name)) = (id.as_str(), name.as_str()) else { return err("theme id and name must be strings") };
        let schema_version = integer(&get("schema_version", json!(SCHEMA_VERSION)), "schema_version")?;
        let format = py_str(&get("format", json!(THEME_FORMAT)));
        if format != THEME_FORMAT || schema_version != SCHEMA_VERSION {
            return err("unsupported sensor theme format/version");
        }
        if !valid_id(id) {
            return err("theme id must be a stable 1-64 character identifier");
        }
        if name.is_empty() || name.chars().count() > 128 {
            return err("theme name is required and must be at most 128 characters");
        }
        if elements.len() > MAX_ELEMENTS {
            return err("theme contains too many elements");
        }
        let mut seen = HashSet::new();
        let mut duplicates = BTreeSet::new();
        for e in &elements {
            if !seen.insert(e.id.as_str()) {
                duplicates.insert(e.id.clone());
            }
        }
        if !duplicates.is_empty() {
            return err(format!("duplicate element ids: {}", duplicates.into_iter().collect::<Vec<_>>().join(", ")));
        }
        let background_color = color(&get("background_color", json!("#03070D")), "background_color", false)?;
        let background_asset = safe_member(&py_str(&get("background_asset", json!(""))), "assets/")?;
        let background_fit = py_str(&get("background_fit", json!("cover")));
        if !matches!(background_fit.as_str(), "contain" | "cover" | "stretch" | "center" | "native") || !get("background_fit", json!("cover")).is_string() {
            return err("background_fit must be contain, cover, stretch, center, or native");
        }
        let background_opacity = finite(&get("background_opacity", json!(1.0)), "background_opacity")?;
        if !(0.0..=1.0).contains(&background_opacity) {
            return err("background_opacity must be between 0 and 1");
        }
        let background_locked = truthy(&get("background_locked", json!(true)));
        let gradient = get("background_gradient", json!([]));
        let Some(list) = gradient.as_array().filter(|l| matches!(l.len(), 0 | 2 | 3 | 4)) else {
            return err("background_gradient must be empty or contain 2-4 colors");
        };
        let background_gradient = list.iter().map(|c| color(c, "background_gradient", false)).collect::<Result<Vec<_>>>()?;
        let media_raw = get("background_media", json!(""));
        let media_text = if truthy(&media_raw) { py_str(&media_raw) } else { String::new() };
        let background_media = safe_member(&media_text, "media/")?;
        if !background_media.is_empty() && media_background_kind(&background_media).is_empty() {
            return err("background_media must be a photo, GIF or video file");
        }
        let background_media_loop = truthy(&get("background_media_loop", json!(true)));
        let (description, author) = (get("description", json!("")), get("author", json!("")));
        let (Some(description), Some(author)) = (description.as_str(), author.as_str()) else {
            return err("theme description and author must be strings");
        };
        let metadata = match get("metadata", json!({})) {
            Value::Object(m) => m,
            _ => return err("metadata must be an object"),
        };
        if let Some(engine) = metadata.get(ENGINE_METADATA_KEY) {
            let Some(engine) = engine.as_object() else { return err("oni_engine metadata must be an object") };
            let minimum = engine.get("minimum_version").cloned().unwrap_or(json!(1));
            let capabilities = engine.get("capabilities").cloned().unwrap_or(json!([]));
            let minimum = match minimum { Value::Number(ref n) if n.is_i64() || n.is_u64() => n.as_i64().unwrap_or(i64::MAX), Value::Bool(b) => b as i64, _ => return err("minimum engine version must be a positive integer") };
            if minimum < 1 {
                return err("minimum engine version must be a positive integer");
            }
            if minimum > ENGINE_VERSION {
                return err("theme requires a newer Sensor Theme engine");
            }
            let ok = capabilities.as_array().is_some_and(|items| items.iter().all(|i| i.as_str().is_some_and(|s| SUPPORTED_CAPABILITIES.contains(&s))));
            if !ok {
                return err("theme contains unsupported engine capabilities");
            }
        }
        Ok(SensorTheme {
            id: id.into(), name: name.into(), canvas, elements, description: description.into(), author: author.into(),
            background_color, background_asset, background_fit, background_opacity, background_locked, background_gradient,
            background_media, background_media_loop, schema_version, format, metadata,
        })
    }

    /// `to_dict` in the Python key order; media keys only when a media background is set.
    pub fn to_value(&self) -> Value {
        let mut out = Map::new();
        out.insert("id".into(), json!(self.id));
        out.insert("name".into(), json!(self.name));
        out.insert("canvas".into(), self.canvas.to_value());
        out.insert("elements".into(), Value::Array(self.elements.iter().map(ThemeElement::to_value).collect()));
        out.insert("description".into(), json!(self.description));
        out.insert("author".into(), json!(self.author));
        out.insert("background_color".into(), json!(self.background_color));
        out.insert("background_asset".into(), json!(self.background_asset));
        out.insert("background_fit".into(), json!(self.background_fit));
        out.insert("background_opacity".into(), num(self.background_opacity));
        out.insert("background_locked".into(), json!(self.background_locked));
        out.insert("background_gradient".into(), json!(self.background_gradient));
        out.insert("schema_version".into(), json!(self.schema_version));
        out.insert("format".into(), json!(self.format));
        out.insert("metadata".into(), Value::Object(self.metadata.clone()));
        if !self.background_media.is_empty() {
            out.insert("background_media".into(), json!(self.background_media));
            out.insert("background_media_loop".into(), json!(self.background_media_loop));
        }
        Value::Object(out)
    }

    /// Re-validate after in-place edits (the Python document reconstructs from `to_dict` after every mutation).
    pub fn revalidated(&self) -> Result<Self> { Self::from_value(&self.to_value()) }

    /// Elements sorted by z (stable, like Python's `sorted`).
    pub fn ordered_elements(&self) -> Vec<&ThemeElement> {
        let mut items: Vec<&ThemeElement> = self.elements.iter().collect();
        items.sort_by_key(|e| e.z_index);
        items
    }

    /// Resources this theme references (assets, fonts, media).
    pub fn references(&self) -> BTreeSet<String> {
        let mut refs: BTreeSet<String> = self.elements.iter().flat_map(|e| [e.asset.clone(), e.font_file.clone()]).filter(|r| !r.is_empty()).collect();
        if !self.background_asset.is_empty() {
            refs.insert(self.background_asset.clone());
        }
        if !self.background_media.is_empty() {
            refs.insert(self.background_media.clone());
        }
        refs
    }

    /// `json.dumps(theme.to_dict(), indent=2, ensure_ascii=False)`.
    pub fn to_json_pretty(&self) -> String { python_json_pretty(&self.to_value(), 2) }
}

/// `migrate_theme_dict`: schema-0 prototypes become schema 1; never executes content.
pub fn migrate_theme_value(raw: &Value) -> Result<Value> {
    let Some(obj) = raw.as_object() else { return err("theme.json must contain an object") };
    let mut data = obj.clone();
    let version_value = data.get("schema_version").or_else(|| data.get("version")).cloned().unwrap_or(json!(0));
    let version = match &version_value {
        Value::String(s) => s.trim().parse::<i64>().map_err(|_| ThemeValidationError("theme schema version is invalid".into()))?,
        v => py_int(v).ok_or_else(|| ThemeValidationError("theme schema version is invalid".into()))?,
    };
    if version > SCHEMA_VERSION || version < 0 {
        return err(format!("unsupported sensor theme schema version: {version}"));
    }
    if version == 0 {
        if !data.contains_key("canvas") {
            let take = |d: &mut Map<String, Value>, k: &str, default: Value| d.shift_remove(k).unwrap_or(default);
            let width = take(&mut data, "width", json!(1920));
            let height = take(&mut data, "height", json!(462));
            let preset = take(&mut data, "preset", json!("custom"));
            let scale_mode = take(&mut data, "scale_mode", json!("contain"));
            data.insert("canvas".into(), json!({"width": width, "height": height, "preset": preset, "scale_mode": scale_mode}));
        }
        let elements = data.get("elements").and_then(Value::as_array).cloned().unwrap_or_default();
        let mut migrated = Vec::new();
        for raw_element in elements {
            let mut element = raw_element.as_object().cloned().unwrap_or_default();
            for (old, new) in [("kind", "type"), ("sensor_id", "sensor_binding"), ("min", "minimum"), ("max", "maximum"), ("color", "foreground_color"), ("background", "background_color"), ("align", "alignment")] {
                if element.contains_key(old) && !element.contains_key(new) {
                    let v = element.shift_remove(old).unwrap();
                    element.insert(new.into(), v);
                }
            }
            match element.get("type").and_then(Value::as_str) {
                Some("bar") => { element.insert("type".into(), json!("horizontal_bar")); }
                Some("graph") => { element.insert("type".into(), json!("line_graph")); }
                _ => {}
            }
            migrated.push(Value::Object(element));
        }
        data.insert("elements".into(), Value::Array(migrated));
    }
    data.shift_remove("version");
    data.insert("schema_version".into(), json!(SCHEMA_VERSION));
    data.insert("format".into(), json!(THEME_FORMAT));
    Ok(Value::Object(data))
}

/// `validate_theme`: every referenced resource must exist (media optional for editing).
pub fn validate_theme(theme: &SensorTheme, available: &HashSet<String>, require_media: bool) -> Result<()> {
    if !theme.background_asset.is_empty() && !available.contains(&theme.background_asset) {
        return err(format!("referenced theme resource is missing: {}", theme.background_asset));
    }
    if require_media && !theme.background_media.is_empty() && !available.contains(&theme.background_media) {
        return err(format!("referenced theme resource is missing: {}", theme.background_media));
    }
    for e in &theme.elements {
        for r in [&e.asset, &e.font_file] {
            if !r.is_empty() && !available.contains(r) {
                return err(format!("referenced theme resource is missing: {r}"));
            }
        }
    }
    Ok(())
}

/// `json.dumps(value, indent=N, ensure_ascii=False)`: Python's separators (", " never appears with indent,
/// items end with ",\n", key separator ": ") and its float formatting (`repr`).
pub fn python_json_pretty(value: &Value, indent: usize) -> String {
    let mut out = String::new();
    write_py_json(value, indent, 0, &mut out);
    out
}

/// `json.dumps(value, indent=n)` with the default `ensure_ascii=True` (non-ASCII as \\uXXXX escapes).
pub fn python_json_pretty_ascii(value: &Value, indent: usize) -> String { ascii_escape(&python_json_pretty(value, indent)) }

/// Escape every non-ASCII character as Python's json module does with ensure_ascii (UTF-16 surrogate pairs).
pub fn ascii_escape(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for c in text.chars() {
        if c.is_ascii() {
            out.push(c);
        } else {
            let mut buf = [0u16; 2];
            for unit in c.encode_utf16(&mut buf) {
                out.push_str(&format!("\\u{:04x}", unit));
            }
        }
    }
    out
}

/// `json.dumps(value, ensure_ascii=False)` without indentation (", " and ": " separators).
pub fn python_json_compact(value: &Value) -> String {
    let mut out = String::new();
    write_py_json_inline(value, ", ", ": ", &mut out);
    out
}

/// `json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))`.
pub fn python_json_signature(value: &Value) -> String {
    fn sorted(v: &Value) -> Value {
        match v {
            Value::Object(m) => {
                let mut keys: Vec<&String> = m.keys().collect();
                keys.sort();
                Value::Object(keys.into_iter().map(|k| (k.clone(), sorted(&m[k]))).collect())
            }
            Value::Array(a) => Value::Array(a.iter().map(sorted).collect()),
            other => other.clone(),
        }
    }
    let mut out = String::new();
    write_py_json_inline(&sorted(value), ",", ":", &mut out);
    out
}

fn py_scalar(v: &Value, out: &mut String) {
    match v {
        Value::Number(n) => {
            if n.is_f64() {
                out.push_str(&crate::py::py_float_repr(n.as_f64().unwrap()).replace("inf", "Infinity").replace("nan", "NaN"));
            } else {
                out.push_str(&n.to_string());
            }
        }
        other => out.push_str(&serde_json::to_string(other).unwrap()),
    }
}

fn write_py_json_inline(v: &Value, item_sep: &str, key_sep: &str, out: &mut String) {
    match v {
        Value::Array(a) => {
            out.push('[');
            for (i, item) in a.iter().enumerate() {
                if i > 0 {
                    out.push_str(item_sep);
                }
                write_py_json_inline(item, item_sep, key_sep, out);
            }
            out.push(']');
        }
        Value::Object(m) => {
            out.push('{');
            for (i, (k, item)) in m.iter().enumerate() {
                if i > 0 {
                    out.push_str(item_sep);
                }
                out.push_str(&serde_json::to_string(k).unwrap());
                out.push_str(key_sep);
                write_py_json_inline(item, item_sep, key_sep, out);
            }
            out.push('}');
        }
        other => py_scalar(other, out),
    }
}

fn write_py_json(v: &Value, indent: usize, level: usize, out: &mut String) {
    let pad = |n: usize| " ".repeat(n * indent);
    match v {
        Value::Array(a) if !a.is_empty() => {
            out.push_str("[\n");
            for (i, item) in a.iter().enumerate() {
                out.push_str(&pad(level + 1));
                write_py_json(item, indent, level + 1, out);
                if i + 1 < a.len() {
                    out.push(',');
                }
                out.push('\n');
            }
            out.push_str(&pad(level));
            out.push(']');
        }
        Value::Object(m) if !m.is_empty() => {
            out.push_str("{\n");
            for (i, (k, item)) in m.iter().enumerate() {
                out.push_str(&pad(level + 1));
                out.push_str(&serde_json::to_string(k).unwrap());
                out.push_str(": ");
                write_py_json(item, indent, level + 1, out);
                if i + 1 < m.len() {
                    out.push(',');
                }
                out.push('\n');
            }
            out.push_str(&pad(level));
            out.push('}');
        }
        Value::Array(_) => out.push_str("[]"),
        Value::Object(_) => out.push_str("{}"),
        other => py_scalar(other, out),
    }
}
