//! The ONI window: navigation rail, banner, page title, window chrome and the page stack.

use std::rc::Rc;
use std::time::{Duration, Instant};

use gpui::{Animation, AnimationExt, AnyElement, App, ClickEvent, ClipboardItem, Context, Entity, FontWeight, Hsla, IntoElement, MouseButton, Render, SharedString, Window, WindowControlArea, anchored, deferred, div, ease_out_quint, img, linear_color_stop, linear_gradient, point, prelude::*, px};

use crate::art;
use crate::model::{Command, SettingsState, UiEvent, UiModel};
use crate::text_input::TextInput;
use crate::palette::Palette;
use crate::ui::{self, Kind, hsla, icon, s, text};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Page { Home, Studio, Studio2, Displays, Devices, Media, Themes, Profiles, Monitor, Performance, Settings, Diagnostics }

impl Page {
    pub const ALL: [Page; 12] = [Page::Home, Page::Studio, Page::Studio2, Page::Displays, Page::Devices, Page::Media, Page::Themes, Page::Profiles, Page::Monitor, Page::Performance, Page::Settings, Page::Diagnostics];
    /// Rail destinations (CelestialRail.ITEMS); Diagnostics is reached from Settings / the status card.
    pub const RAIL: [(Page, &'static str, &'static str, &'static str); 11] = [
        (Page::Home, "Home", "Dashboard & Overview", "home"),
        (Page::Studio, "Display Studio", "Design • Edit • Create", "studio"),
        (Page::Studio2, "Sensor Studio 2", "Widgets • Gauges • HWiNFO", "gauge"),
        (Page::Displays, "Display Controls", "Media • Output • FPS", "sliders"),
        (Page::Devices, "Supported Devices", "Models • Status • Rates", "devices"),
        (Page::Media, "Media Library", "Images • Videos • GIFs", "image"),
        (Page::Themes, "Themes", "Browse • Import • Export", "themes"),
        (Page::Profiles, "Profiles", "Layouts & Presets", "profiles"),
        (Page::Monitor, "Hardware Monitor", "CPU • GPU • RAM • Sensors", "cpu"),
        (Page::Performance, "Performance", "FPS • Usage • Frame Time", "activity"),
        (Page::Settings, "Settings", "App • Devices • Options", "settings"),
    ];
    pub fn key(self) -> &'static str {
        match self { Page::Home => "home", Page::Studio => "studio", Page::Studio2 => "studio2", Page::Displays => "displays", Page::Devices => "devices", Page::Media => "media", Page::Themes => "themes", Page::Profiles => "profiles", Page::Monitor => "monitor", Page::Performance => "performance", Page::Settings => "settings", Page::Diagnostics => "diagnostics" }
    }
    pub fn from_key(k: &str) -> Option<Page> { Page::ALL.iter().copied().find(|p| p.key() == k) }
    /// (white words, accent words, subtitle)
    pub fn title(self) -> (&'static str, &'static str, &'static str) {
        match self {
            Page::Home => ("ONI", "Dashboard", "Your displays, live sensors and recent work at a glance."),
            Page::Studio => ("Display", "Studio", "Create and customize your LCD display with photos, videos, GIFs and live sensors."),
            Page::Studio2 => ("Sensor", "Studio 2", "Visual widgets, gauges, graphs and HWiNFO sensors for each LCD."),
            Page::Displays => ("Display", "Controls", "Media, output mode, fit, frame rate and brightness for every connected LCD."),
            Page::Devices => ("Supported", "Devices", "Verified LCDs with live state and measured frame rates, plus every model in ONI's support catalog."),
            Page::Media => ("Media", "Library", "Photos, videos and GIFs for every connected display."),
            Page::Themes => ("Sensor", "Themes", "Browse, apply, import and export live sensor dashboards."),
            Page::Profiles => ("Display", "Profiles", "Saved media, output mode and brightness for each display."),
            Page::Monitor => ("Hardware", "Monitor", "Every live sensor, grouped by device, with short history."),
            Page::Performance => ("Performance", "", "Live CPU, memory and frame rates of ONI and every LCD session."),
            Page::Settings => ("Settings", "", "Startup, playback, sensors, appearance and defaults."),
            Page::Diagnostics => ("Diagnostics", "", "Devices, sessions, workers, decoders, providers and application paths."),
        }
    }
    pub fn full_banner(self) -> bool { matches!(self, Page::Home | Page::Studio) }
    pub fn rail_index(self) -> Option<usize> { Page::RAIL.iter().position(|(p, ..)| *p == self) }
}

