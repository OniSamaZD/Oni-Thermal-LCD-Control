use sha2::{Digest, Sha256};

use crate::{DeviceId, PID_5302, PID_5408, ProtocolError, jpeg_dimensions};

/// One encoded frame: the exact host writes for one JPEG.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EncodedFrame {
    pub device: DeviceId,
    pub dimensions: (u32, u32),
    pub jpeg_length: usize,
    pub jpeg_sha256: [u8; 32],
    pub writes: Vec<Vec<u8>>,
    pub protocol_profile: &'static str,
}

impl EncodedFrame {
    pub fn total_bytes(&self) -> usize { self.writes.iter().map(Vec::len).sum() }
}

fn check_jpeg(jpeg: &[u8], dims: (u32, u32)) -> Result<(), ProtocolError> {
    if !jpeg.starts_with(&[0xFF, 0xD8]) || !jpeg.ends_with(&[0xFF, 0xD9]) {
        return Err(ProtocolError::NotAJpeg);
    }
    if jpeg_dimensions(jpeg) != Some(dims) {
        return Err(ProtocolError::WrongDimensions(dims.0, dims.1));
    }
    Ok(())
}

fn sha(data: &[u8]) -> [u8; 32] { Sha256::digest(data).into() }

/// PID 5408, profile "vendor-chunk-count-v1": 512-byte sub-packets (16-byte header + 496 body),
/// chunk count = len/496 + 1 (a zero-length final chunk when divisible), padded to a multiple of
/// four sub-packets, sent as 4096-byte writes.
pub fn encode_5408(jpeg: &[u8]) -> Result<EncodedFrame, ProtocolError> {
    check_jpeg(jpeg, (1920, 462))?;
    let chunk_count = jpeg.len() / 496 + 1;
    let padded = chunk_count.div_ceil(4) * 4;
    let mut stream = vec![0u8; padded * 512];
    for index in 0..chunk_count {
        let start = (index * 496).min(jpeg.len());
        let end = ((index + 1) * 496).min(jpeg.len());
        let body = &jpeg[start..end];
        let p = &mut stream[index * 512..(index + 1) * 512];
        p[0] = 0x01;
        p[1] = 0xFF;
        p[2..6].copy_from_slice(&(jpeg.len() as u32).to_le_bytes());
        p[6..8].copy_from_slice(&(body.len() as u16).to_le_bytes());
        p[8] = 0x01;
        p[9..11].copy_from_slice(&(chunk_count as u16).to_le_bytes());
        p[11..13].copy_from_slice(&(index as u16).to_le_bytes());
        // p[13..16] stay zero
        p[16..16 + body.len()].copy_from_slice(body);
    }
    let writes = stream.chunks(4096).map(<[u8]>::to_vec).collect();
    Ok(EncodedFrame { device: PID_5408, dimensions: (1920, 462), jpeg_length: jpeg.len(), jpeg_sha256: sha(jpeg), writes, protocol_profile: "vendor-chunk-count-v1" })
}

/// PID 5302, command 2: 20-byte header then the JPEG, split into zero-padded 512-byte reports.
pub fn encode_5302(jpeg: &[u8]) -> Result<EncodedFrame, ProtocolError> {
    check_jpeg(jpeg, (1280, 480))?;
    let mut stream = Vec::with_capacity(20 + jpeg.len() + 512);
    stream.extend_from_slice(&[0xDA, 0xDB, 0xDC, 0xDD]);
    stream.extend_from_slice(&2u32.to_le_bytes());
    stream.extend_from_slice(&1280u16.to_le_bytes());
    stream.extend_from_slice(&480u16.to_le_bytes());
    stream.extend_from_slice(&2u32.to_le_bytes());
    stream.extend_from_slice(&(jpeg.len() as u32).to_le_bytes());
    stream.extend_from_slice(jpeg);
    let writes = stream.chunks(512).map(|c| { let mut v = c.to_vec(); v.resize(512, 0); v }).collect();
    Ok(EncodedFrame { device: PID_5302, dimensions: (1280, 480), jpeg_length: jpeg.len(), jpeg_sha256: sha(jpeg), writes, protocol_profile: "pid5302-command2" })
}

pub fn encode(device: DeviceId, jpeg: &[u8]) -> Result<EncodedFrame, ProtocolError> {
    match device {
        d if d == PID_5408 => encode_5408(jpeg),
        d if d == PID_5302 => encode_5302(jpeg),
        d => Err(ProtocolError::UnsupportedDevice(d.to_string())),
    }
}

