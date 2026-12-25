//! Studio 2 (the second theme engine): document model, renderer, local library and `.oni2` packages.
//!
//! Port of `studio2/model.py`. Documents stay plain JSON objects (`serde_json::Value`, key order kept) and are
//! normalised exactly like `normalize_document`, so imported files never carry unknown types, out-of-range numbers
//! or unsafe asset paths into the renderer, and a normalised document serialises byte for byte like Python's.

pub mod package;
pub mod qt;
pub mod render;
pub mod store;

use serde_json::{Map, Value, json};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::OnceLock;

use crate::py::{num, take_chars};

pub use render::Studio2Renderer;

pub const FORMAT: &str = "oni-studio2";
pub const SCHEMA_VERSION: i64 = 1;
pub const MAX_LAYERS: usize = 256;
pub const ROTATIONS: [i64; 4] = [0, 90, 180, 270];
pub const FPS_CHOICES: [i64; 6] = [1, 2, 5, 10, 15, 30];

/// Panel size per display.
pub fn canvas(display: &str) -> Option<(u32, u32)> {
    match display {
        "0416:5408" => Some((1920, 462)),
        "0416:5302" => Some((1280, 480)),
        _ => None,
    }
}

pub const DISPLAY_NAMES: [(&str, &str); 2] = [("0416:5408", "9.16\" (1920×462)"), ("0416:5302", "6.86\" (1280×480)")];

/// The live sensors a layer can bind to: key, label, unit, typical min, typical max.
pub const SENSORS: [(&str, &str, &str, f64, f64); 19] = [
    ("cpu.temperature", "CPU Temp", "°C", 0.0, 100.0),
    ("cpu.usage", "CPU Load", "%", 0.0, 100.0),
    ("cpu.clock", "CPU Clock", " MHz", 0.0, 6000.0),
    ("cpu.package_power", "CPU Power", " W", 0.0, 300.0),
    ("gpu.temperature", "GPU Temp", "°C", 0.0, 100.0),
    ("gpu.hotspot", "GPU Hotspot", "°C", 0.0, 110.0),
    ("gpu.usage", "GPU Load", "%", 0.0, 100.0),
    ("gpu.clock", "GPU Clock", " MHz", 0.0, 3500.0),
    ("gpu.memory_usage", "VRAM", "%", 0.0, 100.0),
    ("gpu.power", "GPU Power", " W", 0.0, 600.0),
    ("gpu.fan_speed", "GPU Fan", " RPM", 0.0, 4000.0),
    ("memory.usage", "RAM", "%", 0.0, 100.0),
    ("storage.temperature", "SSD Temp", "°C", 0.0, 90.0),
    ("network.download", "Download", "", 0.0, 1000.0),
    ("network.upload", "Upload", "", 0.0, 1000.0),
    ("game.fps", "FPS", "", 0.0, 240.0),
    ("game.frametime", "Frametime", " ms", 0.0, 50.0),
    ("cooling.fan_speed", "Fan", " RPM", 0.0, 3000.0),
    ("cooling.pump_speed", "Pump", " RPM", 0.0, 4000.0),
];

pub const LAYER_TYPES: [&str; 11] = ["text", "time", "date", "sensor", "duo", "ring", "gauge", "bar", "graph", "image", "shape"];
pub const ANIMATIONS: [&str; 6] = ["none", "fly_in", "fade", "pulse", "scroll", "float"];
pub const FITS: [&str; 4] = ["fill", "fit", "stretch", "center"];
pub const MASKS: [&str; 3] = ["none", "rounded", "circle"];
pub const SHAPES: [&str; 3] = ["rect", "ellipse", "line"];
pub const ALIGN: [&str; 3] = ["left", "center", "right"];
pub const TIME_FORMATS: [&str; 4] = ["HH:mm", "HH:mm:ss", "hh:mm AP", "hh:mm:ss AP"];
pub const DATE_FORMATS: [&str; 5] = ["dd.MM.yyyy", "dddd, d MMMM", "yyyy-MM-dd", "ddd dd MMM", "MM/dd/yyyy"];
pub const KINDS: [&str; 4] = ["color", "gradient", "image", "video"];

