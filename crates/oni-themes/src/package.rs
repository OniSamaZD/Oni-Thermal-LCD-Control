//! Secure import/export of data-only `.oni-theme` packages (`sensor_theme_package.py`) plus the shared ZIP
//! helpers used by the other package formats.

use std::collections::{BTreeMap, HashMap, HashSet};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipArchive, ZipWriter};

use crate::media::resource_path;
use crate::store::{theme_resources, write_atomic};
use crate::theme::{SensorTheme, ThemeValidationError, media_background_kind, validate_theme};

type Result<T> = std::result::Result<T, ThemeValidationError>;
fn err<T>(m: impl Into<String>) -> Result<T> { Err(ThemeValidationError(m.into())) }

pub const MAX_PACKAGE_BYTES: u64 = 96 * 1024 * 1024;
pub const MAX_EXPANDED_BYTES: u64 = 128 * 1024 * 1024;
pub const MAX_THEME_JSON_BYTES: u64 = 1024 * 1024;
pub const MAX_MEMBER_BYTES: u64 = 8 * 1024 * 1024;
pub const MAX_MEMBERS: usize = 128;
pub const MAX_IMAGE_PIXELS: u64 = 20_000_000;
pub const MAX_MEDIA_MEMBER_BYTES: u64 = 64 * 1024 * 1024;
pub const MAX_MEDIA_MEMBERS: usize = 1;
const ASSET_SUFFIXES: [&str; 5] = [".png", ".jpg", ".jpeg", ".webp", ".gif"];
const FONT_SUFFIXES: [&str; 2] = [".ttf", ".otf"];

#[derive(Debug, Clone)]
pub struct ThemePackage {
    pub theme: SensorTheme,
    pub resources: BTreeMap<String, Vec<u8>>,
    pub preview: Option<Vec<u8>>,
}

pub fn suffix(name: &str) -> String {
    let base = name.rsplit('/').next().unwrap_or(name);
    match base.rfind('.') { Some(i) if i > 0 => base[i..].to_lowercase(), _ => String::new() }
}

/// A member path must be relative, without "..", backslashes or drive colons.
pub fn validate_member_name(name: &str) -> Result<()> {
    if name.is_empty() || name.starts_with('/') || name.split('/').any(|p| p == "..") || name.contains('\\') || name.contains(':') {
        return err(format!("unsafe theme package path: {name}"));
    }
    Ok(())
}

/// Decodable image with reasonable dimensions.
pub fn validate_image(name: &str, payload: &[u8]) -> Result<()> {
    let reader = image::ImageReader::new(std::io::Cursor::new(payload)).with_guessed_format().map_err(|_| ThemeValidationError(format!("invalid image asset: {name}")))?;
    let (w, h) = reader.into_dimensions().map_err(|_| ThemeValidationError(format!("invalid image asset: {name}")))?;
    if image::load_from_memory(payload).is_err() {
        return err(format!("invalid image asset: {name}"));
    }
    if w < 1 || h < 1 || w as u64 * h as u64 > MAX_IMAGE_PIXELS {
        return err(format!("image asset has unreasonable dimensions: {name}"));
    }
    Ok(())
}

/// The single media background: images must decode, videos must carry their container signature.
pub fn validate_media(name: &str, payload: &[u8]) -> Result<()> {
    let kind = media_background_kind(name);
    if matches!(kind, "photo" | "gif") {
        return validate_image(name, payload);
    }
    let head = &payload[..payload.len().min(16)];
    let s = suffix(name);
    let known = (matches!(s.as_str(), ".mp4" | ".m4v" | ".mov") && head.len() >= 8 && [&b"ftyp"[..], b"moov", b"mdat", b"free", b"wide"].contains(&&head[4..8]))
        || (matches!(s.as_str(), ".mkv" | ".webm") && head.starts_with(b"\x1aE\xdf\xa3"))
        || (s == ".avi" && head.len() >= 12 && &head[..4] == b"RIFF" && &head[8..12] == b"AVI ");
    if kind != "video" || !known {
        return err(format!("invalid media background: {name}"));
    }
    Ok(())
}

