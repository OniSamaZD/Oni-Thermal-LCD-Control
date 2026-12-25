//! Local Studio 2 library (port of `studio2/store.py`): one folder per document (document.json + assets/) under
//! `%LOCALAPPDATA%\OniThermalLcd\studio2`.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use serde_json::Value;

use super::{Studio2Error, Studio2Theme, asset_references, normalize_document, to_json, valid_doc_id};

pub fn default_root() -> PathBuf {
    if let Some(dir) = crate::store::settings_dir_override() {
        return dir.join("studio2");
    }
    let base = std::env::var_os("LOCALAPPDATA").map(PathBuf::from).or_else(|| std::env::var_os("USERPROFILE").or_else(|| std::env::var_os("HOME")).map(PathBuf::from)).unwrap_or_else(|| PathBuf::from("."));
    base.join("OniThermalLcd").join("studio2")
}

fn io(e: std::io::Error) -> Studio2Error { Studio2Error(e.to_string()) }

pub struct Studio2Store {
    pub root: PathBuf,
}

impl Studio2Store {
    pub fn new(root: Option<PathBuf>) -> Result<Self, Studio2Error> {
        let root = root.unwrap_or_else(default_root);
        std::fs::create_dir_all(&root).map_err(io)?;
        Ok(Self { root })
    }

    pub fn folder(&self, doc_id: &str) -> Result<PathBuf, Studio2Error> {
        if !valid_doc_id(doc_id) {
            return Err(Studio2Error(format!("invalid Studio 2 id: '{doc_id}'")));
        }
        Ok(self.root.join(doc_id))
    }

    /// All loadable documents, sorted by name (case-insensitive).
    pub fn list(&self) -> Vec<Value> {
        let mut names: Vec<String> = std::fs::read_dir(&self.root).map(|rd| rd.filter_map(|e| e.ok()).map(|e| e.file_name().to_string_lossy().to_string()).collect()).unwrap_or_default();
        names.sort();
        let mut out: Vec<Value> = names.iter().filter_map(|n| self.load(n).ok()).collect();
        out.sort_by_key(|d| crate::py::casefold(d["name"].as_str().unwrap_or("")));
        out
    }

    pub fn load(&self, doc_id: &str) -> Result<Value, Studio2Error> {
        let text = std::fs::read_to_string(self.folder(doc_id)?.join("document.json")).map_err(io)?;
        let data: Value = serde_json::from_str(&text).map_err(|e| Studio2Error(e.to_string()))?;
        let mut doc = normalize_document(&data)?;
        doc["id"] = Value::String(doc_id.to_string());
        Ok(doc)
    }

    /// The runtime adapter and its asset root for a stored document ("studio2:" prefix accepted).
    pub fn theme(&self, doc_id: &str) -> Result<(Studio2Theme, PathBuf), Studio2Error> {
        let id = doc_id.strip_prefix("studio2:").unwrap_or(doc_id);
        Ok((Studio2Theme::new(&self.load(id)?)?, self.folder(id)?))
    }

    /// Atomically write the document (and new assets); assets no longer referenced are removed.
    pub fn save(&self, doc: &Value, assets: &BTreeMap<String, Vec<u8>>, asset_sources: &BTreeMap<String, PathBuf>) -> Result<Value, Studio2Error> {
        let doc = normalize_document(doc)?;
        let folder = self.folder(doc["id"].as_str().unwrap_or(""))?;
        std::fs::create_dir_all(folder.join("assets")).map_err(io)?;
        for (name, blob) in assets {
            write_bytes(&join(&folder, name), blob)?;
        }
        for (name, src) in asset_sources {
            let dst = join(&folder, name);
            let same = match (src.canonicalize(), dst.canonicalize()) {
                (Ok(a), Ok(b)) => a == b,
                _ => false,
            };
            if !same {
                std::fs::copy(src, &dst).map_err(io)?;
            }
        }
        write_bytes(&folder.join("document.json"), to_json(&doc).as_bytes())?;
        let keep: std::collections::BTreeSet<String> = asset_references(&doc).iter().filter_map(|n| n.split_once('/').map(|x| x.1.to_string())).collect();
        if let Ok(rd) = std::fs::read_dir(folder.join("assets")) {
            for item in rd.flatten() {
                let p = item.path();
                if p.is_file() && !keep.contains(&item.file_name().to_string_lossy().to_string()) {
                    let _ = std::fs::remove_file(p);
                }
            }
        }
        Ok(doc)
    }

    pub fn delete(&self, doc_id: &str) -> Result<(), Studio2Error> {
        let _ = std::fs::remove_dir_all(self.folder(doc_id)?);
        Ok(())
    }

    pub fn duplicate(&self, doc_id: &str, new_id: &str, name: &str) -> Result<Value, Studio2Error> {
        let src = self.folder(doc_id)?;
        let dst = self.folder(new_id)?;
        if dst.exists() {
            return Err(Studio2Error(format!("destination exists: {}", dst.display())));
        }
        crate::store::copy_tree(&src, &dst).map_err(io)?;
        let mut doc = self.load(new_id)?;
        doc["name"] = Value::String(name.to_string());
        self.save(&doc, &BTreeMap::new(), &BTreeMap::new())
    }
}

fn join(folder: &Path, name: &str) -> PathBuf { name.split('/').fold(folder.to_path_buf(), |p, part| p.join(part)) }

/// Temp file in the same folder + rename (`_write_bytes`).
pub fn write_bytes(path: &Path, blob: &[u8]) -> Result<(), Studio2Error> {
    let parent = path.parent().ok_or_else(|| Studio2Error("no parent folder".into()))?;
    std::fs::create_dir_all(parent).map_err(io)?;
    let tmp = parent.join(format!(".tmp-{}", super::new_id()));
    if let Err(e) = std::fs::write(&tmp, blob).and_then(|_| std::fs::rename(&tmp, path)) {
        let _ = std::fs::remove_file(&tmp);
        return Err(io(e));
    }
    Ok(())
}
