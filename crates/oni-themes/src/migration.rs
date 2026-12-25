//! Non-destructive legacy Hardware Monitor -> Sensor Theme conversion (port of `sensor_theme_migration.py`).
//!
//! The legacy layout is read as the JSON object `MonitorLayout.to_dict()` produces; missing element fields take the
//! `MonitorElement` dataclass defaults. The original payload is kept in the theme metadata.

use serde_json::{Map, Value, json};

use crate::theme::{ELEMENT_FIELDS, Result, SensorTheme, ThemeElement};

const KINDS: [(&str, &str); 11] = [
    ("text value", "sensor_value"),
    ("label + value", "sensor_label_value"),
    ("horizontal bar", "horizontal_bar"),
    ("vertical bar", "vertical_bar"),
    ("gauge", "ring_gauge"),
    ("line graph", "line_graph"),
    ("sparkline", "line_graph"),
    ("percentage", "sensor_value"),
    ("static label", "text"),
    ("clock", "clock"),
    ("date", "date"),
];

#[derive(Debug, Clone)]
pub struct LegacyMigrationResult {
    pub theme: Option<SensorTheme>,
    pub warnings: Vec<String>,
    pub original: Value,
}

/// `MonitorElement` defaults for the fields the migration reads.
fn element_default(key: &str) -> Value {
    match key {
        "width" => json!(320),
        "height" => json!(64),
        "font_size" => json!(32),
        "color" => json!("#f2f6ff"),
        "opacity" => json!(255),
        "align" => json!("left"),
        "padding" => json!(6),
        "minimum" => json!(0.0),
        "maximum" => json!(100.0),
        "decimals" => json!(1),
        "vertical_align" => json!("middle"),
        "font_family" => json!("Segoe UI"),
        "font_weight" => json!(400),
        "border_width" => json!(0),
        "z_index" => json!(0),
        "rotation" => json!(0),
        "locked" | "bold" => json!(false),
        "visible" => json!(true),
        _ => json!(""),
    }
}

fn truthy_str(v: &Value) -> Option<String> { v.as_str().filter(|s| !s.is_empty()).map(str::to_string) }

/// Convert supported legacy widgets while retaining the original payload.
pub fn migrate_monitor_layout(layout: &Value, theme_id: &str) -> Result<LegacyMigrationResult> {
    let mut warnings = Vec::new();
    let mut elements = Vec::new();
    let empty = Vec::new();
    let bindings = layout.get("bindings").and_then(Value::as_object);
    for source in layout.get("elements").and_then(Value::as_array).unwrap_or(&empty) {
        let get = |k: &str| source.get(k).cloned().unwrap_or_else(|| element_default(k));
        let sid = get("id").as_str().unwrap_or("").to_string();
        let skind = get("kind").as_str().unwrap_or("").to_string();
        let Some(kind) = KINDS.iter().find(|(k, _)| *k == skind).map(|(_, v)| *v) else {
            warnings.push(format!("{sid}: unsupported legacy widget '{skind}'"));
            continue;
        };
        let binding = truthy_str(&get("sensor_id"))
            .or_else(|| bindings.and_then(|b| b.get(&sid)).and_then(Value::as_str).map(str::to_string))
            .unwrap_or_default();
        if !["text", "clock", "date"].contains(&kind) && binding.is_empty() {
            warnings.push(format!("{sid}: sensor binding is missing"));
            continue;
        }
        let name = truthy_str(&get("custom_label")).or_else(|| truthy_str(&get("text"))).unwrap_or_else(|| skind.clone());
        let opacity = get("opacity").as_f64().unwrap_or(255.0) / 255.0;
        let mut raw = Map::new();
        let mut put = |k: &str, v: Value| {
            raw.insert(k.to_string(), v);
        };
        put("id", Value::String(sid.chars().take(64).collect()));
        put("name", Value::String(name));
        put("type", json!(kind));
        for (dst, src) in [("x", "x"), ("y", "y"), ("width", "width"), ("height", "height"), ("rotation", "rotation")] {
            put(dst, get(src));
        }
        put("opacity", json!(opacity));
        for (dst, src) in [("visible", "visible"), ("locked", "locked"), ("z_index", "z_index"), ("group_id", "group_id"), ("text", "text"), ("font_family", "font_family"), ("font_size", "font_size"), ("font_weight", "font_weight")] {
            put(dst, get(src));
        }
        put("alignment", get("align"));
        put("vertical_alignment", get("vertical_align"));
        put("text_color", get("color"));
        put("background_color", Value::String(truthy_str(&get("background")).unwrap_or_else(|| "transparent".into())));
        put("border_color", Value::String(truthy_str(&get("border_color")).unwrap_or_else(|| "transparent".into())));
        put("border_width", get("border_width"));
        put("padding", get("padding"));
        put("sensor_binding", Value::String(binding));
        put("unit", get("unit"));
        put("decimal_precision", get("decimals"));
        put("prefix", get("prefix"));
        put("suffix", get("suffix"));
        put("minimum", get("minimum"));
        put("maximum", get("maximum"));
        raw.retain(|k, _| ELEMENT_FIELDS.contains(&k.as_str()));
        match ThemeElement::from_value(&Value::Object(raw)) {
            Ok(el) => elements.push(el),
            Err(e) => warnings.push(format!("{sid}: {e}")),
        }
    }
    let target = layout.get("target").and_then(Value::as_str).unwrap_or("");
    let preset = if target == "0416:5408" || target == "0416:5302" { target } else { "custom" };
    let original = layout.clone();
    let theme_value = json!({
        "id": theme_id,
        "name": layout.get("name").cloned().unwrap_or(Value::Null),
        "canvas": {"width": layout.get("width").cloned().unwrap_or(Value::Null), "height": layout.get("height").cloned().unwrap_or(Value::Null), "preset": preset, "scale_mode": "contain"},
        "elements": elements.iter().map(ThemeElement::to_value).collect::<Vec<_>>(),
        "description": "Migrated non-destructively from a legacy Hardware Monitor layout.",
        "background_color": layout.get("background").cloned().unwrap_or_else(|| json!("#090d14")),
        "metadata": {"legacy_monitor_layout": original.clone(), "migration_warnings": warnings.clone(), "oni_engine": {"minimum_version": 2, "capabilities": ["basic-elements", "graphs", "groups"]}},
    });
    let theme = SensorTheme::from_value(&theme_value)?;
    Ok(LegacyMigrationResult { theme: Some(theme), warnings, original })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn migrates_supported_widgets() {
        let layout = json!({"name": "Old", "target": "0416:5302", "width": 1280, "height": 480, "background": "#000000",
            "elements": [
                {"kind": "text value", "x": 10, "y": 20, "id": "a1", "sensor_id": "cpu.temperature", "unit": "°C"},
                {"kind": "static label", "x": 10, "y": 90, "id": "a2", "text": "CPU"},
                {"kind": "gauge", "x": 10, "y": 90, "id": "a3"},
                {"kind": "weird", "x": 0, "y": 0, "id": "a4"}],
            "bindings": {"a3": "gpu.usage"}});
        let r = migrate_monitor_layout(&layout, "legacy-old").unwrap();
        let theme = r.theme.unwrap();
        assert_eq!(theme.elements.len(), 3);
        assert_eq!(r.warnings, vec!["a4: unsupported legacy widget 'weird'".to_string()]);
        assert_eq!(theme.elements[2].sensor_binding, "gpu.usage");
        assert_eq!(theme.metadata["legacy_monitor_layout"], layout);
    }
}
