//! `sensors/provider.py`: failure-containing provider boundary with health reporting.

use std::time::Instant;

use crate::model::{SensorValue, now_seconds};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ProviderHealth {
    Available,
    Unavailable,
    Stale,
    Reconnecting,
    Error,
    MissingSoftware,
    Unsupported,
}

impl ProviderHealth {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Available => "available", Self::Unavailable => "unavailable", Self::Stale => "stale", Self::Reconnecting => "reconnecting",
            Self::Error => "error", Self::MissingSoftware => "missing_software", Self::Unsupported => "unsupported",
        }
    }
}

/// Why a read failed (maps to the Python exception classes).
#[derive(Debug, Clone, PartialEq, Eq, thiserror::Error)]
pub enum PollError {
    /// A required driver/package/companion application is absent.
    #[error("{0}")]
    MissingSoftware(String),
    /// The API exists but this hardware cannot supply the data.
    #[error("{0}")]
    Unsupported(String),
    /// Not there right now (mapping closed, app not running): FileNotFoundError/PermissionError.
    #[error("{0}")]
    NotFound(String),
    /// Corrupt data or any other failure.
    #[error("{0}")]
    Other(String),
}

#[derive(Debug, Clone, PartialEq)]
pub struct ProviderStatus {
    pub name: String,
    pub available: bool,
    pub last_error: String,
    pub latency_ms: f64,
    pub values_read: usize,
    pub health: ProviderHealth,
    pub last_success_timestamp: f64,
}

/// The read itself; implemented per provider.
pub trait Source: Send {
    fn name(&self) -> &str;
    fn read(&mut self) -> Result<Vec<SensorValue>, PollError>;
    fn version(&self) -> String { "unknown".into() }
    fn close(&mut self) {}
}

pub struct SensorProvider {
    pub source: Box<dyn Source>,
    pub status: ProviderStatus,
    ever_available: bool,
}

impl SensorProvider {
    pub fn new(source: Box<dyn Source>) -> Self {
        let name = source.name().to_string();
        Self { source, status: ProviderStatus { name, available: false, last_error: String::new(), latency_ms: 0.0, values_read: 0, health: ProviderHealth::Unavailable, last_success_timestamp: 0.0 }, ever_available: false }
    }
    pub fn name(&self) -> &str { &self.status.name }

    pub fn poll(&mut self) -> Vec<SensorValue> {
        let started = Instant::now();
        let result = self.source.read();
        let latency_ms = started.elapsed().as_secs_f64() * 1000.0;
        let last_success = self.status.last_success_timestamp;
        match result {
            Ok(values) => {
                self.ever_available = true;
                self.status = ProviderStatus { name: self.status.name.clone(), available: true, last_error: String::new(), latency_ms, values_read: values.len(), health: ProviderHealth::Available, last_success_timestamp: now_seconds() };
                values
            }
            Err(e) => {
                let health = match &e {
                    PollError::MissingSoftware(_) => ProviderHealth::MissingSoftware,
                    PollError::Unsupported(_) => ProviderHealth::Unsupported,
                    PollError::NotFound(_) => if self.ever_available { ProviderHealth::Reconnecting } else { ProviderHealth::Unavailable },
                    PollError::Other(_) => ProviderHealth::Error,
                };
                self.status = ProviderStatus { name: self.status.name.clone(), available: false, last_error: e.to_string(), latency_ms, values_read: 0, health, last_success_timestamp: last_success };
                Vec::new()
            }
        }
    }
}
