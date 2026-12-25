//! Property tests for the encoders/validators and a Python cross-check on synthetic JPEG streams
//! whose lengths sit on every framing boundary (multiples of 496 and 512).
use oni_protocol::*;
use proptest::prelude::*;
use sha2::{Digest, Sha256};

/// Same deterministic generator as the Python side (tests/fixtures/synthetic_golden.json).
struct Lcg(u64);
impl Lcg {
    fn new(seed: u64) -> Self { Self(seed * 7919 + 1) }
    fn byte(&mut self) -> u8 { self.0 = (self.0.wrapping_mul(1103515245).wrapping_add(12345)) & 0x7fff_ffff; (self.0 % 255) as u8 }
}

/// SOI + SOF0 (dims) + COM filler + EOI, exactly `len` bytes (len >= 25). Filler bytes are never 0xFF.
fn synth(w: u16, h: u16, len: usize, seed: u64) -> Vec<u8> {
    let mut out = vec![0xFF, 0xD8, 0xFF, 0xC0, 0x00, 0x11, 0x08];
    out.extend_from_slice(&h.to_be_bytes());
    out.extend_from_slice(&w.to_be_bytes());
    out.extend_from_slice(&[0x03, 0x01, 0x22, 0x00, 0x02, 0x11, 0x01, 0x03, 0x11, 0x01]);
    let mut rest = len as i64 - out.len() as i64 - 2;
    let mut r = Lcg::new(seed);
    while rest > 0 {
        if rest < 6 {
            for _ in 0..rest { out.push(r.byte()); }
            break;
        }
        let n = (rest.min(65535 + 2) - 4) as usize;
        out.extend_from_slice(&[0xFF, 0xFE]);
        out.extend_from_slice(&((n + 2) as u16).to_be_bytes());
        for _ in 0..n { out.push(r.byte()); }
        rest -= n as i64 + 4;
    }
    out.extend_from_slice(&[0xFF, 0xD9]);
    assert_eq!(out.len(), len);
    out
}

/// Like `synth`, but segment length fields never contain 0xFF, so no false FF D9 marker can appear
/// (a real JPEG with an APPn of length 0xFFD9 would trip the 5302 EOI scan in Python and Rust alike).
fn synth_safe(w: u16, h: u16, len: usize, seed: u64) -> Vec<u8> {
    let mut out = vec![0xFF, 0xD8, 0xFF, 0xC0, 0x00, 0x11, 0x08];
    out.extend_from_slice(&h.to_be_bytes());
    out.extend_from_slice(&w.to_be_bytes());
    out.extend_from_slice(&[0x03, 0x01, 0x22, 0x00, 0x02, 0x11, 0x01, 0x03, 0x11, 0x01]);
    let mut rest = len as i64 - out.len() as i64 - 2;
    let mut r = Lcg::new(seed);
    while rest > 0 {
        if rest < 6 {
            for _ in 0..rest { out.push(r.byte()); }
            break;
        }
        let mut n = (rest.min(60_000) - 4) as usize;
        if (n + 2) & 0xFF == 0xFF && n > 2 { n -= 1; }
        out.extend_from_slice(&[0xFF, 0xFE]);
        out.extend_from_slice(&((n + 2) as u16).to_be_bytes());
        for _ in 0..n { out.push(r.byte()); }
        rest -= n as i64 + 4;
    }
    out.extend_from_slice(&[0xFF, 0xD9]);
    assert_eq!(out.len(), len);
    out
}

fn device_dims(dev: DeviceId) -> (u16, u16) { if dev == PID_5408 { (1920, 462) } else { (1280, 480) } }

#[test]
fn synthetic_boundaries_match_python() {
    let rows: serde_json::Value = serde_json::from_str(include_str!("fixtures/synthetic_golden.json")).unwrap();
    for r in rows.as_array().unwrap() {
        let dev = if r["device"] == "5408" { PID_5408 } else { PID_5302 };
        let (w, h) = device_dims(dev);
        let len = r["len"].as_u64().unwrap() as usize;
        let f = encode(dev, &synth(w, h, len, r["seed"].as_u64().unwrap())).unwrap();
        assert_eq!(f.writes.len() as u64, r["writes"].as_u64().unwrap(), "{dev} len {len}");
        assert_eq!(f.writes.last().unwrap().len() as u64, r["last"].as_u64().unwrap(), "{dev} len {len} last");
        assert_eq!(hex::encode(Sha256::digest(f.writes.concat())), r["sha256"].as_str().unwrap(), "{dev} len {len} bytes");
        let v = validate(&f);
        assert!(v.valid && v.padding_zero, "{dev} len {len}");
    }
}

