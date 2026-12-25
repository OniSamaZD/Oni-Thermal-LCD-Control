//! settings.json must round-trip byte-for-byte with the Python SettingsStore.
use oni_core::settings::*;

fn fixture(name: &str) -> String { std::fs::read_to_string(format!("{}/tests/fixtures/{name}", env!("CARGO_MANIFEST_DIR"))).unwrap() }

#[test]
fn default_settings_match_python_bytes() {
    assert_eq!(AppSettings::default().to_json(), fixture("py_default.json"));
}

#[test]
fn custom_settings_round_trip_byte_for_byte() {
    let text = fixture("py_custom.json");
    let s = AppSettings::from_value(&serde_json::from_str(&text).unwrap());
    assert_eq!(s.theme_name, "Crimson");
    assert_eq!(s.active_profile, "Gaming 😀");
    let p = &s.profiles["Gaming 😀"]["0416:5408"];
    assert_eq!((p.rotation, p.pan_x, p.pan_y, p.zoom, p.brightness, p.sensor_theme_fps), (90, 12, -4, 1.25, 80, 5));
    assert_eq!(s.to_json(), text);
}

#[test]
fn legacy_values_normalise_like_python_and_unknown_keys_survive() {
    let s = AppSettings::from_value(&serde_json::from_str(&fixture("legacy_in.json")).unwrap());
    assert_eq!(s.theme_name, "ONI Blue");
    assert_eq!(s.display_layout, "stacked");
    assert_eq!(s.default_fps, "0.1");
    assert_eq!(s.close_button_behavior, "minimize_to_tray");
    assert!(s.close_to_tray);
    assert_eq!(s.celestial_motion, "");
    assert_eq!(s.profiles["Gaming 😀"]["0416:5408"].fps, "0.1");
    assert!(s.display_order.is_empty());
    assert_eq!(s.extra["future_key"], serde_json::json!({"keep": [1, 2]}));
    // Python drops unknown keys; everything else is identical.
    let mut v = s.to_value();
    v.as_object_mut().unwrap().shift_remove("future_key");
    assert_eq!(oni_core::json_py::dumps_indent2(&v), fixture("py_legacy_out.json"));
}

#[test]
fn broken_or_wrongly_typed_files_fall_back_gracefully() {
    let dir = tempfile::tempdir().unwrap();
    let store = SettingsStore::new(dir.path().join("settings.json"));
    assert_eq!(store.load(), AppSettings::default());
    std::fs::write(&store.path, "{not json").unwrap();
    assert_eq!(store.load(), AppSettings::default());
    std::fs::write(&store.path, r#"{"start_minimized": "yes", "sensor_interval_ms": 750.0, "profiles": {"P": {"0416:5302": {"zoom": "big", "pan_x": 3.0}}}}"#).unwrap();
    let s = store.load();
    assert!(!s.start_minimized);
    assert_eq!(s.sensor_interval_ms, 750);
    assert_eq!(s.profiles["P"]["0416:5302"].zoom, 1.0);
    assert_eq!(s.profiles["P"]["0416:5302"].pan_x, 3);
}

#[test]
fn save_is_atomic_and_reloads() {
    let dir = tempfile::tempdir().unwrap();
    let store = SettingsStore::new(dir.path().join("sub").join("settings.json"));
    let mut s = AppSettings::default();
    s.display_profile("0416:5302").brightness = 42;
    store.save(&s).unwrap();
    assert!(!dir.path().join("sub").join("settings.json.tmp").exists());
    assert_eq!(store.load(), s);
}

#[test]
fn windows_text_mode_file_round_trips_byte_for_byte() {
    // Python's Path.write_text on Windows writes CRLF; the Windows store must write the same bytes.
    let crlf = fixture("py_custom_windows.json");
    assert!(crlf.contains("\r\n"));
    let s = AppSettings::from_value(&serde_json::from_str(&crlf).unwrap());
    assert_eq!(oni_core::settings::file_newlines(s.to_json(), true), crlf);
    assert_eq!(oni_core::settings::file_newlines(s.to_json(), false), fixture("py_custom.json"));
    assert_eq!(s.to_file_text(), if cfg!(windows) { crlf.clone() } else { fixture("py_custom.json") });
    // a CRLF file loads identically to the LF one
    let lf = AppSettings::from_value(&serde_json::from_str(&fixture("py_custom.json")).unwrap());
    assert_eq!(s.to_json(), lf.to_json());
}

#[test]
fn first_difference_reports_offset_and_context() {
    use oni_core::settings::first_difference;
    assert_eq!(first_difference("abc", "abc"), None);
    let (at, a, b) = first_difference("{\r\n  \"x\"", "{\n  \"x\"").unwrap();
    assert_eq!((at, a.as_str(), b.as_str()), (1, "\\r\\n  \\\"x\\\"", "\\n  \\\"x\\\""));
    assert_eq!(first_difference("ab", "abc").unwrap().0, 2);
}

#[test]
fn floats_survive_a_load_save_cycle_exactly() {
    // Regression: without serde_json's float_roundtrip parsing, values such as -4.8341364548700964e-26
    // came back one ulp off and the saved file no longer matched what Python wrote.
    let text = r#"{"monitor_layouts": {"a": -4.8341364548700964e-26, "b": 0.30000000000000004, "c": 1e+16, "d": 5e-324, "e": 1.7976931348623157e+308, "f": 123456789.12345679}}"#;
    let s = AppSettings::from_value(&serde_json::from_str(text).unwrap());
    let out = s.to_json();
    for lit in ["-4.8341364548700964e-26", "0.30000000000000004", "1e+16", "5e-324", "1.7976931348623157e+308", "123456789.12345679"] {
        assert!(out.contains(lit), "{lit} missing from\n{out}");
    }
    let again = AppSettings::from_value(&serde_json::from_str(&out).unwrap());
    assert_eq!(again.to_json(), out);
}
