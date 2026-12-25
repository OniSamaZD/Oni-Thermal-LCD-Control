//! Editable theme document (port of `studio/document.py`): snapshot undo/redo, element operations, alignment
//! (including target-relative and semantic "smart" alignment), groups, templates and components, resources,
//! media backgrounds, JSON/package import-export and autosave/crash recovery.
//!
//! Qt signals become queued [`DocumentEvent`]s that the UI drains with [`SensorThemeDocument::take_events`].

use std::collections::{BTreeMap, HashSet};
use std::path::{Path, PathBuf};

use serde_json::{Map, Value, json};

use super::components::{MEDIA_PROJECT_LAYOUT, Template, anchored_position, component, component_template};
use super::friendly_element_name;
use crate::py::{pyround, round_digits};
use crate::render::SensorThemeRenderer;
use crate::sensor::sample_sensor_values;
use crate::store::{SensorThemeStore, StoredTheme};
use crate::theme::{
    ELEMENT_TYPES, MEDIA_BACKGROUND_CAPABILITY, MEDIA_BACKGROUND_ENGINE_VERSION, Result, SensorTheme, ThemeCanvas, ThemeElement, ThemeValidationError, applicable_element_fields,
    display_preset, media_background_kind, python_json_compact, python_json_signature,
};

#[derive(Debug, Clone, PartialEq)]
pub enum DocumentEvent {
    ThemeChanged,
    DirtyChanged(bool),
    HistoryChanged { can_undo: bool, can_redo: bool },
}

fn err<T>(m: impl Into<String>) -> Result<T> { Err(ThemeValidationError(m.into())) }
fn io(e: impl std::fmt::Display) -> ThemeValidationError { ThemeValidationError(e.to_string()) }

/// `_theme_signature`.
pub fn theme_signature(theme: &SensorTheme) -> String { python_json_signature(&theme.to_value()) }

/// Smart alignment result: (new x, new y, target id, confidence).
pub type SmartPlacement = (f64, f64, String, f64);

#[derive(Debug, Clone, Default, PartialEq)]
pub struct VisualRegions {
    pub gauge_centers: BTreeMap<String, (f64, f64, f64)>,
    pub gauge_bounds: BTreeMap<String, (f64, f64, f64, f64)>,
    pub text_safe_areas: Vec<(f64, f64, f64, f64)>,
    pub history_areas: Vec<(f64, f64, f64, f64)>,
    pub panel_areas: Vec<(f64, f64, f64, f64)>,
    pub decorative_areas: Vec<(f64, f64, f64, f64)>,
    pub reserved_spacing: Vec<(f64, f64, f64, f64)>,
}

pub struct SensorThemeDocument {
    pub store: SensorThemeStore,
    pub theme: Option<SensorTheme>,
    pub asset_root: Option<PathBuf>,
    pub built_in: bool,
    history: Vec<Value>,
    history_index: isize,
    saved_signature: String,
    saved_raw: Option<Value>,
    interaction_before: Option<Value>,
    pub clipboard: Vec<Value>,
    events: Vec<DocumentEvent>,
}

const TEXTUAL: [&str; 9] = ["sensor_value", "sensor_label", "sensor_label_value", "value_unit", "text", "clock", "date", "fps", "frametime"];

impl SensorThemeDocument {
    pub fn new(store: SensorThemeStore) -> Self {
        Self {
            store,
            theme: None,
            asset_root: None,
            built_in: false,
            history: Vec::new(),
            history_index: -1,
            saved_signature: String::new(),
            saved_raw: None,
            interaction_before: None,
            clipboard: Vec::new(),
            events: Vec::new(),
        }
    }

    pub fn take_events(&mut self) -> Vec<DocumentEvent> { std::mem::take(&mut self.events) }

    pub fn dirty(&self) -> bool { self.theme.as_ref().is_some_and(|t| theme_signature(t) != self.saved_signature) }
    pub fn can_undo(&self) -> bool { self.history_index > 0 }
    pub fn can_redo(&self) -> bool { self.history_index >= 0 && (self.history_index as usize) + 1 < self.history.len() }

    fn emit_state(&mut self) {
        let d = self.dirty();
        let (u, r) = (self.can_undo(), self.can_redo());
        self.events.push(DocumentEvent::DirtyChanged(d));
        self.events.push(DocumentEvent::HistoryChanged { can_undo: u, can_redo: r });
    }

    fn theme_ref(&self) -> Result<&SensorTheme> { self.theme.as_ref().ok_or_else(|| ThemeValidationError("no theme is open".into())) }

    pub fn load(&mut self, stored: &StoredTheme) -> Result<()> {
        let theme = SensorTheme::from_value(&stored.theme.to_value())?;
        let snapshot = theme.to_value();
        self.saved_signature = theme_signature(&theme);
        self.theme = Some(theme);
        self.asset_root = Some(stored.root.clone());
        self.built_in = stored.built_in;
        self.history = vec![snapshot.clone()];
        self.history_index = 0;
        self.saved_raw = Some(snapshot);
        self.interaction_before = None;
        self.events.push(DocumentEvent::ThemeChanged);
        self.emit_state();
        Ok(())
    }

    pub fn new_theme(&mut self, name: &str, preset: &str, width: Option<u32>, height: Option<u32>) -> Result<SensorTheme> {
        let theme = self.store.create(name, preset, width, height)?;
        self.asset_root = Some(self.store.user_directory.join(&theme.id));
        self.built_in = false;
        self.history = vec![theme.to_value()];
        self.history_index = 0;
        self.saved_signature = String::new();
        self.saved_raw = None;
        self.theme = Some(theme.clone());
        self.events.push(DocumentEvent::ThemeChanged);
        self.emit_state();
        Ok(theme)
    }

    fn replace(&mut self, raw: &Value) -> Result<()> {
        self.theme = Some(SensorTheme::from_value(raw)?);
        self.events.push(DocumentEvent::ThemeChanged);
        self.emit_state();
        Ok(())
    }

    fn record(&mut self, before: &Value) -> bool {
        let Some(theme) = &self.theme else { return false };
        let now = theme.to_value();
        if now == *before {
            return false;
        }
        self.history.truncate((self.history_index + 1) as usize);
        self.history.push(now);
        self.history_index += 1;
        self.events.push(DocumentEvent::ThemeChanged);
        self.emit_state();
        true
    }

    /// Apply an edit; the result is re-validated (every edit passes the theme validator) and recorded for undo.
    pub fn mutate(&mut self, callback: impl FnOnce(&mut SensorTheme)) -> Result<bool> {
        let Some(theme) = self.theme.as_mut() else { return Ok(false) };
        let before = theme.to_value();
        callback(theme);
        match SensorTheme::from_value(&theme.to_value()) {
            Ok(valid) => self.theme = Some(valid),
            Err(e) => {
                // the Python editor leaves the invalid edit in place; restoring keeps the document usable
                self.theme = Some(SensorTheme::from_value(&before)?);
                return Err(e);
            }
        }
        Ok(self.record(&before))
    }

    pub fn begin_interaction(&mut self) {
        if self.interaction_before.is_none() {
            if let Some(t) = &self.theme {
                self.interaction_before = Some(t.to_value());
            }
        }
    }

    pub fn end_interaction(&mut self) -> bool {
        match self.interaction_before.take() {
            Some(before) => self.record(&before),
            None => false,
        }
    }

    pub fn preview_changed(&mut self) {
        let d = self.dirty();
        self.events.push(DocumentEvent::DirtyChanged(d));
    }

    pub fn undo(&mut self) -> Result<bool> {
        if !self.can_undo() {
            return Ok(false);
        }
        self.history_index -= 1;
        let raw = self.history[self.history_index as usize].clone();
        self.replace(&raw)?;
        Ok(true)
    }

