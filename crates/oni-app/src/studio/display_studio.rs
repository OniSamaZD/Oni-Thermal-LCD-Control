//! The Display Studio page: command bar, left toolbox (Sensors / Widgets / Layers / Layouts / Components),
//! the LCD canvas with direct manipulation, and the context inspector with Background and Apply to LCD.

use gpui::{AnyElement, Context, FontWeight, Hsla, IntoElement, MouseButton, MouseDownEvent, MouseMoveEvent, MouseUpEvent, ScrollEvent, SharedString, Window, div, prelude::*, px};
use oni_themes::studio::components::COMPONENTS;
use oni_themes::studio::{DISPLAY_LABELS, friendly_element_name};
use oni_themes::theme::{ELEMENT_TYPES, SUPPORTED_SENSOR_BINDINGS, applicable_element_fields};
use serde_json::Value;

use super::canvas::{CanvasPaint, paint_canvas, to_design};
use super::controls::{MenuItem, color, context_menu, edit_box, field_row, menu, mini, number, section, tool};
use super::ds_editor::{DisplayStudioEditor, PreviewMode, SENSOR_CATEGORIES, friendly_sensor, sensor_category};
use super::{EditKind, EditTarget};
use crate::app::OniApp;
use crate::ui::{self, Kind, button, caption, card, hsla, icon, panel, s, text};

fn any(e: impl IntoElement) -> AnyElement { e.into_any_element() }
fn row() -> gpui::Div { div().flex().items_center().gap(s(8.0)) }

const TARGETS: [(&str, &[&str]); 3] = [("Trofeo Vision 9.16", &["0416:5408"]), ("Trofeo Vision 6.86", &["0416:5302"]), ("Both displays", &["0416:5408", "0416:5302"])];
const FPS: [u32; 6] = [1, 2, 5, 10, 15, 30];

/// Icon for an element type in the palette and the layer list.
pub fn element_icon(kind: &str) -> &'static str {
    match kind {
        "text" => "type", "sensor_value" | "sensor_label" | "sensor_label_value" | "value_unit" => "thermo", "image" | "icon" => "image",
        "progress_bar" | "horizontal_bar" | "vertical_bar" | "progress_indicator" => "sliders", "ring_gauge" | "arc_gauge" => "gauge",
        "line_graph" | "area_graph" => "graph", "clock" | "date" => "clock", "fps" | "frametime" => "fps", _ => "shape",
    }
}

fn element_hint(kind: &str) -> &'static str {
    match kind {
        "text" => "Static text, panels", "sensor_value" => "Live value", "sensor_label" => "Sensor name", "sensor_label_value" => "Name and value",
        "value_unit" => "Value with unit", "image" => "PNG, JPG, WebP", "icon" => "Small image", "progress_bar" => "Rounded bar",
        "horizontal_bar" => "Left to right", "vertical_bar" => "Bottom to top", "ring_gauge" => "Full ring", "arc_gauge" => "Open arc",
        "line_graph" => "History line", "area_graph" => "Filled history", "progress_indicator" => "Thin indicator", "clock" => "Time",
        "date" => "Date", "fps" => "Game FPS", "frametime" => "Frame time", _ => "",
    }
}

// ------------------------------------------------------------------ banner

pub fn banner_parts(app: &mut OniApp, cx: &mut Context<OniApp>) -> (Vec<AnyElement>, Option<AnyElement>) {
    let p = app.palette;
    let preset = TARGETS[app.studio.ds_target].1[0];
    let actions = vec![
        any(button("s-new", "New Project", Some("plus-circle"), Kind::Primary, &p, cx.listener(move |this, _, _, cx| { this.studio.ds().new_theme(preset); cx.notify(); }))),
        any(button("s-from", "From Media", Some("image"), Kind::Normal, &p, cx.listener(move |this, _, _, cx| {
            super::pick_file(this, "New project from a photo, GIF or video", cx, move |app, path| app.studio.ds().new_from_media(&path, preset));
        }))),
        any(button("s-tpl", "From Template", Some("grid"), Kind::Normal, &p, cx.listener(|this, _, _, cx| { this.studio.ds_left_tab = 3; cx.notify(); }))),
        any(button("s-open", "Open Project", Some("folder"), Kind::Normal, &p, cx.listener(|this, _, _, cx| {
            super::pick_file(this, "Import a theme package or JSON", cx, |app, path| app.studio.ds().import(&path));
        }))),
    ];
    let names: Vec<String> = TARGETS.iter().map(|t| t.0.to_string()).collect();
    let cur = names[app.studio.ds_target].clone();
    let select = app.select("studio-target", &cur, names, Some(200.0), cx, |this, i, _| this.studio.ds_target = i);
    let live = app.studio.ds.as_ref().is_some_and(|d| d.preview == PreviewMode::Live);
    let right = panel(&p).p(s(16.0)).gap(s(10.0)).bg(hsla(p.panel, 0.88))
        .child(row().child(icon("monitor", 16.0, p.accent_hi)).child(text("Target Display", 14.0, FontWeight::SEMIBOLD, p.text)))
        .child(row().child(select)
            .child(button("s-prev", if live { "Live" } else { "Preview" }, Some("play"), if live { Kind::Primary } else { Kind::Deep }, &p, cx.listener(|this, _, _, cx| {
                let ds = this.studio.ds();
                ds.preview = if ds.preview == PreviewMode::Live { PreviewMode::Sample } else { PreviewMode::Live };
                ds.touch();
                cx.notify();
            })))
            .child(button("s-apply", "Apply to Display", Some("check"), Kind::Primary, &p, cx.listener(|this, _, _, cx| { apply(this); cx.notify(); }))));
    (actions, Some(any(right)))
}

fn apply(app: &mut OniApp) {
    let displays: Vec<String> = TARGETS[app.studio.ds_target].1.iter().map(|s| s.to_string()).collect();
    let fps = app.studio.ds_fps;
    let st = &mut app.studio;
    let (theme, root) = { let ds = st.ds(); (ds.theme().cloned(), ds.doc.asset_root.clone()) };
    let Some(theme) = theme else { return };
    let result = st.host.apply_sensor_theme(&theme, root.as_deref(), &displays, fps);
    st.ds().status = match result { Ok(m) => m, Err(e) => format!("LCD output failed: {e}") };
}

// ------------------------------------------------------------------ page

pub fn render(app: &mut OniApp, w: f32, window: &mut Window, cx: &mut Context<OniApp>) -> AnyElement {
    super::ensure_ticker(app, cx);
    if app.studio.focus.is_none() { app.studio.focus = Some(cx.focus_handle()); }
    let focus = app.studio.focus.clone().unwrap();
    let image = super::ds_frame(app, window);
    let p = app.palette;
    let left_w = 272.0;
    let right_w = 336.0;
    let center_w = (w - left_w - right_w - 32.0).max(360.0);
    let bar = command_bar(app, cx);
    let left = left_panel(app, left_w, cx);
    let center = canvas_panel(app, image, center_w, cx);
    let right = inspector(app, right_w, cx);
    any(div().id("ds-page").track_focus(&focus).key_context("DisplayStudio").flex().flex_col().gap(s(14.0))
        .on_key_down(cx.listener(super::key_down))
        .on_mouse_down(MouseButton::Left, cx.listener(|this, _, window, cx| {
            if let Some(f) = &this.studio.focus { window.focus(f, cx); }
        }))
        .child(bar)
        .child(div().flex().items_start().gap(s(16.0)).child(left).child(center).child(right))
        .child(div().h(s(2.0)).bg(hsla(p.bg, 0.0))))
}

