//! The Sensor Studio 2 page (port of `studio2/editor.py`): theme bar, widget palette with real
//! miniatures, layer list, the LCD canvas (drag / resize / snap) and the sectioned inspector.

use gpui::{AnyElement, Context, FontWeight, Hsla, IntoElement, MouseButton, MouseDownEvent, MouseMoveEvent, MouseUpEvent, ScrollEvent, SharedString, Window, div, img, prelude::*, px};
use oni_themes::studio2::{self, DISPLAY_NAMES, FPS_CHOICES, ROTATIONS, SENSORS};
use serde_json::Value;

use super::canvas::{CanvasPaint, paint_canvas, to_design};
use super::controls::{MenuItem, color, edit_box, field_row, menu, mini, number, section, tool};
use super::ds_editor::PreviewMode;
use super::s2_editor::{INSPECTOR_SECTIONS, PALETTE, PALETTE_GROUPS, Studio2Editor, choices, label};
use super::{EditKind, EditTarget};
use crate::app::OniApp;
use crate::ui::{self, Kind, button, caption, hsla, icon, panel, s, text};

fn any(e: impl IntoElement) -> AnyElement { e.into_any_element() }
fn row() -> gpui::Div { div().flex().items_center().gap(s(8.0)) }

fn layer_icon(kind: &str) -> &'static str {
    match kind { "ring" | "gauge" => "gauge", "graph" => "graph", "bar" => "sliders", "sensor" | "duo" => "thermo", "time" | "date" => "clock", "text" => "type", "image" => "image", _ => "shape" }
}

fn kind_name(kind: &str) -> &'static str {
    match kind {
        "ring" => "Ring", "gauge" => "Needle gauge", "graph" => "Graph", "bar" => "Bar", "sensor" => "Value", "duo" => "Two values", "time" => "Clock",
        "date" => "Date", "text" => "Text", "image" => "Image", "shape" => "Shape", _ => "Layer",
    }
}

fn is_color_key(k: &str) -> bool {
    k.contains("color") || matches!(k, "color2" | "track" | "face" | "needle" | "stroke")
}

fn targets(display: &str) -> Vec<(String, Vec<String>)> {
    let mut t: Vec<(String, Vec<String>)> = DISPLAY_NAMES.iter().map(|d| (format!("Send to {}", d.1.split(' ').next().unwrap_or(d.1)), vec![d.0.to_string()])).collect();
    t.sort_by_key(|x| x.1[0] != display);
    t.push(("Send to both".into(), DISPLAY_NAMES.iter().map(|d| d.0.to_string()).collect()));
    t
}

fn send(app: &mut OniApp) {
    let st = &mut app.studio;
    let (doc, folder, target, fps) = { let s2 = st.s2(); s2.save(); (s2.doc.clone(), s2.folder(), s2.target.clone(), s2.fps) };
    let displays: Vec<String> = if target == "both" { DISPLAY_NAMES.iter().map(|d| d.0.to_string()).collect() } else { vec![target] };
    let r = st.host.apply_studio2(&doc, folder.as_deref(), &displays, fps.max(1) as u32);
    st.s2().status = match r { Ok(m) => m, Err(e) => format!("Send failed: {e}") };
}

pub fn banner_parts(app: &mut OniApp, cx: &mut Context<OniApp>) -> (Vec<AnyElement>, Option<AnyElement>) {
    let p = app.palette;
    let actions = vec![
        any(button("s2b-new", "New Theme", Some("plus-circle"), Kind::Primary, &p, cx.listener(|this, _, _, cx| { this.studio.s2().new_theme(); cx.notify(); }))),
        any(button("s2b-import", "Import", Some("download"), Kind::Normal, &p, cx.listener(|this, _, _, cx| super::pick_file(this, "Import a Studio 2 theme (.oni2)", cx, |app, path| { app.studio.s2().import(&path); })))),
        any(button("s2b-send", "Send to LCD", Some("upload"), Kind::Normal, &p, cx.listener(|this, _, _, cx| { send(this); cx.notify(); }))),
    ];
    (actions, None)
}

