//! `runtime.py` `DisplaySession`: one independent long-lived worker per display.
//!
//! The producer (media / video / sensor theme) publishes encoded frames into a single "latest"
//! slot; older unsent frames are dropped (stale-frame dropping). One absolute cadence paces all
//! content frames, and the last frame is re-committed on the keepalive deadline (2 s, the 0.5 FPS
//! persistence floor) so a static picture stays on the panel. Transport errors stop the worker in
//! the Error state; the reconnect logic above it restarts the session.

use std::collections::VecDeque;
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::time::{Duration, Instant};

use oni_protocol::EncodedFrame;

use crate::output::PersistencePolicy;

/// Something that sends encoded frames to one panel (`oni_usb::Connection` in the app).
pub trait FrameSink: Send {
    fn send(&mut self, frame: &EncodedFrame) -> Result<usize, String>;
    fn close(&mut self) -> Result<(), String> { Ok(()) }
    /// ACK latency of the last frame (PID 5408), 0 when not applicable.
    fn last_ack_ms(&self) -> f64 { 0.0 }
}

impl<F: oni_usb::LinkFactory> FrameSink for oni_usb::Connection<F> {
    fn send(&mut self, frame: &EncodedFrame) -> Result<usize, String> { oni_usb::Connection::send(self, frame).map_err(|e| e.to_string()) }
    fn close(&mut self) -> Result<(), String> { oni_usb::Connection::close(self); Ok(()) }
    fn last_ack_ms(&self) -> f64 { self.metrics.back().map(|m| m.ack_ms).unwrap_or(0.0) }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SessionState {
    Disconnected,
    Connected,
    Ready,
    Displaying,
    Playing,
    Paused,
    Reconnecting,
    DeviceBusy,
    Error,
    Stopped,
    Running,
}

impl SessionState {
    pub fn label(self) -> &'static str {
        match self {
            Self::Disconnected => "Disconnected", Self::Connected => "Connected", Self::Ready => "Ready", Self::Displaying => "Displaying", Self::Playing => "Playing",
            Self::Paused => "Paused", Self::Reconnecting => "Reconnecting", Self::DeviceBusy => "Device Busy", Self::Error => "Error", Self::Stopped => "Stopped", Self::Running => "Running",
        }
    }
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct SessionMetrics {
    pub sent: u64,
    pub dropped: u64,
    pub bytes: u64,
    pub last_send_ms: f64,
    pub last_error: String,
    pub errors: u64,
    pub actual_fps: f64,
    pub usb_bytes_per_second: f64,
    pub ack_latency_ms: f64,
    pub scheduler_overruns: u64,
    pub overrun_ms: f64,
    pub complete_interval_ms: f64,
    pub scheduler_latency_ms: f64,
    pub hidden_wait_ms: f64,
    pub refresh_opportunities: u64,
    pub usb_send_skips: u64,
    pub content_sends: u64,
    pub keepalive_sends: u64,
    pub held_frame_generation: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SendKind {
    Content,
    Keepalive,
}

#[derive(Debug, Clone, Copy)]
pub struct FrameTiming {
    pub kind: SendKind,
    pub transport_ms: f64,
    pub ack_ms: f64,
    pub queue_age_ms: f64,
    pub scheduler_latency_ms: f64,
    pub complete_interval_ms: f64,
}

struct Slot {
    frame: Arc<EncodedFrame>,
    immediate: bool,
    put_at: Instant,
}

struct State {
    slot: Option<Slot>,
    dropped: u64,
    last_age_ms: f64,
    last: Option<Arc<EncodedFrame>>,
    metrics: SessionMetrics,
    state: SessionState,
    refresh_interval: Option<f64>,
    keepalive_interval: Option<f64>,
    rate_generation: u64,
    paused: bool,
    stop: bool,
    wake: bool,
    immediate: bool,
    sent_times: VecDeque<(Instant, usize)>,
    timings: VecDeque<FrameTiming>,
    running: bool,
}

struct Shared {
    state: Mutex<State>,
    cv: Condvar,
    sink: Mutex<Box<dyn FrameSink>>,
    has_policy: bool,
}

pub struct DisplaySession {
    pub name: String,
    shared: Arc<Shared>,
    thread: Mutex<Option<std::thread::JoinHandle<()>>>,
    pub worker_starts: Mutex<u64>,
}

impl DisplaySession {
    /// `policy` gives the cached-frame refresh (`refresh_interval` defaults to its interval) and the
    /// 2 s keepalive; without a policy the keepalive follows the refresh interval.
    pub fn new(name: impl Into<String>, sink: Box<dyn FrameSink>, refresh_interval: Option<f64>, policy: Option<&PersistencePolicy>) -> Self {
        let refresh = if policy.is_some() && refresh_interval.is_none() { policy.map(|p| p.interval_seconds) } else { refresh_interval };
        let keepalive = match policy { Some(p) if p.requires_continuous_frames => Some(p.keepalive_interval_seconds), _ => refresh_interval };
        let state = State {
            slot: None, dropped: 0, last_age_ms: 0.0, last: None, metrics: SessionMetrics::default(), state: SessionState::Stopped, refresh_interval: refresh,
            keepalive_interval: keepalive, rate_generation: 0, paused: false, stop: false, wake: false, immediate: false, sent_times: VecDeque::with_capacity(120),
            timings: VecDeque::with_capacity(240), running: false,
        };
        Self { name: name.into(), shared: Arc::new(Shared { state: Mutex::new(state), cv: Condvar::new(), sink: Mutex::new(sink), has_policy: policy.is_some() }), thread: Mutex::new(None), worker_starts: Mutex::new(0) }
    }

    fn lock(&self) -> MutexGuard<'_, State> { self.shared.state.lock().unwrap() }

    pub fn state(&self) -> SessionState { self.lock().state }
    pub fn metrics(&self) -> SessionMetrics { let g = self.lock(); let mut m = g.metrics.clone(); m.dropped = g.dropped; m }
    pub fn timings(&self) -> Vec<FrameTiming> { self.lock().timings.iter().copied().collect() }
    pub fn refresh_interval(&self) -> Option<f64> { self.lock().refresh_interval }
    pub fn keepalive_interval(&self) -> Option<f64> { self.lock().keepalive_interval }
    pub fn is_running(&self) -> bool { self.thread.lock().unwrap().as_ref().is_some_and(|t| !t.is_finished()) }

    pub fn start(&self) -> bool {
        let mut t = self.thread.lock().unwrap();
        if t.as_ref().is_some_and(|h| !h.is_finished()) {
            return false;
        }
        if let Some(old) = t.take() {
            let _ = old.join();
        }
        {
            let mut g = self.lock();
            g.stop = false;
            g.paused = false;
            g.state = SessionState::Playing;
            g.running = true;
        }
        let shared = self.shared.clone();
        *t = Some(std::thread::Builder::new().name(format!("display-{}", self.name)).spawn(move || run(shared)).expect("spawn display worker"));
        *self.worker_starts.lock().unwrap() += 1;
        true
    }

    /// Publish a frame. An identical frame (same Arc) with nothing pending is skipped unless forced.
    pub fn set_media(&self, frame: Arc<EncodedFrame>, force: bool, immediate: bool) -> bool {
        let mut g = self.lock();
        if !force && g.slot.is_none() && g.last.as_ref().is_some_and(|l| Arc::ptr_eq(l, &frame)) {
            g.metrics.usb_send_skips += 1;
            return false;
        }
        if g.slot.is_some() {
            g.dropped += 1;
        }
        g.slot = Some(Slot { frame, immediate, put_at: Instant::now() });
        g.metrics.held_frame_generation += 1;
        if immediate {
            g.immediate = true;
        }
        g.wake = true;
        self.shared.cv.notify_all();
        true
    }

    pub fn submit(&self, frame: Arc<EncodedFrame>) -> bool { self.set_media(frame, false, false) }

    pub fn clear_media(&self) {
        let mut g = self.lock();
        g.slot = None;
        g.last_age_ms = 0.0;
        g.last = None;
        g.wake = true;
        self.shared.cv.notify_all();
    }

    pub fn play(&self) {
        if !self.is_running() {
            self.start();
        }
        let mut g = self.lock();
        g.paused = false;
        g.state = SessionState::Playing;
        g.wake = true;
        self.shared.cv.notify_all();
    }

    /// Pause stops sending and releases the device handle (the next frame reopens it).
    pub fn pause(&self) {
        {
            let mut g = self.lock();
            g.paused = true;
            g.state = SessionState::Paused;
        }
        if let Err(e) = self.shared.sink.lock().unwrap().close() {
            let mut g = self.lock();
            g.metrics.last_error = e;
            g.metrics.errors += 1;
            g.state = SessionState::Error;
        }
    }

    pub fn set_refresh_interval(&self, interval: Option<f64>) -> Result<(), String> {
        if interval.is_some_and(|i| i <= 0.0 || i.is_nan()) {
            return Err("refresh interval must be positive".into());
        }
        let mut g = self.lock();
        g.refresh_interval = interval;
        g.rate_generation += 1;
        if !self.shared.has_policy {
            g.keepalive_interval = interval;
        }
        g.wake = true;
        self.shared.cv.notify_all();
        Ok(())
    }

    /// Re-send the held frame now (e.g. after a brightness-only change of a cached frame).
    pub fn refresh_now(&self) -> bool {
        let last = self.lock().last.clone();
        match last { Some(f) => self.set_media(f, true, true), None => false }
    }

    /// Stop the worker (up to `timeout`), close the device, clear the held frame.
    pub fn stop(&self, timeout: Duration) -> bool {
        let handle = {
            let mut t = self.thread.lock().unwrap();
            let mut g = self.lock();
            g.stop = true;
            g.paused = false;
            g.wake = true;
            self.shared.cv.notify_all();
            drop(g);
            t.take()
        };
        if let Some(h) = handle {
            let deadline = Instant::now() + timeout;
            while !h.is_finished() && Instant::now() < deadline {
                std::thread::sleep(Duration::from_millis(5));
            }
            if !h.is_finished() {
                let mut g = self.lock();
                g.metrics.last_error = "display worker did not stop within timeout".into();
                g.metrics.errors += 1;
                g.state = SessionState::Error;
                *self.thread.lock().unwrap() = Some(h);
                return false;
            }
            let _ = h.join();
        }
        if let Err(e) = self.shared.sink.lock().unwrap().close() {
            let mut g = self.lock();
            g.metrics.last_error = e;
            g.metrics.errors += 1;
            g.state = SessionState::Error;
        }
        self.clear_media();
        let mut g = self.lock();
        g.sent_times.clear();
        g.wake = false;
        g.immediate = false;
        if g.state != SessionState::Error {
            g.state = SessionState::Stopped;
        }
        g.state != SessionState::Error
    }
}

impl Drop for DisplaySession {
    fn drop(&mut self) { let _ = self.stop(Duration::from_secs(2)); }
}

fn secs(d: f64) -> Duration { Duration::from_secs_f64(d.max(0.0)) }

fn run(shared: Arc<Shared>) {
    let mut content_deadline: Option<Instant> = None;
    let mut keepalive_deadline: Option<Instant> = None;
    let mut last_completion: Option<Instant> = None;
    let mut rate_generation = shared.state.lock().unwrap().rate_generation;
    loop {
        let mut g = shared.state.lock().unwrap();
        if g.stop {
            break;
        }
        if g.rate_generation != rate_generation {
            content_deadline = None;
            rate_generation = g.rate_generation;
            if !shared.has_policy {
                keepalive_deadline = None;
            }
        }
        if g.paused {
            let (mut g2, _) = shared.cv.wait_timeout(g, Duration::from_millis(50)).unwrap();
            g2.wake = false;
            continue;
        }
        let queued = g.slot.is_some();
        // A queued frame with no content deadline (first after a rate change) is due now.
        let now = Instant::now();
        let mut deadlines = Vec::with_capacity(2);
        if queued {
            deadlines.push(content_deadline.unwrap_or(now));
        }
        if g.last.is_some()
            && let Some(k) = keepalive_deadline {
                deadlines.push(k);
            }
        let deadline = deadlines.into_iter().min();
        if let Some(deadline) = deadline {
            let wait_started = Instant::now();
            if deadline > wait_started {
                let remaining = deadline - wait_started;
                if remaining >= Duration::from_millis(50) {
                    let (g2, _) = shared.cv.wait_timeout_while(g, remaining, |s| !s.wake && !s.stop).unwrap();
                    g = g2;
                } else {
                    drop(g);
                    std::thread::sleep(remaining); // high-resolution timer for short cadence waits
                    g = shared.state.lock().unwrap();
                }
                g.wake = false;
                if g.stop {
                    break;
                }
                if g.paused {
                    continue;
                }
                if Instant::now() < deadline && !g.immediate {
                    continue;
                }
            }
            g.metrics.hidden_wait_ms = wait_started.elapsed().as_secs_f64() * 1000.0;
        }
        // take the latest slot
        let mut frame: Option<Arc<EncodedFrame>> = None;
        let mut kind = SendKind::Content;
        if let Some(slot) = g.slot.take() {
            g.last_age_ms = slot.put_at.elapsed().as_secs_f64() * 1000.0;
            if slot.immediate {
                g.immediate = false;
            }
            let now = Instant::now();
            if slot.immediate || content_deadline.is_none_or(|d| now >= d) {
                frame = Some(slot.frame);
            } else {
                g.slot = Some(slot);
            }
        }
        if frame.is_none()
            && let (Some(last), Some(k)) = (g.last.clone(), keepalive_deadline)
                && Instant::now() >= k {
                    // Frames are immutable (no transaction counter), so the cached commit resends the same bytes.
                    frame = Some(last);
                    kind = SendKind::Keepalive;
                    g.metrics.refresh_opportunities += 1;
                }
        let Some(frame) = frame else {
            let mut g2 = shared.cv.wait_while(g, |s| !s.wake && !s.stop).unwrap();
            g2.wake = false;
            continue;
        };
        let refresh_interval = g.refresh_interval;
        let keepalive_interval = g.keepalive_interval;
        let queue_age = g.last_age_ms;
        drop(g);

        let wake = Instant::now();
        let target_deadline = match kind { SendKind::Content => content_deadline, SendKind::Keepalive => keepalive_deadline }.unwrap_or(wake);
        let scheduler_latency_ms = wake.saturating_duration_since(target_deadline).as_secs_f64() * 1000.0;
        let t = Instant::now();
        // Re-check pause/stop while holding the sink: pause() closes the device under this lock, and
        // a frame taken just before the pause must not reopen the handle afterwards.
        let result = {
            let mut sink = shared.sink.lock().unwrap();
            let halted = { let g = shared.state.lock().unwrap(); g.paused || g.stop };
            if halted { None } else { let r = sink.send(&frame); Some((r, sink.last_ack_ms())) }
        };
        let Some(result) = result else {
            if kind == SendKind::Content {
                let mut g = shared.state.lock().unwrap();
                if g.slot.is_none() {
                    g.slot = Some(Slot { frame, immediate: true, put_at: Instant::now() });
                }
            }
            continue;
        };
        let completed = Instant::now();
        let mut g = shared.state.lock().unwrap();
        g.metrics.scheduler_latency_ms = scheduler_latency_ms;
        match result {
            (Ok(n), ack_ms) => {
                g.metrics.last_send_ms = (completed - t).as_secs_f64() * 1000.0;
                g.metrics.ack_latency_ms = ack_ms;
                g.metrics.sent += 1;
                g.metrics.bytes += n as u64;
                match kind {
                    SendKind::Content => { g.last = Some(frame); g.metrics.content_sends += 1; }
                    SendKind::Keepalive => g.metrics.keepalive_sends += 1,
                }
                if g.sent_times.len() == 120 {
                    g.sent_times.pop_front();
                }
                g.sent_times.push_back((completed, n));
                let interval_ms = last_completion.map(|l| (completed - l).as_secs_f64() * 1000.0).unwrap_or(0.0);
                last_completion = Some(completed);
                g.metrics.complete_interval_ms = interval_ms;
                if g.timings.len() == 240 {
                    g.timings.pop_front();
                }
                let timing = FrameTiming { kind, transport_ms: g.metrics.last_send_ms, ack_ms, queue_age_ms: queue_age, scheduler_latency_ms, complete_interval_ms: interval_ms };
                g.timings.push_back(timing);
                if g.sent_times.len() > 1 {
                    let span = (g.sent_times.back().unwrap().0 - g.sent_times.front().unwrap().0).as_secs_f64();
                    if span > 0.0 {
                        g.metrics.actual_fps = (g.sent_times.len() - 1) as f64 / span;
                        g.metrics.usb_bytes_per_second = g.sent_times.iter().skip(1).map(|x| x.1 as f64).sum::<f64>() / span;
                    }
                }
                // One absolute cadence owns pacing; never add a full interval after blocking USB completion.
                if kind == SendKind::Content {
                    content_deadline = refresh_interval.map(|r| target_deadline + secs(r));
                }
                keepalive_deadline = keepalive_interval.map(|k| if shared.has_policy { completed + secs(k) } else { target_deadline + secs(k) });
                if let Some(cd) = content_deadline {
                    let late = Instant::now().saturating_duration_since(cd);
                    // Blocking I/O near the cadence is saturation: keep the deadline behind the clock.
                    if late >= Duration::from_millis(1) {
                        g.metrics.scheduler_overruns += 1;
                        g.metrics.overrun_ms += late.as_secs_f64() * 1000.0;
                    }
                }
                g.state = SessionState::Displaying;
            }
            (Err(e), _) => {
                g.metrics.last_error = e;
                g.metrics.errors += 1;
                g.state = SessionState::Error;
                break;
            }
        }
    }
    let mut g = shared.state.lock().unwrap();
    g.metrics.dropped = g.dropped;
    if g.state != SessionState::Error {
        g.state = SessionState::Stopped;
    }
    g.running = false;
}
