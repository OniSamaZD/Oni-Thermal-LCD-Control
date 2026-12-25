//! Display Studio editor state (no UI): selection, direct manipulation on the canvas, snapping, layer and
//! inspector edits, file operations — all through `oni_themes::studio::SensorThemeDocument`, which owns
//! validation, undo/redo and saving, exactly like the Python `studio/page.py` + `canvas.py`.

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::time::Instant;

use image::RgbaImage;
use oni_themes::render::{History, HistorySample, RenderOptions, SensorThemeRenderer};
use oni_themes::sensor::{SensorSource, ValueMap, sample_sensor_values};
use oni_themes::store::SensorThemeStore;
use oni_themes::studio::SensorThemeDocument;
use oni_themes::studio::components::COMPONENTS;
use oni_themes::{FontLibrary, SensorTheme, ThemeElement};
use serde_json::Value;

use super::geom::{Guide, Handle, Rect, View, hit_handle, hit_rotate_handle, resize_display_studio, rotation_angle, snap_display_studio};

/// Where preview values come from (`Sample Data` / `Live Sensors` / `Missing Data`).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PreviewMode { Sample, Live, Missing }

impl PreviewMode {
    pub const ALL: [PreviewMode; 3] = [PreviewMode::Sample, PreviewMode::Live, PreviewMode::Missing];
    pub fn label(self) -> &'static str { match self { Self::Sample => "Sample Data", Self::Live => "Live Sensors", Self::Missing => "Missing Data" } }
}

#[derive(Debug, Clone)]
enum DragKind {
    Move { anchor: String, starts: Vec<(String, f64, f64, f64, f64)> },
    Resize { id: String, handle: Handle, orig: Rect },
    /// Rotation handle: the element turns around its centre.
    Rotate { id: String, center: (f64, f64) },
    Marquee { _additive: bool, base: Vec<String> },
}

#[derive(Debug, Clone)]
struct Drag { kind: DragKind, start: (f64, f64), current: (f64, f64), moved: bool }

pub struct DisplayStudioEditor {
    pub doc: SensorThemeDocument,
    pub selection: Vec<String>,
    pub grid: bool,
    pub snap: bool,
    pub show_guides: bool,
    pub grid_size: f64,
    pub guides: Vec<Guide>,
    drag: Option<Drag>,
    /// 1.0 = fit the canvas area
    pub zoom: f64,
    pub pan: (f64, f64),
    pub preview: PreviewMode,
    /// bumps on every visible change (render cache key)
    pub revision: u64,
    pub status: String,
    pub alignment_target: Option<String>,
    renderer: SensorThemeRenderer,
    sample_history: History,
    dirty_cache: Option<(u64, bool)>,
    last_autosave: Instant,
    pub render_ms: f64,
}

/// `SAMPLE_HISTORY` of the Python editor.
fn sample_history() -> History {
    let mut h = History::new();
    let v = |xs: &[f64]| xs.iter().map(|x| HistorySample::Value(*x)).collect::<Vec<_>>();
    h.insert("cpu.usage".into(), v(&[32.0, 45.0, 51.0, 68.0, 57.0]));
    h.insert("gpu.usage".into(), v(&[48.0, 64.0, 72.0, 81.0, 76.0]));
    h.insert("game.frametime".into(), v(&[8.2, 7.8, 9.4, 6.9, 7.1, 10.2, 7.4, 6.8, 7.1]));
    h
}

/// `FRIENDLY_SENSOR_NAMES`.
pub fn friendly_sensor(binding: &str) -> &'static str {
    match binding {
        "cpu.temperature" => "CPU Temperature", "cpu.usage" => "CPU Usage", "cpu.clock" => "CPU Clock", "cpu.package_power" => "CPU Package Power",
        "gpu.temperature" => "GPU Temperature", "gpu.hotspot" => "GPU Hotspot", "gpu.usage" => "GPU Usage", "gpu.clock" => "GPU Clock",
        "gpu.memory_clock" => "GPU Memory Clock", "gpu.memory_usage" => "GPU Memory Usage", "gpu.memory_used" => "GPU Memory Used",
        "gpu.memory_total" => "GPU Memory Total", "gpu.power" => "GPU Power", "gpu.fan_speed" => "GPU Fan Speed", "memory.usage" => "Memory Usage",
        "memory.total" => "Memory Total", "storage.temperature" => "Storage Temperature", "network.download" => "Network Download",
        "network.upload" => "Network Upload", "game.fps" => "Game FPS", "game.fps_1_low" => "Game 1% Low FPS", "game.frametime" => "Game Frametime",
        "cooling.fan_speed" => "Cooling Fan Speed", "cooling.pump_speed" => "Cooling Pump Speed", "cpu.model" => "CPU Model", "gpu.model" => "GPU Model",
        _ => "",
    }
}