fn command_bar(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let (name, built_in, can_undo, can_redo) = {
        let ds = app.studio.ds();
        (ds.theme().map(|t| t.name.clone()).unwrap_or_default(), ds.doc.built_in, ds.doc.can_undo(), ds.doc.can_redo())
    };
    let dirty = app.studio.ds().dirty();
    let preset = app.studio.ds().theme().map(|t| t.canvas.preset.clone()).unwrap_or_default();
    let preset_label = DISPLAY_LABELS.iter().find(|d| d.0 == preset).map(|d| d.1).unwrap_or("Custom canvas").to_string();
    let presets: Vec<String> = DISPLAY_LABELS.iter().take(2).map(|d| d.1.to_string()).collect();
    let preset_select = app.select("ds-preset", &preset_label, presets, Some(238.0), cx, |this, i, _| { let key = DISPLAY_LABELS[i].0; this.studio.ds().change_canvas(key); });
    let mode = app.studio.ds().preview;
    let modes: Vec<String> = PreviewMode::ALL.iter().map(|m| m.label().to_string()).collect();
    let mode_select = app.select("ds-mode", mode.label(), modes, Some(142.0), cx, |this, i, _| { let ds = this.studio.ds(); ds.preview = PreviewMode::ALL[i]; ds.touch(); });
    let title = if app.studio.edit.as_ref().is_some_and(|e| e.target == EditTarget::DsRename || e.target == EditTarget::DsSaveAs) {
        let target = app.studio.edit.as_ref().unwrap().target.clone();
        any(div().w(s(260.0)).child(edit_box(app, "ds-title", target, EditKind::Text(128), name.clone(), "Theme name", cx)))
    } else {
        let hover = hsla(p.panel_2, 0.8);
        let n2 = name.clone();
        any(div().id("ds-title").flex().items_center().gap(s(8.0)).px(s(8.0)).py(s(4.0)).rounded(s(8.0)).cursor_text().hover(move |st| st.bg(hover)).max_w(s(320.0))
            .child(text(name.clone(), 16.0, FontWeight::BOLD, p.text).truncate())
            .when(dirty, |d| d.child(div().flex_none().size(s(7.0)).rounded(s(4.0)).bg(p.warn)))
            .when(built_in, |d| d.child(ui::tag("Built-in", &p)))
            .on_click(cx.listener(move |this, _, window, cx| {
                let target = if this.studio.ds().doc.built_in { EditTarget::DsSaveAs } else { EditTarget::DsRename };
                let init = if target == EditTarget::DsSaveAs { format!("{n2} Copy") } else { n2.clone() };
                super::begin_edit(this, target, EditKind::Text(128), init, window, cx);
            })))
    };
    let file_menu_open = app.studio.ds_menu == Some("file");
    let mut file_btn = div().relative().child(button("ds-file", "File", Some("chevron-down"), Kind::Normal, &p, cx.listener(|this, _, _, cx| {
        this.studio.ds_menu = if this.studio.ds_menu == Some("file") { None } else { Some("file") };
        cx.notify();
    })));
    if file_menu_open {
        let items: Vec<MenuItem> = vec![
            ("Save As…".into(), Box::new(|this, window, cx| { let n = this.studio.ds().theme().map(|t| format!("{} Copy", t.name)).unwrap_or_default(); super::begin_edit(this, EditTarget::DsSaveAs, EditKind::Text(128), n, window, cx); })),
            ("Revert to saved".into(), Box::new(|this, _, _| { let ds = this.studio.ds(); let r = ds.doc.discard_changes(); if let Err(e) = r { ds.status = e.0; } ds.touch(); })),
            (String::new(), Box::new(|_, _, _| {})),
            ("Import package / JSON…".into(), Box::new(|this, _, cx| super::pick_file(this, "Import a sensor theme", cx, |app, path| app.studio.ds().import(&path)))),
            ("Export package (.onitheme)…".into(), Box::new(|this, _, cx| { let n = this.studio.ds().theme().map(|t| t.id.clone()).unwrap_or_default(); super::pick_save(this, &format!("{n}.onitheme"), cx, |app, path| app.studio.ds().export(&path)); })),
            ("Export JSON…".into(), Box::new(|this, _, cx| { let n = this.studio.ds().theme().map(|t| t.id.clone()).unwrap_or_default(); super::pick_save(this, &format!("{n}.json"), cx, |app, path| app.studio.ds().export(&path)); })),
            (String::new(), Box::new(|_, _, _| {})),
            ("Duplicate theme".into(), Box::new(|this, _, _| { let ds = this.studio.ds(); let n = ds.theme().map(|t| format!("{} Copy", t.name)).unwrap_or_default(); let r = ds.doc.duplicate_theme(&n); if let Err(e) = r { ds.status = e.0; } else { ds.status = "Duplicated".into(); } ds.touch(); })),
        ];
        let mut items = items;
        // Built-in layouts are read-only: no delete entry (Save As / Duplicate make an editable copy).
        if !built_in { items.push(("Delete theme".into(), Box::new(|this, _, _| this.studio.ds().delete_theme()))); }
        file_btn = file_btn.child(menu(app, "ds-file-menu", items, 230.0, cx));
    }
    any(panel(&p).flex_row().items_center().p(s(10.0)).gap(s(8.0))
        .child(icon("studio", 17.0, p.accent_hi))
        .child(title)
        .child(div().flex_1())
        .child(button("ds-save", if built_in { "Save Copy" } else { "Save" }, Some("check"), Kind::Primary, &p, cx.listener(|this, _, _, cx| { this.studio.ds().save(); cx.notify(); })))
        .child(file_btn)
        .child(button("ds-bg", "Background", Some("image"), Kind::Deep, &p, cx.listener(|this, _, _, cx| {
            super::pick_file(this, "Background photo, GIF or video", cx, |app, path| {
                let animated = matches!(path.extension().and_then(|e| e.to_str()).map(|e| e.to_lowercase()).as_deref(), Some("gif" | "mp4" | "m4v" | "mov" | "mkv" | "webm" | "avi"));
                if animated { app.studio.ds().set_media_background(&path) } else { app.studio.ds().import_background(&path) }
            });
        })))
        .child(div().w(s(6.0)))
        .child(preset_select)
        .child(mode_select)
        .child(tool(app, "ds-undo", "undo", false, can_undo, cx, |this, _, _| this.studio.ds().undo()))
        .child(tool(app, "ds-redo", "redo", false, can_redo, cx, |this, _, _| this.studio.ds().redo())))
}

// ------------------------------------------------------------------ left toolbox

fn left_panel(app: &mut OniApp, w: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let tabs = ["Sensors", "Widgets", "Layers", "Layouts", "Parts"];
    let active = app.studio.ds_left_tab;
    let tab_row = div().flex().gap(s(3.0)).p(s(3.0)).rounded(s(10.0)).bg(hsla(p.bg, 0.6)).children(tabs.iter().enumerate().map(|(i, t)| {
        let sel = i == active;
        let hover = hsla(p.panel_2, 0.9);
        div().id(SharedString::from(format!("ds-ltab-{i}"))).flex_1().flex().items_center().justify_center().h(s(28.0)).rounded(s(7.0)).cursor_pointer()
            .text_size(s(11.5)).font_weight(FontWeight::SEMIBOLD)
            .when(sel, |d| d.bg(hsla(p.accent, 0.9)).text_color(p.on_accent))
            .when(!sel, |d| d.text_color(p.muted).hover(move |st| st.bg(hover)))
            .child(*t)
            .on_click(cx.listener(move |this, _, _, cx| { this.studio.ds_left_tab = i; cx.notify(); }))
    }));
    let body = match active {
        0 => sensors_tab(app, cx),
        1 => widgets_tab(app, cx),
        2 => layers_tab(app, cx),
        3 => layouts_tab(app, cx),
        _ => components_tab(app, cx),
    };
    any(panel(&p).w(s(w)).flex_none().p(s(12.0)).gap(s(10.0)).child(tab_row).child(body))
}

