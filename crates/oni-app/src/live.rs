//! The real model: one background worker owns the settings, one [`DisplayEngine`] per panel, the
//! sensor-theme runtime and the theme store; a sensor thread polls the providers. The interface only
//! reads published snapshots and posts commands, so nothing here can stall the window.
//!
//! Behaviour follows the Python app (`gui.py` / `DisplayCard`): settings.json is the same file, the
//! active profile holds each display's media and framing, output modes and sensor-theme choices are
//! the same keys, auto-reconnect runs every 5 s.

use std::collections::{HashMap, VecDeque};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, channel};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use image::{RgbImage, RgbaImage};
use oni_core::engine::{Desired, DisplayEngine, SinkFactory};
use oni_core::output::{self, OutputMode as CoreMode};
use oni_core::profiles;
use oni_core::session::{FrameSink, SessionState};
use oni_core::settings::{AppSettings, DisplayProfile, SettingsStore, app_data_dir};
use oni_protocol::{DeviceSpec, EncodedFrame, REVIEWED, validate};
use oni_sensors::{SensorDefinition, SensorValue, Value};
use oni_themes::runtime::{SENSOR_THEME_FPS, SensorThemeOutputRuntime, ThemeInput};
use oni_themes::sensor::{RecordSource, SensorRecord, SensorScalar};
use oni_themes::store::{SensorThemeStore, StoredTheme};
use oni_themes::{SensorThemeRenderer, sample_sensor_values};

use crate::model::{Command, DisplayInfo, MediaKind, OutputMode, PendingImport, Profile, ProfileDisplay, RuntimeStats, Sensor, SettingsState, ThemeItem, UiEvent, UiModel};
use crate::platform;

// ---------------------------------------------------------------------------------------------
// Devices and sensors (swappable for tests)

/// Where panels come from: discovery and the frame sink of a found panel.
pub trait DeviceHost: Send + 'static {
    /// Reviewed panels present right now (read-only discovery).
    fn present(&self) -> Vec<&'static DeviceSpec>;
    fn sinks(&self) -> SinkFactory;
}

/// The real panels: WinUSB / HID discovery and validated sessions (Windows only).
pub struct SystemHost;

impl DeviceHost for SystemHost {
    fn present(&self) -> Vec<&'static DeviceSpec> {
        #[cfg(windows)]
        {
            REVIEWED.iter().filter(|s| oni_usb::discover(s).is_ok()).collect()
        }
        #[cfg(not(windows))]
        {
            Vec::new()
        }
    }
    fn sinks(&self) -> SinkFactory {
        #[cfg(windows)]
        {
            Box::new(|spec| match oni_usb::Connection::new(spec, oni_usb::SystemLinkFactory, oni_usb::Timeouts::default()) {
                Ok(c) => Box::new(c) as Box<dyn FrameSink>,
                Err(e) => Box::new(FailingSink(e.to_string())),
            })
        }
        #[cfg(not(windows))]
        {
            Box::new(|_| Box::new(FailingSink("real panels need Windows".into())) as Box<dyn FrameSink>)
        }
    }
}

struct FailingSink(String);
impl FrameSink for FailingSink {
    fn send(&mut self, _: &EncodedFrame) -> Result<usize, String> { Err(self.0.clone()) }
}

/// Simulated panels (tests, `ONI_APP_DRY=1`): every frame is validated like the real session and counted.
#[derive(Clone, Default)]
pub struct FakeHost {
    pub present: Arc<Mutex<Vec<&'static DeviceSpec>>>,
    pub frames: Arc<Mutex<HashMap<String, u64>>>,
}

impl FakeHost {
    pub fn all() -> Self { Self { present: Arc::new(Mutex::new(REVIEWED.iter().collect())), frames: Arc::default() } }
    pub fn frames(&self, device: &str) -> u64 { self.frames.lock().unwrap().get(device).copied().unwrap_or(0) }
}

struct CountingSink(String, Arc<Mutex<HashMap<String, u64>>>);
impl FrameSink for CountingSink {
    fn send(&mut self, f: &EncodedFrame) -> Result<usize, String> {
        let v = validate(f);
        if !(v.valid && v.padding_zero) {
            return Err("invalid frame".into());
        }
        *self.1.lock().unwrap().entry(self.0.clone()).or_default() += 1;
        Ok(f.total_bytes())
    }
}

impl DeviceHost for FakeHost {
    fn present(&self) -> Vec<&'static DeviceSpec> { self.present.lock().unwrap().clone() }
    fn sinks(&self) -> SinkFactory {
        let frames = self.frames.clone();
        Box::new(move |spec| Box::new(CountingSink(spec.id.to_string(), frames.clone())) as Box<dyn FrameSink>)
    }
}

/// One sensor read (built on the sensor thread so providers never cross threads).
pub trait SensorFeed {
    fn poll(&mut self) -> (Vec<SensorValue>, Vec<String>);
}

struct SystemSensors(oni_sensors::CachedSensorService);
impl SensorFeed for SystemSensors {
    fn poll(&mut self) -> (Vec<SensorValue>, Vec<String>) {
        let snap = self.0.poll(true);
        let health = snap.provider_status.iter().map(|p| format!("{} · {} · {} values{}", p.name, p.health.as_str(), p.values_read, if p.last_error.is_empty() { String::new() } else { format!(" · {}", p.last_error) })).collect();
        (snap.values.clone(), health)
    }
}

/// Fixed readings (tests and previews).
pub struct StaticSensors(pub Vec<SensorValue>);
impl SensorFeed for StaticSensors {
    fn poll(&mut self) -> (Vec<SensorValue>, Vec<String>) { (self.0.iter().map(|v| SensorValue::now(v.definition.clone(), v.value.clone())).collect(), vec!["Static · Healthy".into()]) }
}

pub type SensorFactory = Box<dyn FnOnce() -> Box<dyn SensorFeed> + Send>;

pub fn system_sensors() -> SensorFactory {
    Box::new(|| Box::new(SystemSensors(oni_sensors::CachedSensorService::new(oni_sensors::standard_providers(), Duration::from_millis(200), true, 5.0))) as Box<dyn SensorFeed>)
}

/// How a live model is put together.
pub struct LiveOptions {
    pub host: Box<dyn DeviceHost>,
    pub sensors: SensorFactory,
    pub settings_path: PathBuf,
    pub user_themes: PathBuf,
    pub builtin_themes: Option<PathBuf>,
    pub cache_dir: PathBuf,
    /// Write the Windows startup entry (never in tests / smoke runs / ONI_LCD_NO_AUTOSTART).
    pub autostart: bool,
    /// Device scan / reconnect period (5 s in the app).
    pub scan_every: Duration,
    /// Pick files with native dialogs (off in tests).
    pub dialogs: bool,
    pub version: String,
    /// Started for the tray only (`--start-minimized`): no window yet.
    pub start_hidden: bool,
}

impl LiveOptions {
    /// The application defaults: real panels, real sensors, the user's settings.json.
    pub fn system() -> Self {
        let dry = std::env::var("ONI_APP_DRY").as_deref() == Ok("1");
        let data = app_data_dir();
        Self {
            host: if dry { Box::new(FakeHost::all()) } else { Box::new(SystemHost) },
            sensors: system_sensors(),
            settings_path: SettingsStore::default_path(),
            user_themes: oni_themes::store::default_user_theme_directory(),
            builtin_themes: None,
            cache_dir: data.join("cache"),
            autostart: !oni_core::startup::sandboxed() && std::env::var("ONI_LCD_NO_AUTOSTART").as_deref() != Ok("1") && !dry,
            scan_every: Duration::from_secs(5),
            dialogs: true,
            version: format!("v{}", env!("CARGO_PKG_VERSION")),
            start_hidden: false,
        }
    }
}

// ---------------------------------------------------------------------------------------------
// Shared snapshot

#[derive(Clone, Default)]
pub struct Snapshot {
    pub displays: Vec<DisplayInfo>,
    pub sensors: Vec<Sensor>,
    pub media: Vec<String>,
    pub themes: Vec<ThemeItem>,
    pub profiles: Vec<Profile>,
    pub settings: SettingsState,
    pub runtime: RuntimeStats,
    pub diagnostics: String,
    pub editing_theme: Option<String>,
    /// Live values by logical binding and provider id (Studio live preview).
    pub values: oni_themes::ValueMap,
    /// (qualified id, readable name) of every provider sensor.
    pub provider_sensors: Vec<(String, String)>,
    /// display -> sensor theme / Studio 2 id it shows
    pub active_themes: HashMap<String, String>,
    /// `window_geometry` when `remember_window_position` is on and it is a full rect.
    pub window_geometry: Option<Vec<i64>>,
    /// Imported `.oniprofile` waiting for "Import anyway" / "Replace".
    pub pending_import: Option<PendingImport>,
}

struct Shared {
    snapshot: Mutex<Arc<Snapshot>>,
    generation: AtomicU64,
    events: Mutex<Vec<UiEvent>>,
    /// A window is open. Hidden (tray only), the backend does no interface work at all.
    ui_active: AtomicBool,
    stats: IdleCounters,
}

#[derive(Default)]
struct IdleCounters {
    backend_wakeups: AtomicU64,
    sensor_polls: AtomicU64,
    publishes: AtomicU64,
    trims: AtomicU64,
    sensor_thread: AtomicBool,
}

/// Background-activity counters (measurements and tests).
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct IdleStats {
    pub backend_wakeups: u64,
    pub sensor_polls: u64,
    pub publishes: u64,
    pub working_set_trims: u64,
    pub sensor_thread: bool,
}

impl Shared {
    fn publish(&self, s: Snapshot) {
        self.stats.publishes.fetch_add(1, Ordering::Relaxed);
        *self.snapshot.lock().unwrap() = Arc::new(s);
        self.generation.fetch_add(1, Ordering::SeqCst);
    }
    fn event(&self, e: UiEvent) {
        self.events.lock().unwrap().push(e);
        self.generation.fetch_add(1, Ordering::SeqCst);
    }
}

enum Msg {
    Cmd(Command),
    /// A theme from the Display Studio editor (possibly unsaved) to displays.
    ShowTheme { theme: Box<oni_themes::SensorTheme>, root: Option<PathBuf>, displays: Vec<String>, fps: u32 },
    /// A Studio 2 document to displays.
    ShowStudio2 { theme: Box<oni_themes::studio2::Studio2Theme>, root: Option<PathBuf>, displays: Vec<String>, fps: u32 },
    AddMedia(Vec<String>),
    ImportTheme(PathBuf),
    ExportTheme(String, PathBuf),
    /// (profile, device, destination)
    ExportProfile(String, String, PathBuf),
    /// (target device, package)
    ImportProfile(String, PathBuf),
    ImportLegacyProfiles(PathBuf),
    ExportLegacyProfiles(PathBuf),
    ThumbsReady,
    /// The window opened (true) or closed / hid to the tray (false).
    UiActive(bool),
    Shutdown(Sender<()>),
}

