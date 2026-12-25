//! Profiles, output rates, FPS choices, launch flags, startup, sync, supervisor and single instance.
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use oni_core::launch::LaunchOptions;
use oni_core::output::*;
use oni_core::profiles::*;
use oni_core::settings::*;
use oni_core::startup::*;
use oni_core::supervisor::*;
use oni_core::sync::*;

#[test]
fn profiles_limit_rename_duplicate() {
    let mut s = AppSettings::default();
    let p = DisplayProfile::default();
    assert_eq!(normalize_profile_name("  Night   mode ").unwrap(), "Night mode");
    assert_eq!(normalize_profile_name("   "), Err(ProfileError::Empty));
    assert_eq!(safe_filename("a<b>:c"), "a_b_c");
    for i in 0..20 {
        save_device_profile(&mut s, &format!("P{i}"), DEVICE_5408, &p, false).unwrap();
    }
    assert_eq!(save_device_profile(&mut s, "P20", DEVICE_5408, &p, false), Err(ProfileError::Limit));
    assert_eq!(save_device_profile(&mut s, "P3", DEVICE_5408, &p, false), Err(ProfileError::Exists("P3".into())));
    assert!(save_device_profile(&mut s, "P3", DEVICE_5408, &p, true).is_ok());
    assert_eq!(s.active_profile, "P3");
    rename_profile(&mut s, "P3", "Renamed", false).unwrap();
    assert_eq!(s.active_profile, "Renamed");
    assert_eq!(duplicate_profile(&mut s, "Renamed", "Copy"), Err(ProfileError::Limit));
    delete_profile(&mut s, "P1").unwrap();
    assert!(duplicate_profile(&mut s, "Renamed", "Copy").is_ok());
}

#[test]
fn output_rates_match_python() {
    let r = resolve_output_rate("Auto (Recommended)", DEVICE_5408, false, "Balanced").unwrap();
    assert_eq!((r.kind, r.fps), (OutputRateKind::Automatic, Some(6.0)));
    assert_eq!(resolve_output_rate("Auto", DEVICE_5302, false, "Balanced").unwrap().fps, Some(11.696248631841662));
    assert_eq!(resolve_output_rate("Auto", DEVICE_5302, true, "Extreme FPS").unwrap().fps, Some(54.0));
    assert_eq!(resolve_output_rate("Auto", DEVICE_5408, true, "Quality").unwrap().fps, Some(45.0));
    assert_eq!(resolve_output_rate("2 FPS", DEVICE_5408, true, "Balanced").unwrap(), OutputRate { label: "2".into(), kind: OutputRateKind::Fixed, fps: Some(2.0) });
    assert_eq!(resolve_output_rate("0.2", DEVICE_5408, false, "Balanced").unwrap().fps, Some(0.1));
    assert_eq!(resolve_output_rate("Custom", DEVICE_5408, true, "Balanced").unwrap().fps, Some(30.0));
    assert_eq!(resolve_output_rate("Event-driven", DEVICE_5408, true, "Balanced").unwrap().fps, None);
    assert_eq!(resolve_output_rate("max", DEVICE_5302, true, "Performance").unwrap().fps, Some(43.0));
    assert!(resolve_output_rate("0", DEVICE_5302, true, "Balanced").is_err());
    let ownership = OutputOwnership::default();
    let a = ownership.transition(OutputMode::Media);
    assert!(ownership.accepts(a, &[OutputMode::Media]));
    let b = ownership.transition(OutputMode::HardwareMonitor);
    assert!(!ownership.accepts(a, &[OutputMode::Media, OutputMode::HardwareMonitor]));
    assert_eq!(b.generation, a.generation + 1);
    assert_eq!(ownership.transition(OutputMode::HardwareMonitor), b);
}

#[test]
fn fps_choices_match_python_text() {
    let c = choices(DEVICE_5302, "Balanced", Some("50"));
    let texts: Vec<_> = c.iter().map(|x| x.text.as_str()).collect();
    assert_eq!(texts, ["Auto · up to ~34 FPS", "1 FPS · lowest power", "2 FPS", "Low power · 10 FPS", "15 FPS", "20 FPS", "24 FPS", "30 FPS", "50 FPS · above measured max (~34)"]);
    assert!(!c.last().unwrap().verified);
    assert_eq!(choices(DEVICE_5408, "Quality", None).len(), 3 + 6);
    assert_eq!(rate_summary(DEVICE_5408, "Balanced", AUTO_LABEL, 41.97, true), "Target Auto · Measured 42.0 FPS · Panel max ~42.4 FPS (measured, Balanced)");
    assert_eq!(rate_summary(DEVICE_5302, "Extreme FPS", "30", 0.0, false), "Target 30 FPS · Measured — · Panel max ~52.8 FPS (measured, Extreme FPS)");
    assert_eq!(resource_mode("Game Mode").unwrap().sensor_interval_ms, 1000);
}

#[test]
fn launch_flags_hide_the_window() {
    assert!(LaunchOptions::parse(["oni.exe", "--start-minimized"]).hidden());
    assert!(LaunchOptions::parse(["oni.exe", "--start-to-tray"]).hidden());
    assert!(!LaunchOptions::parse(["oni.exe"]).hidden());
}

