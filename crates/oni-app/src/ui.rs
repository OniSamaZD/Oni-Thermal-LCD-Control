//! Small shared building blocks (sizes are reference pixels of the 1672 × 941 design, scaled with the window).

use std::cell::Cell;

use gpui::{AnyElement, App, BoxShadow, ClickEvent, Div, FontWeight, Hsla, IntoElement, Pixels, Rgba, SharedString, Stateful, Window, div, linear_color_stop, linear_gradient, point, prelude::*, px, svg};

use crate::icons;
use crate::palette::Palette;

thread_local! { static SCALE: Cell<f32> = const { Cell::new(1.0) }; }

pub fn set_scale(v: f32) { SCALE.with(|s| s.set(v)) }
pub fn scale() -> f32 { SCALE.with(|s| s.get()) }
/// Reference pixels → window pixels.
pub fn s(v: f32) -> Pixels { px((v * scale()).round()) }

pub fn hsla(c: Rgba, a: f32) -> Hsla { Palette::alpha(c, a) }

pub fn text(t: impl Into<SharedString>, size: f32, weight: FontWeight, color: impl Into<Hsla>) -> Div {
    div().text_size(s(size)).font_weight(weight).text_color(color.into()).child(t.into())
}

pub fn icon(name: &str, size: f32, color: impl Into<Hsla>) -> gpui::Svg { svg().path(icons::path(name)).size(s(size)).flex_none().text_color(color.into()) }

/// Section caption ("MEDIA", "OUTPUT"…).
pub fn caption(t: &str, p: &Palette) -> Div { text(t.to_string(), 11.0, FontWeight::BOLD, p.faint) }

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Kind { Normal, Primary, Deep, Danger, Flat }

/// Buttons share one look per kind (celButton / celPrimary / celDeep / celDanger / celFlat).
pub fn button(id: impl Into<SharedString>, label: &str, icon_name: Option<&str>, kind: Kind, p: &Palette, on_click: impl Fn(&ClickEvent, &mut Window, &mut App) + 'static) -> Stateful<Div> {
    let (bg, border, fg): (Hsla, Hsla, Hsla) = match kind {
        Kind::Primary => (p.accent.into(), p.accent_hi.into(), p.on_accent.into()),
        Kind::Deep => (hsla(p.deep, 0.95), hsla(p.accent, 0.55), gpui::white()),
        Kind::Danger => (hsla(p.bad, 0.16), hsla(p.bad, 0.55), p.bad.into()),
        Kind::Flat => (gpui::transparent_black(), gpui::transparent_black(), p.muted.into()),
        Kind::Normal => (hsla(p.panel_2, 0.9), hsla(p.border, 1.0), p.text.into()),
    };
    let hover_bg: Hsla = match kind { Kind::Primary => p.accent_2.into(), Kind::Danger => hsla(p.bad, 0.26), Kind::Flat => hsla(p.panel_2, 0.8), _ => hsla(p.border, 0.9) };
    let mut b = div()
        .id(id.into())
        .flex().flex_none().items_center().justify_center().gap(s(7.0))
        .h(s(34.0)).px(s(kind_pad(kind)))
        .rounded(s(9.0)).border_1().border_color(border).bg(bg)
        .text_size(s(13.0)).font_weight(FontWeight::SEMIBOLD).text_color(fg)
        .cursor_pointer()
        .hover(move |st| st.bg(hover_bg))
        .active(|st| st.opacity(0.85))
        .on_click(on_click);
    if kind == Kind::Primary {
        b = b.bg(linear_gradient(90.0, linear_color_stop(p.accent, 0.0), linear_color_stop(p.accent_2, 1.0)))
            .shadow(vec![BoxShadow { color: hsla(p.accent, 0.35), offset: point(px(0.), s(4.0)), blur_radius: s(14.0), spread_radius: px(0.), inset: false }]);
    }
    if let Some(name) = icon_name {
        b = b.child(icon(name, 15.0, fg));
    }
    if !label.is_empty() { b = b.child(label.to_string()); }
    b
}