/// The search fields of the interface.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SearchBox { Media, Themes }

/// Window-wide interface state.
pub struct OniApp {
    pub model: Box<dyn UiModel>,
    pub page: Page,
    previous_rail: Option<usize>,
    pub palette: Palette,
    pub draft: SettingsState,
    pub selected_display: String,
    pub open_select: Option<SharedString>,
    pub media_filter: usize,
    pub selected_media: usize,
    pub theme_filter: usize,
    pub selected_theme: usize,
    pub studio_tab: usize,
    pub inspector_tab: usize,
    pub status: Option<SharedString>,
    status_until: Option<Instant>,
    pub maximized: bool,
    /// Theme picked in Hardware Monitor's "LCD Layouts" (by name).
    pub monitor_theme: Option<String>,
    media_search: Option<Entity<TextInput>>,
    theme_search: Option<Entity<TextInput>>,
    /// Profiles page: name for "Save current as new" and the inline rename field.
    pub profile_name: Option<Entity<TextInput>>,
    pub profile_rename: Option<Entity<TextInput>>,
    /// Profile whose card shows the rename field.
    pub renaming_profile: Option<String>,
    /// Profile whose Delete was clicked once (second click deletes).
    pub confirm_delete: Option<String>,
    seen_generation: u64,
    /// Window geometry waiting to be saved (sent once the window has stopped moving).
    pending_geometry: Option<(Vec<i64>, bool, Instant)>,
    /// Display Studio / Sensor Studio 2 editors (crate::studio).
    pub studio: crate::studio::StudioState,
}

impl OniApp {
    pub fn new(model: Box<dyn UiModel>) -> Self {
        let draft = model.settings();
        let palette = Palette::for_theme(&draft.theme_name);
        let selected_display = model.displays().first().map(|d| d.id.clone()).unwrap_or_default();
        Self {
            model, page: Page::Home, previous_rail: Some(0), palette, draft, selected_display, open_select: None, media_filter: 0, selected_media: 0, theme_filter: 0, selected_theme: 0,
            studio_tab: 0, inspector_tab: 0, status: None, status_until: None, maximized: false, monitor_theme: None, media_search: None, theme_search: None, profile_name: None, profile_rename: None, renaming_profile: None, confirm_delete: None, seen_generation: 0, pending_geometry: None,
            studio: Default::default(),
        }
    }

    /// Live wiring for a real window: search fields and the refresh loop that repaints when the
    /// engine publishes new state (sensor values, frame rates, connection changes).
    pub fn attach(&mut self, cx: &mut Context<Self>) {
        let media = cx.new(|cx| TextInput::new("Search media…", cx));
        let themes = cx.new(|cx| TextInput::new("Search themes…", cx));
        for input in [&media, &themes] {
            cx.observe(input, |this, _, cx| { this.selected_media = 0; this.selected_theme = 0; cx.notify(); }).detach();
        }
        self.media_search = Some(media);
        self.theme_search = Some(themes);
        let pname = cx.new(|cx| TextInput::new("New profile name…", cx));
        let rename = cx.new(|cx| TextInput::new("Profile name", cx));
        cx.observe(&pname, |_, _, cx| cx.notify()).detach();
        self.profile_name = Some(pname);
        self.profile_rename = Some(rename);
        self.recolor_inputs(cx);
        cx.spawn(async move |this, cx| loop {
            cx.background_executor().timer(Duration::from_millis(200)).await;
            if this.update(cx, |app, cx| app.tick(cx)).is_err() {
                break;
            }
        })
        .detach();
    }

    /// Remember where the window is (gui.py `remember_window_position`): moves and resizes are
    /// saved once the window has been still for a moment; closing saves at once.
    pub fn track_placement(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        cx.observe_window_bounds(window, |this, window, cx| {
            this.maximized = window.is_maximized();
            if let Some((g, max)) = crate::placement::current(window, cx) {
                this.pending_geometry = Some((g, max, Instant::now()));
            }
        })
        .detach();
    }

