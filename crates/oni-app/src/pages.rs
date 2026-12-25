//! Every page of the shell. Content comes from the [`UiModel`]; commands go back through `OniApp::send`.

#![allow(clippy::type_complexity)]

use std::cell::Cell;
use std::rc::Rc;

use gpui::{AnyElement, Bounds, Context, Div, FontWeight, Hsla, IntoElement, MouseButton, MouseDownEvent, MouseMoveEvent, ObjectFit, Pixels, SharedString, Window, canvas, div, img, linear_color_stop, linear_gradient, prelude::*, px};

use crate::app::{OniApp, Page, SearchBox, kind_for};
use crate::art;
use crate::model::{Command, DisplayInfo, MediaKind, OutputMode};
use crate::palette::{Palette, THEME_NAMES};
use crate::preview;
use crate::ui::{self, Kind, button, caption, card, chip, hsla, icon, panel, s, section_header, tag, text};

const MOTION_MODES: [&str; 4] = ["Full Cinematic", "Balanced", "Reduced Motion", "Off"];
const RESOURCE_MODES: [(&str, &str); 5] = [
    ("Ultra Low Resource", "Static-first; minimum UI and sensor wakeups"),
    ("Low Resource", "Reduced hidden preview and background work"),
    ("Normal", "Balanced desktop operation"),
    ("High FPS", "Faster media and monitor feedback"),
    ("Game Mode", "Cached frames, low UI overhead, no process priority changes"),
];
const QUALITIES: [&str; 4] = ["Quality", "Balanced", "Performance", "Extreme FPS"];

fn any(e: impl IntoElement) -> AnyElement { e.into_any_element() }

fn row() -> Div { div().flex().items_center().gap(s(10.0)) }

impl OniApp {
    fn display(&self) -> Option<DisplayInfo> {
        let ds = self.model.displays();
        ds.iter().find(|d| d.id == self.selected_display).cloned().or_else(|| ds.first().cloned())
    }

    /// Horizontal slider 0..=1. Click or drag to change.
    pub fn slider(&self, id: &str, value: f32, cx: &mut Context<Self>, on_change: impl Fn(&mut OniApp, f32, &mut Context<OniApp>) + 'static) -> AnyElement {
        let p = self.palette;
        let bounds: Rc<Cell<Option<Bounds<Pixels>>>> = Rc::new(Cell::new(None));
        let on_change = Rc::new(on_change);
        let (b1, b2, b3) = (bounds.clone(), bounds.clone(), bounds);
        let (c1, c2) = (on_change.clone(), on_change);
        let pos = |b: &Cell<Option<Bounds<Pixels>>>, x: Pixels| b.get().map(|b| ((x - b.origin.x) / b.size.width).clamp(0.0, 1.0));
        let v = value.clamp(0.0, 1.0);
        div().id(SharedString::from(id.to_string())).relative().flex_1().mx(s(9.0)).h(s(22.0)).flex().items_center().cursor_pointer()
            .child(canvas(move |b, _, _| b1.set(Some(b)), |_, _, _, _| {}).absolute().size_full())
            .child(div().w_full().h(s(6.0)).rounded(s(3.0)).bg(hsla(p.border, 0.9))
                .child(div().h_full().w(gpui::relative(v)).rounded(s(3.0)).bg(linear_gradient(90.0, linear_color_stop(p.accent, 0.0), linear_color_stop(p.accent_hi, 1.0)))))
            .child(div().absolute().left(gpui::relative(v)).ml(s(-9.0)).size(s(18.0)).rounded(s(9.0)).bg(gpui::white()).border_2().border_color(p.accent)
                .shadow(vec![gpui::BoxShadow { color: hsla(p.accent, 0.5), offset: gpui::point(px(0.), px(0.)), blur_radius: s(8.0), spread_radius: px(0.), inset: false }]))
            .on_mouse_down(MouseButton::Left, cx.listener(move |this, e: &MouseDownEvent, _, cx| { if let Some(v) = pos(&b2, e.position.x) { c1(this, v, cx); cx.notify(); } }))
            .on_mouse_move(cx.listener(move |this, e: &MouseMoveEvent, _, cx| { if e.pressed_button == Some(MouseButton::Left) && let Some(v) = pos(&b3, e.position.x) { c2(this, v, cx); cx.notify(); } }))
            .into_any_element()
    }

    fn display_tabs(&self, cx: &mut Context<Self>) -> Div {
        let p = self.palette;
        row().children(self.model.displays().into_iter().map(|d| {
            let active = d.id == self.selected_display;
            let id = d.id.clone();
            let hover = hsla(p.panel_2, 0.9);
            div().id(SharedString::from(format!("tab-{}", d.id))).px(s(14.0)).h(s(32.0)).flex().items_center().rounded(s(9.0)).cursor_pointer()
                .text_size(s(13.0)).font_weight(FontWeight::SEMIBOLD)
                .when(active, |e| e.border_1().border_color(p.accent_hi).bg(hsla(p.accent, 0.16)).text_color(p.text))
                .when(!active, |e| e.text_color(p.muted).hover(move |st| st.bg(hover)))
                .child(d.model.clone())
                .on_click(cx.listener(move |this, _, _, cx| { this.selected_display = id.clone(); cx.notify(); }))
        }))
    }

    fn stage(&self, d: &DisplayInfo, width: f32) -> Div {
        let p = self.palette;
        let w_px = (width * ui::scale()) as u32;
        let image = preview::lcd_preview(d.media.as_deref(), d.resolution, &d.fit, d.zoom, d.pan, d.brightness, w_px.max(64));
        let aspect = d.resolution.1 as f32 / d.resolution.0 as f32;
        div().w_full().rounded(s(14.0)).border_1().border_color(hsla(p.border, 0.9)).bg(gpui::black()).p(s(10.0)).flex().items_center().justify_center()
            .child(img(image).w(s(width - 20.0)).h(s((width - 20.0) * aspect)).rounded(s(6.0)).object_fit(ObjectFit::Fill))
    }

    fn framing(&self, d: &DisplayInfo, cx: &mut Context<Self>) -> Div {
        let p = self.palette;
        let id = d.id.clone();
        let zoom_v = ((d.zoom.ln() - 0.1f32.ln()) / (8.0f32.ln() - 0.1f32.ln())).clamp(0.0, 1.0);
        let idz = id.clone();
        let zoom = self.slider(&format!("zoom-{id}"), zoom_v, cx, move |this, v, cx| {
            let target = (0.1f32.ln() + v * (8.0f32.ln() - 0.1f32.ln())).exp();
            let cur = this.model.displays().iter().find(|x| x.id == idz).map(|x| x.zoom).unwrap_or(1.0);
            this.send(Command::Zoom(idz.clone(), target / cur), cx);
        });
        let ib = |n: &str, icon_name: &str, c: Command, cx: &mut Context<Self>| ui::icon_button(SharedString::from(format!("{n}-{id}")), icon_name, 34.0, &p, self.cmd(c, cx));
        div().flex().flex_col().gap(s(10.0))
            .child(row().child(div().w(s(44.0)).child(caption("ZOOM", &p)))
                .child(ib("zoom-out", "minus", Command::Zoom(id.clone(), 1.0 / 1.1), cx))
                .child(zoom)
                .child(ib("zoom-in", "plus-circle", Command::Zoom(id.clone(), 1.1), cx))
                .child(text(format!("{:.0}%", d.zoom * 100.0), 13.0, FontWeight::SEMIBOLD, p.text).w(s(48.0)).text_right()))
            .child(row().child(div().w(s(44.0)).child(caption("MOVE", &p)))
                .child(ib("left", "arrow-left", Command::Pan(id.clone(), -20, 0), cx))
                .child(ib("right", "arrow-right", Command::Pan(id.clone(), 20, 0), cx))
                .child(ib("up", "arrow-up", Command::Pan(id.clone(), 0, -20), cx))
                .child(ib("down", "arrow-down", Command::Pan(id.clone(), 0, 20), cx))
                .child(div().flex_1())
                .child(button(SharedString::from(format!("center-{id}")), "Center", None, Kind::Normal, &p, self.cmd(Command::CenterMedia(id.clone()), cx)))
                .child(ui::icon_button(SharedString::from(format!("rotate-{id}")), "rotate", 34.0, &p, self.cmd(Command::RotateMedia(id.clone()), cx)))
                .child(button(SharedString::from(format!("reset-{id}")), "Reset", None, Kind::Normal, &p, self.cmd(Command::ResetFraming(id.clone()), cx))))
    }
}

fn metric_tile(p: &Palette, name: &str, icon_name: &str, value: Option<String>, history: &[f32], note: Option<&str>) -> Div {
    card(p).flex_1().min_w(s(150.0)).h(s(140.0)).gap(s(6.0))
        .child(row().gap(s(8.0))
            .child(div().size(s(26.0)).rounded(s(7.0)).bg(hsla(p.accent, 0.16)).border_1().border_color(hsla(p.accent, 0.35)).flex().items_center().justify_center().child(icon(icon_name, 14.0, p.accent_hi)))
            .child(text(name.to_string(), 13.5, FontWeight::SEMIBOLD, p.muted))
            .child(div().flex_1())
            .children(note.map(|n| text(n.to_string(), 11.0, FontWeight::NORMAL, p.faint))))
        .child(div().text_size(s(30.0)).font_family("Inter Display").font_weight(FontWeight::BOLD).text_color(p.text).child(value.unwrap_or_else(|| "—".into())))
        .child(div().flex_1())
        .child(if history.len() > 1 { any(ui::sparkline(history, p.accent_hi, 26.0)) } else { any(div().h(s(1.0)).w_full().bg(hsla(p.border, 0.8))) })
}

