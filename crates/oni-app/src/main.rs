#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]
//! `oni` — the desktop app. `--start-minimized` / `--start-to-tray` start in the background with no
//! window at all (the tray icon opens it).

use gpui::{App, Bounds, TitlebarOptions, WindowBounds, WindowDecorations, WindowOptions, point, prelude::*, px, size};
use gpui_platform::application;
use oni_app::app::OniApp;
use oni_app::model::MockModel;

fn open_main_window(cx: &mut App) {
    let bounds = Bounds::centered(None, size(px(1672.0), px(941.0)), cx);
    cx.open_window(
        WindowOptions {
            window_bounds: Some(WindowBounds::Windowed(bounds)),
            titlebar: Some(TitlebarOptions { title: Some("ONI Thermal LCD Control".into()), appears_transparent: true, traffic_light_position: Some(point(px(12.0), px(12.0))) }),
            window_decorations: Some(WindowDecorations::Client),
            window_min_size: Some(size(px(1180.0), px(720.0))),
            app_id: Some("OniThermalLcd".into()),
            ..Default::default()
        },
        |_, cx| cx.new(|_| OniApp::new(Box::new(MockModel::demo(None, None)))),
    )
    .detach_and_log_err(cx);
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let hidden = oni_app::hidden_launch(&args);
    application().with_assets(oni_app::icons::Assets).run(move |cx: &mut App| {
        cx.text_system().add_fonts(oni_app::fonts()).ok();
        // Closing the window hides ONI to the tray; only "Exit" (tray / close-button setting) quits.
        cx.set_quit_mode(gpui::QuitMode::Explicit);
        if hidden {
            // Background start: LCD output runs, no window is created. The tray icon (engine side) calls
            // open_main_window when the user asks for it.
            return;
        }
        open_main_window(cx);
        cx.activate(true);
    });
}