    /// Save the window's geometry now (close / hide to tray / exit).
    pub fn save_placement(&mut self, window: &Window, cx: &App) {
        self.pending_geometry = None;
        if let Some((g, max)) = crate::placement::current(window, cx) {
            self.model.send(Command::SaveWindowGeometry(g, max));
        }
    }

    fn recolor_inputs(&mut self, cx: &mut Context<Self>) {
        let p = self.palette;
        for input in [&self.media_search, &self.theme_search, &self.profile_name, &self.profile_rename].into_iter().flatten() {
            input.update(cx, |i, cx| { i.set_colors(p.faint.into(), hsla(p.accent, 0.35), p.accent_hi.into()); cx.notify(); });
        }
    }

    /// Engine → interface: repaint on new state, show status messages, follow navigation requests.
    pub fn tick(&mut self, cx: &mut Context<Self>) {
        let generation = self.model.generation();
        let mut dirty = generation != self.seen_generation;
        self.seen_generation = generation;
        for event in self.model.take_events() {
            match event {
                UiEvent::Status(m) => self.flash(m),
                UiEvent::Navigate(key) => if let Some(page) = Page::from_key(key) {
                    // "Edit in Display Studio" / "New Theme": open the theme the engine named
                    if page == Page::Studio && let Some(id) = self.model.editing_theme() { self.studio.ds().open(&id); }
                    self.navigate(page, cx)
                },
            }
            dirty = true;
        }
        if self.pending_geometry.as_ref().is_some_and(|(_, _, t)| t.elapsed() >= Duration::from_millis(700))
            && let Some((g, max, _)) = self.pending_geometry.take() {
            self.model.send(Command::SaveWindowGeometry(g, max));
        }
        if self.status_until.is_some_and(|t| Instant::now() >= t) {
            self.status = None;
            self.status_until = None;
            dirty = true;
        }
        if !self.model.displays().iter().any(|d| d.id == self.selected_display)
            && let Some(first) = self.model.displays().first() { self.selected_display = first.id.clone(); dirty = true; }
        if dirty { cx.notify(); }
    }

    /// A short status line (bottom right), cleared after a few seconds.
    pub fn flash(&mut self, message: impl Into<SharedString>) {
        self.status = Some(message.into());
        self.status_until = Some(Instant::now() + Duration::from_secs(4));
    }

    /// Lower-case search text of a field ("" without a live field).
    pub fn search_text(&self, which: SearchBox, cx: &App) -> String {
        let input = match which { SearchBox::Media => &self.media_search, SearchBox::Themes => &self.theme_search };
        input.as_ref().map(|i| i.read(cx).text().trim().to_lowercase()).unwrap_or_default()
    }

    /// The search field (a real text input in the app; the static look in screenshots).
    pub fn search_box(&self, which: SearchBox, placeholder: &str) -> AnyElement {
        let p = self.palette;
        let input = match which { SearchBox::Media => &self.media_search, SearchBox::Themes => &self.theme_search };
        match input {
            Some(i) => div().flex().items_center().gap(ui::s(8.0)).h(ui::s(36.0)).px(ui::s(12.0)).rounded(ui::s(9.0)).border_1().border_color(hsla(p.border, 1.0)).bg(hsla(p.bg, 0.7))
                .text_size(ui::s(13.0)).text_color(p.text)
                .child(icon("search", 15.0, p.faint)).child(i.clone()).into_any_element(),
            None => ui::field(placeholder, "", Some("search"), &p).into_any_element(),
        }
    }

    /// A boxed text field around an input (static look without a live input, as in screenshots).
    pub fn input_box(&self, input: Option<&Entity<TextInput>>, placeholder: &str, value: &str, icon_name: Option<&str>) -> AnyElement {
        let p = self.palette;
        match input {
            Some(i) => div().flex().flex_1().items_center().gap(ui::s(8.0)).h(ui::s(36.0)).px(ui::s(12.0)).rounded(ui::s(9.0)).border_1().border_color(hsla(p.border, 1.0)).bg(hsla(p.bg, 0.7))
                .text_size(ui::s(13.0)).text_color(p.text)
                .children(icon_name.map(|n| icon(n, 15.0, p.faint))).child(i.clone()).into_any_element(),
            None => ui::field(placeholder, value, icon_name, &p).flex_1().into_any_element(),
        }
    }

