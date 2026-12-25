//! Long-run engine soak with fake panels: both displays animate, the user changes settings and
//! pauses/resumes, a panel drops out and reconnects. Memory must stay flat and every worker thread
//! must exit on shutdown. (`ONI_SOAK_SECONDS` lengthens the run; default 12 s.)
//!
//! Live heap bytes are counted with a wrapping global allocator: glibc keeps freed memory in
//! per-thread arenas, so RSS on Linux climbs with every new worker thread even without a leak
//! (with MALLOC_ARENA_MAX=1 it stays flat). The Windows process heap has no such arenas.
use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::AtomicIsize;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::time::{Duration, Instant};

use oni_core::engine::DisplayEngine;
use oni_core::session::FrameSink;
use oni_core::settings::DisplayProfile;
use oni_protocol::{DeviceSpec, EncodedFrame, PID_5302, PID_5408, validate};

#[derive(Clone, Default)]
struct Panel { frames: Arc<AtomicUsize>, invalid: Arc<AtomicUsize>, unplugged: Arc<AtomicBool> }
struct Sink(Panel, u64);
impl FrameSink for Sink {
    fn send(&mut self, f: &EncodedFrame) -> Result<usize, String> {
        if self.0.unplugged.load(Ordering::SeqCst) { return Err("device disconnected".into()) }
        let v = validate(f);
        if !(v.valid && v.padding_zero) { self.0.invalid.fetch_add(1, Ordering::SeqCst); }
        std::thread::sleep(Duration::from_millis(self.1));
        self.0.frames.fetch_add(1, Ordering::SeqCst);
        Ok(f.total_bytes())
    }
}

struct Counting;
static LIVE: AtomicIsize = AtomicIsize::new(0);
unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, l: Layout) -> *mut u8 { let p = unsafe { System.alloc(l) }; if !p.is_null() { LIVE.fetch_add(l.size() as isize, Ordering::Relaxed); } p }
    unsafe fn dealloc(&self, p: *mut u8, l: Layout) { unsafe { System.dealloc(p, l) }; LIVE.fetch_sub(l.size() as isize, Ordering::Relaxed); }
    unsafe fn realloc(&self, p: *mut u8, l: Layout, n: usize) -> *mut u8 {
        let q = unsafe { System.realloc(p, l, n) };
        if !q.is_null() { LIVE.fetch_add(n as isize - l.size() as isize, Ordering::Relaxed); }
        q
    }
}
#[global_allocator]
static ALLOC: Counting = Counting;

fn live_mb() -> f64 { LIVE.load(Ordering::Relaxed) as f64 / 1048576.0 }

fn proc_status(key: &str) -> f64 {
    std::fs::read_to_string("/proc/self/status").ok().and_then(|s| s.lines().find(|l| l.starts_with(key)).and_then(|l| l.split_whitespace().nth(1)).and_then(|v| v.parse().ok())).unwrap_or(0.0)
}

#[test]
#[cfg(target_os = "linux")]
fn engines_run_flat_and_exit_cleanly() {
    let seconds: u64 = std::env::var("ONI_SOAK_SECONDS").ok().and_then(|s| s.parse().ok()).unwrap_or(12);
    let gif = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../oni-media/tests/fixtures/anim.gif");
    let photo = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../oni-media/tests/fixtures/src.png");
    let threads_before = proc_status("Threads:");
    let (p1, p2) = (Panel::default(), Panel::default());
    let mk = |id, panel: &Panel, ms| { let p = panel.clone(); DisplayEngine::new(DeviceSpec::get(id).unwrap(), Box::new(move |_| Box::new(Sink(p.clone(), ms)))) };
    let mut big = mk(PID_5408, &p1, 6);
    let mut small = mk(PID_5302, &p2, 28);
    big.show_media(&gif).unwrap();
    small.show_media(&photo).unwrap();
    let started = Instant::now();
    let mut rss = Vec::new();
    let mut second = 0u64;
    while started.elapsed() < Duration::from_secs(seconds) {
        std::thread::sleep(Duration::from_millis(500));
        second += 1;
        match second % 12 {
            3 => { let p = DisplayProfile { zoom: 1.0 + (second % 5) as f64 * 0.2, pan_x: (second % 7) as i64 * 10, ..big.profile().clone() }; big.update_profile(&p).unwrap(); }
            5 => small.pause(),
            6 => small.play().unwrap(),
            7 => { let p = DisplayProfile { brightness: 40 + (second % 50) as i64, fit_mode: if second % 2 == 0 { "Fill".into() } else { "Fit".into() }, ..small.profile().clone() }; small.update_profile(&p).unwrap(); }
            8 => p1.unplugged.store(true, Ordering::SeqCst),
            9 => { p1.unplugged.store(false, Ordering::SeqCst); big.tick_reconnect(); }
            10 => small.show_media(if second % 24 < 12 { &gif } else { &photo }).unwrap(),
            _ => {}
        }
        rss.push(live_mb());
    }
    let frames = (p1.frames.load(Ordering::SeqCst), p2.frames.load(Ordering::SeqCst));
    assert_eq!(p1.invalid.load(Ordering::SeqCst) + p2.invalid.load(Ordering::SeqCst), 0, "invalid frames sent");
    assert!(frames.0 > seconds as usize * 5, "9.16\" animated output stalled: {frames:?}");
    assert!(frames.1 > 3, "6.86\" output stalled: {frames:?}");
    assert!(big.status().reconnects >= 1, "reconnect did not happen");
    // live heap: bounded caches (2 x 48 MB animation, 8 photo frames, one source photo per display)
    // fill during warm-up; after that it may wobble but must not climb
    let warm = rss.len() / 3;
    let (early, late) = (rss[warm..2 * warm].iter().cloned().fold(0.0, f64::max), rss[2 * warm..].iter().cloned().fold(0.0, f64::max));
    // the animation caches need ~30 s of zoom/pan changes to reach their budget; judge growth after that
    if seconds >= 30 {
        assert!(late <= early.max(8.0) * 1.15 + 6.0, "live heap grew from {early:.1} MB to {late:.1} MB: {rss:?}");
    }
    assert!(late < 140.0, "live heap above the cache budgets: {late:.1} MB");
    eprintln!("soak: frames {frames:?}, live heap early {early:.1} MB, late {late:.1} MB");
    big.shutdown();
    small.shutdown();
    drop(big);
    drop(small);
    std::thread::sleep(Duration::from_millis(300));
    let threads_after = proc_status("Threads:");
    let live_after = live_mb();
    assert!(live_after < 16.0, "{live_after:.1} MB still allocated after shutdown");
    assert!(threads_after <= threads_before, "worker threads leaked: {threads_before} -> {threads_after}");
}
