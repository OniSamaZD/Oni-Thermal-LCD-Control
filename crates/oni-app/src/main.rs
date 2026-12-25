#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]
//! `oni` — the desktop app.
//!
//! * `--start-minimized` / `--start-to-tray` (Windows startup): LCD output starts, no window is
//!   created; the tray icon opens it.
//! * A second launch opens (or raises) the running instance's window instead of starting again.
//! * `--quit` asks the running instance to exit gracefully (settings saved, LCD sessions closed).

use std::sync::{Arc, Mutex};
use std::time::Duration;

use gpui::{App, Bounds, Global, GraphicalEnvironment, TitlebarOptions, WindowBounds, WindowDecorations, WindowHandle, WindowOptions, WindowingRequest, point, prelude::*, px, size};
use gpui_platform::application;
use oni_app::app::OniApp;
use oni_app::live::{LiveModel, LiveOptions};
use oni_app::model::{Command, UiModel};
use oni_core::single_instance::{Acquire, InstanceGuard, acquire_or_message, instance_name};

/// App-wide state: the one backend, the window (if open) and messages from second launches.
struct Shell {
    model: LiveModel,
    window: Option<WindowHandle<OniApp>>,
    opening: bool,
    fonts_loaded: bool,
    inbox: Arc<Mutex<Vec<String>>>,
    _instance: Option<InstanceGuard>,
    #[cfg(windows)]
    _tray: Option<oni_app::tray::Tray>,
}

impl Global for Shell {}

fn open_main_window(cx: &mut App) {
    // raise the existing window when there is one
    if let Some(handle) = cx.global::<Shell>().window
        && handle.update(cx, |_, window, _| window.activate_window()).is_ok() {
            return;
        }
    if cx.global::<Shell>().opening {
        return;
    }
    cx.global_mut::<Shell>().opening = true;
    if !cx.global::<Shell>().fonts_loaded {
        // interface-only resources load with the first window, never at a tray start
        cx.text_system().add_fonts(oni_app::fonts()).ok();
        cx.global_mut::<Shell>().fonts_loaded = true;
    }
    if cx.graphical_environment().is_none() {
        // started (or returned) headless: attach the GPU first, then open
        let attach = cx.request_windowing(WindowingRequest::Windowed(GraphicalEnvironment::detect()));
        cx.spawn(async move |cx| {
            let result = attach.await;
            cx.update(|cx| {
                cx.global_mut::<Shell>().opening = false;
                match result {
                    Ok(()) => open_main_window(cx),
                    Err(e) => eprintln!("could not attach graphics: {e:#}"),
                }
            });
        })
        .detach();
        return;
    }
    let model = cx.global::<Shell>().model.clone();
    // gui.py: reopen where it was last placed (saved monitor), clamped onto a visible monitor;
    // otherwise the default size on the monitor under the cursor.
    use oni_app::model::UiModel;
    let saved = model.window_geometry();
    let (display_id, bounds) = match oni_app::placement::window_options(saved.as_deref(), cx) {
        Some((d, b)) => (Some(d), b),
        None => (None, Bounds::centered(None, size(px(1672.0), px(941.0)), cx)),
    };
    let opened = cx.open_window(
        WindowOptions {
            window_bounds: Some(WindowBounds::Windowed(bounds)),
            display_id,
            titlebar: Some(TitlebarOptions { title: Some("ONI Thermal LCD Control".into()), appears_transparent: true, traffic_light_position: Some(point(px(12.0), px(12.0))) }),
            window_decorations: Some(WindowDecorations::Client),
            window_min_size: Some(size(px(1180.0), px(720.0))),
            app_id: Some("OniThermalLcd".into()),
            ..Default::default()
        },
        move |window, cx| cx.new(|cx| {
            let mut app = OniApp::new(Box::new(model.clone()));
            // Display Studio / Sensor Studio 2 "Apply / Send to LCD" go to the real panels
            app.studio.host = Box::new(oni_app::live::LiveStudioHost::new(model));
            app.attach(cx);
            app.track_placement(window, cx);
            app
        }),
    );
    cx.spawn(async move |cx| {
        let result = opened.await;
        cx.update(|cx| {
            let shell = cx.global_mut::<Shell>();
            shell.opening = false;
            match result {
                Ok(handle) => {
                    shell.window = Some(handle);
                    shell.model.set_ui_active(true);
                    cx.activate(true);
                }
                Err(e) => eprintln!("could not open the window: {e:#}"),
            }
        });
    })
    .detach();
}