/// Handle the interface holds. Cheap to clone: every window gets its own handle on one backend.
#[derive(Clone)]
pub struct LiveModel {
    tx: Sender<Msg>,
    shared: Arc<Shared>,
    worker: Arc<Mutex<Option<JoinHandle<()>>>>,
    dialogs: bool,
    version: String,
}

impl LiveModel {
    pub fn start(opts: LiveOptions) -> Self {
        let (tx, rx) = channel();
        let shared = Arc::new(Shared { snapshot: Mutex::new(Arc::new(Snapshot::default())), generation: AtomicU64::new(1), events: Mutex::new(Vec::new()), ui_active: AtomicBool::new(!opts.start_hidden), stats: IdleCounters::default() });
        let dialogs = opts.dialogs;
        let version = opts.version.clone();
        let (s2, tx2) = (shared.clone(), tx.clone());
        let (ready_tx, ready_rx) = channel();
        let worker = std::thread::Builder::new().name("oni-backend".into()).spawn(move || {
            let mut b = Backend::new(opts, s2, tx2);
            b.restore();
            b.publish();
            let _ = ready_tx.send(());
            b.run(rx);
        }).expect("backend thread");
        // first snapshot before the window paints (bounded: discovery is quick)
        let _ = ready_rx.recv_timeout(Duration::from_secs(5));
        Self { tx, shared, worker: Arc::new(Mutex::new(Some(worker))), dialogs, version }
    }

    fn snap(&self) -> Arc<Snapshot> { self.shared.snapshot.lock().unwrap().clone() }
    fn post(&self, m: Msg) { let _ = self.tx.send(m); }

    /// Run a file dialog off the interface thread and post the answer back.
    fn pick(&self, what: platform::Pick, then: impl FnOnce(Vec<PathBuf>) -> Option<Msg> + Send + 'static) {
        if !self.dialogs {
            return;
        }
        let tx = self.tx.clone();
        let shared = self.shared.clone();
        std::thread::spawn(move || match platform::pick_files(what) {
            Ok(paths) if !paths.is_empty() => {
                if let Some(m) = then(paths) {
                    let _ = tx.send(m);
                }
            }
            Ok(_) => {}
            Err(e) => shared.event(UiEvent::Status(e)),
        });
    }

    /// True once the backend has stopped.
    pub fn stopped(&self) -> bool { self.worker.lock().unwrap().is_none() }

    /// Tell the backend whether a window is open. Hidden, it publishes nothing, polls sensors only
    /// for sensor-theme output, releases edit caches and trims the working set (paint_memory.py).
    pub fn set_ui_active(&self, active: bool) {
        if self.shared.ui_active.swap(active, Ordering::SeqCst) != active {
            self.post(Msg::UiActive(active));
        }
    }

    pub fn ui_active(&self) -> bool { self.shared.ui_active.load(Ordering::SeqCst) }

    pub fn idle_stats(&self) -> IdleStats {
        let c = &self.shared.stats;
        IdleStats {
            backend_wakeups: c.backend_wakeups.load(Ordering::Relaxed),
            sensor_polls: c.sensor_polls.load(Ordering::Relaxed),
            publishes: c.publishes.load(Ordering::Relaxed),
            working_set_trims: c.trims.load(Ordering::Relaxed),
            sensor_thread: c.sensor_thread.load(Ordering::Relaxed),
        }
    }
}

impl UiModel for LiveModel {
    fn version(&self) -> &str { &self.version }
    fn displays(&self) -> Vec<DisplayInfo> { self.snap().displays.clone() }
    fn sensors(&self) -> Vec<Sensor> { self.snap().sensors.clone() }
    fn media_library(&self) -> Vec<String> { self.snap().media.clone() }
    fn themes(&self) -> Vec<ThemeItem> { self.snap().themes.clone() }
    fn profiles(&self) -> Vec<Profile> { self.snap().profiles.clone() }
    fn settings(&self) -> SettingsState { self.snap().settings.clone() }
    fn runtime(&self) -> RuntimeStats { self.snap().runtime.clone() }
    fn diagnostics(&self) -> String { self.snap().diagnostics.clone() }
    fn editing_theme(&self) -> Option<String> { self.snap().editing_theme.clone() }
    fn window_geometry(&self) -> Option<Vec<i64>> { self.snap().window_geometry.clone() }
    fn pending_import(&self) -> Option<PendingImport> { self.snap().pending_import.clone() }
    fn generation(&self) -> u64 { self.shared.generation.load(Ordering::SeqCst) }
    fn take_events(&mut self) -> Vec<UiEvent> { std::mem::take(&mut *self.shared.events.lock().unwrap()) }

    fn send(&mut self, command: Command) {
        match command {
            Command::AddMedia => self.pick(platform::Pick::Media { multiple: true }, |p| Some(Msg::AddMedia(p.iter().map(|p| p.display().to_string()).collect()))),
            Command::ChooseMedia(display) => self.pick(platform::Pick::Media { multiple: false }, move |p| {
                let path = p.first()?.display().to_string();
                Some(Msg::Cmd(Command::ShowMedia { display, path }))
            }),
            Command::ImportTheme => self.pick(platform::Pick::ThemePackage, |p| Some(Msg::ImportTheme(p.first()?.clone()))),
            Command::ExportTheme(id) => self.pick(platform::Pick::SaveThemePackage(id.clone()), move |p| Some(Msg::ExportTheme(id, p.first()?.clone()))),
            Command::ExportProfile { name, device } => {
                // gui.py: "{safe_filename(name)}_{9.16|6.86}.oniprofile"
                let file = format!("{}_{}.oniprofile", profiles::safe_filename(&name), if device.ends_with("5408") { "9.16" } else { "6.86" });
                self.pick(platform::Pick::SaveProfilePackage(file), move |p| Some(Msg::ExportProfile(name, device, p.first()?.clone())))
            }
            Command::ImportProfile { device } => self.pick(platform::Pick::ProfilePackage, move |p| Some(Msg::ImportProfile(device, p.first()?.clone()))),
            Command::ImportLegacyProfiles => self.pick(platform::Pick::LegacyProfiles, |p| Some(Msg::ImportLegacyProfiles(p.first()?.clone()))),
            Command::ExportLegacyProfiles => self.pick(platform::Pick::SaveLegacyProfiles("ONI Profiles.onitheme".into()), |p| Some(Msg::ExportLegacyProfiles(p.first()?.clone()))),
            Command::OpenLogs => {
                let dir = app_data_dir().join("logs");
                let _ = std::fs::create_dir_all(&dir);
                if let Err(e) = platform::open_folder(&dir) {
                    self.shared.event(UiEvent::Status(e));
                }
            }
            Command::OpenHwinfo => match platform::launch_hwinfo() {
                Ok(msg) | Err(msg) => self.shared.event(UiEvent::Status(msg)),
            },
            Command::OpenDesigner => self.shared.event(UiEvent::Navigate("studio2")),
            other => self.post(Msg::Cmd(other)),
        }
    }

    fn shutdown(&mut self) {
        let Some(worker) = self.worker.lock().unwrap().take() else { return };
        let (tx, rx) = channel();
        self.post(Msg::Shutdown(tx));
        let _ = rx.recv_timeout(Duration::from_secs(10));
        let _ = worker.join();
    }
}

// ---------------------------------------------------------------------------------------------
// Backend worker

const HISTORY: usize = 40;

/// Latest provider values and provider health lines, written by the sensor thread.
type SensorSlot = Arc<Mutex<(Arc<Vec<SensorValue>>, Vec<String>)>>;

/// (UI key, name, icon, semantic alias, unit shown)
const SENSOR_TILES: [(&str, &str, &str, &str, &str); 9] = [
    ("cpu_temp", "CPU Temp", "thermo", "cpu_temp", "°C"),
    ("gpu_temp", "GPU Temp", "thermo", "gpu_temp", "°C"),
    ("cpu_load", "CPU Load", "cpu", "cpu_usage", "%"),
    ("gpu_load", "GPU Load", "gauge", "gpu_usage", "%"),
    ("ram", "RAM", "memory", "ram_usage", "%"),
    ("fps", "FPS", "fps", "fps", ""),
    ("cpu_clock", "CPU Clock", "cpu", "cpu_clock", " MHz"),
    ("gpu_clock", "GPU Clock", "gauge", "gpu_clock", " MHz"),
    ("vram", "VRAM", "memory", "vram_used", " GB"),
];

/// RAM tile: a load percentage when any provider reports one; otherwise the used amount (Afterburner's
/// "RAM usage" is in MB) shown in GB, never a megabyte count with a % sign.
fn ram_tile(values: &[SensorValue], unit: &mut &'static str) -> Option<f32> {
    let percent = values.iter().find(|s| {
        let k = s.definition.name.to_ascii_lowercase().replace([' ', '_'], "");
        s.unit().trim() == "%" && (k.contains("memoryload") || k.contains("memoryusage") || k.contains("ramusage") || k == "ram")
    });
    if let Some(n) = percent.and_then(|s| s.value.as_f64()) {
        *unit = "%";
        return Some(n as f32);
    }
    let s = oni_sensors::resolve_semantic_sensor("ram_usage", values)?;
    let n = s.value.as_f64()? as f32;
    let u = s.unit().trim().to_ascii_lowercase();
    if u == "%" { *unit = "%"; return Some(n); }
    *unit = " GB";
    Some(if u == "gb" { n } else { n / 1024.0 })
}

struct Backend {
    opts_host: Box<dyn DeviceHost>,
    shared: Arc<Shared>,
    tx: Sender<Msg>,
    store: SettingsStore,
    settings: AppSettings,
    dirty_since: Option<Instant>,
    engines: HashMap<String, DisplayEngine>,
    present: Vec<String>,
    themes: SensorThemeStore,
    theme_list: Vec<StoredTheme>,
    thumbs: PathBuf,
    runtime: SensorThemeOutputRuntime,
    sensors: SensorSlot,
    sensor_interval: Arc<AtomicU64>,
    sensor_ctl: Arc<SensorCtl>,
    sensor_factory: Option<SensorFactory>,
    sensor_thread: Option<JoinHandle<()>>,
    ui_active: bool,
    next_trim: Option<Instant>,
    trim_step: u32,
    thumbs_started: bool,
    history: HashMap<&'static str, VecDeque<f32>>,
    last_sensor_poll: f64,
    scan_every: Duration,
    next_scan: Instant,
    next_heal: Instant,
    autostart: bool,
    global_brightness: u8,
    editing_theme: Option<String>,
    usage: platform::Usage,
    errors: HashMap<String, String>,
    /// `.oniprofile` read but not yet saved (compatibility / replace prompt).
    pending_import: Option<(PendingImport, oni_themes::profiles::profile::ImportedProfile)>,
}

