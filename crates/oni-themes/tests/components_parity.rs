//! Component templates must match studio/components.py (fixture from tests/fixtures/gen_component_fixtures.py).
use oni_themes::studio::components::{COMPONENTS, MEDIA_PROJECT_LAYOUT, anchored_position, component_template};

#[test]
fn components_match_python() {
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/components.json");
    let fixture: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
    for (h, w) in [(480u32, 1280u32), (462, 1920), (200, 400)] {
        for c in COMPONENTS.iter() {
            let key = format!("{}@{h}", c.key);
            let t = component_template(c.key, h).unwrap();
            let expected = &fixture[&key];
            assert_eq!(serde_json::Value::String(t.name.clone()), expected["template"]["name"], "{key}");
            assert_eq!(serde_json::Value::Array(t.elements.clone()), expected["template"]["elements"], "{key}");
            for (i, (_, fx, fy)) in MEDIA_PROJECT_LAYOUT.iter().enumerate() {
                let (x, y) = anchored_position(&t, (w, h), *fx, *fy);
                assert_eq!((x, y), (expected["positions"][i][0].as_f64().unwrap(), expected["positions"][i][1].as_f64().unwrap()), "{key} position {i}");
            }
        }
    }
}