/// Sensor browser categories (`sensor_category`).
pub const SENSOR_CATEGORIES: [&str; 8] = ["All", "CPU", "GPU", "Memory", "Storage", "Network", "Cooling", "Game/FPS"];

pub fn sensor_category(binding: &str) -> &'static str {
    match binding.split('.').next().unwrap_or("") {
        "cpu" => "CPU", "gpu" => "GPU", "memory" => "Memory", "storage" => "Storage", "network" => "Network", "cooling" => "Cooling", "game" => "Game/FPS", _ => "All",
    }
}

impl DisplayStudioEditor {
    /// Opens the first built-in (then user) theme, like the Python page; a new theme when none exists.
    pub fn new(store: SensorThemeStore, fonts: FontLibrary) -> Self {
        let mut doc = SensorThemeDocument::new(store);
        let mut available = doc.store.list_builtin();
        available.extend(doc.store.list_user());
        let opened = available.first().map(|t| doc.load(t).is_ok()).unwrap_or(false);
        if !opened {
            let _ = doc.new_theme("Untitled Theme", "0416:5408", None, None);
        }
        Self {
            doc, selection: Vec::new(), grid: true, snap: true, show_guides: true, grid_size: 20.0, guides: Vec::new(), drag: None,
            zoom: 1.0, pan: (0.0, 0.0), preview: PreviewMode::Sample, revision: 1, status: String::new(), alignment_target: None,
            renderer: SensorThemeRenderer::new(fonts), sample_history: sample_history(), dirty_cache: None, last_autosave: Instant::now(), render_ms: 0.0,
        }
    }

    pub fn theme(&self) -> Option<&SensorTheme> { self.doc.theme.as_ref() }
    pub fn design_size(&self) -> (f64, f64) { self.theme().map(|t| (t.canvas.width as f64, t.canvas.height as f64)).unwrap_or((1920.0, 462.0)) }
    pub fn element(&self, id: &str) -> Option<&ThemeElement> { self.doc.element(id) }
    pub fn primary(&self) -> Option<&ThemeElement> { self.selection.last().and_then(|id| self.element(id)) }
    pub fn rect_of(e: &ThemeElement) -> Rect { Rect::new(e.x, e.y, e.width, e.height) }

    /// Elements front-most first (the Layers list order).
    pub fn layers(&self) -> Vec<&ThemeElement> {
        let mut v = self.theme().map(|t| t.ordered_elements()).unwrap_or_default();
        v.reverse();
        v
    }

    pub fn touch(&mut self) {
        self.revision += 1;
        self.dirty_cache = None;
    }

    pub fn dirty(&mut self) -> bool {
        if let Some((rev, d)) = self.dirty_cache
            && rev == self.revision { return d; }
        let d = self.doc.dirty();
        self.dirty_cache = Some((self.revision, d));
        d
    }

    fn prune_selection(&mut self) {
        let ids: HashSet<String> = self.theme().map(|t| t.elements.iter().map(|e| e.id.clone()).collect()).unwrap_or_default();
        self.selection.retain(|id| ids.contains(id));
    }

    fn report<T>(&mut self, ok: &str, r: Result<T, oni_themes::ThemeValidationError>) -> Option<T> {
        match r {
            Ok(v) => { if !ok.is_empty() { self.status = ok.to_string(); } self.touch(); Some(v) }
            Err(e) => { self.status = e.0; self.touch(); None }
        }
    }

    // ---------------------------------------------------------------- selection & canvas

    /// Top-most visible element under a design point.
    pub fn hit(&self, p: (f64, f64)) -> Option<String> {
        self.layers().into_iter().find(|e| e.visible && Self::rect_of(e).contains(p)).map(|e| e.id.clone())
    }

