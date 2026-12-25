//! Display Studio and Sensor Studio 2: interactive editors on the oni-themes document models.
//!
//! The editor logic (`ds_editor`, `s2_editor`, `geom`) has no UI dependency and is unit-tested; the pages
//! (`display_studio`, `sensor_studio2`) and the shared canvas / inspector controls (`canvas`, `controls`)
//! draw it with GPUI. Talking to the LCD engine goes through [`StudioHost`], which the app wires to the
//! engine; [`MockStudioHost`] is used for previews and screenshots.

pub mod canvas;
pub mod controls;
pub mod display_studio;
pub mod ds_editor;
pub mod geom;
pub mod s2_editor;
pub mod sensor_studio2;

use std::cell::Cell;
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::sync::Arc;

use gpui::{Bounds, FocusHandle, Pixels, RenderImage};
use oni_themes::sensor::ValueMap;
use oni_themes::{FontLibrary, SensorTheme};
use serde_json::Value;

pub use ds_editor::{DisplayStudioEditor, PreviewMode};
pub use s2_editor::Studio2Editor;

/// What the studios need from the rest of the app.
pub trait StudioHost {
    /// Live sensor values by logical binding ("cpu.usage", "gpu.temperature", provider ids…).
    fn live_values(&self) -> ValueMap;
    /// Provider sensors chosen in the HWiNFO window: (qualified id, readable name).
    fn provider_sensors(&self) -> Vec<(String, String)> { Vec::new() }
    /// Show a Display Studio theme on displays ("0416:5408", "0416:5302") at `fps`. Returns a status line.
    fn apply_sensor_theme(&mut self, theme: &SensorTheme, asset_root: Option<&Path>, displays: &[String], fps: u32) -> Result<String, String>;
    /// Show a Studio 2 document (saved in `folder`) on displays at `fps`. Returns a status line.
    fn apply_studio2(&mut self, doc: &Value, folder: Option<&Path>, displays: &[String], fps: u32) -> Result<String, String>;
    /// Which theme each display currently shows (for the "active" status).
    fn active_theme(&self, _display: &str) -> Option<String> { None }
}

/// Preview host: sample values, LCD output only logged.
#[derive(Default)]
pub struct MockStudioHost {
    pub applied: Vec<String>,
}

impl StudioHost for MockStudioHost {
    fn live_values(&self) -> ValueMap { oni_themes::sample_sensor_values() }
    fn apply_sensor_theme(&mut self, theme: &SensorTheme, _root: Option<&Path>, displays: &[String], fps: u32) -> Result<String, String> {
        self.applied.push(format!("{} -> {} @ {fps}", theme.id, displays.join("+")));
        Ok(format!("{} is now on {} display(s)", theme.name, displays.len()))
    }
    fn apply_studio2(&mut self, doc: &Value, _folder: Option<&Path>, displays: &[String], fps: u32) -> Result<String, String> {
        self.applied.push(format!("{} -> {} @ {fps}", doc["id"], displays.join("+")));
        Ok(format!("Sent to {} display(s)", displays.len()))
    }
}

/// Inline text editing in the inspector / layer list (GPUI has no text field; keys go to this buffer).
#[derive(Clone, Debug, PartialEq)]
pub struct InlineEdit {
    pub target: EditTarget,
    pub kind: EditKind,
    pub buffer: String,
}

/// How an inline edit's text becomes a value.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum EditKind {
    Text(usize),
    Int(f64, f64),
    Float(f64, f64),
    /// empty = no value (thresholds)
    OptFloat,
    Color,
    /// comma-separated colours (gradients)
    ColorList,
    /// search boxes: applied on every key
    Search,
}

