//! Small OS services: native file dialogs, opening folders, HWiNFO, process usage.

use std::path::{Path, PathBuf};
use std::time::Instant;

pub enum Pick {
    Media { multiple: bool },
    ThemePackage,
    /// Save dialog for exporting a theme (suggested file name).
    SaveThemePackage(String),
    /// Portable display profile (`.oniprofile`).
    ProfilePackage,
    /// Save dialog for a `.oniprofile` (suggested file name).
    SaveProfilePackage(String),
    /// Legacy profile bundle (`.onitheme`).
    LegacyProfiles,
    SaveLegacyProfiles(String),
}

pub const MEDIA_EXTENSIONS: [&str; 12] = ["png", "jpg", "jpeg", "bmp", "webp", "gif", "mp4", "mkv", "mov", "webm", "avi", "m4v"];

/// Blocking native dialog; call it off the interface thread.
pub fn pick_files(what: Pick) -> Result<Vec<PathBuf>, String> {
    #[cfg(windows)]
    {
        let d = rfd::FileDialog::new();
        Ok(match what {
            Pick::Media { multiple } => {
                let d = d.set_title("Choose photo, video or GIF").add_filter("Photos, videos and GIFs", &MEDIA_EXTENSIONS).add_filter("All files", &["*"]);
                if multiple { d.pick_files().unwrap_or_default() } else { d.pick_file().into_iter().collect() }
            }
            Pick::ThemePackage => d.set_title("Import sensor theme").add_filter("ONI sensor theme", &["oni-theme"]).pick_file().into_iter().collect(),
            Pick::SaveThemePackage(name) => d.set_title("Export sensor theme").add_filter("ONI sensor theme", &["oni-theme"]).set_file_name(format!("{name}.oni-theme")).save_file().into_iter().collect(),
            Pick::ProfilePackage => d.set_title("Import portable profile").add_filter("Oni Profile", &["oniprofile"]).pick_file().into_iter().collect(),
            Pick::SaveProfilePackage(name) => d.set_title("Export portable profile").add_filter("Oni Profile", &["oniprofile"]).set_file_name(name).save_file().into_iter().collect(),
            Pick::LegacyProfiles => d.set_title("Import legacy theme").add_filter("Oni Theme", &["onitheme"]).pick_file().into_iter().collect(),
            Pick::SaveLegacyProfiles(name) => d.set_title("Export legacy theme").add_filter("Oni Theme", &["onitheme"]).set_file_name(name).save_file().into_iter().collect(),
        })
    }
    #[cfg(not(windows))]
    {
        let _ = what;
        Err("File dialogs are available in the Windows app".into())
    }
}

pub fn open_folder(dir: &Path) -> Result<(), String> {
    #[cfg(windows)]
    let r = std::process::Command::new("explorer.exe").arg(dir).spawn();
    #[cfg(not(windows))]
    let r = std::process::Command::new("xdg-open").arg(dir).spawn();
    r.map(|_| ()).map_err(|e| format!("Could not open {}: {e}", dir.display()))
}

/// Start HWiNFO when it is installed (its shared memory feeds ONI's sensors).
pub fn launch_hwinfo() -> Result<String, String> {
    let mut candidates: Vec<PathBuf> = Vec::new();
    for var in ["ProgramFiles", "ProgramFiles(x86)"] {
        if let Some(base) = std::env::var_os(var) {
            let base = PathBuf::from(base);
            candidates.push(base.join("HWiNFO64").join("HWiNFO64.EXE"));
            candidates.push(base.join("HWiNFO").join("HWiNFO64.EXE"));
            candidates.push(base.join("HWiNFO32").join("HWiNFO32.EXE"));
        }
    }
    match candidates.into_iter().find(|p| p.is_file()) {
        Some(p) => std::process::Command::new(&p).spawn().map(|_| "HWiNFO started — enable Shared Memory Support in its settings".to_string()).map_err(|e| format!("Could not start HWiNFO: {e}")),
        None => Err("HWiNFO was not found. Install HWiNFO64 and enable Shared Memory Support for full sensor coverage.".into()),
    }
}

/// CPU % of the machine, private memory (MB) and thread count of this process.
#[derive(Default)]
pub struct Usage {
    last: Option<(Instant, f64)>,
    cpu: f32,
}

