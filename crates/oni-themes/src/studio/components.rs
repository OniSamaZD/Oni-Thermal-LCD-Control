//! Ready-made sensor components and "new project from media" (port of `studio/components.py`).
//!
//! A component is a small, pre-styled group of elements inserted through `SensorThemeDocument::insert_template`,
//! so it lands as one undoable, grouped step. Sizes scale with the canvas height.

use serde_json::{Value, json};

use crate::py::{pyround, round_digits};
use crate::theme::ThemeElement;

pub const ACCENT: &str = "#32B7E8";
pub const MUTED: &str = "#9FB3C8";

/// A reusable group of element dicts at origin (0, 0).
#[derive(Debug, Clone, PartialEq)]
pub struct Template {
    pub name: String,
    pub elements: Vec<Value>,
}

pub struct Component {
    pub key: &'static str,
    pub name: &'static str,
    pub description: &'static str,
    build: fn(f64) -> Vec<Value>,
}

fn panel() -> Value { json!({"background_color": "#05070ACC", "border_color": ACCENT, "border_width": 2, "corner_radius": 14}) }
fn text_style() -> Value { json!({"text_color": "#FFFFFF", "alignment": "center", "vertical_alignment": "middle"}) }

fn merge(mut a: Value, b: Value) -> Value {
    if let (Some(m), Some(n)) = (a.as_object_mut(), b.as_object()) {
        for (k, v) in n {
            m.insert(k.clone(), v.clone());
        }
    }
    a
}

#[allow(clippy::too_many_arguments)]
fn el(id: &str, name: &str, kind: &str, x: f64, y: f64, w: f64, h: f64, values: Value) -> Value {
    ThemeElement::with(id, name, kind, round_digits(x, 1), round_digits(y, 1), round_digits(w, 1), round_digits(h, 1), values).expect("valid component element").to_value()
}

fn imax(a: i64, b: f64) -> i64 { a.max(pyround(b)) }

fn value_card(u: f64, prefix: &str, label: &str, binding: &str, unit: &str, decimals: i64) -> Vec<Value> {
    let (w, h) = (210.0 * u, 118.0 * u);
    vec![
        el(&format!("{prefix}-panel"), &format!("{label} panel"), "text", 0.0, 0.0, w, h, merge(json!({"text": ""}), panel())),
        el(&format!("{prefix}-label"), &format!("{label} label"), "sensor_label", 0.0, 8.0 * u, w, 30.0 * u,
            json!({"sensor_binding": binding, "text": label, "font_size": imax(9, 18.0 * u), "text_color": MUTED, "alignment": "center"})),
        el(&format!("{prefix}-value"), &format!("{label} value"), "sensor_value", 0.0, 38.0 * u, w, 70.0 * u,
            merge(json!({"sensor_binding": binding, "unit": unit, "decimal_precision": decimals, "font_size": imax(12, 46.0 * u), "font_weight": 700}), text_style())),
    ]
}

fn ring(u: f64, prefix: &str, label: &str, binding: &str) -> Vec<Value> {
    let s = 190.0 * u;
    vec![
        el(&format!("{prefix}-ring"), &format!("{label} ring"), "ring_gauge", 0.0, 0.0, s, s,
            json!({"sensor_binding": binding, "minimum": 0, "maximum": 100, "thickness": imax(6, 14.0 * u), "foreground_color": ACCENT, "value_color": ACCENT, "track_color": "#16323F"})),
        el(&format!("{prefix}-value"), &format!("{label} value"), "sensor_value", s * 0.15, s * 0.32, s * 0.7, s * 0.26,
            merge(json!({"sensor_binding": binding, "unit": "%", "decimal_precision": 0, "font_size": imax(12, 38.0 * u), "font_weight": 700}), text_style())),
        el(&format!("{prefix}-label"), &format!("{label} label"), "text", s * 0.15, s * 0.6, s * 0.7, s * 0.14,
            json!({"text": label, "font_size": imax(9, 16.0 * u), "text_color": MUTED, "alignment": "center"})),
    ]
}

