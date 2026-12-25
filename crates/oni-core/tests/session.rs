//! DisplaySession cadence, keepalive, latest-slot dropping, errors; FrameScheduler timeline.
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use oni_core::output::{POLICY_5408, PersistencePolicy};
use oni_core::playback::FrameScheduler;
use oni_core::session::*;
use oni_media::{FrameSource, MediaFrame};
use oni_protocol::{EncodedFrame, PID_5302};

#[derive(Clone, Default)]
struct Log(Arc<Mutex<Vec<(Instant, usize)>>>, Arc<AtomicBool>, Arc<AtomicUsize>);

struct FakeSink { log: Log, delay: Duration }
impl FrameSink for FakeSink {
    fn send(&mut self, f: &EncodedFrame) -> Result<usize, String> {
        if self.log.1.load(Ordering::SeqCst) { return Err("device disconnected".into()) }
        std::thread::sleep(self.delay);
        self.log.0.lock().unwrap().push((Instant::now(), f.jpeg_length));
        Ok(f.total_bytes())
    }
    fn close(&mut self) -> Result<(), String> { self.log.2.fetch_add(1, Ordering::SeqCst); Ok(()) }
}

fn frame(tag: usize) -> Arc<EncodedFrame> {
    Arc::new(EncodedFrame { device: PID_5302, dimensions: (1280, 480), jpeg_length: tag, jpeg_sha256: [0; 32], writes: vec![vec![0; 512]], protocol_profile: "test" })
}

#[test]
fn keepalive_recommits_held_frame_and_skips_duplicates() {
    let log = Log::default();
    let policy = PersistencePolicy { keepalive_interval_seconds: 0.15, ..POLICY_5408 };
    let s = DisplaySession::new("t", Box::new(FakeSink { log: log.clone(), delay: Duration::ZERO }), None, Some(&policy));
    assert_eq!(s.keepalive_interval(), Some(0.15));
    s.start();
    let f = frame(1);
    assert!(s.set_media(f.clone(), false, true));
    std::thread::sleep(Duration::from_millis(100));
    assert!(!s.set_media(f.clone(), false, false), "identical held frame is skipped");
    std::thread::sleep(Duration::from_millis(400));
    let m = s.metrics();
    assert_eq!(m.content_sends, 1);
    assert!(m.keepalive_sends >= 2, "keepalives {}", m.keepalive_sends);
    assert_eq!(m.usb_send_skips, 1);
    assert_eq!(s.state(), SessionState::Displaying);
    assert!(s.stop(Duration::from_secs(1)));
    assert_eq!(s.state(), SessionState::Stopped);
    assert!(log.2.load(Ordering::SeqCst) >= 1, "device closed on stop");
}

#[test]
fn cadence_paces_content_and_latest_slot_drops_stale_frames() {
    let log = Log::default();
    let s = DisplaySession::new("t", Box::new(FakeSink { log: log.clone(), delay: Duration::from_millis(2) }), Some(0.05), None);
    s.start();
    let t0 = Instant::now();
    for i in 0..60 {
        s.set_media(frame(i), false, false);
        std::thread::sleep(Duration::from_millis(5));
    }
    std::thread::sleep(Duration::from_millis(60));
    let sent = log.0.lock().unwrap().clone();
    let m = s.metrics();
    s.stop(Duration::from_secs(1));
    let span = t0.elapsed().as_secs_f64();
    // ~20 FPS cadence over ~0.36 s, not 60 sends
    assert!(sent.len() >= 5 && sent.len() <= (span / 0.05) as usize + 2, "sent {} in {span:.2}s", sent.len());
    assert!(m.dropped > 30, "dropped {}", m.dropped);
    for w in sent.windows(2) {
        assert!(w[1].0 - w[0].0 >= Duration::from_millis(40), "interval {:?}", w[1].0 - w[0].0);
    }
    assert_eq!(sent.last().unwrap().1, 59, "the latest frame wins");
}

#[test]
fn rate_change_sends_next_frame_immediately() {
    let log = Log::default();
    let s = DisplaySession::new("t", Box::new(FakeSink { log: log.clone(), delay: Duration::ZERO }), Some(2.0), None);
    s.start();
    s.set_media(frame(1), false, false);
    std::thread::sleep(Duration::from_millis(50));
    s.set_media(frame(2), false, false);
    std::thread::sleep(Duration::from_millis(50));
    assert_eq!(log.0.lock().unwrap().len(), 1, "second waits for the 2 s cadence");
    s.set_refresh_interval(Some(0.01)).unwrap();
    std::thread::sleep(Duration::from_millis(60));
    let tags: Vec<usize> = log.0.lock().unwrap().iter().map(|x| x.1).collect();
    assert_eq!(&tags[..2], &[1, 2], "rate change: queued frame due now (then keepalives at the new rate)");
    assert!(s.set_refresh_interval(Some(0.0)).is_err());
}