    pub fn navigate(&mut self, page: Page, cx: &mut Context<Self>) {
        if page != self.page {
            self.previous_rail = self.page.rail_index();
            self.page = page;
            self.open_select = None;
            cx.notify();
        }
    }

    /// Open a page without the rail animation (start-up, restoring the last page, screenshots).
    pub fn open_page(&mut self, page: Page) {
        self.page = page;
        self.previous_rail = page.rail_index();
        self.open_select = None;
    }

    pub fn send(&mut self, command: Command, cx: &mut Context<Self>) {
        match &command {
            Command::SaveSettings(s) => {
                self.palette = Palette::for_theme(&s.theme_name);
                self.recolor_inputs(cx);
            }
            Command::EditTheme(id) => {
                self.studio.ds().open(id);
                self.navigate(Page::Studio, cx);
            }
            Command::CopyReport => {
                cx.write_to_clipboard(ClipboardItem::new_string(self.model.diagnostics()));
                self.flash("Diagnostics report copied");
            }
            Command::Quit => {
                // graceful: settings saved and LCD sessions closed before the process exits
                self.model.shutdown();
                cx.quit();
                return;
            }
            _ => {}
        }
        self.model.send(command);
        cx.notify();
    }

    /// Theme previews switch immediately; the choice is stored with "Save Settings" like the Python page.
    pub fn set_theme(&mut self, name: &str, cx: &mut Context<Self>) {
        self.draft.theme_name = name.to_string();
        self.palette = Palette::for_theme(name);
        self.recolor_inputs(cx);
        cx.notify();
    }

