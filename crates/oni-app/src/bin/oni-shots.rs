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
        }
    }
}