fn fmt_value(v: Option<f32>, unit: &str) -> Option<String> {
    v.map(|v| if unit.contains("MHz") || unit.is_empty() { format!("{v:.0}{unit}") } else if unit.contains("GB") { format!("{v:.1}{unit}") } else { format!("{v:.0}{unit}") })
}

/// Actions in the banner title card and the optional right-hand banner panel.
pub fn banner_parts(app: &mut OniApp, cx: &mut Context<OniApp>) -> (Vec<AnyElement>, Option<AnyElement>) {
    let p = app.palette;
    let b = |id: &'static str, label: &'static str, icon_name: &'static str, kind: Kind, f: Box<dyn Fn(&gpui::ClickEvent, &mut Window, &mut gpui::App)>| any(button(id, label, Some(icon_name), kind, &p, move |e, w, c| f(e, w, c)));
    match app.page {
        Page::Home => {
            let actions = vec![
                b("h-new", "New Project", "plus-circle", Kind::Primary, Box::new(app.cmd(Command::NewTheme, cx))),
                b("h-from", "From Media", "image", Kind::Normal, Box::new(app.go(Page::Studio, cx))),
                b("h-lib", "Media Library", "media", Kind::Normal, Box::new(app.go(Page::Media, cx))),
                b("h-ctl", "Display Controls", "sliders", Kind::Normal, Box::new(app.go(Page::Displays, cx))),
            ];
            let right = panel(&p).p(s(16.0)).gap(s(12.0)).bg(hsla(p.panel, 0.88))
                .child(row().child(icon("monitor", 16.0, p.accent_hi)).child(text("Quick Start", 14.0, FontWeight::SEMIBOLD, p.text)))
                .child(row().child(button("q-themes", "Themes", Some("themes"), Kind::Deep, &p, app.go(Page::Themes, cx))).child(button("q-studio", "Open Display Studio", Some("studio"), Kind::Primary, &p, app.go(Page::Studio, cx))));
            (actions, Some(any(right)))
        }
        Page::Studio => {
            let actions = vec![
                b("s-new", "New Project", "plus-circle", Kind::Primary, Box::new(app.cmd(Command::NewTheme, cx))),
                b("s-from", "From Media", "image", Kind::Normal, Box::new(app.go(Page::Media, cx))),
                b("s-tpl", "From Template", "grid", Kind::Normal, Box::new(app.go(Page::Themes, cx))),
                b("s-open", "Open Project", "folder", Kind::Normal, Box::new(app.cmd(Command::ImportTheme, cx))),
            ];
            let names: Vec<String> = app.model.displays().iter().map(|d| format!("{} ({} × {})", d.model, d.resolution.0, d.resolution.1)).collect();
            let ids: Vec<String> = app.model.displays().iter().map(|d| d.id.clone()).collect();
            let cur = app.display().map(|d| format!("{} ({} × {})", d.model, d.resolution.0, d.resolution.1)).unwrap_or_default();
            let select = app.select("studio-target", &cur, names, Some(280.0), cx, move |this, i, _| this.selected_display = ids[i].clone());
            let right = panel(&p).p(s(16.0)).gap(s(10.0)).bg(hsla(p.panel, 0.88))
                .child(row().child(icon("monitor", 16.0, p.accent_hi)).child(text("Target Display", 14.0, FontWeight::SEMIBOLD, p.text)))
                .child(row().child(select)
                    .child(button("s-prev", "Preview", Some("play"), Kind::Deep, &p, |_, _, _| {}))
                    .child(button("s-apply", "Apply to Display", Some("check"), Kind::Primary, &p, app.cmd(Command::ApplyTheme { display: app.selected_display.clone(), theme: "current".into(), over_media: false }, cx))));
            (actions, Some(any(right)))
        }
        Page::Studio2 | Page::Monitor => {
            let mut v = vec![b("hw", "HWiNFO Sensors", "thermo", Kind::Normal, Box::new(app.cmd(Command::OpenHwinfo, cx)))];
            if app.page == Page::Monitor { v.push(b("designer", "Open Designer", "grid", Kind::Primary, Box::new(app.cmd(Command::OpenDesigner, cx)))); }
            (v, None)
        }
        Page::Displays => (vec![b("d-lib", "Media Library", "media", Kind::Primary, Box::new(app.go(Page::Media, cx))), b("d-studio", "Open Display Studio", "studio", Kind::Normal, Box::new(app.go(Page::Studio, cx)))], None),
        Page::Devices => (vec![b("dv-scan", "Scan for Displays", "refresh", Kind::Primary, Box::new(app.cmd(Command::ScanDisplays, cx))), b("dv-ctl", "Display Controls", "sliders", Kind::Normal, Box::new(app.go(Page::Displays, cx)))], None),
        Page::Media => (vec![b("m-add", "Add Media", "plus-circle", Kind::Primary, Box::new(app.cmd(Command::AddMedia, cx))), b("m-ctl", "Display Controls", "sliders", Kind::Normal, Box::new(app.go(Page::Displays, cx)))], None),
        Page::Themes => (vec![b("t-new", "New Theme", "plus-circle", Kind::Primary, Box::new(app.cmd(Command::NewTheme, cx))), b("t-imp", "Import", "download", Kind::Normal, Box::new(app.cmd(Command::ImportTheme, cx)))], None),
        Page::Profiles => (vec![b("p-man", "Manage / Import / Export", "profiles", Kind::Primary, Box::new(app.cmd(Command::ManageProfiles, cx)))], None),
        Page::Performance => (Vec::new(), None),
        Page::Settings => {
            let save = cx.listener(|this, _, _, cx| { let d = this.draft.clone(); this.send(Command::SaveSettings(d), cx); this.status = Some("Settings saved".into()); cx.notify(); });
            (vec![any(button("save-settings", "Save Settings", Some("check"), Kind::Primary, &p, save))], None)
        }
        Page::Diagnostics => (vec![
            b("dg-refresh", "Refresh", "refresh", Kind::Primary, Box::new(app.cmd(Command::RefreshDiagnostics, cx))),
            b("dg-logs", "Open Logs", "folder", Kind::Normal, Box::new(app.cmd(Command::OpenLogs, cx))),
            b("dg-copy", "Copy Report", "copy", Kind::Normal, Box::new(app.cmd(Command::CopyReport, cx))),
        ], None),
    }
}

pub fn render_page(app: &mut OniApp, window: &mut Window, cx: &mut Context<OniApp>) -> AnyElement {
    let content_w = f32::from(window.viewport_size().width) / ui::scale() - 250.0 - 44.0;
    match app.page {
        Page::Home => home(app, content_w, cx),
        Page::Studio => studio(app, content_w, cx),
        Page::Studio2 => studio2(app, cx),
        Page::Displays => displays(app, content_w, cx),
        Page::Devices => devices(app, content_w, cx),
        Page::Media => media(app, cx),
        Page::Themes => themes(app, cx),
        Page::Profiles => profiles(app, cx),
        Page::Monitor => monitor(app, cx),
        Page::Performance => performance(app, cx),
        Page::Settings => settings(app, cx),
        Page::Diagnostics => diagnostics(app),
    }
}