#[allow(clippy::too_many_arguments)] // one row widget: id, two text lines, icon, state, click
fn list_item(app: &OniApp, id: String, title: String, sub: String, icon_name: &'static str, selected: bool, cx: &mut Context<OniApp>, f: impl Fn(&mut OniApp, &mut Window, &mut Context<OniApp>) + 'static) -> gpui::Stateful<gpui::Div> {
    let p = app.palette;
    let hover = hsla(p.panel_2, 0.9);
    div().id(SharedString::from(id)).flex().items_center().gap(s(10.0)).p(s(7.0)).rounded(s(9.0)).cursor_pointer()
        .when(selected, |d| d.bg(hsla(p.accent, 0.18)).border_1().border_color(hsla(p.accent, 0.5)))
        .when(!selected, |d| d.hover(move |st| st.bg(hover)))
        .child(div().flex_none().size(s(30.0)).rounded(s(8.0)).bg(hsla(p.panel_2, 0.9)).border_1().border_color(hsla(p.border_soft, 1.0)).flex().items_center().justify_center().child(icon(icon_name, 15.0, p.accent_hi)))
        .child(div().flex().flex_col().min_w_0().flex_1().child(text(title, 12.5, FontWeight::SEMIBOLD, p.text).truncate()).child(text(sub, 11.0, FontWeight::NORMAL, p.muted).truncate()))
        .on_click(cx.listener(move |this, _, window, cx| { f(this, window, cx); cx.notify(); }))
}

/// A widget or component dragged from the palette onto the canvas.
#[derive(Clone)]
pub struct PaletteDrag { pub widget: Option<&'static str>, pub component: Option<&'static str>, pub label: SharedString }

/// The chip that follows the pointer while dragging from the palette.
struct DragChip { label: SharedString, bg: Hsla, fg: Hsla, border: Hsla }

impl gpui::Render for DragChip {
    fn render(&mut self, _: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
        div().px(s(10.0)).py(s(6.0)).rounded(s(8.0)).bg(self.bg).border_1().border_color(self.border).text_color(self.fg).text_size(s(12.5)).font_weight(FontWeight::SEMIBOLD).opacity(0.92).child(self.label.clone())
    }
}

fn draggable(app: &OniApp, item: gpui::Stateful<gpui::Div>, payload: PaletteDrag) -> gpui::Stateful<gpui::Div> {
    let p = app.palette;
    let (bg, fg, border): (Hsla, Hsla, Hsla) = (hsla(p.panel_2, 0.97), p.text.into(), p.accent_hi.into());
    item.on_drag(payload, move |d, _, _, cx| cx.new(|_| DragChip { label: d.label.clone(), bg, fg, border }))
}

fn search_box(app: &OniApp, id: &str, target: EditTarget, value: &str, placeholder: &str, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    any(row().gap(s(6.0)).child(icon("search", 14.0, p.faint)).child(edit_box(app, id, target, EditKind::Search, value.to_string(), placeholder, cx)))
}

fn widgets_tab(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let q = app.studio.ds_widget_query.to_lowercase();
    let mut kinds: Vec<&str> = ELEMENT_TYPES.to_vec();
    kinds.sort_by_key(|k| friendly_element_name(k));
    let items: Vec<_> = kinds.into_iter().filter(|k| q.is_empty() || friendly_element_name(k).to_lowercase().contains(&q) || k.contains(&q)).map(|k| {
        let item = list_item(app, format!("ds-w-{k}"), friendly_element_name(k).to_string(), element_hint(k).to_string(), element_icon(k), false, cx, move |this, _, _| this.studio.ds().add_widget(k, None));
        draggable(app, item, PaletteDrag { widget: Some(k), component: None, label: friendly_element_name(k).into() })
    }).collect();
    any(div().flex().flex_col().gap(s(6.0))
        .child(caption("WIDGETS", &p))
        .child(text("Click a widget to add it, or drag it straight onto the LCD canvas.", 11.5, FontWeight::NORMAL, p.muted))
        .child(search_box(app, "ds-wsearch", EditTarget::DsWidgetSearch, &app.studio.ds_widget_query.clone(), "Search widgets…", cx))
        .child(div().id("ds-wlist").flex().flex_col().gap(s(2.0)).max_h(s(560.0)).overflow_y_scroll().children(items)))
}

fn sensors_tab(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let q = app.studio.ds_sensor_query.to_lowercase();
    let cat = SENSOR_CATEGORIES[app.studio.ds_sensor_category];
    let live = app.studio.host.live_values();
    let bound = app.studio.ds().primary().map(|e| e.sensor_binding.clone()).unwrap_or_default();
    let mut bindings: Vec<(String, String)> = SUPPORTED_SENSOR_BINDINGS.iter().map(|(b, _)| (b.to_string(), friendly_sensor(b).to_string())).collect();
    for (qid, name) in app.studio.host.provider_sensors() { bindings.push((qid, format!("★ {name}"))); }
    let items: Vec<_> = bindings.into_iter()
        .filter(|(b, n)| (cat == "All" || sensor_category(b) == cat) && (q.is_empty() || n.to_lowercase().contains(&q) || b.contains(&q)))
        .map(|(b, n)| {
            use oni_themes::sensor::SensorSource;
            let r = live.resolve(&b);
            let value = r.value.map(|v| match v.as_f64() { Some(f) => format!("{f:.1}"), None => match v { oni_themes::sensor::SensorScalar::Text(t) => t, other => format!("{other:?}") } }).unwrap_or_else(|| "unavailable".into());
            let b2 = b.clone();
            list_item(app, format!("ds-s-{b}"), if n.is_empty() { b.clone() } else { n }, format!("{b} · {value}"), "thermo", bound == b, cx, move |this, _, _| {
                let ds = this.studio.ds();
                if ds.primary().is_some() { ds.set_field("sensor_binding", Value::String(b2.clone())); } else { ds.status = "Select a widget to bind the sensor to".into(); }
            })
        }).collect();
    let cats: Vec<String> = SENSOR_CATEGORIES.iter().map(|c| c.to_string()).collect();
    let cat_select = app.select("ds-scat", cat, cats, None, cx, |this, i, _| this.studio.ds_sensor_category = i);
    any(div().flex().flex_col().gap(s(6.0))
        .child(caption("SENSORS", &p))
        .child(text("Click a sensor to bind it to the selected widget.", 11.5, FontWeight::NORMAL, p.muted))
        .child(search_box(app, "ds-ssearch", EditTarget::DsSensorSearch, &app.studio.ds_sensor_query.clone(), "Search CPU, GPU, FPS…", cx))
        .child(cat_select)
        .child(div().id("ds-slist").flex().flex_col().gap(s(2.0)).max_h(s(520.0)).overflow_y_scroll().children(items)))
}

