//! One display's runtime (the non-UI half of the Python `DisplayCard`): applies a
//! [`DisplayProfile`], prepares frames (photo, GIF/WebP, video, sensor canvas) through a
//! [`MediaPipeline`] and feeds the display's [`DisplaySession`]. Reconnects with the user's saved
//! output when the session fails (the app calls [`DisplayEngine::tick_reconnect`] every 5 s).

#![allow(clippy::type_complexity)]

use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use image::{RgbImage, RgbaImage};
use oni_media::ffmpeg::Cover;
use oni_media::{FitMode, MediaKind, MediaPipeline, Prepared, RenderOptions, media_kind, open_frame_source, quality_for, transform_active};
use oni_protocol::{DeviceSpec, EncodedFrame};

use crate::output::{OutputMode, OutputOwnership, OutputRateKind, persistence_policy, resolve_output_rate, video_transport_target};
use crate::playback::{FrameScheduler, SchedulerMetrics};
use crate::session::{DisplaySession, FrameSink, SessionMetrics, SessionState};
use crate::settings::DisplayProfile;

pub type SinkFactory = Box<dyn Fn(&'static DeviceSpec) -> Box<dyn FrameSink> + Send + Sync>;

/// Desired playback ("Playing" / "Paused" / "Stopped"), saved in the profile.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Desired {
    Playing,
    Paused,
    Stopped,
}

impl Desired {
    pub fn as_str(self) -> &'static str { match self { Self::Playing => "Playing", Self::Paused => "Paused", Self::Stopped => "Stopped" } }
    pub fn from_profile(p: &DisplayProfile) -> Self {
        match p.desired_playback_state.as_str() {
            "Playing" => Self::Playing,
            "Paused" => Self::Paused,
            "Stopped" => Self::Stopped,
            _ => if p.playing { Self::Playing } else { Self::Stopped },
        }
    }
}

#[derive(Debug, Clone)]
pub struct EngineStatus {
    pub device: String,
    pub state: SessionState,
    pub desired: Desired,
    pub media: Option<PathBuf>,
    pub kind: Option<MediaKind>,
    pub session: SessionMetrics,
    pub scheduler: Option<SchedulerMetrics>,
    pub last_prepare_ms: f64,
    pub last_quality: u8,
    pub reconnects: u64,
    pub last_error: String,
}

pub struct DisplayEngine {
    pub spec: &'static DeviceSpec,
    sinks: Arc<SinkFactory>,
    session: Arc<DisplaySession>,
    pipeline: Arc<Mutex<MediaPipeline>>,
    scheduler: Option<FrameScheduler>,
    pub ownership: OutputOwnership,
    profile: DisplayProfile,
    desired: Desired,
    media: Option<PathBuf>,
    kind: Option<MediaKind>,
    overlay: Arc<Mutex<Option<Arc<RgbaImage>>>>,
    last: Arc<Mutex<(f64, u8, Option<Arc<RgbImage>>)>>,
    pub timeline_epoch: Option<Instant>,
    reconnects: u64,
    last_error: String,
    pub auto_reconnect: bool,
    /// Background (no window): keep only what re-sending needs. A static photo's decoded source is
    /// released right after its frame is encoded (the next zoom/pan edit decodes it again).
    lean: bool,
}

fn options(p: &DisplayProfile) -> RenderOptions {
    RenderOptions { mode: FitMode::parse(&p.fit_mode), pan_x: p.pan_x as i32, pan_y: p.pan_y as i32, zoom: p.zoom, brightness: p.brightness.clamp(0, 100) as u8, ..Default::default() }
}