    pub fn select_only(&mut self, id: &str) {
        let members = self.doc.group_members(id);
        self.selection = if members.len() > 1 { members } else { vec![id.to_string()] };
        if let Some(pos) = self.selection.iter().position(|x| x == id) { let v = self.selection.remove(pos); self.selection.push(v); }
        self.touch();
    }

    pub fn toggle_selected(&mut self, id: &str) {
        if let Some(i) = self.selection.iter().position(|x| x == id) { self.selection.remove(i); } else { self.selection.push(id.to_string()); }
        self.touch();
    }

    pub fn select_all(&mut self) {
        self.selection = self.layers().iter().rev().map(|e| e.id.clone()).collect();
        self.touch();
    }

    pub fn clear_selection(&mut self) { self.selection.clear(); self.touch(); }

    pub fn dragging(&self) -> bool { self.drag.is_some() }

    /// Marquee rectangle (design pixels) while rubber-band selecting.
    pub fn marquee(&self) -> Option<Rect> {
        let d = self.drag.as_ref()?;
        matches!(d.kind, DragKind::Marquee { .. }).then(|| {
            let (x0, y0) = (d.start.0.min(d.current.0), d.start.1.min(d.current.1));
            Rect::new(x0, y0, (d.start.0 - d.current.0).abs(), (d.start.1 - d.current.1).abs())
        })
    }

    /// Rectangle that shows the rotation handle (one unlocked, visible element selected).
    pub fn rotatable(&self) -> Option<Rect> {
        match self.selection.as_slice() { [only] => self.element(only).filter(|e| !e.locked && e.visible).map(Self::rect_of), _ => None }
    }

    pub fn rotating(&self) -> bool { self.drag.as_ref().is_some_and(|d| matches!(d.kind, DragKind::Rotate { .. })) }

    pub fn mouse_down(&mut self, p: (f64, f64), view: &View, additive: bool) {
        if let [only] = self.selection.as_slice()
            && let Some(e) = self.element(only).filter(|e| !e.locked && e.visible)
            && hit_rotate_handle(&Self::rect_of(e), view, p, 8.0) {
                let r = Self::rect_of(e);
                let id = e.id.clone();
                self.doc.begin_interaction();
                self.drag = Some(Drag { kind: DragKind::Rotate { id, center: (r.x + r.w / 2.0, r.y + r.h / 2.0) }, start: p, current: p, moved: false });
                return;
            }
        if let [only] = self.selection.as_slice()
            && let Some(e) = self.element(only).filter(|e| !e.locked && e.visible)
                && let Some(handle) = hit_handle(&Self::rect_of(e), view, p, 7.0) {
                    let (id, orig) = (e.id.clone(), Self::rect_of(e));
                    self.doc.begin_interaction();
                    self.drag = Some(Drag { kind: DragKind::Resize { id, handle, orig }, start: p, current: p, moved: false });
                    return;
                }
        match self.hit(p) {
            Some(id) => {
                if additive { self.toggle_selected(&id); } else if !self.selection.contains(&id) { self.select_only(&id); }
                if !self.selection.contains(&id) { return; }
                let starts: Vec<_> = self.selection.iter().filter_map(|s| self.element(s)).filter(|e| !e.locked).map(|e| (e.id.clone(), e.x, e.y, e.width, e.height)).collect();
                if starts.iter().any(|s| s.0 == id) {
                    self.doc.begin_interaction();
                    self.drag = Some(Drag { kind: DragKind::Move { anchor: id, starts }, start: p, current: p, moved: false });
                }
            }
            None => {
                let base = if additive { self.selection.clone() } else { Vec::new() };
                if !additive { self.selection.clear(); }
                self.drag = Some(Drag { kind: DragKind::Marquee { _additive: additive, base }, start: p, current: p, moved: false });
                self.touch();
            }
        }
    }