impl Backend {
    fn new(opts: LiveOptions, shared: Arc<Shared>, tx: Sender<Msg>) -> Self {
        let store = SettingsStore::new(&opts.settings_path);
        let settings = store.load();
        let sensors = Arc::new(Mutex::new((Arc::new(Vec::new()), Vec::new())));
        let sensor_interval = Arc::new(AtomicU64::new(settings.sensor_interval_ms.clamp(100, 10_000) as u64));
        let sensor_ctl = Arc::new(SensorCtl::default());
        let ui_active = !opts.start_hidden;
        let themes = match &opts.builtin_themes {
            Some(dir) => SensorThemeStore::with_builtins(opts.user_themes.clone(), dir.clone()),
            None => SensorThemeStore::new(Some(opts.user_themes.clone()), None),
        };
        let global_brightness = settings.profiles.get(&settings.active_profile).and_then(|p| p.values().next()).map(|p| p.brightness.clamp(0, 100) as u8).unwrap_or(100);
        let mut b = Self {
            opts_host: opts.host, shared, tx, store, settings, dirty_since: None, engines: HashMap::new(), present: Vec::new(), themes, theme_list: Vec::new(),
            thumbs: opts.cache_dir.join("theme-thumbs"), runtime: SensorThemeOutputRuntime::default(), sensors, sensor_interval, sensor_ctl, sensor_factory: Some(opts.sensors), sensor_thread: None,
            ui_active, next_trim: None, trim_step: 0, thumbs_started: false,
            history: HashMap::new(), last_sensor_poll: 0.0, scan_every: opts.scan_every, next_scan: Instant::now() + opts.scan_every, next_heal: Instant::now(),
            autostart: opts.autostart, global_brightness, editing_theme: None, usage: platform::Usage::default(), errors: HashMap::new(), pending_import: None,
        };
        b.reload_themes();
        b
    }

    // ----- devices

    fn scan(&mut self) {
        let present: Vec<&'static DeviceSpec> = self.opts_host.present();
        self.present = present.iter().map(|s| s.id.to_string()).collect();
        for spec in present {
            let id = spec.id.to_string();
            if !self.engines.contains_key(&id) {
                let mut e = DisplayEngine::new(spec, self.opts_host.sinks());
                e.auto_reconnect = self.settings.auto_reconnect;
                e.set_lean(!self.ui_active);
                self.engines.insert(id.clone(), e);
                // a panel that appears later gets its saved output, like a start-up restore
                self.restore_device(&id);
            }
        }
    }

    fn restore(&mut self) {
        self.scan();
        self.next_scan = Instant::now() + self.scan_every;
    }

    fn profile(&self, device: &str) -> DisplayProfile {
        self.settings.profiles.get(&self.settings.active_profile).and_then(|p| p.get(device)).cloned().unwrap_or_default()
    }

    fn restore_device(&mut self, device: &str) {
        if !self.settings.restore_previous_media {
            return;
        }
        let profile = self.profile(device);
        let mode = self.settings.output_modes.get(device).cloned().unwrap_or_else(|| profile.output_mode.clone());
        if let Some(e) = self.engines.get_mut(device)
            && let Err(err) = e.apply_profile(&DisplayProfile { output_mode: if mode == "hardware_monitor" { "media".into() } else { profile.output_mode.clone() }, ..profile.clone() }) {
                self.errors.insert(device.into(), err);
            }
        let theme = self.settings.sensor_theme_ids.get(device).cloned().unwrap_or_else(|| profile.sensor_theme_id.clone());
        if !theme.is_empty() && (mode == "hardware_monitor" || mode == "media_with_sensor_overlay") {
            let _ = self.apply_theme(device, &theme, mode == "media_with_sensor_overlay");
        }
    }

    /// The engine's current profile back into the active profile (saved shortly after).
    fn remember(&mut self, device: &str) {
        let Some(e) = self.engines.get(device) else { return };
        let mut p = e.profile().clone();
        let active = self.settings.active_profile.clone();
        if let Some(mode) = self.settings.output_modes.get(device) {
            p.output_mode = if mode == "stopped" { p.output_mode } else { mode.clone() };
        }
        if let Some(t) = self.settings.sensor_theme_ids.get(device) {
            p.sensor_theme_id = t.clone();
        }
        self.settings.profiles.entry(active).or_default().insert(device.into(), p);
        self.dirty();
    }

    fn dirty(&mut self) { self.dirty_since.get_or_insert_with(Instant::now); }

    fn save_now(&mut self) {
        if let Err(e) = self.store.save(&self.settings) {
            self.shared.event(UiEvent::Status(format!("Could not save settings: {e}")));
        }
        self.dirty_since = None;
    }

    fn targets(&self, device: &str) -> Vec<String> {
        // Display sync: playback commands go to every connected display
        if self.settings.display_sync { self.engines.keys().cloned().collect() } else { vec![device.to_string()] }
    }

    fn with_profile(&mut self, device: &str, f: impl FnOnce(&mut DisplayProfile)) {
        let Some(e) = self.engines.get_mut(device) else {
            // not connected: the change is still saved for when it is
            let active = self.settings.active_profile.clone();
            let mut p = self.profile(device);
            f(&mut p);
            self.settings.profiles.entry(active).or_default().insert(device.into(), p);
            self.dirty();
            return;
        };
        let mut p = e.profile().clone();
        f(&mut p);
        if let Err(err) = e.update_profile(&p) {
            self.errors.insert(device.into(), err.clone());
            self.shared.event(UiEvent::Status(err));
        }
        self.remember(device);
    }

    fn set_mode(&mut self, device: &str, mode: &str) {
        self.settings.output_modes.insert(device.into(), mode.into());
        self.dirty();
    }

    fn show_media(&mut self, device: &str, path: &str) {
        if !Path::new(path).is_file() {
            self.shared.event(UiEvent::Status(format!("File not found: {path}")));
            return;
        }
        if !self.settings.media_library.iter().any(|m| m == path) {
            self.settings.media_library.insert(0, path.into());
        }
        self.settings.last_media_directory = Path::new(path).parent().map(|p| p.display().to_string()).unwrap_or_default();
        let over = self.settings.output_modes.get(device).map(String::as_str) == Some("media_with_sensor_overlay");
        if !over {
            self.runtime.stop(device);
            self.set_mode(device, "media");
        }
        let Some(e) = self.engines.get_mut(device) else {
            self.with_profile(device, |p| p.media = path.into());
            self.shared.event(UiEvent::Status("Display not connected — media saved for when it is".into()));
            return;
        };
        if !over {
            let _ = e.set_overlay(None);
        }
        let r = e.show_media(Path::new(path));
        if over {
            e.ownership.transition(CoreMode::MediaWithSensorOverlay);
        }
        match r {
            Ok(()) => { self.errors.remove(device); }
            Err(err) => { self.errors.insert(device.into(), err.clone()); self.shared.event(UiEvent::Status(err)); }
        }
        self.remember(device);
    }

    fn play(&mut self, device: &str) {
        let targets = self.targets(device);
        let epoch = Instant::now();
        let sync = targets.len() > 1;
        for d in targets {
            let mode = self.settings.output_modes.get(&d).cloned().unwrap_or_default();
            if mode == "hardware_monitor" {
                // a sensor theme output restarts by rendering again
                if let Some(id) = self.settings.sensor_theme_ids.get(&d).cloned() { let _ = self.apply_theme(&d, &id, false); }
                continue;
            }
            let Some(e) = self.engines.get_mut(&d) else { continue };
            if sync { e.timeline_epoch = Some(epoch); }
            match e.play() {
                Ok(()) => {
                    if mode == "stopped" || mode.is_empty() { self.set_mode(&d, "media"); }
                    self.errors.remove(&d);
                }
                Err(err) => { self.errors.insert(d.clone(), err.clone()); self.shared.event(UiEvent::Status(err)); }
            }
            self.remember(&d);
        }
    }

    fn pause(&mut self, device: &str) {
        for d in self.targets(device) {
            if let Some(e) = self.engines.get_mut(&d) { e.pause(); }
            self.remember(&d);
        }
    }

    fn stop(&mut self, device: &str) {
        for d in self.targets(device) {
            self.runtime.stop(&d);
            if let Some(e) = self.engines.get_mut(&d) { let _ = e.set_overlay(None); e.stop(); }
            self.set_mode(&d, "stopped");
            self.remember(&d);
        }
    }

    fn find_theme(&mut self, key: &str) -> Option<StoredTheme> {
        if let Some(t) = self.theme_list.iter().find(|t| t.theme.id == key || t.theme.name == key) {
            return Some(t.clone());
        }
        self.themes.get(key).ok()
    }

    fn apply_theme(&mut self, device: &str, key: &str, over_media: bool) -> Result<(), String> {
        let key = if key == "current" { self.settings.sensor_theme_ids.get(device).cloned().unwrap_or_default() } else { key.to_string() };
        let stored = self.find_theme(&key).ok_or_else(|| format!("Theme not found: {key}"))?;
        let fps = self.settings.sensor_theme_fps.get(device).copied().unwrap_or(2).clamp(1, 30) as u32;
        self.apply_input(device, ThemeInput::Sensor(&stored.theme), Some(stored.root.clone()), &stored.theme.id, fps, over_media)
    }

    /// Start a theme (classic or Studio 2) on one display and route the engine to it.
    fn apply_input(&mut self, device: &str, input: ThemeInput, root: Option<PathBuf>, id: &str, fps: u32, over_media: bool) -> Result<(), String> {
        let fps = *SENSOR_THEME_FPS.iter().min_by_key(|f| (**f as i64 - fps as i64).abs()).unwrap_or(&2);
        let mode = if over_media { "media_with_sensor_overlay" } else { "hardware_monitor" };
        let opacity = self.settings.sensor_theme_overlay_opacity.get(device).copied().unwrap_or(1.0);
        self.runtime.apply(device, input, root, fps, Some(id), mode, opacity).map_err(|e| e.to_string())?;
        self.settings.sensor_theme_ids.insert(device.into(), id.to_string());
        self.settings.sensor_theme_fps.insert(device.into(), fps as i64);
        self.settings.recent_sensor_themes.retain(|t| t != id);
        self.settings.recent_sensor_themes.insert(0, id.to_string());
        self.settings.recent_sensor_themes.truncate(12);
        self.set_mode(device, mode);
        if let Some(e) = self.engines.get_mut(device) {
            if over_media {
                // restart the media with the overlay path (animated media picks the mode up at start)
                let media = e.profile().media.clone();
                e.stop();
                e.ownership.transition(CoreMode::MediaWithSensorOverlay);
                if !media.is_empty() && Path::new(&media).is_file() {
                    e.load(Path::new(&media)).map_err(|e| e.to_string())?;
                    e.play()?;
                }
            } else {
                let _ = e.set_overlay(None);
                e.stop();
                e.ownership.transition(CoreMode::HardwareMonitor);
            }
        }
        self.remember(device);
        Ok(())
    }

