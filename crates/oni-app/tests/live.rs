//! The real model end-to-end against simulated panels: restore, media, sensor themes, output modes,
//! profiles, settings.json round trip, graceful shutdown.

use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use oni_app::live::{FakeHost, LiveModel, LiveOptions, StaticSensors};
use oni_app::model::{Command, OutputMode, UiModel};
use oni_sensors::{SensorDefinition, SensorValue, Value};

fn photo() -> String { Path::new(env!("CARGO_MANIFEST_DIR")).join("../oni-media/tests/fixtures/src.png").canonicalize().unwrap().display().to_string() }

fn sensors() -> StaticSensors {
    let v = |id: &str, name: &str, cat: &str, unit: &str, key: &str, x: f64| SensorValue::now(SensorDefinition::new(id, "Test", name, cat, unit, key), Value::Number(x));
    StaticSensors(vec![
        v("t1", "CPU Temperature", "CPU", "°C", "cpu.temperature", 61.0),
        v("u1", "Total CPU Usage", "CPU", "%", "cpu.usage", 23.0),
        v("g1", "GPU Temperature", "GPU", "°C", "gpu.temperature", 55.0),
        v("g2", "GPU Core Load", "GPU", "%", "gpu.usage", 71.0),
        v("m1", "Physical Memory Load", "Memory", "%", "memory.usage", 41.0),
    ])
}

struct Env { _dir: tempfile::TempDir, settings: PathBuf, host: FakeHost, model: LiveModel }

fn start(settings_json: Option<String>) -> Env {
    let dir = tempfile::tempdir().unwrap();
    let settings = dir.path().join("settings.json");
    if let Some(s) = settings_json { std::fs::write(&settings, s).unwrap(); }
    let host = FakeHost::all();
    let model = LiveModel::start(LiveOptions {
        host: Box::new(host.clone()),
        sensors: Box::new(|| Box::new(sensors())),
        settings_path: settings.clone(),
        user_themes: dir.path().join("themes"),
        builtin_themes: None,
        cache_dir: dir.path().join("cache"),
        autostart: false,
        scan_every: Duration::from_millis(300),
        dialogs: false,
        version: "test".into(),
        start_hidden: false,
    });
    Env { _dir: dir, settings, host, model }
}

fn wait(what: &str, mut f: impl FnMut() -> bool) {
    let end = Instant::now() + Duration::from_secs(8);
    while Instant::now() < end {
        if f() { return; }
        std::thread::sleep(Duration::from_millis(50));
    }
    panic!("timed out waiting for {what}");
}

fn saved(path: &Path) -> serde_json::Value { serde_json::from_str(&std::fs::read_to_string(path).unwrap_or_else(|_| "{}".into())).unwrap_or_default() }

#[test]
fn restores_saved_media_and_shows_new_media() {
    let p = photo();
    let json = serde_json::json!({
        "theme_name": "Crimson", "future_key": {"kept": true}, "active_profile": "Default",
        "output_modes": {"0416:5408": "media", "0416:5302": "stopped"},
        "profiles": {"Default": {"0416:5408": {"media": p, "fit_mode": "Fill", "desired_playback_state": "Playing", "playing": true, "output_mode": "media"}}}
    });
    let mut env = start(Some(json.to_string()));
    wait("restored photo on 5408", || env.host.frames("0416:5408") > 0);
    let d = env.model.displays();
    assert_eq!(d.len(), 2);
    assert!(d.iter().all(|d| d.connected));
    assert_eq!(d[0].id, "0416:5408");
    assert_eq!(d[0].media.as_deref(), Some(p.as_str()));
    assert_eq!(d[0].fit, "Fill");
    assert_eq!(d[0].output, OutputMode::Media);
    assert_eq!(env.model.settings().theme_name, "Crimson");

    env.model.send(Command::ShowMedia { display: "0416:5302".into(), path: p.clone() });
    wait("photo on 5302", || env.host.frames("0416:5302") > 0);
    wait("settings saved", || saved(&env.settings)["profiles"]["Default"]["0416:5302"]["media"] == serde_json::json!(p));
    let s = saved(&env.settings);
    assert_eq!(s["output_modes"]["0416:5302"], "media");
    assert_eq!(s["future_key"]["kept"], true, "unknown keys survive");
    assert!(env.model.media_library().contains(&p));

    env.model.send(Command::SetBrightness("0416:5302".into(), 40));
    env.model.send(Command::Zoom("0416:5302".into(), 2.0));
    env.model.send(Command::RotateMedia("0416:5302".into()));
    wait("framing applied", || env.model.displays()[1].brightness == 40 && (env.model.displays()[1].zoom - 2.0).abs() < 1e-3);
    wait("framing saved", || saved(&env.settings)["profiles"]["Default"]["0416:5302"]["rotation"] == 90);

    env.model.send(Command::SetOutput("0416:5302".into(), OutputMode::Off));
    wait("output off", || env.model.displays()[1].output == OutputMode::Off);
    env.model.shutdown();
    assert!(env.model.stopped());
}