    pub fn mouse_move(&mut self, p: (f64, f64), _view: &View, bypass_snap: bool) {
        let Some(mut drag) = self.drag.take() else { return };
        drag.current = p;
        drag.moved |= (p.0 - drag.start.0).abs() + (p.1 - drag.start.1).abs() > 0.5;
        let delta = (p.0 - drag.start.0, p.1 - drag.start.1);
        let canvas = self.design_size();
        self.guides.clear();
        match &drag.kind {
            DragKind::Move { anchor, starts } => {
                let Some(a) = starts.iter().find(|s| &s.0 == anchor).cloned() else { self.drag = Some(drag); return };
                let moving: HashSet<&str> = starts.iter().map(|s| s.0.as_str()).collect();
                let mut target = (a.1 + delta.0, a.2 + delta.1);
                if self.snap && !bypass_snap {
                    let others: Vec<Rect> = self.theme().map(|t| t.elements.iter().filter(|e| e.visible && !moving.contains(e.id.as_str())).map(Self::rect_of).collect()).unwrap_or_default();
                    let (snapped, guides) = snap_display_studio(target, (a.3, a.4), canvas, &others, self.grid.then_some(self.grid_size));
                    target = snapped;
                    if self.show_guides { self.guides = guides; }
                }
                let (dx, dy) = (target.0 - a.1, target.1 - a.2);
                if let Some(theme) = self.doc.theme.as_mut() {
                    for (id, x, y, w, h) in starts {
                        if let Some(e) = theme.elements.iter_mut().find(|e| &e.id == id) {
                            e.x = ((x + dx).clamp(0.0, (canvas.0 - w).max(0.0)) * 1000.0).round() / 1000.0;
                            e.y = ((y + dy).clamp(0.0, (canvas.1 - h).max(0.0)) * 1000.0).round() / 1000.0;
                        }
                    }
                }
                self.doc.preview_changed();
            }
            DragKind::Resize { id, handle, orig } => {
                let grid = (self.snap && !bypass_snap).then_some(self.grid_size);
                let r = resize_display_studio(*orig, *handle, delta, grid, canvas);
                if let Some(e) = self.doc.theme.as_mut().and_then(|t| t.elements.iter_mut().find(|e| &e.id == id)) {
                    e.x = r.x; e.y = r.y; e.width = r.w; e.height = r.h;
                }
                self.doc.preview_changed();
            }
            DragKind::Rotate { id, center } => {
                // 15° steps with Snap on; Alt rotates freely
                let step = (self.snap && !bypass_snap).then_some(15.0);
                let angle = rotation_angle(*center, p, step);
                if let Some(e) = self.doc.theme.as_mut().and_then(|t| t.elements.iter_mut().find(|e| &e.id == id)) { e.rotation = angle; }
                self.status = format!("Rotation {angle:.1}°");
                self.doc.preview_changed();
            }
            DragKind::Marquee { base, .. } => {
                let (x0, y0) = (drag.start.0.min(p.0), drag.start.1.min(p.1));
                let band = Rect::new(x0, y0, (drag.start.0 - p.0).abs(), (drag.start.1 - p.1).abs());
                let mut sel = base.clone();
                for e in self.layers().iter().rev() {
                    if e.visible && band.intersects(&Self::rect_of(e)) && !sel.contains(&e.id) { sel.push(e.id.clone()); }
                }
                self.selection = sel;
            }
        }
        self.drag = Some(drag);
        self.touch();
    }

    pub fn mouse_up(&mut self) {
        let Some(drag) = self.drag.take() else { return };
        if !matches!(drag.kind, DragKind::Marquee { .. }) {
            self.doc.end_interaction();
        }
        self.guides.clear();
        self.touch();
    }

    /// Arrow keys: 1 px (10 px with Shift), snapped and kept inside the canvas, one undo step.
    pub fn nudge(&mut self, dx: f64, dy: f64, shift: bool) {
        if self.selection.is_empty() { return; }
        let step = if shift { 10.0 } else { 1.0 };
        let canvas = self.design_size();
        let ids: Vec<String> = self.selection.clone();
        self.doc.begin_interaction();
        let others: Vec<Rect> = self.theme().map(|t| t.elements.iter().filter(|e| e.visible && !ids.contains(&e.id)).map(Self::rect_of).collect()).unwrap_or_default();
        let (snap, grid) = (self.snap, self.grid.then_some(self.grid_size));
        if let Some(theme) = self.doc.theme.as_mut() {
            for e in theme.elements.iter_mut().filter(|e| ids.contains(&e.id) && !e.locked) {
                let mut p = (e.x + dx * step, e.y + dy * step);
                if snap { p = snap_display_studio(p, (e.width, e.height), canvas, &others, grid).0; }
                e.x = (p.0.clamp(0.0, (canvas.0 - e.width).max(0.0)) * 1000.0).round() / 1000.0;
                e.y = (p.1.clamp(0.0, (canvas.1 - e.height).max(0.0)) * 1000.0).round() / 1000.0;
            }
        }
        self.doc.end_interaction();
        self.touch();
    }

