//! `playback.FrameScheduler`: a two-stage, single-slot scheduler. The decoder thread follows the
//! media timeline (source frame durations, never the output rate); a delivery thread prepares and
//! publishes only the latest decoded frame, so slow preparation never builds a backlog.
//! `target_fps` is an output sampling hint: frames between output slots are dropped, but playback
//! speed is unchanged.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

use oni_media::{FrameSource, MediaFrame};

#[derive(Debug, Clone, Default, PartialEq)]
pub struct SchedulerMetrics {
    pub decoded: u64,
    pub delivered: u64,
    pub dropped: u64,
    pub actual_fps: f64,
    pub decode_fps: f64,
    pub mean_delivery_ms: f64,
    pub last_error: String,
}

pub type Deliver = Box<dyn FnMut(MediaFrame) -> Result<(), String> + Send>;

struct Shared {
    stop: AtomicBool,
    paused: AtomicBool,
    slot: Mutex<(Option<MediaFrame>, bool)>, // (latest, decode_done)
    cv: Condvar,
    metrics: Mutex<SchedulerMetrics>,
}

pub struct FrameScheduler {
    shared: Arc<Shared>,
    decoder: Option<std::thread::JoinHandle<()>>,
    delivery: Option<std::thread::JoinHandle<()>>,
    pub backend: String,
}

impl FrameScheduler {
    /// Starts immediately. `start_epoch` delays the first frame (display sync).
    pub fn start(mut source: Box<dyn FrameSource>, deliver: Deliver, target_fps: Option<f64>, start_epoch: Option<Instant>, inline_delivery: bool) -> Result<Self, String> {
        if let Some(f) = target_fps {
            if !(1.0..=240.0).contains(&f) {
                return Err("target_fps outside 1..240".into());
            }
        }
        let backend = source.backend().to_string();
        let shared = Arc::new(Shared { stop: AtomicBool::new(false), paused: AtomicBool::new(false), slot: Mutex::new((None, false)), cv: Condvar::new(), metrics: Mutex::new(SchedulerMetrics::default()) });
        let deliver = Arc::new(Mutex::new(deliver));
        let delivery = if inline_delivery {
            None
        } else {
            let (s, d) = (shared.clone(), deliver.clone());
            Some(std::thread::Builder::new().name("media-delivery".into()).spawn(move || deliver_latest(s, d)).map_err(|e| e.to_string())?)
        };
        let s = shared.clone();
        let inline = inline_delivery.then(|| deliver.clone());
        let decoder = std::thread::Builder::new()
            .name("media-decoder".into())
            .spawn(move || {
                decode_loop(&s, source.as_mut(), target_fps, start_epoch, inline);
                source.close();
                let mut g = s.slot.lock().unwrap();
                g.1 = true;
                s.cv.notify_all();
            })
            .map_err(|e| e.to_string())?;
        Ok(Self { shared, decoder: Some(decoder), delivery, backend })
    }

    pub fn metrics(&self) -> SchedulerMetrics { self.shared.metrics.lock().unwrap().clone() }
    pub fn pause(&self) { self.shared.paused.store(true, Ordering::SeqCst); }
    pub fn resume(&self) { self.shared.paused.store(false, Ordering::SeqCst); self.shared.cv.notify_all(); }
    pub fn is_paused(&self) -> bool { self.shared.paused.load(Ordering::SeqCst) }
    pub fn is_active(&self) -> bool { self.decoder.as_ref().is_some_and(|t| !t.is_finished()) || self.delivery.as_ref().is_some_and(|t| !t.is_finished()) }
    pub fn pending_frames(&self) -> usize { self.shared.slot.lock().unwrap().0.is_some() as usize }

    pub fn stop(&mut self, timeout: Duration) -> bool {
        self.shared.stop.store(true, Ordering::SeqCst);
        self.shared.paused.store(false, Ordering::SeqCst);
        {
            let mut g = self.shared.slot.lock().unwrap();
            g.0 = None;
            self.shared.cv.notify_all();
        }
        let deadline = Instant::now() + timeout;
        for t in [&mut self.decoder, &mut self.delivery] {
            if let Some(h) = t.take() {
                while !h.is_finished() && Instant::now() < deadline {
                    std::thread::sleep(Duration::from_millis(2));
                }
                if h.is_finished() { let _ = h.join(); } else { *t = Some(h); }
            }
        }
        !self.is_active()
    }
}

impl Drop for FrameScheduler {
    fn drop(&mut self) { self.stop(Duration::from_secs(2)); }
}

fn record_delivery(shared: &Shared, started: Instant, began: Instant) {
    let mut m = shared.metrics.lock().unwrap();
    m.delivered += 1;
    let ms = began.elapsed().as_secs_f64() * 1000.0;
    m.mean_delivery_ms += (ms - m.mean_delivery_ms) / m.delivered as f64;
    m.actual_fps = m.delivered as f64 / started.elapsed().as_secs_f64().max(0.001);
}