fn layers_tab(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let selection = app.studio.ds().selection.clone();
    let layers: Vec<(String, String, String, bool, bool, String)> = app.studio.ds().layers().iter().map(|e| (e.id.clone(), e.name.clone(), e.r#type.clone(), e.visible, e.locked, e.group_id.clone())).collect();
    let editing = app.studio.edit.as_ref().and_then(|e| match &e.target { EditTarget::DsLayerName(id) => Some(id.clone()), _ => None });
    let rows: Vec<AnyElement> = layers.into_iter().map(|(id, name, kind, visible, locked, group)| {
        let sel = selection.contains(&id);
        let hover = hsla(p.panel_2, 0.9);
        let (i1, i2, i3, i4) = (id.clone(), id.clone(), id.clone(), id.clone());
        let name_el = if editing.as_deref() == Some(id.as_str()) {
            any(edit_box(app, &format!("ln-{id}"), EditTarget::DsLayerName(id.clone()), EditKind::Text(128), name.clone(), "", cx))
        } else {
            any(div().flex().flex_col().min_w_0().flex_1()
                .child(text(name.clone(), 12.5, FontWeight::MEDIUM, if visible { Hsla::from(p.text) } else { hsla(p.muted, 0.7) }).truncate())
                .child(text(format!("{}{}", friendly_element_name(&kind), if group.is_empty() { String::new() } else { format!(" · group {group}") }), 10.5, FontWeight::NORMAL, p.faint).truncate()))
        };
        let n2 = name.clone();
        any(div().id(SharedString::from(format!("ds-l-{id}"))).flex().items_center().gap(s(6.0)).px(s(6.0)).py(s(5.0)).rounded(s(8.0)).cursor_pointer()
            .when(sel, |d| d.bg(hsla(p.accent, 0.2)).border_1().border_color(hsla(p.accent, 0.55)))
            .when(!sel, |d| d.hover(move |st| st.bg(hover)))
            .child(div().id(SharedString::from(format!("ds-lv-{id}"))).flex_none().size(s(24.0)).rounded(s(6.0)).flex().items_center().justify_center().cursor_pointer()
                .child(icon(if visible { "dot" } else { "minus" }, 13.0, if visible { Hsla::from(p.accent_hi) } else { hsla(p.muted, 0.6) }))
                .on_click(cx.listener(move |this, _, _, cx| { this.studio.ds().toggle_flag("visible", Some(vec![i1.clone()])); cx.stop_propagation(); cx.notify(); })))
            .child(name_el)
            .child(div().id(SharedString::from(format!("ds-lk-{id}"))).flex_none().px(s(6.0)).h(s(22.0)).rounded(s(6.0)).flex().items_center().cursor_pointer()
                .text_size(s(10.5)).text_color(if locked { Hsla::from(p.warn) } else { hsla(p.muted, 0.55) }).child(if locked { "Locked" } else { "Lock" })
                .on_click(cx.listener(move |this, _, _, cx| { this.studio.ds().toggle_flag("locked", Some(vec![i2.clone()])); cx.stop_propagation(); cx.notify(); })))
            .on_click(cx.listener(move |this, ev: &gpui::ClickEvent, window, cx| {
                let shift = ev.modifiers().shift || ev.modifiers().control;
                if ev.click_count() >= 2 {
                    super::begin_edit(this, EditTarget::DsLayerName(i3.clone()), EditKind::Text(128), n2.clone(), window, cx);
                    return;
                }
                let ds = this.studio.ds();
                if shift { ds.toggle_selected(&i4) } else { ds.selection = vec![i4.clone()]; ds.touch(); }
                cx.notify();
            })))
    }).collect();
    let empty = rows.is_empty();
    let align_open = app.studio.ds_menu == Some("align");
    let mut align_btn = div().relative().w_full().child(button("ds-align", "Auto Place / Align", Some("grid"), Kind::Deep, &p, cx.listener(|this, _, _, cx| {
        this.studio.ds_menu = if this.studio.ds_menu == Some("align") { None } else { Some("align") };
        cx.notify();
    })).w_full());
    if align_open {
        let op = |label: &str, op: &'static str| -> MenuItem { (label.to_string(), Box::new(move |this: &mut OniApp, _: &mut Window, _: &mut Context<OniApp>| this.studio.ds().align(op))) };
        let items: Vec<MenuItem> = vec![
            ("Auto Place Selected".into(), Box::new(|this, _, _| this.studio.ds().smart_align(true))),
            ("Preview Smart Alignment".into(), Box::new(|this, _, _| this.studio.ds().smart_align(false))),
            (String::new(), Box::new(|_, _, _| {})),
            ("§BASIC ALIGN / DISTRIBUTE".into(), Box::new(|_, _, _| {})),
            op("Align left", "left"), op("Align centers", "hcenter"), op("Align right", "right"),
            op("Align top", "top"), op("Align middle", "vcenter"), op("Align bottom", "bottom"),
            op("Center on canvas H", "center_h"), op("Center on canvas V", "center_v"),
            op("Distribute horizontally", "distribute_h"), op("Distribute vertically", "distribute_v"),
            (String::new(), Box::new(|_, _, _| {})),
            ("§TARGET-RELATIVE".into(), Box::new(|_, _, _| {})),
            ("Use selected as target".into(), Box::new(|this, _, _| { let ds = this.studio.ds(); ds.alignment_target = ds.selection.last().cloned(); ds.status = "Alignment target set".into(); ds.touch(); })),
            op("Center in target", "center_in_target"), op("Center in target H", "center_in_target_h"), op("Center in target V", "center_in_target_v"),
            op("Align to target left", "align_to_target_left"), op("Align to target right", "align_to_target_right"),
            op("Align to target top", "align_to_target_top"), op("Align to target bottom", "align_to_target_bottom"),
            ("Clear target".into(), Box::new(|this, _, _| { let ds = this.studio.ds(); ds.alignment_target = None; ds.touch(); })),
        ];
        align_btn = align_btn.child(menu(app, "ds-align-menu", items, 250.0, cx));
    }
    any(div().flex().flex_col().gap(s(8.0))
        .child(row().child(caption("LAYERS", &p)).child(div().flex_1()).child(text("front ↑", 10.5, FontWeight::NORMAL, p.faint)))
        .child(div().id("ds-layers").flex().flex_col().gap(s(2.0)).min_h(s(120.0)).max_h(s(330.0)).overflow_y_scroll().p(s(4.0)).rounded(s(10.0)).bg(hsla(p.bg, 0.55)).border_1().border_color(hsla(p.border_soft, 1.0))
            .children(rows).when(empty, |d| d.child(div().py(s(30.0)).flex().justify_center().child(text("No layers yet", 12.0, FontWeight::NORMAL, p.faint)))))
        .child(row().gap(s(4.0))
            .child(mini(app, "ds-copy", "Copy", cx, |this, _, _| this.studio.ds().copy_selected()))
            .child(mini(app, "ds-paste", "Paste", cx, |this, _, _| this.studio.ds().paste()))
            .child(mini(app, "ds-del", "Delete", cx, |this, _, _| this.studio.ds().delete_selected())))
        .child(row().gap(s(4.0))
            .child(mini(app, "ds-front", "Front", cx, |this, _, _| this.studio.ds().reorder("front")))
            .child(mini(app, "ds-fwd", "Forward", cx, |this, _, _| this.studio.ds().reorder("forward")))
            .child(mini(app, "ds-bwd", "Backward", cx, |this, _, _| this.studio.ds().reorder("backward")))
            .child(mini(app, "ds-back", "Back", cx, |this, _, _| this.studio.ds().reorder("back"))))
        .child(row().gap(s(4.0))
            .child(mini(app, "ds-show", "Show / Hide", cx, |this, _, _| this.studio.ds().toggle_flag("visible", None)))
            .child(mini(app, "ds-lock", "Lock / Unlock", cx, |this, _, _| this.studio.ds().toggle_flag("locked", None))))
        .child(row().gap(s(4.0))
            .child(mini(app, "ds-group", "Group", cx, |this, _, _| this.studio.ds().group_selected()))
            .child(mini(app, "ds-ungroup", "Ungroup", cx, |this, _, _| this.studio.ds().ungroup_selected())))
        .child(align_btn))
}

fn layouts_tab(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let current = app.studio.ds().theme().map(|t| t.id.clone()).unwrap_or_default();
    let built_in = app.studio.ds().doc.built_in;
    let mut themes: Vec<(String, String, String, bool)> = Vec::new();
    {
        let ds = app.studio.ds();
        for t in ds.doc.store.list_builtin() { themes.push((t.theme.id.clone(), t.theme.name.clone(), format!("{}×{} · built-in", t.theme.canvas.width, t.theme.canvas.height), true)); }
        for t in ds.doc.store.list_user() { themes.push((t.theme.id.clone(), t.theme.name.clone(), format!("{}×{} · yours", t.theme.canvas.width, t.theme.canvas.height), false)); }
    }
    let items: Vec<_> = themes.into_iter().map(|(id, name, sub, _b)| {
        let sel = id == current;
        let id2 = id.clone();
        list_item(app, format!("ds-t-{id}"), name, sub, "themes", sel, cx, move |this, _, _| { if this.studio.ds().theme().map(|t| t.id.as_str()) != Some(id2.as_str()) { this.studio.ds().open(&id2); } })
    }).collect();
    any(div().flex().flex_col().gap(s(8.0))
        .child(caption("LAYOUTS", &p))
        .child(text("Built-in and saved themes. Click one to open it.", 11.5, FontWeight::NORMAL, p.muted))
        .child(div().id("ds-tlist").flex().flex_col().gap(s(2.0)).max_h(s(470.0)).overflow_y_scroll().children(items))
        .child(if built_in {
            // Built-in layouts: only Duplicate (Python hides rename/delete for shipped themes).
            any(div().flex().flex_col().gap(s(4.0))
                .child(row().gap(s(4.0)).child(mini(app, "ds-t-dup", "Duplicate", cx, |this, _, _| { let ds = this.studio.ds(); let n = ds.theme().map(|t| format!("{} Copy", t.name)).unwrap_or_default(); ds.save_as(&n); })))
                .child(text("Built-in layout: duplicate it to rename or delete.", 10.5, FontWeight::NORMAL, p.faint)))
        } else {
            any(row().gap(s(4.0))
                .child(mini(app, "ds-t-rename", "Rename", cx, |this, window, cx| {
                    let n = this.studio.ds().theme().map(|t| t.name.clone()).unwrap_or_default();
                    if this.studio.ds().doc.built_in { this.studio.ds().status = "Built-in themes can't be renamed; use Save As".into(); } else { super::begin_edit(this, EditTarget::DsRename, EditKind::Text(128), n, window, cx); }
                }))
                .child(mini(app, "ds-t-dup", "Duplicate", cx, |this, _, _| { let ds = this.studio.ds(); let n = ds.theme().map(|t| format!("{} Copy", t.name)).unwrap_or_default(); ds.save_as(&n); }))
                .child(mini(app, "ds-t-del", "Delete", cx, |this, _, _| { if this.studio.ds().doc.built_in { this.studio.ds().status = "Built-in themes can't be deleted".into(); } else { this.studio.ds().delete_theme(); } })))
        }))
}

fn components_tab(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let items: Vec<_> = COMPONENTS.iter().map(|c| {
        let key = c.key;
        let item = list_item(app, format!("ds-c-{key}"), c.name.to_string(), c.description.to_string(), "layers", false, cx, move |this, _, _| this.studio.ds().add_component(key));
        draggable(app, item, PaletteDrag { widget: None, component: Some(key), label: c.name.into() })
    }).collect();
    any(div().flex().flex_col().gap(s(6.0))
        .child(caption("COMPONENTS", &p))
        .child(text("Ready-made sensor blocks. Click or drag onto the canvas; they arrive grouped and fully editable.", 11.5, FontWeight::NORMAL, p.muted))
        .child(div().id("ds-clist").flex().flex_col().gap(s(2.0)).max_h(s(560.0)).overflow_y_scroll().children(items)))
}

// ------------------------------------------------------------------ canvas

fn canvas_panel(app: &mut OniApp, image: std::sync::Arc<gpui::RenderImage>, w: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let cell = app.studio.ds_canvas.clone();
    let (paint, status, sel_text, zoom, grid, snap, guides, grid_size, render_ms, autosave) = {
        let ds = app.studio.ds();
        let design = ds.design_size();
        let boxes: Vec<_> = ds.layers().iter().filter(|e| e.visible).map(|e| (DisplayStudioEditor::rect_of(e), e.locked)).collect();
        let selected: Vec<_> = ds.selection.iter().filter_map(|id| ds.element(id)).map(DisplayStudioEditor::rect_of).collect();
        let handles = match ds.selection.as_slice() { [one] => ds.element(one).filter(|e| !e.locked).map(DisplayStudioEditor::rect_of), _ => None };
        let target = ds.alignment_target.as_ref().and_then(|t| ds.element(t)).map(DisplayStudioEditor::rect_of);
        let sel_text = match ds.selection.len() {
            0 => "No selection".to_string(),
            1 => ds.primary().map(|e| format!("{} · {:.0}, {:.0} · {:.0} × {:.0}", e.name, e.x, e.y, e.width, e.height)).unwrap_or_default(),
            n => format!("{n} selected"),
        };
        let paint = CanvasPaint {
            design, zoom: ds.zoom, pan: ds.pan, image: Some(image), grid: ds.grid.then_some(ds.grid_size), boxes, selected, handles,
            guides: ds.guides.clone(), marquee: ds.marquee(), target, rotate: ds.rotatable(),
        };
        (paint, ds.status.clone(), sel_text, ds.zoom, ds.grid, ds.snap, ds.show_guides, ds.grid_size, ds.render_ms, ds.seconds_since_autosave())
    };
    let design = paint.design;
    let canvas_h = ((w - 28.0) as f64 * design.1 / design.0 * zoom.min(1.0) + 2.0 * super::canvas::MARGIN).clamp(260.0, 620.0) as f32;
    let (c1, c2, c3, c4, c5) = (cell.clone(), cell.clone(), cell.clone(), cell.clone(), cell.clone());
    let drop_border: Hsla = p.accent_hi.into();
    let ctx_menu = app.studio.ds_context.map(|at| canvas_context_menu(app, at, cx));
    let area = div().id("ds-canvas").relative().w_full().h(s(canvas_h)).rounded(s(10.0)).overflow_hidden().bg(p.tint(0x0a0614)).border_1().border_color(hsla(p.border_soft, 1.0))
        .cursor_crosshair()
        .child(paint_canvas(paint, cell, p))
        .drag_over::<PaletteDrag>(move |st, _, _, _| st.border_2().border_color(drop_border))
        .on_drop(cx.listener(move |this, d: &PaletteDrag, window, cx| {
            let pos = window.mouse_position();
            let ds = this.studio.ds();
            if let Some((pt, _)) = to_design(&c4, pos, ds.design_size(), ds.zoom, ds.pan) {
                let (w, h) = ds.design_size();
                let at = (pt.0.clamp(0.0, w).round(), pt.1.clamp(0.0, h).round());
                if let Some(k) = d.widget { ds.add_widget(k, Some(at)); } else if let Some(k) = d.component { ds.add_component_at(k, Some(at)); }
            }
            cx.notify();
        }))
        .on_mouse_down(MouseButton::Right, cx.listener(move |this, ev: &MouseDownEvent, _, cx| {
            super::finish_edit(this, cx);
            this.studio.ds_menu = None;
            let ds = this.studio.ds();
            if let Some((pt, _)) = to_design(&c5, ev.position, ds.design_size(), ds.zoom, ds.pan) {
                match ds.hit(pt) {
                    Some(id) if !ds.selection.contains(&id) => ds.select_only(&id),
                    Some(_) => {}
                    None => ds.clear_selection(),
                }
            }
            this.studio.ds_context = Some(ev.position);
            cx.stop_propagation();
            cx.notify();
        }))
        .on_mouse_down(MouseButton::Left, cx.listener(move |this, ev: &MouseDownEvent, window, cx| {
            super::finish_edit(this, cx);
            this.studio.ds_menu = None;
            this.studio.ds_context = None;
            this.studio.color_popup = None;
            if let Some(f) = &this.studio.focus { window.focus(f, cx); }
            let ds = this.studio.ds();
            if let Some((pt, view)) = to_design(&c1, ev.position, ds.design_size(), ds.zoom, ds.pan) {
                ds.mouse_down(pt, &view, ev.modifiers.shift || ev.modifiers.control);
            }
            cx.stop_propagation();
            cx.notify();
        }))
        .on_mouse_move(cx.listener(move |this, ev: &MouseMoveEvent, _, cx| {
            let Some(ds) = this.studio.ds.as_mut() else { return };
            if !ds.dragging() { return; }
            if ev.pressed_button != Some(MouseButton::Left) { ds.mouse_up(); cx.notify(); return; }
            if let Some((pt, view)) = to_design(&c2, ev.position, ds.design_size(), ds.zoom, ds.pan) { ds.mouse_move(pt, &view, ev.modifiers.alt); }
            cx.notify();
        }))
        .on_mouse_up(MouseButton::Left, cx.listener(|this, _: &MouseUpEvent, _, cx| { if let Some(ds) = this.studio.ds.as_mut() { ds.mouse_up(); } cx.notify(); }))
        .on_mouse_up_out(MouseButton::Left, cx.listener(|this, _: &MouseUpEvent, _, cx| { if let Some(ds) = this.studio.ds.as_mut() { ds.mouse_up(); } cx.notify(); }))
        .on_scroll(cx.listener(move |this, ev: &ScrollEvent, _, cx| {
            let ds = this.studio.ds();
            let d = ev.delta.pixel_delta(px(20.0));
            if ev.modifiers.control {
                let factor = if f32::from(d.y) > 0.0 { 1.1 } else { 1.0 / 1.1 };
                ds.zoom = (ds.zoom * factor).clamp(0.25, 8.0);
            } else if ds.zoom > 1.0 {
                ds.pan.0 += f32::from(d.x) as f64;
                ds.pan.1 += f32::from(d.y) as f64;
            } else { return; }
            let _ = &c3;
            ds.touch();
            cx.notify();
        }));
    let header = row().child(caption("LCD CANVAS", &p)).child(text(sel_text, 12.0, FontWeight::NORMAL, p.muted).truncate()).child(div().flex_1())
        .child(ui::checkbox("ds-grid", "Grid", grid, &p, cx.listener(|this, _, _, cx| { let ds = this.studio.ds(); ds.grid = !ds.grid; ds.touch(); cx.notify(); })))
        .child(ui::checkbox("ds-snap", "Snap", snap, &p, cx.listener(|this, _, _, cx| { let ds = this.studio.ds(); ds.snap = !ds.snap; ds.touch(); cx.notify(); })))
        .child(ui::checkbox("ds-guides", "Guides", guides, &p, cx.listener(|this, _, _, cx| { let ds = this.studio.ds(); ds.show_guides = !ds.show_guides; ds.touch(); cx.notify(); })))
        .child(div().w(s(128.0)).child(number(app, "ds-gridsize", EditTarget::DsGridSize, EditKind::Int(2.0, 200.0), grid_size, 5.0, 0, cx)));
    let footer = row()
        .child(text(status, 12.0, FontWeight::NORMAL, p.muted).truncate().flex_1())
        .child(text(format!("render {render_ms:.1} ms · autosave {}", if autosave < 60 { format!("{autosave}s ago") } else { format!("{}m ago", autosave / 60) }), 11.0, FontWeight::NORMAL, p.faint))
        .child(tool(app, "ds-zout", "zoom-out", false, true, cx, |this, _, _| { let ds = this.studio.ds(); ds.zoom = (ds.zoom / 1.25).max(0.25); ds.touch(); }))
        .child(div().w(s(46.0)).flex().justify_center().child(text(format!("{:.0}%", zoom * 100.0), 12.5, FontWeight::SEMIBOLD, p.text)))
        .child(tool(app, "ds-zin", "zoom-in", false, true, cx, |this, _, _| { let ds = this.studio.ds(); ds.zoom = (ds.zoom * 1.25).min(8.0); ds.touch(); }))
        .child(button("ds-fit", "Fit", None, Kind::Normal, &p, cx.listener(|this, _, _, cx| { let ds = this.studio.ds(); ds.zoom = 1.0; ds.pan = (0.0, 0.0); ds.touch(); cx.notify(); })));
    any(panel(&p).w(s(w)).flex_none().p(s(14.0)).gap(s(10.0)).child(header).child(area.children(ctx_menu)).child(footer))
}

/// Right-click on the canvas: the usual edit commands for the element(s) under the pointer.
fn canvas_context_menu(app: &mut OniApp, at: gpui::Point<gpui::Pixels>, cx: &mut Context<OniApp>) -> AnyElement {
    let ds = app.studio.ds();
    let n = ds.selection.len();
    let first = ds.primary().map(|e| (e.locked, e.visible, e.rotation));
    let mut items: Vec<MenuItem> = Vec::new();
    if n > 0 {
        let (locked, _visible, rotation) = first.unwrap_or((false, true, 0.0));
        items.push((if n == 1 { "§ELEMENT".into() } else { format!("§{n} ELEMENTS") }, Box::new(|_, _, _| {})));
        items.push(("Copy".into(), Box::new(|this, _, _| this.studio.ds().copy_selected())));
        items.push(("Cut".into(), Box::new(|this, _, _| { let ds = this.studio.ds(); ds.copy_selected(); ds.delete_selected(); })));
        items.push(("Paste".into(), Box::new(|this, _, _| this.studio.ds().paste())));
        items.push(("Duplicate".into(), Box::new(|this, _, _| this.studio.ds().duplicate_selected())));
        items.push(("Delete".into(), Box::new(|this, _, _| this.studio.ds().delete_selected())));
        items.push((String::new(), Box::new(|_, _, _| {})));
        items.push(("Bring to front".into(), Box::new(|this, _, _| this.studio.ds().reorder("front"))));
        items.push(("Bring forward".into(), Box::new(|this, _, _| this.studio.ds().reorder("forward"))));
        items.push(("Send backward".into(), Box::new(|this, _, _| this.studio.ds().reorder("backward"))));
        items.push(("Send to back".into(), Box::new(|this, _, _| this.studio.ds().reorder("back"))));
        items.push((String::new(), Box::new(|_, _, _| {})));
        if n > 1 { items.push(("Group".into(), Box::new(|this, _, _| this.studio.ds().group_selected()))); }
        items.push(("Ungroup".into(), Box::new(|this, _, _| this.studio.ds().ungroup_selected())));
        items.push((if locked { "Unlock".into() } else { "Lock".into() }, Box::new(|this, _, _| this.studio.ds().toggle_flag("locked", None))));
        items.push(("Hide".into(), Box::new(|this, _, _| this.studio.ds().toggle_flag("visible", None))));
        if rotation != 0.0 { items.push(("Reset rotation".into(), Box::new(|this, _, _| this.studio.ds().set_field("rotation", Value::from(0.0))))); }
    } else {
        items.push(("§CANVAS".into(), Box::new(|_, _, _| {})));
        items.push(("Paste".into(), Box::new(|this, _, _| this.studio.ds().paste())));
        items.push(("Select all".into(), Box::new(|this, _, _| this.studio.ds().select_all())));
        items.push(("Fit to view".into(), Box::new(|this, _, _| { let ds = this.studio.ds(); ds.zoom = 1.0; ds.pan = (0.0, 0.0); ds.touch(); })));
    }
    context_menu(app, "ds-ctx", items, at, 210.0, cx)
}

// ------------------------------------------------------------------ inspector

const GROUPS: [(&str, &[&str]); 8] = [
    ("Geometry", &["name", "x", "y", "width", "height", "rotation", "opacity", "visible", "locked", "z_index", "group_id"]),
    ("Typography", &["text", "font_family", "font_size", "font_weight", "italic", "alignment", "vertical_alignment", "letter_spacing", "text_color", "padding", "text_outline_color", "text_outline_width", "time_format", "date_format"]),
    ("Appearance", &["foreground_color", "background_color", "fill_gradient", "border_color", "border_width", "corner_radius", "shadow", "shadow_color", "shadow_offset_x", "shadow_offset_y", "shadow_blur", "glow", "glow_color", "glow_strength"]),
    ("Animation", &["animation", "animation_duration"]),
    ("Sensor", &["sensor_binding", "unit", "decimal_precision", "prefix", "suffix", "unavailable_text", "minimum", "maximum", "warning_threshold", "critical_threshold", "value_color", "warning_color", "critical_color"]),
    ("Gauge / Bar", &["thickness", "start_angle", "end_angle", "direction", "track_color"]),
    ("Graph", &["history_duration", "line_width", "fill", "fill_color", "smoothing", "automatic_scale", "scale_min", "scale_max"]),
    ("Image", &["asset", "image_fit", "crop"]),
];

fn field_label(f: &str) -> &'static str {
    match f {
        "name" => "Name", "x" => "X", "y" => "Y", "width" => "Width", "height" => "Height", "rotation" => "Rotation", "opacity" => "Opacity",
        "visible" => "Visible", "locked" => "Locked", "z_index" => "Layer order", "group_id" => "Group", "text" => "Text", "font_family" => "Font",
        "font_size" => "Font size", "font_weight" => "Weight", "italic" => "Italic", "alignment" => "Alignment", "vertical_alignment" => "Vertical align",
        "letter_spacing" => "Letter spacing", "text_color" => "Text color", "padding" => "Padding", "text_outline_color" => "Outline color",
        "text_outline_width" => "Outline width", "time_format" => "Time format", "date_format" => "Date format", "foreground_color" => "Foreground",
        "background_color" => "Background", "fill_gradient" => "Gradient colors", "border_color" => "Border color", "border_width" => "Border width",
        "corner_radius" => "Corner radius", "shadow" => "Shadow", "shadow_color" => "Shadow color", "shadow_offset_x" => "Shadow X",
        "shadow_offset_y" => "Shadow Y", "shadow_blur" => "Shadow blur", "glow" => "Glow", "glow_color" => "Glow color", "glow_strength" => "Glow strength",
        "animation" => "Animation", "animation_duration" => "Duration", "sensor_binding" => "Sensor", "unit" => "Unit", "decimal_precision" => "Decimals",
        "prefix" => "Prefix", "suffix" => "Suffix", "unavailable_text" => "Unavailable text", "minimum" => "Minimum", "maximum" => "Maximum",
        "warning_threshold" => "Warning threshold", "critical_threshold" => "Critical threshold", "value_color" => "Value color",
        "warning_color" => "Warning color", "critical_color" => "Critical color", "thickness" => "Thickness", "start_angle" => "Start angle",
        "end_angle" => "End angle", "direction" => "Direction", "track_color" => "Track color", "history_duration" => "History seconds",
        "line_width" => "Line width", "fill" => "Fill", "fill_color" => "Fill color", "smoothing" => "Smoothing", "automatic_scale" => "Auto scale",
        "scale_min" => "Scale min", "scale_max" => "Scale max", "asset" => "Image file", "image_fit" => "Image fit", "crop" => "Crop", _ => "",
    }
}

fn choice_options(f: &str) -> Option<&'static [(&'static str, &'static str)]> {
    Some(match f {
        "alignment" => &[("Left", "left"), ("Center", "center"), ("Right", "right")],
        "vertical_alignment" => &[("Top", "top"), ("Middle", "middle"), ("Bottom", "bottom")],
        "animation" => &[("None", "none"), ("Smooth", "smooth"), ("Fade", "fade"), ("Pulse", "pulse")],
        "direction" => &[("Clockwise", "clockwise"), ("Counterclockwise", "counterclockwise"), ("Left to right", "left_to_right"), ("Right to left", "right_to_left"), ("Bottom to top", "bottom_to_top"), ("Top to bottom", "top_to_bottom")],
        "image_fit" => &[("Contain", "contain"), ("Cover", "cover"), ("Stretch", "stretch"), ("Center", "center")],
        "font_family" => &[("Segoe UI", "Segoe UI"), ("Inter", "Inter"), ("Bahnschrift", "Bahnschrift"), ("Consolas", "Consolas"), ("Arial", "Arial"), ("Verdana", "Verdana"), ("Tahoma", "Tahoma")],
        _ => return None,
    })
}

