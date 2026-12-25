//! Display profile packages: the portable profile bundle (`theme_package.py`, format "oni-thermal-theme") and the
//! single-display `.oniprofile` package with hardware compatibility classification (`profile_package.py`).
//!
//! Display profiles stay JSON objects with the `settings.DisplayProfile` fields (unknown keys are rejected like
//! `DisplayProfile(**raw)`), so packages written by the Python app import unchanged and vice versa.

use std::collections::{BTreeMap, BTreeSet};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};

use crate::theme::{python_json_pretty, python_json_pretty_ascii};

#[derive(Debug, thiserror::Error)]
#[error("{0}")]
pub struct PackageError(pub String);

type Result<T> = std::result::Result<T, PackageError>;

fn perr<T>(m: impl Into<String>) -> Result<T> { Err(PackageError(m.into())) }
fn io(e: impl std::fmt::Display) -> PackageError { PackageError(e.to_string()) }

/// `DisplayProfile` fields and defaults, in dataclass order.
pub fn display_profile_defaults() -> Map<String, Value> {
    match json!({"media": "", "fit_mode": "Fit", "rotation": 0, "fps": "Auto", "playing": false, "pan_x": 0, "pan_y": 0, "zoom": 1.0,
        "quality": "Balanced", "brightness": 100, "desired_playback_state": "", "output_mode": "media", "sensor_template": "",
        "preview_scale": 100, "media_type": "", "media_by_type": {}, "sensor_theme_id": "", "sensor_theme_fps": 2, "theme_overlay_opacity": 1.0}) {
        Value::Object(m) => m,
        _ => unreachable!(),
    }
}

/// `asdict(DisplayProfile(**raw))`: defaults filled in, unknown keys rejected.
pub fn display_profile(raw: &Value) -> Result<Map<String, Value>> {
    let obj = raw.as_object().ok_or_else(|| PackageError("DisplayProfile() argument after ** must be a mapping".into()))?;
    let mut out = display_profile_defaults();
    for (k, v) in obj {
        if !out.contains_key(k) {
            return perr(format!("DisplayProfile.__init__() got an unexpected keyword argument '{k}'"));
        }
        out.insert(k.clone(), v.clone());
    }
    Ok(out)
}

fn suffix(name: &str) -> String {
    let base = name.rsplit(['/', '\\']).next().unwrap_or(name);
    match base.rfind('.') {
        Some(i) if i > 0 => base[i..].to_lowercase(),
        _ => String::new(),
    }
}

fn file_name(path: &Path) -> String { path.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default() }

fn write_zip(path: &Path, members: &[(String, Vec<u8>)]) -> Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(io)?;
    }
    let file = std::fs::File::create(path).map_err(io)?;
    let mut zip = zip::ZipWriter::new(file);
    for (name, data) in members {
        zip.start_file(name.as_str(), zip::write::SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated)).map_err(io)?;
        zip.write_all(data).map_err(io)?;
    }
    zip.finish().map_err(io)?;
    Ok(())
}

struct ZipIndex {
    zip: zip::ZipArchive<std::fs::File>,
    entries: BTreeMap<String, (usize, u64, bool)>,
}

impl ZipIndex {
    fn open(path: &Path) -> Result<Self> {
        let file = std::fs::File::open(path).map_err(io)?;
        let mut zip = zip::ZipArchive::new(file).map_err(|e| PackageError(format!("File is not a zip file: {e}")))?;
        let mut entries = BTreeMap::new();
        for i in 0..zip.len() {
            let e = zip.by_index_raw(i).map_err(io)?;
            let name = e.name().map_err(io)?.to_string();
            entries.insert(name, (i, e.size(), e.is_dir()));
        }
        Ok(Self { zip, entries })
    }
    fn read(&mut self, name: &str, limit: u64) -> Result<Vec<u8>> {
        let (i, _, _) = *self.entries.get(name).ok_or_else(|| PackageError(format!("There is no item named '{name}' in the archive")))?;
        let mut out = Vec::new();
        self.zip.by_index(i).map_err(io)?.take(limit).read_to_end(&mut out).map_err(io)?;
        Ok(out)
    }
    fn extract(&mut self, name: &str, dst: &Path) -> Result<()> {
        let (i, _, _) = *self.entries.get(name).ok_or_else(|| PackageError(format!("missing member {name}")))?;
        let mut f = std::fs::File::create(dst).map_err(io)?;
        std::io::copy(&mut self.zip.by_index(i).map_err(io)?, &mut f).map_err(io)?;
        Ok(())
    }
}