#[test]
fn sensor_theme_output_and_overlay() {
    let mut env = start(None);
    let themes = env.model.themes();
    assert!(!themes.is_empty(), "built-in themes listed");
    let theme = themes.iter().find(|t| t.size_label == "9.16\"").expect("a 9.16 theme").clone();
    env.model.send(Command::ApplyTheme { display: "0416:5408".into(), theme: theme.id.clone(), over_media: false });
    wait("sensor theme frames", || env.host.frames("0416:5408") > 0);
    wait("mode published", || env.model.displays()[0].output == OutputMode::SensorTheme);
    assert_eq!(env.model.displays()[0].sensor_theme.as_deref(), Some(theme.name.as_str()));
    wait("mode saved", || saved(&env.settings)["output_modes"]["0416:5408"] == "hardware_monitor");
    assert_eq!(saved(&env.settings)["sensor_theme_ids"]["0416:5408"], serde_json::json!(theme.id));

    // the tiles see the provider values
    wait("sensor tiles", || env.model.sensors().iter().any(|s| s.key == "cpu_temp" && s.value == Some(61.0)));

    // Sensor + Media: media plays with the theme as overlay
    env.model.send(Command::ShowMedia { display: "0416:5408".into(), path: photo() });
    env.model.send(Command::SetOutput("0416:5408".into(), OutputMode::SensorOverMedia));
    wait("overlay mode", || env.model.displays()[0].output == OutputMode::SensorOverMedia);
    let before = env.host.frames("0416:5408");
    wait("overlay frames", || env.host.frames("0416:5408") > before);
    env.model.shutdown();
}

#[test]
fn profiles_and_settings() {
    let mut env = start(None);
    env.model.send(Command::ShowMedia { display: "0416:5408".into(), path: photo() });
    env.model.send(Command::SaveProfile("Gaming".into()));
    wait("profile listed", || env.model.profiles().iter().any(|p| p.name == "Gaming"));
    env.model.send(Command::Clear("0416:5408".into()));
    wait("cleared", || env.model.displays()[0].media.is_none());
    // saving makes the new profile active (Python semantics), so the clear went into "Gaming";
    // "Default" still holds the media
    assert!(env.model.profiles().iter().any(|p| p.name == "Gaming" && p.active));
    env.model.send(Command::ApplyProfile("Default".into()));
    wait("profile restored media", || env.model.displays()[0].media.is_some());
    assert!(env.model.profiles().iter().any(|p| p.name == "Default" && p.active));

    let mut s = env.model.settings();
    s.theme_name = "Emerald".into();
    s.sensor_interval_ms = 1000;
    s.classic_layout = true;
    env.model.send(Command::SaveSettings(s));
    wait("settings file", || saved(&env.settings)["theme_name"] == "Emerald" && saved(&env.settings)["classic_layout"] == true);
    assert_eq!(saved(&env.settings)["sensor_interval_ms"], 1000);
    env.model.send(Command::DeleteProfile("Gaming".into()));
    wait("profile deleted", || !env.model.profiles().iter().any(|p| p.name == "Gaming"));
    env.model.shutdown();
}

