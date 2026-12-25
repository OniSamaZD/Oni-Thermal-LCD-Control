//! Session edge cases: timeouts, short writes, re-enumeration, conflicts appearing mid-session,
//! errors while checking for unexpected input. Every failure must close the handle and the next
//! frame must reopen from a fresh, validated link (no automatic retry inside one send).
use std::collections::VecDeque;
use std::sync::{Arc, Mutex};

use oni_protocol::*;
use oni_usb::*;

#[derive(Clone, Debug)]
enum Fault { WriteTimeout, ShortWrite, AckTimeout, PendingError, PendingData, BadReady }

#[derive(Default)]
struct World {
    opens: u32,
    closes: u32,
    conflicts: Vec<String>,
    generation_discover: String,
    generation_link: String,
    faults: VecDeque<Fault>,
    write_calls: u32,
}

struct FakeLink { dev: DeviceId, w: Arc<Mutex<World>>, reads: u32, fault: Option<Fault>, generation_id: String }
impl Link for FakeLink {
    fn write(&mut self, p: &[u8], _: u32) -> Result<usize, UsbError> {
        self.w.lock().unwrap().write_calls += 1;
        match self.fault {
            Some(Fault::WriteTimeout) if self.reads > 0 => Err(UsbError::Timeout("write".into())),
            Some(Fault::ShortWrite) if self.reads > 0 => Ok(p.len() - 1),
            _ => Ok(p.len()),
        }
    }
    fn read(&mut self, len: usize, _: u32) -> Result<Vec<u8>, UsbError> {
        self.reads += 1;
        if self.reads == 1 {
            let mut r = vec![0u8; len];
            if self.dev == PID_5408 { r[0] = 3; r[1] = 0xFF; r[24..26].copy_from_slice(&1920u16.to_le_bytes()); r[28..30].copy_from_slice(&480u16.to_le_bytes()); r[44] = 18; }
            else { r[..8].copy_from_slice(&[0xDA, 0xDB, 0xDC, 0xDD, 1, 0x80, 0, 0]); r[20..27].copy_from_slice(b"AP4S122"); }
            if matches!(self.fault, Some(Fault::BadReady)) { r[0] ^= 1; }
            return Ok(r);
        }
        if matches!(self.fault, Some(Fault::AckTimeout)) { return Err(UsbError::Timeout("ack".into())); }
        let mut ack = vec![0u8; 512]; ack[0] = 3; ack[1] = 0xFF; ack[8] = 1;
        Ok(ack)
    }
    fn pending_input(&mut self) -> Result<bool, UsbError> {
        if self.reads < 2 { return Ok(false); }
        match self.fault { Some(Fault::PendingError) => Err(UsbError::Disconnected("read".into())), Some(Fault::PendingData) => Ok(true), _ => Ok(false) }
    }
    fn generation(&self) -> &str { &self.generation_id }
    fn close(&mut self) { self.w.lock().unwrap().closes += 1 }
}

struct Factory(Arc<Mutex<World>>);
impl LinkFactory for Factory {
    fn conflicts(&self) -> Vec<String> { self.0.lock().unwrap().conflicts.clone() }
    fn discover(&self, _: &DeviceSpec) -> Result<String, UsbError> { Ok(self.0.lock().unwrap().generation_discover.clone()) }
    fn open(&self, spec: &DeviceSpec, _: &Timeouts) -> Result<Box<dyn Link>, UsbError> {
        let mut w = self.0.lock().unwrap();
        w.opens += 1;
        let fault = w.faults.pop_front();
        Ok(Box::new(FakeLink { dev: spec.id, w: self.0.clone(), reads: 0, fault, generation_id: w.generation_link.clone() }))
    }
}

fn world(faults: &[Fault]) -> Arc<Mutex<World>> {
    Arc::new(Mutex::new(World { generation_discover: "g".into(), generation_link: "g".into(), faults: faults.iter().cloned().collect(), ..Default::default() }))
}

