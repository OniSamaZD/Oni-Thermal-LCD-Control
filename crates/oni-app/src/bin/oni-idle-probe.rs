//! oni-idle-probe [hidden|visible] [seconds] [photo]
//!
//! Headless background-activity measurement of the real backend (LiveModel) with simulated panels:
//! the user's daily scenario, both panels showing a large static photo at 1 FPS / Quality with
//! zoom + pan, "Ultra Low Resource", sensors every 1000 ms. `hidden` = started for the tray
//! (`--start-minimized`), `visible` = a window is open. Prints JSON: CPU time, threads, RSS, live
//! heap, backend wakeups, sensor polls, snapshot publishes and frames sent during the window.
//! Linux only for CPU/RSS/threads (reads /proc); the counters work everywhere.

use std::alloc::{GlobalAlloc, Layout, System};
use std::path::PathBuf;
use std::sync::atomic::{AtomicIsize, AtomicU64, Ordering};
use std::time::{Duration, Instant};

use oni_app::live::{FakeHost, LiveModel, LiveOptions, StaticSensors};
use oni_sensors::{SensorDefinition, SensorValue, Value};

struct Counting;
static LIVE: AtomicIsize = AtomicIsize::new(0);
static PEAK: AtomicIsize = AtomicIsize::new(0);
static POLLS: AtomicU64 = AtomicU64::new(0);

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, l: Layout) -> *mut u8 {
        let p = unsafe { System.alloc(l) };
        if !p.is_null() {
            let now = LIVE.fetch_add(l.size() as isize, Ordering::Relaxed) + l.size() as isize;
            PEAK.fetch_max(now, Ordering::Relaxed);
        }
        p
    }
    unsafe fn dealloc(&self, p: *mut u8, l: Layout) {
        unsafe { System.dealloc(p, l) };
        LIVE.fetch_sub(l.size() as isize, Ordering::Relaxed);
    }
}

#[global_allocator]
static A: Counting = Counting;

fn proc_cpu_s() -> f64 {
    let s = std::fs::read_to_string("/proc/self/stat").unwrap_or_default();
    let f: Vec<&str> = s.rsplit_once(')').map(|(_, r)| r.split_whitespace().collect()).unwrap_or_default();
    let t = |i: usize| f.get(i).and_then(|v| v.parse::<f64>().ok()).unwrap_or(0.0);
    (t(11) + t(12)) / 100.0 // utime + stime, clock ticks
}
fn threads() -> usize { std::fs::read_dir("/proc/self/task").map(|d| d.count()).unwrap_or(0) }
fn rss_mb() -> f64 {
    std::fs::read_to_string("/proc/self/status").unwrap_or_default().lines().find(|l| l.starts_with("VmRSS:"))
        .and_then(|l| l.split_whitespace().nth(1)?.parse::<f64>().ok()).unwrap_or(0.0) / 1024.0
}
fn mb(b: isize) -> f64 { (b as f64 / 1048576.0 * 10.0).round() / 10.0 }

struct CountingSensors(StaticSensors);
impl oni_app::live::SensorFeed for CountingSensors {
    fn poll(&mut self) -> (Vec<SensorValue>, Vec<String>) {
        POLLS.fetch_add(1, Ordering::Relaxed);
        self.0.poll()
    }
}