    // ---------------------------------------------------------------- edits

    fn ids(&self) -> Vec<String> { self.selection.clone() }

    pub fn add_widget(&mut self, kind: &str, at: Option<(f64, f64)>) {
        let r = self.doc.add_element(kind, at);
        if let Some(Some(e)) = self.report("", r) {
            self.status = format!("Added {}", oni_themes::studio::friendly_element_name(kind));
            self.selection = vec![e.id];
        }
    }

    pub fn add_component(&mut self, key: &str) { self.add_component_at(key, None) }

    /// Insert a component (dropped from the palette: its top-left at `at`, design pixels).
    pub fn add_component_at(&mut self, key: &str, at: Option<(f64, f64)>) {
        let r = self.doc.insert_component(key, at);
        if let Some(ids) = self.report("", r) {
            let name = COMPONENTS.iter().find(|c| c.key == key).map(|c| c.name).unwrap_or("component");
            self.status = format!("Added {name}");
            self.selection = ids;
        }
    }

    pub fn delete_selected(&mut self) {
        let ids = self.ids();
        if ids.is_empty() { return; }
        let refs: Vec<&str> = ids.iter().map(String::as_str).collect();
        let r = self.doc.delete(&refs);
        self.report("Deleted", r);
        self.prune_selection();
    }

    pub fn copy_selected(&mut self) {
        let ids = self.ids();
        let refs: Vec<&str> = ids.iter().map(String::as_str).collect();
        self.doc.copy(&refs);
        self.status = format!("Copied {}", ids.len());
    }

    pub fn paste(&mut self) {
        let r = self.doc.paste();
        if let Some(created) = self.report("Pasted", r) && !created.is_empty() { self.selection = created; }
    }

    pub fn duplicate_selected(&mut self) {
        let ids = self.ids();
        let refs: Vec<&str> = ids.iter().map(String::as_str).collect();
        let r = self.doc.duplicate_elements(&refs);
        if let Some(created) = self.report("Duplicated", r) && !created.is_empty() { self.selection = created; }
    }

    /// "front" / "forward" / "backward" / "back".
    pub fn reorder(&mut self, op: &str) {
        let ids = self.ids();
        let refs: Vec<&str> = ids.iter().map(String::as_str).collect();
        let r = self.doc.reorder(&refs, op);
        self.report("", r);
    }

    /// Move one layer up (towards the front) or down in the Layers list.
    pub fn move_layer(&mut self, id: &str, up: bool) {
        let mut order: Vec<String> = self.layers().iter().map(|e| e.id.clone()).collect();
        let Some(i) = order.iter().position(|x| x == id) else { return };
        let j = if up { i.saturating_sub(1) } else { (i + 1).min(order.len() - 1) };
        if i == j { return; }
        order.swap(i, j);
        let refs: Vec<&str> = order.iter().map(String::as_str).collect();
        let r = self.doc.set_layer_order(&refs);
        self.report("", r);
    }

    pub fn align(&mut self, op: &str) {
        let ids = self.ids();
        let refs: Vec<&str> = ids.iter().map(String::as_str).collect();
        let target = self.alignment_target.clone();
        let r = self.doc.align(&refs, op, target.as_deref());
        if let Some(changed) = self.report("", r) && !changed { self.status = "Nothing to align".into(); }
    }

    pub fn smart_align(&mut self, apply: bool) {
        let ids = self.ids();
        let refs: Vec<&str> = ids.iter().map(String::as_str).collect();
        let r = self.doc.smart_align(&refs, apply);
        if let Some(placements) = self.report("", r) {
            self.status = if placements.is_empty() { "No smart placement found".into() } else if apply { format!("Placed {} element(s)", placements.len()) } else { format!("{} element(s) have a smart placement", placements.len()) };
        }
    }

