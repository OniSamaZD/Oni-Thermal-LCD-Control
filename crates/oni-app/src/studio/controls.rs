//! Inspector controls shared by both studios: labelled rows, inline-editable value boxes (numbers, text,
//! colours), steppers, a colour swatch with a preset popover, and collapsible sections.

use gpui::{AnyElement, Context, FontWeight, Hsla, IntoElement, SharedString, Window, anchored, deferred, div, point, prelude::*, px, rgba};
use serde_json::Value;

use super::{EditKind, EditTarget, InlineEdit, parse_hex};
use crate::app::OniApp;
use crate::palette::Palette;
use crate::ui::{hsla, icon, s, text};

/// Preset swatches for the colour popover (neutral, ONI accents, status colours).
pub const SWATCHES: [&str; 24] = [
    "#FFFFFF", "#D8E6FF", "#9FB3C8", "#5D6B7A", "#1B2230", "#000000",
    "#32B7E8", "#45D0FF", "#5FF2FF", "#7CC8FF", "#3B82F6", "#164B67",
    "#8B5CF6", "#A855F7", "#C45BFF", "#FF5FC0", "#E879F9", "#24124A",
    "#22C55E", "#A3E635", "#FFD36E", "#FFC04D", "#FB923C", "#FF4D6A",
];

pub fn swatch_color(hex: &str) -> Hsla {
    match parse_hex(hex) {
        Some((r, g, b, a)) => gpui::Rgba { r, g, b, a }.into(),
        None => gpui::transparent_black(),
    }
}

/// "Label  [control]" row of the inspector.
pub fn field_row(label: &str, control: impl IntoElement, p: &Palette) -> gpui::Div {
    div().flex().items_center().gap(s(8.0)).min_h(s(32.0))
        .child(text(label.to_string(), 12.0, FontWeight::NORMAL, p.muted).w(s(104.0)).flex_none().truncate())
        .child(div().flex_1().min_w_0().flex().items_center().gap(s(6.0)).child(control))
}

/// Collapsible inspector section header; returns (header, open).
pub fn section(app: &OniApp, id: &str, title: &'static str, open: bool, cx: &mut Context<OniApp>, toggle: impl Fn(&mut OniApp, &'static str) + 'static) -> gpui::Stateful<gpui::Div> {
    let p = app.palette;
    let hover = hsla(p.border, 0.6);
    div().id(SharedString::from(format!("sec-{id}-{title}"))).flex().items_center().gap(s(8.0)).h(s(30.0)).px(s(8.0)).rounded(s(8.0)).cursor_pointer()
        .bg(hsla(p.panel_2, if open { 0.75 } else { 0.4 })).hover(move |st| st.bg(hover))
        .child(icon(if open { "chevron-down" } else { "chevron-right" }, 13.0, p.muted))
        .child(text(title, 12.5, FontWeight::SEMIBOLD, p.text))
        .on_click(cx.listener(move |this, _, _, cx| { toggle(this, title); cx.notify(); }))
}

fn editing<'a>(app: &'a OniApp, target: &EditTarget) -> Option<&'a InlineEdit> { app.studio.edit.as_ref().filter(|e| &e.target == target) }

/// A value box: shows `shown`; click to type (Enter applies, Esc cancels, clicking elsewhere applies).
pub fn edit_box(app: &OniApp, id: &str, target: EditTarget, kind: EditKind, shown: String, placeholder: &str, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let active = editing(app, &target);
    let (label, color, caret) = match active {
        Some(e) => (e.buffer.clone(), Hsla::from(p.text), true),
        None if shown.is_empty() => (placeholder.to_string(), Hsla::from(p.faint), false),
        None => (shown.clone(), Hsla::from(p.text), false),
    };
    let border: Hsla = if caret { p.accent.into() } else { hsla(p.border, 1.0) };
    let start = shown;
    div().id(SharedString::from(format!("edit-{id}"))).flex_1().min_w_0().flex().items_center().h(s(30.0)).px(s(9.0)).rounded(s(7.0))
        .border_1().border_color(border).bg(hsla(p.bg, 0.75)).cursor_text().overflow_hidden()
        .child(div().text_size(s(12.5)).text_color(color).truncate().child(label))
        .when(caret, |d| d.child(div().flex_none().w(px(1.5)).h(s(15.0)).ml(px(1.0)).bg(p.accent_hi)))
        .on_click(cx.listener(move |this, _, window, cx| {
            super::begin_edit(this, target.clone(), kind, start.clone(), window, cx);
        }))
        .into_any_element()
}

fn fmt_num(v: f64, decimals: usize) -> String {
    if decimals == 0 { format!("{}", v.round() as i64) } else { let t = format!("{v:.decimals$}"); t.trim_end_matches('0').trim_end_matches('.').to_string() }
}