fn home(app: &mut OniApp, w: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let col_w = (w - 16.0) * 0.56;
    let Some(d) = app.display() else { return any(panel(&p).child(ui::empty_state("No LCD connected", "Connect a supported Thermalright LCD, then scan again.", &p, None))) };
    let sensors = app.model.sensors();
    let tiles: Vec<_> = sensors.iter().take(6).map(|x| metric_tile(&p, x.name, x.icon, fmt_value(x.value, x.unit), &x.history, None)).collect();
    let mut tiles = tiles.into_iter();
    let grid = div().flex().flex_col().gap(s(10.0))
        .child(row().children(tiles.by_ref().take(2)))
        .child(row().children(tiles.by_ref().take(2)))
        .child(row().children(tiles.by_ref().take(2)));
    let id = d.id.clone();
    let output = panel(&p).w(s(col_w))
        .child(section_header("Current LCD Output", "monitor", &p, vec![]))
        .child(app.display_tabs(cx))
        .child(app.stage(&d, col_w - 36.0))
        .child(app.framing(&d, cx))
        .child(row().child(text(format!("Media · {} FPS preview · {}", d.preview_fps, if d.connected { "Connected" } else { "Not connected" }), 12.0, FontWeight::NORMAL, p.muted).flex_1())
            .child(button("home-pause", if d.playing { "Pause" } else { "Play" }, Some(if d.playing { "pause" } else { "play" }), Kind::Normal, &p, app.cmd(if d.playing { Command::Pause(id.clone()) } else { Command::Play(id.clone()) }, cx)))
            .child(button("home-choose", "Choose Photo or Video", Some("folder"), Kind::Primary, &p, app.cmd(Command::ChooseMedia(id.clone()), cx))));
    let sensors_panel = panel(&p).flex_1()
        .child(section_header("Live Sensors", "activity", &p, vec![any(ui::link("home-hw", "Hardware Monitor", &p, app.go(Page::Monitor, cx)))]))
        .child(grid);
    let displays = panel(&p).w(s(col_w))
        .child(section_header("Connected Displays", "devices", &p, vec![any(ui::link("home-scan", "Scan", &p, app.cmd(Command::ScanDisplays, cx)))]))
        .children(app.model.displays().into_iter().map(|d| {
            let manage = { let id = d.id.clone(); cx.listener(move |this, _, _, cx| { this.selected_display = id.clone(); this.navigate(Page::Displays, cx); }) };
            card(&p).flex_row().items_center().gap(s(12.0))
                .child(div().size(s(40.0)).rounded(s(10.0)).bg(hsla(p.bad, 0.12)).border_1().border_color(hsla(p.bad, 0.35)).flex().items_center().justify_center().child(icon("monitor", 18.0, p.bad)))
                .child(div().flex().flex_col().flex_1().gap(s(2.0))
                    .child(text(d.model.clone(), 15.0, FontWeight::SEMIBOLD, p.text))
                    .child(text(format!("{} × {} · {}", d.resolution.0, d.resolution.1, d.output.label()), 12.0, FontWeight::NORMAL, p.muted))
                    .child(row().gap(s(6.0)).child(div().size(s(7.0)).rounded(s(4.0)).bg(if d.connected { p.good } else { p.bad })).child(text(if d.connected { "Connected" } else { "Not connected" }, 12.0, FontWeight::NORMAL, p.muted))))
                .child(button(SharedString::from(format!("manage-{}", d.id)), "Manage", None, Kind::Normal, &p, manage))
        }));
    let recent_themes: Vec<_> = app.model.themes().into_iter().take(3).collect();
    let themes = panel(&p).flex_1()
        .child(section_header("Recent Sensor Themes", "themes", &p, vec![any(ui::link("home-themes", "View all", &p, app.go(Page::Themes, cx)))]))
        .child(row().items_start().children(recent_themes.into_iter().map(|t| {
            let img_el = preview::theme_preview(t.preview.as_deref(), t.foreground.as_deref(), (220.0 * ui::scale()) as u32);
            div().flex().flex_col().flex_1().gap(s(6.0))
                .child(div().w_full().h(s(64.0)).rounded(s(8.0)).overflow_hidden().border_1().border_color(hsla(p.border_soft, 1.0)).bg(gpui::black()).children(img_el.map(|i| img(i).size_full().object_fit(ObjectFit::Cover))))
                .child(text(t.name, 12.0, FontWeight::MEDIUM, p.muted).truncate())
        })));
    let recent_media = app.model.media_library();
    let media_panel = panel(&p).w_full()
        .child(section_header("Recent Media", "media", &p, vec![any(ui::link("home-media", "Media Library", &p, app.go(Page::Media, cx)))]))
        .child(if recent_media.is_empty() {
            any(ui::empty_state("No recent media", "Pick a photo, video or GIF — it goes straight to the selected display.", &p, Some(any(button("home-pick", "Choose Photo or Video", Some("plus"), Kind::Primary, &p, app.cmd(Command::ChooseMedia(id.clone()), cx))))))
        } else {
            any(row().children(recent_media.into_iter().take(6).map(|m| thumb(&p, &m, 160.0))))
        });
    any(div().flex().flex_col().gap(s(16.0))
        .child(div().flex().items_start().gap(s(16.0)).child(output).child(sensors_panel))
        .child(div().flex().items_start().gap(s(16.0)).child(displays).child(themes))
        .child(media_panel))
}

fn thumb(p: &Palette, path: &str, w: f32) -> Div {
    let name = std::path::Path::new(path).file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
    let image = art::file_image(path, (w * ui::scale() * 1.5) as u32, (w * 0.5625 * ui::scale() * 1.5) as u32);
    div().flex().flex_col().gap(s(6.0)).w(s(w))
        .child(div().w(s(w)).h(s(w * 0.5625)).rounded(s(9.0)).overflow_hidden().bg(gpui::black()).border_1().border_color(hsla(p.border_soft, 1.0)).children(image.map(|i| img(i).size_full().object_fit(ObjectFit::Cover))))
        .child(text(name, 12.0, FontWeight::MEDIUM, p.text).truncate())
}

fn studio(app: &mut OniApp, w: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let tabs = ["Canvas", "Widgets", "Layers", "Layouts", "Effects", "Animations"];
    let tab_icons = ["grid", "gauge", "layers", "studio", "sparkle", "play"];
    let tab_row = row().gap(s(6.0)).children(tabs.iter().enumerate().map(|(i, t)| {
        let active = app.studio_tab == i;
        let hover = hsla(p.panel_2, 0.9);
        div().id(SharedString::from(format!("stab-{i}"))).flex().items_center().gap(s(6.0)).px(s(12.0)).h(s(32.0)).rounded(s(8.0)).cursor_pointer().text_size(s(13.0)).font_weight(FontWeight::SEMIBOLD)
            .when(active, |d| d.bg(linear_gradient(90.0, linear_color_stop(p.accent, 0.0), linear_color_stop(p.accent_2, 1.0))).text_color(p.on_accent))
            .when(!active, |d| d.text_color(p.muted).hover(move |st| st.bg(hover)))
            .child(icon(tab_icons[i], 14.0, if active { p.on_accent } else { p.muted })).child(*t)
            .on_click(cx.listener(move |this, _, _, cx| { this.studio_tab = i; cx.notify(); }))
    }));
    let tools = row().gap(s(6.0)).children(["undo", "redo", "minus"].iter().map(|n| ui::icon_button(SharedString::from(format!("st-{n}")), n, 32.0, &p, |_, _, _| {})))
        .child(text("77%", 13.0, FontWeight::SEMIBOLD, p.text)).child(ui::icon_button("st-plus", "plus-circle", 32.0, &p, |_, _, _| {})).child(ui::icon_button("st-full", "fullscreen", 32.0, &p, |_, _, _| {}))
        .child(ui::icon_button("st-grid", "grid", 32.0, &p, |_, _, _| {}));
    let widgets = [("Sensor (Text)", "CPU, GPU, RAM, etc.", "thermo"), ("Gauge", "Circular / Arc / Ring", "gauge"), ("Graph", "History / Line / Area", "graph"), ("Clock & Date", "Time, Date", "clock"),
                   ("Text", "Custom text / Style", "type"), ("Image", "PNG, JPG, WebP", "image"), ("Video / GIF", "MP4, GIF, WebM", "film"), ("Shape", "Rect, Circle, Line", "shape")];
    let left = panel(&p).w(s(230.0)).flex_none().p(s(14.0)).gap(s(8.0))
        .child(text("Add Widget", 14.0, FontWeight::SEMIBOLD, p.text))
        .child(ui::field("Search widgets…", "", Some("search"), &p))
        .children(widgets.iter().map(|(t, d, i)| {
            let hover = hsla(p.panel_2, 0.9);
            div().id(SharedString::from(format!("w-{t}"))).flex().items_center().gap(s(10.0)).p(s(8.0)).rounded(s(9.0)).cursor_pointer().hover(move |st| st.bg(hover))
                .child(div().size(s(30.0)).rounded(s(8.0)).bg(hsla(p.panel_2, 0.9)).border_1().border_color(hsla(p.border_soft, 1.0)).flex().items_center().justify_center().child(icon(i, 15.0, p.accent_hi)))
                .child(div().flex().flex_col().child(text(*t, 13.0, FontWeight::SEMIBOLD, p.text)).child(text(*d, 11.0, FontWeight::NORMAL, p.muted)))
        }));
    let theme = app.model.themes().into_iter().next();
    let canvas_w = (w - 230.0 - 280.0 - 32.0 - 36.0).max(300.0);
    let canvas_img = theme.as_ref().and_then(|t| preview::theme_preview(t.preview.as_deref(), t.foreground.as_deref(), (canvas_w * ui::scale()) as u32));
    let center = panel(&p).flex_1().min_w_0().overflow_hidden().p(s(14.0))
        .child(div().w_full().rounded(s(10.0)).p(s(12.0)).bg(p.tint(0x0a0614)).border_1().border_color(hsla(p.border_soft, 1.0))
            .child(div().relative().w_full().h(s(canvas_w * 462.0 / 1920.0 + 40.0)).rounded(s(6.0)).overflow_hidden().bg(gpui::white()).p(s(14.0))
                .child(div().size_full().bg(gpui::black()).children(canvas_img.map(|i| img(i).size_full().object_fit(ObjectFit::Contain))))
                .child(div().absolute().top(s(20.0)).left(s(22.0)).text_size(s(10.0)).text_color(p.warn).child("ONI / APEX PRECISION"))))
        .child(row().child(ui::icon_button("tl-play", "play", 30.0, &p, |_, _, _| {})).child(ui::icon_button("tl-next", "chevron-right", 30.0, &p, |_, _, _| {}))
            .child(app.slider("timeline", 0.0, cx, |_, _, _| {})).child(text("00:00 / 00:00", 12.0, FontWeight::NORMAL, p.muted)).child(ui::icon_button("tl-loop", "loop", 30.0, &p, |_, _, _| {})));
    let insp_tabs = ["Properties", "Style", "Animation"];
    let fit = app.select("insp-fit", "Cover (Fill)", vec!["Cover (Fill)".into(), "Contain (Fit)".into(), "Stretch".into(), "Center".into()], None, cx, |_, _, _| {});
    let fps = app.select("insp-fps", "24 FPS", ["10 FPS", "15 FPS", "24 FPS", "30 FPS"].map(String::from).to_vec(), None, cx, |_, _, _| {});
    let right = panel(&p).w(s(280.0)).flex_none().p(s(14.0)).gap(s(10.0))
        .child(row().child(icon("sliders", 15.0, p.accent_hi)).child(text("Inspector", 14.0, FontWeight::SEMIBOLD, p.text)).child(div().flex_1()).child(icon("x", 14.0, p.muted)))
        .child(row().gap(s(4.0)).children(insp_tabs.iter().enumerate().map(|(i, t)| chip(SharedString::from(format!("itab-{i}")), t, app.inspector_tab == i, &p, cx.listener(move |this, _, _, cx| { this.inspector_tab = i; cx.notify(); })).px(s(4.0)).text_size(s(12.0)))))
        .child(caption("MEDIA SOURCE", &p))
        .child(card(&p).flex_row().items_center().gap(s(10.0)).p(s(8.0))
            .child(div().size(s(40.0)).rounded(s(6.0)).bg(gpui::black()))
            .child(div().flex().flex_col().flex_1().child(text("background.webp", 12.5, FontWeight::SEMIBOLD, p.text)).child(text("1920 × 462", 11.0, FontWeight::NORMAL, p.muted)))
            .child(ui::icon_button("insp-folder", "folder", 30.0, &p, |_, _, _| {})))
        .child(row().child(text("Fit Mode", 12.5, FontWeight::NORMAL, p.muted).w(s(86.0))).child(fit))
        .child(row().child(text("Opacity", 12.5, FontWeight::NORMAL, p.muted).w(s(86.0))).child(app.slider("insp-opacity", 1.0, cx, |_, _, _| {})).child(text("100%", 12.0, FontWeight::SEMIBOLD, p.text)))
        .child(row().child(text("Loop", 12.5, FontWeight::NORMAL, p.muted).w(s(86.0))).child(div().flex_1()).child(ui::switch("insp-loop", "", true, &p, |_, _, _| {})))
        .child(row().child(text("Preview FPS", 12.5, FontWeight::NORMAL, p.muted).w(s(86.0))).child(fps))
        .children(["Transform", "Border & Shadow", "Color & Effects"].iter().map(|t| card(&p).flex_row().items_center().p(s(10.0)).child(text(*t, 13.0, FontWeight::SEMIBOLD, p.text)).child(div().flex_1()).child(icon("chevron-right", 14.0, p.muted))));
    let sensors = app.model.sensors();
    let mini = |n: &str, v: Option<f32>, u: &str| row().gap(s(6.0)).child(text(n.to_string(), 11.5, FontWeight::BOLD, p.muted)).child(text(fmt_value(v, u).unwrap_or("—".into()), 11.5, FontWeight::SEMIBOLD, p.text));
    let status = row().px(s(14.0)).py(s(10.0)).rounded(s(12.0)).border_1().border_color(hsla(p.border_soft, 1.0)).bg(hsla(p.panel, 0.9))
        .child(app.select("sample-data", "Sample Data", vec!["Sample Data".into(), "Live Sensors".into()], Some(150.0), cx, |_, _, _| {}))
        .child(div().w(s(16.0)))
        .children(sensors.iter().filter(|x| ["cpu_load", "gpu_load", "ram", "fps"].contains(&x.key)).map(|x| mini(x.name, x.value, x.unit)))
        .child(div().flex_1())
        .child(text(format!("Project: {}", theme.map(|t| t.name).unwrap_or_else(|| "Untitled".into())), 12.0, FontWeight::NORMAL, p.muted))
        .child(text("Auto Save: 00:04", 12.0, FontWeight::NORMAL, p.muted))
        .child(icon("check", 14.0, p.good));
    any(div().flex().flex_col().gap(s(14.0))
        .child(row().child(tab_row).child(div().flex_1()).child(tools))
        .child(div().flex().items_start().gap(s(16.0)).child(left).child(center).child(right))
        .child(status))
}

