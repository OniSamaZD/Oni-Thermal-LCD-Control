//! prepare = render (placement + resample + brightness) + JPEG, per LCD size, mode and source kind.
//! `cargo bench -p oni-media --bench prepare`
use criterion::{BenchmarkId, Criterion, criterion_group, criterion_main};
use image::RgbImage;
use oni_media::*;

fn source(w: u32, h: u32) -> RgbImage {
    RgbImage::from_fn(w, h, |x, y| image::Rgb([(x * 255 / w) as u8, (y * 255 / h) as u8, ((x ^ y) & 0xFF) as u8]))
}

fn bench(c: &mut Criterion) {
    let photo = source(4032, 3024);
    let video = source(1920, 1080);
    let lcds = [("5408", (1920u32, 462u32)), ("5302", (1280, 480))];
    let modes = [("fit", FitMode::Fit, 1.0, 0), ("fill", FitMode::Fill, 1.0, 0), ("stretch", FitMode::Stretch, 1.0, 0), ("zoom", FitMode::Fit, 1.6, 120)];
    let mut g = c.benchmark_group("prepare");
    g.sample_size(10);
    for (lcd, size) in lcds {
        for (name, mode, zoom, pan) in modes {
            for (kind, src, filter, quality) in [("photo", &photo, Filter::Lanczos, QualityProfile::Balanced), ("video", &video, Filter::Video, QualityProfile::ExtremeFps)] {
                let opt = RenderOptions { mode, zoom, pan_x: pan, pan_y: 0, brightness: 90, filter };
                g.bench_with_input(BenchmarkId::new(format!("{lcd}/{kind}"), name), &opt, |b, opt| {
                    b.iter(|| {
                        let canvas = render(src, size, opt, None).unwrap();
                        encode_jpeg(canvas.as_raw(), canvas.width(), canvas.height(), quality.jpeg_quality()).unwrap()
                    })
                });
            }
        }
        let canvas = render(&video, size, &RenderOptions::default(), None).unwrap();
        g.bench_function(BenchmarkId::new(format!("{lcd}/jpeg-only"), "q88"), |b| b.iter(|| encode_jpeg(canvas.as_raw(), canvas.width(), canvas.height(), 88).unwrap()));
    }
    g.finish();
}

criterion_group!(benches, bench);
criterion_main!(benches);
