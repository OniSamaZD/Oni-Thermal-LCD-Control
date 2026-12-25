//! `sensors/models.py`.

use std::time::{SystemTime, UNIX_EPOCH};

pub fn now_seconds() -> f64 { SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0) }

/// A reading: number, text (e.g. "CPU Model") or missing.
#[derive(Debug, Clone, PartialEq)]
pub enum Value {
    Number(f64),
    Text(String),
    None,
}

impl Value {
    pub fn as_f64(&self) -> Option<f64> { if let Self::Number(n) = self { Some(*n) } else { None } }
    pub fn is_none(&self) -> bool { matches!(self, Self::None) }
}

impl From<f64> for Value {
    fn from(v: f64) -> Self { Self::Number(v) }
}
impl From<&str> for Value {
    fn from(v: &str) -> Self { Self::Text(v.into()) }
}

/// Stable metadata for one provider measurement.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct SensorDefinition {
    pub id: String,
    pub provider: String,
    pub name: String,
    pub category: String,
    pub unit: String,
    pub canonical_key: String,
    pub description: String,
}

pub fn normalise_key(parts: &[&str]) -> String {
    parts.iter().map(|p| p.chars().filter(|c| c.is_alphanumeric()).flat_map(char::to_lowercase).collect::<String>()).collect::<Vec<_>>().join(".")
}

impl SensorDefinition {
    pub fn new(id: &str, provider: &str, name: &str, category: &str, unit: &str, canonical_key: &str) -> Self {
        Self { id: id.into(), provider: provider.into(), name: name.into(), category: if category.is_empty() { "Other".into() } else { category.into() }, unit: unit.into(), canonical_key: canonical_key.into(), description: String::new() }
    }
    pub fn qualified_id(&self) -> String { format!("{}:{}", self.provider, self.id) }
    pub fn dedup_key(&self) -> String { if self.canonical_key.is_empty() { normalise_key(&[&self.category, &self.name, &self.unit]) } else { self.canonical_key.clone() } }
}

#[derive(Debug, Clone, PartialEq)]
pub struct SensorValue {
    pub definition: SensorDefinition,
    pub value: Value,
    pub timestamp: f64,
    pub valid: bool,
    pub error: String,
}

impl SensorValue {
    /// Non-finite numbers are recorded as invalid.
    pub fn now(definition: SensorDefinition, value: Value) -> Self { Self::at(definition, value, now_seconds()) }
    pub fn at(definition: SensorDefinition, value: Value, timestamp: f64) -> Self {
        let (valid, error) = match &value { Value::Number(n) if !n.is_finite() => (false, "non-finite value".to_string()), _ => (true, String::new()) };
        Self { definition, value, timestamp, valid, error }
    }
    pub fn id(&self) -> &str { &self.definition.id }
    pub fn provider(&self) -> &str { &self.definition.provider }
    pub fn name(&self) -> &str { &self.definition.name }
    pub fn category(&self) -> &str { &self.definition.category }
    pub fn unit(&self) -> &str { &self.definition.unit }
    pub fn is_stale(&self, now: f64, max_age_seconds: f64) -> bool { now - self.timestamp > max_age_seconds.max(0.1) }
    pub fn is_usable(&self, now: f64, max_age_seconds: f64) -> bool { self.valid && !self.value.is_none() && !self.is_stale(now, max_age_seconds) }
}