/// Python `re.match(r"^...$")`: `$` also matches before one trailing newline.
fn py_match(re: &regex::Regex, value: &str) -> bool {
    re.is_match(value) || value.strip_suffix('\n').is_some_and(|v| re.is_match(v))
}

fn re_hex() -> &'static regex::Regex {
    static R: OnceLock<regex::Regex> = OnceLock::new();
    R.get_or_init(|| regex::Regex::new(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$").unwrap())
}
fn re_asset() -> &'static regex::Regex {
    static R: OnceLock<regex::Regex> = OnceLock::new();
    R.get_or_init(|| regex::Regex::new(r"^assets/[A-Za-z0-9._-]{1,80}$").unwrap())
}
fn re_qualified() -> &'static regex::Regex {
    static R: OnceLock<regex::Regex> = OnceLock::new();
    R.get_or_init(|| regex::Regex::new(r"^[A-Za-z][A-Za-z0-9 ._-]{0,40}:[^\x00-\x1f]{1,160}$").unwrap())
}
fn re_layer_id() -> &'static regex::Regex {
    static R: OnceLock<regex::Regex> = OnceLock::new();
    R.get_or_init(|| regex::Regex::new(r"^[a-z0-9]{1,24}$").unwrap())
}
fn re_doc_id() -> &'static regex::Regex {
    static R: OnceLock<regex::Regex> = OnceLock::new();
    R.get_or_init(|| regex::Regex::new(r"^[a-z0-9]{6,32}$").unwrap())
}

pub fn valid_doc_id(id: &str) -> bool { re_doc_id().is_match(id) }

pub fn valid_binding(value: &Value) -> bool {
    match value.as_str() {
        Some(s) => SENSORS.iter().any(|x| x.0 == s) || py_match(re_qualified(), s),
        None => false,
    }
}

/// (label, unit, typical min, typical max); provider sensors use their own name and unit.
pub fn sensor_meta(binding: &str) -> (String, String, f64, f64) {
    if let Some(s) = SENSORS.iter().find(|x| x.0 == binding) {
        return (s.1.into(), s.2.into(), s.3, s.4);
    }
    let tail = binding.split_once(':').map(|x| x.1).unwrap_or(binding);
    let chars: Vec<char> = tail.chars().collect();
    let start = chars.len().saturating_sub(28);
    (chars[start..].iter().collect(), String::new(), 0.0, 100.0)
}

/// `COMMON` layer fields with their defaults (dict order matters for serialisation).
pub fn common_defaults() -> &'static Map<String, Value> {
    static M: OnceLock<Map<String, Value>> = OnceLock::new();
    M.get_or_init(|| {
        obj(json!({"id": "", "type": "text", "name": "", "x": 40, "y": 40, "w": 300, "h": 90, "rotation": 0.0, "opacity": 1.0,
          "visible": true, "locked": false, "shadow": false, "shadow_color": "#000000b4", "glow": false,
          "glow_color": "#7cc8ffcc", "animation": "none", "anim_speed": 1.0}))
    })
}

fn obj(v: Value) -> Map<String, Value> {
    match v {
        Value::Object(m) => m,
        _ => unreachable!(),
    }
}

