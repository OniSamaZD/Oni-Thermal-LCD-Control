//! Sensor values as themes see them: resolved logical bindings (`ResolvedSensor`), the value formatting
//! of `format_sensor_value`, and resolvers over a plain value map or over provider sensor records.

use std::collections::HashMap;

use crate::py::fixed;
use crate::theme::{ThemeElement, binding_alias};

/// A sensor reading: numbers, text (models) or booleans.
#[derive(Debug, Clone, PartialEq)]
pub enum SensorScalar {
    Int(i64),
    Float(f64),
    Text(String),
    Bool(bool),
}

impl SensorScalar {
    /// `float(value)`; None when Python would raise.
    pub fn as_f64(&self) -> Option<f64> {
        match self {
            Self::Int(i) => Some(*i as f64),
            Self::Float(f) => Some(*f),
            Self::Bool(b) => Some(*b as i64 as f64),
            Self::Text(t) => t.trim().parse::<f64>().ok(),
        }
    }
    /// Python `isinstance(value, (int, float)) and not isinstance(value, bool)`.
    pub fn is_number(&self) -> bool { matches!(self, Self::Int(_) | Self::Float(_)) }
    pub fn from_json(v: &serde_json::Value) -> Option<Self> {
        match v {
            serde_json::Value::Bool(b) => Some(Self::Bool(*b)),
            serde_json::Value::Number(n) => Some(if let Some(i) = n.as_i64() { Self::Int(i) } else { Self::Float(n.as_f64()?) }),
            serde_json::Value::String(s) => Some(Self::Text(s.clone())),
            _ => None,
        }
    }
}

impl From<f64> for SensorScalar {
    fn from(v: f64) -> Self { Self::Float(v) }
}
impl From<i64> for SensorScalar {
    fn from(v: i64) -> Self { Self::Int(v) }
}
impl From<&str> for SensorScalar {
    fn from(v: &str) -> Self { Self::Text(v.into()) }
}

/// One resolved logical binding.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct ResolvedSensor {
    pub binding: String,
    pub value: Option<SensorScalar>,
    pub unit: String,
    pub label: String,
    pub available: bool,
}

impl ResolvedSensor {
    pub fn missing(binding: &str) -> Self { Self { binding: binding.into(), ..Default::default() } }
    pub fn value(binding: &str, value: SensorScalar) -> Self { Self { binding: binding.into(), value: Some(value), available: true, ..Default::default() } }
}

/// `format_sensor_value(element, sensor)`.
pub fn format_sensor_value(element: &ThemeElement, sensor: &ResolvedSensor) -> String {
    let Some(value) = sensor.value.as_ref().filter(|_| sensor.available) else { return element.unavailable_text.clone() };
    let body = match value {
        SensorScalar::Bool(b) => if *b { "True".into() } else { "False".into() },
        SensorScalar::Int(i) => fixed(*i as f64, element.decimal_precision as usize),
        SensorScalar::Float(f) => fixed(*f, element.decimal_precision as usize),
        SensorScalar::Text(t) => t.clone(),
    };
    let unit = if element.unit.is_empty() { sensor.unit.as_str() } else { element.unit.as_str() };
    format!("{}{}{}{}", element.prefix, body, unit, element.suffix)
}

/// Anything that turns logical bindings into readings.
pub trait SensorSource {
    fn resolve(&self, binding: &str) -> ResolvedSensor;
}

/// A plain mapping of binding -> value (the Python `Mapping` path, used by previews, tests and sample data).
#[derive(Debug, Clone, Default)]
pub struct ValueMap(pub HashMap<String, Option<SensorScalar>>);

impl ValueMap {
    pub fn new() -> Self { Self::default() }
    pub fn set(&mut self, binding: &str, value: impl Into<SensorScalar>) -> &mut Self {
        self.0.insert(binding.into(), Some(value.into()));
        self
    }
    pub fn from_json(v: &serde_json::Value) -> Self {
        let mut out = Self::new();
        if let Some(m) = v.as_object() {
            for (k, v) in m {
                out.0.insert(k.clone(), SensorScalar::from_json(v));
            }
        }
        out
    }
}

impl SensorSource for ValueMap {
    fn resolve(&self, binding: &str) -> ResolvedSensor {
        match self.0.get(binding) {
            Some(Some(v)) => ResolvedSensor::value(binding, v.clone()),
            Some(None) => ResolvedSensor::missing(binding),
            None => ResolvedSensor::missing(binding),
        }
    }
}