fn num_kind(f: &str) -> (EditKind, f64, usize) {
    match f {
        "x" | "y" => (EditKind::Float(-8192.0, 8192.0), 1.0, 1),
        "width" | "height" => (EditKind::Float(1.0, 8192.0), 1.0, 1),
        "rotation" => (EditKind::Float(-3600.0, 3600.0), 5.0, 1),
        "opacity" => (EditKind::Float(0.0, 1.0), 0.05, 2),
        "z_index" => (EditKind::Int(-1_000_000.0, 1_000_000.0), 1.0, 0),
        "font_size" => (EditKind::Float(1.0, 512.0), 1.0, 1),
        "font_weight" => (EditKind::Int(100.0, 900.0), 100.0, 0),
        "letter_spacing" => (EditKind::Float(-50.0, 100.0), 0.5, 1),
        "padding" | "border_width" | "text_outline_width" | "shadow_blur" | "glow_strength" | "line_width" => (EditKind::Float(0.0, 1000.0), 1.0, 1),
        "corner_radius" => (EditKind::Float(0.0, 4096.0), 1.0, 1),
        "shadow_offset_x" | "shadow_offset_y" => (EditKind::Float(-100.0, 100.0), 1.0, 1),
        "animation_duration" => (EditKind::Float(0.05, 10.0), 0.05, 2),
        "decimal_precision" => (EditKind::Int(0.0, 8.0), 1.0, 0),
        "minimum" | "maximum" | "scale_min" | "scale_max" => (EditKind::Float(-1e6, 1e6), 1.0, 2),
        "thickness" => (EditKind::Float(1.0, 1000.0), 1.0, 1),
        "start_angle" | "end_angle" => (EditKind::Float(-3600.0, 3600.0), 5.0, 1),
        "history_duration" => (EditKind::Float(1.0, 86400.0), 5.0, 0),
        _ => (EditKind::Float(-1e6, 1e6), 1.0, 2),
    }
}