fn frame(dev: DeviceId) -> EncodedFrame {
    let name = format!("{}/../oni-protocol/tests/fixtures/{}.jpg", env!("CARGO_MANIFEST_DIR"), if dev == PID_5408 { "p5408_a" } else { "p5302_a" });
    encode(dev, &std::fs::read(name).unwrap()).unwrap()
}

fn conn(dev: DeviceId, w: &Arc<Mutex<World>>) -> Connection<Factory> { Connection::new(DeviceSpec::get(dev).unwrap(), Factory(w.clone()), Timeouts::default()).unwrap() }

#[test]
fn each_fault_closes_and_next_frame_reopens() {
    for (dev, fault) in [(PID_5408, Fault::WriteTimeout), (PID_5302, Fault::WriteTimeout), (PID_5408, Fault::ShortWrite), (PID_5302, Fault::ShortWrite),
                         (PID_5408, Fault::AckTimeout), (PID_5408, Fault::PendingError), (PID_5408, Fault::PendingData), (PID_5408, Fault::BadReady), (PID_5302, Fault::BadReady)] {
        let w = world(std::slice::from_ref(&fault));
        let mut c = conn(dev, &w);
        let f = frame(dev);
        let first = c.send(&f);
        assert!(first.is_err(), "{dev} {fault:?} must fail");
        assert!(!c.is_open(), "{dev} {fault:?} must close");
        assert_eq!(w.lock().unwrap().closes, 1, "{dev} {fault:?} closes once");
        assert!(c.send(&f).is_ok(), "{dev} {fault:?} recovers on next frame");
        assert_eq!(w.lock().unwrap().opens, 2, "{dev} {fault:?} exactly one reopen, no internal retry");
    }
}

#[test]
fn short_write_is_reported_as_transport_error() {
    let w = world(&[Fault::ShortWrite]);
    let mut c = conn(PID_5408, &w);
    assert!(matches!(c.send(&frame(PID_5408)), Err(UsbError::Transport(m)) if m.contains("short")));
}

#[test]
fn reenumerated_device_is_refused() {
    let w = world(&[]);
    w.lock().unwrap().generation_link = "other".into();
    let mut c = conn(PID_5302, &w);
    assert_eq!(c.send(&frame(PID_5302)), Err(UsbError::Reenumerated));
    assert!(!c.is_open());
    assert_eq!(w.lock().unwrap().closes, 1);
}

#[test]
fn conflict_appearing_mid_session_blocks_the_next_reopen() {
    let w = world(&[Fault::AckTimeout]);
    let mut c = conn(PID_5408, &w);
    let f = frame(PID_5408);
    assert!(c.send(&f).is_err());
    w.lock().unwrap().conflicts = vec!["TRCC.exe (42)".into()];
    assert!(matches!(c.send(&f), Err(UsbError::Safety(_))));
    assert_eq!(w.lock().unwrap().opens, 1, "never opens while TRCC holds the panel");
    w.lock().unwrap().conflicts.clear();
    assert!(c.send(&f).is_ok());
}

#[test]
fn healthy_session_does_not_reopen_and_counts() {
    let w = world(&[]);
    let mut c = conn(PID_5408, &w);
    let f = frame(PID_5408);
    for _ in 0..25 { c.send(&f).unwrap(); }
    let st = w.lock().unwrap();
    assert_eq!((st.opens, st.closes, c.frames, c.acks), (1, 0, 25, 25));
    assert_eq!(st.write_calls as usize, 1 + 25 * f.writes.len());
    assert_eq!(c.metrics.len(), 25);
}

#[test]
fn validation_failures_do_not_touch_the_device() {
    let w = world(&[]);
    let mut c = conn(PID_5408, &w);
    let mut f = frame(PID_5408);
    f.writes[0][20] ^= 0x40;
    assert!(matches!(c.send(&f), Err(UsbError::Safety(_))));
    assert_eq!(w.lock().unwrap().opens, 0);
}