pub fn render(app: &mut OniApp, w: f32, window: &mut Window, cx: &mut Context<OniApp>) -> AnyElement {
    super::ensure_ticker(app, cx);
    if app.studio.focus.is_none() { app.studio.focus = Some(cx.focus_handle()); }
    let focus = app.studio.focus.clone().unwrap();
    ensure_palette(app);
    let image = super::s2_frame(app, window);
    let left_w = 262.0;
    let right_w = 330.0;
    let center_w = (w - left_w - right_w - 32.0).max(360.0);
    let bar = top_bar(app, cx);
    let left = left_panel(app, left_w, cx);
    let center = canvas_panel(app, image, center_w, cx);
    let right = inspector(app, right_w, cx);
    any(div().id("s2-page").track_focus(&focus).key_context("SensorStudio2").flex().flex_col().gap(s(14.0))
        .on_key_down(cx.listener(super::key_down))
        .on_mouse_down(MouseButton::Left, cx.listener(|this, _, window, cx| { if let Some(f) = &this.studio.focus { window.focus(f, cx); } }))
        .child(bar)
        .child(div().flex().items_start().gap(s(16.0)).child(left).child(center).child(right)))
}

fn ensure_palette(app: &mut OniApp) {
    if !app.studio.s2_palette.is_empty() { return; }
    let mut out = Vec::new();
    for (_, kind, o) in PALETTE {
        let rgba = app.studio.s2().palette_preview(kind, o);
        out.push(crate::art::to_render_image(rgba));
    }
    app.studio.s2_palette = out;
}

