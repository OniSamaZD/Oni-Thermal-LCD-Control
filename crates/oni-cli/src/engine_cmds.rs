//! Engine-level commands: play, soak, settings-check, sensors.

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};

use oni_core::engine::DisplayEngine;
use oni_core::session::FrameSink;
use oni_core::settings::{AppSettings, DisplayProfile, SettingsStore};
use oni_protocol::{DeviceSpec, EncodedFrame, PID_5302, PID_5408, validate};
use serde_json::json;

/// A fake panel for `--dry`: validates every frame like the real session and counts it.
struct DrySink(Arc<AtomicU64>);
impl FrameSink for DrySink {
    fn send(&mut self, f: &EncodedFrame) -> Result<usize, String> {
        let v = validate(f);
        if !(v.valid && v.padding_zero) {
            return Err("invalid frame".into());
        }
        // roughly the real transport time so pacing behaves like hardware
        std::thread::sleep(Duration::from_millis(if f.device == PID_5408 { 6 } else { 28 }));
        self.0.fetch_add(1, Ordering::Relaxed);
        Ok(f.total_bytes())
    }
}

fn engine(spec: &'static DeviceSpec, dry: bool) -> DisplayEngine {
    if dry {
        let counter = Arc::new(AtomicU64::new(0));
        return DisplayEngine::new(spec, Box::new(move |_| Box::new(DrySink(counter.clone()))));
    }
    #[cfg(windows)]
    {
        DisplayEngine::new(spec, Box::new(|spec| Box::new(oni_usb::Connection::new(spec, oni_usb::SystemLinkFactory, oni_usb::Timeouts::default()).expect("reviewed device"))))
    }
    #[cfg(not(windows))]
    {
        eprintln!("real panels need Windows; use --dry");
        std::process::exit(2)
    }
}

fn spec(arg: &str) -> &'static DeviceSpec {
    DeviceSpec::get(match arg { "5408" | "0416:5408" => PID_5408, "5302" | "0416:5302" => PID_5302, _ => { eprintln!("device must be 5408 or 5302"); std::process::exit(2) } }).unwrap()
}

/// Process CPU time (s), working set and private bytes (MB).
pub fn process_usage() -> (f64, f64, f64) {
    #[cfg(windows)]
    unsafe {
        use windows_sys::Win32::Foundation::FILETIME;
        use windows_sys::Win32::System::ProcessStatus::{GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS_EX};
        use windows_sys::Win32::System::Threading::{GetCurrentProcess, GetProcessTimes};
        let h = GetCurrentProcess();
        let z = || std::mem::zeroed::<FILETIME>();
        let (mut c, mut e, mut k, mut u) = (z(), z(), z(), z());
        GetProcessTimes(h, &mut c, &mut e, &mut k, &mut u);
        let t = |f: FILETIME| (((f.dwHighDateTime as u64) << 32) | f.dwLowDateTime as u64) as f64 / 1e7;
        let mut m: PROCESS_MEMORY_COUNTERS_EX = std::mem::zeroed();
        m.cb = std::mem::size_of::<PROCESS_MEMORY_COUNTERS_EX>() as u32;
        GetProcessMemoryInfo(h, (&mut m as *mut PROCESS_MEMORY_COUNTERS_EX).cast(), m.cb);
        (t(k) + t(u), m.WorkingSetSize as f64 / 1048576.0, m.PrivateUsage as f64 / 1048576.0)
    }
    #[cfg(not(windows))]
    {
        let stat = std::fs::read_to_string("/proc/self/stat").unwrap_or_default();
        let f: Vec<&str> = stat.rsplit(')').next().unwrap_or("").split_whitespace().collect();
        let ticks = f.get(11).and_then(|x| x.parse::<f64>().ok()).unwrap_or(0.0) + f.get(12).and_then(|x| x.parse::<f64>().ok()).unwrap_or(0.0);
        let status = std::fs::read_to_string("/proc/self/status").unwrap_or_default();
        let kb = |k: &str| status.lines().find(|l| l.starts_with(k)).and_then(|l| l.split_whitespace().nth(1)).and_then(|v| v.parse::<f64>().ok()).unwrap_or(0.0) / 1024.0;
        (ticks / 100.0, kb("VmRSS:"), kb("VmData:"))
    }
}

