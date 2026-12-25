//! Decoders must never panic on hostile shared-memory contents (bogus sizes, offsets, counts).
use oni_sensors::decode::*;
use proptest::prelude::*;

fn with_header(magic: &[u8], fields: &[u32], body: &[u8]) -> Vec<u8> {
    let mut d = magic.to_vec();
    for f in fields {
        d.extend_from_slice(&f.to_le_bytes());
    }
    d.extend_from_slice(body);
    d
}

/// Small numbers, boundary numbers and huge numbers for offsets/sizes/counts.
fn field() -> impl Strategy<Value = u32> {
    prop_oneof![0u32..2048, Just(u32::MAX), Just(u32::MAX / 2), Just(264), Just(300), Just(316), Just(1304), Just(284), any::<u32>()]
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 3000, .. ProptestConfig::default() })]

    #[test]
    fn hwinfo_never_panics(fields in proptest::collection::vec(field(), 10), body in proptest::collection::vec(any::<u8>(), 0..6000)) {
        let _ = hwinfo(&with_header(b"HWiS", &fields, &body));
    }

    #[test]
    fn afterburner_never_panics(fields in proptest::collection::vec(field(), 4), body in proptest::collection::vec(any::<u8>(), 0..6000)) {
        let _ = afterburner(&with_header(b"MHAM", &fields, &body));
    }

    #[test]
    fn rtss_never_panics(fields in proptest::collection::vec(field(), 4), body in proptest::collection::vec(any::<u8>(), 0..6000)) {
        let _ = rtss(&with_header(b"RTSS", &fields, &body));
    }

    #[test]
    fn core_temp_never_panics(body in proptest::collection::vec(any::<u8>(), 0..CORE_TEMP_SIZE + 64), cores in 0u32..300, cpus in 0u32..200) {
        let mut d = body;
        if d.len() >= 1544 {
            d[1536..1540].copy_from_slice(&cores.to_le_bytes());
            d[1540..1544].copy_from_slice(&cpus.to_le_bytes());
        }
        let _ = core_temp(&d);
    }

    #[test]
    fn aida64_and_strings_never_panic(text in ".{0,400}", raw in proptest::collection::vec(any::<u8>(), 0..300)) {
        let _ = aida64(&text);
        let _ = aida64(&format!("<sys><value id=\"x\">{text}</value>"));
        let _ = cstring(&raw);
        let _ = canonical(&text, &text);
    }
}

#[test]
fn hwinfo_valid_layout_with_lying_counts_is_rejected_not_read_out_of_bounds() {
    // header claims 1 000 000 readings of 316 bytes inside a 4 KiB snapshot
    let d = with_header(b"HWiS", &[2, 0, 0, 0, 44, 264, 1, 308, 316, 1_000_000], &[0u8; 4096]);
    assert!(hwinfo(&d).is_err());
    // offset + size * count overflowing usize arithmetic
    let d = with_header(b"HWiS", &[2, 0, 0, 0, 44, 264, 1, u32::MAX, u32::MAX, u32::MAX], &[0u8; 1024]);
    assert!(hwinfo(&d).is_err());
}