fn pure_parts(name: &str) -> Vec<&str> { name.split('/').filter(|p| !p.is_empty() && *p != ".").collect() }

fn is_absolute_posix(name: &str) -> bool { name.starts_with('/') }

fn is_absolute_native(name: &str) -> bool {
    let b = name.as_bytes();
    name.starts_with('/') || name.starts_with('\\') || (b.len() >= 3 && b[1] == b':' && (b[2] == b'\\' || b[2] == b'/'))
}

// ================================================================================================ theme_package.py

pub mod bundle {
    use super::*;

    pub const FORMAT: &str = "oni-thermal-theme";
    pub const VERSION: i64 = 1;
    pub const MAX_PACKAGE_BYTES: u64 = 128 * 1024 * 1024;
    pub const MAX_MEMBER_BYTES: u64 = 32 * 1024 * 1024;
    pub const MAX_MANIFEST_BYTES: u64 = 4 * 1024 * 1024;
    pub const MAX_MEMBERS: usize = 512;
    pub const SAFE_ASSET_SUFFIXES: [&str; 11] = [".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v"];
    pub const DISPLAYS: [&str; 2] = ["0416:5408", "0416:5302"];

    /// The settings a bundle carries (`AppSettings.active_profile`, `.profiles`, `.monitor_layouts`).
    #[derive(Debug, Clone, Default)]
    pub struct ProfileSettings {
        pub active_profile: String,
        /// profile name -> device id -> DisplayProfile fields
        pub profiles: Map<String, Value>,
        pub monitor_layouts: Map<String, Value>,
    }

    /// Write a versioned, portable profile package without touching devices.
    pub fn export_theme(path: &Path, settings: &ProfileSettings, include_media: bool) -> Result<PathBuf> {
        let mut profiles = Map::new();
        for (name, devices) in &settings.profiles {
            let mut out = Map::new();
            for (device, profile) in devices.as_object().into_iter().flatten() {
                out.insert(device.clone(), Value::Object(display_profile(profile)?));
            }
            profiles.insert(name.clone(), Value::Object(out));
        }
        let mut manifest = Map::new();
        manifest.insert("format".into(), json!(FORMAT));
        manifest.insert("version".into(), json!(VERSION));
        manifest.insert("active_profile".into(), json!(settings.active_profile));
        manifest.insert("profiles".into(), Value::Object(profiles));
        manifest.insert("monitor_layouts".into(), Value::Object(settings.monitor_layouts.clone()));
        manifest.insert("media_included".into(), json!(include_media));
        let mut media: Vec<(String, String)> = Vec::new();
        if include_media {
            for devices in manifest["profiles"].as_object_mut().unwrap().values_mut() {
                for profile in devices.as_object_mut().unwrap().values_mut() {
                    let source = PathBuf::from(profile["media"].as_str().unwrap_or(""));
                    if !source.as_os_str().is_empty() && source.is_file() {
                        let key = source.to_string_lossy().to_string();
                        // dict semantics: one archive name per source path (re-assigned names overwrite)
                        let archive = format!("media/{:04}-{}", media.len(), file_name(&source));
                        if let Some(e) = media.iter_mut().find(|(s, _)| *s == key) {
                            e.1 = archive.clone();
                        } else {
                            media.push((key, archive.clone()));
                        }
                        profile["media"] = json!(archive);
                    }
                }
            }
        }
        let mut assets: Vec<(String, String)> = Vec::new();
        let mut include_asset = |raw: &mut Map<String, Value>, key: &str| -> Result<()> {
            let value = raw.get(key).and_then(Value::as_str).unwrap_or("").to_string();
            if value.is_empty() {
                return Ok(());
            }
            let source = PathBuf::from(&value);
            if !source.is_file() {
                return perr(format!("referenced theme asset does not exist: {value}"));
            }
            if !SAFE_ASSET_SUFFIXES.contains(&suffix(&value).as_str()) {
                return perr(format!("unsupported theme asset: {}", file_name(&source)));
            }
            let key_s = source.to_string_lossy().to_string();
            let archive = match assets.iter().find(|(s, _)| *s == key_s) {
                Some((_, a)) => a.clone(),
                None => {
                    let a = format!("assets/{:04}-{}", assets.len(), file_name(&source));
                    assets.push((key_s, a.clone()));
                    a
                }
            };
            raw.insert(key.into(), json!(archive));
            Ok(())
        };
        for layouts in manifest["monitor_layouts"].as_object_mut().unwrap().values_mut() {
            let Some(layouts) = layouts.as_object_mut() else { continue };
            for layout in layouts.values_mut() {
                let Some(layout) = layout.as_object_mut() else { continue };
                include_asset(layout, "background_image")?;
                if let Some(Value::Array(elements)) = layout.get_mut("elements") {
                    for element in elements {
                        if let Some(e) = element.as_object_mut() {
                            include_asset(e, "image")?;
                        }
                    }
                }
            }
        }
        let mut members = vec![("manifest.json".to_string(), python_json_pretty_ascii(&Value::Object(manifest), 2).into_bytes())];
        for (source, archive) in media.iter().chain(assets.iter()) {
            members.push((archive.clone(), std::fs::read(source).map_err(io)?));
        }
        write_zip(path, &members)?;
        Ok(path.to_path_buf())
    }