fn studio2(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let palette_item = |name: &str, icon_name: &str| card(&p).items_center().p(s(10.0)).gap(s(6.0)).flex_1()
        .child(div().size(s(46.0)).rounded(s(23.0)).border_2().border_color(hsla(p.accent_hi, 0.7)).flex().items_center().justify_center().child(icon(icon_name, 18.0, p.accent_hi)))
        .child(text(name.to_string(), 11.5, FontWeight::MEDIUM, p.muted));
    let left = panel(&p).w(s(250.0)).flex_none().p(s(14.0)).gap(s(8.0))
        .child(text("Add widget", 14.0, FontWeight::SEMIBOLD, p.text))
        .child(caption("GAUGES", &p))
        .child(row().gap(s(8.0)).child(palette_item("Ring", "gauge")).child(palette_item("Needle gauge", "gauge")))
        .child(row().gap(s(8.0)).child(palette_item("Thin ring", "gauge")).child(palette_item("Half gauge", "gauge")))
        .child(caption("VALUES", &p))
        .child(row().gap(s(8.0)).child(palette_item("Value", "type")).child(palette_item("Two values", "type")))
        .child(caption("GRAPHS & BARS", &p))
        .child(row().gap(s(8.0)).child(palette_item("Graph", "graph")).child(palette_item("Bar", "sliders")))
        .child(row().mt(s(6.0)).child(text("Layers", 14.0, FontWeight::SEMIBOLD, p.text)).child(div().flex_1())
            .children(["arrow-up", "arrow-down", "copy", "trash"].iter().map(|n| ui::icon_button(SharedString::from(format!("l2-{n}")), n, 28.0, &p, |_, _, _| {}))))
        .child(card(&p).h(s(120.0)).items_center().justify_center().child(text("No layers yet", 12.0, FontWeight::NORMAL, p.faint)));
    let d = app.display();
    let size_label = d.as_ref().map(|d| format!("{} ({}×{})", d.short, d.resolution.0, d.resolution.1)).unwrap_or_default();
    let aspect = d.as_ref().map(|d| d.resolution.1 as f32 / d.resolution.0 as f32).unwrap_or(0.25);
    let center = panel(&p).flex_1().p(s(14.0))
        .child(row().child(app.select("s2-size", &size_label, vec![size_label.clone()], Some(170.0), cx, |_, _, _| {}))
            .child(ui::checkbox("s2-snap", "Snap", true, &p, |_, _, _| {}))
            .child(div().flex_1())
            .child(app.select("s2-display", "Display 1 (9.16\")", vec!["Display 1 (9.16\")".into(), "Display 2 (6.86\")".into()], Some(170.0), cx, |_, _, _| {}))
            .child(app.select("s2-fps", "10 FPS", ["2 FPS", "5 FPS", "10 FPS", "15 FPS"].map(String::from).to_vec(), Some(100.0), cx, |_, _, _| {}))
            .child(button("s2-send", "Send to LCD", Some("upload"), Kind::Primary, &p, |_, _, _| {})))
        .child(div().w_full().h(s(360.0)).rounded(s(10.0)).bg(p.tint(0x0a0614)).border_1().border_color(hsla(p.border_soft, 1.0)).flex().items_center().justify_center()
            .child(div().w(gpui::relative(0.86)).h(s(560.0 * aspect)).rounded(s(4.0)).border_1().border_color(p.accent_hi).bg(p.tint(0x05030a))));
    let right = panel(&p).w(s(270.0)).flex_none().p(s(14.0)).gap(s(10.0))
        .child(text("Background", 14.0, FontWeight::SEMIBOLD, p.text))
        .child(caption("CONTENT", &p))
        .child(row().child(text("Background", 12.5, FontWeight::NORMAL, p.muted).w(s(84.0))).child(app.select("s2-bg", "Color", vec!["Color".into(), "Image".into(), "Video / GIF".into(), "Gradient".into()], None, cx, |_, _, _| {})))
        .child(row().child(text("Colour", 12.5, FontWeight::NORMAL, p.muted).w(s(84.0))).child(div().flex_1().child(ui::field("", "#0B0719", None, &p))))
        .child(caption("EFFECTS", &p))
        .child(text("Click a widget on the left to add it. Select a layer on the canvas to edit it: drag to move, corners to resize (Shift keeps ratio), arrow keys to nudge.", 12.0, FontWeight::NORMAL, p.muted));
    any(div().flex().flex_col().gap(s(14.0))
        .child(panel(&p).flex_row().items_center().p(s(12.0)).gap(s(10.0))
            .child(text("New Studio 2 theme", 15.0, FontWeight::SEMIBOLD, p.text)).child(div().flex_1())
            .child(app.select("s2-theme", "New Studio 2 theme · 9.16\"", vec!["New Studio 2 theme · 9.16\"".into()], Some(230.0), cx, |_, _, _| {}))
            .child(button("s2-new", "New", None, Kind::Normal, &p, |_, _, _| {})).child(button("s2-save", "Save", Some("check"), Kind::Primary, &p, |_, _, _| {}))
            .child(button("s2-more", "More", Some("chevron-down"), Kind::Normal, &p, |_, _, _| {}))
            .child(ui::icon_button("s2-undo", "undo", 32.0, &p, |_, _, _| {})).child(ui::icon_button("s2-redo", "redo", 32.0, &p, |_, _, _| {})))
        .child(div().flex().items_start().gap(s(16.0)).child(left).child(center).child(right)))
}