    pub fn redo(&mut self) -> Result<bool> {
        if !self.can_redo() {
            return Ok(false);
        }
        self.history_index += 1;
        let raw = self.history[self.history_index as usize].clone();
        self.replace(&raw)?;
        Ok(true)
    }

    pub fn discard_changes(&mut self) -> Result<bool> {
        let Some(snapshot) = self.saved_raw.clone() else { return Ok(false) };
        self.history = vec![snapshot.clone()];
        self.history_index = 0;
        self.replace(&snapshot)?;
        Ok(true)
    }

    pub fn element(&self, element_id: &str) -> Option<&ThemeElement> { self.theme.as_ref()?.elements.iter().find(|e| e.id == element_id) }

    fn unique_element_id(&self, base: &str) -> String {
        let existing: HashSet<&str> = self.theme.iter().flat_map(|t| t.elements.iter().map(|e| e.id.as_str())).collect();
        let cleaned: String = crate::py::casefold(base).chars().map(|c| if c.is_alphanumeric() { c } else { '-' }).collect();
        let clean = cleaned.trim_matches('-');
        let clean = if clean.is_empty() { "element".to_string() } else { clean.to_string() };
        let mut candidate: String = clean.chars().take(48).collect();
        let mut index = 2;
        while existing.contains(candidate.as_str()) {
            candidate = format!("{}-{index}", clean.chars().take(44).collect::<String>());
            index += 1;
        }
        candidate
    }

    fn resource_root_for_edit(&mut self) -> Result<PathBuf> {
        let id = self.theme_ref()?.id.clone();
        let root = match (&self.asset_root, self.built_in) {
            (Some(r), false) => r.clone(),
            _ => {
                let r = self.store.user_directory.join(".editor-work").join(&id);
                self.asset_root = Some(r.clone());
                r
            }
        };
        std::fs::create_dir_all(&root).map_err(io)?;
        Ok(root)
    }

    pub fn ensure_placeholder_asset(&mut self) -> Result<String> {
        let target = self.resource_root_for_edit()?.join("assets").join("placeholder.png");
        if !target.is_file() {
            std::fs::create_dir_all(target.parent().unwrap()).map_err(io)?;
            image::RgbaImage::from_pixel(160, 96, image::Rgba([0x07, 0x15, 0x22, 255])).save_with_format(&target, image::ImageFormat::Png).map_err(io)?;
        }
        Ok("assets/placeholder.png".into())
    }

    fn sanitized_stem(source: &Path, fallback: &str) -> String {
        let stem = source.file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
        let s: String = stem.chars().map(|c| if c.is_alphanumeric() || c == '-' || c == '_' { c } else { '-' }).take(48).collect();
        if s.is_empty() { fallback.to_string() } else { s }
    }

    fn suffix(path: &Path) -> String { path.extension().map(|e| format!(".{}", e.to_string_lossy().to_lowercase())).unwrap_or_default() }

    fn same_path(a: &Path, b: &Path) -> bool {
        match (a.canonicalize(), b.canonicalize()) {
            (Ok(x), Ok(y)) => x == y,
            _ => false,
        }
    }

    pub fn add_resource_file(&mut self, source: &Path, font: bool) -> Result<String> {
        if !source.is_file() {
            return err("selected resource does not exist");
        }
        let allowed: &[&str] = if font { &[".ttf", ".otf"] } else { &[".png", ".jpg", ".jpeg", ".webp", ".gif"] };
        let sfx = Self::suffix(source);
        if !allowed.contains(&sfx.as_str()) {
            return err("selected resource type is not supported");
        }
        let folder = if font { "fonts" } else { "assets" };
        let dir = self.resource_root_for_edit()?.join(folder);
        std::fs::create_dir_all(&dir).map_err(io)?;
        let stem = Self::sanitized_stem(source, "resource");
        let mut destination = dir.join(format!("{stem}{sfx}"));
        let mut index = 2;
        while destination.exists() && !Self::same_path(&destination, source) {
            destination = dir.join(format!("{stem}-{index}{sfx}"));
            index += 1;
        }
        if !Self::same_path(&destination, source) {
            std::fs::copy(source, &destination).map_err(io)?;
        }
        Ok(format!("{folder}/{}", destination.file_name().unwrap().to_string_lossy()))
    }

    pub fn add_element(&mut self, element_type: &str, position: Option<(f64, f64)>) -> Result<Option<ThemeElement>> {
        let theme = self.theme_ref()?;
        if !ELEMENT_TYPES.contains(&element_type) {
            return err(format!("unsupported element type: {element_type}"));
        }
        let (cw, ch) = (theme.canvas.width as f64, theme.canvas.height as f64);
        let (x, y) = position.unwrap_or((cw * 0.1, ch * 0.15));
        let mut raw = json!({"id": self.unique_element_id(element_type), "name": friendly_element_name(element_type), "type": element_type,
            "x": pyround(x), "y": pyround(y), "width": 260, "height": 70});
        let extra = match element_type {
            "text" => json!({"text": "Your text", "font_size": 32, "font_weight": 600}),
            "sensor_value" | "sensor_label" | "sensor_label_value" | "value_unit" => json!({"sensor_binding": "cpu.usage", "text": if element_type == "sensor_label" { "CPU USAGE" } else { "" }, "font_size": 30}),
            "image" | "icon" => json!({"asset": self.ensure_placeholder_asset()?, "width": 220, "height": 120}),
            "progress_bar" | "progress_indicator" | "horizontal_bar" => json!({"sensor_binding": "cpu.usage", "width": 360, "height": 28, "direction": "left_to_right", "corner_radius": 12}),
            "vertical_bar" => json!({"sensor_binding": "cpu.usage", "width": 36, "height": 220, "direction": "bottom_to_top", "corner_radius": 12}),
            "ring_gauge" | "arc_gauge" => json!({"sensor_binding": "cpu.usage", "width": 220, "height": 220, "thickness": 18}),
            "line_graph" | "area_graph" => json!({"sensor_binding": "cpu.usage", "width": 440, "height": 180, "fill": element_type == "area_graph", "background_color": "#071522", "border_color": "#164B67", "border_width": 1}),
            "clock" => json!({"width": 280, "text": "", "font_size": 42, "font_weight": 600, "alignment": "center"}),
            "date" => json!({"width": 360, "text": "", "font_size": 26, "alignment": "center"}),
            "fps" => json!({"sensor_binding": "game.fps", "unit": "FPS", "width": 240, "font_size": 38}),
            "frametime" => json!({"sensor_binding": "game.frametime", "unit": "ms", "width": 260, "font_size": 36, "decimal_precision": 1}),
            _ => json!({}),
        };
        for (k, v) in extra.as_object().unwrap() {
            raw[k] = v.clone();
        }
        let mut element = ThemeElement::from_value(&raw)?;
        element.x = element.x.min((cw - element.width).max(0.0));
        element.y = element.y.min((ch - element.height).max(0.0));
        let id = element.id.clone();
        self.mutate(|t| t.elements.push(element))?;
        Ok(self.element(&id).cloned())
    }

    pub fn delete(&mut self, element_ids: &[&str]) -> Result<bool> {
        let selected: HashSet<&str> = element_ids.iter().copied().collect();
        self.mutate(|t| t.elements.retain(|e| !selected.contains(e.id.as_str())))
    }

    pub fn copy(&mut self, element_ids: &[&str]) {
        let selected: HashSet<&str> = element_ids.iter().copied().collect();
        self.clipboard = self.theme.iter().flat_map(|t| t.elements.iter()).filter(|e| selected.contains(e.id.as_str())).map(ThemeElement::to_value).collect();
    }

