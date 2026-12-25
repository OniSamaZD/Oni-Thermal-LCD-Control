//! Studio 2 renders must match the Python renderer (QPainter); fixtures from tests/fixtures/gen_studio2_fixtures.py.
use std::collections::HashMap;
use std::path::{Path, PathBuf};

use chrono::{Local, NaiveDateTime, TimeZone};
use oni_themes::render::{History, HistorySample};
use oni_themes::sensor::{ResolvedSensor, SensorScalar};
use oni_themes::studio2::render::{Studio2RenderOptions, Studio2Renderer};
use oni_themes::studio2::{Studio2Theme, normalize_document, to_json};
use oni_themes::text::FontLibrary;

fn fixtures() -> PathBuf { Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/studio2") }

fn psnr(a: &image::RgbaImage, b: &image::RgbaImage, alpha: bool) -> f64 {
    assert_eq!(a.dimensions(), b.dimensions());
    let channels = if alpha { 4 } else { 3 };
    let mut mse = 0f64;
    // transparent frames compare premultiplied colour + alpha (straight colour of nearly invisible pixels is noise)
    let pm = |p: &image::Rgba<u8>, c: usize| if alpha && c < 3 { p.0[c] as f64 * p.0[3] as f64 / 255.0 } else { p.0[c] as f64 };
    for (p, q) in a.pixels().zip(b.pixels()) {
        for c in 0..channels {
            let d = pm(p, c) - pm(q, c);
            mse += d * d;
        }
    }
    mse /= (a.width() * a.height() * channels as u32) as f64;
    if mse == 0.0 { 99.0 } else { 10.0 * (255.0f64 * 255.0 / mse).log10() }
}

#[test]
fn studio2_documents_match_python() {
    let cases: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(fixtures().join("cases.json")).unwrap()).unwrap();
    let naive = NaiveDateTime::parse_from_str(cases["now"].as_str().unwrap(), "%Y-%m-%dT%H:%M:%S").unwrap();
    let now = Local.from_local_datetime(&naive).single().unwrap();
    let clock = cases["clock"].as_f64().unwrap();
    let mut values: HashMap<String, ResolvedSensor> = HashMap::new();
    for (k, v) in cases["values"].as_object().unwrap() {
        let value = if v[0].is_i64() { SensorScalar::Int(v[0].as_i64().unwrap()) } else { SensorScalar::Float(v[0].as_f64().unwrap()) };
        values.insert(k.clone(), ResolvedSensor { binding: k.clone(), value: Some(value), unit: v[1].as_str().unwrap().into(), label: v[2].as_str().unwrap().into(), available: true });
    }
    let mut history = History::new();
    for (k, v) in cases["history"].as_object().unwrap() {
        history.insert(k.clone(), v.as_array().unwrap().iter().map(|p| HistorySample::Timed(p[0].as_f64().unwrap(), p[1].as_f64().unwrap())).collect());
    }
    let mut failures = Vec::new();
    for case in cases["cases"].as_array().unwrap() {
        let id = case["id"].as_str().unwrap();
        let transparent = case["transparent"].as_bool().unwrap();
        let text = std::fs::read_to_string(fixtures().join(format!("{id}.json"))).unwrap();
        let raw: serde_json::Value = serde_json::from_str(&text).unwrap();
        let doc = normalize_document(&raw).unwrap();
        // the normalised document serialises exactly like Python's json.dumps(doc, indent=1, ensure_ascii=False)
        assert_eq!(to_json(&doc), text, "{id}: document.json round trip");
        let theme = Studio2Theme::new(&doc).unwrap();
        let mut renderer = Studio2Renderer::new(FontLibrary::bundled_only());
        let opts = Studio2RenderOptions { asset_root: Some(&fixtures()), now: Some(now), transparent_background: transparent, clock: Some(clock), ..Default::default() };
        let ours = renderer.render(&theme.doc, &values, &history, &opts);
        let expected = image::open(fixtures().join(format!("{id}.png"))).unwrap().to_rgba8();
        let p = psnr(&ours, &expected, transparent);
        println!("{id:<30} {p:6.2} dB");
        if std::env::var("ONI_SAVE_RENDERS").is_ok() {
            ours.save(format!("/tmp/rust-s2-{id}.png")).unwrap();
        }
        if p < 30.0 {
            failures.push(format!("{id}: {p:.2} dB"));
        }
    }
    if std::env::var("ONI_PARITY_REPORT").is_err() {
        assert!(failures.is_empty(), "below 30 dB: {failures:?}");
    }
}