fn top_bar(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let (name, dirty, can_undo, can_redo, id) = { let s2 = app.studio.s2(); (s2.name().to_string(), s2.dirty, s2.can_undo(), s2.can_redo(), s2.doc["id"].as_str().unwrap_or("").to_string()) };
    let lib = app.studio.s2().library();
    let cur = lib.iter().find(|l| l.0 == id).map(|l| l.1.clone()).unwrap_or_else(|| name.clone());
    let names: Vec<String> = lib.iter().map(|l| l.1.clone()).collect();
    let ids: Vec<String> = lib.into_iter().map(|l| l.0).collect();
    let library = app.select("s2-lib", &cur, names, Some(250.0), cx, move |this, i, _| { this.studio.s2().load(&ids[i]); });
    let title = if app.studio.edit.as_ref().is_some_and(|e| e.target == EditTarget::S2Rename) {
        any(div().w(s(260.0)).child(edit_box(app, "s2-title", EditTarget::S2Rename, EditKind::Text(80), name.clone(), "Theme name", cx)))
    } else {
        let hover = hsla(p.panel_2, 0.8);
        let n2 = name.clone();
        any(div().id("s2-title").flex().items_center().gap(s(8.0)).px(s(8.0)).py(s(4.0)).rounded(s(8.0)).cursor_text().hover(move |st| st.bg(hover)).max_w(s(300.0))
            .child(text(name.clone(), 16.0, FontWeight::BOLD, p.text).truncate())
            .when(dirty, |d| d.child(div().flex_none().size(s(7.0)).rounded(s(4.0)).bg(p.warn)))
            .on_click(cx.listener(move |this, _, window, cx| super::begin_edit(this, EditTarget::S2Rename, EditKind::Text(80), n2.clone(), window, cx))))
    };
    let mut more = div().relative().child(button("s2-more", "More", Some("chevron-down"), Kind::Normal, &p, cx.listener(|this, _, _, cx| { this.studio.s2_menu = !this.studio.s2_menu; cx.notify(); })));
    if app.studio.s2_menu {
        let rot = app.studio.s2().doc["rotation"].as_i64().unwrap_or(0);
        let mut items: Vec<MenuItem> = vec![
            ("Import theme (.oni2)…".into(), Box::new(|this, _, cx| super::pick_file(this, "Import a Studio 2 theme", cx, |app, path| { app.studio.s2().import(&path); }))),
            ("Export theme (.oni2)…".into(), Box::new(|this, _, cx| { let n = this.studio.s2().name().to_string(); super::pick_save(this, &format!("{n}.oni2"), cx, |app, path| { app.studio.s2().export(&path); }); })),
            ("Duplicate theme".into(), Box::new(|this, _, _| this.studio.s2().duplicate())),
            ("Create demo theme".into(), Box::new(|this, _, _| this.studio.s2().create_demo())),
            ("Open theme folder".into(), Box::new(|this, _, _| { let f = this.studio.s2().folder(); let s2 = this.studio.s2(); s2.status = f.map(|f| format!("Folder: {}", f.display())).unwrap_or_else(|| "Not saved yet".into()); s2.touch(); })),
            (String::new(), Box::new(|_, _, _| {})),
            ("§ORIENTATION".into(), Box::new(|_, _, _| {})),
        ];
        for r in ROTATIONS {
            let lbl = format!("{}{}°{}", if r == rot { "✓ " } else { "" }, r, if r == 90 || r == 270 { " (portrait)" } else { "" });
            items.push((lbl, Box::new(move |this, _, _| this.studio.s2().change_rotation(r))));
        }
        items.push((String::new(), Box::new(|_, _, _| {})));
        items.push(("Delete theme".into(), Box::new(|this, _, _| this.studio.s2().delete_theme())));
        more = more.child(menu(app, "s2-more-menu", items, 220.0, cx));
    }
    let modes: Vec<String> = PreviewMode::ALL.iter().map(|m| m.label().to_string()).collect();
    let mode = app.studio.s2().preview;
    let mode_select = app.select("s2-mode", mode.label(), modes, Some(140.0), cx, |this, i, _| { let s2 = this.studio.s2(); s2.preview = PreviewMode::ALL[i]; s2.touch(); });
    any(panel(&p).flex_row().items_center().p(s(10.0)).gap(s(8.0))
        .child(icon("sparkle", 17.0, p.accent_hi))
        .child(title)
        .child(div().flex_1())
        .child(library)
        .child(button("s2-new", "New", Some("plus"), Kind::Normal, &p, cx.listener(|this, _, _, cx| { this.studio.s2().new_theme(); cx.notify(); })))
        .child(button("s2-save", "Save", Some("check"), Kind::Primary, &p, cx.listener(|this, _, _, cx| { this.studio.s2().save(); cx.notify(); })))
        .child(more)
        .child(mode_select)
        .child(tool(app, "s2-undo", "undo", false, can_undo, cx, |this, _, _| this.studio.s2().undo()))
        .child(tool(app, "s2-redo", "redo", false, can_redo, cx, |this, _, _| this.studio.s2().redo())))
}

