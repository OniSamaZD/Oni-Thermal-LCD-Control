//! Rust renders must match the Python renderer (fixtures from tests/fixtures/gen_sensor_fixtures.py).
use std::path::{Path, PathBuf};

use chrono::{Local, TimeZone};
use oni_themes::render::{History, HistorySample, RenderOptions, SensorThemeRenderer};
use oni_themes::store::SensorThemeStore;
use oni_themes::text::FontLibrary;
use oni_themes::{SensorTheme, sample_sensor_values};

pub fn psnr(a: &image::RgbaImage, b: &image::RgbImage) -> f64 {
    assert_eq!(a.dimensions(), b.dimensions());
    let mut mse = 0f64;
    for (p, q) in a.pixels().zip(b.pixels()) {
        for c in 0..3 {
            let d = p.0[c] as f64 - q.0[c] as f64;
            mse += d * d;
        }
    }
    mse /= (a.width() * a.height() * 3) as f64;
    if mse == 0.0 { 99.0 } else { 10.0 * (255.0f64 * 255.0 / mse).log10() }
}

fn fixtures() -> PathBuf { Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures") }

pub fn sample_history() -> History {
    let mut h = History::new();
    h.insert("cpu.usage".into(), [32.0, 45.0, 51.0, 68.0, 57.0].iter().map(|v| HistorySample::Value(*v)).collect());
    h.insert("gpu.usage".into(), [48.0, 64.0, 72.0, 81.0, 76.0].iter().map(|v| HistorySample::Value(*v)).collect());
    h.insert("game.frametime".into(), [8.2, 7.8, 9.4, 6.9, 7.1, 10.2, 7.4, 6.8, 7.1].iter().map(|v| HistorySample::Value(*v)).collect());
    h
}

fn renderer(aa: bool) -> SensorThemeRenderer {
    let mut r = SensorThemeRenderer::new(FontLibrary::bundled_only());
    r.antialias_shapes = aa;
    r
}

#[test]
fn sensor_themes_match_python() {
    let now = Local.with_ymd_and_hms(2026, 12, 25, 14, 37, 5).unwrap();
    let values = sample_sensor_values();
    let history = sample_history();
    let builtin = Path::new(env!("CARGO_MANIFEST_DIR")).join("assets/sensor-themes");
    let mut store = SensorThemeStore::with_builtins(std::env::temp_dir().join("oni-themes-test-user-none"), builtin);
    let cases: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(fixtures().join("sensor/cases.json")).unwrap()).unwrap();
    let mut report = Vec::new();
    for case in cases["cases"].as_array().unwrap() {
        let id = case["id"].as_str().unwrap();
        let (theme, root): (SensorTheme, PathBuf) = if id == "synthetic" {
            let raw: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(fixtures().join("synthetic-theme.json")).unwrap()).unwrap();
            (SensorTheme::from_value(&raw).unwrap(), fixtures().join("synthetic"))
        } else {
            let s = store.get(id).unwrap();
            (s.theme, s.root)
        };
        let expected = image::open(fixtures().join(format!("sensor/{id}.png"))).unwrap().to_rgb8();
        for aa in [false, true] {
            let ours = renderer(aa).render(&theme, &values, &history, &RenderOptions { asset_root: Some(&root), now: Some(now), ..Default::default() });
            let p = psnr(&ours, &expected);
            if std::env::var("ONI_SAVE_RENDERS").is_ok() {
                ours.save(std::env::temp_dir().join(format!("rust-{id}-{}.png", if aa { "aa" } else { "pil" }))).unwrap();
            }
            report.push(format!("{id:40} {:>4} {p:6.2} dB", if aa { "aa" } else { "pil" }));
            // The Python-exact mode must reach 30 dB with FreeType (the app build); the pure-Rust glyph fallback
            // (no hinting) and the optional anti-aliased shape mode are held to 28 and 27 dB.
            let floor = if aa { 27.0 } else if cfg!(feature = "freetype") { 30.0 } else { 28.0 };
            if std::env::var("ONI_PARITY_REPORT").is_err() { assert!(p > floor, "{id} ({}) PSNR {p:.2} dB", if aa { "aa" } else { "pil" }); }
        }
    }
    println!("{}", report.join("\n"));
}
