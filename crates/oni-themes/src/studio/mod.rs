//! Display Studio (the classic sensor theme editor): the editable document model and ready-made components.

pub mod components;
pub mod document;

pub use document::{DocumentEvent, SensorThemeDocument};

/// `FRIENDLY_ELEMENT_NAMES`.
pub fn friendly_element_name(kind: &str) -> &'static str {
    match kind {
        "text" => "Text",
        "sensor_value" => "Sensor Value",
        "sensor_label" => "Sensor Label",
        "sensor_label_value" => "Sensor Label + Value",
        "value_unit" => "Value + Unit",
        "image" => "Image",
        "icon" => "Icon",
        "progress_bar" => "Progress Bar",
        "horizontal_bar" => "Horizontal Bar",
        "vertical_bar" => "Vertical Bar",
        "ring_gauge" => "Ring Gauge",
        "arc_gauge" => "Arc Gauge",
        "line_graph" => "Line Graph",
        "area_graph" => "Area Graph",
        "progress_indicator" => "Progress Indicator",
        "clock" => "Clock",
        "date" => "Date",
        "fps" => "FPS",
        "frametime" => "Frametime",
        _ => "Element",
    }
}

/// `DISPLAY_LABELS`.
pub const DISPLAY_LABELS: [(&str, &str); 3] = [("0416:5408", "Trofeo Vision 9.16 — 1920×462"), ("0416:5302", "Trofeo Vision 6.86 — 1280×480"), ("custom", "Custom canvas")];
