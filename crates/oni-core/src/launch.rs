//! Command-line launch flags (`gui.main`): a Windows-startup launch (`--start-minimized` or
//! `--start-to-tray`) must never show a window or splash; ONI starts in the tray only.

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub struct LaunchOptions {
    pub start_minimized: bool,
    pub start_to_tray: bool,
}

impl LaunchOptions {
    pub fn parse<I: IntoIterator<Item = S>, S: AsRef<str>>(args: I) -> Self {
        let mut o = Self::default();
        for a in args {
            match a.as_ref() {
                "--start-minimized" => o.start_minimized = true,
                "--start-to-tray" => o.start_to_tray = true,
                _ => {}
            }
        }
        o
    }
    /// No window, no splash: tray only.
    pub fn hidden(&self) -> bool { self.start_minimized || self.start_to_tray }
}
