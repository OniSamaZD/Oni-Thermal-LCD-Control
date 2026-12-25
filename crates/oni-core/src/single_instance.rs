//! `single_instance.py`: one ONI per Windows user. The first launch owns the named mutex
//! `Local\<name>` and an activation pipe; a second launch sends "activate\n" to that pipe (the
//! first instance shows its window) and exits.

use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

pub const DEFAULT_NAME: &str = "OniThermalLcdControl-v1";

/// Instance name, overridable like the Python app (`ONI_LCD_INSTANCE_NAME`) so tests never collide
/// with the user's running ONI.
pub fn instance_name() -> String { std::env::var("ONI_LCD_INSTANCE_NAME").unwrap_or_else(|_| DEFAULT_NAME.to_string()) }

pub enum Acquire {
    /// This process is the instance; keep the guard alive for the process lifetime.
    Primary(InstanceGuard),
    /// Another instance was asked to show itself.
    Secondary { notified: bool },
}

pub struct InstanceGuard {
    stop: Arc<AtomicBool>,
    #[cfg(windows)]
    mutex: isize,
    #[cfg(not(windows))]
    socket_path: std::path::PathBuf,
    thread: Option<std::thread::JoinHandle<()>>,
    name: String,
}

impl InstanceGuard {
    pub fn name(&self) -> &str { &self.name }
}

/// Acquire the instance, or notify the running one. `on_activate` runs on a background thread for
/// every second launch.
pub fn acquire_or_notify(name: &str, on_activate: impl Fn() + Send + 'static) -> std::io::Result<Acquire> {
    acquire_or_message(name, "activate", move |m| if m == "activate" { on_activate() })
}

/// Like [`acquire_or_notify`], but a second launch sends `message` (one short ASCII word such as
/// "activate" or "quit") and the running instance gets every message it receives.
pub fn acquire_or_message(name: &str, message: &str, on_message: impl Fn(&str) + Send + 'static) -> std::io::Result<Acquire> {
    imp::acquire_or_message(name, message, Box::new(on_message))
}

/// Send one message to a running instance (false when none answers).
pub fn send_message(name: &str, message: &str) -> bool { imp::send(name, message) }

fn first_word(buf: &[u8]) -> String { String::from_utf8_lossy(buf).split_whitespace().next().unwrap_or("").to_string() }

#[cfg(windows)]
mod imp {
    use super::*;
    use std::ptr::{null, null_mut};
    use windows_sys::Win32::Foundation::*;
    use windows_sys::Win32::Storage::FileSystem::*;
    use windows_sys::Win32::System::Pipes::*;
    use windows_sys::Win32::System::Threading::*;

    fn wide(s: &str) -> Vec<u16> { s.encode_utf16().chain(std::iter::once(0)).collect() }
    fn pipe_name(name: &str) -> String { format!(r"\\.\pipe\{name}") }

    pub fn acquire_or_message(name: &str, message: &str, on_message: Box<dyn Fn(&str) + Send>) -> std::io::Result<Acquire> {
        let mname = wide(&format!(r"Local\{name}"));
        let mutex = unsafe { CreateMutexW(null(), 0, mname.as_ptr()) };
        let already = unsafe { GetLastError() } == ERROR_ALREADY_EXISTS;
        if mutex.is_null() {
            return Err(std::io::Error::last_os_error());
        }
        if already {
            unsafe { CloseHandle(mutex) };
            return Ok(Acquire::Secondary { notified: send(name, message) });
        }
        let stop = Arc::new(AtomicBool::new(false));
        let stop2 = stop.clone();
        let pipe = pipe_name(name);
        let thread = std::thread::Builder::new().name("oni-activation".into()).spawn(move || serve(&pipe, &stop2, on_message))?;
        Ok(Acquire::Primary(InstanceGuard { stop, mutex: mutex as isize, thread: Some(thread), name: name.to_string() }))
    }