impl EditKind {
    /// Parse the buffer; None = invalid (the edit is dropped, like an invalid spin-box entry).
    pub fn parse(self, text: &str) -> Option<Value> {
        let t = text.trim();
        match self {
            EditKind::Search => Some(Value::String(text.to_string())),
            EditKind::Text(limit) => Some(Value::String(text.chars().take(limit).collect())),
            EditKind::Int(lo, hi) => t.parse::<f64>().ok().filter(|v| v.is_finite()).map(|v| Value::from(v.round().clamp(lo, hi) as i64)),
            EditKind::Float(lo, hi) => t.parse::<f64>().ok().filter(|v| v.is_finite()).map(|v| serde_json::json!((v.clamp(lo, hi) * 1000.0).round() / 1000.0)),
            EditKind::OptFloat => if t.is_empty() { Some(Value::Null) } else { t.parse::<f64>().ok().filter(|v| v.is_finite()).map(|v| serde_json::json!(v)) },
            EditKind::Color => normalize_color(t).map(Value::String),
            EditKind::ColorList => {
                let parts: Vec<String> = t.split(',').map(str::trim).filter(|s| !s.is_empty()).filter_map(normalize_color).collect();
                Some(Value::Array(parts.into_iter().map(Value::String).collect()))
            }
        }
    }
}

/// "#RGB", "#RRGGBB", "#RRGGBBAA" (with or without '#'), upper/lower case kept as typed.
pub fn normalize_color(t: &str) -> Option<String> {
    let h = t.trim().trim_start_matches('#');
    if !matches!(h.len(), 3 | 6 | 8) || !h.chars().all(|c| c.is_ascii_hexdigit()) { return None; }
    let full = if h.len() == 3 { h.chars().flat_map(|c| [c, c]).collect() } else { h.to_string() };
    Some(format!("#{full}"))
}

/// Parse "#RRGGBB[AA]" into gpui colour components (0..1).
pub fn parse_hex(t: &str) -> Option<(f32, f32, f32, f32)> {
    let h = normalize_color(t)?;
    let v = |i: usize| u8::from_str_radix(&h[1 + i * 2..3 + i * 2], 16).ok().map(|b| b as f32 / 255.0);
    Some((v(0)?, v(1)?, v(2)?, if h.len() == 9 { v(3)? } else { 1.0 }))
}

#[derive(Clone, Debug, PartialEq)]
pub enum EditTarget {
    /// Display Studio element / theme field
    DsField(String),
    DsTheme(String),
    DsRename,
    DsSaveAs,
    DsGridSize,
    /// Studio 2 layer / background field
    S2Field(String),
    S2Rename,
    /// search boxes
    DsWidgetSearch,
    DsSensorSearch,
    DsLayerName(String),
}

/// Everything both studio pages keep between frames.
pub struct StudioState {
    pub host: Box<dyn StudioHost>,
    pub ds: Option<DisplayStudioEditor>,
    pub s2: Option<Studio2Editor>,
    pub focus: Option<FocusHandle>,
    pub edit: Option<InlineEdit>,
    pub ds_canvas: Rc<Cell<Option<Bounds<Pixels>>>>,
    pub s2_canvas: Rc<Cell<Option<Bounds<Pixels>>>>,
    /// (revision, preview mode tick, image) of the last rendered frame per editor
    pub ds_frame: Option<(u64, u64, Arc<RenderImage>)>,
    pub s2_frame: Option<(u64, u64, Arc<RenderImage>)>,
    /// images to drop from the GPU atlas on the next frame
    pub stale_images: Vec<Arc<RenderImage>>,
    pub ds_left_tab: usize,
    pub ds_open_sections: Vec<&'static str>,
    pub ds_target: usize,
    pub ds_fps: u32,
    pub ds_component: usize,
    pub ds_palette_pick: Option<String>,
    pub ds_widget_query: String,
    pub ds_sensor_query: String,
    pub ds_sensor_category: usize,
    pub ds_menu: Option<&'static str>,
    /// Display Studio canvas right-click menu (window position).
    pub ds_context: Option<gpui::Point<Pixels>>,
    pub color_popup: Option<String>,
    pub s2_menu: bool,
    pub s2_palette: Vec<Arc<RenderImage>>,
    pub user_dirs: Option<(PathBuf, PathBuf, PathBuf)>,
    /// live-value tick for preview refresh
    pub live_tick: u64,
    /// the 1 s refresh/autosave task (off for screenshots)
    pub timers: bool,
    pub ticker_started: bool,
}

