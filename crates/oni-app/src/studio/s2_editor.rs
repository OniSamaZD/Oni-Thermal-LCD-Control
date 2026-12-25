//! Sensor Studio 2 editor state (no UI), a port of `studio2/editor.py`: the document is the plain JSON value
//! the renderer and store use; edits push a snapshot on the undo stack (100 steps), the canvas moves and
//! resizes layers with the Studio 2 snap rule, and the inspector writes fields that are re-normalised.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::time::Instant;

use image::RgbaImage;
use oni_themes::render::{History, HistorySample};
use oni_themes::sensor::{SensorSource, ValueMap, sample_sensor_values};
use oni_themes::studio2::render::{Studio2RenderOptions, Studio2Renderer};
use oni_themes::studio2::store::Studio2Store;
use oni_themes::studio2::{self, design_size, new_document, new_layer, normalize_layer};
use oni_themes::FontLibrary;
use serde_json::{Map, Value};

use super::ds_editor::PreviewMode;
use super::geom::{Guide, Handle, Rect, View, hit_handle, resize_studio2, snap_studio2};

/// The "Add widget" palette: (label, layer type, settings), grouped like `PALETTE_GROUPS`.
pub const PALETTE: [(&str, &str, &str); 16] = [
    ("Ring", "ring", "{}"),
    ("Needle gauge", "gauge", "{}"),
    ("Graph", "graph", r#"{"grid": true}"#),
    ("Bar", "bar", "{}"),
    ("Segment bar", "bar", r##"{"segments": 10, "radius": 2, "color": "#5ff2ff", "color2": "#5ff2ff"}"##),
    ("Vertical bar", "bar", r#"{"vertical": true, "w": 40, "h": 180}"#),
    ("Value", "sensor", "{}"),
    ("Two values", "duo", "{}"),
    ("Thin ring", "ring", r##"{"thickness": 6, "sweep": 360.0, "start": 0.0, "color": "#ffd36e", "color2": "#ff5fc0", "show_label": false}"##),
    ("Half gauge", "gauge", r#"{"start": 270.0, "sweep": 180.0, "ticks": 6, "w": 240, "h": 240}"#),
    ("Clock", "time", "{}"),
    ("Date", "date", "{}"),
    ("Text", "text", "{}"),
    ("Image", "image", "{}"),
    ("Panel", "shape", "{}"),
    ("Circle", "shape", r##"{"shape": "ellipse", "fill": "#ff5fc066", "w": 200, "h": 200}"##),
];

pub const PALETTE_GROUPS: [(&str, &[&str]); 5] = [
    ("Gauges", &["ring", "gauge"]),
    ("Values", &["sensor", "duo"]),
    ("Graphs & bars", &["graph", "bar"]),
    ("Clock & text", &["time", "date", "text"]),
    ("Images & shapes", &["image", "shape"]),
];

/// Inspector sections (`INSPECTOR_SECTIONS`): Content and Look start open.
pub const INSPECTOR_SECTIONS: [(&str, &[&str]); 6] = [
    ("Content", &["text", "binding", "label", "binding2", "label2", "format", "show_value", "show_label", "unit", "decimals", "asset", "fit", "mask", "shape", "seconds"]),
    ("Look", &["font", "size", "label_size", "bold", "italic", "color", "color2", "label_color", "text_color", "track", "face", "needle", "tick_color",
               "fill", "fill_color", "divider_color", "stroke", "stroke_width", "thickness", "line_width", "radius", "align"]),
    ("Scale", &["min", "max", "start", "sweep", "ticks", "segments", "vertical", "auto_scale", "grid"]),
    ("Alerts", &["warn", "warn_color", "critical", "critical_color"]),
    ("Position", &["name", "x", "y", "w", "h", "rotation", "opacity", "visible", "locked"]),
    ("Effects", &["animation", "anim_speed", "shadow", "shadow_color", "glow", "glow_color", "outline", "outline_color", "pixelate"]),
];

/// Field labels (`LABELS`).
pub fn label(key: &str) -> &'static str {
    match key {
        "name" => "Name", "x" => "X", "y" => "Y", "w" => "Width", "h" => "Height", "rotation" => "Rotation°", "opacity" => "Opacity", "visible" => "Visible",
        "locked" => "Locked", "shadow" => "Shadow", "shadow_color" => "Shadow colour", "glow" => "Glow", "glow_color" => "Glow colour",
        "animation" => "Animation", "anim_speed" => "Animation speed", "text" => "Text", "font" => "Font", "size" => "Size", "bold" => "Bold",
        "italic" => "Italic", "color" => "Colour", "align" => "Align", "outline" => "Outline", "outline_color" => "Outline colour",
        "format" => "Format", "binding" => "Sensor", "binding2" => "Sensor 2", "label" => "Label", "label2" => "Label 2", "show_label" => "Show label",
        "unit" => "Unit (blank = auto)", "decimals" => "Decimals", "label_size" => "Label size", "label_color" => "Label colour", "warn" => "Warning at",
        "warn_color" => "Warning colour", "critical" => "Critical at", "critical_color" => "Critical colour", "divider_color" => "Divider colour",
        "min" => "Minimum", "max" => "Maximum", "thickness" => "Thickness", "start" => "Start angle", "sweep" => "Sweep", "color2" => "Colour 2",
        "track" => "Track colour", "show_value" => "Show value", "text_color" => "Text colour", "vertical" => "Vertical", "radius" => "Corner radius",
        "segments" => "Segments", "seconds" => "History (s)", "fill" => "Fill", "fill_color" => "Fill colour", "line_width" => "Line width",
        "auto_scale" => "Auto scale", "grid" => "Grid", "ticks" => "Ticks", "face" => "Dial colour", "tick_color" => "Tick colour", "needle" => "Needle colour",
        "asset" => "File", "fit" => "Fit", "mask" => "Mask", "pixelate" => "Pixelate", "shape" => "Shape", "stroke" => "Stroke colour",
        "stroke_width" => "Stroke width", "kind" => "Background", "angle" => "Gradient angle", "loop" => "Loop video", "blur" => "Blur", "dim" => "Dim",
        _ => "",
    }
}

/// Choice fields (`CHOICES`).
pub fn choices(key: &str) -> Option<&'static [&'static str]> {
    Some(match key {
        "animation" => &studio2::ANIMATIONS,
        "align" => &studio2::ALIGN,
        "fit" => &studio2::FITS,
        "mask" => &studio2::MASKS,
        "shape" => &studio2::SHAPES,
        "kind" => &studio2::KINDS,
        _ => return None,
    })
}

#[derive(Debug, Clone)]
enum DragKind { Move, Resize(Handle) }

#[derive(Debug, Clone)]
struct Drag { kind: DragKind, start: (f64, f64), orig: Rect, pushed: bool }

pub struct Studio2Editor {
    pub store: Studio2Store,
    pub doc: Value,
    pub selected: String,
    pub dirty: bool,
    pub snap: bool,
    pub guides: Vec<Guide>,
    undo_stack: Vec<String>,
    redo_stack: Vec<String>,
    drag: Option<Drag>,
    pub zoom: f64,
    pub target: String,
    pub fps: i64,
    pub preview: PreviewMode,
    pub revision: u64,
    pub status: String,
    renderer: Studio2Renderer,
    history: History,
    pub render_ms: f64,
    pub open_sections: Vec<&'static str>,
}

fn snapshot(doc: &Value) -> String { serde_json::to_string(doc).unwrap_or_default() }

impl Studio2Editor {
    /// Opens the first saved theme, or creates and saves a new one (`_load_initial`).
    pub fn new(store: Studio2Store, fonts: FontLibrary) -> Self {
        let docs = store.list();
        let doc = match docs.first() {
            Some(d) => d.clone(),
            None => {
                let d = new_document("0416:5408", "New Studio 2 theme");
                store.save(&d, &BTreeMap::new(), &BTreeMap::new()).unwrap_or(d)
            }
        };
        let target = doc["display"].as_str().unwrap_or("0416:5408").to_string();
        let fps = doc["fps"].as_i64().unwrap_or(10);
        Self {
            store, doc, selected: String::new(), dirty: false, snap: true, guides: Vec::new(), undo_stack: Vec::new(), redo_stack: Vec::new(), drag: None,
            zoom: 1.0, target, fps, preview: PreviewMode::Sample, revision: 1, status: "Ready".into(), renderer: Studio2Renderer::new(fonts),
            history: History::new(), render_ms: 0.0, open_sections: vec!["Content", "Look"],
        }
    }

    pub fn design_size(&self) -> (f64, f64) { let (w, h) = design_size(&self.doc); (w as f64, h as f64) }
    pub fn name(&self) -> &str { self.doc["name"].as_str().unwrap_or("Untitled") }
    pub fn display(&self) -> &str { self.doc["display"].as_str().unwrap_or("0416:5408") }
    pub fn layers(&self) -> &[Value] { self.doc["layers"].as_array().map(Vec::as_slice).unwrap_or(&[]) }
    fn layers_mut(&mut self) -> &mut Vec<Value> {
        if !self.doc["layers"].is_array() { self.doc["layers"] = Value::Array(Vec::new()); }
        self.doc["layers"].as_array_mut().unwrap()
    }
    pub fn selected_layer(&self) -> Option<&Value> { self.layers().iter().find(|l| l["id"] == self.selected.as_str()) }
    fn selected_index(&self) -> Option<usize> { self.layers().iter().position(|l| l["id"] == self.selected.as_str()) }
    pub fn folder(&self) -> Option<PathBuf> { self.store.folder(self.doc["id"].as_str().unwrap_or("")).ok() }
    pub fn rect(layer: &Value) -> Rect {
        let n = |k: &str| layer[k].as_f64().unwrap_or(0.0);
        Rect::new(n("x"), n("y"), n("w"), n("h"))
    }

    pub fn touch(&mut self) { self.revision += 1; }
    fn changed(&mut self) { self.dirty = true; self.touch(); }

    pub fn push_undo(&mut self) {
        let snap = snapshot(&self.doc);
        if self.undo_stack.last() != Some(&snap) {
            self.undo_stack.push(snap);
            let excess = self.undo_stack.len().saturating_sub(100);
            self.undo_stack.drain(..excess);
        }
        self.redo_stack.clear();
    }

    fn restore(&mut self, snap: &str) {
        if let Ok(v) = serde_json::from_str(snap) { self.doc = v; }
        if self.selected_layer().is_none() { self.selected.clear(); }
        self.changed();
    }

    pub fn can_undo(&self) -> bool { !self.undo_stack.is_empty() }
    pub fn can_redo(&self) -> bool { !self.redo_stack.is_empty() }

    pub fn undo(&mut self) {
        if let Some(s) = self.undo_stack.pop() { self.redo_stack.push(snapshot(&self.doc)); self.restore(&s); }
    }

    pub fn redo(&mut self) {
        if let Some(s) = self.redo_stack.pop() { self.undo_stack.push(snapshot(&self.doc)); self.restore(&s); }
    }

    // ---------------------------------------------------------------- canvas

    pub fn hit(&self, p: (f64, f64)) -> Option<String> {
        self.layers().iter().rev().find(|l| l["visible"].as_bool().unwrap_or(true) && Self::rect(l).contains(p)).map(|l| l["id"].as_str().unwrap_or("").to_string())
    }

    pub fn select(&mut self, id: &str) { if self.selected != id { self.selected = id.to_string(); self.touch(); } }

    pub fn dragging(&self) -> bool { self.drag.is_some() }

    pub fn mouse_down(&mut self, p: (f64, f64), view: &View) {
        if let Some(layer) = self.selected_layer().filter(|l| !l["locked"].as_bool().unwrap_or(false)) {
            let r = Self::rect(layer);
            if let Some(h) = hit_handle(&r, view, p, 9.0) {
                self.drag = Some(Drag { kind: DragKind::Resize(h), start: p, orig: r, pushed: false });
                return;
            }
        }
        match self.hit(p) {
            Some(id) => {
                self.select(&id);
                let layer = self.selected_layer().unwrap();
                if !layer["locked"].as_bool().unwrap_or(false) {
                    self.drag = Some(Drag { kind: DragKind::Move, start: p, orig: Self::rect(layer), pushed: false });
                }
            }
            None => self.select(""),
        }
    }

    pub fn mouse_move(&mut self, p: (f64, f64), view: &View, shift: bool, alt: bool) {
        let Some(mut drag) = self.drag.take() else { return };
        let d = (p.0 - drag.start.0, p.1 - drag.start.1);
        if !drag.pushed && d.0.abs() + d.1.abs() > 0.0 {
            self.push_undo();
            drag.pushed = true;
        }
        let (dw, dh) = self.design_size();
        self.guides.clear();
        let o = drag.orig;
        let r = match &drag.kind {
            DragKind::Move => {
                let mut pos = (o.x + d.0, o.y + d.1);
                if self.snap && !alt {
                    let others: Vec<Rect> = self.layers().iter().filter(|l| l["id"] != self.selected.as_str() && l["visible"].as_bool().unwrap_or(true)).map(Self::rect).collect();
                    let (snapped, g) = snap_studio2(pos, (o.w, o.h), (dw, dh), &others, view.scale);
                    pos = snapped;
                    self.guides = g;
                }
                Rect::new(pos.0.round(), pos.1.round(), o.w, o.h)
            }
            DragKind::Resize(h) => resize_studio2(o, *h, d, shift),
        };
        if let Some(i) = self.selected_index() {
            let layer = &mut self.layers_mut()[i];
            layer["x"] = Value::from(r.x as i64);
            layer["y"] = Value::from(r.y as i64);
            layer["w"] = Value::from(r.w as i64);
            layer["h"] = Value::from(r.h as i64);
        }
        self.drag = Some(drag);
        self.changed();
    }

    pub fn mouse_up(&mut self) {
        if self.drag.take().is_some() { self.guides.clear(); self.touch(); }
    }

    /// Arrow keys: 1 px, 10 px with Shift (one undo step each).
    pub fn nudge(&mut self, dx: i64, dy: i64, shift: bool) {
        let Some(i) = self.selected_index() else { return };
        if self.layers()[i]["locked"].as_bool().unwrap_or(false) { return; }
        let step = if shift { 10 } else { 1 };
        self.push_undo();
        let layer = &mut self.layers_mut()[i];
        layer["x"] = Value::from(layer["x"].as_i64().unwrap_or(0) + dx * step);
        layer["y"] = Value::from(layer["y"].as_i64().unwrap_or(0) + dy * step);
        self.changed();
    }

    // ---------------------------------------------------------------- layers

    pub fn add_layer(&mut self, kind: &str, overrides: &str, asset: Option<String>) -> Option<String> {
        let mut o: Map<String, Value> = serde_json::from_str(overrides).unwrap_or_default();
        if let Some(a) = asset { o.insert("asset".into(), Value::String(a)); }
        let (w, h) = design_size(&self.doc);
        let layer = new_layer(kind, (w, h), &o)?;
        let id = layer["id"].as_str().unwrap_or("").to_string();
        self.push_undo();
        self.layers_mut().push(layer);
        self.selected = id.clone();
        self.status = format!("Added {}", PALETTE.iter().find(|p| p.1 == kind).map(|p| p.0).unwrap_or(kind));
        self.changed();
        Some(id)
    }

    pub fn delete_layer(&mut self) {
        let Some(i) = self.selected_index() else { return };
        self.push_undo();
        self.layers_mut().remove(i);
        self.selected.clear();
        self.changed();
    }

    pub fn duplicate_layer(&mut self) {
        let Some(i) = self.selected_index() else { return };
        self.push_undo();
        let mut copy = self.layers()[i].clone();
        let id = studio2::new_id();
        copy["id"] = Value::String(id.clone());
        copy["x"] = Value::from(copy["x"].as_i64().unwrap_or(0) + 20);
        copy["y"] = Value::from(copy["y"].as_i64().unwrap_or(0) + 20);
        copy["name"] = Value::String(format!("{} copy", copy["name"].as_str().unwrap_or("")));
        self.layers_mut().insert(i + 1, copy);
        self.selected = id;
        self.changed();
    }

    /// +1 = bring forward (later in the list), -1 = send backward.
    pub fn move_layer(&mut self, direction: i64) {
        let Some(i) = self.selected_index() else { return };
        let n = self.layers().len() as i64;
        let j = (i as i64 + direction).clamp(0, n - 1) as usize;
        if i != j {
            self.push_undo();
            let l = self.layers_mut().remove(i);
            self.layers_mut().insert(j, l);
            self.changed();
        }
    }

    pub fn set_layer_flag(&mut self, id: &str, key: &str, value: bool) {
        let Some(i) = self.layers().iter().position(|l| l["id"] == id) else { return };
        if self.layers()[i][key].as_bool() == Some(value) { return; }
        self.push_undo();
        self.layers_mut()[i][key] = Value::Bool(value);
        self.changed();
    }

    /// Inspector commit for the selected layer, or the background when nothing is selected.
    pub fn set_field(&mut self, key: &str, value: Value) {
        let edge = { let (w, h) = design_size(&self.doc); w.max(h) as i64 };
        match self.selected_index() {
            Some(i) => {
                if self.layers()[i][key] == value { return; }
                self.push_undo();
                let mut layer = self.layers()[i].clone();
                layer[key] = value;
                if let Some(n) = normalize_layer(&layer, edge) { layer = n; }
                self.layers_mut()[i] = layer;
            }
            None => {
                if self.doc["background"][key] == value { return; }
                self.push_undo();
                self.doc["background"][key] = value;
                if let Ok(n) = studio2::normalize_document(&self.doc) { let id = self.doc["id"].clone(); self.doc = n; self.doc["id"] = id; }
            }
        }
        self.changed();
    }

    pub fn rename(&mut self, name: &str) {
        let t: String = name.trim().chars().take(80).collect();
        if !t.is_empty() && t != self.name() {
            self.push_undo();
            self.doc["name"] = Value::String(t);
            self.changed();
        }
    }

    /// Switch the panel the theme is designed for; positions and sizes scale with it (`_change_display`).
    pub fn change_display(&mut self, display: &str) {
        if display == self.display() || studio2::canvas(display).is_none() { return; }
        self.push_undo();
        let old = self.design_size();
        self.doc["display"] = Value::String(display.to_string());
        let new = self.design_size();
        let (sx, sy) = (new.0 / old.0, new.1 / old.1);
        for l in self.layers_mut() {
            let g = |l: &Value, k: &str| l[k].as_f64().unwrap_or(0.0);
            let (x, y, w, h) = (g(l, "x"), g(l, "y"), g(l, "w"), g(l, "h"));
            l["x"] = Value::from((x * sx) as i64);
            l["y"] = Value::from((y * sy) as i64);
            l["w"] = Value::from(4.max((w * sx) as i64));
            l["h"] = Value::from(4.max((h * sy) as i64));
        }
        self.target = display.to_string();
        self.changed();
    }

    /// Orientation (0 / 90 / 180 / 270); switching landscape ↔ portrait swaps x and y.
    pub fn change_rotation(&mut self, rotation: i64) {
        let current = self.doc["rotation"].as_i64().unwrap_or(0);
        if rotation == current || !studio2::ROTATIONS.contains(&rotation) { return; }
        self.push_undo();
        let before = matches!(current, 90 | 270);
        self.doc["rotation"] = Value::from(rotation);
        if before != matches!(rotation, 90 | 270) {
            for l in self.layers_mut() { let (x, y) = (l["x"].clone(), l["y"].clone()); l["x"] = y; l["y"] = x; }
        }
        self.changed();
    }

    pub fn set_fps(&mut self, fps: i64) {
        if studio2::FPS_CHOICES.contains(&fps) { self.fps = fps; self.doc["fps"] = Value::from(fps); self.dirty = true; self.touch(); }
    }

    /// Copies a file into the theme's assets folder and returns its document reference (`_import_asset`).
    pub fn import_asset(&mut self, path: &Path) -> Option<String> {
        let folder = self.folder()?.join("assets");
        std::fs::create_dir_all(&folder).ok()?;
        let stem: String = path.file_stem()?.to_string_lossy().chars().map(|c| if c.is_ascii_alphanumeric() || c == '_' || c == '-' { c } else { '-' }).collect();
        let stem: String = stem.trim_matches('-').chars().take(50).collect();
        let stem = if stem.is_empty() { "asset".to_string() } else { stem };
        let ext = path.extension().map(|e| format!(".{}", e.to_string_lossy().to_lowercase())).unwrap_or_default();
        let size = std::fs::metadata(path).ok()?.len();
        let mut name = format!("{stem}{ext}");
        let mut n = 2;
        while folder.join(&name).exists() && std::fs::metadata(folder.join(&name)).map(|m| m.len()).unwrap_or(0) != size {
            name = format!("{stem}-{n}{ext}");
            n += 1;
        }
        if !folder.join(&name).exists() { std::fs::copy(path, folder.join(&name)).ok()?; }
        Some(format!("assets/{name}"))
    }

    // ---------------------------------------------------------------- files

    fn loaded(&mut self) {
        self.undo_stack.clear();
        self.redo_stack.clear();
        self.selected.clear();
        self.dirty = false;
        self.history.clear();
        self.target = self.display().to_string();
        self.fps = self.doc["fps"].as_i64().unwrap_or(10);
        self.touch();
    }

    pub fn library(&self) -> Vec<(String, String)> {
        self.store.list().iter().map(|d| {
            let disp = studio2::DISPLAY_NAMES.iter().find(|x| x.0 == d["display"]).map(|x| x.1.split(' ').next().unwrap_or("")).unwrap_or("");
            (d["id"].as_str().unwrap_or("").to_string(), format!("{}  ·  {disp}", d["name"].as_str().unwrap_or("")))
        }).collect()
    }

    pub fn load(&mut self, id: &str) -> bool {
        match self.store.load(id) {
            Ok(d) => { self.doc = d; self.loaded(); self.status = "Opened".into(); true }
            Err(e) => { self.status = format!("Could not open: {e}"); false }
        }
    }

    pub fn new_theme(&mut self) {
        let d = new_document(self.display(), "New Studio 2 theme");
        self.doc = self.store.save(&d, &BTreeMap::new(), &BTreeMap::new()).unwrap_or(d);
        self.loaded();
        self.status = "New theme created".into();
    }

    pub fn save(&mut self) -> bool {
        match self.store.save(&self.doc, &BTreeMap::new(), &BTreeMap::new()) {
            Ok(d) => { self.doc = d; self.dirty = false; self.status = "Saved".into(); self.touch(); true }
            Err(e) => { self.status = format!("Save failed: {e}"); false }
        }
    }

    /// editor.py create_demo(): the original "Oni-chan Night City" theme for the current display,
    /// saved to the library with its artwork and opened. Unsaved changes are saved first.
    pub fn create_demo(&mut self) {
        if self.dirty && !self.save() { return; }
        let display = self.display().to_string();
        let doc = oni_themes::studio2::demo::demo_document(&display);
        let mut assets = BTreeMap::new();
        assets.insert(oni_themes::studio2::demo::DEMO_ASSET.to_string(), oni_themes::studio2::demo::demo_art_png(&display));
        match self.store.save(&doc, &assets, &BTreeMap::new()) {
            Ok(d) => { let id = d["id"].as_str().unwrap_or("").to_string(); self.load(&id); self.status = "Demo theme created".into(); }
            Err(e) => self.status = format!("Demo theme: {e}"),
        }
        self.touch();
    }

    pub fn duplicate(&mut self) {
        if !self.save() { return; }
        let id = self.doc["id"].as_str().unwrap_or("").to_string();
        match self.store.duplicate(&id, &studio2::new_id(), &format!("{} copy", self.name())) {
            Ok(copy) => { let cid = copy["id"].as_str().unwrap_or("").to_string(); self.load(&cid); self.status = "Duplicated".into(); }
            Err(e) => self.status = e.0,
        }
    }

    pub fn delete_theme(&mut self) {
        let id = self.doc["id"].as_str().unwrap_or("").to_string();
        let _ = self.store.delete(&id);
        let docs = self.store.list();
        match docs.first() {
            Some(d) => { self.doc = d.clone(); self.loaded(); }
            None => self.new_theme(),
        }
        self.status = "Deleted".into();
    }

    pub fn import(&mut self, path: &Path) -> bool {
        match studio2::package::import_package(path, &self.store) {
            Ok(doc) => { let id = doc["id"].as_str().unwrap_or("").to_string(); self.load(&id); self.status = format!("Imported {}", path.file_name().map(|n| n.to_string_lossy()).unwrap_or_default()); true }
            Err(e) => { self.status = format!("Import failed: {e}"); false }
        }
    }

    pub fn export(&mut self, path: &Path) -> Option<PathBuf> {
        self.save();
        match studio2::package::export_package(&self.doc, self.folder().as_deref(), path) {
            Ok(out) => { self.status = format!("Exported {}", out.file_name().map(|n| n.to_string_lossy()).unwrap_or_default()); Some(out) }
            Err(e) => { self.status = format!("Export failed: {e}"); None }
        }
    }

    // ---------------------------------------------------------------- rendering

    /// The design-orientation frame the canvas shows (portrait documents are rotated back for editing).
    pub fn render(&mut self, live: Option<&ValueMap>) -> RgbaImage {
        let t0 = Instant::now();
        let sample = sample_sensor_values();
        let empty = ValueMap::new();
        let values: &dyn SensorSource = match self.preview { PreviewMode::Sample => &sample, PreviewMode::Live => live.unwrap_or(&empty), PreviewMode::Missing => &empty };
        // the editor keeps its own graph history, sampled at most every 0.45 s
        let theme = studio2::Studio2Theme::new(&self.doc).ok();
        let stamp = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0);
        if let Some(theme) = &theme {
            for (binding, seconds) in theme.history_durations() {
                let samples = self.history.entry(binding.clone()).or_default();
                if samples.is_empty() && self.preview == PreviewMode::Sample {
                    for i in 0..61 { samples.push(HistorySample::Timed(stamp - 60.0 + i as f64, 50.0 + 30.0 * (i as f64 / 5.0).sin() + (i % 7) as f64 * 2.0)); }
                }
                let value = values.resolve(&binding).value.and_then(|v| v.as_f64());
                if let Some(v) = value {
                    let last = samples.last().map(|s| match s { HistorySample::Timed(t, _) => *t, HistorySample::Value(_) => 0.0 }).unwrap_or(0.0);
                    if stamp - last >= 0.45 { samples.push(HistorySample::Timed(stamp, v)); }
                }
                samples.retain(|s| matches!(s, HistorySample::Timed(t, _) if *t >= stamp - seconds));
            }
        }
        let folder = self.folder();
        let transparent = self.doc["background"]["kind"] == "video";
        let opts = Studio2RenderOptions { asset_root: folder.as_deref(), transparent_background: transparent, ..Default::default() };
        let mut img = self.renderer.render(&self.doc, values, &self.history, &opts);
        img = match self.doc["rotation"].as_i64().unwrap_or(0) {
            90 => image::imageops::rotate270(&img),
            180 => image::imageops::rotate180(&img),
            270 => image::imageops::rotate90(&img),
            _ => img,
        };
        self.render_ms = t0.elapsed().as_secs_f64() * 1000.0;
        img
    }

    /// Miniature of a palette entry drawn by the real renderer with sample values (`palette_preview`).
    pub fn palette_preview(&mut self, kind: &str, overrides: &str) -> RgbaImage {
        let mut o: Map<String, Value> = serde_json::from_str(overrides).unwrap_or_default();
        o.insert("x".into(), Value::from(0));
        o.insert("y".into(), Value::from(0));
        o.insert("animation".into(), Value::from("none"));
        if kind == "image" { o.insert("w".into(), Value::from(200)); o.insert("h".into(), Value::from(120)); }
        let Some(layer) = new_layer(kind, (1920, 462), &o) else { return RgbaImage::new(1, 1) };
        let (w, h) = (layer["w"].as_u64().unwrap_or(100) as u32, layer["h"].as_u64().unwrap_or(100) as u32);
        let mut doc = new_document("0416:5408", "preview");
        doc["background"]["color"] = Value::from("#00000000");
        doc["layers"] = Value::Array(vec![layer]);
        let mut values = ValueMap::new();
        for (k, v) in [("cpu.usage", 63.0), ("gpu.usage", 41.0), ("cpu.temperature", 58.0), ("gpu.temperature", 66.0), ("memory.usage", 49.0)] { values.set(k, v); }
        let mut history = History::new();
        history.insert("cpu.usage".into(), (0..61).map(|i| HistorySample::Timed(i as f64, 50.0 + 30.0 * (i as f64 / 5.0).sin() + (i % 7) as f64 * 2.0)).collect());
        let now = chrono_now();
        let opts = Studio2RenderOptions { transparent_background: true, now: Some(now), clock: Some(60.0), ..Default::default() };
        let frame = self.renderer.render(&doc, &values, &history, &opts);
        image::imageops::crop_imm(&frame, 0, 0, w.min(frame.width()), h.min(frame.height())).to_image()
    }
}

fn chrono_now() -> chrono::DateTime<chrono::Local> {
    use chrono::TimeZone;
    chrono::Local.with_ymd_and_hms(2026, 1, 1, 12, 34, 0).single().unwrap_or_else(chrono::Local::now)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn editor() -> (Studio2Editor, tempfile::TempDir) {
        let dir = tempfile::tempdir().unwrap();
        let store = Studio2Store::new(Some(dir.path().to_path_buf())).unwrap();
        (Studio2Editor::new(store, FontLibrary::bundled_only()), dir)
    }

    fn view() -> View { View { scale: 1.0, origin: (0.0, 0.0) } }

    #[test]
    fn starts_with_a_saved_document() {
        let (ed, _d) = editor();
        assert_eq!(ed.design_size(), (1920.0, 462.0));
        assert_eq!(ed.library().len(), 1);
    }

    #[test]
    fn add_move_snap_resize_undo() {
        let (mut ed, _d) = editor();
        let id = ed.add_layer("ring", "{}", None).unwrap();
        let r = Studio2Editor::rect(ed.selected_layer().unwrap());
        assert_eq!((r.x, r.y, r.w, r.h), (870.0, 141.0, 180.0, 180.0), "new layers are centred");
        ed.mouse_down((900.0, 200.0), &view());
        ed.mouse_move((900.0 - 866.0, 200.0), &view(), false, false); // x 4 -> snaps to 0
        ed.mouse_up();
        assert_eq!(ed.selected_layer().unwrap()["x"], 0);
        assert!(ed.guides.is_empty(), "guides clear on release");
        // resize from the bottom-right handle with Shift (keep ratio)
        ed.mouse_down((180.0, 141.0 + 180.0), &view());
        ed.mouse_move((240.0, 141.0 + 190.0), &view(), true, false);
        ed.mouse_up();
        let r = Studio2Editor::rect(ed.selected_layer().unwrap());
        assert_eq!((r.w, r.h), (240.0, 240.0));
        ed.undo();
        assert_eq!(Studio2Editor::rect(ed.selected_layer().unwrap()).w, 180.0);
        ed.undo();
        assert_eq!(ed.selected_layer().unwrap()["x"], 870);
        ed.undo();
        assert!(ed.layers().is_empty());
        assert!(ed.selected.is_empty());
        ed.redo();
        assert_eq!(ed.layers()[0]["id"], id.as_str());
    }

    #[test]
    fn layer_ops_and_fields() {
        let (mut ed, _d) = editor();
        let a = ed.add_layer("text", "{}", None).unwrap();
        ed.add_layer("bar", r#"{"vertical": true, "w": 40, "h": 180}"#, None).unwrap();
        ed.duplicate_layer();
        assert_eq!(ed.layers().len(), 3);
        assert!(ed.layers()[2]["name"].as_str().unwrap().ends_with(" copy"));
        ed.select(&a);
        ed.move_layer(1);
        assert_eq!(ed.layers()[1]["id"], a.as_str());
        ed.set_field("size", Value::from(5000));
        assert_eq!(ed.selected_layer().unwrap()["size"], 600, "fields are re-normalised (size ≤ 600)");
        ed.set_field("color", Value::from("not a colour"));
        assert_eq!(ed.selected_layer().unwrap()["color"], "#ffffff");
        ed.nudge(-1, 0, true);
        assert_eq!(ed.selected_layer().unwrap()["x"].as_i64().unwrap() % 10, (780 - 10) % 10);
        ed.set_layer_flag(&a, "visible", false);
        assert!(ed.hit((800.0, 200.0)).as_deref() != Some(a.as_str()));
        ed.select("");
        ed.set_field("kind", Value::from("gradient"));
        assert_eq!(ed.doc["background"]["kind"], "gradient");
        ed.delete_layer();
        ed.change_display("0416:5302");
        assert_eq!(ed.design_size(), (1280.0, 480.0));
        assert!(ed.save());
        assert!(!ed.dirty);
        let img = ed.render(None);
        assert_eq!(img.dimensions(), (1280, 480));
        let tile = ed.palette_preview("gauge", "{}");
        assert_eq!(tile.dimensions(), (200, 200));
    }

    #[test]
    fn rotation_swaps_axes_and_keeps_design_orientation() {
        let (mut ed, _d) = editor();
        ed.add_layer("text", r#"{"x": 10, "y": 300}"#, None);
        ed.change_rotation(90);
        assert_eq!(ed.design_size(), (462.0, 1920.0));
        let l = ed.selected_layer().unwrap();
        assert_eq!((l["x"].as_i64(), l["y"].as_i64()), (Some(300), Some(10)));
        let img = ed.render(None);
        assert_eq!(img.dimensions(), (462, 1920));
    }
}