    fn sensor_records(&self) -> Vec<SensorRecord> {
        let values = self.sensors.lock().unwrap().0.clone();
        values.iter().map(to_record).collect()
    }

    /// Render due sensor-theme frames and hand them to the engines.
    fn render_themes(&mut self) {
        let devices = self.runtime.active_device_ids();
        if devices.is_empty() {
            return;
        }
        let records = self.sensor_records();
        let source = RecordSource::new(&records, semantic_match);
        for d in devices {
            let Some(img) = self.runtime.render_due(&d, &source, None, None) else { continue };
            let over = self.runtime.state(&d).is_some_and(|s| s.output_mode == "media_with_sensor_overlay");
            let Some(e) = self.engines.get_mut(&d) else { continue };
            let r = if over { e.set_overlay(Some(Arc::new(img))) } else { e.show_canvas(&rgb(&img)).map(|_| ()) };
            if let Err(err) = r {
                self.errors.insert(d.clone(), err);
            }
        }
    }

    fn reload_themes(&mut self) {
        let mut list = self.themes.list_builtin();
        list.extend(self.themes.list_user());
        self.theme_list = list;
        // gallery thumbnails are interface work: rendered when a window is open, never at a tray start
        if self.ui_active {
            self.spawn_thumbnails();
        }
    }

    /// Gallery thumbnails rendered once with demonstration values, cached as PNG.
    fn spawn_thumbnails(&mut self) {
        self.thumbs_started = true;
        let missing: Vec<StoredTheme> = self.theme_list.iter().filter(|t| !thumb_fresh(&self.thumbs, t)).cloned().collect();
        if missing.is_empty() {
            return;
        }
        let (dir, tx) = (self.thumbs.clone(), self.tx.clone());
        std::thread::Builder::new().name("oni-thumbs".into()).spawn(move || {
            let _ = std::fs::create_dir_all(&dir);
            let mut r = SensorThemeRenderer::default();
            let values = sample_sensor_values();
            for t in missing {
                let (w, h) = (t.theme.canvas.width.max(1), t.theme.canvas.height.max(1));
                let k = (720.0 / w as f32).min(1.0);
                let img = r.thumbnail(&t.theme, &values, Some(&t.root), (((w as f32) * k) as u32, ((h as f32) * k) as u32));
                let _ = img.save(thumb_path(&dir, &t.theme.id));
            }
            let _ = tx.send(Msg::ThumbsReady);
        }).ok();
    }

    // ----- commands

    fn handle(&mut self, cmd: Command) {
        match cmd {
            Command::SelectDisplay(_) | Command::AddMedia | Command::ChooseMedia(_) | Command::ImportTheme | Command::ExportTheme(_)
            | Command::ExportProfile { .. } | Command::ImportProfile { .. } | Command::ImportLegacyProfiles | Command::ExportLegacyProfiles | Command::OpenHwinfo | Command::OpenDesigner | Command::OpenLogs | Command::CopyReport => {}
            Command::ShowMedia { display, path } => self.show_media(&display, &path),
            Command::Play(d) => self.play(&d),
            Command::Pause(d) => self.pause(&d),
            Command::Stop(d) => self.stop(&d),
            Command::SaveWindowGeometry(geometry, maximized) => {
                // gui.py shutdown(): normalGeometry() + isMaximized(), only with remember_window_position
                if self.settings.remember_window_position && geometry.len() == 4 && (self.settings.window_geometry != geometry || self.settings.window_maximized != maximized) {
                    self.settings.window_geometry = geometry;
                    self.settings.window_maximized = maximized;
                    self.dirty();
                }
            }
            Command::PauseAll => {
                for d in self.engines.keys().cloned().collect::<Vec<_>>() {
                    if let Some(e) = self.engines.get_mut(&d) { e.pause(); }
                    self.remember(&d);
                }
            }
            Command::Clear(d) => {
                self.stop(&d);
                if let Some(e) = self.engines.get_mut(&d) {
                    // update_profile keeps the media; a cleared profile is applied whole
                    let mut p = e.profile().clone();
                    p.media.clear();
                    p.media_type.clear();
                    p.desired_playback_state = "Stopped".into();
                    p.playing = false;
                    let _ = e.apply_profile(&p);
                    e.session().clear_media();
                    self.remember(&d);
                } else {
                    self.with_profile(&d, |p| { p.media.clear(); p.media_type.clear(); });
                }
            }
            Command::SetOutput(d, mode) => match mode {
                OutputMode::Off => self.stop(&d),
                OutputMode::Media => {
                    self.runtime.stop(&d);
                    self.set_mode(&d, "media");
                    if let Some(e) = self.engines.get_mut(&d) {
                        let _ = e.set_overlay(None);
                        let media = e.profile().media.clone();
                        e.ownership.transition(CoreMode::Media);
                        if !media.is_empty()
                            && let Err(err) = e.show_media(Path::new(&media)) { self.shared.event(UiEvent::Status(err)); }
                    }
                    self.remember(&d);
                }
                OutputMode::SensorTheme | OutputMode::SensorOverMedia => {
                    let theme = self.settings.sensor_theme_ids.get(&d).cloned().or_else(|| self.theme_list.iter().find(|t| oni_themes::theme::display_preset(&d) == Some((t.theme.canvas.width, t.theme.canvas.height))).map(|t| t.theme.id.clone()));
                    match theme {
                        Some(t) => if let Err(e) = self.apply_theme(&d, &t, mode == OutputMode::SensorOverMedia) { self.shared.event(UiEvent::Status(e)); },
                        None => self.shared.event(UiEvent::Status("Choose a sensor theme first".into())),
                    }
                }
            },
            Command::SetFit(d, fit) => self.with_profile(&d, |p| p.fit_mode = fit),
            Command::SetFps(d, fps) => self.with_profile(&d, |p| p.fps = profile_fps(&fps)),
            Command::SetQuality(d, q) => self.with_profile(&d, |p| p.quality = q),
            Command::SetBrightness(d, b) => {
                // gui.py _sync_brightness: with Display Sync and Link brightness on, every panel follows
                let targets = if self.settings.display_sync && self.settings.link_brightness { self.engines.keys().cloned().chain(std::iter::once(d.clone())).collect::<std::collections::BTreeSet<_>>().into_iter().collect() } else { vec![d] };
                for d in targets { self.with_profile(&d, |p| p.brightness = b.min(100) as i64); }
            }
            Command::SetGlobalBrightness(b) => {
                self.global_brightness = b.min(100);
                for d in self.engines.keys().cloned().collect::<Vec<_>>() { self.with_profile(&d, |p| p.brightness = b.min(100) as i64); }
            }
            Command::Zoom(d, f) => self.with_profile(&d, |p| p.zoom = (p.zoom * f as f64).clamp(oni_media::ZOOM_MIN, oni_media::ZOOM_MAX)),
            Command::Pan(d, x, y) => self.with_profile(&d, |p| { p.pan_x += x as i64; p.pan_y += y as i64; }),
            Command::CenterMedia(d) => self.with_profile(&d, |p| { p.pan_x = 0; p.pan_y = 0; }),
            Command::RotateMedia(d) => self.with_profile(&d, |p| p.rotation = (p.rotation + 90).rem_euclid(360)),
            Command::ResetFraming(d) => self.with_profile(&d, |p| { p.pan_x = 0; p.pan_y = 0; p.zoom = 1.0; p.rotation = 0; }),
            Command::SyncDisplays(on) => { self.settings.display_sync = on; self.dirty(); }
            Command::ScanDisplays | Command::RefreshDiagnostics => { self.scan(); self.shared.event(UiEvent::Status(format!("{} display(s) connected", self.present.len()))); }
            Command::RemoveMedia(m) => { self.settings.media_library.retain(|x| x != &m); self.dirty(); }
            Command::ApplyTheme { display, theme, over_media } => match self.apply_theme(&display, &theme, over_media) {
                Ok(()) => self.shared.event(UiEvent::Status(format!("{} applied", self.settings.sensor_theme_ids.get(&display).cloned().unwrap_or(theme)))),
                Err(e) => self.shared.event(UiEvent::Status(e)),
            },
            Command::EditTheme(id) => { self.editing_theme = Some(id); self.shared.event(UiEvent::Navigate("studio")); }
            Command::NewTheme => {
                let preset = self.present.first().cloned().unwrap_or_else(|| "0416:5408".into());
                match self.themes.create("Untitled theme", &preset, None, None).and_then(|t| { self.themes.save(&t)?; Ok(t) }) {
                    Ok(t) => { self.editing_theme = Some(t.id.clone()); self.reload_themes(); self.shared.event(UiEvent::Navigate("studio")); }
                    Err(e) => self.shared.event(UiEvent::Status(e.to_string())),
                }
            }
            Command::DuplicateTheme(id) => {
                let name = self.find_theme(&id).map(|t| format!("{} Copy", t.theme.name)).unwrap_or_else(|| "Theme Copy".into());
                match self.themes.duplicate(&id, &name) { Ok(_) => { self.reload_themes(); self.shared.event(UiEvent::Status(format!("{name} created"))); } Err(e) => self.shared.event(UiEvent::Status(e.to_string())) }
            }
            Command::DeleteTheme(id) => {
                if self.theme_list.iter().any(|t| t.theme.id == id && t.built_in) {
                    self.shared.event(UiEvent::Status("Built-in themes can't be deleted — duplicate it to make your own".into()));
                } else {
                    match self.themes.delete(&id) { Ok(()) => { self.reload_themes(); self.shared.event(UiEvent::Status("Theme deleted".into())); } Err(e) => self.shared.event(UiEvent::Status(e.to_string())) }
                }
            }
            Command::FavoriteTheme(id) => {
                if self.settings.sensor_theme_favorites.contains(&id) { self.settings.sensor_theme_favorites.retain(|x| x != &id) } else { self.settings.sensor_theme_favorites.push(id) }
                self.dirty();
            }
            Command::ApplyProfile(name) => {
                if !self.settings.profiles.contains_key(&name) {
                    self.shared.event(UiEvent::Status(format!("Profile not found: {name}")));
                    return;
                }
                self.settings.active_profile = name.clone();
                for d in self.engines.keys().cloned().collect::<Vec<_>>() {
                    self.runtime.stop(&d);
                    let p = self.profile(&d);
                    let mode = if p.output_mode.is_empty() { "media".to_string() } else { p.output_mode.clone() };
                    self.settings.output_modes.insert(d.clone(), if p.media.is_empty() && p.sensor_theme_id.is_empty() { "stopped".into() } else { mode.clone() });
                    if !p.sensor_theme_id.is_empty() { self.settings.sensor_theme_ids.insert(d.clone(), p.sensor_theme_id.clone()); }
                    if let Some(e) = self.engines.get_mut(&d) {
                        let _ = e.set_overlay(None);
                        e.stop();
                        if let Err(err) = e.apply_profile(&DisplayProfile { output_mode: if mode == "hardware_monitor" { "media".into() } else { mode.clone() }, ..p.clone() }) { self.errors.insert(d.clone(), err); }
                    }
                    if (mode == "hardware_monitor" || mode == "media_with_sensor_overlay") && !p.sensor_theme_id.is_empty() {
                        let _ = self.apply_theme(&d, &p.sensor_theme_id, mode == "media_with_sensor_overlay");
                    }
                }
                self.dirty();
                self.shared.event(UiEvent::Status(format!("Profile \"{name}\" applied")));
            }
            Command::ManageProfiles => {
                let n = (1..).map(|i| format!("Profile {i}")).find(|n| !self.settings.profiles.contains_key(n)).unwrap();
                self.save_profile(&n);
            }
            Command::SaveProfile(name) => self.save_profile(&name),
            Command::CreateProfile(name) => match profiles::normalize_profile_name(&name) {
                Ok(n) if self.settings.profiles.contains_key(&n) => self.shared.event(UiEvent::Status(format!("A profile named \"{n}\" already exists"))),
                Ok(n) => self.save_profile(&n),
                Err(e) => self.shared.event(UiEvent::Status(e.to_string())),
            },
            Command::RenameProfile(old, new) => match profiles::rename_profile(&mut self.settings, &old, &new, false) {
                Ok(n) => {
                    // gui.py rename(): the profile's monitor layouts move with it
                    if let Some(m) = self.settings.monitor_layouts.as_object_mut() && let Some(v) = m.remove(&old) { m.insert(n.clone(), v); }
                    self.dirty(); self.shared.event(UiEvent::Status(format!("Renamed to \"{n}\"")));
                }
                Err(e) => self.shared.event(UiEvent::Status(e.to_string())),
            },
            Command::DuplicateProfile(src, new) => match profiles::duplicate_profile(&mut self.settings, &src, &new) {
                Ok(n) => {
                    if let Some(m) = self.settings.monitor_layouts.as_object_mut() && let Some(v) = m.get(&src).cloned() { m.insert(n.clone(), v); }
                    self.dirty(); self.shared.event(UiEvent::Status(format!("Profile \"{n}\" created")));
                }
                Err(e) => self.shared.event(UiEvent::Status(e.to_string())),
            },
            Command::DeleteProfile(name) => {
                if self.settings.profiles.len() <= 1 {
                    self.shared.event(UiEvent::Status("The last profile can't be deleted".into()));
                    return;
                }
                match profiles::delete_profile(&mut self.settings, &name) {
                    Ok(()) => {
                        if let Some(m) = self.settings.monitor_layouts.as_object_mut() { m.remove(&name); }
                        if !self.settings.profiles.contains_key(&self.settings.active_profile) && let Some(first) = self.settings.profiles.keys().next().cloned() { self.settings.active_profile = first; }
                        self.dirty(); self.shared.event(UiEvent::Status(format!("Profile \"{name}\" deleted")));
                    }
                    Err(_) if name == "Default" => self.shared.event(UiEvent::Status("The Default profile can't be deleted".into())),
                    Err(e) => self.shared.event(UiEvent::Status(e.to_string())),
                }
            }
            Command::ResolveImport(accept) => {
                if let Some((_, imported)) = self.pending_import.take() {
                    if accept { self.finish_import(imported); } else { self.shared.event(UiEvent::Status("Import cancelled".into())); }
                }
            }
            Command::SaveSettings(s) => self.save_settings(s),
            Command::SetResourceMode(m) => {
                if let Some(mode) = output::resource_mode(&m) {
                    self.settings.performance_mode = mode.name.into();
                    self.settings.sensor_interval_ms = mode.sensor_interval_ms as i64;
                    self.sensor_interval.store(mode.sensor_interval_ms as u64, Ordering::SeqCst);
                    self.sensor_ctl.notify();
                    self.dirty();
                }
            }
            Command::Quit => {}
        }
    }