impl Default for StudioState {
    fn default() -> Self {
        Self {
            host: Box::new(MockStudioHost::default()), ds: None, s2: None, focus: None, edit: None,
            ds_canvas: Rc::new(Cell::new(None)), s2_canvas: Rc::new(Cell::new(None)), ds_frame: None, s2_frame: None, stale_images: Vec::new(),
            ds_left_tab: 1, ds_open_sections: vec!["Geometry", "Typography", "Sensor"], ds_target: 0, ds_fps: 2, ds_component: 0, ds_palette_pick: None,
            ds_widget_query: String::new(), ds_sensor_query: String::new(), ds_sensor_category: 0, ds_menu: None, ds_context: None, color_popup: None, s2_menu: false,
            s2_palette: Vec::new(), user_dirs: None, live_tick: 0, timers: true, ticker_started: false,
        }
    }
}

impl StudioState {
    /// Use explicit folders (user themes, built-in themes, Studio 2 root) instead of %LOCALAPPDATA% — for screenshots and tests.
    pub fn with_dirs(user: PathBuf, builtin: PathBuf, studio2: PathBuf) -> Self { Self { user_dirs: Some((user, builtin, studio2)), ..Default::default() } }

    pub fn fonts() -> FontLibrary { FontLibrary::new() }

    pub fn ds(&mut self) -> &mut DisplayStudioEditor {
        if self.ds.is_none() {
            let store = match &self.user_dirs {
                Some((u, b, _)) => oni_themes::store::SensorThemeStore::new(Some(u.clone()), Some(b.clone())),
                None => oni_themes::store::SensorThemeStore::new(None, None),
            };
            self.ds = Some(DisplayStudioEditor::new(store, Self::fonts()));
        }
        self.ds.as_mut().unwrap()
    }

    pub fn s2(&mut self) -> &mut Studio2Editor {
        if self.s2.is_none() {
            let root = self.user_dirs.as_ref().map(|d| d.2.clone());
            let store = oni_themes::studio2::store::Studio2Store::new(root.clone())
                .or_else(|_| oni_themes::studio2::store::Studio2Store::new(Some(std::env::temp_dir().join("oni-studio2"))))
                .expect("studio 2 folder");
            self.s2 = Some(Studio2Editor::new(store, Self::fonts()));
        }
        self.s2.as_mut().unwrap()
    }
}

// ------------------------------------------------------------------ editing glue (inline edits, keys, frames)

use gpui::{Context, KeyDownEvent, Window};

use crate::app::{OniApp, Page};

/// Start typing into a field (the studio focus handle receives the keys).
pub fn begin_edit(app: &mut OniApp, target: EditTarget, kind: EditKind, initial: String, window: &mut Window, cx: &mut Context<OniApp>) {
    if app.studio.edit.as_ref().is_some_and(|e| e.target == target) { return; }
    finish_edit(app, cx);
    app.studio.edit = Some(InlineEdit { target, kind, buffer: initial });
    if let Some(f) = &app.studio.focus { window.focus(f, cx); }
    cx.notify();
}

/// Apply the edit in progress (Enter, Tab, or clicking somewhere else).
pub fn finish_edit(app: &mut OniApp, cx: &mut Context<OniApp>) {
    if let Some(edit) = app.studio.edit.take() {
        if let Some(v) = edit.kind.parse(&edit.buffer) { commit_value(app, &edit.target, v, cx); }
        cx.notify();
    }
}

pub fn cancel_edit(app: &mut OniApp, cx: &mut Context<OniApp>) {
    if let Some(edit) = app.studio.edit.take() {
        if edit.kind == EditKind::Search { commit_value(app, &edit.target, Value::String(String::new()), cx); }
        cx.notify();
    }
}

/// Route a value to the editor it belongs to.
pub fn commit_value(app: &mut OniApp, target: &EditTarget, v: Value, _cx: &mut Context<OniApp>) {
    let st = &mut app.studio;
    let text = || v.as_str().unwrap_or("").to_string();
    match target {
        EditTarget::DsField(f) => st.ds().set_field(f, v.clone()),
        EditTarget::DsTheme(f) => st.ds().set_theme_field(f, v.clone()),
        EditTarget::DsRename => { let t = text(); if !t.trim().is_empty() { st.ds().rename(t.trim()); } }
        EditTarget::DsSaveAs => { let t = text(); if !t.trim().is_empty() { st.ds().save_as(t.trim()); } }
        EditTarget::DsGridSize => { if let Some(g) = v.as_f64() { let ds = st.ds(); ds.grid_size = g.clamp(2.0, 200.0); ds.touch(); } }
        EditTarget::DsLayerName(id) => {
            let t = text();
            if !t.trim().is_empty() {
                let ds = st.ds();
                let r = ds.doc.set_property(id, "name", Value::String(t.trim().to_string()));
                if let Err(e) = r { ds.status = e.0; }
                ds.touch();
            }
        }
        EditTarget::S2Field(k) => st.s2().set_field(k, v.clone()),
        EditTarget::S2Rename => st.s2().rename(&text()),
        EditTarget::DsWidgetSearch => st.ds_widget_query = text(),
        EditTarget::DsSensorSearch => st.ds_sensor_query = text(),
    }
}