fn bars(u: f64) -> Vec<Value> {
    let (w, h) = (360.0 * u, 30.0 * u);
    let mut out = Vec::new();
    for (index, (key, label, binding)) in [("cpu", "CPU", "cpu.usage"), ("gpu", "GPU", "gpu.usage"), ("ram", "RAM", "memory.usage"), ("vram", "VRAM", "gpu.memory_usage")].into_iter().enumerate() {
        let y = index as f64 * (h + 12.0 * u);
        out.push(el(&format!("bar-{key}-label"), &format!("{label} label"), "text", 0.0, y, 70.0 * u, h,
            json!({"text": label, "font_size": imax(9, 17.0 * u), "text_color": MUTED, "alignment": "left", "vertical_alignment": "middle"})));
        out.push(el(&format!("bar-{key}"), &format!("{label} bar"), "progress_bar", 74.0 * u, y + h * 0.2, w - 160.0 * u, h * 0.6,
            json!({"sensor_binding": binding, "minimum": 0, "maximum": 100, "foreground_color": ACCENT, "track_color": "#16323F", "corner_radius": pyround(h * 0.3)})));
        out.push(el(&format!("bar-{key}-value"), &format!("{label} value"), "sensor_value", w - 82.0 * u, y, 82.0 * u, h,
            json!({"sensor_binding": binding, "unit": "%", "decimal_precision": 0, "font_size": imax(9, 18.0 * u), "text_color": "#FFFFFF", "alignment": "right", "vertical_alignment": "middle"})));
    }
    out
}

fn clock(u: f64) -> Vec<Value> {
    let w = 230.0 * u;
    vec![
        el("clock-panel", "Clock panel", "text", 0.0, 0.0, w, 108.0 * u, merge(json!({"text": ""}), panel())),
        el("clock-time", "Time", "clock", 0.0, 8.0 * u, w, 62.0 * u, merge(json!({"time_format": "%H:%M", "font_size": imax(12, 48.0 * u), "font_weight": 700}), text_style())),
        el("clock-date", "Date", "date", 0.0, 70.0 * u, w, 30.0 * u, json!({"date_format": "%d.%m.%Y", "font_size": imax(9, 17.0 * u), "text_color": MUTED, "alignment": "center"})),
    ]
}

fn history(u: f64) -> Vec<Value> {
    let (w, h) = (420.0 * u, 150.0 * u);
    vec![
        el("history-panel", "History panel", "text", 0.0, 0.0, w, h, merge(json!({"text": ""}), panel())),
        el("history-title", "History title", "text", 12.0 * u, 6.0 * u, w - 24.0 * u, 26.0 * u, json!({"text": "CPU / GPU · 60 s", "font_size": imax(9, 15.0 * u), "text_color": MUTED, "alignment": "left"})),
        el("history-cpu", "CPU history", "area_graph", 12.0 * u, 34.0 * u, w - 24.0 * u, h - 46.0 * u,
            json!({"sensor_binding": "cpu.usage", "fill": true, "fill_color": "#32B7E833", "foreground_color": ACCENT, "value_color": ACCENT, "line_width": 3, "history_duration": 60, "automatic_scale": false, "scale_min": 0, "scale_max": 100})),
        el("history-gpu", "GPU history", "line_graph", 12.0 * u, 34.0 * u, w - 24.0 * u, h - 46.0 * u,
            json!({"sensor_binding": "gpu.usage", "foreground_color": "#B48CFF", "value_color": "#B48CFF", "line_width": 3, "history_duration": 60, "automatic_scale": false, "scale_min": 0, "scale_max": 100})),
    ]
}