    pub fn paste(&mut self) -> Result<Vec<String>> {
        let Some(theme) = &self.theme else { return Ok(Vec::new()) };
        if self.clipboard.is_empty() {
            return Ok(Vec::new());
        }
        let (cw, ch) = (theme.canvas.width as f64, theme.canvas.height as f64);
        let mut created = Vec::new();
        for raw in self.clipboard.clone() {
            let mut item = raw.clone();
            item["id"] = json!(self.unique_element_id(&crate::py::py_str(raw.get("id").unwrap_or(&json!("element")))));
            item["name"] = json!(format!("{} Copy", crate::py::py_str(raw.get("name").unwrap_or(&json!("Element")))));
            let f = |k: &str| raw[k].as_f64().unwrap_or(0.0);
            item["x"] = crate::py::num((cw - f("width")).min(f("x") + 16.0));
            item["y"] = crate::py::num((ch - f("height")).min(f("y") + 16.0));
            created.push(ThemeElement::from_value(&item)?);
        }
        let ids = created.iter().map(|e| e.id.clone()).collect();
        self.mutate(|t| t.elements.extend(created))?;
        Ok(ids)
    }

    pub fn duplicate_elements(&mut self, element_ids: &[&str]) -> Result<Vec<String>> {
        self.copy(element_ids);
        self.paste()
    }

    pub fn set_property(&mut self, element_id: &str, name: &str, value: Value) -> Result<bool> {
        let Some(current) = self.element(element_id) else { return Ok(false) };
        if !applicable_element_fields(&current.r#type)?.contains(name) {
            return Ok(false);
        }
        let mut raw = current.to_value();
        raw[name] = value;
        let replacement = ThemeElement::from_value(&raw)?;
        let id = element_id.to_string();
        self.mutate(move |t| {
            if let Some(slot) = t.elements.iter_mut().find(|e| e.id == id) {
                *slot = replacement;
            }
        })
    }

    pub fn reorder(&mut self, element_ids: &[&str], operation: &str) -> Result<bool> {
        let selected: HashSet<String> = element_ids.iter().map(|s| s.to_string()).collect();
        if self.theme.is_none() || selected.is_empty() {
            return Ok(false);
        }
        let op = operation.to_string();
        self.mutate(move |t| {
            let values: Vec<i64> = if t.elements.is_empty() { vec![0] } else { t.elements.iter().map(|e| e.z_index).collect() };
            let (hi, lo) = (*values.iter().max().unwrap(), *values.iter().min().unwrap());
            for e in t.elements.iter_mut().filter(|e| selected.contains(&e.id)) {
                match op.as_str() {
                    "front" => e.z_index = hi + 1,
                    "back" => e.z_index = lo - 1,
                    "forward" => e.z_index += 1,
                    "backward" => e.z_index -= 1,
                    _ => {}
                }
            }
        })
    }

    /// Apply a complete layer order (first id = front-most) as one undoable step; z values become 0..n-1.
    pub fn set_layer_order(&mut self, top_to_bottom: &[&str]) -> Result<bool> {
        let Some(theme) = &self.theme else { return Ok(false) };
        let mut a: Vec<&str> = top_to_bottom.to_vec();
        let mut b: Vec<&str> = theme.elements.iter().map(|e| e.id.as_str()).collect();
        a.sort();
        b.sort();
        if a != b {
            return Ok(false);
        }
        let n = top_to_bottom.len() as i64;
        let rank: BTreeMap<String, i64> = top_to_bottom.iter().enumerate().map(|(i, id)| (id.to_string(), n - 1 - i as i64)).collect();
        self.mutate(move |t| {
            for e in &mut t.elements {
                e.z_index = rank[&e.id];
            }
        })
    }

    pub fn align(&mut self, element_ids: &[&str], operation: &str, target_id: Option<&str>) -> Result<bool> {
        let Some(theme) = &self.theme else { return Ok(false) };
        let selected_ids: HashSet<String> = element_ids.iter().map(|s| s.to_string()).collect();
        let count = theme.elements.iter().filter(|e| selected_ids.contains(&e.id)).count();
        let center_ops = ["center_h", "center_v", "center"];
        if count < 2 && !center_ops.contains(&operation) {
            return Ok(false);
        }
        let target_ops = [
            "center_in_target", "center_in_target_h", "center_in_target_v", "align_to_target_left", "align_to_target_right", "align_to_target_top", "align_to_target_bottom",
            "center_on_target", "center_on_target_h", "center_on_target_v", "align_to_target_hcenter", "align_to_target_vcenter",
        ];
        let basic = ["left", "hcenter", "right", "top", "vcenter", "bottom", "center_h", "center_v", "center", "distribute_h", "distribute_v"];
        if target_ops.contains(&operation) {
            let Some(tid) = target_id.filter(|t| !t.is_empty()) else { return err(format!("operation '{operation}' requires a target_id")) };
            if !theme.elements.iter().any(|e| e.id == tid) {
                return err(format!("target element '{tid}' not found"));
            }
        } else if !basic.contains(&operation) {
            return err(format!("unsupported alignment operation: {operation}"));
        }
        let target = match target_id.filter(|t| !t.is_empty()) {
            Some(tid) => Some(theme.elements.iter().find(|e| e.id == tid).cloned().ok_or_else(|| ThemeValidationError(format!("target element '{tid}' not found")))?),
            None => None,
        };
        let op = operation.to_string();
        self.mutate(move |t| {
            let (cw, ch) = (t.canvas.width as f64, t.canvas.height as f64);
            let mut sel: Vec<&mut ThemeElement> = t.elements.iter_mut().filter(|e| selected_ids.contains(&e.id)).collect();
            if sel.is_empty() {
                return;
            }
            let left = sel.iter().map(|e| e.x).fold(f64::INFINITY, f64::min);
            let right = sel.iter().map(|e| e.x + e.width).fold(f64::NEG_INFINITY, f64::max);
            let top = sel.iter().map(|e| e.y).fold(f64::INFINITY, f64::min);
            let bottom = sel.iter().map(|e| e.y + e.height).fold(f64::NEG_INFINITY, f64::max);
            let tc = target.as_ref().map(|g| (g.x + g.width / 2.0, g.y + g.height / 2.0, g.x, g.y, g.width, g.height));
            match op.as_str() {
                "left" => sel.iter_mut().for_each(|e| e.x = left),
                "hcenter" => sel.iter_mut().for_each(|e| e.x = (left + right) / 2.0 - e.width / 2.0),
                "right" => sel.iter_mut().for_each(|e| e.x = right - e.width),
                "top" => sel.iter_mut().for_each(|e| e.y = top),
                "vcenter" => sel.iter_mut().for_each(|e| e.y = (top + bottom) / 2.0 - e.height / 2.0),
                "bottom" => sel.iter_mut().for_each(|e| e.y = bottom - e.height),
                "center_h" => sel.iter_mut().for_each(|e| e.x = cw / 2.0 - e.width / 2.0),
                "center_v" => sel.iter_mut().for_each(|e| e.y = ch / 2.0 - e.height / 2.0),
                "center" => sel.iter_mut().for_each(|e| {
                    e.x = cw / 2.0 - e.width / 2.0;
                    e.y = ch / 2.0 - e.height / 2.0;
                }),
                "center_in_target" | "center_on_target" => {
                    if let Some((cx, cy, ..)) = tc {
                        sel.iter_mut().for_each(|e| {
                            e.x = cx - e.width / 2.0;
                            e.y = cy - e.height / 2.0;
                        })
                    }
                }
                "center_in_target_h" | "center_on_target_h" | "align_to_target_hcenter" => {
                    if let Some((cx, ..)) = tc {
                        sel.iter_mut().for_each(|e| e.x = cx - e.width / 2.0)
                    }
                }
                "center_in_target_v" | "center_on_target_v" | "align_to_target_vcenter" => {
                    if let Some((_, cy, ..)) = tc {
                        sel.iter_mut().for_each(|e| e.y = cy - e.height / 2.0)
                    }
                }
                "align_to_target_left" => {
                    if let Some((_, _, tx, ..)) = tc {
                        sel.iter_mut().for_each(|e| e.x = tx)
                    }
                }
                "align_to_target_right" => {
                    if let Some((_, _, tx, _, tw, _)) = tc {
                        sel.iter_mut().for_each(|e| e.x = tx + tw - e.width)
                    }
                }
                "align_to_target_top" => {
                    if let Some((_, _, _, ty, ..)) = tc {
                        sel.iter_mut().for_each(|e| e.y = ty)
                    }
                }
                "align_to_target_bottom" => {
                    if let Some((_, _, _, ty, _, th)) = tc {
                        sel.iter_mut().for_each(|e| e.y = ty + th - e.height)
                    }
                }
                "distribute_h" => {
                    sel.sort_by(|a, b| a.x.partial_cmp(&b.x).unwrap_or(std::cmp::Ordering::Equal));
                    let gap = (right - left - sel.iter().map(|e| e.width).sum::<f64>()) / (sel.len() as f64 - 1.0);
                    let mut cursor = left;
                    for e in sel.iter_mut() {
                        e.x = cursor;
                        cursor += e.width + gap;
                    }
                }
                _ => {
                    sel.sort_by(|a, b| a.y.partial_cmp(&b.y).unwrap_or(std::cmp::Ordering::Equal));
                    let gap = (bottom - top - sel.iter().map(|e| e.height).sum::<f64>()) / (sel.len() as f64 - 1.0);
                    let mut cursor = top;
                    for e in sel.iter_mut() {
                        e.y = cursor;
                        cursor += e.height + gap;
                    }
                }
            }
        })
    }