/// Number with − / + steppers and typed entry.
#[allow(clippy::too_many_arguments)]
pub fn number(app: &OniApp, id: &str, target: EditTarget, kind: EditKind, value: f64, step: f64, decimals: usize, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let (lo, hi) = match kind { EditKind::Int(a, b) | EditKind::Float(a, b) => (a, b), _ => (f64::MIN, f64::MAX) };
    let stepper = |sid: &str, name: &'static str, delta: f64, cx: &mut Context<OniApp>| {
        let target = target.clone();
        let hover = hsla(p.border, 0.9);
        div().id(SharedString::from(format!("{id}-{sid}"))).flex_none().size(s(26.0)).rounded(s(7.0)).flex().items_center().justify_center()
            .border_1().border_color(hsla(p.border_soft, 1.0)).bg(hsla(p.panel_2, 0.8)).cursor_pointer().hover(move |st| st.bg(hover))
            .child(icon(name, 12.0, p.muted))
            .on_click(cx.listener(move |this, _, _, cx| {
                let v = ((value + delta).clamp(lo, hi) * 1000.0).round() / 1000.0;
                let v = if matches!(kind, EditKind::Int(..)) { Value::from(v.round() as i64) } else { serde_json::json!(v) };
                super::commit_value(this, &target, v, cx);
                cx.notify();
            }))
    };
    let minus = stepper("dec", "minus", -step, cx);
    let plus = stepper("inc", "plus", step, cx);
    div().flex().flex_1().min_w_0().items_center().gap(s(4.0))
        .child(minus)
        .child(edit_box(app, id, target.clone(), kind, fmt_num(value, decimals), "", cx))
        .child(plus)
        .into_any_element()
}

/// Colour: swatch (opens presets) + hex box.
pub fn color(app: &OniApp, id: &str, target: EditTarget, value: &str, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let open = app.studio.color_popup.as_deref() == Some(id);
    let pid = id.to_string();
    let swatch = div().id(SharedString::from(format!("sw-{id}"))).flex_none().size(s(28.0)).rounded(s(7.0)).border_1().border_color(hsla(p.border, 1.0)).cursor_pointer()
        .bg(rgba(0x2a2a3aff)).overflow_hidden()
        .child(div().size_full().bg(swatch_color(value)))
        .on_click(cx.listener(move |this, _, _, cx| { this.studio.color_popup = if this.studio.color_popup.as_deref() == Some(pid.as_str()) { None } else { Some(pid.clone()) }; cx.notify(); }));
    let mut root = div().relative().flex().flex_1().min_w_0().items_center().gap(s(6.0)).child(swatch)
        .child(edit_box(app, id, target.clone(), EditKind::Color, value.to_string(), "none", cx));
    if open {
        let cells = SWATCHES.iter().map(|hex| {
            let target = target.clone();
            let hex_s = hex.to_string();
            let selected = value.eq_ignore_ascii_case(hex);
            div().id(SharedString::from(format!("swp-{id}-{hex}"))).size(s(22.0)).rounded(s(6.0)).cursor_pointer()
                .border_1().border_color(if selected { Hsla::from(p.accent_hi) } else { hsla(p.border_soft, 1.0) })
                .bg(swatch_color(hex))
                .on_click(cx.listener(move |this, _, _, cx| { this.studio.color_popup = None; super::commit_value(this, &target, Value::String(hex_s.clone()), cx); cx.notify(); }))
        });
        let menu = div().id(SharedString::from(format!("swm-{id}"))).occlude().p(s(8.0)).rounded(s(10.0)).border_1().border_color(p.border).bg(p.panel_2)
            .shadow(vec![gpui::BoxShadow { color: hsla(p.bg, 0.8), offset: point(px(0.), s(8.0)), blur_radius: s(22.0), spread_radius: px(0.), inset: false }])
            .flex().flex_col().gap(s(6.0))
            .child(text("Presets", 11.0, FontWeight::BOLD, p.faint))
            .child(div().w(s(6.0 * 22.0 + 5.0 * 5.0)).flex().flex_wrap().gap(s(5.0)).children(cells))
            .child(text("Type a hex value (#RRGGBB or #RRGGBBAA) in the box.", 11.0, FontWeight::NORMAL, p.muted).w(s(157.0)));
        root = root.child(deferred(anchored().child(div().pt(s(34.0)).child(menu))).with_priority(12));
    }
    root.into_any_element()
}