pub fn read_theme_package(path: &Path) -> Result<ThemePackage> {
    let meta = std::fs::metadata(path).map_err(|_| ThemeValidationError("theme package is not a valid ZIP archive".into()))?;
    let file = std::fs::File::open(path).map_err(|_| ThemeValidationError("theme package is not a valid ZIP archive".into()))?;
    let mut archive = ZipArchive::new(file).map_err(|_| ThemeValidationError("theme package is not a valid ZIP archive".into()))?;
    if meta.len() > MAX_PACKAGE_BYTES {
        return err("theme package is too large");
    }
    if archive.len() > MAX_MEMBERS {
        return err("theme package contains too many members");
    }
    let mut names = HashSet::new();
    for i in 0..archive.len() {
        let f = archive.by_index_raw(i).map_err(|_| ThemeValidationError("theme package is corrupt".into()))?;
        let name = f.name().map_err(|_| ThemeValidationError("theme package is corrupt".into()))?.to_string();
        if f.is_dir() {
            continue;
        }
        validate_member_name(&name)?;
        if !names.insert(name.to_lowercase()) {
            return err("theme package contains duplicate members");
        }
    }
    let mut expanded = 0u64;
    let mut resources = BTreeMap::new();
    let mut theme_payload = None;
    let mut preview = None;
    for i in 0..archive.len() {
        let mut f = archive.by_index(i).map_err(|_| ThemeValidationError("theme package is corrupt".into()))?;
        let name = f.name().map_err(|_| ThemeValidationError("theme package is corrupt".into()))?.to_string();
        validate_member_name(&name)?;
        if f.is_dir() {
            continue;
        }
        if f.encrypted() {
            return err("encrypted theme members are not supported");
        }
        let parts: Vec<&str> = name.split('/').collect();
        let is_media = parts[0] == "media" && parts.len() == 2 && !media_background_kind(parts[1]).is_empty();
        if f.size() > if is_media { MAX_MEDIA_MEMBER_BYTES } else { MAX_MEMBER_BYTES } {
            return err(format!("theme package member is too large: {name}"));
        }
        if f.size() > 1024 * 1024 && f.size() > f.compressed_size().max(1) * 200 {
            return err("theme package has an unreasonable compression ratio");
        }
        expanded += f.size();
        if expanded > MAX_EXPANDED_BYTES {
            return err("theme package expands beyond its size limit");
        }
        let mut payload = Vec::with_capacity(f.size() as usize);
        f.read_to_end(&mut payload).map_err(|_| ThemeValidationError("theme package is corrupt".into()))?;
        let sfx = suffix(&name);
        if name == "theme.json" {
            if f.size() > MAX_THEME_JSON_BYTES {
                return err("theme.json is too large");
            }
            theme_payload = Some(payload);
        } else if name == "preview.png" {
            validate_image(&name, &payload)?;
            preview = Some(payload);
        } else if parts[0] == "assets" && ASSET_SUFFIXES.contains(&sfx.as_str()) {
            validate_image(&name, &payload)?;
            resources.insert(name, payload);
        } else if parts[0] == "fonts" && FONT_SUFFIXES.contains(&sfx.as_str()) {
            resources.insert(name, payload);
        } else if is_media {
            if resources.keys().filter(|k: &&String| k.starts_with("media/")).count() >= MAX_MEDIA_MEMBERS {
                return err("theme package contains more than one media background");
            }
            validate_media(&name, &payload)?;
            resources.insert(name, payload);
        } else {
            return err(format!("unsupported theme package member: {name}"));
        }
    }
    let Some(theme_payload) = theme_payload else { return err("theme package has no theme.json") };
    let text = String::from_utf8(theme_payload).map_err(|_| ThemeValidationError("theme.json is malformed".into()))?;
    let raw: serde_json::Value = serde_json::from_str(&text).map_err(|_| ThemeValidationError("theme.json is malformed".into()))?;
    let theme = SensorTheme::from_value(&raw)?;
    let available: HashSet<String> = resources.keys().cloned().collect();
    validate_theme(&theme, &available, true)?;
    if resources.keys().any(|n| n.starts_with("media/") && *n != theme.background_media) {
        return err("theme package contains an unreferenced media file");
    }
    Ok(ThemePackage { theme, resources, preview })
}

/// Write a ZIP; `stored` members are not deflated (already-compressed media).
pub fn write_zip(path: &Path, members: &[(String, Vec<u8>, bool)], level: Option<i64>) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let file = std::fs::File::create(path)?;
    let mut zip = ZipWriter::new(file);
    for (name, data, stored) in members {
        let options = SimpleFileOptions::default()
            .compression_method(if *stored { CompressionMethod::Stored } else { CompressionMethod::Deflated })
            .compression_level(if *stored { None } else { level });
        zip.start_file(name.as_str(), options).map_err(std::io::Error::other)?;
        zip.write_all(data)?;
    }
    zip.finish().map_err(std::io::Error::other)?;
    Ok(())
}

pub fn png_bytes(img: &image::RgbaImage) -> Vec<u8> {
    let mut out = Vec::new();
    let _ = img.write_to(&mut std::io::Cursor::new(&mut out), image::ImageFormat::Png);
    out
}