fn status_json(e: &DisplayEngine) -> serde_json::Value {
    let s = e.status();
    json!({
        "device": s.device, "state": s.state.label(), "desired": s.desired.as_str(), "kind": s.kind.map(|k| format!("{k:?}")),
        "sent": s.session.sent, "content": s.session.content_sends, "keepalive": s.session.keepalive_sends, "dropped": s.session.dropped,
        "actual_fps": (s.session.actual_fps * 10.0).round() / 10.0, "last_send_ms": s.session.last_send_ms, "ack_ms": s.session.ack_latency_ms,
        "errors": s.session.errors, "last_error": if s.session.last_error.is_empty() { s.last_error.clone() } else { s.session.last_error.clone() },
        "prepare_ms": (s.last_prepare_ms * 10.0).round() / 10.0, "quality": s.last_quality, "reconnects": s.reconnects,
        "scheduler": s.scheduler.map(|m| json!({"decoded": m.decoded, "delivered": m.delivered, "dropped": m.dropped, "decode_fps": (m.decode_fps * 10.0).round() / 10.0, "last_error": m.last_error})),
    })
}

fn run_engines(mut engines: Vec<DisplayEngine>, seconds: u64) -> serde_json::Value {
    let started = Instant::now();
    let cpus = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1) as f64;
    let (mut cpu0, _, _) = process_usage();
    let mut t0 = Instant::now();
    let mut samples = Vec::new();
    while started.elapsed() < Duration::from_secs(seconds) {
        std::thread::sleep(Duration::from_secs(1));
        for e in &mut engines {
            e.tick_reconnect();
        }
        let (cpu, ws, private) = process_usage();
        let dt = t0.elapsed().as_secs_f64();
        let cpu_pct = (cpu - cpu0) / dt * 100.0 / cpus;
        (cpu0, t0) = (cpu, Instant::now());
        let row = json!({"t": started.elapsed().as_secs(), "cpu_pct_of_machine": (cpu_pct * 100.0).round() / 100.0, "working_set_mb": (ws * 10.0).round() / 10.0, "private_mb": (private * 10.0).round() / 10.0, "displays": engines.iter().map(status_json).collect::<Vec<_>>()});
        eprintln!("{row}");
        samples.push(row);
    }
    let summary = |key: &str| {
        let v: Vec<f64> = samples.iter().skip(2).filter_map(|s| s[key].as_f64()).collect();
        if v.is_empty() { return json!(null) }
        let mut sorted = v.clone();
        sorted.sort_by(f64::total_cmp);
        json!({"mean": (v.iter().sum::<f64>() / v.len() as f64 * 100.0).round() / 100.0, "p95": sorted[((sorted.len() - 1) as f64 * 0.95) as usize], "max": sorted.last()})
    };
    let result = json!({"seconds": seconds, "cpu_pct_of_machine": summary("cpu_pct_of_machine"), "working_set_mb": summary("working_set_mb"), "private_mb": summary("private_mb"), "final": engines.iter().map(status_json).collect::<Vec<_>>()});
    for e in &mut engines {
        e.shutdown();
    }
    result
}

fn profile(args: &[String], fps_at: usize) -> DisplayProfile {
    DisplayProfile {
        fps: args.get(fps_at).cloned().unwrap_or_else(|| "Auto".into()),
        quality: args.get(fps_at + 1).cloned().unwrap_or_else(|| "Balanced".into()),
        fit_mode: args.get(fps_at + 2).cloned().unwrap_or_else(|| "Fill".into()),
        ..Default::default()
    }
}