fn fps(u: f64) -> Vec<Value> {
    let w = 210.0 * u;
    vec![
        el("fps-panel", "FPS panel", "text", 0.0, 0.0, w, 118.0 * u, merge(json!({"text": ""}), panel())),
        el("fps-value", "FPS", "fps", 0.0, 8.0 * u, w, 66.0 * u, merge(json!({"sensor_binding": "game.fps", "unit": " FPS", "decimal_precision": 0, "font_size": imax(12, 40.0 * u), "font_weight": 700}), text_style())),
        el("fps-frametime", "Frametime", "frametime", 0.0, 74.0 * u, w, 34.0 * u,
            json!({"sensor_binding": "game.frametime", "unit": " ms", "decimal_precision": 1, "font_size": imax(9, 17.0 * u), "text_color": MUTED, "alignment": "center"})),
    ]
}

pub const COMPONENTS: [Component; 11] = [
    Component { key: "cpu-temp", name: "CPU temperature card", description: "Panel with live CPU temperature", build: |u| value_card(u, "cpu-temp", "CPU", "cpu.temperature", "°C", 0) },
    Component { key: "gpu-temp", name: "GPU temperature card", description: "Panel with live GPU temperature", build: |u| value_card(u, "gpu-temp", "GPU", "gpu.temperature", "°C", 0) },
    Component { key: "cpu-clock", name: "CPU clock card", description: "Live CPU frequency", build: |u| value_card(u, "cpu-clock", "CPU MHz", "cpu.clock", " MHz", 0) },
    Component { key: "gpu-clock", name: "GPU clock card", description: "Live GPU frequency", build: |u| value_card(u, "gpu-clock", "GPU MHz", "gpu.clock", " MHz", 0) },
    Component { key: "cpu-ring", name: "CPU load ring", description: "Ring gauge with CPU usage", build: |u| ring(u, "cpu-ring", "CPU LOAD", "cpu.usage") },
    Component { key: "gpu-ring", name: "GPU load ring", description: "Ring gauge with GPU usage", build: |u| ring(u, "gpu-ring", "GPU LOAD", "gpu.usage") },
    Component { key: "usage-bars", name: "Usage bars", description: "CPU, GPU, RAM and VRAM usage bars", build: bars },
    Component { key: "fan", name: "Fan speed card", description: "Live fan speed", build: |u| value_card(u, "fan", "FAN", "cooling.fan_speed", " RPM", 0) },
    Component { key: "fps", name: "FPS + frametime", description: "Game FPS with frametime", build: fps },
    Component { key: "history", name: "CPU/GPU history graph", description: "60 s usage history", build: history },
    Component { key: "clock", name: "Clock + date", description: "Time and date panel", build: clock },
];

/// Laid out by new-project-from-media: component key -> (x, y) as fractions of the canvas.
pub const MEDIA_PROJECT_LAYOUT: [(&str, f64, f64); 5] = [("cpu-temp", 0.02, 0.06), ("gpu-temp", 0.98, 0.06), ("clock", 0.5, 0.05), ("usage-bars", 0.02, 0.97), ("fps", 0.98, 0.97)];

pub fn component(key: &str) -> Option<&'static Component> { COMPONENTS.iter().find(|c| c.key == key) }

pub fn component_unit(canvas_height: u32) -> f64 { 0.45f64.max(canvas_height as f64 / 480.0) }

pub fn component_template(key: &str, canvas_height: u32) -> Option<Template> {
    let c = component(key)?;
    Some(Template { name: c.name.into(), elements: (c.build)(component_unit(canvas_height)) })
}

pub fn template_size(template: &Template) -> (f64, f64) {
    let f = |v: &Value, k: &str| v[k].as_f64().unwrap_or(0.0);
    (
        template.elements.iter().map(|e| f(e, "x") + f(e, "width")).fold(f64::NEG_INFINITY, f64::max),
        template.elements.iter().map(|e| f(e, "y") + f(e, "height")).fold(f64::NEG_INFINITY, f64::max),
    )
}

/// Top-left for a template anchored at a canvas fraction (0 = left/top edge, .5 = centre, 1 = right/bottom edge).
pub fn anchored_position(template: &Template, canvas: (u32, u32), fx: f64, fy: f64) -> (f64, f64) {
    let (w, h) = template_size(template);
    (round_digits((canvas.0 as f64 - w) * fx, 1), round_digits((canvas.1 as f64 - h) * fy, 1))
}