fn kind_pad(k: Kind) -> f32 { if k == Kind::Flat { 8.0 } else { 14.0 } }

/// Square icon button (zoom, move, rotate…).
pub fn icon_button(id: impl Into<SharedString>, name: &str, tip_size: f32, p: &Palette, on_click: impl Fn(&ClickEvent, &mut Window, &mut App) + 'static) -> Stateful<Div> {
    let hover: Hsla = hsla(p.border, 0.9);
    div().id(id.into()).flex().flex_none().items_center().justify_center().size(s(tip_size)).rounded(s(8.0))
        .border_1().border_color(p.border).bg(hsla(p.panel_2, 0.9)).cursor_pointer().hover(move |st| st.bg(hover)).active(|st| st.opacity(0.8))
        .child(icon(name, 15.0, p.text)).on_click(on_click)
}

/// Rounded panel (celPanel).
pub fn panel(p: &Palette) -> Div {
    div().flex().flex_col().rounded(s(16.0)).border_1().border_color(hsla(p.border, 0.85))
        .bg(linear_gradient(180.0, linear_color_stop(hsla(p.panel, 0.96), 0.0), linear_color_stop(hsla(p.bg, 0.92), 1.0)))
        .p(s(18.0)).gap(s(12.0))
}

/// Inner card (celCard).
pub fn card(p: &Palette) -> Div {
    div().flex().flex_col().rounded(s(12.0)).border_1().border_color(hsla(p.border_soft, 1.0)).bg(hsla(p.panel_2, 0.55)).p(s(14.0)).gap(s(8.0))
}

/// Panel header: icon, title, flexible space, actions.
pub fn section_header(title: &str, icon_name: &str, p: &Palette, actions: Vec<AnyElement>) -> Div {
    div().flex().items_center().gap(s(10.0))
        .child(icon(icon_name, 17.0, p.accent_hi))
        .child(text(title.to_string(), 17.0, FontWeight::SEMIBOLD, p.text))
        .child(div().flex_1())
        .children(actions)
}

/// Text link in a header ("Hardware Monitor", "View all").
pub fn link(id: impl Into<SharedString>, label: &str, p: &Palette, on_click: impl Fn(&ClickEvent, &mut Window, &mut App) + 'static) -> Stateful<Div> {
    let hi = p.accent_hi;
    div().id(id.into()).text_size(s(13.0)).font_weight(FontWeight::SEMIBOLD).text_color(p.accent_hi).cursor_pointer().hover(move |st| st.text_color(gpui::white()).underline()).child(label.to_string()).on_click(on_click).text_color(hi)
}

/// Segmented chips (Photo / Video / GIF, output modes, fit modes).
pub fn chip(id: impl Into<SharedString>, label: &str, selected: bool, p: &Palette, on_click: impl Fn(&ClickEvent, &mut Window, &mut App) + 'static) -> Stateful<Div> {
    let hover = hsla(p.border, 0.8);
    let base = div().id(id.into()).flex().flex_1().items_center().justify_center().h(s(30.0)).px(s(10.0)).rounded(s(8.0)).text_size(s(12.5)).font_weight(FontWeight::SEMIBOLD).cursor_pointer().child(label.to_string()).on_click(on_click);
    if selected {
        base.bg(linear_gradient(90.0, linear_color_stop(p.accent, 0.0), linear_color_stop(p.accent_2, 1.0))).text_color(p.on_accent)
    } else {
        base.bg(hsla(p.panel_2, 0.7)).border_1().border_color(hsla(p.border_soft, 1.0)).text_color(p.muted).hover(move |st| st.bg(hover))
    }
}

/// Small pill tag ("1 FPS", "Photo", "ACTIVE").
pub fn tag(label: &str, p: &Palette) -> Div {
    div().flex_none().px(s(8.0)).py(s(3.0)).rounded(s(6.0)).bg(hsla(p.panel_2, 0.9)).border_1().border_color(hsla(p.border_soft, 1.0)).text_size(s(11.0)).text_color(p.text).child(label.to_string())
}