    fn save_profile(&mut self, name: &str) {
        let source_profile = self.settings.active_profile.clone();
        if source_profile != name && let Some(m) = self.settings.monitor_layouts.as_object_mut() && let Some(v) = m.get(&source_profile).cloned() { m.insert(name.to_string(), v); }
        let devices: Vec<String> = REVIEWED.iter().map(|s| s.id.to_string()).collect();
        let mut result = Ok(String::new());
        for d in devices {
            let p = self.engines.get(&d).map(|e| e.profile().clone()).unwrap_or_else(|| self.profile(&d));
            let p = DisplayProfile { output_mode: self.settings.output_modes.get(&d).cloned().filter(|m| m != "stopped").unwrap_or(p.output_mode.clone()), sensor_theme_id: self.settings.sensor_theme_ids.get(&d).cloned().unwrap_or_default(), ..p };
            result = profiles::save_device_profile(&mut self.settings, name, &d, &p, true);
            if result.is_err() { break; }
        }
        match result {
            Ok(n) => { self.dirty(); self.shared.event(UiEvent::Status(format!("Profile \"{n}\" saved"))); }
            Err(e) => self.shared.event(UiEvent::Status(e.to_string())),
        }
    }

    fn settings_dir(&self) -> PathBuf { self.store.path.parent().map(Path::to_path_buf).unwrap_or_else(app_data_dir) }

    fn export_profile(&self, name: &str, device: &str, path: &Path) -> Result<PathBuf, String> {
        let profile = self.settings.profiles.get(name).and_then(|p| p.get(device)).ok_or("The selected profile has no settings for this display.")?;
        let layout = self.settings.monitor_layouts.get(name).and_then(|l| l.get(device));
        oni_themes::profiles::profile::export_profile(
            path, name, device, &profile.to_value(), layout,
            self.settings.output_modes.get(device).map(String::as_str).unwrap_or("media"),
            self.settings.monitor_templates.get(device).map(String::as_str).unwrap_or(""),
            self.settings.preview_scales.get(device).copied().unwrap_or(100),
            &format!("ONI Thermal LCD Control {}", env!("CARGO_PKG_VERSION")),
        ).map_err(|e| e.to_string())
    }

    fn import_profile(&mut self, device: &str, path: &Path) {
        use oni_themes::profiles::profile::{Compatibility, import_profile};
        match import_profile(path, &self.settings_dir().join("profile-assets"), device) {
            Ok(imported) => {
                let replaces = self.settings.profiles.contains_key(&imported.name);
                if imported.compatibility == Compatibility::Exact && !replaces {
                    self.finish_import(imported);
                } else {
                    let pending = PendingImport {
                        name: imported.name.clone(), source_device: imported.source_device.clone().unwrap_or_else(|| "unknown device".into()), target_device: device.into(),
                        compatibility: imported.compatibility.as_str().into(), replaces, warnings: imported.warnings.clone(),
                    };
                    self.pending_import = Some((pending, imported));
                }
            }
            Err(e) => self.shared.event(UiEvent::Status(format!("Import failed: {e}"))),
        }
    }

    /// gui.py import_package() after the prompts: save the record, layout, output mode, template, scale.
    fn finish_import(&mut self, r: oni_themes::profiles::profile::ImportedProfile) {
        let dev = r.target_device.clone();
        let p = DisplayProfile::from_value(&serde_json::Value::Object(r.profile.clone()));
        let overwrite = self.settings.profiles.contains_key(&r.name);
        match profiles::save_device_profile(&mut self.settings, &r.name, &dev, &p, overwrite) {
            Ok(name) => {
                if let Some(layout) = r.monitor_layout.clone() {
                    if !self.settings.monitor_layouts.is_object() { self.settings.monitor_layouts = serde_json::json!({}); }
                    let m = self.settings.monitor_layouts.as_object_mut().expect("object");
                    let entry = m.entry(name.clone()).or_insert_with(|| serde_json::json!({}));
                    if !entry.is_object() { *entry = serde_json::json!({}); }
                    entry.as_object_mut().expect("object").insert(dev.clone(), layout);
                }
                self.settings.output_modes.insert(dev.clone(), r.output_mode.clone());
                self.settings.monitor_templates.insert(dev.clone(), r.sensor_template.clone());
                self.settings.preview_scales.insert(dev.clone(), r.preview_scale);
                self.save_now();
                let notes = if r.warnings.is_empty() { String::new() } else { format!(" — {}", r.warnings.join("; ")) };
                self.shared.event(UiEvent::Status(format!("Profile \"{name}\" imported{notes}")));
            }
            Err(e) => self.shared.event(UiEvent::Status(format!("Import failed: {e}"))),
        }
    }

    fn profile_bundle(&self) -> oni_themes::profiles::bundle::ProfileSettings {
        oni_themes::profiles::bundle::ProfileSettings {
            active_profile: self.settings.active_profile.clone(),
            profiles: self.settings.profiles.iter().map(|(n, devs)| (n.clone(), serde_json::Value::Object(devs.iter().map(|(d, p)| (d.clone(), p.to_value())).collect()))).collect(),
            monitor_layouts: self.settings.monitor_layouts.as_object().cloned().unwrap_or_default(),
        }
    }

    fn import_legacy(&mut self, path: &Path) {
        use oni_themes::profiles::bundle::{import_theme, merge_theme};
        let r = import_theme(path, Some(&self.settings_dir().join("profile-assets").join("legacy"))).and_then(|(data, warnings)| {
            let mut bundle = self.profile_bundle();
            merge_theme(&mut bundle, &data)?;
            Ok((bundle, warnings))
        });
        match r {
            Ok((bundle, warnings)) => {
                for (name, devs) in &bundle.profiles {
                    let entry = devs.as_object().into_iter().flatten().map(|(d, v)| (d.clone(), DisplayProfile::from_value(v))).collect();
                    self.settings.profiles.insert(name.clone(), entry);
                }
                self.settings.monitor_layouts = serde_json::Value::Object(bundle.monitor_layouts);
                self.save_now();
                let notes = if warnings.is_empty() { String::new() } else { format!(" — {}", warnings.join("; ")) };
                self.shared.event(UiEvent::Status(format!("Legacy profiles imported{notes}")));
            }
            Err(e) => self.shared.event(UiEvent::Status(format!("Import failed: {e}"))),
        }
    }

