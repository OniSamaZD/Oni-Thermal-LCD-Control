//! settings.json parsing must never panic and must be idempotent on whatever it loads.
use oni_core::settings::{AppSettings, DisplayProfile, SettingsStore};
use proptest::prelude::*;
use serde_json::{Map, Value, json};

fn leaf() -> impl Strategy<Value = Value> {
    prop_oneof![
        Just(Value::Null),
        any::<bool>().prop_map(Value::Bool),
        any::<i64>().prop_map(|i| json!(i)),
        any::<f64>().prop_filter("finite", |f| f.is_finite()).prop_map(|f| json!(f)),
        Just(json!(1e308)),
        Just(json!(-0.0)),
        ".{0,12}".prop_map(Value::String),
        prop_oneof![Just("0.2"), Just("Auto"), Just("Fill"), Just("ONI Celestial"), Just("exit_application"), Just("Playing")].prop_map(|s| json!(s)),
    ]
}

fn tree() -> impl Strategy<Value = Value> {
    leaf().prop_recursive(3, 32, 6, |inner| prop_oneof![
        proptest::collection::vec(inner.clone(), 0..5).prop_map(Value::Array),
        proptest::collection::btree_map(".{0,8}", inner, 0..5).prop_map(|m| Value::Object(m.into_iter().collect())),
    ])
}

fn settings_like() -> impl Strategy<Value = Value> {
    let keys: Vec<&'static str> = AppSettings::KNOWN_KEYS.to_vec();
    let profile_keys = DisplayProfile::FIELDS.to_vec();
    (proptest::collection::vec((proptest::sample::select(keys), tree()), 0..30), proptest::collection::vec((proptest::sample::select(profile_keys), tree()), 0..12), tree()).prop_map(|(top, prof, extra)| {
        let mut m = Map::new();
        for (k, v) in top {
            m.insert(k.to_string(), v);
        }
        let p: Map<String, Value> = prof.into_iter().map(|(k, v)| (k.to_string(), v)).collect();
        if m.contains_key("profiles") && extra.is_boolean() {
            m.insert("profiles".into(), json!({"Default": {"0416:5408": Value::Object(p)}, "Weird": extra}));
        }
        Value::Object(m)
    })
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 1500, .. ProptestConfig::default() })]

    #[test]
    fn arbitrary_settings_load_and_round_trip(raw in settings_like()) {
        let s = AppSettings::from_value(&raw);
        let text = s.to_json();
        let again = AppSettings::from_value(&serde_json::from_str::<Value>(&text).unwrap());
        prop_assert_eq!(again.to_json(), text);
    }

    #[test]
    fn arbitrary_json_never_panics(raw in tree()) {
        let s = AppSettings::from_value(&raw);
        let _ = s.to_json();
        let _ = DisplayProfile::from_value(&raw).to_value();
    }
}

#[test]
fn corrupt_files_fall_back_to_defaults() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("settings.json");
    let store = SettingsStore::new(&path);
    for bad in [&b"\xff\xfe\x00garbage"[..], b"{", b"[1,2,3]", b"{\"profiles\": NaN}", b"\xef\xbb\xbf{\"theme_name\": \"Crimson\"}", b""] {
        std::fs::write(&path, bad).unwrap();
        let s = store.load();
        let _ = s.to_json();
    }
    // UTF-8 BOM is accepted (Python writes none, but editors add one)
    std::fs::write(&path, b"\xef\xbb\xbf{\"theme_name\": \"Crimson\"}").unwrap();
    assert_eq!(store.load().theme_name, "Crimson");
}