fn arb_device() -> impl Strategy<Value = DeviceId> { prop_oneof![Just(PID_5408), Just(PID_5302)] }

fn arb_len() -> impl Strategy<Value = usize> {
    prop_oneof![
        30usize..200_000,
        (1usize..400).prop_map(|k| k * 496),
        (1usize..400).prop_flat_map(|k| (-2i64..3).prop_map(move |d| (k * 496) as i64 + d)).prop_filter_map("min len", |n| (n >= 30).then_some(n as usize)),
        (2usize..400).prop_flat_map(|k| (-2i64..3).prop_map(move |d| (k * 512) as i64 - 20 + d)).prop_filter_map("min len", |n| (n >= 30).then_some(n as usize)),
    ]
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 160, ..ProptestConfig::default() })]

    #[test]
    fn encode_validate_roundtrip(dev in arb_device(), len in arb_len(), seed in 0u64..1000) {
        let (w, h) = device_dims(dev);
        let jpeg = synth_safe(w, h, len, seed);
        let f = encode(dev, &jpeg).unwrap();
        let v = validate(&f);
        prop_assert!(v.valid && v.padding_zero);
        prop_assert_eq!(jpeg_payload(&f), jpeg.clone());
        prop_assert_eq!(f.jpeg_length, len);
        if dev == PID_5408 {
            let chunks = len / 496 + 1;
            let subpackets = chunks.div_ceil(4) * 4;
            prop_assert_eq!(f.total_bytes(), subpackets * 512);
            prop_assert!(f.writes[..f.writes.len() - 1].iter().all(|w| w.len() == 4096));
            prop_assert!(matches!(f.writes.last().unwrap().len(), 2048 | 4096));
        } else {
            prop_assert_eq!(f.writes.len(), (20 + len).div_ceil(512));
            prop_assert!(f.writes.iter().all(|w| w.len() == 512));
        }
    }

    #[test]
    fn any_single_byte_change_is_rejected(dev in arb_device(), len in arb_len(), seed in 0u64..1000, pick in any::<u64>(), xor in 1u8..=255) {
        let (w, h) = device_dims(dev);
        let mut f = encode(dev, &synth_safe(w, h, len, seed)).unwrap();
        let total = f.total_bytes();
        let mut at = (pick as usize) % total;
        let wi = f.writes.iter().position(|wr| { if at < wr.len() { true } else { at -= wr.len(); false } }).unwrap();
        f.writes[wi][at] ^= xor;
        let v = validate(&f);
        prop_assert!(!(v.valid && v.padding_zero), "change at write {} byte {} accepted", wi, at);
    }

    #[test]
    fn truncated_frames_are_rejected(dev in arb_device(), len in arb_len(), seed in 0u64..1000) {
        let (w, h) = device_dims(dev);
        let mut f = encode(dev, &synth_safe(w, h, len, seed)).unwrap();
        prop_assume!(f.writes.len() > 1);
        f.writes.pop();
        prop_assert!(!validate(&f).valid);
    }

    #[test]
    fn wrong_dimensions_are_refused(dev in arb_device(), len in 30usize..5000, seed in 0u64..100) {
        let (w, h) = device_dims(dev);
        let jpeg = synth_safe(w, h + 1, len, seed);
        prop_assert!(matches!(encode(dev, &jpeg), Err(ProtocolError::WrongDimensions(..))));
    }

    #[test]
    fn jpeg_dimensions_never_panics(data in proptest::collection::vec(any::<u8>(), 0..300)) {
        let mut d = vec![0xFF, 0xD8];
        d.extend(data);
        let _ = jpeg_dimensions(&d);
        let _ = encode(PID_5302, &d);
        let _ = encode(PID_5408, &d);
    }
}