    pub fn go(&self, page: Page, cx: &mut Context<Self>) -> impl Fn(&ClickEvent, &mut Window, &mut App) + 'static {
        cx.listener(move |this, _, _, cx| this.navigate(page, cx))
    }

    pub fn cmd(&self, command: Command, cx: &mut Context<Self>) -> impl Fn(&ClickEvent, &mut Window, &mut App) + 'static {
        cx.listener(move |this, _, _, cx| this.send(command.clone(), cx))
    }

    /// Drop-down: trigger plus (when open) a floating list. `pick` gets the chosen index.
    pub fn select(&self, id: &str, current: &str, options: Vec<String>, width: Option<f32>, cx: &mut Context<Self>, pick: impl Fn(&mut OniApp, usize, &mut Context<OniApp>) + 'static) -> AnyElement {
        let p = self.palette;
        let id: SharedString = id.to_string().into();
        let open = self.open_select.as_ref() == Some(&id);
        let toggle_id = id.clone();
        let pick = Rc::new(pick);
        let mut trigger = div().id(id.clone()).flex().items_center().justify_between().gap(s(8.0)).h(s(36.0)).px(s(12.0)).rounded(s(9.0))
            .border_1().border_color(if open { p.accent.into() } else { hsla(p.border, 1.0) }).bg(hsla(p.bg, 0.7)).cursor_pointer()
            .child(text(current.to_string(), 13.0, FontWeight::NORMAL, p.text).truncate())
            .child(icon("chevron-down", 14.0, p.muted))
            .on_click(cx.listener(move |this, _, _, cx| { this.open_select = if this.open_select.as_ref() == Some(&toggle_id) { None } else { Some(toggle_id.clone()) }; cx.notify(); }));
        trigger = match width { Some(w) => trigger.w(s(w)), None => trigger.w_full() };
        let mut root = div().relative().child(trigger);
        if let Some(w) = width { root = root.w(s(w)); } else { root = root.w_full(); }
        if open {
            let items = options.iter().enumerate().map(|(i, label)| {
                let pick = pick.clone();
                let selected = label == current;
                let hover = hsla(p.border, 0.9);
                div().id(SharedString::from(format!("{id}-opt-{i}"))).px(s(12.0)).py(s(8.0)).rounded(s(7.0)).text_size(s(13.0)).cursor_pointer()
                    .text_color(if selected { p.accent_hi } else { p.text }).when(selected, |d| d.bg(hsla(p.accent, 0.18)))
                    .hover(move |st| st.bg(hover))
                    .child(label.clone())
                    .on_click(cx.listener(move |this, _, _, cx| { this.open_select = None; pick(this, i, cx); cx.notify(); }))
            });
            let menu = div().id(SharedString::from(format!("{id}-menu"))).occlude().mt(s(4.0)).p(s(5.0)).rounded(s(10.0)).border_1().border_color(p.border).bg(p.panel_2)
                .shadow(vec![gpui::BoxShadow { color: hsla(p.bg, 0.8), offset: point(px(0.), s(10.0)), blur_radius: s(28.0), spread_radius: px(0.), inset: false }])
                .min_w(s(width.unwrap_or(200.0))).max_h(s(320.0)).overflow_y_scroll().flex().flex_col().children(items);
            root = root.child(deferred(anchored().child(div().pt(s(38.0)).child(menu))).with_priority(10));
        }
        root.into_any_element()
    }

    fn rail(&self, cx: &mut Context<Self>) -> impl IntoElement {
        let p = self.palette;
        let current = self.page.rail_index();
        let nav_h = 60.0;
        let gap = 6.0;
        let items = Page::RAIL.iter().enumerate().map(|(i, (page, title, sub, icon_name))| {
            let active = Some(i) == current;
            let page = *page;
            let hover = hsla(p.panel_2, 0.8);
            div().id(SharedString::from(format!("nav-{}", page.key()))).flex().items_center().gap(s(11.0)).h(s(nav_h)).px(s(9.0)).rounded(s(12.0)).cursor_pointer()
                .when(!active, |d| d.hover(move |st| st.bg(hover)))
                .child(div().flex_none().size(s(42.0)).rounded(s(11.0)).flex().items_center().justify_center()
                    .when(active, |d| d.bg(linear_gradient(135.0, linear_color_stop(p.tint(0x60a5fa), 0.0), linear_color_stop(p.accent, 1.0))))
                    .when(!active, |d| d.bg(hsla(p.panel_2, 0.9)).border_1().border_color(hsla(p.border_soft, 1.0)))
                    .child(icon(icon_name, 19.0, if active { Hsla::from(p.on_accent) } else { p.accent_hi.into() })))
                .child(div().flex().flex_col().min_w_0().gap(s(1.0))
                    .child(text(*title, 15.0, FontWeight::SEMIBOLD, if active { Hsla::from(p.on_accent) } else { gpui::white() }).truncate())
                    .child(text(*sub, 10.5, FontWeight::NORMAL, if active { if p.on_accent == gpui::rgb(0xffffff) { p.tint(0xede4ff) } else { p.on_accent } } else { p.muted }).truncate()))
                .on_click(cx.listener(move |this, _, _, cx| this.navigate(page, cx)))
        });
        // one glow slides between destinations
        let glow = current.map(|i| {
            let from = self.previous_rail.unwrap_or(i) as f32;
            let to = i as f32;
            let step = nav_h + gap;
            div().absolute().left_0().right_0().h(s(nav_h)).rounded(s(12.0))
                .bg(linear_gradient(90.0, linear_color_stop(hsla(p.accent, 0.9), 0.0), linear_color_stop(hsla(p.accent_2, 0.75), 1.0)))
                .border_1().border_color(hsla(p.accent_hi, 0.6))
                .shadow(vec![gpui::BoxShadow { color: hsla(p.accent, 0.45), offset: point(px(0.), s(6.0)), blur_radius: s(22.0), spread_radius: px(0.), inset: false }])
                .with_animation(SharedString::from(format!("glow-{i}")), Animation::new(Duration::from_millis(260)).with_easing(ease_out_quint()), move |el, t| {
                    el.top(s((from + (to - from) * t) * step))
                })
        });
        let connected = self.model.displays().iter().filter(|d| d.connected).count();
        let logo = art::image("logo-mask", &p);
        div().flex_none().w(s(250.0)).h_full().flex().flex_col().pt(s(16.0)).pb(s(12.0)).pl(s(14.0)).pr(s(10.0)).gap(s(6.0))
            .bg(linear_gradient(180.0, linear_color_stop(p.tint(0x120a26), 0.0), linear_color_stop(p.bg, 1.0)))
            .border_r_1().border_color(hsla(p.border_soft, 1.0))
            // brand
            .child(div().id("brand").flex().items_start().gap(s(6.0)).h(s(140.0)).pl(s(6.0)).window_control_area(WindowControlArea::Drag)
                .child(img(logo).h(s(120.0)).w(s(90.0)))
                .child(div().flex().flex_col().pt(s(6.0))
                    .child(div().text_size(s(54.0)).font_family("Inter Display").font_weight(FontWeight::EXTRA_BOLD).line_height(s(56.0))
                        .text_color(p.accent_2).child("ONI"))
                    .child(text("THERMALRIGHT", 13.0, FontWeight::MEDIUM, p.tint(0xece6ff)))
                    .child(text("LCD CONTROL", 13.0, FontWeight::MEDIUM, p.tint(0xece6ff)))
                    .child(div().mt(s(8.0)).flex_none().px(s(10.0)).h(s(24.0)).flex().items_center().rounded(s(7.0)).border_1().border_color(p.border).bg(p.glass)
                        .text_size(s(12.0)).text_color(gpui::white()).child(format!("{} Studio", self.model.version())))))
            .child(div().h(s(4.0)))
            .child(div().relative().flex().flex_col().gap(s(gap)).children(glow).children(items))
            .child(div().flex_1())
            .child(div().id("rail-status").flex().items_center().gap(s(8.0)).rounded(s(12.0)).border_1().border_color(hsla(p.border_soft, 1.0)).bg(hsla(p.panel_2, 0.6)).pl(s(12.0)).pr(s(8.0)).py(s(8.0))
                .child(div().flex().flex_col().flex_1()
                    .child(div().flex().items_center().gap(s(7.0))
                        .child(div().size(s(8.0)).rounded(s(4.0)).bg(if connected > 0 { p.good } else { p.bad }))
                        .child(text("Thermalright LCD", 13.0, FontWeight::SEMIBOLD, gpui::white())))
                    .child(text(if connected > 0 { format!("Connected ({connected})") } else { "Not connected".to_string() }, 12.0, FontWeight::NORMAL, p.muted)))
                .child(ui::icon_button("rail-diag", "diagnostics", 32.0, &p, self.go(Page::Diagnostics, cx)))
                .child(ui::icon_button("rail-settings", "settings", 32.0, &p, self.go(Page::Settings, cx))))
    }

    fn chrome(&self, cx: &mut Context<Self>) -> impl IntoElement {
        let p = self.palette;
        let btn = |id: &'static str, name: &'static str, area: WindowControlArea, danger: bool| {
            let hover: Hsla = if danger { p.bad.into() } else { hsla(p.panel_2, 0.85) };
            div().id(id).flex().items_center().justify_center().w(s(44.0)).h(s(36.0)).rounded(s(8.0)).window_control_area(area).cursor_pointer()
                .hover(move |st| st.bg(hover)).child(icon(name, 16.0, p.text))
        };
        div().absolute().top(s(8.0)).right(s(10.0)).flex().gap(s(2.0))
            .child(btn("win-bell", "bell", WindowControlArea::Drag, false))
            .child(btn("win-min", "win-min", WindowControlArea::Min, false).on_click(|_, window, _| window.minimize_window()))
            .child(btn("win-max", if self.maximized { "win-restore" } else { "win-max" }, WindowControlArea::Max, false).on_click(cx.listener(|this, _, window, cx| { window.zoom_window(); this.maximized = !this.maximized; cx.notify(); })))
            .child(btn("win-close", "win-close", WindowControlArea::Close, true).on_click(cx.listener(|this, _, window, cx| {
                // "Minimize to tray" (default): the window goes away, LCD output keeps running in the background.
                this.save_placement(window, cx);
                if this.model.settings().close_button_behavior == "exit_application" { this.send(Command::Quit, cx); } else { window.remove_window(); }
            })))
    }

    fn banner(&self, width: f32, actions: Vec<AnyElement>, right: Option<AnyElement>) -> impl IntoElement {
        let p = self.palette;
        let full = self.page.full_banner();
        let height = if full { 350.0 } else { 200.0 };
        let sc = ui::scale();
        let image = art::banner(&p, (width * sc).max(1.0) as u32, (height * sc) as u32, (190.0 * sc) as u32, !full);
        let (white, accent, subtitle) = self.page.title();
        let title = div().flex().items_baseline().gap(s(12.0))
            .child(div().text_size(s(if full { 46.0 } else { 34.0 })).font_family("Inter Display").font_weight(FontWeight::EXTRA_BOLD).text_color(p.text).child(white))
            .when(!accent.is_empty(), |d| d.child(div().text_size(s(if full { 46.0 } else { 34.0 })).font_family("Inter Display").font_weight(FontWeight::EXTRA_BOLD)
                .text_color(p.accent_hi).child(accent)));
        let title_block = div().flex().flex_col().gap(s(6.0)).child(title)
            .child(text(subtitle, 14.0, FontWeight::NORMAL, p.muted).max_w(s(if full { 620.0 } else { 390.0 })))
            .child(div().flex().gap(s(10.0)).mt(s(10.0)).children(actions));
        let content = if full {
            div().absolute().left(s(22.0)).right(s(22.0)).bottom(s(0.0)).flex().items_end().justify_between().gap(s(16.0))
                .child(div().flex_none().rounded(s(18.0)).border_1().border_color(hsla(p.border, 0.7))
                    .bg(linear_gradient(180.0, linear_color_stop(hsla(p.tint(0x1b0f3b), 0.82), 0.0), linear_color_stop(hsla(p.panel, 0.92), 1.0)))
                    .px(s(26.0)).pt(s(18.0)).pb(s(16.0)).child(title_block))
                .children(right)
        } else {
            div().absolute().left(s(28.0)).right(s(24.0)).bottom(s(20.0)).flex().items_end().justify_between().child(title_block).children(right)
        };
        div().id("banner").relative().flex_none().w_full().h(s(height)).window_control_area(WindowControlArea::Drag)
            .child(img(image).absolute().top_0().left_0().w_full().h(s(height)))
            .child(content)
    }
}