fn left_panel(app: &mut OniApp, w: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let mut pal = div().id("s2-palette").flex().flex_col().gap(s(8.0)).max_h(s(430.0)).overflow_y_scroll().pr(s(2.0));
    for (group, kinds) in PALETTE_GROUPS {
        let tiles: Vec<AnyElement> = PALETTE.iter().enumerate().filter(|(_, e)| kinds.contains(&e.1)).map(|(i, (lbl, kind, o))| {
            let img_el = app.studio.s2_palette.get(i).cloned();
            let hover = hsla(p.accent, 0.16);
            let (kind, o) = (*kind, *o);
            any(div().id(SharedString::from(format!("s2-pal-{i}"))).w(s(112.0)).h(s(84.0)).flex().flex_col().items_center().justify_between().p(s(6.0)).rounded(s(10.0))
                .bg(hsla(p.bg, 0.55)).border_1().border_color(hsla(p.border_soft, 1.0)).cursor_pointer().hover(move |st| st.bg(hover))
                .child(div().h(s(52.0)).w_full().flex().items_center().justify_center().children(img_el.map(|im| img(im).max_h(s(52.0)).max_w(s(100.0)).object_fit(gpui::ObjectFit::Contain))))
                .child(text(lbl.to_string(), 11.0, FontWeight::MEDIUM, p.text))
                .on_click(cx.listener(move |this, _, _, cx| {
                    if kind == "image" {
                        super::pick_file(this, "Choose an image", cx, move |app, path| {
                            let s2 = app.studio.s2();
                            if let Some(asset) = s2.import_asset(&path) { s2.add_layer(kind, o, Some(asset)); }
                        });
                    } else { this.studio.s2().add_layer(kind, o, None); }
                    cx.notify();
                })))
        }).collect();
        pal = pal.child(caption(&group.to_uppercase(), &p)).child(div().flex().flex_wrap().gap(s(6.0)).children(tiles));
    }
    let selected = app.studio.s2().selected.clone();
    let layers: Vec<(String, String, String, bool, bool)> = app.studio.s2().layers().iter().rev().map(|l| (
        l["id"].as_str().unwrap_or("").to_string(), l["name"].as_str().unwrap_or("").to_string(), l["type"].as_str().unwrap_or("").to_string(),
        l["visible"].as_bool().unwrap_or(true), l["locked"].as_bool().unwrap_or(false))).collect();
    let rows: Vec<AnyElement> = layers.into_iter().map(|(id, name, kind, visible, locked)| {
        let sel = id == selected;
        let hover = hsla(p.panel_2, 0.9);
        let (i1, i2, i3) = (id.clone(), id.clone(), id.clone());
        any(div().id(SharedString::from(format!("s2-l-{id}"))).flex().items_center().gap(s(6.0)).px(s(6.0)).py(s(5.0)).rounded(s(8.0)).cursor_pointer()
            .when(sel, |d| d.bg(hsla(p.accent, 0.2)).border_1().border_color(hsla(p.accent, 0.55)))
            .when(!sel, |d| d.hover(move |st| st.bg(hover)))
            .child(icon(layer_icon(&kind), 14.0, if visible { Hsla::from(p.accent_hi) } else { hsla(p.muted, 0.5) }))
            .child(div().flex().flex_col().min_w_0().flex_1()
                .child(text(if name.is_empty() { kind_name(&kind).to_string() } else { name }, 12.5, FontWeight::MEDIUM, if visible { Hsla::from(p.text) } else { hsla(p.muted, 0.7) }).truncate()))
            .child(div().id(SharedString::from(format!("s2-lv-{id}"))).px(s(5.0)).text_size(s(10.5)).text_color(if visible { Hsla::from(p.muted) } else { Hsla::from(p.warn) }).child(if visible { "Shown" } else { "Hidden" })
                .on_click(cx.listener(move |this, _, _, cx| { this.studio.s2().set_layer_flag(&i1, "visible", !visible); cx.stop_propagation(); cx.notify(); })))
            .child(div().id(SharedString::from(format!("s2-lk-{id}"))).px(s(5.0)).text_size(s(10.5)).text_color(if locked { Hsla::from(p.warn) } else { hsla(p.muted, 0.55) }).child(if locked { "Locked" } else { "Lock" })
                .on_click(cx.listener(move |this, _, _, cx| { this.studio.s2().set_layer_flag(&i2, "locked", !locked); cx.stop_propagation(); cx.notify(); })))
            .on_click(cx.listener(move |this, _, _, cx| { this.studio.s2().select(&i3); cx.notify(); })))
    }).collect();
    let empty = rows.is_empty();
    any(panel(&p).w(s(w)).flex_none().p(s(12.0)).gap(s(10.0))
        .child(row().child(icon("plus-circle", 15.0, p.accent_hi)).child(text("Add widget", 14.0, FontWeight::SEMIBOLD, p.text)))
        .child(pal)
        .child(div().h(px(1.0)).bg(hsla(p.border_soft, 1.0)))
        .child(row().child(icon("layers", 15.0, p.accent_hi)).child(text("Layers", 14.0, FontWeight::SEMIBOLD, p.text)).child(div().flex_1()).child(text("top first", 10.5, FontWeight::NORMAL, p.faint)))
        .child(div().id("s2-layers").flex().flex_col().gap(s(2.0)).min_h(s(90.0)).max_h(s(230.0)).overflow_y_scroll().p(s(4.0)).rounded(s(10.0)).bg(hsla(p.bg, 0.55)).border_1().border_color(hsla(p.border_soft, 1.0))
            .children(rows).when(empty, |d| d.child(div().py(s(22.0)).flex().justify_center().child(text("Add a widget to begin", 12.0, FontWeight::NORMAL, p.faint)))))
        .child(row().gap(s(4.0))
            .child(mini(app, "s2-up", "Up", cx, |this, _, _| this.studio.s2().move_layer(1)))
            .child(mini(app, "s2-down", "Down", cx, |this, _, _| this.studio.s2().move_layer(-1)))
            .child(mini(app, "s2-dup", "Duplicate", cx, |this, _, _| this.studio.s2().duplicate_layer()))
            .child(mini(app, "s2-del", "Delete", cx, |this, _, _| this.studio.s2().delete_layer()))))
}

