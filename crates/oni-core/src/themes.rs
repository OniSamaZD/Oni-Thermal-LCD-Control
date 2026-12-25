//! Theme names (`themes.py`): the persisted `theme_name` must be one of these, otherwise ONI Blue.

pub const THEME_NAMES: [&str; 7] = ["ONI Blue", "Crimson", "Cyberpunk", "Neon Purple", "Emerald", "Monochrome", "ONI Celestial"];
pub const DEFAULT_THEME: &str = "ONI Blue";
pub const CELESTIAL_THEME: &str = "ONI Celestial";

pub fn normalize_theme_name(value: &str) -> &'static str {
    THEME_NAMES.iter().copied().find(|n| *n == value).unwrap_or(DEFAULT_THEME)
}