fn is_color(f: &str) -> bool { f.ends_with("_color") || f == "foreground_color" }

fn field_control(app: &mut OniApp, f: &'static str, v: &Value, cx: &mut Context<OniApp>) -> AnyElement {
    let target = EditTarget::DsField(f.to_string());
    let id = format!("dsf-{f}");
    if let Some(opts) = choice_options(f) {
        let cur = v.as_str().unwrap_or("");
        let label = opts.iter().find(|o| o.1 == cur).map(|o| o.0.to_string()).unwrap_or_else(|| cur.to_string());
        let names: Vec<String> = opts.iter().map(|o| o.0.to_string()).collect();
        return app.select(&id, &label, names, None, cx, move |this, i, _| this.studio.ds().set_field(f, Value::from(opts[i].1)));
    }
    if f == "sensor_binding" {
        let cur = v.as_str().unwrap_or("").to_string();
        let mut items: Vec<(String, String)> = SUPPORTED_SENSOR_BINDINGS.iter().map(|(b, _)| (b.to_string(), format!("{}  ({b})", friendly_sensor(b)))).collect();
        for (q, n) in app.studio.host.provider_sensors() { items.push((q, format!("★ {n}"))); }
        if !cur.is_empty() && !items.iter().any(|i| i.0 == cur) { items.push((cur.clone(), format!("★ {}", cur.split(':').next_back().unwrap_or(&cur)))); }
        let label = items.iter().find(|i| i.0 == cur).map(|i| i.1.clone()).unwrap_or_else(|| "—".into());
        let names: Vec<String> = items.iter().map(|i| i.1.clone()).collect();
        let keys: Vec<String> = items.into_iter().map(|i| i.0).collect();
        return app.select(&id, &label, names, None, cx, move |this, i, _| this.studio.ds().set_field("sensor_binding", Value::String(keys[i].clone())));
    }
    match v {
        Value::Bool(b) => {
            let on = *b;
            any(ui::switch(SharedString::from(id), "", on, &app.palette, cx.listener(move |this, _, _, cx| { this.studio.ds().set_field(f, Value::Bool(!on)); cx.notify(); })))
        }
        Value::Number(n) => { let (kind, step, dec) = num_kind(f); number(app, &id, target, kind, n.as_f64().unwrap_or(0.0), step, dec, cx) }
        Value::Null if f.ends_with("_threshold") => edit_box(app, &id, target, EditKind::OptFloat, String::new(), "off", cx),
        Value::Array(items) if f == "fill_gradient" => {
            let t: Vec<String> = items.iter().filter_map(|x| x.as_str().map(String::from)).collect();
            edit_box(app, &id, target, EditKind::ColorList, t.join(", "), "#071522, #163A5C", cx)
        }
        Value::Array(items) if f == "crop" => {
            let t: Vec<String> = items.iter().map(|x| x.to_string()).collect();
            any(text(if t.is_empty() { "none".into() } else { t.join(", ") }, 12.0, FontWeight::NORMAL, app.palette.muted))
        }
        Value::String(sv) if is_color(f) => color(app, &id, target, sv, cx),
        Value::String(sv) if f == "asset" => {
            let name = sv.rsplit('/').next().unwrap_or("").to_string();
            let p = app.palette;
            any(row().flex_1().child(text(if name.is_empty() { "(none)".into() } else { name }, 12.0, FontWeight::NORMAL, p.muted).truncate().flex_1())
                .child(button("dsf-asset-pick", "Choose…", None, Kind::Normal, &p, cx.listener(|this, _, _, cx| {
                    super::pick_file(this, "Choose an image", cx, |app, path| {
                        let ds = app.studio.ds();
                        match ds.doc.add_resource_file(&path, false) { Ok(r) => ds.set_field("asset", Value::String(r)), Err(e) => ds.status = e.0 }
                    });
                }))))
        }
        Value::String(sv) => edit_box(app, &id, target, EditKind::Text(400), sv.clone(), "", cx),
        _ => edit_box(app, &id, target, EditKind::Text(400), v.to_string(), "", cx),
    }
}

