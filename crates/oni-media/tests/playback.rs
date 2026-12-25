//! Animation / video sources and pipeline caches.
use std::path::Path;

use image::codecs::gif::{GifEncoder, Repeat};
use image::{Delay, Frame, RgbaImage};
use oni_media::ffmpeg::{Cover, locate_ffmpeg};
use oni_media::*;
use oni_protocol::{DeviceSpec, PID_5302, PID_5408, validate};

fn write_gif(path: &Path, frames: usize, delay_ms: u32) {
    let file = std::fs::File::create(path).unwrap();
    let mut enc = GifEncoder::new(file);
    enc.set_repeat(Repeat::Infinite).unwrap();
    for i in 0..frames {
        let img = RgbaImage::from_fn(64, 32, |x, _| image::Rgba([(i * 40) as u8, x as u8 * 4, 128, 255]));
        enc.encode_frame(Frame::from_parts(img, 0, 0, Delay::from_numer_denom_ms(delay_ms, 1))).unwrap();
    }
}

#[test]
fn gif_is_animation_and_loops_with_frame_durations() {
    let dir = tempfile::tempdir().unwrap();
    let gif = dir.path().join("a.gif");
    write_gif(&gif, 3, 70);
    assert_eq!(media_kind(&gif), Some(MediaKind::Animation));
    let one = dir.path().join("one.gif");
    write_gif(&one, 1, 70);
    assert_eq!(media_kind(&one), Some(MediaKind::Photo));
    let mut src = open_frame_source(&gif, true, (1280, 480), None, Cover::Letterbox).unwrap();
    let frames: Vec<_> = (0..7).map(|_| src.next_frame().unwrap()).collect();
    assert_eq!(frames.iter().map(|f| f.index).collect::<Vec<_>>(), [0, 1, 2, 0, 1, 2, 0]);
    assert!((frames[1].pts_seconds - 0.07).abs() < 1e-9);
    assert!((frames[0].duration_seconds - 0.07).abs() < 1e-9);
    assert_eq!(frames[3].pts_seconds, 0.0, "pts restarts per loop");
    let mut once = open_frame_source(&gif, false, (1280, 480), None, Cover::Letterbox).unwrap();
    assert_eq!((0..5).filter_map(|_| once.next_frame()).count(), 3);
}

#[test]
fn timeline_indices_keep_duration() {
    assert_eq!(timeline_frame_indices(60.0, 30.0, 0.1).unwrap(), vec![0, 2, 4]);
    assert_eq!(timeline_frame_indices(24.0, 60.0, 0.1).unwrap(), vec![0, 0, 0, 1, 1, 1]);
    assert!(timeline_frame_indices(0.0, 30.0, 1.0).is_err());
}

#[test]
fn pipeline_caches_static_and_animation_frames() {
    let dir = tempfile::tempdir().unwrap();
    let photo = dir.path().join("p.png");
    image::RgbImage::from_fn(800, 600, |x, y| image::Rgb([x as u8, y as u8, 99])).save(&photo).unwrap();
    let spec = DeviceSpec::get(PID_5408).unwrap();
    let mut pipe = MediaPipeline::default();
    let opts = RenderOptions { mode: FitMode::Fill, ..Default::default() };
    let a = pipe.prepare_static(&photo, spec, &opts, 0, 88).unwrap();
    let b = pipe.prepare_static(&photo, spec, &opts, 0, 88).unwrap();
    assert!(std::sync::Arc::ptr_eq(&a.frame, &b.frame), "cache hit returns the same frame");
    assert_eq!(pipe.metrics.source_hits, 1);
    let v = validate(&a.frame);
    assert!(v.valid && v.padding_zero);
    assert_eq!(a.preview.dimensions(), (720, 173));
    let c = pipe.prepare_static(&photo, spec, &RenderOptions { zoom: 1.5, ..opts }, 0, 88).unwrap();
    assert!(!std::sync::Arc::ptr_eq(&a.frame, &c.frame));
    let rgb = image::RgbImage::new(320, 200);
    let s2 = DeviceSpec::get(PID_5302).unwrap();
    let f1 = pipe.prepare_animation_frame("x.gif", 0, &rgb, s2, &opts, 0, 75).unwrap();
    let f2 = pipe.prepare_animation_frame("x.gif", 0, &rgb, s2, &opts, 0, 75).unwrap();
    assert!(std::sync::Arc::ptr_eq(&f1.frame, &f2.frame));
    assert_eq!(pipe.metrics.animation_hits, 1);
    pipe.clear();
    assert_eq!(pipe.cache_entries(), 0);
}

#[test]
fn pid5302_q45_report_correction_applies_to_video_frames_only() {
    let spec = DeviceSpec::get(PID_5302).unwrap();
    let mut pipe = MediaPipeline::default();
    let opts = RenderOptions { mode: FitMode::Stretch, ..Default::default() };
    let mut corrected = 0;
    for seed in 0..40u32 {
        let rgb = image::RgbImage::from_fn(1280, 480, |x, y| image::Rgb([((x * 7 + y * seed) % 251) as u8, ((x ^ y) % 253) as u8, (seed * 9) as u8]));
        let p = pipe.prepare_image(&rgb, spec, &opts, 0, 45, None, true).unwrap();
        if p.quality == 44 { corrected += 1; }
    }
    assert!(pipe.pid5302_quality.corrective_encodes > 0);
    assert_eq!(pipe.pid5302_quality.corrections_used, corrected);
    let p = pipe.prepare_image(&image::RgbImage::new(1280, 480), spec, &opts, 0, 45, None, false).unwrap();
    assert_eq!(p.quality, 45);
}

#[test]
fn ffmpeg_video_source_decodes_lcd_sized_frames() {
    let Some(ffmpeg) = locate_ffmpeg() else { eprintln!("ffmpeg not found; skipped"); return };
    let dir = tempfile::tempdir().unwrap();
    let video = dir.path().join("t.mp4");
    let ok = std::process::Command::new(&ffmpeg).args(["-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=1", "-pix_fmt", "yuv420p"]).arg(&video).status().unwrap().success();
    assert!(ok);
    assert_eq!(media_kind(&video), Some(MediaKind::Video));
    for (cover, size) in [(Cover::Fill, (1280, 480)), (Cover::Letterbox, (1920, 462)), (Cover::Free, (1920, 462))] {
        let mut src = open_frame_source(&video, false, size, Some(10.0), cover).unwrap();
        assert!(src.sequential_stream());
        let frames: Vec<_> = std::iter::from_fn(|| src.next_frame()).collect();
        assert!((9..=11).contains(&frames.len()), "{cover:?}: {} frames at 10 FPS for 1 s", frames.len());
        let want = if cover == Cover::Free { (640, 360) } else { size }; // free never upscales
        assert_eq!(frames[0].image.dimensions(), want, "{cover:?}");
        assert!((frames[1].pts_seconds - 0.1).abs() < 1e-9);
        src.close();
    }
    let mut looped = open_frame_source(&video, true, (1280, 480), Some(25.0), Cover::Fill).unwrap();
    assert_eq!((0..40).filter_map(|_| looped.next_frame()).count(), 40, "stream_loop keeps producing");
}