/// Keyboard for the studio pages: typing into an inline edit, otherwise the editor shortcuts
/// (Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z, Ctrl+S, Ctrl+C / V / D / A, Delete, arrows ±1 / ±10 with Shift, Esc).
pub fn key_down(app: &mut OniApp, ev: &KeyDownEvent, _window: &mut Window, cx: &mut Context<OniApp>) {
    let k = &ev.keystroke;
    let ctrl = k.modifiers.control || k.modifiers.platform;
    let shift = k.modifiers.shift;
    if let Some(edit) = app.studio.edit.as_mut() {
        match k.key.as_str() {
            "enter" | "tab" => finish_edit(app, cx),
            "escape" => cancel_edit(app, cx),
            "backspace" => { edit.buffer.pop(); }
            "v" if ctrl => { if let Some(t) = cx.read_from_clipboard().and_then(|c| c.text()) { edit.buffer.push_str(t.lines().next().unwrap_or("")); } }
            "a" if ctrl => edit.buffer.clear(),
            _ => {
                if !ctrl
                    && let Some(ch) = &k.key_char && !ch.chars().any(char::is_control) { edit.buffer.push_str(ch); }
            }
        }
        if let Some(e) = &app.studio.edit
            && e.kind == EditKind::Search { let (t, b) = (e.target.clone(), e.buffer.clone()); commit_value(app, &t, Value::String(b), cx); }
        cx.notify();
        return;
    }
    let arrows = |key: &str| match key { "left" => Some((-1.0, 0.0)), "right" => Some((1.0, 0.0)), "up" => Some((0.0, -1.0)), "down" => Some((0.0, 1.0)), _ => None };
    match app.page {
        Page::Studio => {
            let ds = app.studio.ds();
            match (k.key.as_str(), ctrl) {
                ("z", true) if shift => ds.redo(),
                ("z", true) => ds.undo(),
                ("y", true) => ds.redo(),
                ("s", true) => ds.save(),
                ("c", true) => ds.copy_selected(),
                ("v", true) => ds.paste(),
                ("d", true) => ds.duplicate_selected(),
                ("a", true) => ds.select_all(),
                ("g", true) if shift => ds.ungroup_selected(),
                ("g", true) => ds.group_selected(),
                ("0", true) => { ds.zoom = 1.0; ds.pan = (0.0, 0.0); ds.touch(); }
                ("=", true) | ("+", true) => { ds.zoom = (ds.zoom * 1.25).min(8.0); ds.touch(); }
                ("-", true) => { ds.zoom = (ds.zoom / 1.25).max(0.25); ds.touch(); }
                ("delete", _) | ("backspace", _) => ds.delete_selected(),
                ("escape", _) => { ds.clear_selection(); app.studio.ds_menu = None; app.studio.ds_context = None; app.studio.color_popup = None; }
                (key, false) => if let Some((dx, dy)) = arrows(key) { ds.nudge(dx, dy, shift) } else { return },
                _ => return,
            }
        }
        Page::Studio2 => {
            let s2 = app.studio.s2();
            match (k.key.as_str(), ctrl) {
                ("z", true) if shift => s2.redo(),
                ("z", true) => s2.undo(),
                ("y", true) => s2.redo(),
                ("s", true) => { s2.save(); }
                ("d", true) => s2.duplicate_layer(),
                ("0", true) => { s2.zoom = 1.0; s2.touch(); }
                ("=", true) | ("+", true) => { s2.zoom = (s2.zoom * 1.25).min(8.0); s2.touch(); }
                ("-", true) => { s2.zoom = (s2.zoom / 1.25).max(0.25); s2.touch(); }
                ("delete", _) | ("backspace", _) => s2.delete_layer(),
                ("escape", _) => { s2.select(""); app.studio.s2_menu = false; app.studio.color_popup = None; }
                (key, false) => if let Some((dx, dy)) = arrows(key) { s2.nudge(dx as i64, dy as i64, shift) } else { return },
                _ => return,
            }
        }
        _ => return,
    }
    cx.stop_propagation();
    cx.notify();
}