fn displays(app: &mut OniApp, w: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let gb = app.draft.global_brightness;
    let sync = app.draft.display_sync;
    let bar = panel(&p).flex_row().items_center().p(s(14.0)).gap(s(14.0))
        .child(text("Global brightness", 13.0, FontWeight::SEMIBOLD, p.muted))
        .child(app.slider("global-brightness", gb as f32 / 100.0, cx, |this, v, cx| { let b = (v * 100.0).round() as u8; this.draft.global_brightness = b; this.send(Command::SetGlobalBrightness(b), cx); }))
        .child(text(format!("{gb}%"), 13.0, FontWeight::SEMIBOLD, p.text).w(s(44.0)))
        .child(ui::checkbox("sync", "Sync displays", sync, &p, cx.listener(move |this, _, _, cx| { this.draft.display_sync = !sync; this.send(Command::SyncDisplays(!sync), cx); })))
        .child(button("dc-scan", "Scan for Displays", Some("refresh"), Kind::Normal, &p, app.cmd(Command::ScanDisplays, cx)));
    let panels: Vec<AnyElement> = app.model.displays().into_iter().map(|d| display_panel(app, &d, w, cx)).collect();
    any(div().flex().flex_col().gap(s(16.0)).child(bar).children(panels))
}

fn display_panel(app: &mut OniApp, d: &DisplayInfo, w: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let id = d.id.clone();
    let left_w = (w - 36.0) * 0.52;
    let chips_media = row().gap(s(6.0)).children([MediaKind::Photo, MediaKind::Video, MediaKind::Gif].into_iter().map(|k| chip(SharedString::from(format!("mk-{id}-{}", k.label())), k.label(), d.media_kind == k, &p, |_, _, _| {})));
    let chips_out = row().gap(s(6.0)).children(OutputMode::ALL.into_iter().map(|o| { let c = Command::SetOutput(id.clone(), o.clone()); chip(SharedString::from(format!("out-{id}-{}", o.label())), o.label(), d.output == o, &p, app.cmd(c, cx)) }));
    let chips_fit = row().gap(s(6.0)).children(["Fit", "Fill", "Stretch", "Center"].into_iter().map(|f| { let c = Command::SetFit(id.clone(), f.into()); chip(SharedString::from(format!("fit-{id}-{f}")), f, d.fit == f, &p, app.cmd(c, cx)) }));
    let fps_label = if d.fps == "Auto" { format!("Auto · up to ~{:.0} FPS", d.measured_fps) } else { format!("{} FPS", d.fps) };
    let choices = d.fps_choices.clone();
    let (idf, idq, idb) = (id.clone(), id.clone(), id.clone());
    let fps = app.select(&format!("fps-{id}"), &fps_label, choices.iter().map(|c| if c == "Auto" { "Auto".to_string() } else { format!("{c} FPS") }).collect(), None, cx, move |this, i, cx| this.send(Command::SetFps(idf.clone(), choices[i].clone()), cx));
    let quality = app.select(&format!("q-{id}"), &d.quality, QUALITIES.map(String::from).to_vec(), None, cx, move |this, i, cx| this.send(Command::SetQuality(idq.clone(), QUALITIES[i].into()), cx));
    let filename = d.media.as_deref().and_then(|m| std::path::Path::new(m).file_name()).map(|n| n.to_string_lossy().to_string()).unwrap_or_else(|| "No media".into());
    let controls = div().flex().flex_col().flex_1().gap(s(9.0))
        .child(caption("MEDIA", &p)).child(chips_media)
        .child(row().child(text(filename, 13.0, FontWeight::SEMIBOLD, p.text).flex_1().truncate())
            .child(button(SharedString::from(format!("choose-{id}")), "Choose…", Some("folder"), Kind::Normal, &p, app.cmd(Command::ChooseMedia(id.clone()), cx)))
            .child(button(SharedString::from(format!("lib-{id}")), "Library", Some("media"), Kind::Normal, &p, app.go(Page::Media, cx))))
        .child(caption("OUTPUT", &p)).child(chips_out)
        .child(caption("FIT", &p)).child(chips_fit)
        .child(div().flex().gap(s(10.0))
            .child(div().flex().flex_col().flex_1().gap(s(5.0)).child(text("Frame rate", 12.0, FontWeight::SEMIBOLD, p.muted)).child(fps))
            .child(div().flex().flex_col().flex_1().gap(s(5.0)).child(text("Quality", 12.0, FontWeight::SEMIBOLD, p.muted)).child(quality)))
        .child(text(format!("Target {} · Measured {} FPS · Panel max ~{:.1} FPS (measured, {})", if d.fps == "Auto" { "Auto" } else { &d.fps }, d.preview_fps, d.measured_fps, d.quality), 11.0, FontWeight::MEDIUM, p.muted))
        .child(row().child(text("Brightness", 12.0, FontWeight::SEMIBOLD, p.muted).w(s(78.0)))
            .child(app.slider(&format!("bright-{id}"), d.brightness as f32 / 100.0, cx, move |this, v, cx| this.send(Command::SetBrightness(idb.clone(), (v * 100.0).round() as u8), cx)))
            .child(text(format!("{}%", d.brightness), 13.0, FontWeight::SEMIBOLD, p.text).w(s(44.0)).text_right()));
    let playing = row().gap(s(8.0))
        .child(button(SharedString::from(format!("play-{id}")), "Play", Some("play"), kind_for(d.playing), &p, app.cmd(Command::Play(id.clone()), cx)).flex_1())
        .child(button(SharedString::from(format!("pause-{id}")), "Pause", Some("pause"), Kind::Normal, &p, app.cmd(Command::Pause(id.clone()), cx)).flex_1())
        .child(button(SharedString::from(format!("stop-{id}")), "Stop", Some("stop"), Kind::Normal, &p, app.cmd(Command::Stop(id.clone()), cx)).flex_1())
        .child(button(SharedString::from(format!("clear-{id}")), "Clear", Some("x"), Kind::Danger, &p, app.cmd(Command::Clear(id.clone()), cx)).flex_1());
    any(panel(&p)
        .child(row().child(div().size(s(36.0)).rounded(s(9.0)).bg(hsla(p.accent, 0.16)).flex().items_center().justify_center().child(icon("monitor", 17.0, p.accent_hi)))
            .child(div().flex().flex_col().flex_1().child(text(d.model.clone(), 18.0, FontWeight::BOLD, p.text)).child(text(format!("{} × {} · {} · {} FPS preview", d.resolution.0, d.resolution.1, d.output.label(), d.preview_fps), 12.0, FontWeight::NORMAL, p.muted)))
            .child(row().gap(s(6.0)).child(div().size(s(8.0)).rounded(s(4.0)).bg(if d.connected { p.good } else { p.bad })).child(text(if d.connected { "Connected" } else { "Not connected" }, 13.0, FontWeight::SEMIBOLD, if d.connected { p.good } else { p.bad }))))
        .child(div().flex().items_start().gap(s(18.0))
            .child(div().flex().flex_col().gap(s(10.0)).w(s(left_w)).child(app.stage(d, left_w)).child(app.framing(d, cx)).child(caption("PLAYING", &p)).child(playing))
            .child(controls)))
}