    pub fn group_selected(&mut self) {
        let ids = self.ids();
        if ids.len() < 2 { self.status = "Select two or more elements to group".into(); return; }
        let refs: Vec<&str> = ids.iter().map(String::as_str).collect();
        let r = self.doc.group(&refs, None);
        self.report("Grouped", r);
    }

    pub fn ungroup_selected(&mut self) {
        let ids = self.ids();
        let refs: Vec<&str> = ids.iter().map(String::as_str).collect();
        let r = self.doc.ungroup(&refs);
        self.report("Ungrouped", r);
    }

    /// Show / Hide and Lock / Unlock toggle the whole selection based on the primary element.
    pub fn toggle_flag(&mut self, flag: &str, ids: Option<Vec<String>>) {
        let ids = ids.unwrap_or_else(|| self.ids());
        let Some(first) = ids.first().and_then(|id| self.element(id)) else { return };
        let value = if flag == "visible" { !first.visible } else { !first.locked };
        let refs: Vec<&str> = ids.iter().map(String::as_str).collect();
        let r = self.doc.set_flag(&refs, flag, value);
        self.report("", r);
    }

    pub fn set_field(&mut self, field: &str, value: Value) {
        let Some(id) = self.selection.last().cloned() else { return };
        let r = self.doc.set_property(&id, field, value);
        self.report("", r);
    }

    pub fn set_theme_field(&mut self, field: &str, value: Value) {
        let f = field.to_string();
        let r = self.doc.mutate(move |t| match f.as_str() {
            "name" => if let Some(s) = value.as_str() { t.name = s.to_string() },
            "background_fit" => if let Some(s) = value.as_str() { t.background_fit = s.to_string() },
            "background_opacity" => if let Some(v) = value.as_f64() { t.background_opacity = v },
            "background_color" => if let Some(s) = value.as_str() { t.background_color = s.to_string() },
            "background_locked" => if let Some(v) = value.as_bool() { t.background_locked = v },
            "background_gradient" => t.background_gradient = value.as_array().map(|a| a.iter().filter_map(|v| v.as_str().map(String::from)).collect()).unwrap_or_default(),
            "background_media_loop" => if let Some(v) = value.as_bool() { t.background_media_loop = v },
            "description" => if let Some(s) = value.as_str() { t.description = s.to_string() },
            _ => {}
        });
        self.report("", r);
    }

    pub fn undo(&mut self) { let r = self.doc.undo(); self.report("", r); self.prune_selection(); }
    pub fn redo(&mut self) { let r = self.doc.redo(); self.report("", r); self.prune_selection(); }

    // ---------------------------------------------------------------- files

    pub fn new_theme(&mut self, preset: &str) {
        let r = self.doc.new_theme("Untitled Theme", preset, None, None);
        self.report("New theme", r);
        self.selection.clear();
    }

    pub fn open(&mut self, theme_id: &str) {
        match self.doc.store.get(theme_id) {
            Ok(stored) => { let r = self.doc.load(&stored); self.report("Opened", r); self.selection.clear(); }
            Err(e) => self.status = e.0,
        }
    }

    /// Built-in themes are saved as a copy (Python: "built-in themes require Save As").
    pub fn save(&mut self) {
        if self.doc.built_in {
            let name = self.theme().map(|t| format!("{} Copy", t.name)).unwrap_or_else(|| "Untitled Theme".into());
            let r = self.doc.save_as(&name);
            self.report("Saved as a copy", r);
        } else {
            let r = self.doc.save();
            self.report("Saved", r);
        }
    }

    pub fn save_as(&mut self, name: &str) { let r = self.doc.save_as(name); self.report("Saved", r); }
    pub fn rename(&mut self, name: &str) { let r = self.doc.rename(name); self.report("Renamed", r); }

    pub fn delete_theme(&mut self) {
        let r = self.doc.delete_theme();
        if self.report("Theme deleted", r).is_some() {
            let mut available = self.doc.store.list_user();
            available.splice(0..0, self.doc.store.list_builtin());
            if let Some(t) = available.first() { let _ = self.doc.load(t); } else { let _ = self.doc.new_theme("Untitled Theme", "0416:5408", None, None); }
            self.selection.clear();
            self.touch();
        }
    }

