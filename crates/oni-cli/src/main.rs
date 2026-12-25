//! oni-cli discover                       read-only: which reviewed panels are present (JSON)
//! oni-cli render <dev> <image> <out.jpg> [mode] [quality]   prepare a frame without hardware
//! oni-cli send <dev> <image> [mode] [quality] [seconds]     open the panel, send the frame, keep it for N seconds
//! oni-cli play <dev> <media> [seconds] [fps] [quality] [mode] [--dry]   play photo/GIF/video through the engine
//! oni-cli soak <seconds> <media-5408> <media-5302> [quality] [--dry]     both panels, CPU/RAM/FPS every second
//! oni-cli settings-check [settings.json]   read-only: does the Rust store round-trip the file byte-for-byte?
//! oni-cli sensors [seconds]                poll the sensor providers, print health and key readings
//! <dev> is 5408 or 5302. --dry uses a validating fake panel instead of USB.
mod engine_cmds;
use std::path::Path;
#[cfg(windows)]
use std::time::Duration;
use std::time::Instant;

use oni_media::{FitMode, QualityProfile, RenderOptions, encode_jpeg, load_photo, render};
use oni_protocol::{DeviceId, DeviceSpec, PID_5302, PID_5408, encode};

fn device(arg: &str) -> &'static DeviceSpec {
    let id: DeviceId = match arg { "5408" | "0416:5408" => PID_5408, "5302" | "0416:5302" => PID_5302, _ => die("device must be 5408 or 5302") };
    DeviceSpec::get(id).unwrap()
}

fn die(msg: &str) -> ! { eprintln!("{msg}"); std::process::exit(2) }

fn prepare(spec: &DeviceSpec, path: &str, mode: &str, quality: &str) -> (Vec<u8>, serde_json::Value) {
    let t = Instant::now();
    let src = load_photo(Path::new(path)).unwrap_or_else(|e| die(&e.to_string()));
    let decoded = t.elapsed();
    let canvas = render(&src, spec.encoded_size, &RenderOptions { mode: FitMode::parse(mode), ..Default::default() }, None).unwrap_or_else(|e| die(&e.to_string()));
    let rendered = t.elapsed();
    let q = QualityProfile::parse(quality).jpeg_quality();
    let jpeg = encode_jpeg(canvas.as_raw(), canvas.width(), canvas.height(), q).unwrap_or_else(|e| die(&e.to_string()));
    let total = t.elapsed();
    let info = serde_json::json!({"decode_ms": decoded.as_secs_f64()*1e3, "render_ms": (rendered-decoded).as_secs_f64()*1e3, "jpeg_ms": (total-rendered).as_secs_f64()*1e3, "jpeg_bytes": jpeg.len(), "quality": q});
    (jpeg, info)
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let Some(code) = engine_cmds::dispatch(&args) {
        std::process::exit(code);
    }
    match args.first().map(String::as_str) {
        #[cfg(windows)]
        Some("discover") => {
            let mut out = serde_json::Map::new();
            for spec in &oni_protocol::REVIEWED {
                let v = match oni_usb::discover(spec) {
                    Ok(d) => serde_json::json!({"present": true, "service": d.service, "location": d.location, "path_ok": !d.path.is_empty()}),
                    Err(e) => serde_json::json!({"present": false, "error": e.to_string()}),
                };
                out.insert(spec.id.to_string(), v);
            }
            out.insert("conflicts".into(), serde_json::json!(oni_usb::thermalright_conflicts()));
            println!("{}", serde_json::Value::Object(out));
        }
        Some("render") if args.len() >= 4 => {
            let spec = device(&args[1]);
            let (jpeg, info) = prepare(spec, &args[2], args.get(4).map_or("Fit", |s| s), args.get(5).map_or("Balanced", |s| s));
            let frame = encode(spec.id, &jpeg).unwrap_or_else(|e| die(&e.to_string()));
            std::fs::write(&args[3], &jpeg).unwrap();
            println!("{}", serde_json::json!({"prepare": info, "writes": frame.writes.len(), "protocol_bytes": frame.total_bytes()}));
        }
        #[cfg(windows)]
        Some("send") if args.len() >= 3 => {
            let spec = device(&args[1]);
            let (jpeg, info) = prepare(spec, &args[2], args.get(3).map_or("Fit", |s| s), args.get(4).map_or("Balanced", |s| s));
            let hold: u64 = args.get(5).and_then(|s| s.parse().ok()).unwrap_or(5);
            let frame = encode(spec.id, &jpeg).unwrap_or_else(|e| die(&e.to_string()));
            let mut conn = oni_usb::Connection::new(spec, oni_usb::SystemLinkFactory, oni_usb::Timeouts::default()).unwrap();
            let t = Instant::now();
            let first = conn.send(&frame);
            let first_ms = t.elapsed().as_secs_f64() * 1e3;
            // re-send the same frame once per second like a static photo session, so the panel keeps it
            let mut errors = Vec::new();
            let end = Instant::now() + Duration::from_secs(hold);
            while first.is_ok() && Instant::now() < end {
                std::thread::sleep(Duration::from_millis(1000));
                if let Err(e) = conn.send(&frame) { errors.push(e.to_string()); }
            }
            let m: Vec<_> = conn.metrics.iter().map(|m| serde_json::json!({"total_ms": m.total_ms, "write_ms": m.write_ms, "ack_ms": m.ack_ms, "bytes": m.bytes})).collect();
            conn.close();
            println!("{}", serde_json::json!({"device": spec.id.to_string(), "prepare": info, "first_ok": first.is_ok(), "first_error": first.as_ref().err().map(|e| e.to_string()), "first_ms": first_ms, "frames": conn.frames, "acks": conn.acks, "errors": errors, "metrics": m}));
            if first.is_err() { std::process::exit(1) }
        }
        _ => die("usage: oni-cli discover | render <5408|5302> <image> <out.jpg> [mode] [quality] | send <5408|5302> <image> [mode] [quality] [seconds]"),
    }
}