    fn walk_refs(layouts: &mut Map<String, Value>, f: &mut dyn FnMut(&mut Map<String, Value>, &str) -> Result<()>) -> Result<()> {
        for profile_layouts in layouts.values_mut() {
            let Some(pl) = profile_layouts.as_object_mut() else { continue };
            for layout in pl.values_mut() {
                let Some(layout) = layout.as_object_mut() else { continue };
                f(layout, "background_image")?;
                if let Some(Value::Array(elements)) = layout.get_mut("elements") {
                    for element in elements {
                        if let Some(e) = element.as_object_mut() {
                            f(e, "image")?;
                        }
                    }
                }
            }
        }
        Ok(())
    }

    /// Validate and read a package. Returns data plus compatibility warnings.
    pub fn import_theme(path: &Path, media_directory: Option<&Path>) -> Result<(Value, Vec<String>)> {
        if std::fs::metadata(path).map_err(io)?.len() > MAX_PACKAGE_BYTES {
            return perr("theme package is too large");
        }
        let mut z = ZipIndex::open(path)?;
        if z.entries.len() > MAX_MEMBERS {
            return perr("theme package contains too many files");
        }
        let mut total = 0u64;
        for (name, (_, size, _)) in &z.entries {
            let parts = pure_parts(name);
            if is_absolute_posix(name) || parts.contains(&"..") || name.contains('\\') {
                return perr("unsafe theme package path");
            }
            if *size > MAX_MEMBER_BYTES {
                return perr("theme package member is too large");
            }
            total += size;
            if total > MAX_PACKAGE_BYTES {
                return perr("theme package expands beyond its size limit");
            }
            if name != "manifest.json" && (parts.is_empty() || !["media", "assets"].contains(&parts[0]) || !SAFE_ASSET_SUFFIXES.contains(&suffix(name).as_str())) {
                return perr("unsupported theme package member");
            }
        }
        let names: BTreeSet<String> = z.entries.keys().cloned().collect();
        let Some((_, msize, _)) = z.entries.get("manifest.json").copied() else { return perr("theme package has no manifest") };
        if msize > MAX_MANIFEST_BYTES {
            return perr("theme manifest is too large");
        }
        let raw = z.read("manifest.json", MAX_MANIFEST_BYTES)?;
        let mut data: Value = serde_json::from_slice(&raw).map_err(io)?;
        if data.get("format") != Some(&json!(FORMAT)) || data.get("version") != Some(&json!(VERSION)) {
            return perr("unsupported theme package format/version");
        }
        if !data.get("profiles").is_some_and(Value::is_object) {
            return perr("theme profiles are malformed");
        }
        let mut warnings = Vec::new();
        if data.get("monitor_layouts").is_none() {
            // `data.get("monitor_layouts", {})` (not written back)
        } else if !data["monitor_layouts"].is_object() {
            return perr("theme layouts are malformed");
        }
        let mut layouts = data.get("monitor_layouts").and_then(Value::as_object).cloned().unwrap_or_default();
        for profile_layouts in layouts.values() {
            let Some(pl) = profile_layouts.as_object() else { return perr("theme profile layouts are malformed") };
            for layout in pl.values() {
                let Some(layout) = layout.as_object() else { return perr("theme layout is malformed") };
                validate_asset_reference(layout, "background_image", &names)?;
                if let Some(elements) = layout.get("elements") {
                    for element in elements.as_array().into_iter().flatten() {
                        let Some(e) = element.as_object() else { return perr("theme element is malformed") };
                        validate_asset_reference(e, "image", &names)?;
                    }
                }
            }
        }
        for (profile_name, devices) in data["profiles"].as_object().unwrap() {
            let Some(devices) = devices.as_object() else { return perr(format!("profile '{profile_name}' is malformed")) };
            let mut unknown: Vec<&str> = devices.keys().map(String::as_str).filter(|d| !DISPLAYS.contains(d)).collect();
            if !unknown.is_empty() {
                unknown.sort();
                warnings.push(format!("{profile_name}: unsupported display identities: {}", unknown.join(", ")));
            }
            for (device, raw) in devices {
                if DISPLAYS.contains(&device.as_str()) {
                    display_profile(raw)?;
                }
            }
        }
        if crate::py::truthy(data.get("media_included").unwrap_or(&Value::Null)) {
            if let Some(dir) = media_directory {
                std::fs::create_dir_all(dir).map_err(io)?;
                for devices in data["profiles"].as_object_mut().unwrap().values_mut() {
                    for raw in devices.as_object_mut().unwrap().values_mut() {
                        let member = raw.get("media").and_then(Value::as_str).unwrap_or("").to_string();
                        if member.starts_with("media/") && names.contains(&member) {
                            let dest = dir.join(member.rsplit('/').next().unwrap_or(&member));
                            z.extract(&member, &dest)?;
                            raw["media"] = json!(dest.to_string_lossy());
                        }
                    }
                }
            }
        }
        if let Some(dir) = media_directory {
            let asset_dir = dir.join("theme-assets");
            std::fs::create_dir_all(&asset_dir).map_err(io)?;
            let mut extracted: BTreeMap<String, String> = BTreeMap::new();
            walk_refs(&mut layouts, &mut |raw, key| {
                let member = raw.get(key).and_then(Value::as_str).unwrap_or("").to_string();
                if !member.starts_with("assets/") || !names.contains(&member) {
                    return Ok(());
                }
                if !extracted.contains_key(&member) {
                    let dest = asset_dir.join(member.rsplit('/').next().unwrap_or(&member));
                    z.extract(&member, &dest)?;
                    extracted.insert(member.clone(), dest.to_string_lossy().to_string());
                }
                raw.insert(key.into(), json!(extracted[&member]));
                Ok(())
            })?;
            if data.get("monitor_layouts").is_some() {
                data["monitor_layouts"] = Value::Object(layouts);
            }
        }
        Ok((data, warnings))
    }