/// `TYPE_DEFAULTS[kind]`.
pub fn type_defaults(kind: &str) -> Option<&'static Map<String, Value>> {
    static M: OnceLock<BTreeMap<&'static str, Map<String, Value>>> = OnceLock::new();
    M.get_or_init(|| {
        let mut m = BTreeMap::new();
        m.insert("text", obj(json!({"text": "ONI", "font": "Segoe UI", "size": 48, "bold": true, "italic": false, "color": "#ffffff",
             "align": "left", "outline": 0, "outline_color": "#000000"})));
        m.insert("time", obj(json!({"format": "HH:mm", "font": "Segoe UI", "size": 64, "bold": true, "italic": false, "color": "#ffffff",
             "align": "left", "outline": 0, "outline_color": "#000000"})));
        m.insert("date", obj(json!({"format": "dd.MM.yyyy", "font": "Segoe UI", "size": 30, "bold": false, "italic": false, "color": "#d8e6ff",
             "align": "left", "outline": 0, "outline_color": "#000000"})));
        m.insert("sensor", obj(json!({"binding": "cpu.temperature", "label": "", "show_label": true, "unit": "", "decimals": 0, "font": "Segoe UI",
               "size": 44, "label_size": 18, "bold": true, "italic": false, "color": "#ffffff", "label_color": "#9fb7ff",
               "align": "left", "warn": 0.0, "warn_color": "#ffc04d", "critical": 0.0, "critical_color": "#ff4d6a",
               "outline": 0, "outline_color": "#000000"})));
        m.insert("duo", obj(json!({"binding": "cpu.temperature", "binding2": "gpu.temperature", "label": "", "label2": "", "decimals": 0,
            "font": "Segoe UI", "size": 36, "label_size": 16, "bold": true, "italic": false, "color": "#ffffff",
            "label_color": "#9fb7ff", "divider_color": "#ffffff55", "outline": 0, "outline_color": "#000000"})));
        m.insert("ring", obj(json!({"binding": "cpu.usage", "min": 0.0, "max": 100.0, "thickness": 14, "start": 225.0, "sweep": 270.0,
             "color": "#45d0ff", "color2": "#c45bff", "track": "#ffffff26", "show_value": true, "show_label": true,
             "label": "", "decimals": 0, "font": "Segoe UI", "size": 30, "text_color": "#ffffff", "unit": ""})));
        m.insert("gauge", obj(json!({"binding": "cpu.usage", "min": 0.0, "max": 100.0, "start": 225.0, "sweep": 270.0, "ticks": 10,
              "color": "#45d0ff", "color2": "#ff4d6a", "face": "#0b0f1dcc", "tick_color": "#ffffffaa", "needle": "#ff5fc0",
              "show_value": true, "show_label": true, "label": "", "decimals": 0, "font": "Segoe UI", "size": 26,
              "text_color": "#ffffff", "unit": ""})));
        m.insert("bar", obj(json!({"binding": "gpu.usage", "min": 0.0, "max": 100.0, "vertical": false, "color": "#45d0ff", "color2": "#c45bff",
            "track": "#ffffff26", "radius": 8, "segments": 0})));
        m.insert("graph", obj(json!({"binding": "cpu.usage", "min": 0.0, "max": 100.0, "seconds": 60.0, "color": "#45d0ff", "fill": true,
              "fill_color": "#45d0ff40", "line_width": 3, "auto_scale": false, "grid": false})));
        m.insert("image", obj(json!({"asset": "", "fit": "fill", "mask": "none", "radius": 24, "pixelate": 0})));
        m.insert("shape", obj(json!({"shape": "rect", "fill": "#00000080", "stroke": "#ffffff40", "stroke_width": 0, "radius": 16})));
        m
    })
    .get(kind)
}

pub fn background_defaults() -> &'static Map<String, Value> {
    static M: OnceLock<Map<String, Value>> = OnceLock::new();
    M.get_or_init(|| {
        obj(json!({"kind": "color", "color": "#0b0f1d", "color2": "#24124a", "angle": 0.0, "asset": "", "fit": "fill",
              "loop": true, "blur": 0, "dim": 0.0, "pixelate": 0}))
    })
}

/// `uuid.uuid4().hex[:12]`.
pub fn new_id() -> String {
    let mut b = [0u8; 6];
    let _ = getrandom::fill(&mut b);
    b.iter().map(|x| format!("{x:02x}")).collect()
}

#[derive(Clone, Copy)]
enum Cast {
    Int,
    Float,
}