/// Some(exit code) when the command is handled here.
pub fn dispatch(all: &[String]) -> Option<i32> {
    let dry = all.iter().any(|a| a == "--dry");
    let args: Vec<String> = all.iter().filter(|a| *a != "--dry").cloned().collect();
    match args.first().map(String::as_str)? {
        "play" if args.len() >= 3 => {
            let seconds = args.get(3).and_then(|s| s.parse().ok()).unwrap_or(10);
            let mut e = engine(spec(&args[1]), dry);
            if let Err(err) = e.update_profile(&profile(&args, 4)).and_then(|_| e.show_media(Path::new(&args[2]))) {
                println!("{}", json!({"ok": false, "error": err}));
                return Some(1);
            }
            let r = run_engines(vec![e], seconds);
            println!("{r}");
            Some(0)
        }
        "soak" if args.len() >= 4 => {
            let seconds = args[1].parse().unwrap_or(60);
            let quality = args.get(4).cloned().unwrap_or_else(|| "Balanced".into());
            let mut engines = Vec::new();
            for (dev, media) in [("5408", &args[2]), ("5302", &args[3])] {
                let mut e = engine(spec(dev), dry);
                let p = DisplayProfile { quality: quality.clone(), fit_mode: "Fill".into(), ..Default::default() };
                if let Err(err) = e.update_profile(&p).and_then(|_| e.show_media(Path::new(media))) {
                    println!("{}", json!({"ok": false, "device": dev, "error": err}));
                    return Some(1);
                }
                engines.push(e);
            }
            println!("{}", run_engines(engines, seconds));
            Some(0)
        }
        "settings-check" => {
            let path = args.get(1).map(PathBuf::from).unwrap_or_else(SettingsStore::default_path);
            let text = match std::fs::read_to_string(&path) { Ok(t) => t, Err(e) => { println!("{}", json!({"ok": false, "path": path, "error": e.to_string()})); return Some(1) } };
            let raw: serde_json::Value = match serde_json::from_str(&text) { Ok(v) => v, Err(e) => { println!("{}", json!({"ok": false, "error": e.to_string()})); return Some(1) } };
            let s = AppSettings::from_value(&raw);
            let out = s.to_file_text();
            let reparsed: serde_json::Value = serde_json::from_str(&out).unwrap();
            let diff = oni_core::settings::first_difference(&text, &out).map(|(at, file, ours)| json!({"offset": at, "file": file, "ours": ours}));
            let same_ignoring_newlines = text.replace("\r\n", "\n") == out.replace("\r\n", "\n");
            let changed: Vec<&String> = raw.as_object().map(|m| m.iter().filter(|(k, v)| reparsed.get(k.as_str()) != Some(v)).map(|(k, _)| k).collect()).unwrap_or_default();
            println!("{}", json!({"ok": true, "path": path, "byte_identical": out == text, "same_ignoring_newlines": same_ignoring_newlines, "first_difference": diff, "crlf_in_file": text.contains("\r\n"), "keys": raw.as_object().map(|m| m.len()), "changed_keys": changed, "profiles": s.profiles.len(), "active_profile": s.active_profile, "theme": s.theme_name, "written": false}));
            Some(0)
        }
        "sensors" => {
            let seconds: u64 = args.get(1).and_then(|s| s.parse().ok()).unwrap_or(3);
            let mut svc = oni_sensors::CachedSensorService::new(oni_sensors::standard_providers(), Duration::from_millis(500), true, 5.0);
            let mut last = json!(null);
            for _ in 0..seconds.max(1) {
                std::thread::sleep(Duration::from_secs(1));
                let snap = svc.poll(true).clone();
                let key = ["cpu_temp", "cpu_usage", "gpu_temp", "gpu_usage", "vram_used", "ram_usage", "fps"];
                let resolved: serde_json::Map<String, serde_json::Value> = key.iter().map(|a| (a.to_string(), oni_sensors::resolve_semantic_sensor(a, &snap.values).map(|v| json!({"id": v.definition.qualified_id(), "name": v.name(), "value": v.value.as_f64(), "unit": v.unit()})).unwrap_or(json!(null)))).collect();
                last = json!({"values": snap.values.len(), "poll_ms": (svc.last_poll_ms * 10.0).round() / 10.0, "providers": snap.provider_status.iter().map(|p| json!({"name": p.name, "health": p.health.as_str(), "values": p.values_read, "error": p.last_error})).collect::<Vec<_>>(), "resolved": resolved});
                eprintln!("{last}");
            }
            println!("{last}");
            Some(0)
        }
        _ => None,
    }
}