fn canvas_panel(app: &mut OniApp, image: std::sync::Arc<gpui::RenderImage>, w: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let cell = app.studio.s2_canvas.clone();
    let (paint, status, zoom, snap, display, target, fps, render_ms) = {
        let s2 = app.studio.s2();
        let boxes: Vec<_> = s2.layers().iter().filter(|l| l["visible"].as_bool().unwrap_or(true)).map(|l| (Studio2Editor::rect(l), l["locked"].as_bool().unwrap_or(false))).collect();
        let sel = s2.selected_layer().map(Studio2Editor::rect);
        let handles = s2.selected_layer().filter(|l| !l["locked"].as_bool().unwrap_or(false)).map(Studio2Editor::rect);
        let paint = CanvasPaint { design: s2.design_size(), zoom: s2.zoom, pan: (0.0, 0.0), image: Some(image), grid: None, boxes, selected: sel.into_iter().collect(), handles, guides: s2.guides.clone(), marquee: None, target: None, rotate: None };
        let status = match s2.selected_layer() {
            Some(l) => format!("{} · {}, {} · {} × {}  —  {}", l["name"].as_str().unwrap_or(""), l["x"], l["y"], l["w"], l["h"], s2.status),
            None => s2.status.clone(),
        };
        (paint, status, s2.zoom, s2.snap, s2.display().to_string(), s2.target.clone(), s2.fps, s2.render_ms)
    };
    let design = paint.design;
    let canvas_h = ((w - 28.0) as f64 * design.1 / design.0 * zoom.min(1.0) + 2.0 * super::canvas::MARGIN).clamp(260.0, 640.0) as f32;
    let (c1, c2) = (cell.clone(), cell.clone());
    let area = div().id("s2-canvas").relative().w_full().h(s(canvas_h)).rounded(s(10.0)).overflow_hidden().bg(p.tint(0x0a0614)).border_1().border_color(hsla(p.border_soft, 1.0))
        .child(paint_canvas(paint, cell, p))
        .on_mouse_down(MouseButton::Left, cx.listener(move |this, ev: &MouseDownEvent, window, cx| {
            super::finish_edit(this, cx);
            this.studio.s2_menu = false;
            this.studio.color_popup = None;
            if let Some(f) = &this.studio.focus { window.focus(f, cx); }
            let s2 = this.studio.s2();
            if let Some((pt, view)) = to_design(&c1, ev.position, s2.design_size(), s2.zoom, (0.0, 0.0)) { s2.mouse_down(pt, &view); }
            cx.stop_propagation();
            cx.notify();
        }))
        .on_mouse_move(cx.listener(move |this, ev: &MouseMoveEvent, _, cx| {
            let Some(s2) = this.studio.s2.as_mut() else { return };
            if !s2.dragging() { return; }
            if ev.pressed_button != Some(MouseButton::Left) { s2.mouse_up(); cx.notify(); return; }
            if let Some((pt, view)) = to_design(&c2, ev.position, s2.design_size(), s2.zoom, (0.0, 0.0)) { s2.mouse_move(pt, &view, ev.modifiers.shift, ev.modifiers.alt); }
            cx.notify();
        }))
        .on_mouse_up(MouseButton::Left, cx.listener(|this, _: &MouseUpEvent, _, cx| { if let Some(s2) = this.studio.s2.as_mut() { s2.mouse_up(); } cx.notify(); }))
        .on_mouse_up_out(MouseButton::Left, cx.listener(|this, _: &MouseUpEvent, _, cx| { if let Some(s2) = this.studio.s2.as_mut() { s2.mouse_up(); } cx.notify(); }))
        .on_scroll(cx.listener(|this, ev: &ScrollEvent, _, cx| {
            if !ev.modifiers.control { return; }
            let s2 = this.studio.s2();
            let d = ev.delta.pixel_delta(px(20.0));
            s2.zoom = (s2.zoom * if f32::from(d.y) > 0.0 { 1.1 } else { 1.0 / 1.1 }).clamp(0.25, 4.0);
            s2.touch();
            cx.notify();
        }));
    let disp_names: Vec<String> = DISPLAY_NAMES.iter().map(|d| d.1.to_string()).collect();
    let disp_cur = DISPLAY_NAMES.iter().find(|d| d.0 == display).map(|d| d.1).unwrap_or("").to_string();
    let disp = app.select("s2-display", &disp_cur, disp_names, Some(170.0), cx, |this, i, _| this.studio.s2().change_display(DISPLAY_NAMES[i].0));
    let tg = targets(&display);
    let tg_names: Vec<String> = tg.iter().map(|t| t.0.clone()).collect();
    let tg_cur = if target == "both" { "Send to both".to_string() } else { tg.iter().find(|t| t.1.len() == 1 && t.1[0] == target).map(|t| t.0.clone()).unwrap_or_default() };
    let tg_keys: Vec<String> = tg.iter().map(|t| if t.1.len() > 1 { "both".to_string() } else { t.1[0].clone() }).collect();
    let tsel = app.select("s2-target", &tg_cur, tg_names, Some(150.0), cx, move |this, i, _| { let s2 = this.studio.s2(); s2.target = tg_keys[i].clone(); s2.touch(); });
    let fps_names: Vec<String> = FPS_CHOICES.iter().map(|f| format!("{f} FPS")).collect();
    let fsel = app.select("s2-fps", &format!("{fps} FPS"), fps_names, Some(96.0), cx, |this, i, _| this.studio.s2().set_fps(FPS_CHOICES[i]));
    let header = row().child(caption("DISPLAY", &p)).child(disp)
        .child(ui::checkbox("s2-snap", "Snap", snap, &p, cx.listener(|this, _, _, cx| { let s2 = this.studio.s2(); s2.snap = !s2.snap; s2.touch(); cx.notify(); })))
        .child(div().flex_1()).child(tsel).child(fsel)
        .child(button("s2-send", "Send to LCD", Some("upload"), Kind::Primary, &p, cx.listener(|this, _, _, cx| { send(this); cx.notify(); })));
    let footer = row().child(text(status, 12.0, FontWeight::NORMAL, p.muted).truncate().flex_1())
        .child(text(format!("render {render_ms:.1} ms"), 11.0, FontWeight::NORMAL, p.faint))
        .child(tool(app, "s2-zout", "zoom-out", false, true, cx, |this, _, _| { let s2 = this.studio.s2(); s2.zoom = (s2.zoom / 1.25).max(0.25); s2.touch(); }))
        .child(div().w(s(46.0)).flex().justify_center().child(text(format!("{:.0}%", zoom * 100.0), 12.5, FontWeight::SEMIBOLD, p.text)))
        .child(tool(app, "s2-zin", "zoom-in", false, true, cx, |this, _, _| { let s2 = this.studio.s2(); s2.zoom = (s2.zoom * 1.25).min(4.0); s2.touch(); }))
        .child(button("s2-fit", "Fit", None, Kind::Normal, &p, cx.listener(|this, _, _, cx| { let s2 = this.studio.s2(); s2.zoom = 1.0; s2.touch(); cx.notify(); })));
    any(panel(&p).w(s(w)).flex_none().p(s(14.0)).gap(s(10.0)).child(header).child(area).child(footer)
        .child(text("Drag to move · corners resize (Shift keeps ratio) · Alt skips snapping · arrows nudge (Shift ×10) · Ctrl+Z / Ctrl+Y", 11.0, FontWeight::NORMAL, p.faint)))
}