impl OniApp {
    /// "Classic" layout (Settings → Layout): the older sidebar shell — compact text navigation and a
    /// plain title bar instead of the artwork banner — around the same pages.
    fn classic_rail(&self, cx: &mut Context<Self>) -> impl IntoElement {
        let p = self.palette;
        let current = self.page.rail_index();
        let connected = self.model.displays().iter().filter(|d| d.connected).count();
        // settings.sidebar_expanded: full navigation or a compact icon rail
        let expanded = self.draft.sidebar_expanded;
        let items = Page::RAIL.iter().enumerate().map(|(i, (page, title, _, icon_name))| {
            let active = Some(i) == current;
            let page = *page;
            let hover = hsla(p.panel_2, 0.8);
            div().id(SharedString::from(format!("cnav-{}", page.key()))).flex().items_center().gap(s(10.0)).h(s(38.0)).pl(s(if expanded { 12.0 } else { 20.0 })).pr(s(8.0)).cursor_pointer()
                .border_l_2().border_color(if active { Hsla::from(p.accent_hi) } else { gpui::transparent_black() })
                .when(active, |d| d.bg(hsla(p.accent, 0.16)))
                .when(!active, |d| d.hover(move |st| st.bg(hover)))
                .child(icon(icon_name, 16.0, if active { Hsla::from(p.accent_hi) } else { p.muted.into() }))
                .when(expanded, |d| d.child(text(*title, 13.5, if active { FontWeight::SEMIBOLD } else { FontWeight::NORMAL }, if active { Hsla::from(p.text) } else { p.muted.into() }).truncate()))
                .on_click(cx.listener(move |this, _, _, cx| this.navigate(page, cx)))
        });
        div().flex_none().w(s(if expanded { 212.0 } else { 64.0 })).h_full().flex().flex_col().bg(p.panel).border_r_1().border_color(hsla(p.border_soft, 1.0))
            .child(div().id("cbrand").flex().items_center().gap(s(8.0)).h(s(64.0)).px(s(16.0)).window_control_area(WindowControlArea::Drag)
                .child(div().text_size(s(if expanded { 26.0 } else { 20.0 })).font_family("Inter Display").font_weight(FontWeight::EXTRA_BOLD).text_color(p.accent_2).child("ONI"))
                .when(expanded, |d| d.child(div().flex().flex_col().child(text("Thermal LCD Control", 11.5, FontWeight::MEDIUM, p.text)).child(text(self.model.version().to_string(), 10.5, FontWeight::NORMAL, p.faint)))))
            .child(div().flex().flex_col().gap(s(2.0)).py(s(6.0)).children(items))
            .child(div().flex_1())
            .child(div().flex().items_center().gap(s(8.0)).px(s(if expanded { 16.0 } else { 8.0 })).py(s(12.0)).when(!expanded, |d| d.flex_col()).border_t_1().border_color(hsla(p.border_soft, 1.0))
                .child(div().size(s(8.0)).rounded(s(4.0)).bg(if connected > 0 { p.good } else { p.bad }))
                .when(expanded, |d| d.child(text(if connected > 0 { format!("{connected} display(s) connected") } else { "No display connected".to_string() }, 12.0, FontWeight::NORMAL, p.muted).flex_1()))
                .child(ui::icon_button("crail-settings", "settings", 28.0, &p, self.go(Page::Settings, cx))))
    }