/// `_num(value, default, lo, hi, cast)`.
fn num_field(value: &Value, default: &Value, lo: f64, hi: f64, cast: Cast) -> Value {
    let parsed: Option<f64> = match cast {
        Cast::Float => crate::py::py_float(value),
        Cast::Int => match value {
            // int() of a float truncates; int(inf/nan) raises OverflowError/ValueError (default)
            Value::Number(n) if n.is_f64() => n.as_f64().filter(|f| f.is_finite()).map(|f| f.trunc()),
            Value::Number(n) => n.as_i64().map(|i| i as f64).or_else(|| n.as_u64().map(|u| u as f64)),
            Value::Bool(b) => Some(*b as i64 as f64),
            Value::String(s) => {
                let t = s.trim();
                let ok = !t.is_empty() && !t.starts_with('_') && !t.ends_with('_') && !t.contains("__");
                if ok { t.replace('_', "").parse::<i128>().ok().map(|i| i as f64) } else { None }
            }
            _ => None,
        },
    };
    let Some(v) = parsed else { return default.clone() };
    if v.is_nan() {
        return default.clone();
    }
    let c = hi.min(v).max(lo);
    match cast {
        Cast::Int => Value::from(c as i64),
        Cast::Float => num(c),
    }
}

fn color_field(value: &Value, default: &Value) -> Value {
    match value.as_str() {
        Some(s) if py_match(re_hex(), s) => value.clone(),
        _ => default.clone(),
    }
}

fn text_field(value: &Value, default: &Value, limit: usize) -> Value {
    match value.as_str() {
        Some(s) => Value::String(take_chars(s, limit)),
        None => default.clone(),
    }
}

fn choice_field(value: &Value, options: &[&str], default: &Value) -> Value {
    match value.as_str() {
        Some(s) if options.contains(&s) => value.clone(),
        _ => default.clone(),
    }
}

fn asset_field(value: &Value) -> Value {
    match value.as_str() {
        Some(s) if py_match(re_asset(), s) && !s.contains("..") => value.clone(),
        _ => Value::String(String::new()),
    }
}

/// `_apply_fields(raw, defaults, out, canvas_edge)` with the exact branch order of the Python code.
fn apply_fields(raw: &Map<String, Value>, defaults: &Map<String, Value>, out: &mut Map<String, Value>, edge: i64) {
    let e = edge as f64;
    for (key, default) in defaults {
        let key = key.as_str();
        if key == "id" || key == "type" {
            continue;
        }
        let value = raw.get(key).unwrap_or(default);
        let v = if default.is_boolean() {
            if value.is_boolean() { value.clone() } else { default.clone() }
        } else if key == "x" || key == "y" {
            num_field(value, default, -e, 2.0 * e, Cast::Int)
        } else if key == "w" || key == "h" {
            num_field(value, default, 4.0, 2.0 * e, Cast::Int)
        } else if key == "size" || key == "label_size" {
            num_field(value, default, 4.0, 600.0, Cast::Int)
        } else if ["outline", "thickness", "line_width", "stroke_width", "radius", "segments", "decimals", "blur", "pixelate", "ticks"].contains(&key) {
            num_field(value, default, 0.0, if key != "decimals" { 200.0 } else { 4.0 }, Cast::Int)
        } else if key == "rotation" {
            num_field(value, default, -360.0, 360.0, Cast::Float)
        } else if key == "opacity" {
            num_field(value, default, 0.0, 1.0, Cast::Float)
        } else if key == "anim_speed" {
            num_field(value, default, 0.1, 10.0, Cast::Float)
        } else if ["min", "max", "warn", "critical"].contains(&key) {
            num_field(value, default, -1e9, 1e9, Cast::Float)
        } else if ["start", "sweep", "angle"].contains(&key) {
            num_field(value, default, -360.0, 360.0, Cast::Float)
        } else if key == "seconds" {
            num_field(value, default, 5.0, 3600.0, Cast::Float)
        } else if key == "dim" {
            num_field(value, default, 0.0, 0.95, Cast::Float)
        } else if default.as_str().is_some_and(|d| d.starts_with('#')) || key.ends_with("color") || ["color", "color2", "track", "fill", "stroke"].contains(&key) {
            color_field(value, default)
        } else if key == "binding" || key == "binding2" {
            if valid_binding(value) { value.clone() } else { default.clone() }
        } else if key == "asset" {
            asset_field(value)
        } else if key == "animation" {
            choice_field(value, &ANIMATIONS, default)
        } else if key == "align" {
            choice_field(value, &ALIGN, default)
        } else if key == "fit" {
            choice_field(value, &FITS, default)
        } else if key == "mask" {
            choice_field(value, &MASKS, default)
        } else if key == "shape" {
            choice_field(value, &SHAPES, default)
        } else if key == "kind" {
            choice_field(value, &KINDS, default)
        } else if key == "format" {
            text_field(value, default, 40)
        } else if key == "font" {
            text_field(value, default, 80)
        } else {
            text_field(value, default, 400)
        };
        out.insert(key.to_string(), v);
    }
}