fn devices(app: &mut OniApp, w: f32, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let ds = app.model.displays();
    let connected = ds.iter().filter(|d| d.connected).count();
    let streaming = ds.iter().filter(|d| d.streaming).count();
    let summary = panel(&p).flex_row().items_center().p(s(14.0))
        .child(text(format!("{} verified models · {connected} connected · {streaming} with active output", ds.len()), 13.0, FontWeight::MEDIUM, p.text)).child(div().flex_1())
        .child(button("dv-scan2", "Scan for Displays", Some("refresh"), Kind::Normal, &p, app.cmd(Command::ScanDisplays, cx)));
    let cards: Vec<AnyElement> = ds.iter().map(|d| {
        let selected = d.id == app.selected_display;
        let image = preview::lcd_preview(d.media.as_deref(), d.resolution, &d.fit, d.zoom, d.pan, d.brightness, (360.0 * ui::scale()) as u32);
        let product = art::image(if d.id.ends_with("5408") { "product-916" } else { "product-686" }, &p);
        let spec = |k: &str, v: String| div().flex().flex_col().gap(s(3.0)).flex_1().child(caption(k, &p)).child(text(v, 13.0, FontWeight::SEMIBOLD, p.text));
        let id = d.id.clone();
        let mut c = panel(&p);
        if selected { c = c.border_color(hsla(p.accent_hi, 0.8)).bg(linear_gradient(180.0, linear_color_stop(hsla(p.deep, 0.75), 0.0), linear_color_stop(hsla(p.panel, 0.95), 1.0))); }
        any(c
            .child(row().child(icon("monitor", 18.0, p.accent_hi)).child(div().flex().flex_col().flex_1()
                .child(text(format!("Thermalright {}", d.model.replace(" LCD", "").replace("Trofeo Vision 9.16", "Trofeo Vision 9.16\"").replace("Trofeo Vision LCD 6.86", "Trofeo Vision 6.86\"")), 18.0, FontWeight::BOLD, p.text))
                .child(text(format!("{} · {} × {} · Physically verified", d.diagonal, d.resolution.0, d.resolution.1), 12.0, FontWeight::NORMAL, p.muted)))
                .when(selected, |r| r.child(div().px(s(10.0)).py(s(4.0)).rounded(s(7.0)).bg(p.accent).text_size(s(11.0)).font_weight(FontWeight::BOLD).text_color(p.on_accent).child("Selected"))))
            .child(div().flex().items_start().gap(s(18.0))
                .child(div().flex().flex_col().gap(s(8.0)).w(s(300.0)).flex_none()
                    .child(div().w_full().rounded(s(12.0)).bg(gpui::black()).border_1().border_color(hsla(p.border, 0.9)).p(s(10.0))
                        .child(img(image).w_full().h(s(280.0 * d.resolution.1 as f32 / d.resolution.0 as f32)).object_fit(ObjectFit::Contain)))
                    .child(div().h(s(60.0)).w_full().flex().justify_center().child(img(product).h_full().object_fit(ObjectFit::Contain))))
                .child(div().flex().flex_col().flex_1().gap(s(12.0))
                    .child(row().items_start().child(spec("SCREEN SIZE", d.diagonal.into())).child(spec("NATIVE RESOLUTION", format!("{} × {} px", d.resolution.0, d.resolution.1))).child(spec("CONNECTION", format!("{} · {}", d.transport, if d.connected { "detected" } else { "not detected" }))))
                    .child(row().items_start().child(spec("USB VID:PID", format!("{} · verified", d.id))).child(spec("CURRENT OUTPUT", d.output.label().into())).child(div().flex_1()))
                    .child(row().child(caption("VERIFIED FRAME RATES", &p)).child(div().flex_1()).child(text(d.max_measured, 11.0, FontWeight::NORMAL, p.muted)))
                    .child(div().flex().flex_wrap().gap(s(6.0)).children(d.verified_rates.iter().map(|r| tag(r, &p))))
                    .child(caption("SUPPORTED FEATURES", &p))
                    .child(div().flex().flex_wrap().gap(s(6.0)).children(d.features.iter().map(|f| tag(f, &p))))))
            .child(row().child(div().size(s(8.0)).rounded(s(4.0)).bg(if d.connected { p.good } else { p.bad }))
                .child(text(if d.streaming { "Connected · output active" } else if d.connected { "Connected · idle" } else { "Not connected" }, 12.5, FontWeight::SEMIBOLD, p.good))
                .child(div().flex_1())
                .child(button(SharedString::from(format!("sel-{id}")), if selected { "Selected" } else { "Select" }, Some("check"), kind_for(!selected), &p, cx.listener(move |this, _, _, cx| { this.selected_display = id.clone(); cx.notify(); })))
                .child(button(SharedString::from(format!("dctl-{}", d.id)), "Display Controls", Some("sliders"), Kind::Normal, &p, app.go(Page::Displays, cx)))))
    }).collect();
    let catalog = [("Thermalright Frozen Warframe / Wonder Vision", "Reference protocol · output locked until verified"), ("Thermalright LCD SCSI family (Peerless Vision / Grand Vision)", "Reference protocol · output locked until verified"),
                   ("Thermalright HID type 2 / type 3 panels", "Reference protocol · output locked until verified"), ("Community panels (ChiZhu, BeadaPanel)", "Community reference · experimental")];
    let catalog_panel = panel(&p).child(section_header("Support Catalog", "layers", &p, vec![]))
        .children(catalog.iter().map(|(n, s_)| card(&p).flex_row().items_center().child(div().flex().flex_col().flex_1().child(text(*n, 13.5, FontWeight::SEMIBOLD, p.text)).child(text(*s_, 12.0, FontWeight::NORMAL, p.muted))).child(tag("Not connected", &p))));
    let _ = w;
    any(div().flex().flex_col().gap(s(16.0)).child(summary).children(cards).child(catalog_panel))
}

fn media(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let filters = ["All", "Images", "Video", "GIF"];
    let lib = app.model.media_library();
    let query = app.search_text(SearchBox::Media, cx);
    let shown: Vec<String> = lib.into_iter().filter(|m| query.is_empty() || m.to_lowercase().contains(&query)).filter(|m| match app.media_filter { 1 => MediaKind::from_path(m) == MediaKind::Photo, 2 => MediaKind::from_path(m) == MediaKind::Video, 3 => MediaKind::from_path(m) == MediaKind::Gif, _ => true }).collect();
    let names: Vec<String> = app.model.displays().iter().map(|d| d.model.clone()).collect();
    let ids: Vec<String> = app.model.displays().iter().map(|d| d.id.clone()).collect();
    let target = app.display().map(|d| d.model).unwrap_or_default();
    let tools = row()
        .child(div().flex_1().child(app.search_box(SearchBox::Media, "Search media…")))
        .child(row().gap(s(6.0)).children(filters.iter().enumerate().map(|(i, f)| chip(SharedString::from(format!("mf-{i}")), f, app.media_filter == i, &p, cx.listener(move |this, _, _, cx| { this.media_filter = i; this.selected_media = 0; cx.notify(); })).flex_none())))
        .child(text("Target", 13.0, FontWeight::SEMIBOLD, p.muted))
        .child(app.select("media-target", &target, names, Some(230.0), cx, move |this, i, _| this.selected_display = ids[i].clone()));
    let sel = shown.get(app.selected_media).cloned();
    let grid = if shown.is_empty() {
        any(ui::empty_state("No media yet", "Add photos, videos or GIFs to use them on your LCD.", &p, Some(any(button("media-add2", "Add Media", Some("plus"), Kind::Primary, &p, app.cmd(Command::AddMedia, cx))))))
    } else {
        any(div().flex().flex_wrap().gap(s(14.0)).children(shown.iter().enumerate().map(|(i, m)| {
            let active = i == app.selected_media;
            let kind = MediaKind::from_path(m).label();
            div().id(SharedString::from(format!("media-{i}"))).p(s(6.0)).rounded(s(12.0)).cursor_pointer()
                .when(active, |d| d.bg(hsla(p.accent, 0.22)).border_1().border_color(p.accent_hi))
                .child(thumb(&p, m, 200.0)).child(text(kind, 11.0, FontWeight::NORMAL, p.muted))
                .on_click(cx.listener(move |this, _, _, cx| { this.selected_media = i; cx.notify(); }))
        })))
    };
    let detail = panel(&p).w(s(330.0)).flex_none()
        .child(section_header("Selected", "image", &p, vec![]))
        .child(match &sel {
            Some(m) => any(div().flex().flex_col().gap(s(10.0))
                .child(div().w_full().h(s(170.0)).rounded(s(10.0)).overflow_hidden().bg(gpui::black()).children(art::file_image(m, 600, 340).map(|i| img(i).size_full().object_fit(ObjectFit::Cover))))
                .child(text(std::path::Path::new(m).file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default(), 15.0, FontWeight::SEMIBOLD, p.text))
                .child(text(format!("{}\n{}", m, std::fs::metadata(m).map(|x| format!("{:.1} MB", x.len() as f32 / 1048576.0)).unwrap_or_default()), 12.0, FontWeight::NORMAL, p.muted))
                .child(button("m-show", "Show on Display", Some("check"), Kind::Primary, &p, app.cmd(Command::ShowMedia { display: app.selected_display.clone(), path: m.clone() }, cx)).w_full())
                .child(button("m-proj", "New Project from Media", Some("studio"), Kind::Normal, &p, app.go(Page::Studio, cx)).w_full())
                .child(button("m-rm", "Remove from Library", None, Kind::Danger, &p, app.cmd(Command::RemoveMedia(m.clone()), cx)).w_full())),
            None => any(text("Nothing selected", 15.0, FontWeight::SEMIBOLD, p.muted)),
        });
    any(div().flex().flex_col().gap(s(14.0)).child(tools)
        .child(div().flex().items_start().gap(s(16.0)).child(panel(&p).flex_1().child(section_header("All Media", "media", &p, vec![])).child(grid)).child(detail)))
}