fn inspector(app: &mut OniApp, w: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let primary = app.studio.ds().primary().cloned();
    let count = app.studio.ds().selection.len();
    let mut body = div().flex().flex_col().gap(s(6.0));
    match &primary {
        Some(e) => {
            let allowed = applicable_element_fields(&e.r#type).unwrap_or_default();
            body = body.child(row().child(div().flex_none().size(s(30.0)).rounded(s(8.0)).bg(hsla(p.accent, 0.18)).flex().items_center().justify_center().child(icon(element_icon(&e.r#type), 15.0, p.accent_hi)))
                .child(div().flex().flex_col().min_w_0().child(text(e.name.clone(), 14.0, FontWeight::SEMIBOLD, p.text).truncate())
                    .child(text(if count > 1 { format!("{} · {count} selected (editing the last one)", friendly_element_name(&e.r#type)) } else { friendly_element_name(&e.r#type).to_string() }, 11.0, FontWeight::NORMAL, p.muted))));
            for (title, fields) in GROUPS {
                let visible: Vec<&'static str> = fields.iter().copied().filter(|f| allowed.contains(f)).collect();
                if visible.is_empty() { continue; }
                let open = app.studio.ds_open_sections.contains(&title);
                body = body.child(section(app, "ds", title, open, cx, |this, t| {
                    let o = &mut this.studio.ds_open_sections;
                    if let Some(i) = o.iter().position(|x| *x == t) { o.remove(i); } else { o.push(t); }
                }));
                if open {
                    let mut rows = div().flex().flex_col().gap(s(4.0)).px(s(4.0)).pb(s(6.0));
                    for f in visible {
                        let v = e.field_value(f);
                        let control = field_control(app, f, &v, cx);
                        rows = rows.child(field_row(field_label(f), control, &p));
                    }
                    body = body.child(rows);
                }
            }
        }
        None => {
            body = body.child(div().flex().flex_col().gap(s(6.0)).p(s(10.0)).rounded(s(10.0)).bg(hsla(p.panel_2, 0.5)).border_1().border_color(hsla(p.border_soft, 1.0))
                .child(text("Select an element", 13.5, FontWeight::SEMIBOLD, p.text))
                .child(text("Click a widget on the canvas or in Layers to edit it. Drag to move, use the handles to resize, arrow keys nudge (Shift ×10), Alt drags without snapping.", 11.5, FontWeight::NORMAL, p.muted)));
        }
    }
    body = body.child(background_group(app, cx)).child(apply_group(app, cx));
    any(panel(&p).w(s(w)).flex_none().p(s(12.0)).gap(s(8.0))
        .child(row().child(icon("sliders", 15.0, p.accent_hi)).child(text("Inspector", 14.0, FontWeight::SEMIBOLD, p.text)))
        .child(div().id("ds-insp").flex().flex_col().max_h(s(720.0)).overflow_y_scroll().pr(s(4.0)).child(body)))
}

fn background_group(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let Some(t) = app.studio.ds().theme().cloned() else { return any(div()) };
    let fits = ["cover", "contain", "stretch", "center", "native"];
    let fit_names: Vec<String> = fits.iter().map(|f| f.to_string()).collect();
    let fit = app.select("dsb-fit", &t.background_fit, fit_names, None, cx, move |this, i, _| this.studio.ds().set_theme_field("background_fit", Value::from(fits[i])));
    let opacity = number(app, "dsb-op", EditTarget::DsTheme("background_opacity".into()), EditKind::Float(0.0, 1.0), t.background_opacity, 0.05, 2, cx);
    let grad = edit_box(app, "dsb-grad", EditTarget::DsTheme("background_gradient".into()), EditKind::ColorList, t.background_gradient.join(", "), "#071522, #163A5C", cx);
    let bgc = color(app, "dsb-color", EditTarget::DsTheme("background_color".into()), &t.background_color, cx);
    let locked = t.background_locked;
    let media = if t.background_media.is_empty() { "No media".to_string() } else { t.background_media.rsplit('/').next().unwrap_or("").to_string() };
    let has_media = !t.background_media.is_empty();
    let looping = t.background_media_loop;
    let missing = app.studio.ds().doc.missing_media();
    let open = app.studio.ds_open_sections.contains(&"Background");
    let mut g = div().flex().flex_col().gap(s(4.0)).mt(s(8.0))
        .child(section(app, "ds", "Background", open, cx, |this, t| { let o = &mut this.studio.ds_open_sections; if let Some(i) = o.iter().position(|x| *x == t) { o.remove(i); } else { o.push(t); } }));
    if open {
        g = g.child(div().flex().flex_col().gap(s(4.0)).px(s(4.0)).pb(s(6.0))
            .child(field_row("Color", bgc, &p))
            .child(field_row("Fit", fit, &p))
            .child(field_row("Opacity", opacity, &p))
            .child(field_row("Gradient", grad, &p))
            .child(field_row("Lock", ui::switch("dsb-lock", "", locked, &p, cx.listener(move |this, _, _, cx| { this.studio.ds().set_theme_field("background_locked", Value::Bool(!locked)); cx.notify(); })), &p))
            .child(field_row("Media", text(if missing.is_empty() { media } else { missing.clone() }, 12.0, FontWeight::NORMAL, if missing.is_empty() { Hsla::from(p.muted) } else { Hsla::from(p.warn) }).truncate(), &p))
            .when(has_media, |d| d.child(field_row("Loop", ui::switch("dsb-loop", "", looping, &p, cx.listener(move |this, _, _, cx| { this.studio.ds().set_theme_field("background_media_loop", Value::Bool(!looping)); cx.notify(); })), &p)))
            .child(row().gap(s(4.0))
                .child(mini(app, "dsb-choose", "Photo / GIF / Video…", cx, |this, _, cx| super::pick_file(this, "Background media", cx, |app, path| app.studio.ds().set_media_background(&path))))
                .when(!missing.is_empty(), |d| d.child(mini(app, "dsb-relink", "Relink", cx, |this, _, cx| super::pick_file(this, "Relink media", cx, |app, path| { let ds = app.studio.ds(); let r = ds.doc.relink_media(&path); if let Err(e) = r { ds.status = e.0; } ds.touch(); }))))
                .when(has_media, |d| d.child(mini(app, "dsb-remove", "Remove", cx, |this, _, _| this.studio.ds().clear_media_background())))));
    }
    any(g)
}

fn apply_group(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let names: Vec<String> = TARGETS.iter().map(|t| t.0.to_string()).collect();
    let cur = names[app.studio.ds_target].clone();
    let target = app.select("dsa-target", &cur, names, None, cx, |this, i, _| this.studio.ds_target = i);
    let fps_names: Vec<String> = FPS.iter().map(|f| format!("{f} FPS")).collect();
    let fps_cur = format!("{} FPS", app.studio.ds_fps);
    let fps = app.select("dsa-fps", &fps_cur, fps_names, None, cx, |this, i, _| this.studio.ds_fps = FPS[i]);
    let theme_id = app.studio.ds().theme().map(|t| t.id.clone()).unwrap_or_default();
    let active: Vec<String> = TARGETS[2].1.iter().filter(|d| app.studio.host.active_theme(d).as_deref() == Some(theme_id.as_str())).map(|d| if *d == "0416:5408" { "9.16\"".to_string() } else { "6.86\"".to_string() }).collect();
    any(card(&p).mt(s(10.0)).gap(s(6.0))
        .child(row().child(icon("upload", 14.0, p.accent_hi)).child(text("Apply to LCD", 13.0, FontWeight::SEMIBOLD, p.text)))
        .child(field_row("Target", target, &p))
        .child(field_row("Refresh", fps, &p))
        .child(button("dsa-apply", "Apply to Display", Some("check"), Kind::Primary, &p, cx.listener(|this, _, _, cx| { apply(this); cx.notify(); })).w_full())
        .child(text(if active.is_empty() { "Not active".to_string() } else { format!("Active on {}", active.join(" and ")) }, 11.5, FontWeight::NORMAL, p.muted)))
}