fn s2_control(app: &mut OniApp, key: &'static str, v: &Value, layer_kind: &str, cx: &mut Context<OniApp>) -> AnyElement {
    let target = EditTarget::S2Field(key.to_string());
    let id = format!("s2f-{key}");
    let p = app.palette;
    if let Some(opts) = choices(key) {
        let cur = v.as_str().unwrap_or("").to_string();
        let names: Vec<String> = opts.iter().map(|o| o.to_string()).collect();
        return app.select(&id, &cur, names, None, cx, move |this, i, _| this.studio.s2().set_field(key, Value::from(opts[i])));
    }
    if key == "binding" || key == "binding2" {
        let cur = v.as_str().unwrap_or("").to_string();
        let mut items: Vec<(String, String)> = SENSORS.iter().map(|s| (s.0.to_string(), s.1.to_string())).collect();
        for (q, n) in app.studio.host.provider_sensors() { items.push((q, format!("★ {n}"))); }
        if !cur.is_empty() && !items.iter().any(|i| i.0 == cur) { items.push((cur.clone(), format!("★ {cur}"))); }
        let lbl = items.iter().find(|i| i.0 == cur).map(|i| i.1.clone()).unwrap_or_else(|| "—".into());
        let names: Vec<String> = items.iter().map(|i| i.1.clone()).collect();
        let keys: Vec<String> = items.into_iter().map(|i| i.0).collect();
        return app.select(&id, &lbl, names, None, cx, move |this, i, _| this.studio.s2().set_field(key, Value::String(keys[i].clone())));
    }
    if key == "format" {
        let opts: &'static [&'static str] = if layer_kind == "date" { &studio2::DATE_FORMATS } else { &studio2::TIME_FORMATS };
        let cur = v.as_str().unwrap_or("").to_string();
        let names: Vec<String> = opts.iter().map(|o| o.to_string()).collect();
        return app.select(&id, &cur, names, None, cx, move |this, i, _| this.studio.s2().set_field(key, Value::from(opts[i])));
    }
    if key == "asset" {
        let name = v.as_str().unwrap_or("").rsplit('/').next().unwrap_or("").to_string();
        return any(row().flex_1().child(text(if name.is_empty() { "(none)".into() } else { name }, 12.0, FontWeight::NORMAL, p.muted).truncate().flex_1())
            .child(button(SharedString::from(format!("{id}-pick")), "Choose…", None, Kind::Normal, &p, cx.listener(move |this, _, _, cx| {
                super::pick_file(this, "Choose a photo, GIF or video", cx, move |app, path| {
                    let s2 = app.studio.s2();
                    if let Some(a) = s2.import_asset(&path) { s2.set_field(key, Value::String(a)); }
                });
            }))));
    }
    match v {
        Value::Bool(b) => { let on = *b; any(ui::switch(SharedString::from(id), "", on, &p, cx.listener(move |this, _, _, cx| { this.studio.s2().set_field(key, Value::Bool(!on)); cx.notify(); }))) }
        Value::Number(n) => {
            let f = n.as_f64().unwrap_or(0.0);
            let int = n.is_i64() || n.is_u64();
            let (lo, hi, step) = match key {
                "opacity" | "dim" => (0.0, 1.0, 0.05), "anim_speed" => (0.1, 5.0, 0.1), "rotation" | "start" | "angle" => (-360.0, 360.0, 5.0), "sweep" => (1.0, 360.0, 5.0),
                "x" | "y" => (-4000.0, 4000.0, 1.0), "w" | "h" => (8.0, 4000.0, 1.0), "decimals" => (0.0, 4.0, 1.0), "segments" | "ticks" => (0.0, 60.0, 1.0),
                "seconds" => (5.0, 3600.0, 5.0), "pixelate" | "blur" => (0.0, 64.0, 1.0), _ => (-100000.0, 100000.0, 1.0),
            };
            let kind = if int { EditKind::Int(lo, hi) } else { EditKind::Float(lo, hi) };
            number(app, &id, target, kind, f, step, if int { 0 } else if step < 0.1 { 2 } else { 1 }, cx)
        }
        Value::Null => edit_box(app, &id, target, EditKind::OptFloat, String::new(), "off", cx),
        Value::String(sv) if is_color_key(key) || (key == "fill" && layer_kind == "shape") => color(app, &id, target, sv, cx),
        Value::String(sv) => edit_box(app, &id, target, EditKind::Text(200), sv.clone(), "", cx),
        other => any(text(other.to_string(), 12.0, FontWeight::NORMAL, p.muted)),
    }
}

