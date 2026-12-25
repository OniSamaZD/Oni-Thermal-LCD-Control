//! Session state machine against a scripted fake device (no hardware).
use std::sync::{Arc, Mutex};

use oni_protocol::*;
use oni_usb::*;

#[derive(Default)]
struct Script {
    opens: u32,
    writes: Vec<usize>,
    bad_ack_once: bool,
    pending_after_ready: bool,
    conflicts: Vec<String>,
    closed: u32,
}

struct FakeLink { dev: DeviceId, s: Arc<Mutex<Script>>, reads: u32 }
impl Link for FakeLink {
    fn write(&mut self, p: &[u8], _: u32) -> Result<usize, UsbError> { self.s.lock().unwrap().writes.push(p.len()); Ok(p.len()) }
    fn read(&mut self, len: usize, _: u32) -> Result<Vec<u8>, UsbError> {
        self.reads += 1;
        let mut s = self.s.lock().unwrap();
        if self.reads == 1 {
            // readiness
            let mut r = vec![0u8; len];
            if self.dev == PID_5408 { r[0] = 3; r[1] = 0xFF; r[24..26].copy_from_slice(&1920u16.to_le_bytes()); r[28..30].copy_from_slice(&480u16.to_le_bytes()); r[44] = 18; }
            else { r[..8].copy_from_slice(&[0xDA, 0xDB, 0xDC, 0xDD, 1, 0x80, 0, 0]); r[20..27].copy_from_slice(b"AP4S122"); }
            return Ok(r);
        }
        let mut ack = vec![0u8; 512]; ack[0] = 3; ack[1] = 0xFF; ack[8] = 1;
        if s.bad_ack_once { s.bad_ack_once = false; ack[8] = 2; }
        Ok(ack)
    }
    fn pending_input(&mut self) -> Result<bool, UsbError> { let s = self.s.lock().unwrap(); Ok(self.reads == 1 && s.pending_after_ready) }
    fn generation(&self) -> &str { "gen-1" }
    fn close(&mut self) { self.s.lock().unwrap().closed += 1 }
}

struct FakeFactory(Arc<Mutex<Script>>);
impl LinkFactory for FakeFactory {
    fn conflicts(&self) -> Vec<String> { self.0.lock().unwrap().conflicts.clone() }
    fn discover(&self, _: &DeviceSpec) -> Result<String, UsbError> { Ok("gen-1".into()) }
    fn open(&self, spec: &DeviceSpec, _: &Timeouts) -> Result<Box<dyn Link>, UsbError> {
        self.0.lock().unwrap().opens += 1;
        Ok(Box::new(FakeLink { dev: spec.id, s: self.0.clone(), reads: 0 }))
    }
}

fn frame(dev: DeviceId) -> EncodedFrame {
    let name = format!("{}/../oni-protocol/tests/fixtures/{}.jpg", env!("CARGO_MANIFEST_DIR"), if dev == PID_5408 { "p5408_a" } else { "p5302_a" });
    encode(dev, &std::fs::read(name).unwrap()).unwrap()
}

#[test]
fn pid5408_open_send_ack() {
    let s = Arc::new(Mutex::new(Script::default()));
    let mut c = Connection::new(DeviceSpec::get(PID_5408).unwrap(), FakeFactory(s.clone()), Timeouts::default()).unwrap();
    let f = frame(PID_5408);
    assert_eq!(c.send(&f).unwrap(), f.total_bytes());
    assert_eq!(c.send(&f).unwrap(), f.total_bytes());
    let st = s.lock().unwrap();
    assert_eq!(st.opens, 1);
    assert_eq!(st.writes[0], 2048, "init first");
    assert!(st.writes[1..].iter().all(|&n| n == 4096));
    assert_eq!((c.frames, c.acks), (2, 2));
}

#[test]
fn bad_ack_fails_closed_then_reopens() {
    let s = Arc::new(Mutex::new(Script { bad_ack_once: true, ..Default::default() }));
    let mut c = Connection::new(DeviceSpec::get(PID_5408).unwrap(), FakeFactory(s.clone()), Timeouts::default()).unwrap();
    let f = frame(PID_5408);
    assert!(matches!(c.send(&f), Err(UsbError::Safety(_))));
    assert!(!c.is_open());
    assert!(c.send(&f).is_ok());
    assert_eq!(s.lock().unwrap().opens, 2);
}

#[test]
fn pid5302_reports_and_no_ack() {
    let s = Arc::new(Mutex::new(Script::default()));
    let mut c = Connection::new(DeviceSpec::get(PID_5302).unwrap(), FakeFactory(s.clone()), Timeouts::default()).unwrap();
    let f = frame(PID_5302);
    c.send(&f).unwrap();
    let st = s.lock().unwrap();
    assert!(st.writes.iter().all(|&n| n == 512));
    assert_eq!(st.writes.len(), 1 + f.writes.len());
    assert_eq!(c.acks, 0);
}

#[test]
fn refuses_conflicts_wrong_device_and_tampered_frames() {
    let s = Arc::new(Mutex::new(Script { conflicts: vec!["TRCC.exe".into()], ..Default::default() }));
    let mut c = Connection::new(DeviceSpec::get(PID_5302).unwrap(), FakeFactory(s.clone()), Timeouts::default()).unwrap();
    assert!(matches!(c.send(&frame(PID_5302)), Err(UsbError::Safety(_))));
    assert_eq!(s.lock().unwrap().opens, 0);
    s.lock().unwrap().conflicts.clear();
    assert!(matches!(c.send(&frame(PID_5408)), Err(UsbError::Safety(_))));
    let mut f = frame(PID_5302);
    f.writes[2][50] ^= 1;
    assert!(matches!(c.send(&f), Err(UsbError::Safety(_))));
}

#[test]
fn unexpected_input_after_ready_aborts_open() {
    let s = Arc::new(Mutex::new(Script { pending_after_ready: true, ..Default::default() }));
    let mut c = Connection::new(DeviceSpec::get(PID_5408).unwrap(), FakeFactory(s.clone()), Timeouts::default()).unwrap();
    assert!(c.send(&frame(PID_5408)).is_err());
    assert_eq!(s.lock().unwrap().closed, 1);
}