/// `normalize_layer(raw, canvas_edge)`.
pub fn normalize_layer(raw: &Value, edge: i64) -> Option<Value> {
    let raw = raw.as_object()?;
    let kind = raw.get("type")?.as_str()?;
    let defaults = type_defaults(kind)?;
    let id = match raw.get("id").and_then(Value::as_str) {
        Some(s) if re_layer_id().is_match(s) => s.to_string(),
        _ => new_id(),
    };
    let mut out = Map::new();
    out.insert("id".into(), Value::String(id));
    out.insert("type".into(), Value::String(kind.into()));
    apply_fields(raw, common_defaults(), &mut out, edge);
    apply_fields(raw, defaults, &mut out, edge);
    let mut layer = Value::Object(out);
    if layer["name"].as_str().unwrap_or("").is_empty() {
        let name = default_name(&layer);
        layer["name"] = Value::String(name);
    }
    Some(layer)
}

pub fn default_name(layer: &Value) -> String {
    let kind = layer["type"].as_str().unwrap_or("");
    let b = |k: &str| sensor_meta(layer[k].as_str().unwrap_or("")).0;
    match kind {
        "sensor" | "ring" | "gauge" | "bar" | "graph" => format!("{} {}", b("binding"), kind),
        "duo" => format!("{} + {}", b("binding"), b("binding2")),
        "text" => "Text".into(),
        "time" => "Time".into(),
        "date" => "Date".into(),
        "image" => "Image".into(),
        _ => "Shape".into(),
    }
}

/// `new_layer(kind, canvas, **overrides)`.
pub fn new_layer(kind: &str, canvas: (u32, u32), overrides: &Map<String, Value>) -> Option<Value> {
    let (w, h) = match kind {
        "text" => (360, 90),
        "time" => (300, 90),
        "date" => (360, 50),
        "sensor" => (260, 110),
        "duo" => (420, 110),
        "ring" => (180, 180),
        "gauge" => (200, 200),
        "bar" => (420, 28),
        "graph" => (480, 140),
        "image" => (300, 300),
        "shape" => (360, 200),
        _ => return None,
    };
    let (w, h) = (w.min(canvas.0 as i64), h.min(canvas.1 as i64));
    let mut raw = Map::new();
    raw.insert("type".into(), kind.into());
    raw.insert("x".into(), ((canvas.0 as i64 - w).div_euclid(2)).into());
    raw.insert("y".into(), ((canvas.1 as i64 - h).div_euclid(2)).into());
    raw.insert("w".into(), w.into());
    raw.insert("h".into(), h.into());
    for (k, v) in overrides {
        raw.insert(k.clone(), v.clone());
    }
    normalize_layer(&Value::Object(raw), canvas.0.max(canvas.1) as i64)
}

pub fn new_document(display: &str, name: &str) -> Value {
    normalize_document(&json!({"name": name, "display": display, "background": Value::Object(background_defaults().clone()), "layers": []}))
        .expect("object")
}

#[derive(Debug, thiserror::Error)]
#[error("{0}")]
pub struct Studio2Error(pub String);