#[test]
fn transport_error_stops_in_error_state_and_pause_closes_device() {
    let log = Log::default();
    let s = DisplaySession::new("t", Box::new(FakeSink { log: log.clone(), delay: Duration::ZERO }), Some(0.01), None);
    s.start();
    s.set_media(frame(1), false, true);
    std::thread::sleep(Duration::from_millis(40));
    s.pause();
    assert_eq!(s.state(), SessionState::Paused);
    assert_eq!(log.2.load(Ordering::SeqCst), 1);
    s.play();
    log.1.store(true, Ordering::SeqCst);
    s.set_media(frame(2), false, true);
    std::thread::sleep(Duration::from_millis(80));
    assert_eq!(s.state(), SessionState::Error);
    assert_eq!(s.metrics().last_error, "device disconnected");
    assert!(!s.is_running());
}

struct Synthetic { n: usize, fps: f64, limit: Option<usize> }
impl FrameSource for Synthetic {
    fn next_frame(&mut self) -> Option<MediaFrame> {
        if self.limit.is_some_and(|l| self.n >= l) { return None }
        let f = MediaFrame { image: Arc::new(image::RgbImage::new(4, 4)), duration_seconds: 1.0 / self.fps, index: self.n, pts_seconds: self.n as f64 / self.fps };
        self.n += 1;
        Some(f)
    }
    fn skip(&mut self, c: usize) -> usize { self.n += c; c }
    fn backend(&self) -> &str { "synthetic" }
    fn close(&mut self) {}
}

#[test]
fn scheduler_keeps_media_speed_and_samples_output_rate() {
    let got = Arc::new(Mutex::new(Vec::new()));
    let g = got.clone();
    let mut sched = FrameScheduler::start(Box::new(Synthetic { n: 0, fps: 60.0, limit: None }), Box::new(move |f| { g.lock().unwrap().push(f.index); Ok(()) }), Some(20.0), None, false).unwrap();
    std::thread::sleep(Duration::from_millis(1000));
    sched.stop(Duration::from_secs(1));
    let idx = got.lock().unwrap().clone();
    // 1 s of a 60 FPS source sampled at 20 FPS: ~20 deliveries, indices advance ~3 per delivery
    assert!((15..=24).contains(&idx.len()), "delivered {}", idx.len());
    let last = *idx.last().unwrap();
    assert!((50..=66).contains(&last), "timeline index {last}");
    assert!(!sched.is_active());
}

#[test]
fn scheduler_finishes_non_looping_source_and_pauses() {
    let got = Arc::new(AtomicUsize::new(0));
    let g = got.clone();
    let mut sched = FrameScheduler::start(Box::new(Synthetic { n: 0, fps: 100.0, limit: Some(10) }), Box::new(move |_| { g.fetch_add(1, Ordering::SeqCst); Ok(()) }), None, None, true).unwrap();
    std::thread::sleep(Duration::from_millis(300));
    assert_eq!(got.load(Ordering::SeqCst), 10);
    assert!(!sched.is_active());
    assert!(sched.stop(Duration::from_secs(1)));
    assert!(FrameScheduler::start(Box::new(Synthetic { n: 0, fps: 1.0, limit: None }), Box::new(|_| Ok(())), Some(500.0), None, true).is_err());
}

/// Tracks whether the device handle is open: send opens it, close releases it.
struct HandleSink(Arc<AtomicBool>, Arc<AtomicUsize>);
impl FrameSink for HandleSink {
    fn send(&mut self, f: &EncodedFrame) -> Result<usize, String> {
        self.0.store(true, Ordering::SeqCst);
        self.1.fetch_add(1, Ordering::SeqCst);
        std::thread::sleep(Duration::from_micros(300));
        Ok(f.total_bytes())
    }
    fn close(&mut self) -> Result<(), String> { self.0.store(false, Ordering::SeqCst); Ok(()) }
}

#[test]
fn pause_releases_the_device_even_when_a_frame_was_already_taken() {
    // Regression: a frame taken just before pause() was sent after the close, reopening the handle
    // while paused (Python pause releases the device until the next play). The race window is a few
    // instructions wide, so this is a stress guard plus a check of pause/play semantics.
    for round in 0..60 {
        let (open, sends) = (Arc::new(AtomicBool::new(false)), Arc::new(AtomicUsize::new(0)));
        let s = Arc::new(DisplaySession::new("p", Box::new(HandleSink(open.clone(), sends.clone())), Some(0.001), None));
        s.start();
        let publisher = { let s = s.clone(); std::thread::spawn(move || for i in 0..400 { s.set_media(frame(i + 1), false, true); std::thread::sleep(Duration::from_micros(50)); }) };
        std::thread::sleep(Duration::from_micros(200 + (round % 7) * 150));
        s.pause();
        let after = sends.load(Ordering::SeqCst);
        std::thread::sleep(Duration::from_millis(15));
        assert!(!open.load(Ordering::SeqCst), "round {round}: device reopened while paused");
        assert_eq!(sends.load(Ordering::SeqCst), after, "round {round}: frame sent while paused");
        publisher.join().unwrap();
        // play resumes and the newest frame goes out
        s.play();
        std::thread::sleep(Duration::from_millis(10));
        assert!(sends.load(Ordering::SeqCst) > after);
        assert!(s.stop(Duration::from_secs(1)));
    }
}