/// Already resolved values (what the runtime passes to the renderer).
impl SensorSource for HashMap<String, ResolvedSensor> {
    fn resolve(&self, binding: &str) -> ResolvedSensor { self.get(binding).cloned().unwrap_or_else(|| ResolvedSensor::missing(binding)) }
}

/// One provider measurement (the parts of `sensors.SensorValue` that binding resolution reads).
#[derive(Debug, Clone, PartialEq)]
pub struct SensorRecord {
    pub provider: String,
    pub id: String,
    pub name: String,
    pub category: String,
    pub unit: String,
    pub canonical_key: String,
    pub value: Option<SensorScalar>,
    pub valid: bool,
}

impl SensorRecord {
    pub fn qualified_id(&self) -> String { format!("{}:{}", self.provider, self.id) }
    /// `SensorValue.is_usable()`: valid with a value.
    pub fn is_usable(&self) -> bool { self.valid && self.value.is_some() }
    fn resolved(&self, binding: &str) -> ResolvedSensor {
        let available = self.valid && self.value.is_some();
        ResolvedSensor { binding: binding.into(), value: if available { self.value.clone() } else { None }, unit: self.unit.clone(), label: self.name.clone(), available }
    }
}

/// Semantic match of a sensor-manager alias (e.g. "gpu_temp") among candidate records.
/// The sensors crate supplies the ranking used by the live app; `simple_semantic` is a fallback.
pub type SemanticMatcher = fn(&str, &[&SensorRecord]) -> Option<usize>;

/// Keyword fallback for the semantic matcher (used when no sensors crate ranking is plugged in).
pub fn simple_semantic(alias: &str, records: &[&SensorRecord]) -> Option<usize> {
    let terms: Vec<&str> = alias.split('_').collect();
    records.iter().position(|r| {
        let hay = format!("{} {} {} {}", r.name, r.category, r.canonical_key, r.id).to_lowercase();
        terms.iter().all(|t| hay.contains(&t.replace("temp", "temp")))
    })
}

/// `SensorBindingResolver._resolve_records` over a snapshot of provider records.
pub struct RecordSource<'a> {
    pub records: Vec<&'a SensorRecord>,
    pub semantic: SemanticMatcher,
}

impl<'a> RecordSource<'a> {
    pub fn new(records: &'a [SensorRecord], semantic: SemanticMatcher) -> Self { Self { records: records.iter().filter(|r| r.is_usable()).collect(), semantic } }
}

impl SensorSource for RecordSource<'_> {
    fn resolve(&self, binding: &str) -> ResolvedSensor {
        // An explicit provider identity is unambiguous.
        if let Some(direct) = self.records.iter().find(|r| r.qualified_id() == binding || r.id == binding) {
            return direct.resolved(binding);
        }
        let alias = binding_alias(binding);
        let canonical: Vec<&SensorRecord> = self.records.iter().copied().filter(|r| r.canonical_key == binding).collect();
        if canonical.len() == 1 {
            return canonical[0].resolved(binding);
        }
        if canonical.len() > 1 {
            if let Some(alias) = alias {
                if let Some(i) = (self.semantic)(alias, &canonical) {
                    return canonical[i].resolved(binding);
                }
            }
            return canonical[0].resolved(binding);
        }
        if let Some(alias) = alias {
            if let Some(i) = (self.semantic)(alias, &self.records) {
                return self.records[i].resolved(binding);
            }
        }
        ResolvedSensor::missing(binding)
    }
}

/// The demonstration values the editor and gallery previews use (`studio.common.SAMPLE_SENSOR_VALUES`).
pub fn sample_sensor_values() -> ValueMap {
    let mut m = ValueMap::new();
    m.set("cpu.model", "DEMONSTRATION CPU").set("gpu.model", "DEMONSTRATION GPU")
        .set("cpu.temperature", 64.2).set("cpu.usage", 57i64).set("cpu.clock", 5125i64)
        .set("cpu.package_power", 121i64).set("gpu.temperature", 70.5).set("gpu.hotspot", 82i64)
        .set("gpu.usage", 76i64).set("gpu.clock", 2670i64).set("gpu.memory_clock", 10501i64)
        .set("gpu.memory_usage", 44i64).set("gpu.memory_used", 10.6).set("gpu.memory_total", 24i64)
        .set("gpu.power", 286i64).set("gpu.fan_speed", 1480i64).set("memory.usage", 62i64).set("memory.total", 64i64)
        .set("storage.temperature", 43i64).set("network.download", 84.3).set("network.upload", 11.8)
        .set("game.fps", 142i64).set("game.fps_1_low", 97i64).set("game.frametime", 7.1)
        .set("cooling.fan_speed", 1180i64).set("cooling.pump_speed", 2460i64);
    m
}