    fn serve(pipe: &str, stop: &AtomicBool, on_message: Box<dyn Fn(&str) + Send>) {
        let wname = wide(pipe);
        while !stop.load(Ordering::SeqCst) {
            let h = unsafe { CreateNamedPipeW(wname.as_ptr(), PIPE_ACCESS_INBOUND, PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS, 1, 64, 64, 0, null()) };
            if h == INVALID_HANDLE_VALUE {
                std::thread::sleep(std::time::Duration::from_millis(500));
                continue;
            }
            let connected = unsafe { ConnectNamedPipe(h, null_mut()) } != 0 || unsafe { GetLastError() } == ERROR_PIPE_CONNECTED;
            if connected && !stop.load(Ordering::SeqCst) {
                let mut buf = [0u8; 64];
                let mut n = 0u32;
                unsafe { ReadFile(h, buf.as_mut_ptr(), buf.len() as u32, &mut n, null_mut()) };
                let word = first_word(&buf[..n as usize]);
                if !word.is_empty() && !stop.load(Ordering::SeqCst) {
                    on_message(&word);
                }
            }
            unsafe {
                DisconnectNamedPipe(h);
                CloseHandle(h);
            }
        }
    }

    pub fn send(name: &str, message: &str) -> bool {
        let wname = wide(&pipe_name(name));
        for _ in 0..15 {
            let h = unsafe { CreateFileW(wname.as_ptr(), FILE_GENERIC_WRITE, 0, null(), OPEN_EXISTING, 0, null_mut()) };
            if h != INVALID_HANDLE_VALUE {
                let msg = format!("{message}\n").into_bytes();
                let mut n = 0u32;
                let ok = unsafe { WriteFile(h, msg.as_ptr(), msg.len() as u32, &mut n, null_mut()) } != 0;
                unsafe { CloseHandle(h) };
                return ok;
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        false
    }

    impl Drop for InstanceGuard {
        fn drop(&mut self) {
            self.stop.store(true, Ordering::SeqCst);
            send(&self.name, "stop"); // unblocks ConnectNamedPipe
            if let Some(t) = self.thread.take() {
                let _ = t.join();
            }
            unsafe { CloseHandle(self.mutex as HANDLE) };
        }
    }
}

#[cfg(not(windows))]
mod imp {
    //! Development fallback (Linux/macOS): a Unix socket in the temp directory plays both roles.
    use super::*;
    use std::io::{Read, Write};
    use std::os::unix::net::{UnixListener, UnixStream};

    fn path(name: &str) -> std::path::PathBuf { std::env::temp_dir().join(format!("{name}.sock")) }

    pub fn send(name: &str, message: &str) -> bool { UnixStream::connect(path(name)).and_then(|mut s| s.write_all(format!("{message}\n").as_bytes())).is_ok() }

    pub fn acquire_or_message(name: &str, message: &str, on_message: Box<dyn Fn(&str) + Send>) -> std::io::Result<Acquire> {
        let p = path(name);
        if UnixStream::connect(&p).is_ok() {
            return Ok(Acquire::Secondary { notified: send(name, message) });
        }
        let _ = std::fs::remove_file(&p);
        let listener = UnixListener::bind(&p)?;
        let stop = Arc::new(AtomicBool::new(false));
        let stop2 = stop.clone();
        let thread = std::thread::spawn(move || {
            for stream in listener.incoming() {
                if stop2.load(Ordering::SeqCst) {
                    break;
                }
                if let Ok(mut s) = stream {
                    let mut buf = [0u8; 64];
                    let n = s.read(&mut buf).unwrap_or(0);
                    let word = first_word(&buf[..n]);
                    if !word.is_empty() && !stop2.load(Ordering::SeqCst) {
                        on_message(&word);
                    }
                }
            }
        });
        Ok(Acquire::Primary(InstanceGuard { stop, socket_path: p, thread: Some(thread), name: name.to_string() }))
    }

    impl Drop for InstanceGuard {
        fn drop(&mut self) {
            self.stop.store(true, Ordering::SeqCst);
            let _ = UnixStream::connect(&self.socket_path);
            if let Some(t) = self.thread.take() {
                let _ = t.join();
            }
            let _ = std::fs::remove_file(&self.socket_path);
        }
    }
}
