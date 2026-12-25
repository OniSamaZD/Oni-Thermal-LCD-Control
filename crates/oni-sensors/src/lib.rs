//! Unified, read-only hardware sensor engine (port of the Python `sensors` package).
//!
//! Providers never write: shared memory is opened with FILE_MAP_READ only and only while polled,
//! driver libraries (nvml.dll, pdh.dll) are loaded from System32. A failing provider reports its
//! health and never affects another provider or the LCD output.

pub mod decode;
pub mod manager;
pub mod model;
pub mod provider;
pub mod providers;
#[cfg(windows)]
pub mod windows;

pub use manager::{CachedSensorService, SEMANTIC_ALIASES, SemanticResolverCache, SensorManager, SensorSnapshot, rank_semantic_sensors, resolve_semantic_sensor};
pub use model::{SensorDefinition, SensorValue, Value};
pub use provider::{PollError, ProviderHealth, ProviderStatus, SensorProvider, Source};
pub use providers::standard_providers;
