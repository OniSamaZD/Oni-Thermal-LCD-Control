//! What the interface shows and the commands it sends. The engine (oni-core) implements
//! [`UiModel`]; [`MockModel`] is used for previews, screenshots and until the engine is wired.

use std::path::PathBuf;

#[derive(Clone, Debug, PartialEq)]
pub enum MediaKind { Photo, Video, Gif }

impl MediaKind {
    pub fn label(&self) -> &'static str { match self { Self::Photo => "Photo", Self::Video => "Video", Self::Gif => "GIF" } }
    pub fn from_path(p: &str) -> Self {
        let l = p.to_lowercase();
        if [".mp4", ".mkv", ".mov", ".webm", ".avi"].iter().any(|e| l.ends_with(e)) { Self::Video } else if l.ends_with(".gif") { Self::Gif } else { Self::Photo }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub enum OutputMode { Media, SensorTheme, SensorOverMedia, Off }

impl OutputMode {
    pub const ALL: [OutputMode; 4] = [OutputMode::Media, OutputMode::SensorTheme, OutputMode::SensorOverMedia, OutputMode::Off];
    pub fn label(&self) -> &'static str { match self { Self::Media => "Media", Self::SensorTheme => "Sensor Theme", Self::SensorOverMedia => "Sensor + Media", Self::Off => "Off" } }
}

#[derive(Clone, Debug)]
pub struct DisplayInfo {
    pub id: String,
    pub model: String,
    pub short: String,
    pub resolution: (u32, u32),
    pub diagonal: &'static str,
    pub transport: &'static str,
    pub connected: bool,
    pub streaming: bool,
    pub media: Option<String>,
    pub media_kind: MediaKind,
    pub output: OutputMode,
    pub fit: String,
    pub fps: String,
    pub fps_choices: Vec<String>,
    pub quality: String,
    pub brightness: u8,
    pub zoom: f32,
    pub pan: (i32, i32),
    pub playing: bool,
    pub preview_fps: f32,
    pub measured_fps: f32,
    pub verified_rates: Vec<&'static str>,
    pub max_measured: &'static str,
    pub features: Vec<&'static str>,
    pub sensor_theme: Option<String>,
}

#[derive(Clone, Debug)]
pub struct Sensor { pub key: &'static str, pub name: &'static str, pub icon: &'static str, pub value: Option<f32>, pub unit: &'static str, pub history: Vec<f32> }

#[derive(Clone, Debug)]
pub struct ThemeItem { pub id: String, pub name: String, pub size_label: String, pub builtin: bool, pub favorite: bool, pub layers: usize, pub description: String, pub preview: Option<PathBuf>, pub foreground: Option<PathBuf> }

/// One display's settings inside a saved profile (what the Profiles card shows).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct ProfileDisplay {
    pub device: String,
    /// Readable panel name ("Trofeo Vision 9.16 LCD"), not the VID:PID.
    pub device_name: String,
    /// "Media" / "Sensor Theme" / "Sensor + Media" / "Off"
    pub output: String,
    /// Media file name or sensor theme name ("" when nothing is set).
    pub source: String,
    pub fps: String,
    pub fit: String,
    pub brightness: u8,
    pub quality: String,
}

#[derive(Clone, Debug)]
pub struct Profile { pub name: String, pub active: bool, pub displays: Vec<ProfileDisplay> }

/// An imported `.oniprofile` waiting for the user (compatibility not exact, or it would replace a profile).
#[derive(Clone, Debug, PartialEq)]
pub struct PendingImport {
    pub name: String,
    pub source_device: String,
    pub target_device: String,
    pub compatibility: String,
    pub replaces: bool,
    pub warnings: Vec<String>,
}

#[derive(Clone, Debug)]
pub struct SettingsState {
    pub start_with_windows: bool,
    pub start_minimized: bool,
    pub minimize_to_tray: bool,
    pub restore_previous_media: bool,
    pub auto_reconnect: bool,
    pub stale_frame_dropping: bool,
    pub resume_playback: bool,
    pub hardware_decode: bool,
    pub theme_name: String,
    pub classic_layout: bool,
    pub effects_enabled: bool,
    pub motion: String,
    pub sensor_interval_ms: u32,
    pub close_button_behavior: String,
    pub default_fps: String,
    pub default_display_mode: String,
    pub performance_mode: String,
    pub display_sync: bool,
    pub global_brightness: u8,
    pub remember_window_position: bool,
    /// With display sync on, a brightness change on one panel moves the other too.
    pub link_brightness: bool,
    /// With display sync on, one shared control panel instead of one per display.
    pub unified_sync_view: bool,
    /// "stacked" or "side_by_side" (Displays page).
    pub display_layout: String,
    /// Classic layout: full navigation sidebar (false = icon rail).
    pub sidebar_expanded: bool,
}

impl Default for SettingsState {
    fn default() -> Self {
        Self {
            start_with_windows: true, start_minimized: true, minimize_to_tray: false, restore_previous_media: true, auto_reconnect: true,
            stale_frame_dropping: true, resume_playback: true, hardware_decode: false, theme_name: "ONI Blue".into(), classic_layout: false,
            effects_enabled: true, motion: String::new(), sensor_interval_ms: 500, close_button_behavior: "minimize_to_tray".into(),
            default_fps: "Auto".into(), default_display_mode: "Fit".into(), performance_mode: "Normal".into(), display_sync: false, global_brightness: 100,
            remember_window_position: true, link_brightness: false, unified_sync_view: false, display_layout: "stacked".into(), sidebar_expanded: true,
        }
    }
}

#[derive(Clone, Debug, Default)]
pub struct RuntimeStats { pub cpu_percent: f32, pub memory_mb: f32, pub threads: u32, pub sessions: u32, pub workers: u32, pub decoders: u32, pub timers: u32, pub lcd_fps: (f32, f32), pub preview_fps: (f32, f32) }

/// Commands from the interface to the engine.
#[derive(Clone, Debug)]
pub enum Command {
    SelectDisplay(String),
    ChooseMedia(String),
    ShowMedia { display: String, path: String },
    Play(String), Pause(String), Stop(String), Clear(String),
    SetOutput(String, OutputMode),
    SetFit(String, String),
    SetFps(String, String),
    SetQuality(String, String),
    SetBrightness(String, u8),
    SetGlobalBrightness(u8),
    Zoom(String, f32),
    Pan(String, i32, i32),
    CenterMedia(String), RotateMedia(String), ResetFraming(String),
    SyncDisplays(bool),
    ScanDisplays,
    AddMedia, RemoveMedia(String),
    ApplyTheme { display: String, theme: String, over_media: bool },
    EditTheme(String), NewTheme, ImportTheme, ExportTheme(String), DuplicateTheme(String), DeleteTheme(String), FavoriteTheme(String),
    ApplyProfile(String),
    /// Save the current state as a new profile with the next free "Profile N" name.
    ManageProfiles,
    SaveSettings(SettingsState),
    SetResourceMode(String),
    OpenHwinfo, OpenDesigner, OpenLogs, CopyReport, RefreshDiagnostics,
    /// Save the current state of every display as a named profile (overwrites a profile of that name).
    SaveProfile(String),
    RenameProfile(String, String),
    DeleteProfile(String),
    /// Save the current state under a new name (refuses an existing name).
    CreateProfile(String),
    /// Copy a profile (source, new name).
    DuplicateProfile(String, String),
    /// Portable `.oniprofile` for one display of a profile (save dialog).
    ExportProfile { name: String, device: String },
    /// Import a `.oniprofile` onto a display (open dialog).
    ImportProfile { device: String },
    /// Accept / reject the pending import (compatibility or replace prompt).
    ResolveImport(bool),
    /// Legacy `.onitheme` bundle (every profile) import / export.
    ImportLegacyProfiles, ExportLegacyProfiles,
    /// Stop output on every display (tray "Pause all").
    PauseAll,
    /// The main window moved / resized / closed: its normal rect (Qt-compatible `[x, y, w, h]`)
    /// and maximized state, saved when `remember_window_position` is on.
    SaveWindowGeometry(Vec<i64>, bool),
    Quit,
}

/// Things the model asks the interface to do (status line, open a page).
#[derive(Clone, Debug, PartialEq)]
pub enum UiEvent {
    Status(String),
    Navigate(&'static str),
}

pub trait UiModel {
    fn version(&self) -> &str;
    fn displays(&self) -> Vec<DisplayInfo>;
    fn sensors(&self) -> Vec<Sensor>;
    fn media_library(&self) -> Vec<String>;
    fn themes(&self) -> Vec<ThemeItem>;
    fn profiles(&self) -> Vec<Profile>;
    fn settings(&self) -> SettingsState;
    fn runtime(&self) -> RuntimeStats;
    fn diagnostics(&self) -> String;
    fn send(&mut self, command: Command);
    /// Changes whenever anything shown may have changed (the window repaints when it moves).
    fn generation(&self) -> u64 { 0 }
    /// Saved main-window geometry `[x, y, w, h]` when `remember_window_position` is on.
    fn window_geometry(&self) -> Option<Vec<i64>> { None }
    /// Pending interface events (drained).
    fn take_events(&mut self) -> Vec<UiEvent> { Vec::new() }
    /// Graceful stop before the process exits: settings saved, LCD sessions closed.
    fn shutdown(&mut self) {}
    /// The theme "Edit in Display Studio" opened last, if any.
    fn editing_theme(&self) -> Option<String> { None }
    /// An imported profile waiting for confirmation.
    fn pending_import(&self) -> Option<PendingImport> { None }
}

/// Demo data shaped like a real two-panel setup.
pub struct MockModel {
    pub settings: SettingsState,
    pub displays: Vec<DisplayInfo>,
    pub media: Vec<String>,
    pub themes_dir: Option<PathBuf>,
    pub log: Vec<Command>,
    pub profiles: Vec<Profile>,
    pub pending: Option<PendingImport>,
}

impl MockModel {
    pub fn demo(media_dir: Option<PathBuf>, themes_dir: Option<PathBuf>) -> Self {
        let media: Vec<String> = media_dir.map(|d| vec![d.join("aurora.png").to_string_lossy().into(), d.join("nebula.png").to_string_lossy().into()]).unwrap_or_default();
        let rates = |m: &[&'static str]| m.to_vec();
        let features = vec!["Photo", "Video", "Animated GIF", "Sensor themes", "Sensor + Media overlay", "Display Studio projects", "Restore on restart", "Software brightness", "Per-frame ACK"];
        let displays = vec![
            DisplayInfo { id: "0416:5408".into(), model: "Trofeo Vision 9.16 LCD".into(), short: "9.16\"".into(), resolution: (1920, 462), diagonal: "9.16\"", transport: "WinUSB", connected: true, streaming: true,
                media: media.first().cloned(), media_kind: MediaKind::Photo, output: OutputMode::Media, fit: "Fit".into(), fps: "Auto".into(),
                fps_choices: ["Auto", "1", "2", "5", "10", "15", "20", "24", "30", "40"].map(String::from).to_vec(), quality: "Balanced".into(), brightness: 100, zoom: 1.0, pan: (0, 0), playing: true, preview_fps: 0.5, measured_fps: 42.4,
                verified_rates: rates(&["1 FPS", "2 FPS", "10 FPS", "15 FPS", "20 FPS", "24 FPS", "30 FPS", "40 FPS"]), max_measured: "max ~42.4 FPS measured", features: features.clone(), sensor_theme: Some("ONI APEX · 9.16\"".into()) },
            DisplayInfo { id: "0416:5302".into(), model: "Trofeo Vision LCD 6.86".into(), short: "6.86\"".into(), resolution: (1280, 480), diagonal: "6.86\"", transport: "HID", connected: true, streaming: true,
                media: media.get(1).cloned(), media_kind: MediaKind::Photo, output: OutputMode::Media, fit: "Fill".into(), fps: "Auto".into(),
                fps_choices: ["Auto", "1", "2", "5", "10", "15", "20", "30"].map(String::from).to_vec(), quality: "Balanced".into(), brightness: 100, zoom: 1.0, pan: (0, 0), playing: true, preview_fps: 0.5, measured_fps: 34.0,
                verified_rates: rates(&["1 FPS", "2 FPS", "10 FPS", "15 FPS", "20 FPS"]), max_measured: "max ~34.0 FPS measured", features: features.iter().copied().filter(|f| *f != "Per-frame ACK").collect(), sensor_theme: Some("ONI APEX · 6.86\"".into()) },
        ];
        let pd = |device: &str, device_name: &str, output: &str, source: &str, fps: &str, fit: &str, brightness: u8, quality: &str| ProfileDisplay {
            device: device.into(), device_name: device_name.into(), output: output.into(), source: source.into(), fps: fps.into(), fit: fit.into(), brightness, quality: quality.into(),
        };
        let profiles = vec![
            Profile { name: "Default".into(), active: true, displays: vec![
                pd("0416:5408", "Trofeo Vision 9.16 LCD", "Media", "aurora.png", "Auto", "Fit", 100, "Balanced"),
                pd("0416:5302", "Trofeo Vision LCD 6.86", "Media", "nebula.png", "Auto", "Fill", 100, "Balanced")] },
            Profile { name: "Gaming".into(), active: false, displays: vec![
                pd("0416:5408", "Trofeo Vision 9.16 LCD", "Sensor Theme", "ONI APEX", "15", "Fit", 100, "High"),
                pd("0416:5302", "Trofeo Vision LCD 6.86", "Sensor + Media", "ONI NEXUS over nebula.png", "10", "Fill", 80, "Balanced")] },
            Profile { name: "Night".into(), active: false, displays: vec![
                pd("0416:5408", "Trofeo Vision 9.16 LCD", "Media", "city-loop.mp4", "Auto", "Fill", 35, "Low"),
                pd("0416:5302", "Trofeo Vision LCD 6.86", "Off", "", "Auto", "Fit", 20, "Balanced")] },
        ];
        Self { settings: SettingsState::default(), displays, media, themes_dir, log: Vec::new(), profiles, pending: None }
    }
}

const THEME_ORDER: [&str; 11] = ["oni-apex", "oni-inferno", "oni-matrix-core", "oni-nebula", "oni-nexus", "oni-overdrive", "oni-phantom-x", "oni-quantum", "oni-reactor", "oni-titan", "premium-aether-holographic"];

impl UiModel for MockModel {
    fn version(&self) -> &str { "v2.0.0" }
    fn displays(&self) -> Vec<DisplayInfo> { self.displays.clone() }
    fn sensors(&self) -> Vec<Sensor> {
        let hist = |base: f32, amp: f32| (0..40).map(|i| base + amp * ((i as f32) * 0.45).sin() + amp * 0.4 * ((i as f32) * 1.3).cos()).collect::<Vec<_>>();
        vec![
            Sensor { key: "cpu_temp", name: "CPU Temp", icon: "thermo", value: Some(64.2), unit: "°C", history: hist(62.0, 3.0) },
            Sensor { key: "gpu_temp", name: "GPU Temp", icon: "thermo", value: Some(58.0), unit: "°C", history: hist(57.0, 2.0) },
            Sensor { key: "cpu_load", name: "CPU Load", icon: "cpu", value: Some(21.0), unit: "%", history: hist(20.0, 8.0) },
            Sensor { key: "gpu_load", name: "GPU Load", icon: "gauge", value: Some(76.0), unit: "%", history: hist(70.0, 12.0) },
            Sensor { key: "ram", name: "RAM", icon: "memory", value: Some(37.0), unit: "%", history: hist(36.0, 1.5) },
            Sensor { key: "fps", name: "FPS", icon: "fps", value: Some(142.0), unit: "", history: hist(140.0, 14.0) },
            Sensor { key: "cpu_clock", name: "CPU Clock", icon: "cpu", value: Some(5125.0), unit: " MHz", history: hist(5100.0, 60.0) },
            Sensor { key: "gpu_clock", name: "GPU Clock", icon: "gauge", value: Some(2670.0), unit: " MHz", history: hist(2650.0, 40.0) },
            Sensor { key: "vram", name: "VRAM", icon: "memory", value: Some(6.4), unit: " GB", history: hist(6.3, 0.2) },
        ]
    }
    fn media_library(&self) -> Vec<String> { self.media.clone() }
    fn themes(&self) -> Vec<ThemeItem> {
        let Some(dir) = &self.themes_dir else { return Vec::new() };
        let mut out = Vec::new();
        for size in ["916", "686"] {
            for base in THEME_ORDER {
                let folder = dir.join(format!("{base}-{size}"));
                if !folder.is_dir() { continue; }
                let pretty: String = base.trim_start_matches("premium-").split('-').map(|w| w.to_uppercase()).collect::<Vec<_>>().join(" ");
                let name = pretty;
                let label = if size == "916" { "9.16\"" } else { "6.86\"" };
                out.push(ThemeItem {
                    id: format!("{base}-{size}"), name: format!("{name} · {label}"), size_label: label.into(), builtin: true, favorite: base == "oni-apex", layers: 21,
                    description: format!("Original {name} telemetry, composed at native resolution."),
                    preview: Some(folder.join("assets/background.webp")), foreground: Some(folder.join("assets/foreground.png")),
                });
            }
        }
        out
    }
    fn profiles(&self) -> Vec<Profile> { self.profiles.clone() }
    fn pending_import(&self) -> Option<PendingImport> { self.pending.clone() }
    fn settings(&self) -> SettingsState { self.settings.clone() }
    fn runtime(&self) -> RuntimeStats { RuntimeStats { cpu_percent: 0.4, memory_mb: 38.6, threads: 9, sessions: 2, workers: 2, decoders: 0, timers: 3, lcd_fps: (0.5, 0.5), preview_fps: (3.0, 3.0) } }
    fn diagnostics(&self) -> String {
        let mut s = String::from("Application data: %LOCALAPPDATA%\\OniThermalLcd\nProcess: oni.exe · RAM 38.6 MB · Threads 9\nSessions 2 · Workers 2 · Decoders 0 · Timers 3\n");
        for d in &self.displays {
            s.push_str(&format!("\n{}\n  Identity: {} · {}\n  Resolution: {} × {}\n  Session: {} · Sender: enabled\n  Decoder: inactive · Error: none\n", d.model, d.id, d.transport, d.resolution.0, d.resolution.1, if d.streaming { "Displaying" } else { "Idle" }));
        }
        s
    }
    fn send(&mut self, command: Command) {
        match &command {
            Command::SaveSettings(s) => self.settings = s.clone(),
            Command::SetGlobalBrightness(b) => self.settings.global_brightness = *b,
            Command::SyncDisplays(on) => self.settings.display_sync = *on,
            Command::SetFit(id, fit) => if let Some(d) = self.displays.iter_mut().find(|d| &d.id == id) { d.fit = fit.clone() },
            Command::SetOutput(id, o) => if let Some(d) = self.displays.iter_mut().find(|d| &d.id == id) { d.output = o.clone() },
            Command::SetBrightness(id, b) => {
                let linked = self.settings.display_sync && self.settings.link_brightness;
                for d in self.displays.iter_mut().filter(|d| linked || &d.id == id) { d.brightness = *b }
            }
            Command::ApplyProfile(n) => for p in &mut self.profiles { p.active = &p.name == n },
            Command::CreateProfile(n) if !self.profiles.iter().any(|p| &p.name == n) && !n.trim().is_empty() => {
                let displays = self.profiles.iter().find(|p| p.active).map(|p| p.displays.clone()).unwrap_or_default();
                for p in &mut self.profiles { p.active = false }
                self.profiles.push(Profile { name: n.trim().into(), active: true, displays });
            }
            Command::DuplicateProfile(src, n) if !self.profiles.iter().any(|p| &p.name == n) => {
                if let Some(mut p) = self.profiles.iter().find(|p| &p.name == src).cloned() { p.name = n.clone(); p.active = false; self.profiles.push(p) }
            }
            Command::RenameProfile(old, new) if !new.trim().is_empty() => if let Some(p) = self.profiles.iter_mut().find(|p| &p.name == old) { p.name = new.trim().into() },
            Command::DeleteProfile(n) if n != "Default" && self.profiles.len() > 1 => {
                let was_active = self.profiles.iter().any(|p| &p.name == n && p.active);
                self.profiles.retain(|p| &p.name != n);
                if was_active && let Some(p) = self.profiles.first_mut() { p.active = true }
            }
            Command::ResolveImport(_) => self.pending = None,
            Command::SetFps(id, f) => if let Some(d) = self.displays.iter_mut().find(|d| &d.id == id) { d.fps = f.clone() },
            Command::SetQuality(id, q) => if let Some(d) = self.displays.iter_mut().find(|d| &d.id == id) { d.quality = q.clone() },
            Command::Zoom(id, z) => if let Some(d) = self.displays.iter_mut().find(|d| &d.id == id) { d.zoom = (d.zoom * z).clamp(0.1, 8.0) },
            Command::Pan(id, x, y) => if let Some(d) = self.displays.iter_mut().find(|d| &d.id == id) { d.pan.0 += x; d.pan.1 += y },
            Command::ResetFraming(id) | Command::CenterMedia(id) => if let Some(d) = self.displays.iter_mut().find(|d| &d.id == id) { d.pan = (0, 0); if matches!(command, Command::ResetFraming(_)) { d.zoom = 1.0 } },
            Command::Play(id) => if let Some(d) = self.displays.iter_mut().find(|d| &d.id == id) { d.playing = true },
            Command::Pause(id) | Command::Stop(id) => if let Some(d) = self.displays.iter_mut().find(|d| &d.id == id) { d.playing = false },
            _ => {}
        }
        self.log.push(command);
    }
}