    // ------------------------------------------------------------------ semantic alignment

    /// The semantic role of an element (cpu_gauge, gpu_temperature, history_graph, artwork, ...).
    pub fn element_semantic_role(element: &ThemeElement) -> &'static str {
        let etype = element.r#type.as_str();
        let ename = element.name.to_lowercase();
        let eid = element.id.to_lowercase();
        let has = |k: &str| ename.contains(k) || eid.contains(k);
        if etype == "arc_gauge" || etype == "ring_gauge" {
            return if has("cpu") { "cpu_gauge" } else if has("gpu") { "gpu_gauge" } else { "gauge" };
        }
        if etype == "line_graph" || etype == "area_graph" {
            return if has("cpu") { "cpu_history" } else if has("gpu") { "gpu_history" } else { "history_graph" };
        }
        if !element.sensor_binding.is_empty() {
            let b = element.sensor_binding.to_lowercase();
            let bh = |k: &str| b.contains(k);
            if bh("cpu") && bh("temp") { return "cpu_temperature" }
            if bh("gpu") && bh("temp") { return "gpu_temperature" }
            if bh("cpu") && (bh("usage") || bh("load")) { return "cpu_usage" }
            if bh("gpu") && (bh("usage") || bh("load")) { return "gpu_usage" }
            if bh("cpu") && bh("clock") { return "cpu_clock" }
            if bh("gpu") && bh("clock") { return "gpu_clock" }
            if bh("fan") && bh("cpu") { return "cpu_fan" }
            if bh("fan") && bh("gpu") { return "gpu_fan" }
            if bh("memory") || bh("ram") { return "memory" }
            if bh("vram") || bh("gpu.memory") { return "vram" }
            if bh("fps") { return "fps" }
            if bh("frametime") { return "frametime" }
            if bh("network") { return "network" }
            if bh("storage") { return "storage" }
        }
        if ["sensor_value", "sensor_label", "sensor_label_value", "value_unit", "text"].contains(&etype) {
            if has("temp") || has("temperature") {
                return if has("cpu") { "cpu_temperature" } else if has("gpu") { "gpu_temperature" } else { "temperature" };
            }
            if has("usage") || has("load") || has("util") {
                return if has("cpu") { "cpu_usage" } else if has("gpu") { "gpu_usage" } else { "usage" };
            }
            if has("clock") || has("freq") || has("mhz") || has("ghz") {
                return if has("cpu") { "cpu_clock" } else if has("gpu") { "gpu_clock" } else { "clock" };
            }
            if has("fan") || ename.contains("rpm") {
                return if has("cpu") { "cpu_fan" } else if has("gpu") { "gpu_fan" } else { "fan" };
            }
            if ename.contains("memory") || ename.contains("ram") || eid.contains("memory") { return "memory" }
            if has("vram") { return "vram" }
            if has("fps") { return "fps" }
            if has("frametime") { return "frametime" }
            // (Python checks clock/date types inside this branch, where they can never match)
        }
        if etype == "image" || etype == "icon" { return "artwork" }
        if ["progress_bar", "progress_indicator", "horizontal_bar", "vertical_bar"].contains(&etype) { return "bar" }
        "unknown"
    }

    /// Visual regions of the theme: gauge centres, text-safe areas, panels, decorative areas, margins.
    pub fn detect_visual_regions(&self) -> VisualRegions {
        let mut r = VisualRegions::default();
        let Some(theme) = &self.theme else { return r };
        let (cw, ch) = (theme.canvas.width as f64, theme.canvas.height as f64);
        for e in theme.elements.iter().filter(|e| e.visible) {
            let role = Self::element_semantic_role(e);
            let (ex, ey, ew, eh) = (e.x, e.y, e.width, e.height);
            let (cx, cy) = (ex + ew / 2.0, ey + eh / 2.0);
            if role.ends_with("_gauge") || e.r#type == "arc_gauge" || e.r#type == "ring_gauge" {
                let radius = ew.min(eh) / 2.0;
                r.gauge_centers.insert(role.into(), (cx, cy, radius));
                r.gauge_bounds.insert(role.into(), (ex, ey, ew, eh));
                let inner = radius * 0.7;
                r.text_safe_areas.push((cx - inner, cy - inner, inner * 2.0, inner * 2.0));
            } else if role.ends_with("_history") || e.r#type == "line_graph" || e.r#type == "area_graph" {
                r.history_areas.push((ex, ey, ew, eh));
            } else if ["artwork", "image", "icon"].contains(&role) && ew > 100.0 && eh > 100.0 {
                r.decorative_areas.push((ex, ey, ew, eh));
            } else if ["memory", "vram", "fps", "clock", "date", "fan", "cpu_fan", "gpu_fan"].contains(&role) {
                r.panel_areas.push((ex, ey, ew, eh));
            } else if TEXTUAL.contains(&e.r#type.as_str()) {
                r.text_safe_areas.push((ex, ey, ew, eh));
            }
        }
        let margin = cw.min(ch) * 0.02;
        r.reserved_spacing.extend([(0.0, 0.0, cw, margin), (0.0, ch - margin, cw, margin), (0.0, 0.0, margin, ch), (cw - margin, 0.0, margin, ch)]);
        r
    }

    /// Compatible targets for an element: (target id, reason, confidence), best first.
    pub fn find_smart_targets(&self, element: &ThemeElement) -> Vec<(String, String, f64)> {
        let Some(theme) = &self.theme else { return Vec::new() };
        let role = Self::element_semantic_role(element);
        let regions = self.detect_visual_regions();
        let mut targets: Vec<(String, String, f64)> = Vec::new();
        let first_with_role = |want: &str| theme.elements.iter().find(|e| Self::element_semantic_role(e) == want);
        if ["cpu_temperature", "cpu_usage", "cpu_clock", "cpu_fan"].contains(&role) {
            if regions.gauge_centers.contains_key("cpu_gauge") {
                if let Some(e) = first_with_role("cpu_gauge") {
                    targets.push((e.id.clone(), format!("CPU gauge center for {role}"), 0.95));
                }
            }
        } else if ["gpu_temperature", "gpu_usage", "gpu_clock", "gpu_fan"].contains(&role) && regions.gauge_centers.contains_key("gpu_gauge") {
            if let Some(e) = first_with_role("gpu_gauge") {
                targets.push((e.id.clone(), format!("GPU gauge center for {role}"), 0.95));
            }
        }
        if role == "cpu_usage" || role == "cpu_clock" {
            for e in theme.elements.iter().filter(|e| Self::element_semantic_role(e) == "cpu_history") {
                targets.push((e.id.clone(), format!("CPU history graph for {role}"), 0.7));
            }
        }
        if role == "gpu_usage" || role == "gpu_clock" {
            for e in theme.elements.iter().filter(|e| Self::element_semantic_role(e) == "gpu_history") {
                targets.push((e.id.clone(), format!("GPU history graph for {role}"), 0.7));
            }
        }
        if ["memory", "vram", "fps", "clock", "date", "fan", "cpu_fan", "gpu_fan"].contains(&role) {
            for (px, py, pw, ph) in &regions.panel_areas {
                if let Some(e) = theme.elements.iter().find(|e| e.x <= *px && e.y <= *py && e.x + e.width >= px + pw && e.y + e.height >= py + ph) {
                    targets.push((e.id.clone(), format!("Panel area for {role}"), 0.8));
                }
            }
        }
        if role.ends_with("_temperature") || role.ends_with("_usage") || role.ends_with("_clock") {
            let ids: Vec<String> = targets.iter().map(|t| t.0.clone()).collect();
            for e in theme.elements.iter() {
                if (e.r#type == "arc_gauge" || e.r#type == "ring_gauge") && !ids.contains(&e.id) {
                    targets.push((e.id.clone(), format!("Fallback gauge for {role}"), 0.5));
                }
            }
        }
        if targets.is_empty() {
            targets.push(("canvas_center".into(), "Canvas center (fallback)".into(), 0.3));
        }
        targets
    }

    /// Smart alignment positions without applying them.
    pub fn smart_align_preview(&self, element_ids: &[&str]) -> BTreeMap<String, SmartPlacement> {
        let mut results = BTreeMap::new();
        let Some(theme) = &self.theme else { return results };
        let selected: HashSet<&str> = element_ids.iter().copied().collect();
        for element in theme.elements.iter().filter(|e| selected.contains(e.id.as_str())) {
            let targets = self.find_smart_targets(element);
            let Some((best, _reason, confidence)) = targets.first().cloned() else {
                results.insert(element.id.clone(), (element.x, element.y, "none".into(), 0.0));
                continue;
            };
            let (nx, ny) = if best == "canvas_center" {
                (theme.canvas.width as f64 / 2.0 - element.width / 2.0, theme.canvas.height as f64 / 2.0 - element.height / 2.0)
            } else if let Some(t) = theme.elements.iter().find(|e| e.id == best) {
                (t.x + t.width / 2.0 - element.width / 2.0, t.y + t.height / 2.0 - element.height / 2.0)
            } else {
                (element.x, element.y)
            };
            results.insert(element.id.clone(), (round_digits(nx, 1), round_digits(ny, 1), best, confidence));
        }
        results
    }

    /// Perform (or only preview) smart alignment; positions are clamped to the canvas.
    pub fn smart_align(&mut self, element_ids: &[&str], apply: bool) -> Result<BTreeMap<String, SmartPlacement>> {
        let preview = self.smart_align_preview(element_ids);
        if !apply || self.theme.is_none() || preview.is_empty() {
            return Ok(preview);
        }
        let p = preview.clone();
        self.mutate(move |t| {
            let (cw, ch) = (t.canvas.width as f64, t.canvas.height as f64);
            for (id, (nx, ny, _, _)) in &p {
                if let Some(e) = t.elements.iter_mut().find(|e| &e.id == id) {
                    e.x = 0f64.max(nx.min((cw - e.width).max(0.0)));
                    e.y = 0f64.max(ny.min((ch - e.height).max(0.0)));
                }
            }
        })?;
        Ok(preview)
    }

    pub fn show_detected_regions(&self) -> VisualRegions { self.detect_visual_regions() }

    pub fn get_element_center(&self, element_id: &str) -> Option<(f64, f64)> { self.element(element_id).map(|e| (e.x + e.width / 2.0, e.y + e.height / 2.0)) }

    pub fn get_target_center(&self, target_id: &str) -> Option<(f64, f64)> {
        if target_id == "canvas_center" {
            if let Some(t) = &self.theme {
                return Some((t.canvas.width as f64 / 2.0, t.canvas.height as f64 / 2.0));
            }
        }
        self.get_element_center(target_id)
    }

    // ------------------------------------------------------------------ flags, groups, templates

    pub fn set_flag(&mut self, element_ids: &[&str], name: &str, value: bool) -> Result<bool> {
        let selected: HashSet<String> = element_ids.iter().map(|s| s.to_string()).collect();
        let name = name.to_string();
        self.mutate(move |t| {
            for e in t.elements.iter_mut().filter(|e| selected.contains(&e.id)) {
                match name.as_str() {
                    "visible" => e.visible = value,
                    "locked" => e.locked = value,
                    "italic" => e.italic = value,
                    "shadow" => e.shadow = value,
                    "glow" => e.glow = value,
                    "fill" => e.fill = value,
                    "smoothing" => e.smoothing = value,
                    "automatic_scale" => e.automatic_scale = value,
                    _ => {}
                }
            }
        })
    }

    pub fn group(&mut self, element_ids: &[&str], group_id: Option<&str>) -> Result<String> {
        let selected: HashSet<String> = element_ids.iter().map(|s| s.to_string()).collect();
        let Some(theme) = &self.theme else { return Ok(String::new()) };
        if selected.len() < 2 {
            return Ok(String::new());
        }
        let gid = match group_id {
            Some(g) => g.to_string(),
            None => {
                let existing: HashSet<&str> = theme.elements.iter().map(|e| e.group_id.as_str()).filter(|g| !g.is_empty()).collect();
                let mut index = 1;
                let mut g = "group".to_string();
                while existing.contains(g.as_str()) {
                    index += 1;
                    g = format!("group-{index}");
                }
                g
            }
        };
        let g2 = gid.clone();
        self.mutate(move |t| t.elements.iter_mut().filter(|e| selected.contains(&e.id)).for_each(|e| e.group_id = g2.clone()))?;
        Ok(gid)
    }

    pub fn ungroup(&mut self, element_ids: &[&str]) -> Result<bool> {
        let selected: HashSet<String> = element_ids.iter().map(|s| s.to_string()).collect();
        self.mutate(move |t| t.elements.iter_mut().filter(|e| selected.contains(&e.id)).for_each(|e| e.group_id.clear()))
    }

    pub fn group_members(&self, element_id: &str) -> Vec<String> {
        match self.element(element_id) {
            None => Vec::new(),
            Some(e) if e.group_id.is_empty() => vec![element_id.to_string()],
            Some(e) => self.theme.as_ref().unwrap().elements.iter().filter(|x| x.group_id == e.group_id).map(|x| x.id.clone()).collect(),
        }
    }

    pub fn transform_group(&mut self, element_ids: &[&str], dx: f64, dy: f64, scale: f64) -> Result<bool> {
        let selected: HashSet<&str> = element_ids.iter().copied().collect();
        let Some(theme) = &self.theme else { return Ok(false) };
        if scale <= 0.0 {
            return Ok(false);
        }
        let groups: HashSet<&str> = theme.elements.iter().filter(|o| selected.contains(o.id.as_str()) && !o.group_id.is_empty()).map(|o| o.group_id.as_str()).collect();
        let members: HashSet<String> = theme
            .elements
            .iter()
            .filter(|e| selected.contains(e.id.as_str()) || (!e.group_id.is_empty() && groups.contains(e.group_id.as_str())))
            .map(|e| e.id.clone())
            .collect();
        if members.is_empty() {
            return Ok(false);
        }
        let left = theme.elements.iter().filter(|e| members.contains(&e.id)).map(|e| e.x).fold(f64::INFINITY, f64::min);
        let top = theme.elements.iter().filter(|e| members.contains(&e.id)).map(|e| e.y).fold(f64::INFINITY, f64::min);
        self.mutate(move |t| {
            for e in t.elements.iter_mut().filter(|e| members.contains(&e.id)) {
                e.x = left + (e.x - left) * scale + dx;
                e.y = top + (e.y - top) * scale + dy;
                e.width *= scale;
                e.height *= scale;
            }
        })
    }

    pub fn create_template(&self, element_ids: &[&str], name: &str) -> Result<Template> {
        let selected: HashSet<&str> = element_ids.iter().copied().collect();
        let elements: Vec<&ThemeElement> = self.theme.iter().flat_map(|t| t.elements.iter()).filter(|e| selected.contains(e.id.as_str())).collect();
        if elements.is_empty() {
            return err("a template requires at least one element");
        }
        let left = elements.iter().map(|e| e.x).fold(f64::INFINITY, f64::min);
        let top = elements.iter().map(|e| e.y).fold(f64::INFINITY, f64::min);
        let raw = elements
            .iter()
            .map(|e| {
                let mut v = e.to_value();
                v["x"] = crate::py::num(e.x - left);
                v["y"] = crate::py::num(e.y - top);
                v
            })
            .collect();
        Ok(Template { name: name.chars().take(128).collect(), elements: raw })
    }

    pub fn insert_template(&mut self, template: &Template, position: (f64, f64)) -> Result<Vec<String>> {
        let Some(theme) = &self.theme else { return Ok(Vec::new()) };
        let used: HashSet<String> = theme.elements.iter().map(|e| e.group_id.clone()).filter(|g| !g.is_empty()).collect();
        let mut group_id = self.unique_element_id("group");
        let mut index = 2;
        while used.contains(&group_id) {
            group_id = format!("group-{index}");
            index += 1;
        }
        let mut created = Vec::new();
        for source in &template.elements {
            let mut raw = source.clone();
            raw["id"] = json!(self.unique_element_id(&crate::py::py_str(source.get("id").unwrap_or(&json!("element")))));
            raw["group_id"] = json!(group_id);
            raw["x"] = crate::py::num(source.get("x").and_then(Value::as_f64).unwrap_or(0.0) + position.0);
            raw["y"] = crate::py::num(source.get("y").and_then(Value::as_f64).unwrap_or(0.0) + position.1);
            created.push(ThemeElement::from_value(&raw)?);
        }
        let ids = created.iter().map(|e| e.id.clone()).collect();
        self.mutate(|t| t.elements.extend(created))?;
        Ok(ids)
    }

    /// Insert a ready-made component as one grouped, undoable step (centred when no position is given).
    pub fn insert_component(&mut self, key: &str, position: Option<(f64, f64)>) -> Result<Vec<String>> {
        let Some(theme) = &self.theme else { return Ok(Vec::new()) };
        if component(key).is_none() {
            return err(format!("unknown component: {key}"));
        }
        let canvas = (theme.canvas.width, theme.canvas.height);
        let template = component_template(key, canvas.1).unwrap();
        let pos = position.unwrap_or_else(|| anchored_position(&template, canvas, 0.5, 0.5));
        self.insert_template(&template, pos)
    }

    /// New project whose background is the chosen photo, GIF or video, with a starter set of sensor components.
    pub fn new_from_media(&mut self, path: &Path, preset: &str, name: Option<&str>, components: Option<&[(&str, f64, f64)]>) -> Result<SensorTheme> {
        let file = path.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
        if media_background_kind(&file).is_empty() {
            return err("choose a photo, GIF or video file");
        }
        let stem = path.file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
        let title = match name.filter(|n| !n.is_empty()) {
            Some(n) => n.to_string(),
            None => {
                let t = py_title(stem.replace(['_', '-'], " ").trim());
                if t.is_empty() { "Media Project".into() } else { t }
            }
        };
        self.new_theme(&title, preset, None, None)?;
        self.import_background(path)?;
        let canvas = {
            let t = self.theme_ref()?;
            (t.canvas.width, t.canvas.height)
        };
        for (key, fx, fy) in components.unwrap_or(&MEDIA_PROJECT_LAYOUT) {
            let template = component_template(key, canvas.1).ok_or_else(|| ThemeValidationError(format!("unknown component: {key}")))?;
            let pos = anchored_position(&template, canvas, *fx, *fy);
            self.insert_template(&template, pos)?;
        }
        Ok(self.theme.clone().unwrap())
    }

    pub fn change_canvas(&mut self, preset: &str, width: Option<u32>, height: Option<u32>, scale: bool) -> Result<bool> {
        let Some(theme) = &self.theme else { return Ok(false) };
        let (width, height) = match display_preset(preset) {
            Some((w, h)) => (w, h),
            None => match (width, height) {
                (Some(w), Some(h)) => (w, h),
                _ => return err("custom canvas requires width and height"),
            },
        };
        let (ow, oh) = (theme.canvas.width as f64, theme.canvas.height as f64);
        let canvas = ThemeCanvas::new(width as i64, height as i64, preset, &theme.canvas.scale_mode)?;
        self.mutate(move |t| {
            if scale {
                let (sx, sy) = (width as f64 / ow, height as f64 / oh);
                for e in &mut t.elements {
                    e.x *= sx;
                    e.y *= sy;
                    e.width *= sx;
                    e.height *= sy;
                    if ["text", "sensor_value", "sensor_label", "clock", "date"].contains(&e.r#type.as_str()) {
                        e.font_size = 1f64.max(e.font_size * sx.min(sy));
                    }
                }
            }
            t.canvas = canvas;
        })
    }

    fn copy_resources(&self, destination: &Path) -> Result<()> {
        let Some(theme) = &self.theme else { return Ok(()) };
        let mut refs: std::collections::BTreeSet<String> = theme.elements.iter().flat_map(|e| [e.asset.clone(), e.font_file.clone()]).filter(|v| !v.is_empty()).collect();
        if !theme.background_asset.is_empty() {
            refs.insert(theme.background_asset.clone());
        }
        if !theme.background_media.is_empty() {
            refs.insert(theme.background_media.clone());
        }
        for reference in refs {
            let source = self.asset_root.as_ref().map(|r| crate::media::resource_path(r, &reference));
            let target = crate::media::resource_path(destination, &reference);
            let exists = source.as_ref().is_some_and(|s| s.is_file());
            if !exists && reference == theme.background_media {
                continue; // missing media is reported by the editor and can be relinked; it must not block saving
            }
            let Some(source) = source.filter(|_| exists) else { return err(format!("referenced theme resource is missing: {reference}")) };
            if Self::same_path(&source, &target) {
                continue;
            }
            std::fs::create_dir_all(target.parent().unwrap()).map_err(io)?;
            std::fs::copy(&source, &target).map_err(io)?;
        }
        Ok(())
    }

    pub fn save(&mut self) -> Result<PathBuf> {
        let theme = self.theme_ref()?.clone();
        if self.built_in {
            return err("built-in themes require Save As");
        }
        let destination = self.store.user_directory.join(&theme.id);
        self.copy_resources(&destination)?;
        let target = self.store.save(&theme)?;
        self.asset_root = Some(destination);
        self.saved_signature = theme_signature(&theme);
        self.saved_raw = Some(theme.to_value());
        self.discard_recovery();
        self.emit_state();
        Ok(target)
    }

    pub fn save_as(&mut self, name: &str) -> Result<PathBuf> {
        let current = self.theme_ref()?.clone();
        let identity = self.store.create(name, &current.canvas.preset, Some(current.canvas.width), Some(current.canvas.height))?;
        let mut raw = current.to_value();
        raw["id"] = json!(identity.id);
        raw["name"] = json!(name);
        let replacement = SensorTheme::from_value(&raw)?;
        let destination = self.store.user_directory.join(&replacement.id);
        let (old_theme, old_root) = (self.theme.clone(), self.asset_root.clone());
        self.theme = Some(replacement.clone());
        let result = self.copy_resources(&destination).and_then(|_| self.store.save(&replacement));
        let target = match result {
            Ok(t) => t,
            Err(e) => {
                self.theme = old_theme;
                self.asset_root = old_root;
                return Err(e);
            }
        };
        self.asset_root = Some(destination);
        self.built_in = false;
        self.history = vec![replacement.to_value()];
        self.history_index = 0;
        self.saved_signature = theme_signature(&replacement);
        self.saved_raw = Some(replacement.to_value());
        self.events.push(DocumentEvent::ThemeChanged);
        self.emit_state();
        Ok(target)
    }

    pub fn duplicate_theme(&mut self, name: &str) -> Result<PathBuf> { self.save_as(name) }

    pub fn rename(&mut self, name: &str) -> Result<SensorTheme> {
        let id = match &self.theme {
            Some(t) if !self.built_in => t.id.clone(),
            _ => return err("only user themes can be renamed"),
        };
        let renamed = self.store.rename(&id, name)?;
        let stored = self.store.get(&renamed.id)?;
        self.load(&stored)?;
        Ok(renamed)
    }

    pub fn delete_theme(&mut self) -> Result<()> {
        if let Some(t) = &self.theme {
            let id = t.id.clone();
            self.store.delete(&id)?;
        }
        Ok(())
    }

    pub fn import_package(&mut self, path: &Path) -> Result<SensorTheme> {
        let imported = self.store.import_package(path)?;
        let stored = self.store.get(&imported.id)?;
        self.load(&stored)?;
        Ok(imported)
    }

    pub fn export_package(&mut self, path: &Path, renderer: Option<&mut SensorThemeRenderer>) -> Result<PathBuf> {
        let theme = self.theme_ref()?.clone();
        let values = sample_sensor_values();
        let mut own;
        let r = match renderer {
            Some(r) => r,
            None => {
                own = SensorThemeRenderer::default();
                &mut own
            }
        };
        let preview = r.thumbnail(&theme, &values, self.asset_root.as_deref(), (480, 120));
        crate::package::export_theme_package(&theme, path, self.asset_root.as_deref(), Some(&preview))
    }

    pub fn import_json(&mut self, path: &Path) -> Result<SensorTheme> {
        let meta = std::fs::metadata(path).ok().filter(|m| m.is_file());
        if meta.is_none_or(|m| m.len() > 2 * 1024 * 1024) {
            return err("layout JSON is missing or exceeds 2 MB");
        }
        let text = std::fs::read_to_string(path).map_err(|e| ThemeValidationError(format!("invalid layout JSON: {e}")))?;
        let raw: Value = serde_json::from_str(&text).map_err(|e| ThemeValidationError(format!("invalid layout JSON: {e}")))?;
        let theme = SensorTheme::from_value(&raw)?;
        let snapshot = theme.to_value();
        self.saved_signature = theme_signature(&theme);
        self.theme = Some(theme.clone());
        self.asset_root = path.parent().map(Path::to_path_buf);
        self.built_in = false;
        self.history = vec![snapshot.clone()];
        self.history_index = 0;
        self.saved_raw = Some(snapshot);
        self.events.push(DocumentEvent::ThemeChanged);
        self.emit_state();
        Ok(theme)
    }

    pub fn export_json(&self, path: &Path) -> Result<PathBuf> {
        let theme = self.theme.as_ref().ok_or_else(|| ThemeValidationError("no layout is open".into()))?;
        let target = if Self::suffix(path) != ".json" { path.with_extension("json") } else { path.to_path_buf() };
        let parent = target.parent().map(Path::to_path_buf).unwrap_or_else(|| PathBuf::from("."));
        std::fs::create_dir_all(&parent).map_err(io)?;
        self.copy_resources(&parent)?;
        std::fs::write(&target, crate::py::text_mode(&theme.to_json_pretty())).map_err(io)?;
        Ok(target)
    }

    /// A still picture becomes the background image; an animated GIF or a video becomes the media background.
    pub fn import_background(&mut self, path: &Path) -> Result<String> {
        let file = path.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
        let kind = media_background_kind(&file);
        if kind == "video" || (kind == "gif" && is_animated(path)) {
            return self.set_media_background(path);
        }
        let relative = self.add_resource_file(path, false)?;
        let r = relative.clone();
        self.mutate(move |t| {
            t.background_asset = r;
            t.background_locked = true;
        })?;
        Ok(relative)
    }

    fn add_media_file(&mut self, source: &Path) -> Result<String> {
        if !source.is_file() {
            return err("selected media file does not exist");
        }
        let file = source.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
        if media_background_kind(&file).is_empty() {
            return err("choose a photo, GIF or video file");
        }
        let folder = self.resource_root_for_edit()?.join("media");
        std::fs::create_dir_all(&folder).map_err(io)?;
        let stem = Self::sanitized_stem(source, "media");
        let sfx = Self::suffix(source);
        let mut destination = folder.join(format!("{stem}{sfx}"));
        let mut index = 2;
        while destination.exists() && !Self::same_path(&destination, source) && !same_file(&destination, source) {
            destination = folder.join(format!("{stem}-{index}{sfx}"));
            index += 1;
        }
        if !Self::same_path(&destination, source) && !destination.exists() {
            std::fs::copy(source, &destination).map_err(io)?;
        }
        Ok(format!("media/{}", destination.file_name().unwrap().to_string_lossy()))
    }

    pub fn set_media_background(&mut self, path: &Path) -> Result<String> {
        let relative = self.add_media_file(path)?;
        let r = relative.clone();
        self.mutate(move |t| {
            t.background_media = r;
            let mut engine: Map<String, Value> = t.metadata.get("oni_engine").and_then(Value::as_object).cloned().unwrap_or_default();
            let mut caps: Vec<Value> = engine.get("capabilities").and_then(Value::as_array).map(|a| a.iter().filter(|v| v.is_string()).cloned().collect()).unwrap_or_default();
            if !caps.iter().any(|c| c == MEDIA_BACKGROUND_CAPABILITY) {
                caps.push(json!(MEDIA_BACKGROUND_CAPABILITY));
            }
            engine.insert("capabilities".into(), Value::Array(caps));
            let current = engine.get("minimum_version").filter(|v| crate::py::truthy(v)).and_then(crate::py::py_int).unwrap_or(1);
            engine.insert("minimum_version".into(), json!(current.max(MEDIA_BACKGROUND_ENGINE_VERSION)));
            t.metadata.insert("oni_engine".into(), Value::Object(engine));
        })?;
        Ok(relative)
    }

    pub fn clear_media_background(&mut self) -> Result<bool> {
        self.mutate(|t| {
            t.background_media.clear();
            let mut engine: Map<String, Value> = t.metadata.get("oni_engine").and_then(Value::as_object).cloned().unwrap_or_default();
            if !engine.is_empty() {
                let caps: Vec<Value> = engine.get("capabilities").and_then(Value::as_array).map(|a| a.iter().filter(|v| *v != MEDIA_BACKGROUND_CAPABILITY).cloned().collect()).unwrap_or_default();
                engine.insert("capabilities".into(), Value::Array(caps.clone()));
                if engine.get("minimum_version").cloned().unwrap_or(json!(1)) == json!(MEDIA_BACKGROUND_ENGINE_VERSION) {
                    let v2 = caps.iter().any(|c| ["custom-fonts", "animations", "gradients", "groups"].iter().any(|k| c == k));
                    engine.insert("minimum_version".into(), json!(if v2 { 2 } else { 1 }));
                }
                t.metadata.insert("oni_engine".into(), Value::Object(engine));
            }
        })
    }

    pub fn missing_media(&self) -> String { self.theme.as_ref().map(|t| crate::media::missing_media(t, self.asset_root.as_deref())).unwrap_or_default() }

    /// Point a theme whose media file disappeared at a replacement file (copied into the theme).
    pub fn relink_media(&mut self, path: &Path) -> Result<String> { self.set_media_background(path) }

    // ------------------------------------------------------------------ autosave / crash recovery

    pub fn recovery_path(&self) -> Option<PathBuf> { self.theme.as_ref().map(|t| self.store.user_directory.join(".recovery").join(format!("{}.json", t.id))) }

    /// Write unsaved edits to a recovery file (never touches the theme itself). None when nothing to save.
    pub fn autosave(&self) -> Result<Option<PathBuf>> {
        let Some(theme) = &self.theme else { return Ok(None) };
        if !self.dirty() {
            return Ok(None);
        }
        let target = self.recovery_path().unwrap();
        std::fs::create_dir_all(target.parent().unwrap()).map_err(io)?;
        let payload = json!({"theme": theme.to_value(), "asset_root": self.asset_root.as_ref().map(|p| p.to_string_lossy().to_string()).unwrap_or_default(),
            "built_in": self.built_in, "saved_at": chrono::Local::now().format("%Y-%m-%dT%H:%M:%S").to_string()});
        let tmp = target.with_extension("tmp");
        std::fs::write(&tmp, crate::py::text_mode(&python_json_compact(&payload))).map_err(io)?;
        std::fs::rename(&tmp, &target).map_err(io)?;
        Ok(Some(target))
    }

    /// The recovery record for the open theme when it differs from the saved theme.
    pub fn recovery_available(&self) -> Option<Value> {
        let path = self.recovery_path()?;
        let record: Value = serde_json::from_str(&std::fs::read_to_string(&path).ok()?).ok()?;
        SensorTheme::from_value(record.get("theme")?).ok()?;
        if record["theme"] == self.saved_raw.clone().unwrap_or_else(|| json!({})) {
            return None;
        }
        Some(record)
    }

    pub fn restore_recovery(&mut self) -> Result<bool> {
        let Some(record) = self.recovery_available() else { return Ok(false) };
        let before = self.theme_ref()?.to_value();
        self.theme = Some(SensorTheme::from_value(&record["theme"])?);
        if let Some(root) = record.get("asset_root").and_then(Value::as_str).filter(|s| !s.is_empty()) {
            self.asset_root = Some(PathBuf::from(root));
        }
        Ok(self.record(&before))
    }

    pub fn discard_recovery(&self) {
        if let Some(p) = self.recovery_path() {
            if p.is_file() {
                let _ = std::fs::remove_file(p);
            }
        }
    }
}