#[test]
fn unplugged_display_is_listed_and_reconnects_when_back() {
    let mut env = start(None);
    env.host.present.lock().unwrap().retain(|s| s.id.to_string() == "0416:5408");
    env.model.send(Command::ScanDisplays);
    wait("5302 gone", || env.model.displays().iter().any(|d| d.id == "0416:5302" && !d.connected));
    env.host.present.lock().unwrap().push(oni_protocol::DeviceSpec::get(oni_protocol::PID_5302).unwrap());
    wait("5302 back by the periodic scan", || env.model.displays().iter().all(|d| d.connected));
    env.model.shutdown();
}

#[test]
fn studio_apply_reaches_the_panels() {
    use oni_app::studio::StudioHost;
    let mut env = start(None);
    let mut host = oni_app::live::LiveStudioHost::new(env.model.clone());
    let theme = oni_themes::store::builtin_sensor_themes().iter().find(|t| t.canvas.width == 1280).expect("6.86 preset").clone();
    let msg = host.apply_sensor_theme(&theme, None, &["0416:5302".to_string()], 10).unwrap();
    assert!(msg.contains("1 display"));
    wait("studio theme frames", || env.host.frames("0416:5302") > 0);
    wait("active theme", || host.active_theme("0416:5302").as_deref() == Some(theme.id.as_str()));
    wait("live values", || host.live_values().0.get("cpu.temperature").is_some_and(|v| v.is_some()));
    assert!(host.provider_sensors().iter().any(|(id, _)| id == "Test:t1"));
    env.model.shutdown();
}