/// Recover the JPEG bytes from a frame (`encoder.jpeg_payload`).
pub fn jpeg_payload(frame: &EncodedFrame) -> Vec<u8> {
    if frame.device == PID_5408 {
        let mut out = Vec::with_capacity(frame.jpeg_length);
        for w in &frame.writes {
            for block in w.chunks(512) {
                if block.len() >= 16 && block[..2] == [0x01, 0xFF] {
                    let n = u16::from_le_bytes([block[6], block[7]]) as usize;
                    out.extend_from_slice(&block[16..16 + n]);
                }
            }
        }
        out
    } else {
        let stream: Vec<u8> = frame.writes.concat();
        stream[20..20 + frame.jpeg_length].to_vec()
    }
}

/// Result of the pre-send protocol check. A frame is sent only when `valid && padding_zero`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Validation {
    pub valid: bool,
    pub padding_zero: bool,
}

/// Independent re-validation before every send (`validate_5408` / `validate_5302`).
pub fn validate(frame: &EncodedFrame) -> Validation {
    if frame.device == PID_5408 { validate_5408(frame) } else if frame.device == PID_5302 { validate_5302(frame) } else { Validation { valid: false, padding_zero: false } }
}

fn validate_5408(f: &EncodedFrame) -> Validation {
    let mut blocks = Vec::new();
    let mut others_zero = true;
    for w in &f.writes {
        for block in w.chunks(512) {
            if block.len() == 512 && block[..2] == [0x01, 0xFF] { blocks.push(block) } else if block.iter().any(|&b| b != 0) { others_zero = false }
        }
    }
    let expected_chunks = f.jpeg_length / 496 + 1;
    let lengths: Vec<usize> = blocks.iter().map(|b| u16::from_le_bytes([b[6], b[7]]) as usize).collect();
    let headers = blocks.iter().enumerate().all(|(i, b)| {
        u32::from_le_bytes([b[2], b[3], b[4], b[5]]) as usize == f.jpeg_length && b[8] == 1
            && u16::from_le_bytes([b[9], b[10]]) as usize == expected_chunks && u16::from_le_bytes([b[11], b[12]]) as usize == i && b[13..16] == [0, 0, 0]
    });
    let lengths_ok = !lengths.is_empty() && lengths.iter().take(lengths.len() - 1).all(|&n| n == 496) && lengths.last().is_some_and(|&n| n < 496);
    let jpeg: Vec<u8> = if lengths_ok { blocks.iter().zip(&lengths).flat_map(|(b, &n)| b[16..16 + n].iter().copied()).collect() } else { Vec::new() };
    let jpeg_ok = jpeg.starts_with(&[0xFF, 0xD8]) && jpeg.ends_with(&[0xFF, 0xD9]) && jpeg_dimensions(&jpeg) == Some(f.dimensions);
    let padding = others_zero && lengths_ok && blocks.iter().zip(&lengths).all(|(b, &n)| b[16 + n..].iter().all(|&x| x == 0));
    Validation { valid: headers && lengths_ok && jpeg_ok && jpeg.len() == f.jpeg_length && sha(&jpeg) == f.jpeg_sha256, padding_zero: padding }
}

fn validate_5302(f: &EncodedFrame) -> Validation {
    let stream: Vec<u8> = f.writes.concat();
    if stream.len() < 20 {
        return Validation { valid: false, padding_zero: false };
    }
    let rd32 = |o: usize| u32::from_le_bytes([stream[o], stream[o + 1], stream[o + 2], stream[o + 3]]);
    let declared = rd32(16) as usize;
    // first EOI after the header, as the Python check does
    let eoi = stream[20..].windows(2).position(|w| w == [0xFF, 0xD9]).map(|p| p + 22).unwrap_or(1);
    let jpeg = if eoi > 20 { &stream[20..eoi] } else { &[][..] };
    let jpeg_ok = !jpeg.is_empty() && jpeg.starts_with(&[0xFF, 0xD8]) && jpeg_dimensions(jpeg) == Some(f.dimensions);
    let valid = stream[..4] == [0xDA, 0xDB, 0xDC, 0xDD] && rd32(4) == 2
        && u16::from_le_bytes([stream[8], stream[9]]) == 1280 && u16::from_le_bytes([stream[10], stream[11]]) == 480
        && rd32(12) == 2 && declared == jpeg.len() && declared == f.jpeg_length && jpeg_ok && sha(jpeg) == f.jpeg_sha256;
    Validation { valid, padding_zero: eoi <= stream.len() && stream[eoi.max(20)..].iter().all(|&b| b == 0) }
}