/// Small square tool button with an optional "active" state.
pub fn tool(app: &OniApp, id: &str, name: &str, active: bool, enabled: bool, cx: &mut Context<OniApp>, f: impl Fn(&mut OniApp, &mut Window, &mut Context<OniApp>) + 'static) -> gpui::Stateful<gpui::Div> {
    let p = app.palette;
    let hover = hsla(p.border, 0.9);
    let fg: Hsla = if !enabled { hsla(p.muted, 0.45) } else if active { p.on_accent.into() } else { p.text.into() };
    div().id(SharedString::from(id.to_string())).flex().flex_none().items_center().justify_center().size(s(30.0)).rounded(s(8.0))
        .border_1().border_color(if active { Hsla::from(p.accent_hi) } else { Hsla::from(p.border) })
        .bg(if active { Hsla::from(p.accent) } else { hsla(p.panel_2, 0.9) })
        .when(enabled, |d| d.cursor_pointer().hover(move |st| st.bg(hover)))
        .child(icon(name, 15.0, fg))
        .when(enabled, |d| d.on_click(cx.listener(move |this, _, window, cx| { f(this, window, cx); cx.notify(); })))
}

/// Compact text button (layer actions, align menu entries).
pub fn mini(app: &OniApp, id: &str, label: &str, cx: &mut Context<OniApp>, f: impl Fn(&mut OniApp, &mut Window, &mut Context<OniApp>) + 'static) -> gpui::Stateful<gpui::Div> {
    let p = app.palette;
    let hover = hsla(p.border, 0.9);
    div().id(SharedString::from(id.to_string())).flex().flex_1().items_center().justify_center().h(s(28.0)).px(s(8.0)).rounded(s(7.0))
        .border_1().border_color(hsla(p.border_soft, 1.0)).bg(hsla(p.panel_2, 0.8)).cursor_pointer().hover(move |st| st.bg(hover))
        .text_size(s(12.0)).font_weight(FontWeight::MEDIUM).text_color(p.text).child(label.to_string())
        .on_click(cx.listener(move |this, _, window, cx| { f(this, window, cx); cx.notify(); }))
}

/// Popup menu anchored under a trigger.
/// A menu entry: label and what it does.
pub type MenuItem = (String, Box<dyn Fn(&mut OniApp, &mut Window, &mut Context<OniApp>)>);

pub fn menu(app: &OniApp, id: &str, items: Vec<MenuItem>, width: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let list = menu_list(app, id, items, width, cx);
    deferred(anchored().child(div().pt(s(36.0)).child(list))).with_priority(11).into_any_element()
}

/// Right-click menu at a window position (closes on any click outside it).
pub fn context_menu(app: &OniApp, id: &str, items: Vec<MenuItem>, at: gpui::Point<gpui::Pixels>, width: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let list = menu_list(app, id, items, width, cx)
        .on_mouse_down_out(cx.listener(|this, _, _, cx| { this.studio.ds_context = None; cx.notify(); }));
    deferred(anchored().position(at).snap_to_window_with_margin(px(8.0)).child(list)).with_priority(12).into_any_element()
}

fn menu_list(app: &OniApp, id: &str, items: Vec<MenuItem>, width: f32, cx: &mut Context<OniApp>) -> gpui::Stateful<gpui::Div> {
    let p = app.palette;
    let rows = items.into_iter().enumerate().map(|(i, (label, f))| {
        let hover = hsla(p.border, 0.9);
        if label.is_empty() {
            return div().id(SharedString::from(format!("{id}-sep-{i}"))).h(px(1.0)).my(s(4.0)).bg(hsla(p.border_soft, 1.0));
        }
        let header = label.starts_with('§');
        let shown = label.trim_start_matches('§').to_string();
        let mut row = div().id(SharedString::from(format!("{id}-{i}"))).px(s(10.0)).py(s(7.0)).rounded(s(7.0)).text_size(s(if header { 10.5 } else { 12.5 }));
        if header {
            row = row.text_color(p.faint).font_weight(FontWeight::BOLD).child(shown);
        } else {
            let f = std::rc::Rc::new(f);
            row = row.text_color(p.text).cursor_pointer().hover(move |st| st.bg(hover)).child(shown)
                .on_click(cx.listener(move |this, _, window, cx| { this.studio.ds_menu = None; this.studio.ds_context = None; this.studio.s2_menu = false; f(this, window, cx); cx.notify(); }));
        }
        row
    });
    div().id(SharedString::from(format!("{id}-menu"))).occlude().p(s(5.0)).rounded(s(10.0)).border_1().border_color(p.border).bg(p.panel_2)
        .shadow(vec![gpui::BoxShadow { color: hsla(p.bg, 0.85), offset: point(px(0.), s(10.0)), blur_radius: s(28.0), spread_radius: px(0.), inset: false }])
        .w(s(width)).max_h(s(460.0)).overflow_y_scroll().flex().flex_col().children(rows)
}