fn inspector(app: &mut OniApp, w: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let layer = app.studio.s2().selected_layer().cloned();
    let mut body = div().flex().flex_col().gap(s(6.0));
    match &layer {
        Some(l) => {
            let kind = l["type"].as_str().unwrap_or("").to_string();
            body = body.child(row().child(div().flex_none().size(s(30.0)).rounded(s(8.0)).bg(hsla(p.accent, 0.18)).flex().items_center().justify_center().child(icon(layer_icon(&kind), 15.0, p.accent_hi)))
                .child(div().flex().flex_col().min_w_0().child(text(l["name"].as_str().unwrap_or("").to_string(), 14.0, FontWeight::SEMIBOLD, p.text).truncate()).child(text(kind_name(&kind), 11.0, FontWeight::NORMAL, p.muted))));
            let obj = l.as_object().cloned().unwrap_or_default();
            for (title, keys) in INSPECTOR_SECTIONS {
                let present: Vec<&'static str> = keys.iter().copied().filter(|k| obj.contains_key(*k)).collect();
                if present.is_empty() { continue; }
                let open = app.studio.s2().open_sections.contains(&title);
                body = body.child(section(app, "s2", title, open, cx, |this, t| { let o = &mut this.studio.s2().open_sections; if let Some(i) = o.iter().position(|x| *x == t) { o.remove(i); } else { o.push(t); } this.studio.s2().touch(); }));
                if open {
                    let mut rows = div().flex().flex_col().gap(s(4.0)).px(s(4.0)).pb(s(6.0));
                    for k in present { let c = s2_control(app, k, &obj[k], &kind, cx); rows = rows.child(field_row(label(k), c, &p)); }
                    body = body.child(rows);
                }
            }
        }
        None => {
            let bg = app.studio.s2().doc["background"].as_object().cloned().unwrap_or_default();
            let bkind = bg.get("kind").and_then(|v| v.as_str()).unwrap_or("color").to_string();
            body = body.child(text("Background", 14.0, FontWeight::SEMIBOLD, p.text))
                .child(text("Nothing selected — these settings fill the whole display. Click a layer to edit it.", 11.5, FontWeight::NORMAL, p.muted));
            let mut rows = div().flex().flex_col().gap(s(4.0)).px(s(4.0)).pt(s(6.0));
            let keys: &[&'static str] = match bkind.as_str() {
                "color" => &["kind", "color", "dim"], "gradient" => &["kind", "color", "color2", "angle", "dim"],
                "image" => &["kind", "asset", "fit", "blur", "dim", "pixelate"], _ => &["kind", "asset", "fit", "loop", "blur", "dim", "pixelate"],
            };
            for k in keys { if let Some(v) = bg.get(*k) { let c = s2_control(app, k, v, "background", cx); rows = rows.child(field_row(label(k), c, &p)); } }
            body = body.child(rows);
        }
    }
    any(panel(&p).w(s(w)).flex_none().p(s(12.0)).gap(s(8.0))
        .child(row().child(icon("sliders", 15.0, p.accent_hi)).child(text("Inspector", 14.0, FontWeight::SEMIBOLD, p.text)))
        .child(div().id("s2-insp").flex().flex_col().max_h(s(720.0)).overflow_y_scroll().pr(s(4.0)).child(body)))
}