/// The current Display Studio frame as a GPU image (re-rendered only when the document or preview changed).
pub fn ds_frame(app: &mut OniApp, window: &mut Window) -> Arc<RenderImage> {
    for old in app.studio.stale_images.drain(..) { let _ = window.drop_image(old); }
    let tick = app.studio.live_tick;
    let live = (app.studio.ds().preview == PreviewMode::Live).then(|| app.studio.host.live_values());
    let rev = app.studio.ds().revision;
    if let Some((r, t, img)) = &app.studio.ds_frame
        && *r == rev && *t == tick { return img.clone(); }
    let rgba = app.studio.ds().render(live.as_ref());
    let img = crate::art::to_render_image(rgba);
    if let Some((_, _, old)) = app.studio.ds_frame.replace((rev, tick, img.clone())) { app.studio.stale_images.push(old); }
    img
}

pub fn s2_frame(app: &mut OniApp, window: &mut Window) -> Arc<RenderImage> {
    for old in app.studio.stale_images.drain(..) { let _ = window.drop_image(old); }
    let tick = app.studio.live_tick;
    let live = (app.studio.s2().preview == PreviewMode::Live).then(|| app.studio.host.live_values());
    let rev = app.studio.s2().revision;
    if let Some((r, t, img)) = &app.studio.s2_frame
        && *r == rev && *t == tick { return img.clone(); }
    let rgba = app.studio.s2().render(live.as_ref());
    let img = crate::art::to_render_image(rgba);
    if let Some((_, _, old)) = app.studio.s2_frame.replace((rev, tick, img.clone())) { app.studio.stale_images.push(old); }
    img
}

/// Once per second while a studio page is open: refresh live previews (clock, sensors) and autosave.
pub fn ensure_ticker(app: &mut OniApp, cx: &mut Context<OniApp>) {
    if app.studio.ticker_started || !app.studio.timers { return; }
    app.studio.ticker_started = true;
    cx.spawn(async move |this, cx| {
        loop {
            cx.background_executor().timer(std::time::Duration::from_secs(1)).await;
            let alive = this.update(cx, |app, cx| {
                if matches!(app.page, Page::Studio | Page::Studio2) && !app.studio.ds.as_ref().is_some_and(|d| d.dragging()) && !app.studio.s2.as_ref().is_some_and(|d| d.dragging()) {
                    app.studio.live_tick += 1;
                    if let Some(ds) = app.studio.ds.as_mut() { ds.autosave_tick(); }
                    cx.notify();
                }
            });
            if alive.is_err() { break; }
        }
    }).detach();
}

/// Ask for a file to open; `then` runs with the chosen path.
pub fn pick_file(app: &mut OniApp, prompt: &str, cx: &mut Context<OniApp>, then: impl FnOnce(&mut OniApp, PathBuf) + 'static) {
    let _ = app;
    let rx = cx.prompt_for_paths(gpui::PathPromptOptions { files: true, directories: false, multiple: false, prompt: Some(prompt.to_string().into()) });
    cx.spawn(async move |this, cx| {
        if let Ok(Ok(Some(paths))) = rx.await
            && let Some(p) = paths.into_iter().next() { let _ = this.update(cx, |app, cx| { then(app, p); cx.notify(); }); }
    }).detach();
}

/// Ask where to save; `then` runs with the chosen path.
pub fn pick_save(app: &mut OniApp, suggested: &str, cx: &mut Context<OniApp>, then: impl FnOnce(&mut OniApp, PathBuf) + 'static) {
    let _ = app;
    let home = std::env::var_os("USERPROFILE").or_else(|| std::env::var_os("HOME")).map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."));
    let rx = cx.prompt_for_new_path(&home, Some(suggested));
    cx.spawn(async move |this, cx| {
        if let Ok(Ok(Some(p))) = rx.await { let _ = this.update(cx, |app, cx| { then(app, p); cx.notify(); }); }
    }).detach();
}