fn new_session(spec: &'static DeviceSpec, sinks: &SinkFactory) -> Arc<DisplaySession> { Arc::new(DisplaySession::new(spec.id.to_string(), sinks(spec), None, persistence_policy(&spec.id.to_string()))) }

impl DisplayEngine {
    pub fn new(spec: &'static DeviceSpec, sinks: SinkFactory) -> Self {
        let sinks = Arc::new(sinks);
        Self {
            spec, session: new_session(spec, &sinks), sinks, pipeline: Arc::new(Mutex::new(MediaPipeline::default())), scheduler: None, ownership: OutputOwnership::default(),
            profile: DisplayProfile::default(), desired: Desired::Stopped, media: None, kind: None, overlay: Arc::new(Mutex::new(None)),
            last: Arc::new(Mutex::new((0.0, 0, None))), timeline_epoch: None, reconnects: 0, last_error: String::new(), auto_reconnect: true, lean: false,
        }
    }

    pub fn device_id(&self) -> String { self.spec.id.to_string() }
    pub fn session(&self) -> &Arc<DisplaySession> { &self.session }
    pub fn profile(&self) -> &DisplayProfile { &self.profile }
    pub fn desired(&self) -> Desired { self.desired }

    /// Latest preview (UI thumbnail of what was last prepared).
    pub fn preview(&self) -> Option<Arc<RgbImage>> { self.last.lock().unwrap().2.clone() }

    pub fn status(&self) -> EngineStatus {
        let last = self.last.lock().unwrap();
        EngineStatus {
            device: self.device_id(), state: self.session.state(), desired: self.desired, media: self.media.clone(), kind: self.kind, session: self.session.metrics(),
            scheduler: self.scheduler.as_ref().map(FrameScheduler::metrics), last_prepare_ms: last.0, last_quality: last.1, reconnects: self.reconnects, last_error: self.last_error.clone(),
        }
    }

    fn quality(&self) -> u8 { quality_for(&self.profile.quality) }

    fn publish(&self, p: &Prepared, immediate: bool) {
        *self.last.lock().unwrap() = (p.prepare_ms, p.quality, Some(p.preview.clone()));
        self.session.set_media(p.frame.clone(), false, immediate);
    }

    /// Sensor overlay for "Sensor + Media" (None removes it). Static photos are re-composited now.
    pub fn set_overlay(&mut self, overlay: Option<Arc<RgbaImage>>) -> Result<(), String> {
        *self.overlay.lock().unwrap() = overlay;
        if self.kind == Some(MediaKind::Photo) && self.desired == Desired::Playing {
            return self.show_photo();
        }
        Ok(())
    }

    /// Apply a saved profile: transform, quality, FPS, output mode, media and desired playback.
    pub fn apply_profile(&mut self, profile: &DisplayProfile) -> Result<(), String> {
        self.profile = profile.clone();
        let desired = Desired::from_profile(profile);
        let mode = OutputMode::parse(&profile.output_mode).unwrap_or(OutputMode::Media);
        self.ownership.transition(if desired == Desired::Playing { mode } else { OutputMode::Stopped });
        if profile.media.is_empty() || !Path::new(&profile.media).is_file() {
            self.media = None;
            self.kind = None;
            self.desired = desired;
            return Ok(());
        }
        self.load(Path::new(&profile.media))?;
        match desired {
            Desired::Playing if matches!(mode, OutputMode::Media | OutputMode::MediaWithSensorOverlay) => self.play(),
            _ => { self.desired = desired; Ok(()) }
        }
    }

    /// Choose media without starting output.
    pub fn load(&mut self, path: &Path) -> Result<MediaKind, String> {
        let kind = media_kind(path).ok_or_else(|| format!("unsupported media: {}", path.display()))?;
        if self.media.as_deref() != Some(path) {
            self.stop_scheduler();
        }
        self.media = Some(path.to_path_buf());
        self.kind = Some(kind);
        self.profile.media = path.display().to_string();
        Ok(kind)
    }

    /// Choose and show in one step.
    pub fn show_media(&mut self, path: &Path) -> Result<(), String> {
        self.load(path)?;
        if !matches!(self.ownership.lease().mode, OutputMode::Media | OutputMode::MediaWithSensorOverlay) {
            self.ownership.transition(OutputMode::Media);
            self.profile.output_mode = "media".into();
        }
        self.play()
    }

    pub fn play(&mut self) -> Result<(), String> {
        let Some(kind) = self.kind else { return Err("no media selected".into()) };
        self.desired = Desired::Playing;
        self.profile.desired_playback_state = "Playing".into();
        self.profile.playing = true;
        if self.ownership.lease().mode == OutputMode::Stopped {
            self.ownership.transition(OutputMode::Media);
        }
        self.session.play();
        let r = match kind {
            MediaKind::Photo => self.show_photo(),
            MediaKind::Animation | MediaKind::Video => self.start_animated(),
        };
        if let Err(e) = &r {
            self.last_error = e.clone();
        }
        r
    }

    fn show_photo(&mut self) -> Result<(), String> {
        self.stop_scheduler();
        let path = self.media.clone().ok_or("no media")?;
        let rate = resolve_output_rate(&self.profile.fps, &self.device_id(), false, &self.profile.quality).map_err(|e| e.to_string())?;
        self.session.set_refresh_interval(rate.interval_seconds())?;
        let overlay = self.overlay.lock().unwrap().clone();
        let opts = options(&self.profile);
        let mut pipe = self.pipeline.lock().unwrap();
        let prepared = match (&overlay, self.ownership.lease().mode) {
            (Some(o), OutputMode::MediaWithSensorOverlay) => pipe.prepare_static_overlay(&path, self.spec, &opts, self.profile.rotation as i32, self.quality(), o),
            _ => pipe.prepare_static(&path, self.spec, &opts, self.profile.rotation as i32, self.quality()),
        }
        .map_err(|e| e.to_string())?;
        if self.lean {
            pipe.release_source();
        }
        drop(pipe);
        self.publish(&prepared, true);
        Ok(())
    }

    /// Background mode on/off. Turning it on also drops what is only kept for fast edits now
    /// (decoded photo source; animation frame cache when nothing animated is playing).
    pub fn set_lean(&mut self, lean: bool) {
        self.lean = lean;
        if lean {
            self.trim_memory();
        }
    }

    pub fn is_lean(&self) -> bool { self.lean }

    /// True while the pipeline keeps a decoded source photo (tests / diagnostics).
    pub fn holds_source(&self) -> bool { self.pipeline.lock().unwrap().holds_source() }

    /// Free caches that only speed up edits; the held frame and any running playback are untouched.
    pub fn trim_memory(&mut self) {
        let mut pipe = self.pipeline.lock().unwrap();
        pipe.release_source();
        if self.scheduler.is_none() {
            pipe.clear_animation();
        }
    }

    fn start_animated(&mut self) -> Result<(), String> {
        if let Some(s) = &self.scheduler
            && s.is_active() {
                s.resume();
                return Ok(());
            }
        self.stop_scheduler();
        let path = self.media.clone().ok_or("no media")?;
        let device = self.device_id();
        let rate = resolve_output_rate(&self.profile.fps, &device, true, &self.profile.quality).map_err(|e| e.to_string())?;
        let output_target = rate.fps.unwrap_or_else(|| video_transport_target(&device, &self.profile.quality));
        self.session.set_refresh_interval(rate.interval_seconds())?;
        let opts = options(&self.profile);
        let cover = if transform_active(opts.zoom, opts.pan_x, opts.pan_y) { Cover::Free } else if matches!(opts.mode, FitMode::Fill | FitMode::Crop) { Cover::Fill } else { Cover::Letterbox };
        let looped = true;
        let source = open_frame_source(&path, looped, self.spec.encoded_size, Some(output_target), cover).map_err(|e| e.to_string())?;
        let fps = match rate.kind { OutputRateKind::Automatic | OutputRateKind::Maximum | OutputRateKind::EventDriven => None, OutputRateKind::Fixed => rate.fps };
        let (pipeline, session, spec, last, overlay) = (self.pipeline.clone(), self.session.clone(), self.spec, self.last.clone(), self.overlay.clone());
        let is_video = self.kind == Some(MediaKind::Video);
        let source_key = format!("{}", path.display());
        let rotation = self.profile.rotation as i32;
        let quality = self.quality();
        let overlay_mode = self.ownership.lease().mode == OutputMode::MediaWithSensorOverlay;
        // The decoder already produced the LCD-sized picture for untouched media; render is then a copy.
        let frame_opts = if cover == Cover::Free { opts } else { RenderOptions { mode: FitMode::Stretch, pan_x: 0, pan_y: 0, zoom: 1.0, ..opts } };
        let deliver: crate::playback::Deliver = Box::new(move |frame| {
            let ov = if overlay_mode { overlay.lock().unwrap().clone() } else { None };
            let mut pipe = pipeline.lock().unwrap();
            let prepared = if is_video || ov.is_some() {
                pipe.prepare_image(&frame.image, spec, if is_video { &frame_opts } else { &opts }, if is_video { 0 } else { rotation }, quality, ov.as_deref(), is_video)
            } else {
                pipe.prepare_animation_frame(&source_key, frame.index, &frame.image, spec, &opts, rotation, quality)
            }
            .map_err(|e| e.to_string())?;
            drop(pipe);
            *last.lock().unwrap() = (prepared.prepare_ms, prepared.quality, Some(prepared.preview.clone()));
            session.set_media(prepared.frame.clone(), false, false);
            Ok(())
        });
        self.scheduler = Some(FrameScheduler::start(source, deliver, fps, self.timeline_epoch.take(), false)?);
        Ok(())
    }

    /// Show an already rendered canvas (hardware-monitor / sensor-theme output).
    pub fn show_canvas(&mut self, canvas: &RgbImage) -> Result<Arc<EncodedFrame>, String> {
        let opts = RenderOptions { mode: FitMode::Stretch, brightness: self.profile.brightness.clamp(0, 100) as u8, ..Default::default() };
        let prepared = self.pipeline.lock().unwrap().prepare_image(canvas, self.spec, &opts, 0, self.quality(), None, false).map_err(|e| e.to_string())?;
        if !self.session.is_running() {
            self.session.play();
        }
        self.publish(&prepared, false);
        Ok(prepared.frame)
    }

    pub fn pause(&mut self) {
        self.desired = Desired::Paused;
        self.profile.desired_playback_state = "Paused".into();
        self.profile.playing = false;
        if let Some(s) = &self.scheduler {
            s.pause();
        }
        self.session.pause();
    }

    pub fn stop(&mut self) {
        self.desired = Desired::Stopped;
        self.profile.desired_playback_state = "Stopped".into();
        self.profile.playing = false;
        self.ownership.transition(OutputMode::Stopped);
        self.stop_scheduler();
        self.session.stop(Duration::from_secs(2));
    }

    fn stop_scheduler(&mut self) {
        if let Some(mut s) = self.scheduler.take() {
            s.stop(Duration::from_secs(2));
        }
    }

    /// Transform / quality / brightness / FPS change: re-prepare and resend.
    pub fn update_profile(&mut self, profile: &DisplayProfile) -> Result<(), String> {
        let restart = profile.fps != self.profile.fps || profile.quality != self.profile.quality || profile.fit_mode != self.profile.fit_mode || profile.rotation != self.profile.rotation
            || profile.pan_x != self.profile.pan_x || profile.pan_y != self.profile.pan_y || (profile.zoom - self.profile.zoom).abs() > 1e-9 || profile.brightness != self.profile.brightness;
        let media = profile.media.clone();
        self.profile = DisplayProfile { media: self.profile.media.clone(), ..profile.clone() };
        if !media.is_empty() && Some(Path::new(&media)) != self.media.as_deref() {
            return self.show_media(Path::new(&media));
        }
        if restart && self.desired == Desired::Playing {
            if self.kind != Some(MediaKind::Photo) {
                self.stop_scheduler();
            }
            return self.play();
        }
        Ok(())
    }

    /// Reconnect: a fresh session from a fresh validated handle; resume the saved output.
    pub fn reconnect(&mut self) -> Result<(), String> {
        self.stop_scheduler();
        self.session.stop(Duration::from_secs(2));
        self.session = new_session(self.spec, &self.sinks);
        self.reconnects += 1;
        if self.desired == Desired::Playing && self.media.is_some() && matches!(self.ownership.lease().mode, OutputMode::Media | OutputMode::MediaWithSensorOverlay) {
            return self.play();
        }
        Ok(())
    }

    /// Called periodically: reconnect when auto-reconnect is on and the session failed.
    pub fn tick_reconnect(&mut self) -> bool {
        if self.auto_reconnect && self.session.state() == SessionState::Error && self.desired == Desired::Playing {
            self.last_error = self.session.metrics().last_error;
            let _ = self.reconnect();
            return true;
        }
        false
    }

    pub fn shutdown(&mut self) {
        self.stop_scheduler();
        self.session.stop(Duration::from_secs(2));
        self.pipeline.lock().unwrap().clear();
    }
}

impl Drop for DisplayEngine {
    fn drop(&mut self) { self.shutdown(); }
}
