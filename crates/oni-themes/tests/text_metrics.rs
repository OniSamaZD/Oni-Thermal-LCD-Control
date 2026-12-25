//! Text measurement must agree with Pillow's basic layout (fixture generated with Pillow + FreeType).
use oni_themes::text::{PilText, bundled_inter};

#[test]
fn metrics_match_pillow() {
    let rows: serde_json::Value = serde_json::from_str(include_str!("fixtures/pillow-metrics.json")).unwrap();
    let (regular, bold) = bundled_inter();
    let (mut len_bad, mut top_bad, mut bottom_bad, mut n) = (0, 0, 0, 0);
    let mut examples = Vec::new();
    for r in rows.as_array().unwrap() {
        let face = if r["bold"].as_bool().unwrap() { &bold } else { &regular };
        let t = PilText::new(face, r["size"].as_u64().unwrap() as u32);
        let text = r["text"].as_str().unwrap();
        let b = t.bbox(text);
        let want: Vec<f64> = r["bbox"].as_array().unwrap().iter().map(|v| v.as_f64().unwrap()).collect();
        n += 1;
        if (t.length(text) as f64 - r["length"].as_f64().unwrap()).abs() > 0.01 { len_bad += 1; }
        if (b.1 as f64 - want[1]).abs() > 0.5 { top_bad += 1; if examples.len() < 12 { examples.push(format!("{} {} {:?} top {} vs {}", r["size"], r["bold"], text, b.1, want[1])); } }
        if (b.3 as f64 - want[3]).abs() > 0.5 { bottom_bad += 1; if examples.len() < 24 { examples.push(format!("{} {} {:?} bottom {} vs {}", r["size"], r["bold"], text, b.3, want[3])); } }
    }
    println!("rows {n}: length mismatches {len_bad}, top {top_bad}, bottom {bottom_bad}\n{}", examples.join("\n"));
    assert_eq!(len_bad, 0);
    // Vertical extents depend on FreeType hinting; only the FreeType build (the app build) reproduces them.
    if cfg!(feature = "freetype") {
        assert!(top_bad * 10 <= n && bottom_bad * 10 <= n, "too many bbox mismatches");
    }
}