    fn profile_cards(&self) -> Vec<Profile> {
        let order = self.display_order();
        self.settings.profiles.iter().map(|(name, devices)| {
            let mut ids: Vec<&String> = order.iter().filter(|d| devices.contains_key(*d)).collect();
            ids.extend(devices.keys().filter(|d| !order.contains(d)));
            Profile {
                name: name.clone(),
                active: *name == self.settings.active_profile,
                displays: ids.into_iter().map(|d| {
                    let p = &devices[d];
                    let output = mode_label(&p.output_mode, &p.media).to_string();
                    let file = std::path::Path::new(&p.media).file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
                    let theme = (!p.sensor_theme_id.is_empty()).then(|| self.theme_list.iter().find(|t| t.theme.id == p.sensor_theme_id).map(|t| t.theme.name.clone()).unwrap_or_else(|| p.sensor_theme_id.clone()));
                    let source = match (p.output_mode.as_str(), theme) {
                        ("hardware_monitor", Some(t)) => t,
                        ("media_with_sensor_overlay", Some(t)) if !file.is_empty() => format!("{t} over {file}"),
                        ("media_with_sensor_overlay", Some(t)) => t,
                        _ => file,
                    };
                    ProfileDisplay {
                        device: d.clone(),
                        device_name: REVIEWED.iter().find(|s| s.id.to_string() == *d).map(|s| s.model.to_string()).unwrap_or_else(|| d.clone()),
                        output, source, fps: p.fps.clone(), fit: p.fit_mode.clone(), brightness: p.brightness.clamp(0, 100) as u8, quality: p.quality.clone(),
                    }
                }).collect(),
            }
        }).collect()
    }

    fn save_settings(&mut self, s: SettingsState) {
        let startup_changed = s.start_with_windows != self.settings.start_with_windows || s.start_minimized != self.settings.start_minimized;
        let st = &mut self.settings;
        st.start_with_windows = s.start_with_windows;
        st.start_minimized = s.start_minimized;
        st.minimize_to_tray = s.minimize_to_tray;
        st.restore_previous_media = s.restore_previous_media;
        st.auto_reconnect = s.auto_reconnect;
        st.stale_frame_dropping = s.stale_frame_dropping;
        st.resume_playback = s.resume_playback;
        st.hardware_decode = s.hardware_decode;
        st.theme_name = oni_core::themes::normalize_theme_name(&s.theme_name).to_string();
        st.classic_layout = s.classic_layout;
        st.effects_enabled = s.effects_enabled;
        st.celestial_motion = s.motion.clone();
        st.sensor_interval_ms = s.sensor_interval_ms.clamp(100, 10_000) as i64;
        st.close_button_behavior = if s.close_button_behavior == "exit_application" { "exit_application".into() } else { "minimize_to_tray".into() };
        st.close_to_tray = st.close_button_behavior != "exit_application";
        st.default_fps = s.default_fps.clone();
        st.default_display_mode = s.default_display_mode.clone();
        st.performance_mode = s.performance_mode.clone();
        st.display_sync = s.display_sync;
        st.remember_window_position = s.remember_window_position;
        st.link_brightness = s.link_brightness;
        // gui.py set_unified_view: only meaningful with sync on
        st.unified_sync_view = s.unified_sync_view && s.display_sync;
        st.display_layout = if s.display_layout == "side_by_side" { "side_by_side".into() } else { "stacked".into() };
        st.sidebar_expanded = s.sidebar_expanded;
        self.sensor_interval.store(self.settings.sensor_interval_ms as u64, Ordering::SeqCst);
        self.sensor_ctl.notify();
        let auto = self.settings.auto_reconnect;
        for e in self.engines.values_mut() { e.auto_reconnect = auto; }
        if startup_changed && self.autostart
            && let Err(e) = self.write_startup(true) { self.shared.event(UiEvent::Status(format!("Startup entry: {e}"))); }
        self.save_now();
    }

    fn startup_command(&self) -> String {
        let exe = std::env::current_exe().unwrap_or_else(|_| PathBuf::from("oni.exe"));
        // Windows startup always starts in the background (never a window at boot)
        oni_core::startup::startup_command(&exe, true, false)
    }

    /// `force` writes / removes the value; otherwise only a missing value is written back (the 5-minute
    /// self-heal never re-points an entry that belongs to another ONI build).
    fn write_startup(&self, force: bool) -> std::io::Result<()> {
        let m = oni_core::startup::StartupManager::system();
        let cmd = self.startup_command();
        if force { m.set_enabled(self.settings.start_with_windows, &cmd) } else if self.settings.start_with_windows && m.current_command().is_none() { m.set_enabled(true, &cmd) } else { Ok(()) }
    }

    // ----- loop

    fn run(&mut self, rx: Receiver<Msg>) {
        let mut next_publish = Instant::now();
        if !self.ui_active {
            self.enter_background();
        }
        loop {
            let themes_active = !self.runtime.active_device_ids().is_empty();
            self.update_sensor_demand(themes_active);
            let now = Instant::now();
            let wait = if themes_active {
                Duration::from_millis(33)
            } else if self.ui_active {
                next_publish.saturating_duration_since(now).clamp(Duration::from_millis(20), Duration::from_millis(250))
            } else {
                // hidden and no sensor theme: sleep until the next scan / heal / save / trim deadline
                let mut until = self.next_scan.min(self.next_heal);
                if let Some(t) = self.dirty_since { until = until.min(t + Duration::from_millis(850)); }
                if let Some(t) = self.next_trim { until = until.min(t); }
                until.saturating_duration_since(now).clamp(Duration::from_millis(20), Duration::from_secs(5))
            };
            let mut changed = false;
            match rx.recv_timeout(wait) {
                Ok(m) => {
                    if !self.dispatch(m) { return; }
                    changed = true;
                    while let Ok(m) = rx.try_recv() {
                        if !self.dispatch(m) { return; }
                    }
                }
                Err(RecvTimeoutError::Timeout) => {}
                Err(RecvTimeoutError::Disconnected) => { self.finish(); return; }
            }
            self.shared.stats.backend_wakeups.fetch_add(1, Ordering::Relaxed);
            if themes_active {
                self.render_themes();
            }
            let now = Instant::now();
            if now >= self.next_scan {
                self.next_scan = now + self.scan_every;
                self.scan();
                for e in self.engines.values_mut() { e.tick_reconnect(); }
            }
            if now >= self.next_heal {
                self.next_heal = now + Duration::from_secs(300);
                if self.autostart { let _ = self.write_startup(false); }
            }
            if self.dirty_since.is_some_and(|t| t.elapsed() > Duration::from_millis(800)) {
                self.save_now();
            }
            if !self.ui_active && self.next_trim.is_some_and(|t| now >= t) {
                self.trim_now();
            }
            // hidden: no periodic snapshots (nothing reads them); commands still publish their result
            if changed || (self.ui_active && now >= next_publish) {
                next_publish = now + Duration::from_millis(self.publish_interval_ms());
                self.publish();
            }
        }
    }

    /// Snapshot period while a window is open: the resource mode's diagnostics interval (gui.py).
    fn publish_interval_ms(&self) -> u64 {
        output::resource_mode(&self.settings.performance_mode).map(|m| m.diagnostics_interval_ms as u64).unwrap_or(500).clamp(100, 5000)
    }

    /// Sensors are read only while something shows them: an open window or a sensor theme / overlay.
    fn update_sensor_demand(&mut self, themes_active: bool) {
        let wanted = self.ui_active || themes_active;
        if wanted && self.sensor_thread.is_none() {
            self.spawn_sensor_thread();
        }
        self.sensor_ctl.set_wanted(wanted);
    }

    fn spawn_sensor_thread(&mut self) {
        let Some(factory) = self.sensor_factory.take() else { return };
        let (slot, interval, ctl, shared) = (self.sensors.clone(), self.sensor_interval.clone(), self.sensor_ctl.clone(), self.shared.clone());
        self.shared.stats.sensor_thread.store(true, Ordering::Relaxed);
        self.sensor_thread = std::thread::Builder::new().name("oni-sensors".into()).spawn(move || {
            let mut feed = factory();
            loop {
                if !ctl.wait_wanted() { return; }
                let (values, health) = feed.poll();
                shared.stats.sensor_polls.fetch_add(1, Ordering::Relaxed);
                *slot.lock().unwrap() = (Arc::new(values), health);
                shared.generation.fetch_add(1, Ordering::SeqCst);
                if !ctl.sleep(Duration::from_millis(interval.load(Ordering::SeqCst))) { return; }
            }
        }).ok();
    }

    fn enter_background(&mut self) {
        for e in self.engines.values_mut() { e.set_lean(true); }
        // paint_memory.py: trim 1.5 s after hiding, again after 45 s, then every 5 minutes
        self.trim_step = 0;
        self.next_trim = Some(Instant::now() + Duration::from_millis(1500));
    }

    fn enter_foreground(&mut self) {
        self.next_trim = None;
        for e in self.engines.values_mut() { e.set_lean(false); }
        if !self.thumbs_started {
            self.spawn_thumbnails();
        }
        self.publish();
    }

    fn trim_now(&mut self) {
        for e in self.engines.values_mut() { e.trim_memory(); }
        platform::trim_working_set();
        self.shared.stats.trims.fetch_add(1, Ordering::Relaxed);
        self.trim_step += 1;
        let next = match self.trim_step { 1 => Duration::from_secs(45), _ => Duration::from_secs(300) };
        self.next_trim = Some(Instant::now() + next);
    }

