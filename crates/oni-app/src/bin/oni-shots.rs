//! Off-screen screenshots of every page in every colour theme (Linux, wgpu headless + lavapipe).
//! oni-shots <out-dir> [WxH,...] [theme,...] [page,...]
use std::sync::Arc;

use gpui::{HeadlessAppContext, prelude::*, px, size};
use oni_app::app::{OniApp, Page};
use oni_app::model::MockModel;
use oni_app::palette::THEME_NAMES;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let out = std::path::PathBuf::from(args.first().cloned().unwrap_or_else(|| "shots".into()));
    std::fs::create_dir_all(&out).unwrap();
    let sizes: Vec<(f32, f32)> = args.get(1).map(|s| s.split(',').filter_map(|x| x.split_once('x')).map(|(a, b)| (a.parse().unwrap(), b.parse().unwrap())).collect()).unwrap_or(vec![(1672.0, 941.0), (1920.0, 1080.0)]);
    let themes: Vec<String> = args.get(2).filter(|s| !s.is_empty() && *s != "all").map(|s| s.split(',').map(String::from).collect()).unwrap_or(THEME_NAMES.map(String::from).to_vec());
    let pages: Vec<Page> = args.get(3).filter(|s| *s != "all").map(|s| s.split(',').filter_map(Page::from_key).collect()).unwrap_or(Page::ALL.to_vec());
    let media = std::env::var("ONI_SHOTS_MEDIA").ok().map(std::path::PathBuf::from);
    let themes_dir = std::env::var("ONI_SHOTS_THEMES").ok().map(std::path::PathBuf::from);
    // ONI_SHOTS_CLASSIC=1: the Classic layout; ONI_SHOTS_LIVE=1: live text inputs / refresh loop as in the app
    let classic = std::env::var("ONI_SHOTS_CLASSIC").as_deref() == Ok("1");
    let live = std::env::var("ONI_SHOTS_LIVE").as_deref() == Ok("1");
    let ts = Arc::new(gpui_renderer_wgpu::CosmicTextSystem::new_without_system_fonts("Inter"));
    let mut cx = HeadlessAppContext::with_platform(ts, Arc::new(oni_app::icons::Assets), gpui_platform::current_headless_renderer);
    cx.update(|cx| { cx.text_system().add_fonts(oni_app::fonts()).unwrap(); });
    for (w, h) in sizes {
        for theme in &themes {
            for page in &pages {
                let (media, themes_dir, theme_c, page) = (media.clone(), themes_dir.clone(), theme.clone(), *page);
                let win = cx.open_window(size(px(w), px(h)), move |_, cx| cx.new(|cx| {
                    let mut model = MockModel::demo(media, themes_dir);
                    model.settings.theme_name = theme_c.clone();
                    model.settings.classic_layout = classic;
                    let mut app = OniApp::new(Box::new(model));
                    app.open_page(page);
                    if matches!(page, Page::Studio | Page::Studio2) { studio_state(&mut app, page, "default"); }
                    if live { app.attach(cx); }
                    app
                })).unwrap();
                cx.run_until_parked();
                std::thread::sleep(std::time::Duration::from_millis(320)); // let the rail glow animation finish
                cx.update_window(win.into(), |_, window, _| window.refresh()).ok();
                cx.run_until_parked();
                let img = cx.capture_screenshot(win.into()).unwrap();
                let name = format!("{}{}-{}-{}x{}.png", if classic { "classic-" } else { "" }, theme.replace(' ', "").to_lowercase(), page.key(), w as u32, h as u32);
                img.save(out.join(&name)).unwrap();
                println!("{name}");
                cx.update_window(win.into(), |_, window, _| window.remove_window()).ok();
            }
            // extra states: the two studio editors, profile prompts, display-control layouts
            for page in pages.iter().copied().filter(|p| matches!(p, Page::Studio | Page::Studio2 | Page::Profiles | Page::Displays)) {
                let states: &[&str] = match page {
                    Page::Studio => &["empty", "selected", "inspector", "686", "context"],
                    Page::Studio2 => &["empty", "selected", "686", "demo"],
                    Page::Profiles => &["pending", "rename"],
                    _ => &["unified", "side"],
                };
                for state in states {
                    let (media, themes_dir, theme_c, st) = (media.clone(), themes_dir.clone(), theme.clone(), state.to_string());
                    let win = cx.open_window(size(px(w), px(h)), move |_, cx| cx.new(|cx| {
                        let mut model = MockModel::demo(media, themes_dir);
                        model.settings.theme_name = theme_c.clone();
                        match st.as_str() {
                            "pending" => model.pending = Some(oni_app::model::PendingImport {
                                name: "Gaming".into(), source_device: "0416:5302".into(), target_device: "0416:5408".into(), compatibility: "mismatch".into(), replaces: true,
                                warnings: vec!["Sensor layout was made for 1280 × 480; positions were scaled.".into()],
                            }),
                            "unified" => { model.settings.display_sync = true; model.settings.unified_sync_view = true; }
                            "side" => model.settings.display_layout = "side_by_side".into(),
                            _ => {}
                        }
                        let mut app = OniApp::new(Box::new(model));
                        app.open_page(page);
                        if st == "rename" { app.renaming_profile = Some("Gaming".into()); app.confirm_delete = Some("Night".into()); }
                        if matches!(page, Page::Studio | Page::Studio2) { studio_state(&mut app, page, &st); }
                        let _ = cx;
                        app
                    })).unwrap();
                    cx.run_until_parked();
                    std::thread::sleep(std::time::Duration::from_millis(320));
                    cx.update_window(win.into(), |_, window, _| window.refresh()).ok();
                    cx.run_until_parked();
                    let img = cx.capture_screenshot(win.into()).unwrap();
                    let name = format!("{}-{}-{state}-{}x{}.png", theme.replace(' ', "").to_lowercase(), page.key(), w as u32, h as u32);
                    img.save(out.join(&name)).unwrap();
                    println!("{name}");
                    cx.update_window(win.into(), |_, window, _| window.remove_window()).ok();
                }
            }
        }
    }
}

