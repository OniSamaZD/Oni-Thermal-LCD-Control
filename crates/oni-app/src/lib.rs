//! ONI Thermal LCD Control: the GPUI desktop interface.

pub mod app;
pub mod art;
pub mod icons;
pub mod model;
pub mod pages;
pub mod palette;
pub mod preview;
pub mod ui;

use std::borrow::Cow;

/// Bundled Inter (text) and Inter Display (titles).
pub fn fonts() -> Vec<Cow<'static, [u8]>> {
    macro_rules! font { ($f:literal) => { Cow::Borrowed(&include_bytes!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/fonts/", $f))[..]) } }
    vec![font!("Inter-Regular.ttf"), font!("Inter-Medium.ttf"), font!("Inter-SemiBold.ttf"), font!("Inter-Bold.ttf"), font!("InterDisplay-Bold.ttf"), font!("InterDisplay-ExtraBold.ttf")]
}

/// Launch flags: Windows startup uses `--start-minimized`; it must never show a window.
pub fn hidden_launch(args: &[String]) -> bool { args.iter().any(|a| a == "--start-minimized" || a == "--start-to-tray") }
