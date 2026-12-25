//! Built-in and per-user storage for sensor themes (`sensor_theme_store.py`).

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use crate::package::{export_theme_package, import_theme_package};
use crate::theme::{SensorTheme, ThemeCanvas, ThemeValidationError, display_preset, validate_theme};

type Result<T> = std::result::Result<T, ThemeValidationError>;
fn err<T>(m: impl Into<String>) -> Result<T> { Err(ThemeValidationError(m.into())) }

static BUILTIN_JSON: &str = include_str!("../data/builtin-themes.json");

/// The code-generated first-party presets (`BUILTIN_SENSOR_THEMES`), exported once from the Python app.
pub fn builtin_sensor_themes() -> &'static [SensorTheme] {
    static THEMES: OnceLock<Vec<SensorTheme>> = OnceLock::new();
    THEMES.get_or_init(|| {
        let raw: serde_json::Value = serde_json::from_str(BUILTIN_JSON).expect("bundled builtin themes");
        raw.as_array().expect("array").iter().map(|t| SensorTheme::from_value(t).expect("valid builtin theme")).collect()
    })
}

/// Categories of the first-party families, in order (`BUILTIN_THEME_CATEGORIES`).
pub const BUILTIN_THEME_CATEGORIES: [&str; 7] = ["Cyberpunk / Neon", "Minimal / OLED", "Sci-Fi / HUD", "Industrial", "Gaming", "Elegant", "ONI Signature"];

/// `%LOCALAPPDATA%\OniThermalLcd\sensor-themes`.
pub fn default_user_theme_directory() -> PathBuf {
    if let Some(dir) = settings_dir_override() {
        return dir.join("sensor-themes");
    }
    let base = std::env::var_os("LOCALAPPDATA").map(PathBuf::from).or_else(home_dir).unwrap_or_else(|| PathBuf::from("."));
    base.join("OniThermalLcd").join("sensor-themes")
}

/// `ONI_LCD_SETTINGS_DIR` (same override as oni-core's `app_data_dir`): the whole data folder.
pub fn settings_dir_override() -> Option<PathBuf> { std::env::var_os("ONI_LCD_SETTINGS_DIR").filter(|d| !d.is_empty()).map(PathBuf::from) }

fn home_dir() -> Option<PathBuf> { std::env::var_os("USERPROFILE").or_else(|| std::env::var_os("HOME")).map(PathBuf::from) }

/// `assets/sensor-themes` next to the executable (or in this crate during development).
pub fn default_builtin_theme_directory() -> PathBuf {
    if let Ok(exe) = std::env::current_exe()
        && let Some(dir) = exe.parent() {
            let candidate = dir.join("assets").join("sensor-themes");
            if candidate.is_dir() {
                return candidate;
            }
        }
    Path::new(env!("CARGO_MANIFEST_DIR")).join("assets").join("sensor-themes")
}

fn slug(value: &str) -> String {
    let mut out = String::new();
    let mut dash = false;
    for c in value.to_lowercase().chars() {
        if c.is_ascii_lowercase() || c.is_ascii_digit() {
            out.push(c);
            dash = false;
        } else if !dash {
            out.push('-');
            dash = true;
        }
    }
    let trimmed: String = out.trim_matches('-').chars().take(56).collect();
    if trimmed.is_empty() { "untitled-theme".into() } else { trimmed }
}

#[derive(Debug, Clone, PartialEq)]
pub struct StoredTheme {
    pub theme: SensorTheme,
    pub root: PathBuf,
    pub built_in: bool,
}

#[derive(Debug, Clone, PartialEq)]
pub struct ThemeLoadIssue {
    pub path: PathBuf,
    pub error: String,
}

/// Relative paths of every file under assets/, fonts/ and media/ of a theme folder.
pub fn theme_resources(root: &Path) -> HashSet<String> {
    let mut out = HashSet::new();
    for folder in ["assets", "fonts", "media"] {
        let dir = root.join(folder);
        if dir.is_dir() {
            collect(&dir, &format!("{folder}/"), &mut out);
        }
    }
    out
}

fn collect(dir: &Path, prefix: &str, out: &mut HashSet<String>) {
    let Ok(entries) = std::fs::read_dir(dir) else { return };
    for entry in entries.flatten() {
        let path = entry.path();
        let name = entry.file_name().to_string_lossy().to_string();
        if path.is_dir() {
            collect(&path, &format!("{prefix}{name}/"), out);
        } else if path.is_file() {
            out.insert(format!("{prefix}{name}"));
        }
    }
}