/// Studio editors on throw-away folders (never %LOCALAPPDATA%), no timers, in a named state.
fn studio_state(app: &mut OniApp, page: Page, state: &str) {
    use oni_app::studio::StudioState;
    let root = std::env::temp_dir().join("oni-shots-studio").join(format!("{}-{state}", page.key()));
    let _ = std::fs::remove_dir_all(&root);
    let builtin = std::env::var("ONI_SHOTS_THEMES").map(std::path::PathBuf::from)
        .unwrap_or_else(|_| std::path::PathBuf::from(concat!(env!("CARGO_MANIFEST_DIR"), "/../oni-themes/assets/sensor-themes")));
    for d in ["user", "s2"] { std::fs::create_dir_all(root.join(d)).unwrap(); }
    let mut st = StudioState::with_dirs(root.join("user"), builtin, root.join("s2"));
    st.timers = false;
    app.studio = st;
    if page == Page::Studio {
        let ds = app.studio.ds();
        let want = if state == "686" { "686" } else { "916" };
        if let Some(id) = ds.doc.store.list_builtin().iter().map(|t| t.theme.id.clone()).find(|id| id.ends_with(want)) { ds.open(&id); }
        match state {
            "empty" => ds.new_theme("0416:5408"),
            "selected" => {
                ds.selection = ds.layers().iter().rev().take(3).map(|e| e.id.clone()).collect();
                app.studio.ds_left_tab = 2;
            }
            "context" => {
                let id = ds.layers().iter().find(|e| !e.locked && e.visible && e.width > 60.0).map(|e| e.id.clone());
                ds.selection = id.into_iter().collect();
                app.studio.ds_context = Some(gpui::point(px(760.0), px(470.0)));
                app.studio.ds_left_tab = 1;
            }
            "inspector" => {
                let layers = ds.layers(); let id = layers.iter().find(|e| e.r#type.contains("gauge") || e.r#type.contains("bar") || e.r#type == "sensor_value").or(layers.first()).map(|e| e.id.clone());
                ds.selection = id.into_iter().collect();
                app.studio.ds_open_sections = vec!["Geometry", "Appearance", "Sensor", "Gauge / Bar"];
                app.studio.ds_left_tab = 0;
            }
            _ => {}
        }
        app.studio.ds().touch();
    } else {
        let s2 = app.studio.s2();
        let demo = |s2: &mut oni_app::studio::Studio2Editor| {
            for (kind, o) in [("ring", r#"{"x": 40, "y": 40}"#), ("graph", r#"{"x": 360, "y": 60, "grid": true}"#), ("sensor", r#"{"x": 900, "y": 120}"#), ("time", r#"{"x": 1400, "y": 150}"#)] { s2.add_layer(kind, o, None); }
        };
        match state {
            "empty" => {}
            "demo" => s2.create_demo(),
            "686" => { s2.change_display("0416:5302"); demo(s2); }
            "selected" | "default" => { demo(s2); if state == "default" { s2.select(""); } }
            _ => {}
        }
        s2.touch();
    }
}
