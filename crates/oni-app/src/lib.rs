//! ONI Thermal LCD Control: the GPUI desktop interface.

pub mod app;
pub mod art;
pub mod icons;
pub mod live;
pub mod placement;
pub mod platform;
pub mod model;
pub mod pages;
pub mod palette;
pub mod preview;
pub mod text_input;
#[cfg(windows)]
pub mod tray;
pub mod studio;
pub mod ui;

use std::borrow::Cow;

/// Bundled Inter (text) and Inter Display (titles).
pub fn fonts() -> Vec<Cow<'static, [u8]>> {
    macro_rules! font { ($f:literal) => { Cow::Borrowed(&include_bytes!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/fonts/", $f))[..]) } }
    vec![font!("Inter-Regular.ttf"), font!("Inter-Medium.ttf"), font!("Inter-SemiBold.ttf"), font!("Inter-Bold.ttf"), font!("InterDisplay-Bold.ttf"), font!("InterDisplay-ExtraBold.ttf")]
}

/// Launch flags: Windows startup uses `--start-minimized`; it must never show a window.
pub fn hidden_launch(args: &[String]) -> bool { args.iter().any(|a| a == "--start-minimized" || a == "--start-to-tray") }

#[cfg(test)]
mod tests {
    #[test]
    fn windows_startup_flags_start_hidden() {
        let a = |v: &[&str]| v.iter().map(|s| s.to_string()).collect::<Vec<_>>();
        assert!(super::hidden_launch(&a(&["oni.exe", "--start-minimized"])));
        assert!(super::hidden_launch(&a(&["oni.exe", "--start-to-tray"])));
        assert!(!super::hidden_launch(&a(&["oni.exe"])));
    }
    #[test]
    fn every_page_has_a_title_and_rail_pages_are_eleven() {
        use crate::app::Page;
        assert_eq!(Page::RAIL.len(), 11);
        for p in Page::ALL { assert!(!p.title().0.is_empty()); assert_eq!(Page::from_key(p.key()), Some(p)); }
    }
}