/// On/off switch with a label.
pub fn switch(id: impl Into<SharedString>, label: &str, on: bool, p: &Palette, on_click: impl Fn(&ClickEvent, &mut Window, &mut App) + 'static) -> Stateful<Div> {
    let track: Hsla = if on { p.accent.into() } else { hsla(p.border, 1.0) };
    div().id(id.into()).flex().items_center().gap(s(10.0)).py(s(5.0)).cursor_pointer().on_click(on_click)
        .child(div().flex_none().w(s(36.0)).h(s(20.0)).rounded(s(10.0)).bg(track).p(s(2.0)).flex().when(on, |d| d.justify_end())
            .child(div().size(s(16.0)).rounded(s(8.0)).bg(gpui::white())))
        .child(text(label.to_string(), 13.0, FontWeight::NORMAL, p.text))
}

/// Check box row (Python QCheckBox in Settings).
pub fn checkbox(id: impl Into<SharedString>, label: &str, on: bool, p: &Palette, on_click: impl Fn(&ClickEvent, &mut Window, &mut App) + 'static) -> Stateful<Div> {
    let border: Hsla = if on { p.accent.into() } else { hsla(p.border, 1.0) };
    div().id(id.into()).flex().items_center().gap(s(10.0)).py(s(4.0)).cursor_pointer().on_click(on_click)
        .child(div().flex_none().size(s(18.0)).rounded(s(5.0)).border_1().border_color(border).flex().items_center().justify_center()
            .when(on, |d| d.bg(linear_gradient(135.0, linear_color_stop(p.accent, 0.0), linear_color_stop(p.accent_2, 1.0))).child(icon("check", 13.0, p.on_accent))))
        .child(text(label.to_string(), 13.0, FontWeight::NORMAL, p.text))
}

/// Text-field look (search boxes); `value` empty shows the placeholder.
pub fn field(placeholder: &str, value: &str, icon_name: Option<&str>, p: &Palette) -> Div {
    let mut d = div().flex().items_center().gap(s(8.0)).h(s(36.0)).px(s(12.0)).rounded(s(9.0)).border_1().border_color(hsla(p.border, 1.0)).bg(hsla(p.bg, 0.7));
    if let Some(i) = icon_name { d = d.child(icon(i, 15.0, p.faint)); }
    if value.is_empty() { d.child(text(placeholder.to_string(), 13.0, FontWeight::NORMAL, p.faint)) } else { d.child(text(value.to_string(), 13.0, FontWeight::NORMAL, p.text)) }
}

/// Placeholder for empty lists.
pub fn empty_state(title: &str, body: &str, p: &Palette, action: Option<AnyElement>) -> Div {
    div().flex().flex_col().items_center().justify_center().gap(s(8.0)).py(s(36.0))
        .child(text(title.to_string(), 16.0, FontWeight::SEMIBOLD, p.text))
        .child(text(body.to_string(), 13.0, FontWeight::NORMAL, p.muted))
        .children(action)
}

/// Mini history line under a metric.
pub fn sparkline(values: &[f32], color: Rgba, height: f32) -> impl IntoElement {
    let values: Vec<f32> = values.to_vec();
    let h = s(height);
    gpui::canvas(|_, _, _| {}, move |bounds, _, window, _| {
        if values.len() < 2 { return; }
        let (mn, mx) = values.iter().fold((f32::MAX, f32::MIN), |(a, b), &v| (a.min(v), b.max(v)));
        let span = (mx - mn).max(1e-3);
        let w = bounds.size.width / (values.len() - 1) as f32;
        let mut path = gpui::PathBuilder::stroke(px(1.6));
        for (i, v) in values.iter().enumerate() {
            let pt = point(bounds.origin.x + w * i as f32, bounds.origin.y + bounds.size.height * (1.0 - (v - mn) / span * 0.85 - 0.075));
            if i == 0 { path.move_to(pt) } else { path.line_to(pt) }
        }
        if let Ok(path) = path.build() { window.paint_path(path, color); }
    }).w_full().h(h)
}