fn themes(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let all = app.model.themes();
    let filters = ["All", "Built-in", "Custom", "Favorites"];
    let disp = app.display();
    let size = disp.as_ref().map(|d| d.short.clone()).unwrap_or_default();
    let query = app.search_text(SearchBox::Themes, cx);
    let shown: Vec<_> = all.into_iter().filter(|t| t.size_label == size).filter(|t| query.is_empty() || t.name.to_lowercase().contains(&query) || t.description.to_lowercase().contains(&query)).filter(|t| match app.theme_filter { 1 => t.builtin, 2 => !t.builtin, 3 => t.favorite, _ => true }).collect();
    let names: Vec<String> = app.model.displays().iter().map(|d| d.model.clone()).collect();
    let ids: Vec<String> = app.model.displays().iter().map(|d| d.id.clone()).collect();
    let tools = row()
        .child(div().flex_1().child(app.search_box(SearchBox::Themes, "Search themes…")))
        .child(row().gap(s(6.0)).children(filters.iter().enumerate().map(|(i, f)| chip(SharedString::from(format!("tf-{i}")), f, app.theme_filter == i, &p, cx.listener(move |this, _, _, cx| { this.theme_filter = i; this.selected_theme = 0; cx.notify(); })).flex_none())))
        .child(text("Display", 13.0, FontWeight::SEMIBOLD, p.muted))
        .child(app.select("theme-target", &disp.map(|d| d.model).unwrap_or_default(), names, Some(230.0), cx, move |this, i, _| { this.selected_display = ids[i].clone(); this.selected_theme = 0; }));
    let tw = 196.0;
    let grid = div().flex().flex_wrap().gap(s(12.0)).children(shown.iter().enumerate().map(|(i, t)| {
        let active = i == app.selected_theme;
        let image = preview::theme_preview(t.preview.as_deref(), t.foreground.as_deref(), (tw * ui::scale() * 1.4) as u32);
        div().id(SharedString::from(format!("theme-{i}"))).w(s(tw)).flex().flex_col().gap(s(6.0)).p(s(5.0)).rounded(s(10.0)).cursor_pointer()
            .when(active, |d| d.bg(hsla(p.accent, 0.22)).border_1().border_color(p.accent_hi))
            .child(div().w_full().h(s(if size.starts_with('9') { 50.0 } else { 70.0 })).rounded(s(7.0)).overflow_hidden().bg(gpui::black()).children(image.map(|i| img(i).size_full().object_fit(ObjectFit::Cover))))
            .child(text(t.name.clone(), 11.5, FontWeight::MEDIUM, if active { p.text } else { p.muted }).truncate())
            .on_click(cx.listener(move |this, _, _, cx| { this.selected_theme = i; cx.notify(); }))
    }));
    let sel = shown.get(app.selected_theme).cloned();
    let detail = panel(&p).w(s(330.0)).flex_none().child(section_header("Selected Theme", "themes", &p, vec![]))
        .child(match sel {
            Some(t) => {
                let image = preview::theme_preview(t.preview.as_deref(), t.foreground.as_deref(), (300.0 * ui::scale() * 1.4) as u32);
                let (d, tid) = (app.selected_display.clone(), t.id.clone());
                any(div().flex().flex_col().gap(s(9.0))
                    .child(div().w_full().h(s(100.0)).rounded(s(10.0)).overflow_hidden().bg(gpui::black()).children(image.map(|i| img(i).size_full().object_fit(ObjectFit::Contain))))
                    .child(text(t.name.clone(), 16.0, FontWeight::SEMIBOLD, p.text))
                    .child(text(format!("{} · {} · {} layers\n{}", if t.size_label.starts_with('9') { "1920 × 462" } else { "1280 × 480" }, if t.builtin { "Built-in" } else { "Custom" }, t.layers, t.description), 12.0, FontWeight::NORMAL, p.muted))
                    .child(button("t-edit", "Edit in Display Studio", Some("studio"), Kind::Primary, &p, app.cmd(Command::EditTheme(tid.clone()), cx)).w_full())
                    .child(button("t-apply", "Apply to Display", Some("check"), Kind::Deep, &p, app.cmd(Command::ApplyTheme { display: d.clone(), theme: tid.clone(), over_media: false }, cx)).w_full())
                    .child(button("t-over", "Apply over Media", Some("layers"), Kind::Normal, &p, app.cmd(Command::ApplyTheme { display: d, theme: tid.clone(), over_media: true }, cx)).w_full())
                    .child(row().gap(s(6.0))
                        .child(button("t-fav", "Favorite", Some("star"), Kind::Normal, &p, app.cmd(Command::FavoriteTheme(tid.clone()), cx)).flex_1())
                        .child(button("t-dup", "Duplicate", None, Kind::Normal, &p, app.cmd(Command::DuplicateTheme(tid.clone()), cx)).flex_1()))
                    .child(row().gap(s(6.0))
                        .child(button("t-exp", "Export", Some("upload"), Kind::Normal, &p, app.cmd(Command::ExportTheme(tid.clone()), cx)).flex_1())
                        .child(button("t-del", "Delete", Some("trash"), Kind::Danger, &p, app.cmd(Command::DeleteTheme(tid), cx)).flex_1())))
            }
            None => any(ui::empty_state("No theme selected", "Pick a theme from the gallery.", &p, None)),
        });
    any(div().flex().flex_col().gap(s(14.0)).child(tools)
        .child(div().flex().items_start().gap(s(16.0)).child(panel(&p).flex_1().child(section_header("Gallery", "grid", &p, vec![])).child(grid)).child(detail)))
}

fn profiles(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    any(div().flex().flex_wrap().gap(s(16.0)).children(app.model.profiles().into_iter().map(|pr| {
        let name = pr.name.clone();
        panel(&p).w(s(420.0)).when(pr.active, |d| d.border_color(hsla(p.accent_hi, 0.8)))
            .child(row().child(icon("profiles", 16.0, p.accent_hi)).child(text(pr.name.clone(), 16.0, FontWeight::SEMIBOLD, p.text)).child(div().flex_1())
                .when(pr.active, |r| r.child(text("ACTIVE", 11.0, FontWeight::BOLD, p.accent_hi))))
            .children(pr.lines.iter().map(|l| text(l.clone(), 12.5, FontWeight::NORMAL, p.muted)))
            .child(row().child(div().flex_1()).child(button(SharedString::from(format!("apply-{name}")), "Apply", Some("check"), kind_for(!pr.active), &p, app.cmd(Command::ApplyProfile(name.clone()), cx))))
    })))
}

fn monitor(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let sensors = app.model.sensors();
    let order = ["cpu_temp", "cpu_load", "cpu_clock", "gpu_temp", "gpu_load", "gpu_clock", "ram", "vram", "fps"];
    let tiles: Vec<Div> = order.iter().filter_map(|k| sensors.iter().find(|x| x.key == *k)).map(|x| metric_tile(&p, x.name, x.icon, fmt_value(x.value, x.unit), &x.history, None)).collect();
    let mut it = tiles.into_iter();
    let names: Vec<String> = app.model.displays().iter().map(|d| d.model.clone()).collect();
    let ids: Vec<String> = app.model.displays().iter().map(|d| d.id.clone()).collect();
    let d = app.display();
    let themes: Vec<_> = app.model.themes().into_iter().filter(|t| d.as_ref().is_some_and(|d| d.short == t.size_label)).collect();
    let theme_names: Vec<String> = themes.iter().map(|t| t.name.clone()).collect();
    let cur_theme = app.monitor_theme.clone().filter(|t| theme_names.contains(t)).or_else(|| d.as_ref().and_then(|d| d.sensor_theme.clone())).or_else(|| theme_names.first().cloned()).unwrap_or_default();
    let preview_img = themes.iter().find(|t| t.name == cur_theme).or(themes.first()).and_then(|t| preview::theme_preview(t.preview.as_deref(), t.foreground.as_deref(), 900));
    let did = app.selected_display.clone();
    let layouts = panel(&p)
        .child(section_header("LCD Layouts", "studio", &p, vec![]))
        .child(row().child(text("Display", 12.5, FontWeight::SEMIBOLD, p.muted)).child(app.select("mon-display", &d.as_ref().map(|d| d.model.clone()).unwrap_or_default(), names, Some(260.0), cx, move |this, i, _| this.selected_display = ids[i].clone()))
            .child(text("Theme / layout", 12.5, FontWeight::SEMIBOLD, p.muted)).child(div().flex_1().child(app.select("mon-theme", &cur_theme, theme_names.clone(), None, cx, move |this, i, _| this.monitor_theme = theme_names.get(i).cloned()))))
        .child(div().flex().w_full().h(s(170.0)).flex_none().overflow_hidden().rounded(s(10.0)).bg(gpui::black()).border_1().border_color(hsla(p.border_soft, 1.0)).p(s(8.0)).children(preview_img.map(|i| img(i).w_full().h(s(152.0)).object_fit(ObjectFit::Contain))))
        .child(row().child(text(format!("{cur_theme} · preview uses available cached sensor readings; missing values remain —"), 12.0, FontWeight::NORMAL, p.muted).flex_1())
            .child(button("mon-apply", "Apply to LCD", Some("check"), Kind::Primary, &p, app.cmd(Command::ApplyTheme { display: did.clone(), theme: cur_theme.clone(), over_media: false }, cx)))
            .child(button("mon-over", "Sensor + Media", Some("layers"), Kind::Normal, &p, app.cmd(Command::ApplyTheme { display: did.clone(), theme: cur_theme.clone(), over_media: true }, cx)))
            .child(button("mon-stop", "Stop", Some("stop"), Kind::Danger, &p, app.cmd(Command::Stop(did), cx))));
    let groups = [("CPU", vec!["cpu_load", "cpu_temp", "cpu_clock"]), ("GPU", vec!["gpu_load", "gpu_temp", "gpu_clock", "vram"]), ("Memory", vec!["ram"]), ("Game", vec!["fps"])];
    let all = panel(&p).child(section_header("All Sensors", "activity", &p, vec![]))
        .child(div().flex().flex_wrap().gap(s(12.0)).children(groups.iter().map(|(g, keys)| card(&p).w(s(280.0))
            .child(text(*g, 13.0, FontWeight::BOLD, p.accent_hi))
            .children(keys.iter().filter_map(|k| sensors.iter().find(|x| x.key == *k)).map(|x| row().child(text(x.name, 12.5, FontWeight::NORMAL, p.muted).flex_1()).child(text(fmt_value(x.value, x.unit).unwrap_or("—".into()), 12.5, FontWeight::SEMIBOLD, p.text)))))));
    any(div().flex().flex_col().gap(s(14.0))
        .child(row().children(it.by_ref().take(5)))
        .child(row().children(it.by_ref().take(4)))
        .child(layouts).child(all))
}

