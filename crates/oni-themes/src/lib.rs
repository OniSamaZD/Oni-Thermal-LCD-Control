//! ONI sensor themes, Studio 2 documents and the Display Studio document model.
//!
//! Ported from the Python app (`sensor_theme*.py`, `studio2/`, `studio/document.py`, `theme_package.py`,
//! `profile_package.py`, `theme_media.py`). Every file format reads and writes exactly as in the Python
//! app, so existing user themes, Studio 2 documents and packages load unchanged.
// Ports keep the Python signatures/shapes (exact rasteriser and blur ports take many scalar args).
#![allow(clippy::type_complexity, clippy::too_many_arguments, clippy::large_enum_variant)]

pub mod media;
pub mod migration;
pub mod package;
pub mod pil;
pub mod profiles;
pub mod py;
pub mod render;
pub mod runtime;
pub mod sensor;
pub mod store;
pub mod studio;
pub mod studio2;
pub mod text;
pub mod theme;

pub use render::{History, HistorySample, RenderOptions, SensorThemeRenderer};
pub use sensor::{ResolvedSensor, SensorRecord, SensorScalar, SensorSource, ValueMap, format_sensor_value, sample_sensor_values};
pub use text::FontLibrary;
pub use theme::{SensorTheme, ThemeCanvas, ThemeElement, ThemeValidationError};