pub fn write_atomic(target: &Path, data: &[u8]) -> std::io::Result<()> {
    let tmp = target.with_extension(format!("{}.tmp", target.extension().map(|e| e.to_string_lossy().to_string()).unwrap_or_default()));
    std::fs::write(&tmp, data)?;
    std::fs::rename(&tmp, target)
}

pub struct SensorThemeStore {
    pub user_directory: PathBuf,
    pub builtin_directory: PathBuf,
    include_generated_builtins: bool,
    pub issues: Vec<ThemeLoadIssue>,
}

impl SensorThemeStore {
    /// `SensorThemeStore(user_directory, builtin_directory)`; generated presets are listed only when the
    /// default built-in directory is used, like the Python store.
    pub fn new(user_directory: Option<PathBuf>, builtin_directory: Option<PathBuf>) -> Self {
        Self {
            include_generated_builtins: builtin_directory.is_none(),
            user_directory: user_directory.unwrap_or_else(default_user_theme_directory),
            builtin_directory: builtin_directory.unwrap_or_else(default_builtin_theme_directory),
            issues: Vec::new(),
        }
    }

    /// Generated presets plus the given folder of disk themes.
    pub fn with_builtins(user_directory: PathBuf, builtin_directory: PathBuf) -> Self {
        Self { include_generated_builtins: true, user_directory, builtin_directory, issues: Vec::new() }
    }

    pub fn read(path: &Path) -> Result<SensorTheme> {
        let text = std::fs::read_to_string(path).map_err(|_| ThemeValidationError(format!("could not read sensor theme: {}", path.file_name().unwrap_or_default().to_string_lossy())))?;
        let raw: serde_json::Value = serde_json::from_str(&text).map_err(|_| ThemeValidationError(format!("could not read sensor theme: {}", path.file_name().unwrap_or_default().to_string_lossy())))?;
        let theme = SensorTheme::from_value(&raw)?;
        let root = path.parent().unwrap_or(Path::new("."));
        validate_theme(&theme, &theme_resources(root), false)?;
        Ok(theme)
    }

    fn list_dir(&mut self, directory: &Path, built_in: bool) -> Vec<StoredTheme> {
        if !directory.is_dir() {
            return Vec::new();
        }
        self.issues.retain(|issue| !issue.path.starts_with(directory));
        let mut dirs: Vec<PathBuf> = std::fs::read_dir(directory).map(|it| it.flatten().map(|e| e.path()).collect()).unwrap_or_default();
        dirs.sort();
        let mut out = Vec::new();
        for dir in dirs {
            let path = dir.join("theme.json");
            if !path.is_file() || dir.file_name().is_some_and(|n| n.to_string_lossy().starts_with(".import-")) {
                continue;
            }
            match Self::read(&path) {
                Ok(theme) => out.push(StoredTheme { theme, root: dir.clone(), built_in }),
                Err(e) => self.issues.push(ThemeLoadIssue { path, error: e.0 }),
            }
        }
        out
    }

    pub fn list_builtin(&mut self) -> Vec<StoredTheme> {
        let dir = self.builtin_directory.clone();
        let disk = self.list_dir(&dir, true);
        if !self.include_generated_builtins {
            return disk;
        }
        let existing: HashSet<String> = disk.iter().map(|t| t.theme.id.clone()).collect();
        let mut out = disk;
        out.extend(builtin_sensor_themes().iter().filter(|t| !existing.contains(&t.id)).map(|t| StoredTheme { theme: t.clone(), root: dir.join(&t.id), built_in: true }));
        out
    }

    pub fn list_user(&mut self) -> Vec<StoredTheme> {
        let dir = self.user_directory.clone();
        self.list_dir(&dir, false)
    }

    pub fn get(&mut self, theme_id: &str) -> Result<StoredTheme> {
        let user = self.user_directory.join(theme_id).join("theme.json");
        if user.is_file() {
            return Ok(StoredTheme { theme: Self::read(&user)?, root: self.user_directory.join(theme_id), built_in: false });
        }
        self.list_builtin().into_iter().find(|s| s.theme.id == theme_id).ok_or_else(|| ThemeValidationError(format!("'{theme_id}'")))
    }