/// `normalize_document(raw)`.
pub fn normalize_document(raw: &Value) -> Result<Value, Studio2Error> {
    let raw = raw.as_object().ok_or_else(|| Studio2Error("document must be an object".into()))?;
    let display = match raw.get("display").and_then(Value::as_str) {
        Some(d) if canvas(d).is_some() => d,
        _ => "0416:5408",
    };
    let (cw, ch) = canvas(display).unwrap();
    let edge = cw.max(ch) as i64;
    let mut background = Map::new();
    let empty = Map::new();
    apply_fields(raw.get("background").and_then(Value::as_object).unwrap_or(&empty), background_defaults(), &mut background, edge);
    let mut layers: Vec<Value> = match raw.get("layers") {
        Some(Value::Array(items)) => items.iter().take(MAX_LAYERS).filter_map(|l| normalize_layer(l, edge)).collect(),
        // `raw.get("layers") or []`: falsy values become []; other iterables (strings/objects) iterate their items
        Some(Value::Object(m)) => m.keys().take(MAX_LAYERS).filter_map(|k| normalize_layer(&Value::String(k.clone()), edge)).collect(),
        _ => Vec::new(),
    };
    let mut seen = BTreeSet::new();
    for layer in &mut layers {
        while seen.contains(layer["id"].as_str().unwrap_or("")) {
            layer["id"] = Value::String(new_id());
        }
        seen.insert(layer["id"].as_str().unwrap_or("").to_string());
    }
    let doc_id = match raw.get("id").and_then(Value::as_str) {
        Some(s) if re_doc_id().is_match(s) => s.to_string(),
        _ => new_id(),
    };
    let name = match raw.get("name").and_then(Value::as_str) {
        Some(s) => {
            let t = take_chars(s, 80);
            if t.is_empty() { "Untitled".to_string() } else { t }
        }
        None => "Untitled".into(),
    };
    let rotation = match raw.get("rotation") {
        Some(v) if is_choice_int(v, &ROTATIONS) => v.as_i64().unwrap_or(0),
        _ => 0,
    };
    let fps = match raw.get("fps") {
        Some(v) if is_choice_int(v, &FPS_CHOICES) => v.as_i64().unwrap_or(10),
        _ => 10,
    };
    let mut out = Map::new();
    out.insert("format".into(), FORMAT.into());
    out.insert("schema".into(), SCHEMA_VERSION.into());
    out.insert("id".into(), doc_id.into());
    out.insert("name".into(), name.into());
    out.insert("display".into(), display.into());
    out.insert("rotation".into(), rotation.into());
    out.insert("fps".into(), fps.into());
    out.insert("background".into(), Value::Object(background));
    out.insert("layers".into(), Value::Array(layers));
    Ok(Value::Object(out))
}

/// `value in (0, 90, ...)`: Python equality, so 90.0 and True (== 1) match too; the original value is kept.
fn is_choice_int(v: &Value, options: &[i64]) -> bool {
    match v {
        Value::Bool(b) => options.contains(&(*b as i64)),
        Value::Number(n) => n.as_f64().is_some_and(|f| f.fract() == 0.0 && options.contains(&(f as i64))),
        _ => false,
    }
}

/// The size the user designs at: the panel size, swapped for portrait rotations.
pub fn design_size(doc: &Value) -> (u32, u32) {
    let (w, h) = canvas(doc["display"].as_str().unwrap_or("0416:5408")).unwrap_or((1920, 462));
    let r = doc["rotation"].as_f64().unwrap_or(0.0) as i64;
    if r == 90 || r == 270 { (h, w) } else { (w, h) }
}

pub fn asset_references(doc: &Value) -> BTreeSet<String> {
    let mut refs = BTreeSet::new();
    if let Some(a) = doc["background"]["asset"].as_str().filter(|a| !a.is_empty()) {
        refs.insert(a.to_string());
    }
    for layer in doc["layers"].as_array().into_iter().flatten() {
        if layer["type"] == "image" {
            if let Some(a) = layer["asset"].as_str().filter(|a| !a.is_empty()) {
                refs.insert(a.to_string());
            }
        }
    }
    refs
}

/// Adapter that lets the per-display sensor theme runtime drive a Studio 2 document.
#[derive(Debug, Clone)]
pub struct Studio2Theme {
    pub doc: Value,
    pub id: String,
    pub name: String,
    pub background_media: String,
    pub background_fit: &'static str,
    pub background_media_loop: bool,
}

impl Studio2Theme {
    pub const ENGINE: &'static str = "studio2";