    fn classic_header(&self, actions: Vec<AnyElement>, right: Option<AnyElement>) -> impl IntoElement {
        let p = self.palette;
        let (white, accent, subtitle) = self.page.title();
        let title = if accent.is_empty() { white.to_string() } else { format!("{white} {accent}") };
        div().id("cheader").flex_none().w_full().flex().items_end().justify_between().gap(s(16.0)).px(s(24.0)).pt(s(18.0)).pb(s(14.0))
            .border_b_1().border_color(hsla(p.border_soft, 1.0)).window_control_area(WindowControlArea::Drag)
            .child(div().flex().flex_col().gap(s(4.0)).pr(s(150.0))
                .child(text(title, 24.0, FontWeight::BOLD, p.text))
                .child(text(subtitle, 13.0, FontWeight::NORMAL, p.muted))
                .child(div().flex().gap(s(8.0)).mt(s(8.0)).children(actions)))
            .children(right)
    }

    pub fn classic(&self) -> bool { self.draft.classic_layout && self.model.settings().classic_layout }
}

impl Render for OniApp {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        if self.classic() {
            let vp = window.viewport_size();
            ui::set_scale((f32::from(vp.width) / 1672.0).min(f32::from(vp.height) / 941.0).clamp(0.78, 1.6));
            let p = self.palette;
            let (actions, right) = crate::pages::banner_parts(self, cx);
            let body = crate::pages::render_page(self, window, cx);
            return div().id("oni-root").size_full().flex().bg(p.bg).font_family("Inter").text_color(p.text).relative()
                .on_mouse_down(MouseButton::Left, cx.listener(|this, _, _, cx| { if this.open_select.is_some() { this.open_select = None; cx.notify(); } }))
                .child(self.classic_rail(cx))
                .child(div().flex_1().h_full().flex().flex_col().min_w_0()
                    .child(self.classic_header(actions, right))
                    .child(div().id("page-scroll").flex_1().overflow_y_scroll().px(s(22.0)).pt(s(18.0)).pb(s(24.0)).child(body)))
                .child(self.chrome(cx))
                .children(self.status.clone().map(|m| div().absolute().bottom(s(18.0)).right(s(24.0)).px(s(14.0)).py(s(9.0)).rounded(s(10.0)).bg(p.panel_2).border_1().border_color(p.border).text_size(s(13.0)).text_color(p.good).child(m)))
                .into_any_element();
        }
        let vp = window.viewport_size();
        let (w, h) = (f32::from(vp.width), f32::from(vp.height));
        ui::set_scale((w / 1672.0).min(h / 941.0).clamp(0.78, 1.6));
        let sc = ui::scale();
        let p = self.palette;
        let main_w = w / sc - 250.0;
        let (actions, right) = crate::pages::banner_parts(self, cx);
        let body = crate::pages::render_page(self, window, cx);
        div().id("oni-root").size_full().flex().bg(p.bg).font_family("Inter").text_color(p.text).relative()
            .on_mouse_down(MouseButton::Left, cx.listener(|this, _, _, cx| { if this.open_select.is_some() { this.open_select = None; cx.notify(); } }))
            .child(self.rail(cx))
            .child(div().flex_1().h_full().flex().flex_col().min_w_0()
                .child(self.banner(main_w, actions, right))
                .child(div().id("page-scroll").flex_1().overflow_y_scroll().px(s(22.0)).pt(s(18.0)).pb(s(24.0)).child(body)))
            .child(self.chrome(cx))
            .children(self.status.clone().map(|m| div().absolute().bottom(s(18.0)).right(s(24.0)).px(s(14.0)).py(s(9.0)).rounded(s(10.0)).bg(p.panel_2).border_1().border_color(p.border).text_size(s(13.0)).text_color(p.good).child(m)))
            .into_any_element()
    }
}

pub fn kind_for(active: bool) -> Kind { if active { Kind::Primary } else { Kind::Normal } }