    pub fn create(&mut self, name: &str, preset: &str, width: Option<u32>, height: Option<u32>) -> Result<SensorTheme> {
        let (width, height) = match display_preset(preset) {
            Some((w, h)) => (Some(w), Some(h)),
            None if preset != "custom" => return err(format!("unknown display preset: {preset}")),
            None => (width, height),
        };
        let (Some(width), Some(height)) = (width, height) else { return err("custom canvas requires width and height") };
        let base = slug(name);
        let mut theme_id = base.clone();
        let mut index = 2;
        let existing: HashSet<String> = self.list_builtin().into_iter().chain(self.list_user()).map(|s| s.theme.id).collect();
        while existing.contains(&theme_id) {
            theme_id = format!("{base}-{index}");
            index += 1;
        }
        let mut theme = SensorTheme::new(&theme_id, name, ThemeCanvas::new(width as i64, height as i64, preset, "contain")?)?;
        theme.metadata.insert("oni_engine".into(), serde_json::json!({"minimum_version": 1, "capabilities": []}));
        Ok(theme)
    }

    pub fn save(&mut self, theme: &SensorTheme) -> Result<PathBuf> {
        let destination = self.user_directory.join(&theme.id);
        std::fs::create_dir_all(&destination).map_err(|e| ThemeValidationError(e.to_string()))?;
        validate_theme(theme, &theme_resources(&destination), false)?;
        let target = destination.join("theme.json");
        write_atomic(&target, crate::py::text_mode(&theme.to_json_pretty()).as_bytes()).map_err(|e| ThemeValidationError(e.to_string()))?;
        Ok(target)
    }

    pub fn duplicate(&mut self, theme_id: &str, new_name: &str) -> Result<SensorTheme> {
        let source = self.get(theme_id)?;
        let c = &source.theme.canvas;
        let duplicate = self.create(new_name, &c.preset, Some(c.width), Some(c.height))?;
        let mut raw = source.theme.to_value();
        raw["id"] = serde_json::json!(duplicate.id);
        raw["name"] = serde_json::json!(new_name);
        let duplicate = SensorTheme::from_value(&raw)?;
        let destination = self.user_directory.join(&duplicate.id);
        if destination.exists() {
            return err(format!("theme folder already exists: {}", destination.display()));
        }
        std::fs::create_dir_all(&destination).map_err(|e| ThemeValidationError(e.to_string()))?;
        for folder in ["assets", "fonts", "media"] {
            let src = source.root.join(folder);
            if src.is_dir() {
                copy_tree(&src, &destination.join(folder)).map_err(|e| ThemeValidationError(e.to_string()))?;
            }
        }
        self.save(&duplicate)?;
        Ok(duplicate)
    }

    pub fn rename(&mut self, theme_id: &str, new_name: &str) -> Result<SensorTheme> {
        let stored = self.get(theme_id)?;
        if stored.built_in {
            return err("built-in themes cannot be renamed; duplicate one first");
        }
        let mut raw = stored.theme.to_value();
        raw["name"] = serde_json::json!(new_name);
        let renamed = SensorTheme::from_value(&raw)?;
        self.save(&renamed)?;
        Ok(renamed)
    }

    pub fn delete(&mut self, theme_id: &str) -> Result<()> {
        let stored = self.get(theme_id)?;
        if stored.built_in {
            return err("built-in themes cannot be deleted");
        }
        std::fs::remove_dir_all(&stored.root).map_err(|e| ThemeValidationError(e.to_string()))
    }

    pub fn import_package(&mut self, path: &Path) -> Result<SensorTheme> { import_theme_package(path, &self.user_directory).map(|(t, _)| t) }

    pub fn export_package(&mut self, theme_id: &str, path: &Path, preview: Option<&image::RgbaImage>) -> Result<PathBuf> {
        let stored = self.get(theme_id)?;
        export_theme_package(&stored.theme, path, Some(&stored.root), preview)
    }
}

pub fn copy_tree(src: &Path, dst: &Path) -> std::io::Result<()> {
    std::fs::create_dir_all(dst)?;
    for entry in std::fs::read_dir(src)? {
        let entry = entry?;
        let target = dst.join(entry.file_name());
        if entry.path().is_dir() { copy_tree(&entry.path(), &target)? } else { std::fs::copy(entry.path(), target).map(|_| ())? }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn slugs_like_python() {
        assert_eq!(slug("My Theme!"), "my-theme");
        assert_eq!(slug("***"), "untitled-theme");
    }
    #[test]
    fn builtins_parse() { assert_eq!(builtin_sensor_themes().len(), 38); }
}
