//! Hostile theme JSON and packages must be rejected or rendered, never panic or escape the theme folder.
use std::io::Write;
use std::path::Path;

use oni_themes::render::{History, HistorySample, RenderOptions, SensorThemeRenderer};
use oni_themes::text::FontLibrary;
use oni_themes::{SensorScalar, SensorTheme, ValueMap};
use proptest::prelude::*;
use serde_json::{Value, json};

fn bundled() -> Vec<(Value, std::path::PathBuf)> {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("assets/sensor-themes");
    let mut out = Vec::new();
    for e in std::fs::read_dir(&root).unwrap() {
        let dir = e.unwrap().path();
        if let Ok(t) = std::fs::read_to_string(dir.join("theme.json")) {
            out.push((serde_json::from_str(&t).unwrap(), dir));
        }
    }
    out.sort_by(|a, b| a.1.cmp(&b.1));
    out
}

fn hostile_value() -> impl Strategy<Value = Value> {
    prop_oneof![
        Just(Value::Null), Just(json!(true)), Just(json!(-1)), Just(json!(0)), Just(json!(1e9)), Just(json!(-1e9)), Just(json!(8192)), Just(json!(0.0001)),
        Just(json!("")), Just(json!("../../evil")), Just(json!("C:\\Windows\\x.png")), Just(json!("#zzzzzz")), Just(json!("#ff000080")), Just(json!([])), Just(json!({})),
        any::<f64>().prop_filter("finite", |f| f.is_finite()).prop_map(|f| json!(f)), ".{0,20}".prop_map(Value::String),
    ]
}

/// (theme index, element index, key index, replacement)
fn mutation() -> impl Strategy<Value = (usize, usize, usize, Value, bool)> { (0usize..64, 0usize..64, 0usize..64, hostile_value(), any::<bool>()) }

fn mutate(theme: &Value, m: &[(usize, usize, usize, Value, bool)]) -> Value {
    let mut t = theme.clone();
    for (_, e, k, v, top) in m {
        if *top {
            if let Some(obj) = t.as_object_mut() {
                let keys: Vec<String> = obj.keys().cloned().collect();
                let key = keys[k % keys.len()].clone();
                if key != "elements" { obj.insert(key, v.clone()); }
            }
        } else if let Some(Value::Array(els)) = t.get_mut("elements") {
            if els.is_empty() { continue; }
            let n = els.len();
            if let Some(obj) = els[e % n].as_object_mut() {
                let keys: Vec<String> = obj.keys().cloned().collect();
                let key = keys[k % keys.len()].clone();
                obj.insert(key, v.clone());
            }
        }
    }
    t
}

fn values(seed: u64) -> ValueMap {
    let mut v = ValueMap::new();
    let picks = [f64::NAN, f64::INFINITY, -1e12, -5.0, 0.0, 42.5, 99.99, 100.0, 1e12];
    for (i, key) in ["cpu.usage", "cpu.temperature", "gpu.usage", "gpu.temperature", "memory.usage", "game.fps", "game.frametime", "gpu.memory_used"].iter().enumerate() {
        v.0.insert(key.to_string(), if (seed >> i) & 1 == 1 { None } else { Some(SensorScalar::Float(picks[(seed as usize + i) % picks.len()])) });
    }
    v.0.insert("text.sensor".into(), Some(SensorScalar::Text("ÿ€ 🔥 \u{202e}x".into())));
    v
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 160, .. ProptestConfig::default() })]

    #[test]
    fn mutated_themes_reject_or_render(ms in proptest::collection::vec(mutation(), 1..6), seed in any::<u64>()) {
        let themes = bundled();
        let (raw, root) = &themes[ms[0].0 % themes.len()];
        let t = mutate(raw, &ms);
        if let Ok(theme) = SensorTheme::from_value(&t) {
            // whatever loads must also serialise and reload
            let again = SensorTheme::from_value(&theme.to_value());
            prop_assert!(again.is_ok(), "reload failed: {:?}", again.err());
            let mut r = SensorThemeRenderer::new(FontLibrary::bundled_only());
            let mut history = History::new();
            history.insert("cpu.usage".into(), vec![HistorySample::Value(f64::NAN), HistorySample::Value(1e300), HistorySample::Value(-3.0)].into());
            let img = r.render(&theme, &values(seed), &history, &RenderOptions { asset_root: Some(root), output_size: Some((480, 116)), ..Default::default() });
            prop_assert_eq!(img.dimensions(), (480, 116));
        }
    }
}

fn zip_with(members: &[(&str, &[u8])]) -> tempfile::NamedTempFile {
    let f = tempfile::Builder::new().suffix(".onitheme").tempfile().unwrap();
    let mut z = zip::ZipWriter::new(f.reopen().unwrap());
    for (name, data) in members {
        z.start_file(*name, zip::write::SimpleFileOptions::default()).unwrap();
        z.write_all(data).unwrap();
    }
    z.finish().unwrap();
    f
}

#[test]
fn packages_with_escaping_or_odd_member_names_are_refused() {
    let theme = serde_json::to_vec(&bundled()[0].0).unwrap();
    let dir = tempfile::tempdir().unwrap();
    for bad in ["../theme.json", "/abs/x.png", "assets\\x.png", "assets/../../x.png", "C:/x.png", "assets/x.png:ads", "assets/a/../../../x.png"] {
        let f = zip_with(&[("theme.json", &theme), (bad, b"\x89PNG")]);
        assert!(oni_themes::package::import_theme_package(f.path(), dir.path()).is_err(), "{bad} accepted");
        assert!(oni_themes::package::read_theme_package(f.path()).is_err(), "{bad} accepted");
    }
    // nothing was written outside the user theme folder
    assert!(!dir.path().parent().unwrap().join("x.png").exists());
    // garbage, empty and truncated archives
    for junk in [&b""[..], b"PK\x03\x04", b"not a zip at all"] {
        let f = tempfile::NamedTempFile::new().unwrap();
        std::fs::write(f.path(), junk).unwrap();
        assert!(oni_themes::package::read_theme_package(f.path()).is_err());
    }
    // theme ids that would leave the folder are refused at load
    let mut t = bundled()[0].0.clone();
    for id in ["../escape", "..", "a/b", "C:\\x", ""] {
        t["id"] = json!(id);
        assert!(SensorTheme::from_value(&t).is_err(), "id {id:?} accepted");
    }
}

#[test]
fn glitched_sensor_history_on_graphs_renders_without_panicking() {
    // Regression: a reading like 1e12 or NaN on a fixed-scale graph produced i32 overflow in the
    // Pillow-port rasteriser (debug panic, silent wrap in release) and multi-second Bresenham loops.
    for (raw, root) in bundled().into_iter().filter(|(t, _)| t.to_string().contains("_graph")) {
        let theme = SensorTheme::from_value(&raw).unwrap();
        let mut history = History::new();
        for key in ["cpu.usage", "gpu.usage", "cpu.temperature", "game.fps", "memory.usage", "gpu.temperature"] {
            history.insert(key.into(), [1.0, 1e12, f64::NAN, -1e300, 50.0, f64::INFINITY, 3.0].iter().map(|v| HistorySample::Value(*v)).collect());
        }
        let started = std::time::Instant::now();
        let img = SensorThemeRenderer::new(FontLibrary::bundled_only()).render(&theme, &values(0), &history, &RenderOptions { asset_root: Some(&root), ..Default::default() });
        assert_eq!(img.width(), theme.canvas.width as u32);
        assert!(started.elapsed() < std::time::Duration::from_secs(20), "{} took {:?}", theme.id, started.elapsed());
    }
}
