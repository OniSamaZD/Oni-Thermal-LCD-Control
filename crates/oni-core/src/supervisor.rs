//! `supervisor.py`: readiness / reconnect coordinator. Polls `discover` every `interval`; connects
//! when the device appears and disconnects when it goes away. Errors are recorded, never fatal.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ConnectionState {
    Disconnected,
    Connecting,
    Connected,
    Error,
}

#[derive(Debug, Clone, Default)]
pub struct SupervisorMetrics {
    pub discoveries: u64,
    pub connects: u64,
    pub disconnects: u64,
    pub last_error: String,
}

type Discover = Box<dyn FnMut() -> Result<bool, String> + Send>;
type Action = Box<dyn FnMut() -> Result<(), String> + Send>;

struct Inner {
    state: ConnectionState,
    metrics: SupervisorMetrics,
    discover: Discover,
    connect: Action,
    disconnect: Action,
}

pub struct DeviceSupervisor {
    inner: Arc<Mutex<Inner>>,
    stop: Arc<AtomicBool>,
    interval: Duration,
    thread: Option<std::thread::JoinHandle<()>>,
}

impl DeviceSupervisor {
    pub fn new(discover: Discover, connect: Action, disconnect: Action, interval: Duration) -> Self {
        let interval = interval.max(Duration::from_millis(10)); // a zero interval would spin
        Self { inner: Arc::new(Mutex::new(Inner { state: ConnectionState::Disconnected, metrics: SupervisorMetrics::default(), discover, connect, disconnect })), stop: Arc::new(AtomicBool::new(false)), interval, thread: None }
    }

    pub fn state(&self) -> ConnectionState { self.inner.lock().unwrap().state }
    pub fn metrics(&self) -> SupervisorMetrics { self.inner.lock().unwrap().metrics.clone() }

    /// One supervision step (also used by the thread).
    pub fn tick(&self) { Self::step(&self.inner) }

    fn step(inner: &Mutex<Inner>) {
        let mut g = inner.lock().unwrap();
        let r = (g.discover)();
        match r {
            Ok(present) => {
                g.metrics.discoveries += 1;
                if present && g.state != ConnectionState::Connected {
                    g.state = ConnectionState::Connecting;
                    match (g.connect)() {
                        Ok(()) => { g.metrics.connects += 1; g.state = ConnectionState::Connected; }
                        Err(e) => { g.metrics.last_error = e; g.state = ConnectionState::Error; }
                    }
                } else if !present && g.state == ConnectionState::Connected {
                    match (g.disconnect)() {
                        Ok(()) => { g.metrics.disconnects += 1; g.state = ConnectionState::Disconnected; }
                        Err(e) => { g.metrics.last_error = e; g.state = ConnectionState::Error; }
                    }
                }
            }
            Err(e) => { g.metrics.last_error = e; g.state = ConnectionState::Error; }
        }
    }

    pub fn start(&mut self) {
        if self.thread.as_ref().is_some_and(|t| !t.is_finished()) {
            return;
        }
        self.stop.store(false, Ordering::SeqCst);
        let (inner, stop, interval) = (self.inner.clone(), self.stop.clone(), self.interval);
        self.thread = Some(std::thread::Builder::new().name("device-supervisor".into()).spawn(move || {
            loop {
                let mut slept = Duration::ZERO;
                while slept < interval {
                    if stop.load(Ordering::SeqCst) { return; }
                    let step = Duration::from_millis(50).min(interval - slept);
                    std::thread::sleep(step);
                    slept += step;
                }
                Self::step(&inner);
            }
        }).expect("spawn supervisor"));
    }

    pub fn stop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(t) = self.thread.take() {
            let _ = t.join();
        }
        let mut g = self.inner.lock().unwrap();
        if g.state == ConnectionState::Connected {
            let _ = (g.disconnect)();
            g.metrics.disconnects += 1;
        }
        g.state = ConnectionState::Disconnected;
    }
}

impl Drop for DeviceSupervisor {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(t) = self.thread.take() {
            let _ = t.join();
        }
    }
}