fn decode_loop(shared: &Shared, source: &mut dyn FrameSource, target_fps: Option<f64>, start_epoch: Option<Instant>, inline: Option<Arc<Mutex<Deliver>>>) {
    let base = Instant::now();
    let clock = || base.elapsed().as_secs_f64();
    let epoch = start_epoch.map(|e| e.saturating_duration_since(base).as_secs_f64()).unwrap_or(0.0);
    let mut due = clock().max(epoch);
    let mut timeline_started = due;
    let mut paused_total = 0.0;
    let mut pause_mark: Option<f64> = None;
    let mut last_pts = -1.0f64;
    let mut interval_hint = target_fps.map(|f| 1.0 / f).unwrap_or(1.0 / 30.0);
    let mut next_delivery_pts = 0.0f64;
    let decode_started = clock();
    let delivery_started = Instant::now();
    let sequential = source.sequential_stream();
    while !shared.stop.load(Ordering::SeqCst) {
        if shared.paused.load(Ordering::SeqCst) {
            if pause_mark.is_none() {
                pause_mark = Some(clock());
            }
            let g = shared.slot.lock().unwrap();
            let _ = shared.cv.wait_timeout(g, Duration::from_millis(100)).unwrap();
            due = clock();
            continue;
        }
        if let Some(m) = pause_mark.take() {
            paused_total += clock() - m;
        }
        let now = clock();
        if now < due {
            std::thread::sleep(Duration::from_secs_f64((due - now).min(0.05)));
            continue;
        }
        if now > due + interval_hint {
            let count = ((now - due) / interval_hint).floor().min(120.0) as usize;
            // A sequential pipe cannot skip for free: reset the deadline instead of decoding stale frames.
            let skipped = if sequential { 0 } else { source.skip(count) };
            let mut m = shared.metrics.lock().unwrap();
            m.decoded += skipped as u64;
            m.dropped += if sequential { count } else { skipped } as u64;
            due = if sequential { now } else { due + skipped as f64 * interval_hint };
        }
        let Some(mut frame) = source.next_frame() else { break };
        if frame.pts_seconds < last_pts {
            timeline_started = clock();
            paused_total = 0.0;
            next_delivery_pts = 0.0;
        }
        let mut timeline_now = (clock() - timeline_started - paused_total).max(0.0);
        if sequential && frame.pts_seconds + frame.duration_seconds < timeline_now {
            // rebase to the frame the decoder actually produced instead of a catch-up burst
            timeline_started = clock() - frame.pts_seconds;
            paused_total = 0.0;
            timeline_now = frame.pts_seconds;
        }
        let mut ended = false;
        while frame.pts_seconds + frame.duration_seconds < timeline_now && !shared.stop.load(Ordering::SeqCst) {
            {
                let mut m = shared.metrics.lock().unwrap();
                m.decoded += 1;
                m.dropped += 1;
            }
            match source.next_frame() {
                Some(f) => frame = f,
                None => { ended = true; break; }
            }
        }
        if ended {
            break;
        }
        last_pts = frame.pts_seconds;
        {
            let mut m = shared.metrics.lock().unwrap();
            m.decoded += 1;
            m.decode_fps = m.decoded as f64 / (clock() - decode_started).max(0.001);
        }
        let interval = frame.duration_seconds;
        interval_hint = interval;
        if let Some(f) = target_fps {
            let output_interval = 1.0 / f;
            if frame.pts_seconds + 1e-9 < next_delivery_pts {
                shared.metrics.lock().unwrap().dropped += 1;
                due += interval;
                continue;
            }
            while next_delivery_pts <= frame.pts_seconds + 1e-9 {
                next_delivery_pts += output_interval;
            }
        }
        match &inline {
            Some(deliver) => {
                let began = Instant::now();
                let r = (deliver.lock().unwrap())(frame);
                if let Err(e) = r {
                    shared.metrics.lock().unwrap().last_error = e;
                }
                record_delivery(shared, delivery_started, began);
            }
            None => {
                let mut g = shared.slot.lock().unwrap();
                if g.0.is_some() {
                    shared.metrics.lock().unwrap().dropped += 1;
                }
                g.0 = Some(frame);
                shared.cv.notify_all();
            }
        }
        due += interval;
    }
}

fn deliver_latest(shared: Arc<Shared>, deliver: Arc<Mutex<Deliver>>) {
    let started = Instant::now();
    loop {
        let frame = {
            let mut g = shared.slot.lock().unwrap();
            while g.0.is_none() && !g.1 && !shared.stop.load(Ordering::SeqCst) {
                g = shared.cv.wait_timeout(g, Duration::from_millis(100)).unwrap().0;
            }
            if shared.stop.load(Ordering::SeqCst) || (g.0.is_none() && g.1) {
                break;
            }
            g.0.take()
        };
        let Some(frame) = frame else { continue };
        let began = Instant::now();
        let r = (deliver.lock().unwrap())(frame);
        if let Err(e) = r {
            shared.metrics.lock().unwrap().last_error = e;
            shared.stop.store(true, Ordering::SeqCst);
            break;
        }
        record_delivery(&shared, started, began);
    }
    shared.slot.lock().unwrap().0 = None;
}
