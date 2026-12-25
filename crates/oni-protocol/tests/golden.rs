//! Frames must be byte-identical to the Python encoder (fixtures from encoder.py, see golden.json).
use oni_protocol::*;
use sha2::{Digest, Sha256};

fn fixture(name: &str) -> Vec<u8> { std::fs::read(format!("{}/tests/fixtures/{name}.jpg", env!("CARGO_MANIFEST_DIR"))).unwrap() }

#[test]
fn frames_match_python_byte_for_byte() {
    let golden: serde_json::Value = serde_json::from_str(include_str!("fixtures/golden.json")).unwrap();
    for (name, want) in golden.as_object().unwrap() {
        let device = if name.starts_with("p5408") { PID_5408 } else { PID_5302 };
        let jpeg = fixture(name);
        let frame = encode(device, &jpeg).unwrap();
        assert_eq!(frame.writes.len() as u64, want["writes"].as_u64().unwrap(), "{name} writes");
        assert_eq!(frame.total_bytes() as u64, want["total"].as_u64().unwrap(), "{name} total");
        assert_eq!(hex::encode(Sha256::digest(frame.writes.concat())), want["sha256"].as_str().unwrap(), "{name} bytes");
        let v = validate(&frame);
        assert!(v.valid && v.padding_zero, "{name} validation");
        assert_eq!(jpeg_payload(&frame), jpeg, "{name} payload round trip");
    }
}

#[test]
fn zero_length_final_chunk_when_divisible() {
    let jpeg = fixture("p5408_div");
    assert_eq!(jpeg.len() % 496, 0);
    let f = encode_5408(&jpeg).unwrap();
    let blocks: Vec<&[u8]> = f.writes.iter().flat_map(|w| w.chunks(512)).filter(|b| b[..2] == [1, 0xFF]).collect();
    assert_eq!(blocks.len(), jpeg.len() / 496 + 1);
    assert_eq!(u16::from_le_bytes([blocks.last().unwrap()[6], blocks.last().unwrap()[7]]), 0);
}

#[test]
fn rejects_wrong_size_and_tampering() {
    assert_eq!(encode_5408(&fixture("p5302_a")), Err(ProtocolError::WrongDimensions(1920, 462)));
    assert_eq!(encode_5302(b"not a jpeg"), Err(ProtocolError::NotAJpeg));
    let mut f = encode_5302(&fixture("p5302_a")).unwrap();
    f.writes[3][100] ^= 0xFF;
    assert!(!validate(&f).valid);
    let mut g = encode_5408(&fixture("p5408_a")).unwrap();
    let last = g.writes.len() - 1;
    *g.writes[last].last_mut().unwrap() = 1; // non-zero padding
    assert!(!validate(&g).padding_zero);
}

#[test]
fn lifecycle_and_readiness() {
    let l = Lifecycle::for_device(PID_5408).unwrap();
    assert_eq!((l.init.len(), &l.init[..2], l.init[8], l.ready_len), (2048, &[2u8, 0xFF][..], 1, 512));
    assert_eq!(&l.ack.as_ref().unwrap()[..9], &[3, 0xFF, 0, 0, 0, 0, 0, 0, 1]);
    let mut ready = vec![0u8; 512];
    ready[0] = 3; ready[1] = 0xFF; ready[24..26].copy_from_slice(&1920u16.to_le_bytes()); ready[28..30].copy_from_slice(&480u16.to_le_bytes()); ready[44] = 18;
    assert!(validate_ready(PID_5408, &ready).is_ok());
    ready[44] = 0;
    assert!(validate_ready(PID_5408, &ready).is_err());
    let l2 = Lifecycle::for_device(PID_5302).unwrap();
    assert_eq!((l2.init.len(), l2.init[12], l2.ready_len, l2.ack.is_none()), (512, 1, 36, true));
    let mut r2 = vec![0u8; 36];
    r2[..8].copy_from_slice(&[0xDA, 0xDB, 0xDC, 0xDD, 1, 0x80, 0, 0]); r2[20..27].copy_from_slice(b"AP4S122");
    assert!(validate_ready(PID_5302, &r2).is_ok());
}
