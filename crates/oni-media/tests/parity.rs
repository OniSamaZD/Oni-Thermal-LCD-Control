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