fn big_photo(dir: &std::path::Path) -> PathBuf {
    let p = dir.join("photo-6000x4000.jpg");
    let img = image::RgbImage::from_fn(6000, 4000, |x, y| image::Rgb([(x / 24) as u8, (y / 16) as u8, ((x ^ y) & 0xff) as u8]));
    img.save(&p).unwrap();
    p
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let hidden = args.get(1).map(String::as_str) != Some("visible");
    let seconds: u64 = args.get(2).and_then(|s| s.parse().ok()).unwrap_or(30);
    let dir = tempfile::tempdir().unwrap();
    let photo = args.get(3).map(PathBuf::from).unwrap_or_else(|| big_photo(dir.path()));
    let settings = dir.path().join("settings.json");
    let prof = |pan_x: i64, zoom: f64| serde_json::json!({"media": photo, "fit_mode": "Fill", "fps": "1 FPS", "quality": "Quality", "zoom": zoom, "pan_x": pan_x, "pan_y": 136,
        "desired_playback_state": "Playing", "playing": true, "output_mode": "media", "media_type": "photo"});
    let json = serde_json::json!({"active_profile": "Default", "performance_mode": "Ultra Low Resource", "sensor_interval_ms": 1000,
        "output_modes": {"0416:5408": "media", "0416:5302": "media"},
        "profiles": {"Default": {"0416:5408": prof(8, 1.22), "0416:5302": prof(92, 1.61)}}});
    std::fs::write(&settings, json.to_string()).unwrap();
    let host = FakeHost::all();
    let v = |id: &str, name: &str, cat: &str, unit: &str, key: &str, x: f64| SensorValue::now(SensorDefinition::new(id, "Test", name, cat, unit, key), Value::Number(x));
    let feed = StaticSensors(vec![v("t1", "CPU Temperature", "CPU", "°C", "cpu.temperature", 61.0), v("g1", "GPU Temperature", "GPU", "°C", "gpu.temperature", 55.0)]);
    let builtins = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../oni-themes/assets/sensor-themes");
    let started = Instant::now();
    let model = LiveModel::start(LiveOptions {
        host: Box::new(host.clone()),
        sensors: Box::new(move || Box::new(CountingSensors(feed))),
        settings_path: settings,
        user_themes: dir.path().join("themes"),
        builtin_themes: builtins.is_dir().then_some(builtins),
        cache_dir: dir.path().join("cache"),
        autostart: false,
        scan_every: Duration::from_secs(5),
        dialogs: false,
        version: "probe".into(),
        start_hidden: hidden,
    });
    // settle: restore, first frames, thumbnails (if any), first trims
    let warm = Instant::now() + Duration::from_secs(8);
    while Instant::now() < warm { std::thread::sleep(Duration::from_millis(200)); }
    let (cpu0, s0, polls0, f0) = (proc_cpu_s(), model.idle_stats(), POLLS.load(Ordering::Relaxed), host.frames("0416:5408") + host.frames("0416:5302"));
    let mut rss_max: f64 = 0.0;
    let mut live_max = 0isize;
    let end = Instant::now() + Duration::from_secs(seconds);
    while Instant::now() < end {
        std::thread::sleep(Duration::from_millis(500));
        rss_max = rss_max.max(rss_mb());
        live_max = live_max.max(LIVE.load(Ordering::Relaxed));
    }
    let (cpu1, s1, polls1, f1) = (proc_cpu_s(), model.idle_stats(), POLLS.load(Ordering::Relaxed), host.frames("0416:5408") + host.frames("0416:5302"));
    let out = serde_json::json!({
        "mode": if hidden { "hidden (tray only)" } else { "visible (window open)" }, "seconds": seconds,
        "cpu_percent_of_core": ((cpu1 - cpu0) / seconds as f64 * 1000.0).round() / 10.0,
        "threads": threads(), "rss_mb_end": (rss_mb() * 10.0).round() / 10.0, "rss_mb_max": (rss_max * 10.0).round() / 10.0,
        "live_heap_mb_end": mb(LIVE.load(Ordering::Relaxed)), "live_heap_mb_max": mb(live_max), "live_heap_mb_peak_total": mb(PEAK.load(Ordering::Relaxed)),
        "backend_wakeups_per_s": ((s1.backend_wakeups - s0.backend_wakeups) as f64 / seconds as f64 * 10.0).round() / 10.0,
        "sensor_polls": polls1 - polls0, "publishes": s1.publishes - s0.publishes, "working_set_trims": s1.working_set_trims, "sensor_thread": s1.sensor_thread,
        "frames_sent": f1 - f0, "startup_to_measure_s": (started.elapsed().as_secs_f64() - seconds as f64).round(),
    });
    println!("{out}");
    let mut m = model;
    oni_app::model::UiModel::shutdown(&mut m);
}
