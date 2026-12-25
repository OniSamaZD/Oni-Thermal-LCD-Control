//! DisplayEngine end-to-end with a fake panel: photo, GIF, video, profile apply, reconnect.
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

use image::codecs::gif::GifEncoder;
use oni_core::engine::*;
use oni_core::session::{FrameSink, SessionState};
use oni_core::settings::DisplayProfile;
use oni_protocol::{DeviceSpec, EncodedFrame, PID_5302, PID_5408, validate};

#[derive(Clone, Default)]
struct Panel { frames: Arc<AtomicUsize>, fail: Arc<AtomicBool>, invalid: Arc<AtomicUsize> }
struct Sink(Panel);
impl FrameSink for Sink {
    fn send(&mut self, f: &EncodedFrame) -> Result<usize, String> {
        if self.0.fail.load(Ordering::SeqCst) { return Err("unplugged".into()) }
        let v = validate(f);
        if !(v.valid && v.padding_zero) { self.0.invalid.fetch_add(1, Ordering::SeqCst); }
        self.0.frames.fetch_add(1, Ordering::SeqCst);
        Ok(f.total_bytes())
    }
}

fn engine(spec: oni_protocol::DeviceId, panel: &Panel) -> DisplayEngine {
    let p = panel.clone();
    DisplayEngine::new(DeviceSpec::get(spec).unwrap(), Box::new(move |_| Box::new(Sink(p.clone()))))
}

#[test]
fn photo_profile_applies_and_keepalive_holds_it() {
    let dir = tempfile::tempdir().unwrap();
    let photo = dir.path().join("p.jpg");
    image::RgbImage::from_fn(1600, 900, |x, y| image::Rgb([x as u8, y as u8, 7])).save(&photo).unwrap();
    let panel = Panel::default();
    let mut e = engine(PID_5408, &panel);
    let profile = DisplayProfile { media: photo.display().to_string(), fit_mode: "Fill".into(), desired_playback_state: "Playing".into(), playing: true, brightness: 70, ..Default::default() };
    e.apply_profile(&profile).unwrap();
    std::thread::sleep(Duration::from_millis(300));
    assert_eq!(panel.frames.load(Ordering::SeqCst), 1, "one content frame, keepalive after 2 s");
    assert_eq!(e.status().state, SessionState::Displaying);
    assert!(e.preview().is_some());
    e.update_profile(&DisplayProfile { brightness: 40, ..e.profile().clone() }).unwrap();
    std::thread::sleep(Duration::from_millis(300));
    assert_eq!(panel.frames.load(Ordering::SeqCst), 2, "brightness change resends");
    assert_eq!(panel.invalid.load(Ordering::SeqCst), 0);
    e.stop();
    assert_eq!(e.status().state, SessionState::Stopped);
}

#[test]
fn gif_plays_at_its_own_speed_and_reconnects_after_failure() {
    let dir = tempfile::tempdir().unwrap();
    let gif = dir.path().join("a.gif");
    {
        let mut enc = GifEncoder::new(std::fs::File::create(&gif).unwrap());
        enc.set_repeat(image::codecs::gif::Repeat::Infinite).unwrap();
        for i in 0..4u8 {
            enc.encode_frame(image::Frame::from_parts(image::RgbaImage::from_pixel(200, 80, image::Rgba([i * 60, 20, 200, 255])), 0, 0, image::Delay::from_numer_denom_ms(50, 1))).unwrap();
        }
    }
    let panel = Panel::default();
    let mut e = engine(PID_5302, &panel);
    e.show_media(&gif).unwrap();
    std::thread::sleep(Duration::from_millis(1000));
    let n = panel.frames.load(Ordering::SeqCst);
    eprintln!("{:?} {:?} {:?}", e.status().scheduler, e.status().session, e.status().state);
    assert!((12..=24).contains(&n), "20 FPS GIF for 1 s sent {n}");
    let st = e.status();
    assert!(st.scheduler.as_ref().unwrap().delivered >= 12);
    panel.fail.store(true, Ordering::SeqCst);
    std::thread::sleep(Duration::from_millis(200));
    assert_eq!(e.session().state(), SessionState::Error);
    panel.fail.store(false, Ordering::SeqCst);
    assert!(e.tick_reconnect());
    std::thread::sleep(Duration::from_millis(400));
    assert!(panel.frames.load(Ordering::SeqCst) > n, "resumed after reconnect");
    assert_eq!(e.status().reconnects, 1);
    e.pause();
    assert_eq!(e.desired(), Desired::Paused);
    e.shutdown();
}

#[test]
fn video_plays_through_ffmpeg() {
    let Some(ffmpeg) = oni_media::ffmpeg::locate_ffmpeg() else { return };
    let dir = tempfile::tempdir().unwrap();
    let video = dir.path().join("v.mp4");
    assert!(std::process::Command::new(&ffmpeg).args(["-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30:duration=3", "-pix_fmt", "yuv420p"]).arg(&video).status().unwrap().success());
    let panel = Panel::default();
    let mut e = engine(PID_5408, &panel);
    e.update_profile(&DisplayProfile { fps: "20".into(), ..Default::default() }).unwrap();
    e.show_media(&video).unwrap();
    std::thread::sleep(Duration::from_millis(1500));
    let n = panel.frames.load(Ordering::SeqCst);
    assert!((15..=32).contains(&n), "20 FPS target for 1.5 s sent {n}");
    assert_eq!(panel.invalid.load(Ordering::SeqCst), 0);
    e.shutdown();
}