#[test]
fn startup_entry_and_self_heal() {
    let m = StartupManager::with_registry(Box::new(MemoryRegistry::default()));
    let cmd = startup_command(std::path::Path::new(r"C:\ONI LCD\ONI\Oni Thermal LCD Control.exe"), true, false);
    assert_eq!(cmd, r#""C:\ONI LCD\ONI\Oni Thermal LCD Control.exe" --start-minimized"#);
    assert!(!m.enabled());
    assert!(m.ensure(true, &cmd).unwrap());
    assert!(!m.ensure(true, &cmd).unwrap());
    assert_eq!(m.current_command().as_deref(), Some(cmd.as_str()));
    m.set_enabled(false, &cmd).unwrap();
    assert!(!m.enabled());
}

struct Card { epoch: Option<Instant>, actions: Vec<SyncAction> }
impl SyncTarget for Card {
    fn set_timeline_epoch(&mut self, e: Instant) { self.epoch = Some(e) }
    fn apply(&mut self, a: SyncAction, coordinated: bool) { assert!(coordinated); self.actions.push(a) }
}

#[test]
fn sync_shares_one_epoch() {
    let (mut a, mut b) = (Card { epoch: None, actions: vec![] }, Card { epoch: None, actions: vec![] });
    let mut sync = DisplaySyncController::default();
    assert!(!sync.coordinate(SyncAction::Play, &mut [&mut a, &mut b], None, None));
    sync.set_enabled(true);
    let mut prepared = None;
    let mut prep = |e: Instant| prepared = Some(e);
    assert!(sync.coordinate(SyncAction::Play, &mut [&mut a, &mut b], Some(&mut prep), None));
    assert_eq!(a.epoch, b.epoch);
    assert_eq!(prepared, a.epoch);
    assert_eq!((a.actions.clone(), b.actions.clone()), (vec![SyncAction::Play], vec![SyncAction::Play]));
    assert_eq!(linked_brightness(true, true, 140), Some(100));
    assert_eq!(linked_brightness(true, false, 40), None);
}

#[test]
fn supervisor_connects_and_disconnects() {
    let present = Arc::new(Mutex::new(false));
    let connects = Arc::new(AtomicU32::new(0));
    let (p, c, d) = (present.clone(), connects.clone(), connects.clone());
    let mut sup = DeviceSupervisor::new(Box::new(move || Ok(*p.lock().unwrap())), Box::new(move || { c.fetch_add(1, Ordering::SeqCst); Ok(()) }), Box::new(move || { d.fetch_add(100, Ordering::SeqCst); Ok(()) }), Duration::from_millis(20));
    sup.tick();
    assert_eq!(sup.state(), ConnectionState::Disconnected);
    *present.lock().unwrap() = true;
    sup.tick();
    sup.tick();
    assert_eq!((sup.state(), connects.load(Ordering::SeqCst)), (ConnectionState::Connected, 1));
    *present.lock().unwrap() = false;
    sup.start();
    std::thread::sleep(Duration::from_millis(120));
    assert_eq!(sup.state(), ConnectionState::Disconnected);
    sup.stop();
    assert_eq!(connects.load(Ordering::SeqCst), 101);
}

#[cfg(unix)]
#[test]
fn single_instance_activation() {
    use oni_core::single_instance::*;
    let name = format!("oni-test-{}", std::process::id());
    let hits = Arc::new(AtomicU32::new(0));
    let h = hits.clone();
    let Acquire::Primary(guard) = acquire_or_notify(&name, move || { h.fetch_add(1, Ordering::SeqCst); }).unwrap() else { panic!("first must be primary") };
    let Acquire::Secondary { notified } = acquire_or_notify(&name, || {}).unwrap() else { panic!("second must be secondary") };
    assert!(notified);
    std::thread::sleep(Duration::from_millis(100));
    assert_eq!(hits.load(Ordering::SeqCst), 1);
    drop(guard);
    assert!(matches!(acquire_or_notify(&name, || {}).unwrap(), Acquire::Primary(_)));
}

#[test]
fn second_launch_messages_reach_the_running_instance() {
    use oni_core::single_instance::*;
    use std::sync::{Arc, Mutex};
    let name = format!("oni-msg-test-{}", std::process::id());
    let got: Arc<Mutex<Vec<String>>> = Arc::default();
    let g2 = got.clone();
    let guard = match acquire_or_message(&name, "activate", move |m| g2.lock().unwrap().push(m.to_string())).unwrap() { Acquire::Primary(g) => g, _ => panic!("first launch must own the instance") };
    match acquire_or_message(&name, "quit", |_| {}).unwrap() { Acquire::Secondary { notified } => assert!(notified), _ => panic!("second launch must not own it") }
    assert!(send_message(&name, "activate"));
    let end = std::time::Instant::now() + std::time::Duration::from_secs(3);
    while got.lock().unwrap().len() < 2 && std::time::Instant::now() < end { std::thread::sleep(std::time::Duration::from_millis(20)); }
    assert_eq!(*got.lock().unwrap(), vec!["quit".to_string(), "activate".to_string()]);
    drop(guard);
}
