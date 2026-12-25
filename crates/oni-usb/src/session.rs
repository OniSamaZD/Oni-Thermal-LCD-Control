use std::collections::VecDeque;
use std::time::Instant;

use oni_protocol::{DeviceSpec, EncodedFrame, Lifecycle, validate, validate_ready};

use crate::UsbError;

/// `live_state.TimeoutPolicy`.
#[derive(Debug, Clone, Copy)]
pub struct Timeouts {
    pub open_ms: u32,
    pub readiness_ms: u32,
    pub transfer_ms: u32,
    pub frame_ack_ms: u32,
    pub close_ms: u32,
}

impl Default for Timeouts {
    fn default() -> Self { Self { open_ms: 2000, readiness_ms: 1000, transfer_ms: 1000, frame_ack_ms: 1000, close_ms: 2000 } }
}

/// An opened device channel. Payloads are protocol payloads: the HID link adds/removes report ID 0.
pub trait Link: Send {
    fn write(&mut self, payload: &[u8], timeout_ms: u32) -> Result<usize, UsbError>;
    fn read(&mut self, len: usize, timeout_ms: u32) -> Result<Vec<u8>, UsbError>;
    /// True when the device has unsolicited input waiting (checked with a 1 ms read on WinUSB).
    /// A timeout means "nothing waiting"; other transport errors are returned.
    fn pending_input(&mut self) -> Result<bool, UsbError>;
    /// Stable identity of the device instance this link was opened on (container + location + path).
    fn generation(&self) -> &str;
    fn close(&mut self);
}

/// Discovers and opens links. Called fresh on every (re)open: no per-frame PnP, no cached bus address.
pub trait LinkFactory: Send {
    /// Names of running apps that would fight over the panel (Thermalright TRCC and its helpers).
    fn conflicts(&self) -> Vec<String>;
    /// Fresh discovery: generation of the single present device, or an error.
    fn discover(&self, spec: &DeviceSpec) -> Result<String, UsbError>;
    fn open(&self, spec: &DeviceSpec, timeouts: &Timeouts) -> Result<Box<dyn Link>, UsbError>;
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct FrameMetric {
    pub frame: u64,
    pub bytes: usize,
    pub reports: usize,
    pub write_ms: f64,
    pub ack_ms: f64,
    pub total_ms: f64,
    pub max_write_ms: f64,
}

/// One validated long-lived device session for arbitrary encoded frames.
pub struct Connection<F: LinkFactory> {
    pub spec: &'static DeviceSpec,
    lifecycle: Lifecycle,
    factory: F,
    timeouts: Timeouts,
    link: Option<Box<dyn Link>>,
    pub frames: u64,
    pub acks: u64,
    pub metrics: VecDeque<FrameMetric>,
    write_budget: u64,
    writes: u64,
}

impl<F: LinkFactory> Connection<F> {
    pub fn new(spec: &'static DeviceSpec, factory: F, timeouts: Timeouts) -> Result<Self, UsbError> {
        let lifecycle = Lifecycle::for_device(spec.id).map_err(|e| UsbError::Safety(e.to_string()))?;
        // same session budget as build_gui_sender: 1 + 3600 s * fps * 4096 writes
        let fps = if spec.frame_ack_required { 6 } else { 12 };
        Ok(Self { spec, lifecycle, factory, timeouts, link: None, frames: 0, acks: 0, metrics: VecDeque::with_capacity(2048), write_budget: 1 + 3600 * fps * 4096, writes: 0 })
    }

    pub fn is_open(&self) -> bool { self.link.is_some() }

    pub fn open(&mut self) -> Result<(), UsbError> {
        if self.link.is_some() {
            return Ok(());
        }
        let conflicts = self.factory.conflicts();
        if !conflicts.is_empty() {
            return Err(UsbError::Safety("Thermalright Control Center or LCD helper is holding a display".into()));
        }
        let generation = self.factory.discover(self.spec)?;
        let mut link = self.factory.open(self.spec, &self.timeouts)?;
        if link.generation() != generation {
            link.close();
            return Err(UsbError::Reenumerated);
        }
        let result = (|| {
            let n = link.write(&self.lifecycle.init, self.timeouts.transfer_ms)?;
            if n != self.lifecycle.init.len() {
                return Err(UsbError::Transport("short initialization write".into()));
            }
            let ready = link.read(self.lifecycle.ready_len, self.timeouts.readiness_ms)?;
            validate_ready(self.spec.id, &ready).map_err(|e| UsbError::Safety(e.to_string()))?;
            if link.pending_input()? {
                return Err(UsbError::Transport("unexpected response before generated frame".into()));
            }
            Ok(())
        })();
        match result {
            Ok(()) => {
                self.writes += 1;
                self.link = Some(link);
                Ok(())
            }
            Err(e) => {
                link.close();
                Err(e)
            }
        }
    }

    /// Send one frame. Any failure closes the handle; the next call reopens and revalidates.
    pub fn send(&mut self, frame: &EncodedFrame) -> Result<usize, UsbError> {
        if frame.device != self.spec.id {
            return Err(UsbError::Safety("encoded frame targets the wrong device".into()));
        }
        let v = validate(frame);
        if !v.valid || !v.padding_zero {
            return Err(UsbError::Safety("generated frame failed protocol validation".into()));
        }
        if self.writes + frame.writes.len() as u64 > self.write_budget {
            return Err(UsbError::Safety("physical session write budget exceeded".into()));
        }
        let result = self.open().and_then(|_| self.send_open(frame));
        if result.is_err() {
            if let Some(mut link) = self.link.take() {
                link.close();
            }
        }
        result
    }

    fn send_open(&mut self, frame: &EncodedFrame) -> Result<usize, UsbError> {
        let link = self.link.as_mut().expect("opened");
        let started = Instant::now();
        let (mut total, mut write_ms, mut max_write) = (0usize, 0f64, 0f64);
        for payload in &frame.writes {
            let t = Instant::now();
            let n = link.write(payload, self.timeouts.transfer_ms)?;
            let ms = t.elapsed().as_secs_f64() * 1000.0;
            write_ms += ms;
            max_write = max_write.max(ms);
            if n != payload.len() {
                return Err(UsbError::Transport("short generated-frame write".into()));
            }
            total += n;
        }
        self.writes += frame.writes.len() as u64;
        let mut ack_ms = 0.0;
        if let Some(expected) = &self.lifecycle.ack {
            let t = Instant::now();
            let ack = link.read(expected.len(), self.timeouts.frame_ack_ms)?;
            ack_ms = t.elapsed().as_secs_f64() * 1000.0;
            if &ack != expected {
                return Err(UsbError::Safety("unexpected generated-frame ACK".into()));
            }
            if link.pending_input()? {
                return Err(UsbError::Transport("duplicate/extra generated-frame response".into()));
            }
            self.acks += 1;
        } else if link.pending_input()? {
            return Err(UsbError::Transport("unexpected response after PID 5302 generated frame".into()));
        }
        self.frames += 1;
        if self.metrics.len() == 2048 {
            self.metrics.pop_front();
        }
        self.metrics.push_back(FrameMetric { frame: self.frames, bytes: total, reports: frame.writes.len(), write_ms, ack_ms, total_ms: started.elapsed().as_secs_f64() * 1000.0, max_write_ms: max_write });
        Ok(total)
    }

    pub fn close(&mut self) {
        if let Some(mut link) = self.link.take() {
            link.close();
        }
    }
}

impl<F: LinkFactory> Drop for Connection<F> {
    fn drop(&mut self) { self.close() }
}
