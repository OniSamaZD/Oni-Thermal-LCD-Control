//! Line icons (24px grid, 1.8 stroke), served to gpui `svg()` through the asset source.

use std::borrow::Cow;

use gpui::{AssetSource, SharedString};

fn body(name: &str) -> Option<&'static str> {
    Some(match name {
        "home" => r#"<path d="M3.5 10.5 12 4l8.5 6.5"/><path d="M5.5 9v10.5h13V9"/><path d="M10 19.5v-5h4v5"/>"#,
        "studio" => r#"<rect x="3" y="4.5" width="18" height="12" rx="2"/><path d="M8 20h8M12 16.5V20"/><path d="m8 12.5 2.5-3 2 2 3.5-4"/>"#,
        "gauge" => r#"<path d="M4.5 17a8 8 0 1 1 15 0"/><path d="m12 13 3.5-4"/><circle cx="12" cy="13" r="1.4"/><path d="M7 17h10"/>"#,
        "sliders" => r#"<path d="M4 7h9M17 7h3M4 12h3M11 12h9M4 17h11M19 17h1"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="17" r="2"/>"#,
        "devices" => r#"<rect x="3" y="5" width="13" height="9" rx="1.5"/><path d="M7 18h5M9.5 14v4"/><rect x="17.5" y="8" width="3.5" height="10" rx="1"/>"#,
        "monitor" => r#"<rect x="3" y="4.5" width="18" height="12" rx="2"/><path d="M8.5 20h7M12 16.5V20"/>"#,
        "image" => r#"<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m4 17 4.5-4.5 3.5 3.5 2.5-2.5 5 4.5"/>"#,
        "media" => r#"<rect x="3" y="6" width="14" height="12" rx="2"/><path d="m17 10.5 4-2.5v8l-4-2.5"/><path d="m6.5 15 3-3 2 2 1.5-1.5"/>"#,
        "themes" => r#"<path d="M12 3.5a8.5 8.5 0 1 0 0 17c1.2 0 1.8-.9 1.8-1.8 0-1.3-1-1.6-1-2.7 0-1 .8-1.6 1.8-1.6h2.1a3.8 3.8 0 0 0 3.8-3.8C20.5 6.6 16.7 3.5 12 3.5Z"/><circle cx="7.8" cy="11" r="1.1"/><circle cx="10.5" cy="7.5" r="1.1"/><circle cx="15" cy="7.8" r="1.1"/>"#,
        "profiles" => r#"<path d="m12 3.5 8.5 4.5-8.5 4.5L3.5 8Z"/><path d="m3.5 12 8.5 4.5 8.5-4.5"/><path d="m3.5 16 8.5 4.5 8.5-4.5"/>"#,
        "layers" => r#"<path d="m12 4 8 4-8 4-8-4Z"/><path d="m4 12.5 8 4 8-4"/>"#,
        "cpu" => r#"<rect x="6.5" y="6.5" width="11" height="11" rx="1.5"/><rect x="9.5" y="9.5" width="5" height="5" rx=".6"/><path d="M9.5 3.5v3M14.5 3.5v3M9.5 17.5v3M14.5 17.5v3M3.5 9.5h3M3.5 14.5h3M17.5 9.5h3M17.5 14.5h3"/>"#,
        "activity" => r#"<path d="M3 12h4l2.5-6 4.5 12 2.5-6H21"/>"#,
        "settings" => r#"<circle cx="12" cy="12" r="3"/><path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M5.5 18.5l1.7-1.7M16.8 7.2l1.7-1.7"/><circle cx="12" cy="12" r="6.6"/>"#,
        "diagnostics" => r#"<path d="M4 13h3l2-4 3 8 2-5 1.5 1H20"/><rect x="2.8" y="4" width="18.4" height="16" rx="2.5"/>"#,
        "plus" => r#"<path d="M12 5v14M5 12h14"/>"#,
        "plus-circle" => r#"<circle cx="12" cy="12" r="8.5"/><path d="M12 8v8M8 12h8"/>"#,
        "minus" => r#"<path d="M5 12h14"/>"#,
        "folder" => r#"<path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2h7a2 2 0 0 1 2 2v7.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2Z"/>"#,
        "play" => r#"<path d="M7.5 5v14l11-7Z"/>"#,
        "pause" => r#"<path d="M8.5 5.5v13M15.5 5.5v13"/>"#,
        "stop" => r#"<rect x="6.5" y="6.5" width="11" height="11" rx="1.5"/>"#,
        "x" => r#"<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>"#,
        "check" => r#"<path d="m5 12.5 4.5 4.5L19 7.5"/>"#,
        "search" => r#"<circle cx="11" cy="11" r="6"/><path d="m15.5 15.5 4.5 4.5"/>"#,
        "chevron-down" => r#"<path d="m6.5 9.5 5.5 5.5 5.5-5.5"/>"#,
        "chevron-right" => r#"<path d="m9.5 6.5 5.5 5.5-5.5 5.5"/>"#,
        "chevron-left" => r#"<path d="m14.5 6.5-5.5 5.5 5.5 5.5"/>"#,
        "chevron-up" => r#"<path d="m6.5 14.5 5.5-5.5 5.5 5.5"/>"#,
        "win-min" => r#"<path d="M6 12.5h12"/>"#,
        "win-max" => r#"<rect x="6.5" y="6.5" width="11" height="11" rx="1"/>"#,
        "win-restore" => r#"<rect x="6" y="8.5" width="9.5" height="9.5" rx="1"/><path d="M9 8.5V6h9v9h-2.5"/>"#,
        "win-close" => r#"<path d="M7 7l10 10M17 7 7 17"/>"#,
        "bell" => r#"<path d="M6.5 16.5V11a5.5 5.5 0 0 1 11 0v5.5l1.5 1.5H5Z"/><path d="M10 20h4"/>"#,
        "rotate" => r#"<path d="M19 12a7 7 0 1 1-2.1-5"/><path d="M19.5 4.5v4h-4"/>"#,
        "zoom-in" => r#"<circle cx="11" cy="11" r="6"/><path d="m15.5 15.5 4.5 4.5M8.5 11h5M11 8.5v5"/>"#,
        "zoom-out" => r#"<circle cx="11" cy="11" r="6"/><path d="m15.5 15.5 4.5 4.5M8.5 11h5"/>"#,
        "arrow-left" => r#"<path d="M19 12H5.5M10.5 6.5 5 12l5.5 5.5"/>"#,
        "arrow-right" => r#"<path d="M5 12h13.5M13.5 6.5 19 12l-5.5 5.5"/>"#,
        "arrow-up" => r#"<path d="M12 19V5.5M6.5 10.5 12 5l5.5 5.5"/>"#,
        "arrow-down" => r#"<path d="M12 5v13.5M6.5 13.5 12 19l5.5-5.5"/>"#,
        "thermo" => r#"<path d="M10 14.2V5.5a2 2 0 0 1 4 0v8.7a4 4 0 1 1-4 0Z"/><path d="M12 10v6.5"/>"#,
        "refresh" => r#"<path d="M19.5 9A8 8 0 0 0 5 7.5M4.5 15A8 8 0 0 0 19 16.5"/><path d="M19.5 4v5h-5M4.5 20v-5h5"/>"#,
        "star" => r#"<path d="m12 4 2.4 5 5.4.7-4 3.7 1 5.3L12 16.2 7.2 18.7l1-5.3-4-3.7 5.4-.7Z"/>"#,
        "copy" => r#"<rect x="8.5" y="8.5" width="11" height="11" rx="2"/><path d="M15.5 8.5v-2a2 2 0 0 0-2-2h-7a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h2"/>"#,
        "trash" => r#"<path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13"/>"#,
        "upload" => r#"<path d="M12 15.5V4.5M7.5 9 12 4.5 16.5 9"/><path d="M4.5 15v4.5h15V15"/>"#,
        "download" => r#"<path d="M12 4.5v11M7.5 11l4.5 4.5 4.5-4.5"/><path d="M4.5 15v4.5h15V15"/>"#,
        "usb" => r#"<path d="M12 3.5v13"/><circle cx="12" cy="18.5" r="2"/><path d="m12 13-4-2.5V8M12 11l4-2V6.5"/><rect x="6.8" y="6" width="2.4" height="2.4"/><circle cx="16" cy="5.5" r="1.2"/>"#,
        "film" => r#"<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M7.5 4.5v15M16.5 4.5v15M3.5 9h4M3.5 15h4M16.5 9h4M16.5 15h4"/>"#,
        "sparkle" => r#"<path d="M12 4v4M12 16v4M4 12h4M16 12h4M7 7l2 2M15 15l2 2M17 7l-2 2M9 15l-2 2"/>"#,
        "grid" => r#"<rect x="4" y="4" width="7" height="7" rx="1.2"/><rect x="13" y="4" width="7" height="7" rx="1.2"/><rect x="4" y="13" width="7" height="7" rx="1.2"/><rect x="13" y="13" width="7" height="7" rx="1.2"/>"#,
        "type" => r#"<path d="M5 7V5h14v2M12 5v14M9 19h6"/>"#,
        "clock" => r#"<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>"#,
        "graph" => r#"<path d="M4 4v16h16"/><path d="m7 15 4-4 3 3 5-6"/>"#,
        "shape" => r#"<rect x="4" y="4" width="9" height="9" rx="1.5"/><circle cx="15.5" cy="15.5" r="4.5"/>"#,
        "undo" => r#"<path d="M9 7.5 4.5 12 9 16.5"/><path d="M5 12h9.5a5 5 0 0 1 0 10H12"/>"#,
        "redo" => r#"<path d="m15 7.5 4.5 4.5-4.5 4.5"/><path d="M19 12H9.5a5 5 0 0 0 0 10H12"/>"#,
        "fullscreen" => r#"<path d="M4.5 9V4.5H9M15 4.5h4.5V9M19.5 15v4.5H15M9 19.5H4.5V15"/>"#,
        "link" => r#"<path d="M10 14a4 4 0 0 0 5.6 0l3-3a4 4 0 0 0-5.6-5.6l-1 1"/><path d="M14 10a4 4 0 0 0-5.6 0l-3 3a4 4 0 0 0 5.6 5.6l1-1"/>"#,
        "dot" => r#"<circle cx="12" cy="12" r="3.5" fill="black"/>"#,
        "memory" => r#"<rect x="3.5" y="7" width="17" height="10" rx="1.5"/><path d="M7 10.5v3M10.5 10.5v3M14 10.5v3M17.5 10.5v3M6 17v2.5M18 17v2.5"/>"#,
        "fps" => r#"<path d="M4 18.5h16"/><path d="m6 15 3.5-4.5 3 2.5L18 6"/>"#,
        "loop" => r#"<path d="M17 4.5 20 7.5l-3 3"/><path d="M4 12V10.5a3 3 0 0 1 3-3h13M7 19.5 4 16.5l3-3"/><path d="M20 12v1.5a3 3 0 0 1-3 3H4"/>"#,
        _ => return None,
    })
}

pub fn svg_source(name: &str) -> Option<String> {
    body(name).map(|b| format!(r#"<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="black" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{b}</svg>"#))
}

/// Serves `icons/<name>.svg`.
pub struct Assets;

impl AssetSource for Assets {
    fn load(&self, path: &str) -> gpui::Result<Option<Cow<'static, [u8]>>> {
        let name = path.trim_start_matches("icons/").trim_end_matches(".svg");
        Ok(svg_source(name).map(|s| Cow::Owned(s.into_bytes())))
    }
    fn list(&self, _path: &str) -> gpui::Result<Vec<SharedString>> { Ok(Vec::new()) }
}

pub fn path(name: &str) -> SharedString { format!("icons/{name}.svg").into() }