pub fn export_theme_package(theme: &SensorTheme, path: &Path, asset_root: Option<&Path>, preview: Option<&image::RgbaImage>) -> Result<PathBuf> {
    let path = if suffix(&path.to_string_lossy()) != ".oni-theme" { path.with_extension("oni-theme") } else { path.to_path_buf() };
    let references = theme.references();
    validate_theme(theme, &references.iter().cloned().collect(), true)?;
    let mut resources: Vec<(String, Vec<u8>)> = Vec::new();
    for reference in &references {
        let Some(root) = asset_root else { return err(format!("asset_root is required for {reference}")) };
        let source = resource_path(root, reference);
        let Ok(meta) = std::fs::metadata(&source) else { return err(format!("referenced theme resource is missing: {reference}")) };
        if !meta.is_file() {
            return err(format!("referenced theme resource is missing: {reference}"));
        }
        let media = reference.starts_with("media/");
        if meta.len() > if media { MAX_MEDIA_MEMBER_BYTES } else { MAX_MEMBER_BYTES } {
            return err(format!("theme resource is too large: {reference}"));
        }
        let payload = std::fs::read(&source).map_err(|e| ThemeValidationError(e.to_string()))?;
        if reference.starts_with("assets/") {
            validate_image(reference, &payload)?;
        } else if media {
            validate_media(reference, &payload)?;
        }
        resources.push((reference.clone(), payload));
    }
    let theme_payload = theme.to_json_pretty().into_bytes();
    if theme_payload.len() as u64 > MAX_THEME_JSON_BYTES {
        return err("theme.json is too large");
    }
    let mut members = vec![("theme.json".to_string(), theme_payload, false)];
    if let Some(p) = preview {
        members.push(("preview.png".into(), png_bytes(p), false));
    }
    for (name, payload) in resources {
        let stored = name.starts_with("media/");
        members.push((name, payload, stored));
    }
    write_zip(&path, &members, Some(9)).map_err(|e| ThemeValidationError(e.to_string()))?;
    // read the produced package through the same untrusted-input boundary
    read_theme_package(&path)?;
    Ok(path)
}

fn random_hex(n: usize) -> String {
    let mut bytes = vec![0u8; n.div_ceil(2)];
    let _ = getrandom::fill(&mut bytes);
    bytes.iter().map(|b| format!("{b:02x}")).collect::<String>()[..n].to_string()
}

pub fn import_theme_package(path: &Path, user_theme_directory: &Path) -> Result<(SensorTheme, PathBuf)> {
    let mut package = read_theme_package(path)?;
    std::fs::create_dir_all(user_theme_directory).map_err(|e| ThemeValidationError(e.to_string()))?;
    let mut theme_id = package.theme.id.clone();
    let mut destination = user_theme_directory.join(&theme_id);
    if destination.exists() {
        let mut index = 2;
        while user_theme_directory.join(format!("{theme_id}-{index}")).exists() {
            index += 1;
        }
        theme_id = format!("{theme_id}-{index}");
        let mut raw = package.theme.to_value();
        raw["id"] = serde_json::json!(theme_id);
        raw["name"] = serde_json::json!(format!("{} ({index})", package.theme.name));
        package.theme = SensorTheme::from_value(&raw)?;
        destination = user_theme_directory.join(&theme_id);
    }
    let staging = user_theme_directory.join(format!(".import-{}", random_hex(32)));
    let result = (|| -> std::io::Result<()> {
        std::fs::create_dir(&staging)?;
        std::fs::write(staging.join("theme.json"), crate::py::text_mode(&package.theme.to_json_pretty()))?;
        if let Some(p) = &package.preview {
            std::fs::write(staging.join("preview.png"), p)?;
        }
        for (name, payload) in &package.resources {
            let target = resource_path(&staging, name);
            if let Some(parent) = target.parent() {
                std::fs::create_dir_all(parent)?;
            }
            std::fs::write(target, payload)?;
        }
        std::fs::rename(&staging, &destination)
    })();
    if let Err(e) = result {
        let _ = std::fs::remove_dir_all(&staging);
        return err(e.to_string());
    }
    Ok((package.theme, destination))
}

/// Resource bytes of a stored theme folder (used by duplicate/export helpers).
pub fn read_resources(root: &Path) -> HashMap<String, Vec<u8>> {
    theme_resources(root).into_iter().filter_map(|r| std::fs::read(resource_path(root, &r)).ok().map(|b| (r, b))).collect()
}

/// Atomic text write shared by the stores.
pub fn write_text_atomic(path: &Path, text: &str) -> Result<()> { write_atomic(path, text.as_bytes()).map_err(|e| ThemeValidationError(e.to_string())) }
