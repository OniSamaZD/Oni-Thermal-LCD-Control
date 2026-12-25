//! Notification-area icon (Windows): Open ONI / Pause all displays / Exit. Clicking the icon opens
//! the window. Events are polled from the app loop (`poll`).

use tray_icon::menu::{Menu, MenuEvent, MenuId, MenuItem, PredefinedMenuItem};
use tray_icon::{Icon, MouseButton, MouseButtonState, TrayIcon, TrayIconBuilder, TrayIconEvent};

pub enum TrayAction { Open, PauseAll, Exit }

const OPEN: &str = "oni-open";
const PAUSE: &str = "oni-pause-all";
const EXIT: &str = "oni-exit";

pub struct Tray {
    _icon: TrayIcon,
}

impl Tray {
    /// Must run on the thread that owns the window message loop (the app's main thread).
    pub fn install() -> Result<Self, String> {
        let menu = Menu::new();
        let open = MenuItem::with_id(MenuId::new(OPEN), "Open ONI", true, None);
        let pause = MenuItem::with_id(MenuId::new(PAUSE), "Pause all displays", true, None);
        let exit = MenuItem::with_id(MenuId::new(EXIT), "Exit", true, None);
        menu.append_items(&[&open, &PredefinedMenuItem::separator(), &pause, &PredefinedMenuItem::separator(), &exit]).map_err(|e| e.to_string())?;
        let png = image::load_from_memory(include_bytes!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/ui/oni-thermal-lcd-icon.png"))).map_err(|e| e.to_string())?;
        let rgba = png.resize_exact(32, 32, image::imageops::FilterType::Lanczos3).into_rgba8();
        let icon = Icon::from_rgba(rgba.into_raw(), 32, 32).map_err(|e| e.to_string())?;
        let tray = TrayIconBuilder::new()
            .with_menu(Box::new(menu))
            .with_menu_on_left_click(false)
            .with_tooltip("ONI Thermal LCD Control")
            .with_icon(icon)
            .build()
            .map_err(|e| e.to_string())?;
        Ok(Self { _icon: tray })
    }
}

/// Everything the user did with the tray since the last call.
pub fn poll() -> Vec<TrayAction> {
    let mut out = Vec::new();
    while let Ok(e) = MenuEvent::receiver().try_recv() {
        match e.id().as_ref() {
            OPEN => out.push(TrayAction::Open),
            PAUSE => out.push(TrayAction::PauseAll),
            EXIT => out.push(TrayAction::Exit),
            _ => {}
        }
    }
    while let Ok(e) = TrayIconEvent::receiver().try_recv() {
        match e {
            TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } | TrayIconEvent::DoubleClick { button: MouseButton::Left, .. } => out.push(TrayAction::Open),
            _ => {}
        }
    }
    out
}