    pub fn new(doc: &Value) -> Result<Self, Studio2Error> {
        let doc = normalize_document(doc)?;
        let bg = &doc["background"];
        let background_media = if bg["kind"] == "video" { bg["asset"].as_str().unwrap_or("").to_string() } else { String::new() };
        let background_fit = match bg["fit"].as_str().unwrap_or("fill") {
            "fit" => "contain",
            "stretch" => "stretch",
            "center" => "center",
            _ => "cover",
        };
        Ok(Self {
            id: format!("studio2:{}", doc["id"].as_str().unwrap_or("")),
            name: doc["name"].as_str().unwrap_or("").to_string(),
            background_media,
            background_fit,
            background_media_loop: bg["loop"].as_bool().unwrap_or(true),
            doc,
        })
    }

    pub fn visible_layers(&self) -> impl Iterator<Item = &Value> {
        self.doc["layers"].as_array().into_iter().flatten().filter(|l| l["visible"].as_bool().unwrap_or(false))
    }

    pub fn bindings(&self) -> Vec<String> {
        let mut keys = BTreeSet::new();
        for layer in self.visible_layers() {
            let t = layer["type"].as_str().unwrap_or("");
            if ["sensor", "duo", "ring", "gauge", "bar", "graph"].contains(&t) {
                keys.insert(layer["binding"].as_str().unwrap_or("").to_string());
            }
            if t == "duo" {
                keys.insert(layer["binding2"].as_str().unwrap_or("").to_string());
            }
        }
        keys.into_iter().collect()
    }

    pub fn history_durations(&self) -> BTreeMap<String, f64> {
        let mut out = BTreeMap::new();
        for layer in self.visible_layers() {
            if layer["type"] == "graph" {
                let b = layer["binding"].as_str().unwrap_or("").to_string();
                let s = layer["seconds"].as_f64().unwrap_or(60.0);
                let e = out.entry(b).or_insert(0.0f64);
                *e = e.max(s);
            }
        }
        out
    }

    pub fn has_time(&self) -> bool { self.visible_layers().any(|l| l["type"] == "time" || l["type"] == "date") }
    pub fn has_animation(&self) -> bool { self.visible_layers().any(|l| l["animation"] != "none") }
    pub fn needs_live_updates(&self) -> bool { !self.bindings().is_empty() || self.has_time() || self.has_animation() }
    pub fn create_renderer(&self) -> Studio2Renderer { Studio2Renderer::default() }
}

/// `json.dumps(doc, indent=1, ensure_ascii=False)` (document.json / manifest.json formatting).
pub fn to_json(doc: &Value) -> String { crate::theme::python_json_pretty(doc, 1) }

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalizes_like_python() {
        let raw = json!({"name": "x", "display": "0416:5302", "rotation": 90.0, "fps": 7, "layers": [
            {"type": "sensor", "id": "abc", "x": "12", "w": 2.9, "opacity": "0.5", "color": "#fff", "binding": "HWiNFO:abc", "decimals": 9, "bold": 1},
            {"type": "nope"}, {"type": "text", "id": "abc", "text": 5}]});
        let doc = normalize_document(&raw).unwrap();
        assert_eq!(doc["rotation"], json!(90.0));
        assert_eq!(doc["fps"], json!(10));
        let l = &doc["layers"][0];
        assert_eq!(l["x"], json!(12));
        assert_eq!(l["w"], json!(4));
        assert_eq!(l["opacity"], json!(0.5));
        assert_eq!(l["color"], json!("#ffffff"));
        assert_eq!(l["binding"], json!("HWiNFO:abc"));
        assert_eq!(l["decimals"], json!(4));
        assert_eq!(l["bold"], json!(true));
        assert_eq!(l["name"], json!("abc sensor"));
        assert_eq!(doc["layers"].as_array().unwrap().len(), 2);
        assert_ne!(doc["layers"][1]["id"], json!("abc"));
        assert_eq!(doc["layers"][1]["text"], json!("ONI"));
        assert_eq!(design_size(&doc), (480, 1280));
    }
}