#[test]
fn window_geometry_round_trips_and_honours_remember_setting() {
    use oni_app::model::{Command, UiModel};
    let mut env = start(Some(r#"{"remember_window_position": true, "window_geometry": [-2400, 60, 1672, 941], "window_maximized": false}"#.into()));
    assert_eq!(env.model.window_geometry(), Some(vec![-2400, 60, 1672, 941]));
    env.model.send(Command::SaveWindowGeometry(vec![-2300, 80, 1700, 960], true));
    env.model.shutdown();
    let v = saved(&env.settings);
    assert_eq!(v["window_geometry"], serde_json::json!([-2300, 80, 1700, 960]));
    assert_eq!(v["window_maximized"], serde_json::json!(true));

    // remember_window_position off: nothing restored, nothing saved
    let mut env = start(Some(r#"{"remember_window_position": false, "window_geometry": [10, 20, 1300, 800]}"#.into()));
    assert_eq!(env.model.window_geometry(), None);
    env.model.send(Command::SaveWindowGeometry(vec![1, 2, 1300, 800], false));
    env.model.shutdown();
    assert_eq!(saved(&env.settings)["window_geometry"], serde_json::json!([10, 20, 1300, 800]));
}

/// Tray start (`--start-minimized`): no sensor polling, no periodic snapshots, edit caches dropped;
/// opening the window turns sensors and snapshots back on; output keeps going throughout.
#[test]
fn hidden_start_does_no_interface_work() {
    let p = photo();
    let dir = tempfile::tempdir().unwrap();
    let settings = dir.path().join("settings.json");
    let json = serde_json::json!({"active_profile": "Default", "output_modes": {"0416:5408": "media"},
        "profiles": {"Default": {"0416:5408": {"media": p, "fit_mode": "Fill", "fps": "1 FPS", "desired_playback_state": "Playing", "playing": true, "output_mode": "media"}}}});
    std::fs::write(&settings, json.to_string()).unwrap();
    let host = FakeHost::all();
    let mut model = LiveModel::start(LiveOptions {
        host: Box::new(host.clone()), sensors: Box::new(|| Box::new(sensors())), settings_path: settings, user_themes: dir.path().join("themes"),
        builtin_themes: None, cache_dir: dir.path().join("cache"), autostart: false, scan_every: Duration::from_millis(300), dialogs: false,
        version: "test".into(), start_hidden: true,
    });
    wait("photo while hidden", || host.frames("0416:5408") > 0);
    std::thread::sleep(Duration::from_millis(2500));
    let s = model.idle_stats();
    assert_eq!(s.sensor_polls, 0, "no sensor reads without a window or sensor theme");
    assert!(!s.sensor_thread, "sensor thread not even started");
    assert!(s.working_set_trims >= 1, "trimmed after hiding");
    let before = model.idle_stats().publishes;
    std::thread::sleep(Duration::from_millis(1500));
    assert_eq!(model.idle_stats().publishes, before, "no periodic snapshots while hidden");
    assert!(!dir.path().join("cache/theme-thumbs").exists(), "no thumbnails at a tray start");

    model.set_ui_active(true);
    wait("sensors poll with a window", || model.idle_stats().sensor_polls > 0);
    wait("snapshots with a window", || model.idle_stats().publishes > before + 1);
    let frames = host.frames("0416:5408");
    model.set_ui_active(false);
    wait("output continues hidden", || host.frames("0416:5408") > frames);
    model.shutdown();
}

#[test]
fn profile_management_cards_and_new_settings() {
    let mut env = start(None);
    env.model.send(Command::ShowMedia { display: "0416:5408".into(), path: photo() });
    env.model.send(Command::CreateProfile("Night".into()));
    wait("created", || env.model.profiles().iter().any(|p| p.name == "Night" && p.active));
    // the card carries readable per-display settings, not just the VID:PID
    let night = env.model.profiles().into_iter().find(|p| p.name == "Night").unwrap();
    let d = night.displays.iter().find(|d| d.device == "0416:5408").expect("9.16 entry");
    assert_eq!(d.device_name, "Trofeo Vision 9.16 LCD");
    assert_eq!(d.output, "Media");
    assert_eq!(d.source, "src.png");
    assert!(!d.fit.is_empty() && !d.fps.is_empty() && !d.quality.is_empty());
    // an existing name is refused by "save as new"
    let before = env.model.profiles().len();
    env.model.send(Command::CreateProfile("Night".into()));
    env.model.send(Command::DuplicateProfile("Night".into(), "Night Copy".into()));
    wait("duplicated", || env.model.profiles().iter().any(|p| p.name == "Night Copy"));
    assert_eq!(env.model.profiles().len(), before + 1);
    env.model.send(Command::RenameProfile("Night Copy".into(), "Late".into()));
    wait("renamed", || env.model.profiles().iter().any(|p| p.name == "Late") && !env.model.profiles().iter().any(|p| p.name == "Night Copy"));
    // deleting the active profile hands "active" to another one
    env.model.send(Command::DeleteProfile("Night".into()));
    wait("deleted", || !env.model.profiles().iter().any(|p| p.name == "Night"));
    assert_eq!(env.model.profiles().iter().filter(|p| p.active).count(), 1);
    env.model.send(Command::DeleteProfile("Default".into()));
    std::thread::sleep(Duration::from_millis(300));
    assert!(env.model.profiles().iter().any(|p| p.name == "Default"), "Default stays");

    // the options Python exposes persist
    let mut s = env.model.settings();
    s.remember_window_position = false;
    s.display_sync = true;
    s.link_brightness = true;
    s.unified_sync_view = true;
    s.display_layout = "side_by_side".into();
    s.sidebar_expanded = false;
    env.model.send(Command::SaveSettings(s));
    wait("settings file", || saved(&env.settings)["display_layout"] == "side_by_side");
    let j = saved(&env.settings);
    assert_eq!(j["remember_window_position"], false);
    assert_eq!(j["link_brightness"], true);
    assert_eq!(j["unified_sync_view"], true);
    assert_eq!(j["sidebar_expanded"], false);
    assert_eq!(j["display_sync"], true);
    let back = env.model.settings();
    assert!(back.link_brightness && back.unified_sync_view && !back.sidebar_expanded && !back.remember_window_position);

    // sync + link brightness: one slider moves both panels
    wait("both connected", || env.model.displays().iter().filter(|d| d.connected).count() == 2);
    env.model.send(Command::SetBrightness("0416:5408".into(), 40));
    wait("linked brightness", || env.model.displays().iter().all(|d| d.brightness == 40));
    env.model.shutdown();
}