    pub fn import(&mut self, path: &Path) {
        let is_json = path.extension().is_some_and(|e| e.eq_ignore_ascii_case("json"));
        let r = if is_json { self.doc.import_json(path) } else { self.doc.import_package(path) };
        self.report(&format!("Imported {}", path.file_name().map(|n| n.to_string_lossy()).unwrap_or_default()), r);
        self.selection.clear();
    }

    pub fn export(&mut self, path: &Path) {
        let is_json = path.extension().is_some_and(|e| e.eq_ignore_ascii_case("json"));
        let r: Result<PathBuf, _> = if is_json { self.doc.export_json(path) } else { self.doc.export_package(path, Some(&mut self.renderer)) };
        self.report(&format!("Exported {}", path.file_name().map(|n| n.to_string_lossy()).unwrap_or_default()), r);
    }

    pub fn set_media_background(&mut self, path: &Path) { let r = self.doc.set_media_background(path); self.report("Media background set", r); }
    pub fn clear_media_background(&mut self) { let r = self.doc.clear_media_background(); self.report("Media background removed", r); }
    pub fn import_background(&mut self, path: &Path) { let r = self.doc.import_background(path); self.report("Background imported", r); }
    pub fn new_from_media(&mut self, path: &Path, preset: &str) {
        let r = self.doc.new_from_media(path, preset, None, Some(&oni_themes::studio::components::MEDIA_PROJECT_LAYOUT));
        self.report("New project from media", r);
        self.selection.clear();
    }
    pub fn change_canvas(&mut self, preset: &str) { let r = self.doc.change_canvas(preset, None, None, true); self.report("Canvas changed", r); }

    /// Writes the recovery file every 30 s while there are unsaved edits.
    pub fn autosave_tick(&mut self) -> bool {
        if self.last_autosave.elapsed().as_secs() < 30 { return false; }
        self.last_autosave = Instant::now();
        matches!(self.doc.autosave(), Ok(Some(_)))
    }

    pub fn seconds_since_autosave(&self) -> u64 { self.last_autosave.elapsed().as_secs() }

    // ---------------------------------------------------------------- rendering