/// Python `str.title()`.
pub fn py_title(s: &str) -> String {
    let mut out = String::new();
    let mut prev_cased = false;
    for c in s.chars() {
        if prev_cased { out.extend(c.to_lowercase()) } else { out.extend(c.to_uppercase()) }
        prev_cased = c.is_alphabetic();
    }
    out
}

/// More than one frame (`_is_animated`).
pub fn is_animated(path: &Path) -> bool {
    use image::AnimationDecoder;
    let Ok(file) = std::fs::File::open(path) else { return false };
    let Ok(decoder) = image::codecs::gif::GifDecoder::new(std::io::BufReader::new(file)) else { return false };
    decoder.into_frames().take(2).filter(|f| f.is_ok()).count() > 1
}

/// Same size and SHA-256 (`_same_file`).
pub fn same_file(a: &Path, b: &Path) -> bool {
    use sha2::{Digest, Sha256};
    match (std::fs::metadata(a), std::fs::metadata(b)) {
        (Ok(x), Ok(y)) if x.len() == y.len() => match (std::fs::read(a), std::fs::read(b)) {
            (Ok(p), Ok(q)) => Sha256::digest(&p) == Sha256::digest(&q),
            _ => false,
        },
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn doc() -> (tempfile::TempDir, SensorThemeDocument) {
        let dir = tempfile::tempdir().unwrap();
        let store = SensorThemeStore::new(Some(dir.path().join("user")), Some(dir.path().join("builtin")));
        (dir, SensorThemeDocument::new(store))
    }

    #[test]
    fn edit_undo_redo_save_recover() {
        let (_dir, mut d) = doc();
        d.new_theme("My Theme", "0416:5302", None, None).unwrap();
        let a = d.add_element("sensor_value", None).unwrap().unwrap();
        let b = d.add_element("text", Some((500.0, 300.0))).unwrap().unwrap();
        assert_eq!(a.id, "sensor-value");
        assert!(d.can_undo());
        d.align(&[&a.id, &b.id], "left", None).unwrap();
        assert_eq!(d.element(&b.id).unwrap().x, d.element(&a.id).unwrap().x);
        assert!(d.undo().unwrap());
        assert_eq!(d.element(&b.id).unwrap().x, 500.0);
        assert!(d.redo().unwrap());
        let g = d.group(&[&a.id, &b.id], None).unwrap();
        assert_eq!(g, "group");
        assert_eq!(d.group_members(&a.id).len(), 2);
        let ids = d.insert_component("cpu-temp", None).unwrap();
        assert_eq!(ids.len(), 3);
        assert!(d.align(&[&a.id], "center_in_target", None).unwrap() == false);
        assert!(d.align(&[&a.id, &b.id], "center_in_target", None).is_err());
        d.save().unwrap();
        assert!(!d.dirty());
        d.set_property(&a.id, "font_size", json!(50)).unwrap();
        assert!(d.dirty());
        let rec = d.autosave().unwrap().unwrap();
        assert!(rec.is_file());
        assert!(d.recovery_available().is_some());
        d.discard_changes().unwrap();
        assert!(!d.dirty());
        assert!(d.restore_recovery().unwrap());
        assert_eq!(d.element(&a.id).unwrap().font_size, 50.0);
        let preview = d.smart_align_preview(&[&a.id]);
        assert_eq!(preview[&a.id].2, "canvas_center");
        d.change_canvas("0416:5408", None, None, true).unwrap();
        assert_eq!(d.theme.as_ref().unwrap().canvas.width, 1920);
        assert_eq!(py_title("hello wORLD 2x"), "Hello World 2X");
    }
}
