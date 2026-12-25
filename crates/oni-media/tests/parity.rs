//! Rendered canvases must match Pillow's `media.render_image` (fixtures from the Python app).
use oni_media::*;

fn psnr(a: &image::RgbImage, b: &image::RgbImage) -> f64 {
    assert_eq!(a.dimensions(), b.dimensions());
    let mse: f64 = a.as_raw().iter().zip(b.as_raw()).map(|(&x, &y)| { let d = x as f64 - y as f64; d * d }).sum::<f64>() / a.as_raw().len() as f64;
    if mse == 0.0 { 99.0 } else { 10.0 * (255.0f64 * 255.0 / mse).log10() }
}

#[test]
fn canvases_match_pillow() {
    let dir = format!("{}/tests/fixtures", env!("CARGO_MANIFEST_DIR"));
    let src = image::open(format!("{dir}/src.png")).unwrap().into_rgb8();
    let cases: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(format!("{dir}/cases.json")).unwrap()).unwrap();
    for c in cases.as_array().unwrap() {
        let name = c["name"].as_str().unwrap();
        let size = (c["size"][0].as_u64().unwrap() as u32, c["size"][1].as_u64().unwrap() as u32);
        let opt = RenderOptions {
            mode: FitMode::parse(c["mode"].as_str().unwrap()),
            pan_x: c["pan_x"].as_i64().unwrap() as i32,
            pan_y: c["pan_y"].as_i64().unwrap() as i32,
            zoom: c["zoom"].as_f64().unwrap(),
            brightness: c["brightness"].as_u64().unwrap() as u8,
            filter: Filter::Lanczos,
        };
        let ours = render(&src, size, &opt, None).unwrap();
        let theirs = image::open(format!("{dir}/py_{name}.png")).unwrap().into_rgb8();
        let p = psnr(&ours, &theirs);
        println!("{name}: {p:.1} dB");
        assert!(p > 50.0, "{name}: PSNR {p:.1} dB");
    }
}

#[test]
fn jpeg_is_baseline_420_and_decodes_to_size() {
    let img = image::RgbImage::from_fn(1280, 480, |x, y| image::Rgb([(x % 256) as u8, (y % 256) as u8, 128]));
    let jpeg = encode_jpeg(img.as_raw(), 1280, 480, 88).unwrap();
    assert_eq!(oni_protocol_dims(&jpeg), Some((1280, 480)));
    assert!(jpeg.windows(2).any(|w| w == [0xFF, 0xC0]), "baseline SOF0");
}

fn oni_protocol_dims(j: &[u8]) -> Option<(u32, u32)> { let i = image::load_from_memory(j).ok()?; Some((i.width(), i.height())) }

#[test]
fn report_quality_correction_matches_python_rule() {
    let q = Pid5302ReportQuality::default();
    assert!(q.should_correct(512 * 10 - 20 + 100));
    assert!(!q.should_correct(512 * 10 - 20 + 400));
    let mut q = Pid5302ReportQuality::default();
    let (bytes, quality) = q.choose(vec![0; 5200], vec![0; 4000]);
    assert_eq!((bytes.len(), quality), (4000, 44));
}

#[test]
fn placement_matches_python_table() {
    let rows: serde_json::Value = serde_json::from_str(include_str!("fixtures/placement_table.json")).unwrap();
    let close = |a: f64, b: &serde_json::Value| (a - b.as_f64().unwrap()).abs() <= 1e-9 * (1.0 + a.abs());
    for (i, r) in rows.as_array().unwrap().iter().enumerate() {
        let (w, h) = (r["w"].as_u64().unwrap() as u32, r["h"].as_u64().unwrap() as u32);
        let size = (r["size"][0].as_u64().unwrap() as u32, r["size"][1].as_u64().unwrap() as u32);
        let mode = FitMode::parse(r["mode"].as_str().unwrap());
        let (zoom, px, py) = (r["zoom"].as_f64().unwrap(), r["pan_x"].as_i64().unwrap(), r["pan_y"].as_i64().unwrap());
        assert_eq!(transform_active(zoom, px as i32, py as i32), r["active"].as_bool().unwrap(), "row {i} active");
        let p = media_placement(w, h, size, mode, zoom, px as f64, py as f64);
        let want = &r["placement"];
        assert!(close(p.0, &want[0]) && close(p.1, &want[1]) && close(p.2, &want[2]) && close(p.3, &want[3]), "row {i} placement {p:?} vs {want}");
        match (visible_box(w, h, size, p), &r["box"]) {
            (None, serde_json::Value::Null) => {}
            (Some((cb, sb)), b) if !b.is_null() => {
                let cw: Vec<u32> = b[0].as_array().unwrap().iter().map(|v| v.as_u64().unwrap() as u32).collect();
                assert_eq!(vec![cb.0, cb.1, cb.2, cb.3], cw, "row {i} canvas box");
                assert!(close(sb.0, &b[1][0]) && close(sb.1, &b[1][1]) && close(sb.2, &b[1][2]) && close(sb.3, &b[1][3]), "row {i} source box {sb:?} vs {}", b[1]);
            }
            (ours, theirs) => panic!("row {i}: ours {ours:?} python {theirs}"),
        }
    }
}