    fn validate_asset_reference(raw: &Map<String, Value>, key: &str, names: &BTreeSet<String>) -> Result<()> {
        let Some(value) = raw.get(key) else { return Ok(()) };
        if !crate::py::truthy(value) {
            return Ok(());
        }
        let Some(value) = value.as_str() else { return perr("theme asset reference is malformed") };
        if is_absolute_posix(value) || is_absolute_native(value) || pure_parts(value).contains(&"..") || value.contains('\\') {
            return perr("unsafe theme asset reference");
        }
        if !value.starts_with("assets/") || !names.contains(value) {
            return perr("referenced theme asset is missing");
        }
        Ok(())
    }

    /// `merge_theme(settings, data)`.
    pub fn merge_theme(settings: &mut ProfileSettings, data: &Value) -> Result<()> {
        for (name, devices) in data["profiles"].as_object().into_iter().flatten() {
            let mut out = Map::new();
            for (device, raw) in devices.as_object().into_iter().flatten() {
                if DISPLAYS.contains(&device.as_str()) {
                    out.insert(device.clone(), Value::Object(display_profile(raw)?));
                }
            }
            settings.profiles.insert(name.clone(), Value::Object(out));
        }
        for (k, v) in data.get("monitor_layouts").and_then(Value::as_object).into_iter().flatten() {
            settings.monitor_layouts.insert(k.clone(), v.clone());
        }
        Ok(())
    }
}

