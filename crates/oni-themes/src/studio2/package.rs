//! `.oni2` packages (port of `studio2/package.py`): a zip with manifest.json (the normalised document) and the assets
//! it references. Import is defensive: bounded entry count and sizes, no absolute or parent paths, only referenced
//! assets with known media extensions are extracted, and the document is normalised.

use std::collections::BTreeMap;
use std::io::Read;
use std::path::{Path, PathBuf};

use serde_json::{Value, json};

use super::store::Studio2Store;
use super::{FORMAT, SCHEMA_VERSION, Studio2Error, asset_references, new_id, normalize_document, to_json};

pub const EXTENSION: &str = ".oni2";
pub const MAX_ENTRIES: usize = 300;
pub const MAX_ASSET_BYTES: u64 = 256 * 1024 * 1024;
pub const MAX_TOTAL_BYTES: u64 = 512 * 1024 * 1024;
pub const MAX_MANIFEST_BYTES: u64 = 4 * 1024 * 1024;
pub const MEDIA_EXT: [&str; 11] = [".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".mp4", ".mkv", ".mov", ".webm", ".avi"];
const STORED_EXT: [&str; 9] = [".mp4", ".mkv", ".mov", ".webm", ".jpg", ".jpeg", ".png", ".gif", ".webp"];

fn perr(m: impl Into<String>) -> Studio2Error { Studio2Error(m.into()) }

fn suffix(name: &str) -> String {
    let base = name.rsplit('/').next().unwrap_or(name);
    match base.rfind('.') {
        Some(i) if i > 0 => base[i..].to_lowercase(),
        _ => String::new(),
    }
}

/// Export the document and its assets; fails (and removes the partial file) when an asset is missing.
pub fn export_package(doc: &Value, asset_root: Option<&Path>, target: &Path) -> Result<PathBuf, Studio2Error> {
    let doc = normalize_document(doc)?;
    let target = if suffix(&target.to_string_lossy()) != EXTENSION { target.with_extension("oni2") } else { target.to_path_buf() };
    let manifest = to_json(&json!({"format": FORMAT, "schema": SCHEMA_VERSION, "document": doc}));
    let mut members: Vec<(String, Vec<u8>, bool)> = vec![("manifest.json".into(), manifest.into_bytes(), false)];
    let mut missing = Vec::new();
    for r in asset_references(&doc) {
        let src = asset_root.map(|root| r.split('/').fold(root.to_path_buf(), |p, part| p.join(part)));
        match src.filter(|p| p.is_file()).and_then(|p| std::fs::read(p).ok()) {
            Some(data) => {
                let stored = STORED_EXT.contains(&suffix(&r).as_str());
                members.push((r, data, stored));
            }
            None => missing.push(r),
        }
    }
    if !missing.is_empty() {
        let _ = std::fs::remove_file(&target);
        return Err(perr(format!("missing assets: {}", missing.join(", "))));
    }
    crate::package::write_zip(&target, &members, None).map_err(|e| perr(e.to_string()))?;
    Ok(target)
}

/// Validated (document, {asset name: bytes}) from a package file; nothing is written.
pub fn read_package(source: &Path) -> Result<(Value, BTreeMap<String, Vec<u8>>), Studio2Error> {
    let file = std::fs::File::open(source).map_err(|e| perr(format!("not a Studio 2 package: {e}")))?;
    let mut zip = zip::ZipArchive::new(file).map_err(|e| perr(format!("not a Studio 2 package: {e}")))?;
    if zip.len() > MAX_ENTRIES {
        return Err(perr("too many entries"));
    }
    let mut by_name: BTreeMap<String, (usize, u64)> = BTreeMap::new();
    for i in 0..zip.len() {
        let entry = zip.by_index_raw(i).map_err(|e| perr(e.to_string()))?;
        let name = entry.name().map_err(|e| perr(e.to_string()))?.to_string();
        if name.starts_with('/') || name.starts_with('\\') || name.split('/').any(|p| p == "..") || name.contains(':') || name.contains('\\') {
            return Err(perr(format!("unsafe path in package: {name}")));
        }
        by_name.insert(name, (i, entry.size()));
    }
    let (mi, msize) = *by_name.get("manifest.json").ok_or_else(|| perr("manifest.json missing or too large"))?;
    if msize > MAX_MANIFEST_BYTES {
        return Err(perr("manifest.json missing or too large"));
    }
    let mut raw = Vec::new();
    zip.by_index(mi).map_err(|e| perr(e.to_string()))?.take(MAX_MANIFEST_BYTES + 1).read_to_end(&mut raw).map_err(|e| perr(e.to_string()))?;
    let text = String::from_utf8(raw).map_err(|e| perr(format!("manifest.json is not valid JSON: {e}")))?;
    let data: Value = serde_json::from_str(&text).map_err(|e| perr(format!("manifest.json is not valid JSON: {e}")))?;
    if !data.is_object() || data["format"] != FORMAT {
        return Err(perr("not a Studio 2 package (format)"));
    }
    let schema = crate::py::py_int(data.get("schema").unwrap_or(&json!(0))).ok_or_else(|| perr("invalid schema"))?;
    if schema > SCHEMA_VERSION {
        return Err(perr("package was made by a newer ONI version"));
    }
    let doc = normalize_document(data.get("document").unwrap_or(&Value::Null))?;
    let mut assets = BTreeMap::new();
    let mut total = 0u64;
    for r in asset_references(&doc) {
        let (idx, size) = *by_name.get(&r).ok_or_else(|| perr(format!("package is missing asset {r}")))?;
        if !MEDIA_EXT.contains(&suffix(&r).as_str()) {
            return Err(perr(format!("unsupported asset type: {r}")));
        }
        if size > MAX_ASSET_BYTES {
            return Err(perr(format!("asset too large: {r}")));
        }
        total += size;
        if total > MAX_TOTAL_BYTES {
            return Err(perr("package assets too large"));
        }
        let mut blob = Vec::new();
        zip.by_index(idx).map_err(|e| perr(e.to_string()))?.take(size + 1).read_to_end(&mut blob).map_err(|_| perr(format!("corrupt asset: {r}")))?;
        if blob.len() as u64 != size {
            return Err(perr(format!("corrupt asset: {r}")));
        }
        assets.insert(r, blob);
    }
    Ok((doc, assets))
}

/// Read, validate and add a package to the store under a fresh id (never overwrites an existing theme).
pub fn import_package(source: &Path, store: &Studio2Store) -> Result<Value, Studio2Error> {
    let (mut doc, assets) = read_package(source)?;
    doc["id"] = Value::String(new_id());
    store.save(&doc, &assets, &BTreeMap::new())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn package_round_trip() {
        let dir = tempfile::tempdir().unwrap();
        let store = Studio2Store::new(Some(dir.path().join("lib"))).unwrap();
        let mut doc = super::super::new_document("0416:5302", "Pkg");
        doc["background"]["kind"] = json!("image");
        doc["background"]["asset"] = json!("assets/bg.png");
        let mut png = Vec::new();
        image::RgbaImage::from_pixel(4, 4, image::Rgba([1, 2, 3, 255])).write_to(&mut std::io::Cursor::new(&mut png), image::ImageFormat::Png).unwrap();
        let mut assets = BTreeMap::new();
        assets.insert("assets/bg.png".to_string(), png.clone());
        assets.insert("assets/unused.png".to_string(), png.clone());
        let saved = store.save(&doc, &assets, &BTreeMap::new()).unwrap();
        let folder = store.folder(saved["id"].as_str().unwrap()).unwrap();
        assert!(folder.join("assets/bg.png").is_file());
        assert!(!folder.join("assets/unused.png").exists());
        let out = export_package(&saved, Some(&folder), &dir.path().join("x.zip")).unwrap();
        assert!(out.to_string_lossy().ends_with(".oni2"));
        let imported = import_package(&out, &store).unwrap();
        assert_ne!(imported["id"], saved["id"]);
        assert_eq!(store.list().len(), 2);
        assert_eq!(store.load(imported["id"].as_str().unwrap()).unwrap()["background"]["asset"], json!("assets/bg.png"));
    }
}