    /// false = stop the loop
    fn dispatch(&mut self, m: Msg) -> bool {
        match m {
            Msg::Cmd(c) => self.handle(c),
            Msg::AddMedia(paths) => {
                let mut added = 0;
                for p in paths.into_iter().rev() {
                    if !self.settings.media_library.contains(&p) { self.settings.media_library.insert(0, p); added += 1; }
                }
                if let Some(first) = self.settings.media_library.first() { self.settings.last_media_directory = Path::new(first).parent().map(|p| p.display().to_string()).unwrap_or_default(); }
                self.dirty();
                self.shared.event(UiEvent::Status(format!("{added} item(s) added to the library")));
            }
            Msg::ImportTheme(path) => match self.themes.import_package(&path) {
                Ok(t) => { self.reload_themes(); self.shared.event(UiEvent::Status(format!("{} imported", t.name))); }
                Err(e) => self.shared.event(UiEvent::Status(e.to_string())),
            },
            Msg::ExportTheme(id, path) => {
                let preview = image::open(thumb_path(&self.thumbs, &id)).ok().map(|i| i.into_rgba8());
                let r = if self.themes.get(&id).is_ok_and(|t| t.built_in) {
                    let stored = self.themes.get(&id).unwrap();
                    oni_themes::package::export_theme_package(&stored.theme, &path, Some(&stored.root), preview.as_ref())
                } else {
                    self.themes.export_package(&id, &path, preview.as_ref())
                };
                match r { Ok(p) => self.shared.event(UiEvent::Status(format!("Exported to {}", p.display()))), Err(e) => self.shared.event(UiEvent::Status(e.to_string())) }
            }
            Msg::ExportProfile(name, device, path) => match self.export_profile(&name, &device, &path) {
                Ok(p) => self.shared.event(UiEvent::Status(format!("Exported to {}", p.display()))),
                Err(e) => self.shared.event(UiEvent::Status(format!("Export failed: {e}"))),
            },
            Msg::ImportProfile(device, path) => self.import_profile(&device, &path),
            Msg::ImportLegacyProfiles(path) => self.import_legacy(&path),
            Msg::ExportLegacyProfiles(path) => match oni_themes::profiles::bundle::export_theme(&path, &self.profile_bundle(), true) {
                Ok(p) => self.shared.event(UiEvent::Status(format!("Exported to {}", p.display()))),
                Err(e) => self.shared.event(UiEvent::Status(format!("Export failed: {e}"))),
            },
            Msg::ThumbsReady => {}
            Msg::UiActive(active) => {
                if active != self.ui_active {
                    self.ui_active = active;
                    if active { self.enter_foreground(); } else { self.enter_background(); }
                }
            }
            Msg::ShowTheme { theme, root, displays, fps } => {
                for d in &displays {
                    let over = self.settings.output_modes.get(d).map(String::as_str) == Some("media_with_sensor_overlay");
                    if let Err(e) = self.apply_input(d, ThemeInput::Sensor(&theme), root.clone(), &theme.id, fps, over) { self.shared.event(UiEvent::Status(e)); }
                }
            }
            Msg::ShowStudio2 { theme, root, displays, fps } => {
                for d in &displays {
                    let over = self.settings.output_modes.get(d).map(String::as_str) == Some("media_with_sensor_overlay");
                    if let Err(e) = self.apply_input(d, ThemeInput::Studio2(&theme), root.clone(), &theme.id, fps, over) { self.shared.event(UiEvent::Status(e)); }
                }
            }
            Msg::Shutdown(reply) => {
                self.finish();
                let _ = reply.send(());
                return false;
            }
        }
        true
    }

    fn finish(&mut self) {
        for d in self.engines.keys().cloned().collect::<Vec<_>>() { self.remember(&d); }
        self.save_now();
        self.runtime.clear();
        for e in self.engines.values_mut() { e.shutdown(); }
        self.engines.clear();
        self.sensor_ctl.stop();
        if let Some(t) = self.sensor_thread.take() { let _ = t.join(); }
    }

    // ----- snapshot

    fn publish(&mut self) {
        let snapshot = self.snapshot();
        self.shared.publish(snapshot);
    }

    fn snapshot(&mut self) -> Snapshot {
        let (values, health) = { let g = self.sensors.lock().unwrap(); (g.0.clone(), g.1.clone()) };
        let sensors = self.sensor_tiles(&values);
        let displays: Vec<DisplayInfo> = self.display_order().iter().filter_map(|id| self.display_info(id)).collect();
        let runtime = self.runtime_stats(&displays);
        Snapshot {
            diagnostics: self.diagnostics(&displays, &runtime, &health),
            displays,
            sensors,
            media: self.settings.media_library.clone(),
            themes: self.theme_items(),
            profiles: self.profile_cards(),
            pending_import: self.pending_import.as_ref().map(|(p, _)| p.clone()),
            settings: self.settings_state(),
            runtime,
            editing_theme: self.editing_theme.clone(),
            values: live_values(&values),
            provider_sensors: values.iter().map(|v| (v.definition.qualified_id(), format!("{} · {}", v.name(), v.provider()))).collect(),
            active_themes: self.settings.sensor_theme_ids.iter().filter(|(d, _)| self.runtime.state(d).is_some()).map(|(d, t)| (d.clone(), t.clone())).collect(),
            window_geometry: (self.settings.remember_window_position && self.settings.window_geometry.len() == 4).then(|| self.settings.window_geometry.clone()),
        }
    }

    fn display_order(&self) -> Vec<String> {
        let mut order: Vec<String> = self.settings.display_order.iter().filter(|d| REVIEWED.iter().any(|s| s.id.to_string() == **d)).cloned().collect();
        for s in REVIEWED.iter() {
            let id = s.id.to_string();
            if !order.contains(&id) { order.push(id); }
        }
        order
    }

    fn display_info(&self, id: &str) -> Option<DisplayInfo> {
        let spec = REVIEWED.iter().find(|s| s.id.to_string() == id)?;
        let is_5408 = id == "0416:5408";
        let engine = self.engines.get(id);
        let profile = engine.map(|e| e.profile().clone()).unwrap_or_else(|| self.profile(id));
        let status = engine.map(|e| e.status());
        let mode = self.settings.output_modes.get(id).cloned().unwrap_or_default();
        let output = match mode.as_str() { "hardware_monitor" => OutputMode::SensorTheme, "media_with_sensor_overlay" => OutputMode::SensorOverMedia, "media" => OutputMode::Media, _ => OutputMode::Off };
        let streaming = status.as_ref().is_some_and(|s| matches!(s.state, SessionState::Displaying | SessionState::Playing | SessionState::Running | SessionState::Ready | SessionState::Connected));
        let playing = engine.is_some_and(|e| e.desired() == Desired::Playing) || output == OutputMode::SensorTheme && streaming;
        let quality = profile.quality.clone();
        let ceiling = output::measured_ceiling(id, &quality).unwrap_or(0.0) as f32;
        let theme_name = self.settings.sensor_theme_ids.get(id).and_then(|t| self.theme_list.iter().find(|x| x.theme.id == *t)).map(|t| t.theme.name.clone());
        let mut features = vec!["Photo", "Video", "Animated GIF", "Sensor themes", "Sensor + Media overlay", "Display Studio projects", "Restore on restart", "Software brightness"];
        if is_5408 { features.push("Per-frame ACK"); }
        let actual = status.as_ref().map(|s| s.session.actual_fps as f32).unwrap_or(0.0);
        Some(DisplayInfo {
            id: id.into(),
            model: spec.model.into(),
            short: if is_5408 { "9.16\"".into() } else { "6.86\"".into() },
            resolution: spec.encoded_size,
            diagonal: if is_5408 { "9.16\"" } else { "6.86\"" },
            transport: if is_5408 { "WinUSB" } else { "HID" },
            connected: self.present.iter().any(|p| p == id),
            streaming,
            media: (!profile.media.is_empty()).then(|| profile.media.clone()),
            media_kind: MediaKind::from_path(&profile.media),
            output,
            fit: profile.fit_mode.clone(),
            fps: ui_fps(&profile.fps),
            fps_choices: output::choices(id, &quality, Some(&profile.fps)).iter().map(|c| ui_fps(&c.label)).collect(),
            quality,
            brightness: profile.brightness.clamp(0, 100) as u8,
            zoom: profile.zoom as f32,
            pan: (profile.pan_x as i32, profile.pan_y as i32),
            playing,
            preview_fps: (actual * 10.0).round() / 10.0,
            measured_fps: ceiling,
            verified_rates: if is_5408 { vec!["1 FPS", "2 FPS", "10 FPS", "15 FPS", "20 FPS", "24 FPS", "30 FPS", "40 FPS"] } else { vec!["1 FPS", "2 FPS", "10 FPS", "15 FPS", "20 FPS", "24 FPS", "30 FPS"] },
            max_measured: if is_5408 { "max ~42.4 FPS measured" } else { "max ~52.8 FPS measured (Extreme FPS)" },
            features,
            sensor_theme: theme_name,
        })
    }

    fn sensor_tiles(&mut self, values: &[SensorValue]) -> Vec<Sensor> {
        let fresh = values.first().map(|v| v.timestamp).unwrap_or(0.0);
        let sample = fresh > self.last_sensor_poll;
        self.last_sensor_poll = fresh.max(self.last_sensor_poll);
        SENSOR_TILES.iter().map(|(key, name, icon, alias, unit)| {
            let mut unit: &'static str = unit;
            let v = if *key == "ram" { ram_tile(values, &mut unit) } else {
                oni_sensors::resolve_semantic_sensor(alias, values).and_then(|s| {
                    let n = s.value.as_f64()? as f32;
                    // VRAM is shown in GB; providers report MB or GB
                    Some(if *key == "vram" && (s.unit().eq_ignore_ascii_case("mb") || n > 256.0) { n / 1024.0 } else { n })
                })
            };
            let h = self.history.entry(key).or_default();
            if sample
                && let Some(n) = v { h.push_back(n); while h.len() > HISTORY { h.pop_front(); } }
            Sensor { key, name, icon, value: v, unit, history: h.iter().copied().collect() }
        }).collect()
    }

    fn theme_items(&self) -> Vec<ThemeItem> {
        self.theme_list.iter().map(|t| {
            let (w, h) = (t.theme.canvas.width, t.theme.canvas.height);
            let size_label = match (w, h) { (1920, 462) => "9.16\"".to_string(), (1280, 480) => "6.86\"".to_string(), _ => format!("{w} × {h}") };
            let thumb = thumb_path(&self.thumbs, &t.theme.id);
            ThemeItem {
                id: t.theme.id.clone(), name: t.theme.name.clone(), size_label, builtin: t.built_in,
                favorite: self.settings.sensor_theme_favorites.contains(&t.theme.id), layers: t.theme.elements.len(), description: t.theme.description.clone(),
                preview: thumb.is_file().then_some(thumb), foreground: None,
            }
        }).collect()
    }

    fn settings_state(&self) -> SettingsState {
        let s = &self.settings;
        SettingsState {
            start_with_windows: s.start_with_windows, start_minimized: s.start_minimized, minimize_to_tray: s.minimize_to_tray, restore_previous_media: s.restore_previous_media,
            auto_reconnect: s.auto_reconnect, stale_frame_dropping: s.stale_frame_dropping, resume_playback: s.resume_playback, hardware_decode: s.hardware_decode,
            theme_name: s.theme_name.clone(), classic_layout: s.classic_layout, effects_enabled: s.effects_enabled, motion: s.celestial_motion.clone(),
            sensor_interval_ms: s.sensor_interval_ms.clamp(0, u32::MAX as i64) as u32, close_button_behavior: s.close_button_behavior.clone(), default_fps: s.default_fps.clone(),
            default_display_mode: s.default_display_mode.clone(), performance_mode: s.performance_mode.clone(), display_sync: s.display_sync, global_brightness: self.global_brightness,
            remember_window_position: s.remember_window_position, link_brightness: s.link_brightness, unified_sync_view: s.unified_sync_view,
            display_layout: s.display_layout.clone(), sidebar_expanded: s.sidebar_expanded,
        }
    }

