//! Every bundled theme.json loads, and re-serialises byte for byte like the Python app re-serialises it
//! (fixture: tests/fixtures/gen_roundtrip_fixture.py).
use oni_themes::SensorTheme;
use oni_themes::store::SensorThemeStore;
use sha2::{Digest, Sha256};

#[test]
fn bundled_themes_round_trip() {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("assets/sensor-themes");
    let expected: serde_json::Value = serde_json::from_str(include_str!("fixtures/python-roundtrip.json")).unwrap();
    let mut different = Vec::new();
    for (name, digest) in expected.as_object().unwrap() {
        let path = root.join(name).join("theme.json");
        let text = std::fs::read_to_string(&path).unwrap();
        let theme = SensorTheme::from_value(&serde_json::from_str(&text).unwrap()).unwrap_or_else(|e| panic!("{}: {e}", path.display()));
        let ours: String = Sha256::digest(theme.to_json_pretty().as_bytes()).iter().map(|b| format!("{b:02x}")).collect();
        if ours != digest.as_str().unwrap() {
            different.push(name.clone());
        }
    }
    assert!(expected.as_object().unwrap().len() >= 20);
    assert!(different.is_empty(), "re-serialised differently from Python: {different:?}");
    let mut store = SensorThemeStore::with_builtins(std::env::temp_dir().join("oni-themes-roundtrip-none"), root);
    let builtins = store.list_builtin();
    assert!(builtins.len() >= 58, "{} built-ins", builtins.len());
    assert!(store.issues.is_empty(), "{:?}", store.issues);
}
