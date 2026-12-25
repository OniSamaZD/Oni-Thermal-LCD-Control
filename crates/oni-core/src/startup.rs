//! `startup.py`: the per-user Windows startup entry
//! (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, value "Oni Thermal LCD Control").

use std::collections::HashMap;
use std::path::Path;
use std::sync::Mutex;

pub const RUN_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";
pub const VALUE_NAME: &str = "Oni Thermal LCD Control";

/// `"C:\...\Oni Thermal LCD Control.exe" --start-minimized [--start-to-tray]`.
pub fn startup_command(exe: &Path, start_minimized: bool, start_to_tray: bool) -> String {
    let mut parts = vec![format!("\"{}\"", exe.display())];
    if start_minimized {
        parts.push("--start-minimized".into());
    }
    if start_to_tray {
        parts.push("--start-to-tray".into());
    }
    parts.join(" ")
}

/// Off-screen test runs and smoke tests must never edit the user's real startup entry.
pub fn sandboxed() -> bool {
    std::env::var("QT_QPA_PLATFORM").map(|v| v.starts_with("offscreen")).unwrap_or(false) || std::env::var("ONI_LCD_GUI_SMOKE_TEST").as_deref() == Ok("1")
}

/// The three registry operations ONI needs on its own Run value.
pub trait RunRegistry: Send + Sync {
    fn query(&self) -> Option<String>;
    fn set(&self, command: &str) -> std::io::Result<()>;
    fn delete(&self) -> std::io::Result<()>;
}

/// In-memory stand-in used when sandboxed and in tests.
#[derive(Default)]
pub struct MemoryRegistry(Mutex<HashMap<String, String>>);

impl RunRegistry for MemoryRegistry {
    fn query(&self) -> Option<String> { self.0.lock().unwrap().get(VALUE_NAME).cloned() }
    fn set(&self, command: &str) -> std::io::Result<()> { self.0.lock().unwrap().insert(VALUE_NAME.into(), command.into()); Ok(()) }
    fn delete(&self) -> std::io::Result<()> { self.0.lock().unwrap().remove(VALUE_NAME); Ok(()) }
}

pub struct StartupManager {
    registry: Box<dyn RunRegistry>,
}

impl StartupManager {
    /// The real HKCU registry on Windows unless sandboxed; memory otherwise.
    pub fn system() -> Self {
        #[cfg(windows)]
        if !sandboxed() {
            return Self { registry: Box::new(win::HkcuRun) };
        }
        Self { registry: Box::new(MemoryRegistry::default()) }
    }
    pub fn with_registry(registry: Box<dyn RunRegistry>) -> Self { Self { registry } }
    pub fn current_command(&self) -> Option<String> { self.registry.query() }
    pub fn enabled(&self) -> bool { self.current_command().is_some() }
    pub fn set_enabled(&self, enabled: bool, command: &str) -> std::io::Result<()> {
        if enabled { self.registry.set(command) } else { self.registry.delete().or(Ok(())) }
    }
    /// The 5-minute self-heal: when "Start with Windows" is on but the value went missing (or points
    /// elsewhere), write it back.
    pub fn ensure(&self, wanted: bool, command: &str) -> std::io::Result<bool> {
        let current = self.current_command();
        match (wanted, current) {
            (true, Some(c)) if c == command => Ok(false),
            (true, _) => self.registry.set(command).map(|_| true),
            (false, Some(_)) => self.registry.delete().map(|_| true),
            (false, None) => Ok(false),
        }
    }
}

#[cfg(windows)]
mod win {
    use super::*;
    use windows_sys::Win32::Foundation::ERROR_SUCCESS;
    use windows_sys::Win32::System::Registry::*;

    fn wide(s: &str) -> Vec<u16> { s.encode_utf16().chain(std::iter::once(0)).collect() }

    pub struct HkcuRun;

    fn open(write: bool) -> Option<HKEY> {
        let key = wide(RUN_KEY);
        let mut h: HKEY = std::ptr::null_mut();
        let rc = unsafe {
            if write {
                RegCreateKeyExW(HKEY_CURRENT_USER, key.as_ptr(), 0, std::ptr::null(), REG_OPTION_NON_VOLATILE, KEY_SET_VALUE, std::ptr::null(), &mut h, std::ptr::null_mut())
            } else {
                RegOpenKeyExW(HKEY_CURRENT_USER, key.as_ptr(), 0, KEY_READ, &mut h)
            }
        };
        (rc == ERROR_SUCCESS).then_some(h)
    }

    impl RunRegistry for HkcuRun {
        fn query(&self) -> Option<String> {
            let h = open(false)?;
            let name = wide(VALUE_NAME);
            let mut ty = 0u32;
            let mut size = 0u32;
            let result = unsafe {
                if RegQueryValueExW(h, name.as_ptr(), std::ptr::null(), &mut ty, std::ptr::null_mut(), &mut size) != ERROR_SUCCESS || ty != REG_SZ {
                    None
                } else {
                    let mut buf = vec![0u16; (size as usize).div_ceil(2)];
                    let ok = RegQueryValueExW(h, name.as_ptr(), std::ptr::null(), &mut ty, buf.as_mut_ptr().cast(), &mut size) == ERROR_SUCCESS;
                    ok.then(|| String::from_utf16_lossy(&buf[..buf.iter().position(|&c| c == 0).unwrap_or(buf.len())]))
                }
            };
            unsafe { RegCloseKey(h) };
            result
        }
        fn set(&self, command: &str) -> std::io::Result<()> {
            let h = open(true).ok_or_else(|| std::io::Error::other("cannot open Run key"))?;
            let name = wide(VALUE_NAME);
            let data = wide(command);
            let rc = unsafe { RegSetValueExW(h, name.as_ptr(), 0, REG_SZ, data.as_ptr().cast(), (data.len() * 2) as u32) };
            unsafe { RegCloseKey(h) };
            if rc == ERROR_SUCCESS { Ok(()) } else { Err(std::io::Error::from_raw_os_error(rc as i32)) }
        }
        fn delete(&self) -> std::io::Result<()> {
            let h = open(true).ok_or_else(|| std::io::Error::other("cannot open Run key"))?;
            let name = wide(VALUE_NAME);
            let rc = unsafe { RegDeleteValueW(h, name.as_ptr()) };
            unsafe { RegCloseKey(h) };
            if rc == ERROR_SUCCESS { Ok(()) } else { Err(std::io::Error::from_raw_os_error(rc as i32)) }
        }
    }
}