/// Open the window (if needed) and switch to the page with this rail key ("settings", "studio2", ...).
fn show_page(cx: &mut App, key: String) {
    let Some(page) = oni_app::app::Page::ALL.into_iter().find(|p| p.key() == key) else { return };
    open_main_window(cx);
    cx.spawn(async move |cx| {
        for _ in 0..50 {
            let handle = cx.update(|cx| cx.global::<Shell>().window);
            if let Some(h) = handle {
                let _ = h.update(cx, |app, _window, cx| app.navigate(page, cx));
                return;
            }
            cx.background_executor().timer(Duration::from_millis(100)).await;
        }
    })
    .detach();
}

/// Exit for real: stop LCD output gracefully, then the process.
fn quit(cx: &mut App) {
    // remember where the window was (tray Exit / `--quit` / second-launch quit)
    if let Some(handle) = cx.global::<Shell>().window {
        let _ = handle.update(cx, |app, window, cx| app.save_placement(window, cx));
    }
    let mut model = cx.global::<Shell>().model.clone();
    model.shutdown();
    cx.quit();
}

/// The window was closed / hidden to the tray: no interface work until it opens again. The GPU
/// session (and its vsync thread) is released, UI caches are dropped, the backend goes lean and
/// trims the working set (paint_memory.py).
fn window_gone(cx: &mut App) {
    let shell = cx.global_mut::<Shell>();
    shell.window = None;
    shell.model.set_ui_active(false);
    oni_app::art::clear_caches();
    if cx.graphical_environment().is_some() {
        cx.request_windowing(WindowingRequest::Headless).detach();
    }
}

/// Second launches, tray clicks and menu items.
fn poll(cx: &mut App) {
    if cx.global::<Shell>().window.is_some() && !cx.global::<Shell>().opening && cx.windows().is_empty() {
        window_gone(cx);
    }
    let messages: Vec<String> = std::mem::take(&mut *cx.global::<Shell>().inbox.lock().unwrap());
    for m in messages {
        match m.as_str() {
            "activate" => open_main_window(cx),
            "quit" => return quit(cx),
            other => {
                if let Some(key) = other.strip_prefix("page:") {
                    show_page(cx, key.to_string());
                }
            }
        }
    }
    #[cfg(windows)]
    {
        use oni_app::tray::TrayAction;
        for action in oni_app::tray::poll() {
            match action {
                TrayAction::Open => open_main_window(cx),
                TrayAction::PauseAll => { let mut m = cx.global::<Shell>().model.clone(); m.send(Command::PauseAll); }
                TrayAction::Exit => return quit(cx),
            }
        }
    }
    #[cfg(not(windows))]
    let _ = Command::PauseAll;
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let hidden = oni_app::hidden_launch(&args);
    let quit_request = args.iter().any(|a| a == "--quit");
    // `--page <key>`: open the window on that page (also forwarded to a running ONI)
    let page_arg = args.iter().position(|a| a == "--page").and_then(|i| args.get(i + 1)).cloned();
    let message = if quit_request { "quit".to_string() } else if let Some(p) = &page_arg { format!("page:{p}") } else { "activate".to_string() };
    let inbox: Arc<Mutex<Vec<String>>> = Arc::default();
    let sink = inbox.clone();
    let instance = match acquire_or_message(&instance_name(), &message, move |m| sink.lock().unwrap().push(m.to_string())) {
        Ok(Acquire::Primary(guard)) => Some(guard),
        Ok(Acquire::Secondary { .. }) => return, // the running ONI opens its window (or quits)
        Err(_) => None,                          // no single-instance support: still run
    };
    if quit_request {
        return; // nothing was running
    }
    // Windows startup (tray only) starts headless: no GPU device, no vsync thread until a window opens.
    let windowing = if hidden { WindowingRequest::Headless } else { WindowingRequest::Windowed(GraphicalEnvironment::detect()) };
    application().with_assets(oni_app::icons::Assets).with_windowing(windowing).run(move |cx: &mut App| {
        oni_app::text_input::bind_keys(cx);
        // Closing the window hides ONI to the tray; only "Exit" (tray / close-button setting) quits.
        cx.set_quit_mode(gpui::QuitMode::Explicit);
        let mut options = LiveOptions::system();
        options.start_hidden = hidden;
        let model = LiveModel::start(options);
        cx.set_global(Shell {
            model,
            window: None,
            opening: false,
            fonts_loaded: false,
            inbox,
            _instance: instance,
            #[cfg(windows)]
            _tray: oni_app::tray::Tray::install().map_err(|e| eprintln!("tray: {e}")).ok(),
        });
        cx.spawn(async move |cx| loop {
            // tray / second-launch messages: snappy with a window, a slow tick while in the tray
            let open = cx.update(|cx| cx.global::<Shell>().window.is_some());
            cx.background_executor().timer(Duration::from_millis(if open { 120 } else { 300 })).await;
            cx.update(poll);
        })
        .detach();
        if !hidden {
            open_main_window(cx);
            if let Some(p) = page_arg.clone() {
                show_page(cx, p);
            }
        }
    });
}