fn performance(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let r = app.model.runtime();
    let tile = |n: &str, i: &str, v: String, note: Option<&str>| metric_tile(&p, n, i, Some(v), &[], note).h(s(110.0));
    let mode = app.draft.performance_mode.clone();
    let desc = RESOURCE_MODES.iter().find(|(n, _)| *n == mode).map(|(_, d)| *d).unwrap_or("");
    let policy = panel(&p).flex_1()
        .child(section_header("Resource Profile", "sliders", &p, vec![]))
        .child(app.select("res-mode", &mode, RESOURCE_MODES.iter().map(|(n, _)| n.to_string()).collect(), None, cx, |this, i, cx| { let m = RESOURCE_MODES[i].0.to_string(); this.draft.performance_mode = m.clone(); this.send(Command::SetResourceMode(m), cx); }))
        .child(text(format!("{desc}\nSensor refresh {} ms · Diagnostics {} ms", app.draft.sensor_interval_ms, if mode == "Normal" { 500 } else { 1500 }), 13.0, FontWeight::NORMAL, p.muted));
    let sessions = panel(&p).flex_1()
        .child(section_header("Per-Display Runtime", "monitor", &p, vec![]))
        .children(app.model.displays().iter().map(|d| div().flex().flex_col().gap(s(2.0))
            .child(text(d.model.clone(), 13.0, FontWeight::SEMIBOLD, p.text))
            .child(text(format!("{} · LCD {} FPS · preview {} FPS · session {}", d.output.label(), d.preview_fps, d.preview_fps, if d.streaming { "Displaying" } else { "Idle" }), 12.5, FontWeight::NORMAL, p.muted))));
    any(div().flex().flex_col().gap(s(14.0))
        .child(row().child(tile("CPU", "cpu", format!("{:.1}%", r.cpu_percent), Some("ONI process tree"))).child(tile("Memory", "memory", format!("{:.0} MB", r.memory_mb), None))
            .child(tile("LCD FPS", "fps", format!("{} / {}", r.lcd_fps.0, r.lcd_fps.1), Some("per display"))).child(tile("Preview FPS", "monitor", format!("{} / {}", r.preview_fps.0, r.preview_fps.1), None)))
        .child(row().child(tile("Sessions", "layers", r.sessions.to_string(), None)).child(tile("Workers", "cpu", r.workers.to_string(), None))
            .child(tile("Decoders", "film", r.decoders.to_string(), None)).child(tile("Timers", "clock", r.timers.to_string(), None)))
        .child(div().flex().items_start().gap(s(16.0)).child(policy).child(sessions)))
}

fn settings(app: &mut OniApp, cx: &mut Context<OniApp>) -> AnyElement {
    let p = app.palette;
    let d = app.draft.clone();
    macro_rules! toggle { ($id:literal, $label:literal, $field:ident) => {
        ui::checkbox($id, $label, d.$field, &p, cx.listener(|this, _, _, cx| { this.draft.$field = !this.draft.$field; cx.notify(); }))
    }; }
    let general = panel(&p).flex_1().child(section_header("General & Startup", "settings", &p, vec![]))
        .child(toggle!("set-sww", "Start with Windows", start_with_windows))
        .child(toggle!("set-smin", "Start minimized", start_minimized))
        .child(toggle!("set-mtt", "Minimize to tray", minimize_to_tray))
        .child(toggle!("set-rpm", "Restore previous media", restore_previous_media))
        .child(toggle!("set-ar", "Auto reconnect", auto_reconnect));
    let playback = panel(&p).flex_1().child(section_header("Media & Playback", "media", &p, vec![]))
        .child(toggle!("set-dsf", "Drop stale frames", stale_frame_dropping))
        .child(toggle!("set-rp", "Resume playback", resume_playback))
        .child(toggle!("set-hwd", "Hardware video decode", hardware_decode));
    let field = |label: &str, el: AnyElement| div().flex().flex_col().gap(s(5.0)).child(text(label.to_string(), 12.0, FontWeight::SEMIBOLD, p.muted)).child(el);
    let motion_label = if d.motion.is_empty() { "Automatic (Windows setting)".to_string() } else { d.motion.clone() };
    let mut motions = vec!["Automatic (Windows setting)".to_string()];
    motions.extend(MOTION_MODES.iter().map(|m| m.to_string()));
    let appearance = panel(&p).flex_1().child(section_header("Appearance", "themes", &p, vec![]))
        .child(field("Theme", app.select("set-theme", &d.theme_name, THEME_NAMES.map(String::from).to_vec(), None, cx, |this, i, cx| this.set_theme(THEME_NAMES[i], cx))))
        .child(field("Layout", app.select("set-layout", if d.classic_layout { "Classic" } else { "Modern" }, vec!["Modern".into(), "Classic".into()], None, cx, |this, i, _| this.draft.classic_layout = i == 1)))
        .child(field("Interaction effects", app.select("set-fx", if d.effects_enabled { "On" } else { "Off" }, vec!["On".into(), "Off".into()], None, cx, |this, i, _| this.draft.effects_enabled = i == 0)))
        .child(field("Motion", app.select("set-motion", &motion_label, motions, None, cx, |this, i, _| this.draft.motion = if i == 0 { String::new() } else { MOTION_MODES[i - 1].to_string() })));
    let close_label = if d.close_button_behavior == "exit_application" { "Exit application" } else { "Minimize to tray" };
    let defaults = panel(&p).flex_1().child(section_header("Displays, Sensors & Defaults", "devices", &p, vec![]))
        .child(field("Sensor polling interval (ms)", app.select("set-poll", &d.sensor_interval_ms.to_string(), ["250", "500", "1000", "2000"].map(String::from).to_vec(), None, cx, |this, i, _| this.draft.sensor_interval_ms = [250, 500, 1000, 2000][i])))
        .child(field("Close button", app.select("set-close", close_label, vec!["Minimize to tray".into(), "Exit application".into()], None, cx, |this, i, _| this.draft.close_button_behavior = if i == 0 { "minimize_to_tray".into() } else { "exit_application".into() })))
        .child(field("Default output FPS", app.select("set-dfps", &d.default_fps, ["Auto", "1", "2", "5", "10", "15", "30"].map(String::from).to_vec(), None, cx, |this, i, _| this.draft.default_fps = ["Auto", "1", "2", "5", "10", "15", "30"][i].into())))
        .child(field("Default media fit", app.select("set-dfit", &d.default_display_mode, ["Fit", "Fill", "Stretch", "Center"].map(String::from).to_vec(), None, cx, |this, i, _| this.draft.default_display_mode = ["Fit", "Fill", "Stretch", "Center"][i].into())));
    any(div().flex().flex_col().gap(s(16.0))
        .child(div().flex().items_start().gap(s(16.0)).child(general).child(playback))
        .child(div().flex().items_start().gap(s(16.0)).child(appearance).child(defaults)))
}

fn diagnostics(app: &mut OniApp) -> AnyElement {
    let p = app.palette;
    let r = app.model.runtime();
    let tile = |n: &str, i: &str, v: String| metric_tile(&p, n, i, Some(v), &[], None).h(s(100.0));
    any(div().flex().flex_col().gap(s(14.0))
        .child(row().child(tile("Memory", "memory", format!("{:.1} MB", r.memory_mb))).child(tile("Threads", "cpu", r.threads.to_string())).child(tile("Display sessions", "monitor", r.sessions.to_string())))
        .child(row().child(tile("Playback workers", "play", r.workers.to_string())).child(tile("Decoders", "film", r.decoders.to_string())).child(tile("Timers", "clock", r.timers.to_string())))
        .child(panel(&p).child(section_header("System Details", "diagnostics", &p, vec![]))
            .child(div().font_family("Inter").text_size(s(12.5)).line_height(s(19.0)).text_color(p.text).whitespace_normal()
                .children(app.model.diagnostics().lines().map(|l| div().min_h(s(19.0)).child(l.to_string()))))))
}

#[allow(dead_code)]
fn _unused(_: Hsla) {}