    fn runtime_stats(&mut self, displays: &[DisplayInfo]) -> RuntimeStats {
        let (cpu, mem, threads) = self.usage.sample();
        let fps: Vec<f32> = displays.iter().map(|d| d.preview_fps).collect();
        let workers = self.engines.values().filter(|e| e.status().scheduler.is_some()).count() as u32;
        let decoders = self.engines.values().filter(|e| e.status().scheduler.is_some() && matches!(e.status().kind, Some(oni_media::MediaKind::Video))).count() as u32;
        RuntimeStats {
            cpu_percent: cpu, memory_mb: mem, threads,
            sessions: self.engines.values().filter(|e| e.session().is_running()).count() as u32,
            workers, decoders, timers: 2 + self.runtime.active_device_ids().len() as u32,
            lcd_fps: (fps.first().copied().unwrap_or(0.0), fps.get(1).copied().unwrap_or(0.0)),
            preview_fps: (fps.first().copied().unwrap_or(0.0), fps.get(1).copied().unwrap_or(0.0)),
        }
    }

    fn diagnostics(&self, displays: &[DisplayInfo], r: &RuntimeStats, health: &[String]) -> String {
        let mut s = format!(
            "Application data: {}\nSettings: {}\nProcess: oni · RAM {:.1} MB · CPU {:.1}% · Threads {}\nSessions {} · Workers {} · Decoders {} · Timers {}\n",
            app_data_dir().display(), self.store.path.display(), r.memory_mb, r.cpu_percent, r.threads, r.sessions, r.workers, r.decoders, r.timers,
        );
        for d in displays {
            let st = self.engines.get(&d.id).map(|e| e.status());
            let state = st.as_ref().map(|s| s.state.label()).unwrap_or(if d.connected { "Idle" } else { "Not connected" });
            let err = st.as_ref().map(|s| if s.session.last_error.is_empty() { s.last_error.clone() } else { s.session.last_error.clone() }).filter(|e| !e.is_empty()).or_else(|| self.errors.get(&d.id).cloned()).unwrap_or_else(|| "none".into());
            let sent = st.as_ref().map(|s| s.session.sent).unwrap_or(0);
            let decoder = st.as_ref().and_then(|s| s.scheduler.as_ref()).map(|m| format!("active · {:.1} FPS decode", m.decode_fps)).unwrap_or_else(|| "inactive".into());
            s.push_str(&format!(
                "\n{}\n  Identity: {} · {}\n  Resolution: {} × {}\n  Session: {} · Output: {} · Frames sent: {}\n  Decoder: {} · Reconnects: {} · Error: {}\n",
                d.model, d.id, d.transport, d.resolution.0, d.resolution.1, state, d.output.label(), sent, decoder, st.as_ref().map(|s| s.reconnects).unwrap_or(0), err,
            ));
        }
        s.push_str("\nSensor providers\n");
        for h in health { s.push_str(&format!("  {h}\n")); }
        let td = self.runtime.diagnostics();
        if !td.is_empty() {
            s.push_str("\nSensor themes\n");
            for (d, x) in td { s.push_str(&format!("  {d}: {} · {} FPS · {} renders · {} skipped · {} errors\n", x.theme_id, x.fps, x.render_count, x.skipped_count, x.error_count)); }
        }
        s
    }
}

impl Drop for Backend {
    fn drop(&mut self) {
        self.sensor_ctl.stop();
    }
}

/// Wakes / parks the sensor thread without polling loops.
#[derive(Default)]
struct SensorCtl {
    state: Mutex<(bool, bool)>, // (wanted, stop)
    cv: std::sync::Condvar,
}

impl SensorCtl {
    fn set_wanted(&self, wanted: bool) {
        let mut g = self.state.lock().unwrap();
        if g.0 != wanted {
            g.0 = wanted;
            self.cv.notify_all();
        }
    }
    fn notify(&self) { self.cv.notify_all(); }
    fn stop(&self) {
        self.state.lock().unwrap().1 = true;
        self.cv.notify_all();
    }
    /// Park until sensors are wanted; false = stop.
    fn wait_wanted(&self) -> bool {
        let mut g = self.state.lock().unwrap();
        while !g.0 && !g.1 {
            g = self.cv.wait(g).unwrap();
        }
        !g.1
    }
    /// Sleep one interval (woken early by stop / interval changes); false = stop.
    fn sleep(&self, d: Duration) -> bool {
        let g = self.state.lock().unwrap();
        if g.1 { return false; }
        let (g, _) = self.cv.wait_timeout(g, d).unwrap();
        !g.1
    }
}

// ---------------------------------------------------------------------------------------------
// helpers

fn thumb_path(dir: &Path, id: &str) -> PathBuf { dir.join(format!("{}.png", id.replace(['/', '\\', ':'], "_"))) }

fn thumb_fresh(dir: &Path, t: &StoredTheme) -> bool {
    let thumb = thumb_path(dir, &t.theme.id);
    let Ok(tm) = std::fs::metadata(&thumb).and_then(|m| m.modified()) else { return false };
    match std::fs::metadata(t.root.join("theme.json")).and_then(|m| m.modified()) { Ok(src) => tm >= src, Err(_) => true }
}

fn rgb(img: &RgbaImage) -> RgbImage {
    let mut out = RgbImage::new(img.width(), img.height());
    for (d, s) in out.pixels_mut().zip(img.pixels()) {
        let a = s[3] as u32;
        for c in 0..3 { d[c] = ((s[c] as u32 * a + 127) / 255) as u8; }
    }
    out
}

fn to_record(v: &SensorValue) -> SensorRecord {
    let d = &v.definition;
    let value = match &v.value { Value::Number(n) => Some(SensorScalar::Float(*n)), Value::Text(t) => Some(SensorScalar::Text(t.clone())), Value::None => None };
    SensorRecord { provider: d.provider.clone(), id: d.id.clone(), name: d.name.clone(), category: d.category.clone(), unit: d.unit.clone(), canonical_key: d.canonical_key.clone(), value, valid: v.valid }
}

/// The sensors crate ranking, used for theme bindings that name a semantic alias.
fn semantic_match(alias: &str, records: &[&SensorRecord]) -> Option<usize> {
    let values: Vec<SensorValue> = records.iter().map(|r| {
        let value = match &r.value { Some(SensorScalar::Text(t)) => Value::Text(t.clone()), Some(x) => x.as_f64().map(Value::Number).unwrap_or(Value::None), None => Value::None };
        SensorValue::now(SensorDefinition::new(&r.id, &r.provider, &r.name, &r.category, &r.unit, &r.canonical_key), value)
    }).collect();
    let best = *oni_sensors::rank_semantic_sensors(alias, &values).first()?;
    values.iter().position(|v| std::ptr::eq(v, best))
}

/// Logical bindings ("cpu.usage", …) and provider ids resolved from provider values.
fn live_values(values: &[SensorValue]) -> oni_themes::ValueMap {
    let records: Vec<SensorRecord> = values.iter().map(to_record).collect();
    let source = RecordSource::new(&records, semantic_match);
    let mut map = oni_themes::ValueMap::new();
    use oni_themes::sensor::SensorSource;
    for (binding, _) in oni_themes::theme::SUPPORTED_SENSOR_BINDINGS {
        let r = source.resolve(binding);
        map.0.insert(binding.to_string(), r.value);
    }
    for r in records.iter().filter(|r| r.is_usable()) {
        map.0.insert(r.qualified_id(), r.value.clone());
    }
    map
}

/// The editors' connection to the engine: live values, provider sensors, "Apply / Send to LCD".
pub struct LiveStudioHost {
    model: LiveModel,
}

impl LiveStudioHost {
    pub fn new(model: LiveModel) -> Self { Self { model } }
}

impl crate::studio::StudioHost for LiveStudioHost {
    fn live_values(&self) -> oni_themes::ValueMap { self.model.snap().values.clone() }
    fn provider_sensors(&self) -> Vec<(String, String)> { self.model.snap().provider_sensors.clone() }
    fn apply_sensor_theme(&mut self, theme: &oni_themes::SensorTheme, asset_root: Option<&Path>, displays: &[String], fps: u32) -> Result<String, String> {
        if displays.is_empty() { return Err("Choose a display".into()); }
        let theme = theme.revalidated().map_err(|e| e.to_string())?;
        let name = theme.name.clone();
        self.model.post(Msg::ShowTheme { theme: Box::new(theme), root: asset_root.map(Path::to_path_buf), displays: displays.to_vec(), fps });
        Ok(format!("{name} is now on {} display(s)", displays.len()))
    }
    fn apply_studio2(&mut self, doc: &serde_json::Value, folder: Option<&Path>, displays: &[String], fps: u32) -> Result<String, String> {
        if displays.is_empty() { return Err("Choose a display".into()); }
        let theme = oni_themes::studio2::Studio2Theme::new(doc).map_err(|e| e.to_string())?;
        self.model.post(Msg::ShowStudio2 { theme: Box::new(theme), root: folder.map(Path::to_path_buf), displays: displays.to_vec(), fps });
        Ok(format!("Sent to {} display(s)", displays.len()))
    }
    fn active_theme(&self, display: &str) -> Option<String> { self.model.snap().active_themes.get(display).cloned() }
}

/// Profile FPS label from the interface choice ("Auto", "1", "10" …).
fn profile_fps(ui: &str) -> String {
    match ui { "Auto" => "Auto".into(), "1" | "2" => format!("{ui} FPS"), other => other.trim_end_matches(" FPS").to_string() }
}

/// Interface FPS label from a profile / choice label.
fn ui_fps(label: &str) -> String {
    let l = label.trim();
    if l.is_empty() || l.starts_with("Auto") || l == "Automatic" { return "Auto".into(); }
    l.trim_end_matches("FPS").trim().to_string()
}

fn mode_label(mode: &str, media: &str) -> &'static str {
    match mode {
        "hardware_monitor" => "Sensor Theme",
        "media_with_sensor_overlay" => "Sensor + Media",
        "stopped" => "Off",
        _ if media.is_empty() => "Off",
        _ => "Media",
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fps_labels_round_trip() {
        assert_eq!(ui_fps("Auto (Recommended)"), "Auto");
        assert_eq!(ui_fps("1 FPS"), "1");
        assert_eq!(ui_fps("30"), "30");
        assert_eq!(profile_fps("1"), "1 FPS");
        assert_eq!(profile_fps("Auto"), "Auto");
        assert_eq!(profile_fps("24"), "24");
        for c in output::choices("0416:5302", "Balanced", None) {
            let ui = ui_fps(&c.label);
            assert!(output::resolve_output_rate(&profile_fps(&ui), "0416:5302", true, "Balanced").is_ok(), "{}", c.label);
        }
    }
}