    /// The canvas exactly as the LCD shows it (selection overlays are drawn by the UI on top).
    pub fn render(&mut self, live: Option<&ValueMap>) -> RgbaImage {
        let t0 = Instant::now();
        let Some(theme) = self.doc.theme.clone() else { return RgbaImage::new(1, 1) };
        let sample = sample_sensor_values();
        let empty = ValueMap::new();
        let values: &dyn SensorSource = match self.preview { PreviewMode::Sample => &sample, PreviewMode::Live => live.unwrap_or(&empty), PreviewMode::Missing => &empty };
        let empty_history = History::new();
        let history = if self.preview == PreviewMode::Sample { &self.sample_history } else { &empty_history };
        let opts = RenderOptions { asset_root: self.doc.asset_root.as_deref(), ..Default::default() };
        let img = self.renderer.render(&theme, values, history, &opts);
        self.render_ms = t0.elapsed().as_secs_f64() * 1000.0;
        img
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn editor() -> (DisplayStudioEditor, tempfile::TempDir) {
        let dir = tempfile::tempdir().unwrap();
        let store = SensorThemeStore::new(Some(dir.path().join("user")), Some(dir.path().join("builtin")));
        let mut ed = DisplayStudioEditor::new(store, FontLibrary::bundled_only());
        ed.new_theme("0416:5408");
        (ed, dir)
    }

    fn view() -> View { View { scale: 0.5, origin: (0.0, 0.0) } }

    #[test]
    fn add_select_move_with_snap_and_undo() {
        let (mut ed, _d) = editor();
        ed.add_widget("text", Some((100.0, 100.0)));
        let id = ed.selection[0].clone();
        assert_eq!((ed.element(&id).unwrap().x, ed.element(&id).unwrap().y), (100.0, 100.0));
        ed.grid = true; ed.grid_size = 20.0;
        ed.mouse_down((150.0, 120.0), &view(), false);
        ed.mouse_move((187.0, 133.0), &view(), false); // +37,+13 -> 137,113 -> grid 140,120
        ed.mouse_up();
        let e = ed.element(&id).unwrap();
        assert_eq!((e.x, e.y), (140.0, 120.0));
        assert!(ed.doc.can_undo());
        ed.undo();
        let e = ed.element(&id).unwrap();
        assert_eq!((e.x, e.y), (100.0, 100.0));
        ed.redo();
        assert_eq!(ed.element(&id).unwrap().x, 140.0);
    }

    #[test]
    fn alt_bypasses_snap_and_moves_stay_inside_canvas() {
        let (mut ed, _d) = editor();
        ed.add_widget("text", Some((100.0, 100.0)));
        let id = ed.selection[0].clone();
        ed.mouse_down((130.0, 115.0), &view(), false);
        ed.mouse_move((133.0, 122.0), &view(), true);
        ed.mouse_up();
        assert_eq!((ed.element(&id).unwrap().x, ed.element(&id).unwrap().y), (103.0, 107.0));
        ed.mouse_down((133.0, 122.0), &view(), false);
        ed.mouse_move((-5000.0, 9000.0), &view(), true);
        ed.mouse_up();
        let e = ed.element(&id).unwrap();
        assert_eq!((e.x, e.y), (0.0, 462.0 - e.height));
    }

    #[test]
    fn resize_from_corner_handle() {
        let (mut ed, _d) = editor();
        ed.add_widget("text", Some((100.0, 100.0)));
        let id = ed.selection[0].clone();
        let (w, h) = (ed.element(&id).unwrap().width, ed.element(&id).unwrap().height);
        ed.snap = false;
        // bottom-right corner of the element (design) = handle
        ed.mouse_down((100.0 + w, 100.0 + h), &view(), false);
        ed.mouse_move((100.0 + w + 40.0, 100.0 + h + 10.0), &view(), false);
        ed.mouse_up();
        let e = ed.element(&id).unwrap();
        assert_eq!((e.width, e.height), (w + 40.0, h + 10.0));
        assert_eq!((e.x, e.y), (100.0, 100.0));
    }

    #[test]
    fn nudge_marquee_delete_copy_paste_group() {
        let (mut ed, _d) = editor();
        ed.snap = false;
        ed.add_widget("text", Some((100.0, 100.0)));
        ed.add_widget("ring_gauge", Some((600.0, 100.0)));
        ed.clear_selection();
        ed.mouse_down((50.0, 50.0), &view(), false);
        ed.mouse_move((1000.0, 400.0), &view(), false);
        ed.mouse_up();
        assert_eq!(ed.selection.len(), 2);
        ed.nudge(1.0, 0.0, true);
        assert!(ed.layers().iter().all(|e| e.x == 110.0 || e.x == 610.0));
        ed.group_selected();
        let gid = ed.layers()[0].group_id.clone();
        assert!(!gid.is_empty() && ed.layers().iter().all(|e| e.group_id == gid));
        let first = ed.layers()[1].id.clone();
        ed.clear_selection();
        ed.mouse_down((115.0, 110.0), &view(), false);
        ed.mouse_up();
        assert_eq!(ed.selection.len(), 2, "clicking a grouped element selects its group");
        ed.copy_selected();
        ed.paste();
        assert_eq!(ed.layers().len(), 4);
        ed.selection = vec![first];
        ed.delete_selected();
        assert_eq!(ed.layers().len(), 3);
        assert!(ed.selection.is_empty());
    }

    #[test]
    fn inspector_layer_order_and_flags() {
        let (mut ed, _d) = editor();
        ed.add_widget("text", None);
        let a = ed.selection[0].clone();
        ed.add_widget("clock", None);
        let b = ed.selection[0].clone();
        assert_eq!(ed.layers()[0].id, b, "newest on top");
        ed.move_layer(&b, false);
        assert_eq!(ed.layers()[0].id, a);
        ed.selection = vec![a.clone()];
        ed.set_field("text", Value::from("Hello"));
        assert_eq!(ed.element(&a).unwrap().text, "Hello");
        ed.toggle_flag("locked", None);
        assert!(ed.element(&a).unwrap().locked);
        ed.toggle_flag("visible", None);
        assert!(!ed.element(&a).unwrap().visible);
        ed.set_theme_field("background_opacity", Value::from(0.5));
        assert_eq!(ed.theme().unwrap().background_opacity, 0.5);
        let img = ed.render(None);
        assert_eq!(img.dimensions(), (1920, 462));
    }
}