// ================================================================================================ profile_package.py

pub mod profile {
    use super::*;

    pub const FORMAT: &str = "oni-profile";
    pub const FORMAT_VERSION: i64 = 1;
    pub const MAX_PACKAGE_BYTES: u64 = 512 * 1024 * 1024;
    pub const MAX_FILE_BYTES: u64 = 256 * 1024 * 1024;
    pub const MAX_FILES: usize = 64;
    pub const MEDIA_EXTENSIONS: [&str; 11] = [".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v"];
    const BACKGROUND_EXTENSIONS: [&str; 4] = [".jpg", ".jpeg", ".png", ".webp"];

    #[derive(Debug, Clone, Copy, PartialEq, Eq)]
    pub enum Compatibility {
        Exact,
        Compatible,
        Mismatch,
        Unknown,
    }

    impl Compatibility {
        pub fn as_str(&self) -> &'static str {
            match self {
                Self::Exact => "EXACT",
                Self::Compatible => "COMPATIBLE",
                Self::Mismatch => "MISMATCH",
                Self::Unknown => "UNKNOWN",
            }
        }
    }

    #[derive(Debug, Clone)]
    pub struct ImportedProfile {
        pub name: String,
        pub source_device: Option<String>,
        pub target_device: String,
        pub compatibility: Compatibility,
        pub profile: Map<String, Value>,
        pub monitor_layout: Option<Value>,
        pub output_mode: String,
        pub sensor_template: String,
        pub preview_scale: i64,
        pub warnings: Vec<String>,
    }

    /// (model, nominal size, encoded size) of the supported displays (`capabilities.DEVICES`).
    pub fn device_info(device_id: &str) -> Option<(&'static str, (u32, u32), (u32, u32))> {
        match device_id {
            "0416:5408" => Some(("Trofeo Vision 9.16 LCD", (1920, 480), (1920, 462))),
            "0416:5302" => Some(("Trofeo Vision LCD 6.86", (1280, 480), (1280, 480))),
            _ => None,
        }
    }

    pub fn normalize_profile_name(value: &str) -> Result<String> {
        let v = value.split_whitespace().collect::<Vec<_>>().join(" ");
        if v.is_empty() {
            return perr("profile name cannot be empty");
        }
        if v.chars().any(|c| (c as u32) < 32) {
            return perr("profile name contains control characters");
        }
        Ok(v.chars().take(80).collect())
    }

    pub fn safe_filename(value: &str) -> Result<String> {
        let re = regex::Regex::new(r#"[<>:"/\\|?*]+"#).unwrap();
        let v = re.replace_all(&normalize_profile_name(value)?, "_").trim_matches(|c| c == ' ' || c == '.').to_string();
        Ok(if v.is_empty() { "Profile".into() } else { v })
    }

    pub fn device_manifest(device_id: &str) -> Option<Value> {
        let (model, nominal, encoded) = device_info(device_id)?;
        let (vid, pid) = device_id.split_once(':')?;
        Some(json!({"manufacturer": "Thermalright", "model": model, "vid": vid, "pid": pid, "width": nominal.0, "height": nominal.1,
            "encoded_width": encoded.0, "encoded_height": encoded.1}))
    }

    pub fn classify_compatibility(source: Option<&Value>, target_device: &str) -> Compatibility {
        let (Some(source), Some(target)) = (source.filter(|s| s.is_object()), device_manifest(target_device)) else { return Compatibility::Unknown };
        let s = |v: Option<&Value>| v.map(crate::py::py_str).unwrap_or_default().to_lowercase();
        if ["vid", "pid", "model", "width", "height"].iter().all(|k| s(source.get(*k)) == s(target.get(*k))) {
            return Compatibility::Exact;
        }
        let (Some(w), Some(h)) = (source.get("width").and_then(crate::py::py_int), source.get("height").and_then(crate::py::py_int)) else { return Compatibility::Unknown };
        if (w, h) == (target["width"].as_i64().unwrap(), target["height"].as_i64().unwrap()) { Compatibility::Compatible } else { Compatibility::Mismatch }
    }

    fn safe_member(name: &str) -> Result<()> {
        if name.is_empty() || name.contains('\\') {
            return perr(format!("unsafe archive member: '{name}'"));
        }
        let parts = pure_parts(name);
        if is_absolute_posix(name) || parts.contains(&"..") || parts.first().is_some_and(|p| p.ends_with(':')) {
            return perr(format!("unsafe archive member: '{name}'"));
        }
        Ok(())
    }

    #[allow(clippy::too_many_arguments)]
    pub fn export_profile(
        path: &Path, name: &str, device_id: &str, profile: &Value, monitor_layout: Option<&Value>, output_mode: &str, sensor_template: &str, preview_scale: i64, created_with: &str,
    ) -> Result<PathBuf> {
        let name = normalize_profile_name(name)?;
        let Some(device) = device_manifest(device_id) else { return perr(format!("unsupported profile device: {device_id}")) };
        let path = if suffix(&path.to_string_lossy()) != ".oniprofile" { path.with_extension("oniprofile") } else { path.to_path_buf() };
        let mut profile_data = display_profile(profile)?;
        let mut assets: Vec<(PathBuf, String)> = Vec::new();
        let mut layout = monitor_layout.cloned();
        let media = profile_data["media"].as_str().unwrap_or("").to_string();
        let source = PathBuf::from(&media);
        if !media.is_empty() && source.is_file() {
            let sfx = suffix(&media);
            if !MEDIA_EXTENSIONS.contains(&sfx.as_str()) {
                return perr(format!("unsupported profile media: {}", source.extension().map(|e| format!(".{}", e.to_string_lossy())).unwrap_or_default()));
            }
            if std::fs::metadata(&source).map_err(io)?.len() > MAX_FILE_BYTES {
                return perr("profile media exceeds the single-file limit");
            }
            let archive = format!("assets/media{sfx}");
            assets.push((source, archive.clone()));
            profile_data.insert("media".into(), json!(archive));
        } else if crate::py::truthy(&profile_data["media"]) {
            profile_data.insert("media".into(), json!(""));
        }
        if let Some(Value::Object(l)) = layout.as_mut() {
            if l.get("background_source") == Some(&json!("custom_image")) && l.get("background_image").is_some_and(crate::py::truthy) {
                let bg = PathBuf::from(l["background_image"].as_str().unwrap_or(""));
                let sfx = suffix(&bg.to_string_lossy());
                if bg.is_file() && BACKGROUND_EXTENSIONS.contains(&sfx.as_str()) {
                    if std::fs::metadata(&bg).map_err(io)?.len() > MAX_FILE_BYTES {
                        return perr("profile background exceeds the single-file limit");
                    }
                    let member = format!("assets/background{sfx}");
                    assets.push((bg, member.clone()));
                    l.insert("background_image".into(), json!(member));
                } else {
                    l.insert("background_image".into(), json!(""));
                }
            }
        }
        let total: u64 = assets.iter().filter_map(|(s, _)| std::fs::metadata(s).ok()).map(|m| m.len()).sum();
        if total > MAX_PACKAGE_BYTES {
            return perr("profile assets exceed the package limit");
        }
        let manifest = json!({"format": FORMAT, "format_version": FORMAT_VERSION, "profile_name": name, "created_with": created_with, "device": device});
        let payload = json!({"profile": Value::Object(profile_data), "monitor_layout": layout.unwrap_or(Value::Null), "output_mode": output_mode,
            "sensor_template": sensor_template, "preview_scale": preview_scale.clamp(50, 200)});
        let mut members = vec![("manifest.json".to_string(), python_json_pretty(&manifest, 2).into_bytes()), ("profile.json".to_string(), python_json_pretty(&payload, 2).into_bytes())];
        for (src, member) in assets {
            members.push((member, std::fs::read(src).map_err(io)?));
        }
        write_zip(&path, &members)?;
        Ok(path)
    }

    pub fn import_profile(path: &Path, asset_root: &Path, target_device: &str) -> Result<ImportedProfile> {
        if std::fs::metadata(path).map_err(io)?.len() > MAX_PACKAGE_BYTES {
            return perr("profile package is too large");
        }
        let mut warnings = Vec::new();
        let mut z = ZipIndex::open(path)?;
        if z.entries.len() > MAX_FILES {
            return perr("profile package contains too many files");
        }
        let mut total = 0u64;
        for (name, (_, size, is_dir)) in &z.entries {
            safe_member(name)?;
            let parts = pure_parts(name);
            if !is_dir && name != "manifest.json" && name != "profile.json" && (parts.is_empty() || parts[0] != "assets" || !MEDIA_EXTENSIONS.contains(&suffix(name).as_str())) {
                return perr(format!("unsupported archive member: {name}"));
            }
            if *size > MAX_FILE_BYTES {
                return perr(format!("profile asset is too large: {name}"));
            }
            total += size;
            if total > MAX_PACKAGE_BYTES {
                return perr("profile package is too large");
            }
        }
        if !z.entries.contains_key("manifest.json") || !z.entries.contains_key("profile.json") {
            return perr("profile package is missing manifest.json or profile.json");
        }
        let parse = |b: Vec<u8>| -> Result<Value> { serde_json::from_slice(&b).map_err(|_| PackageError("profile package contains invalid JSON".into())) };
        let manifest = parse(z.read("manifest.json", MAX_FILE_BYTES)?)?;
        let payload = parse(z.read("profile.json", MAX_FILE_BYTES)?)?;
        if manifest.get("format") != Some(&json!(FORMAT)) {
            return perr("invalid profile package format");
        }
        let version = manifest.get("format_version").cloned().unwrap_or(Value::Null);
        if version != json!(FORMAT_VERSION) {
            return perr(format!("unsupported profile format version: {}", crate::py::py_str(&version)));
        }
        if !payload.get("profile").is_some_and(Value::is_object) {
            return perr("profile.json has an invalid schema");
        }
        let name = normalize_profile_name(&crate::py::py_str(manifest.get("profile_name").unwrap_or(&json!(""))))?;
        let mut profile = display_profile(&payload["profile"])?;
        let source_meta = manifest.get("device");
        let source_device = source_meta.filter(|m| m.is_object()).and_then(|m| {
            let (v, p) = (m.get("vid")?, m.get("pid")?);
            (crate::py::truthy(v) && crate::py::truthy(p)).then(|| format!("{}:{}", crate::py::py_str(v), crate::py::py_str(p)).to_lowercase())
        });
        let compatibility = classify_compatibility(source_meta, target_device);
        let digest = || -> Result<String> {
            let bytes = std::fs::read(path).map_err(io)?;
            Ok(Sha256::digest(&bytes).iter().map(|b| format!("{b:02x}")).collect::<String>()[..16].to_string())
        };
        let member = profile["media"].as_str().unwrap_or("").to_string();
        if !member.is_empty() {
            safe_member(&member)?;
            let sfx = suffix(&member);
            if !MEDIA_EXTENSIONS.contains(&sfx.as_str()) {
                return perr("profile references an unsupported media extension");
            }
            if !z.entries.contains_key(&member) {
                warnings.push("Packaged media is missing; the profile was imported without media.".to_string());
                profile.insert("media".into(), json!(""));
            } else {
                let dir = asset_root.join(format!("{}-{}", safe_filename(&name)?, digest()?));
                std::fs::create_dir_all(&dir).map_err(io)?;
                let dest = dir.join(format!("media{sfx}"));
                z.extract(&member, &dest)?;
                profile.insert("media".into(), json!(dest.to_string_lossy()));
            }
        }
        let str_or = |v: Option<&Value>, d: &str| v.map(crate::py::py_str).unwrap_or_else(|| d.to_string());
        let pm = profile["output_mode"].as_str().filter(|s| !s.is_empty()).unwrap_or("media").to_string();
        let output_mode = str_or(payload.get("output_mode"), &pm);
        let pt = profile["sensor_template"].as_str().unwrap_or("").to_string();
        let sensor_template = str_or(payload.get("sensor_template"), &pt);
        let ps = payload.get("preview_scale").cloned().unwrap_or_else(|| profile["preview_scale"].clone());
        let preview_scale = crate::py::py_int(&ps).ok_or_else(|| PackageError(format!("invalid literal for int(): {}", crate::py::py_str(&ps))))?.clamp(50, 200);
        profile.insert("output_mode".into(), json!(output_mode));
        profile.insert("sensor_template".into(), json!(sensor_template));
        profile.insert("preview_scale".into(), json!(preview_scale));
        let mut layout = payload.get("monitor_layout").cloned().filter(|v| !v.is_null());
        if layout.as_ref().is_some_and(|l| !l.is_object()) {
            return perr("monitor layout must be an object or null");
        }
        if let Some(Value::Object(l)) = layout.as_mut() {
            if l.get("background_image").is_some_and(crate::py::truthy) {
                let bm = crate::py::py_str(&l["background_image"]);
                safe_member(&bm)?;
                let sfx = suffix(&bm);
                if !BACKGROUND_EXTENSIONS.contains(&sfx.as_str()) {
                    return perr("profile references an unsupported background extension");
                }
                if !z.entries.contains_key(&bm) {
                    warnings.push("Packaged layout background is missing; the profile was imported without it.".to_string());
                    l.insert("background_image".into(), json!(""));
                } else {
                    let dir = asset_root.join(format!("{}-{}", safe_filename(&name)?, digest()?));
                    std::fs::create_dir_all(&dir).map_err(io)?;
                    let dest = dir.join(format!("background{sfx}"));
                    z.extract(&bm, &dest)?;
                    l.insert("background_image".into(), json!(dest.to_string_lossy()));
                }
            }
        }
        match compatibility {
            Compatibility::Mismatch => warnings.push("The source and selected displays have different resolutions or aspect ratios; crop, zoom, positioning and sensor layout may require adjustment.".into()),
            Compatibility::Unknown => warnings.push("The source device metadata is incomplete; compatibility is unknown.".into()),
            _ => {}
        }
        Ok(ImportedProfile { name, source_device, target_device: target_device.into(), compatibility, profile, monitor_layout: layout, output_mode, sensor_template, preview_scale, warnings })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn profile_round_trip_and_compatibility() {
        let dir = tempfile::tempdir().unwrap();
        let media = dir.path().join("clip.png");
        std::fs::write(&media, b"\x89PNG fake").unwrap();
        let prof = json!({"media": media.to_string_lossy(), "fit_mode": "Fill", "sensor_theme_fps": 5});
        let out = profile::export_profile(&dir.path().join("p"), "  My   Profile ", "0416:5302", &prof, None, "media", "", 120, "Oni Thermal LCD Control").unwrap();
        assert!(out.to_string_lossy().ends_with(".oniprofile"));
        let imp = profile::import_profile(&out, &dir.path().join("assets"), "0416:5302").unwrap();
        assert_eq!(imp.name, "My Profile");
        assert_eq!(imp.compatibility, profile::Compatibility::Exact);
        assert_eq!(imp.preview_scale, 120);
        assert!(imp.profile["media"].as_str().unwrap().ends_with("media.png"));
        let imp2 = profile::import_profile(&out, &dir.path().join("assets"), "0416:5408").unwrap();
        assert_eq!(imp2.compatibility, profile::Compatibility::Mismatch);
        assert_eq!(imp2.warnings.len(), 1);
        assert!(display_profile(&json!({"bogus": 1})).is_err());
    }

    #[test]
    fn bundle_round_trip() {
        let dir = tempfile::tempdir().unwrap();
        let bg = dir.path().join("bg.png");
        std::fs::write(&bg, b"png").unwrap();
        let mut settings = bundle::ProfileSettings { active_profile: "Default".into(), ..Default::default() };
        settings.profiles.insert("Default".into(), json!({"0416:5302": {"fit_mode": "Fill"}}));
        settings.monitor_layouts.insert("Default".into(), json!({"0416:5302": {"name": "Ünï", "background_image": bg.to_string_lossy(), "elements": []}}));
        let out = bundle::export_theme(&dir.path().join("t.zip"), &settings, false).unwrap();
        let (data, warnings) = bundle::import_theme(&out, Some(&dir.path().join("media"))).unwrap();
        assert!(warnings.is_empty());
        assert_eq!(data["profiles"]["Default"]["0416:5302"]["fit_mode"], json!("Fill"));
        assert!(data["monitor_layouts"]["Default"]["0416:5302"]["background_image"].as_str().unwrap().contains("theme-assets"));
        let mut target = bundle::ProfileSettings::default();
        bundle::merge_theme(&mut target, &data).unwrap();
        assert_eq!(target.profiles["Default"]["0416:5302"]["zoom"], json!(1.0));
    }
}