impl Usage {
    pub fn sample(&mut self) -> (f32, f32, u32) {
        let (cpu_s, private_mb, threads) = process_counters();
        let now = Instant::now();
        if let Some((t, c)) = self.last {
            let dt = now.duration_since(t).as_secs_f64();
            if dt > 0.2 {
                let cpus = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1) as f64;
                self.cpu = (((cpu_s - c) / dt * 100.0 / cpus).max(0.0) * 10.0).round() as f32 / 10.0;
                self.last = Some((now, cpu_s));
            }
        } else {
            self.last = Some((now, cpu_s));
        }
        (self.cpu, (private_mb * 10.0).round() as f32 / 10.0, threads)
    }
}

/// (CPU seconds, private MB, threads)
#[allow(unsafe_code)]
fn process_counters() -> (f64, f64, u32) {
    #[cfg(windows)]
    unsafe {
        use windows_sys::Win32::Foundation::{CloseHandle, FILETIME, INVALID_HANDLE_VALUE};
        use windows_sys::Win32::System::Diagnostics::ToolHelp::{CreateToolhelp32Snapshot, TH32CS_SNAPTHREAD, THREADENTRY32, Thread32First, Thread32Next};
        use windows_sys::Win32::System::ProcessStatus::{GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS_EX};
        use windows_sys::Win32::System::Threading::{GetCurrentProcess, GetCurrentProcessId, GetProcessTimes};
        let h = GetCurrentProcess();
        let z = || std::mem::zeroed::<FILETIME>();
        let (mut c, mut e, mut k, mut u) = (z(), z(), z(), z());
        GetProcessTimes(h, &mut c, &mut e, &mut k, &mut u);
        let t = |f: FILETIME| (((f.dwHighDateTime as u64) << 32) | f.dwLowDateTime as u64) as f64 / 1e7;
        let mut m: PROCESS_MEMORY_COUNTERS_EX = std::mem::zeroed();
        m.cb = std::mem::size_of::<PROCESS_MEMORY_COUNTERS_EX>() as u32;
        GetProcessMemoryInfo(h, (&mut m as *mut PROCESS_MEMORY_COUNTERS_EX).cast(), m.cb);
        let pid = GetCurrentProcessId();
        let mut threads = 0u32;
        let snap = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
        if snap != INVALID_HANDLE_VALUE {
            let mut te: THREADENTRY32 = std::mem::zeroed();
            te.dwSize = std::mem::size_of::<THREADENTRY32>() as u32;
            let mut ok = Thread32First(snap, &mut te) != 0;
            while ok {
                if te.th32OwnerProcessID == pid { threads += 1; }
                ok = Thread32Next(snap, &mut te) != 0;
            }
            CloseHandle(snap);
        }
        (t(k) + t(u), m.PrivateUsage as f64 / 1048576.0, threads)
    }
    #[cfg(not(windows))]
    {
        let stat = std::fs::read_to_string("/proc/self/stat").unwrap_or_default();
        let f: Vec<&str> = stat.rsplit(')').next().unwrap_or("").split_whitespace().collect();
        let ticks = f.get(11).and_then(|x| x.parse::<f64>().ok()).unwrap_or(0.0) + f.get(12).and_then(|x| x.parse::<f64>().ok()).unwrap_or(0.0);
        let status = std::fs::read_to_string("/proc/self/status").unwrap_or_default();
        let get = |k: &str| status.lines().find(|l| l.starts_with(k)).and_then(|l| l.split_whitespace().nth(1)).and_then(|v| v.parse::<f64>().ok()).unwrap_or(0.0);
        (ticks / 100.0, get("VmData:") / 1024.0, get("Threads:") as u32)
    }
}

/// paint_memory.trim_process_memory: give free heap pages back and let Windows move this process's
/// untouched pages out of its working set. Pages still in use (a playing LCD video) come straight
/// back, so nothing on the panels changes. No-op elsewhere.
#[allow(unsafe_code)]
pub fn trim_working_set() -> bool {
    #[cfg(windows)]
    unsafe {
        use windows_sys::Win32::System::Memory::{GetProcessHeap, HeapCompact, SetProcessWorkingSetSizeEx};
        use windows_sys::Win32::System::Threading::GetCurrentProcess;
        HeapCompact(GetProcessHeap(), 0);
        SetProcessWorkingSetSizeEx(GetCurrentProcess(), usize::MAX, usize::MAX, 0) != 0
    }
    #[cfg(not(windows))]
    {
        false
    }
}
