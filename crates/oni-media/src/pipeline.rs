//! `media.MediaPipeline`: bounded caches around frame preparation and protocol encoding.
//!
//! * static photos: decoded+rotated source kept (one, ≤ 24 MP) so dragging/zooming re-renders
//!   without decoding; finished (preview, frame) pairs kept per transform (LRU, 8 entries);
//! * photo + sensor overlay: the fitted photo is cached (2 entries), each sensor update only
//!   composites and encodes;
//! * GIF / animated WebP: every distinct frame+transform is prepared once per loop and reused
//!   (LRU bounded by 48 MB and 512 entries);
//! * video frames: prepared on every call; PID 5302 at Q45 gets the Q44 report correction.

#![allow(clippy::type_complexity)]

use std::collections::VecDeque;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Instant, SystemTime};

use image::{RgbImage, RgbaImage};
use oni_protocol::{DeviceSpec, EncodedFrame, PID_5302, encode};

use crate::{Filter, MediaError, Pid5302ReportQuality, RenderOptions, encode_jpeg, load_photo, render, rotate_quarter};

/// `QUALITY_PROFILES`.
pub const QUALITY_PROFILES: [(&str, u8); 4] = [("Quality", 95), ("Balanced", 88), ("Performance", 75), ("Extreme FPS", 45)];

pub fn quality_for(name: &str) -> u8 { QUALITY_PROFILES.iter().find(|(n, _)| *n == name).map(|(_, q)| *q).unwrap_or(88) }

/// A prepared frame: a small preview for the UI and the encoded frame for the panel.
#[derive(Clone)]
pub struct Prepared {
    pub preview: Arc<RgbImage>,
    pub frame: Arc<EncodedFrame>,
    pub quality: u8,
    pub prepare_ms: f64,
}

#[derive(Debug, Clone, PartialEq)]
struct StaticKey {
    path: PathBuf,
    mtime: Option<SystemTime>,
    size: u64,
    device: String,
    mode: crate::FitMode,
    rotation: i32,
    quality: u8,
    pan: (i32, i32),
    zoom_milli: i64,
    brightness: u8,
}

#[derive(Debug, Clone, PartialEq)]
struct AnimKey {
    source: String,
    index: usize,
    device: String,
    mode: crate::FitMode,
    rotation: i32,
    quality: u8,
    pan: (i32, i32),
    zoom_milli: i64,
    brightness: u8,
}

#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
pub struct CacheMetrics {
    pub source_hits: u64,
    pub source_misses: u64,
    pub jpeg_skips: u64,
    pub overlay_base_hits: u64,
    pub overlay_base_misses: u64,
    pub animation_hits: u64,
    pub animation_misses: u64,
}

pub struct MediaPipeline {
    pub max_static_entries: usize,
    static_cache: VecDeque<(StaticKey, Prepared)>,
    source: Option<((PathBuf, Option<SystemTime>, u64, i32), Arc<RgbImage>)>,
    overlay_bases: VecDeque<(StaticKey, Arc<RgbImage>)>,
    animation: VecDeque<(AnimKey, Prepared, usize)>,
    animation_bytes: usize,
    pub pid5302_quality: Pid5302ReportQuality,
    pub pid5302_report_correction: bool,
    pub metrics: CacheMetrics,
    pub total_prepares: u64,
}

pub const SOURCE_CACHE_PIXELS: u64 = 24_000_000;
pub const ANIMATION_BUDGET_BYTES: usize = 48 * 1024 * 1024;
pub const ANIMATION_MAX_ENTRIES: usize = 512;

impl Default for MediaPipeline {
    fn default() -> Self { Self::new(8) }
}

fn zoom_key(z: f64) -> i64 { (z * 1000.0).round() as i64 }

fn preview_of(canvas: &RgbImage) -> RgbImage {
    let (w, h) = canvas.dimensions();
    let s = (720.0 / w as f64).min(240.0 / h as f64).min(1.0);
    image::imageops::thumbnail(canvas, ((w as f64 * s) as u32).max(1), ((h as f64 * s) as u32).max(1))
}

impl MediaPipeline {
    pub fn new(max_static_entries: usize) -> Self {
        let correction = std::env::var("ONI_LCD_PID5302_REPORT_CORRECTION").map(|v| v != "0").unwrap_or(true);
        Self {
            max_static_entries: max_static_entries.max(1), static_cache: VecDeque::new(), source: None, overlay_bases: VecDeque::new(), animation: VecDeque::new(),
            animation_bytes: 0, pid5302_quality: Pid5302ReportQuality::default(), pid5302_report_correction: correction, metrics: CacheMetrics::default(), total_prepares: 0,
        }
    }

    pub fn cache_entries(&self) -> usize { self.static_cache.len() }

    fn file_identity(path: &Path) -> Result<(PathBuf, Option<SystemTime>, u64), MediaError> {
        let meta = std::fs::metadata(path)?;
        Ok((std::fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf()), meta.modified().ok(), meta.len()))
    }

    /// The decoded, EXIF-corrected, rotated photo (one kept).
    fn source(&mut self, path: &Path, rotation: i32) -> Result<Arc<RgbImage>, MediaError> {
        let (p, mtime, size) = Self::file_identity(path)?;
        let key = (p, mtime, size, rotation.rem_euclid(360));
        if let Some((k, img)) = &self.source
            && *k == key {
                return Ok(img.clone());
            }
        let img = Arc::new(rotate_quarter(load_photo(path)?, rotation));
        if img.width() as u64 * img.height() as u64 <= SOURCE_CACHE_PIXELS {
            self.source = Some((key, img.clone()));
        }
        Ok(img)
    }

    pub fn release_source(&mut self) { self.source = None; }

    /// Drop the animation frame cache (nothing animated is playing).
    pub fn clear_animation(&mut self) {
        self.animation.clear();
        self.animation_bytes = 0;
    }

    /// True while a decoded source photo is cached.
    pub fn holds_source(&self) -> bool { self.source.is_some() }

    fn static_key(&self, path: &Path, device: &DeviceSpec, opt: &RenderOptions, rotation: i32, quality: u8) -> Result<StaticKey, MediaError> {
        let (p, mtime, size) = Self::file_identity(path)?;
        Ok(StaticKey { path: p, mtime, size, device: device.id.to_string(), mode: opt.mode, rotation: rotation.rem_euclid(360), quality, pan: (opt.pan_x, opt.pan_y), zoom_milli: zoom_key(opt.zoom), brightness: opt.brightness })
    }

    fn finish(&mut self, canvas: &RgbImage, device: &DeviceSpec, quality: u8, correct: bool, started: Instant) -> Result<Prepared, MediaError> {
        let (w, h) = canvas.dimensions();
        let mut jpeg = encode_jpeg(canvas.as_raw(), w, h, quality)?;
        let mut chosen = quality;
        if correct && device.id == PID_5302 && quality == 45 && self.pid5302_report_correction && self.pid5302_quality.should_correct(jpeg.len()) {
            let corrected = encode_jpeg(canvas.as_raw(), w, h, 44)?;
            let (bytes, q) = self.pid5302_quality.choose(jpeg, corrected);
            jpeg = bytes;
            chosen = q;
        }
        let frame = encode(device.id, &jpeg)?;
        self.total_prepares += 1;
        Ok(Prepared { preview: Arc::new(preview_of(canvas)), frame: Arc::new(frame), quality: chosen, prepare_ms: started.elapsed().as_secs_f64() * 1000.0 })
    }

    /// Static photo (cached per file identity and transform).
    pub fn prepare_static(&mut self, path: &Path, device: &DeviceSpec, opt: &RenderOptions, rotation: i32, quality: u8) -> Result<Prepared, MediaError> {
        let key = self.static_key(path, device, opt, rotation, quality)?;
        if let Some(pos) = self.static_cache.iter().position(|(k, _)| *k == key) {
            let entry = self.static_cache.remove(pos).unwrap();
            let value = entry.1.clone();
            self.static_cache.push_back(entry);
            self.metrics.source_hits += 1;
            self.metrics.jpeg_skips += 1;
            return Ok(value);
        }
        self.metrics.source_misses += 1;
        let started = Instant::now();
        let src = self.source(path, rotation)?;
        let canvas = render(&src, device.encoded_size, &RenderOptions { filter: Filter::Lanczos, ..*opt }, None)?;
        let value = self.finish(&canvas, device, quality, false, started)?;
        self.static_cache.push_back((key, value.clone()));
        while self.static_cache.len() > self.max_static_entries {
            self.static_cache.pop_front();
        }
        Ok(value)
    }

    /// Photo + live sensor overlay: the fitted photo is cached, each update composites + encodes.
    pub fn prepare_static_overlay(&mut self, path: &Path, device: &DeviceSpec, opt: &RenderOptions, rotation: i32, quality: u8, overlay: &RgbaImage) -> Result<Prepared, MediaError> {
        let started = Instant::now();
        let key = self.static_key(path, device, opt, rotation, 95)?;
        let base = if let Some((_, b)) = self.overlay_bases.iter().find(|(k, _)| *k == key) {
            self.metrics.overlay_base_hits += 1;
            b.clone()
        } else {
            self.metrics.overlay_base_misses += 1;
            let src = self.source(path, rotation)?;
            let b = Arc::new(render(&src, device.encoded_size, &RenderOptions { filter: Filter::Lanczos, ..*opt }, None)?);
            self.overlay_bases.push_back((key, b.clone()));
            while self.overlay_bases.len() > 2 {
                self.overlay_bases.pop_front();
            }
            b
        };
        let canvas = render(&base, device.encoded_size, &RenderOptions { mode: crate::FitMode::Stretch, pan_x: 0, pan_y: 0, zoom: 1.0, brightness: 100, filter: Filter::Lanczos }, Some(overlay))?;
        self.finish(&canvas, device, quality, false, started)
    }

    /// One decoded animation / video frame, not retained. `video` selects the area/bilinear filter
    /// and the PID 5302 report correction (the Python native video path).
    #[allow(clippy::too_many_arguments)]
    pub fn prepare_image(&mut self, rgb: &RgbImage, device: &DeviceSpec, opt: &RenderOptions, rotation: i32, quality: u8, overlay: Option<&RgbaImage>, video: bool) -> Result<Prepared, MediaError> {
        let started = Instant::now();
        let turned;
        let src = if rotation.rem_euclid(360) != 0 { turned = rotate_quarter(rgb.clone(), rotation); &turned } else { rgb };
        let filter = if video { Filter::Video } else { Filter::Lanczos };
        let canvas = render(src, device.encoded_size, &RenderOptions { filter, ..*opt }, overlay)?;
        self.finish(&canvas, device, quality, video, started)
    }

    /// GIF / animated WebP frame: prepared once per distinct frame + transform, then reused.
    #[allow(clippy::too_many_arguments)]
    pub fn prepare_animation_frame(&mut self, source_key: &str, index: usize, rgb: &RgbImage, device: &DeviceSpec, opt: &RenderOptions, rotation: i32, quality: u8) -> Result<Prepared, MediaError> {
        let key = AnimKey { source: source_key.to_string(), index, device: device.id.to_string(), mode: opt.mode, rotation: rotation.rem_euclid(360), quality, pan: (opt.pan_x, opt.pan_y), zoom_milli: zoom_key(opt.zoom), brightness: opt.brightness };
        if let Some(pos) = self.animation.iter().position(|(k, _, _)| *k == key) {
            let entry = self.animation.remove(pos).unwrap();
            let value = entry.1.clone();
            self.animation.push_back(entry);
            self.metrics.animation_hits += 1;
            return Ok(value);
        }
        let value = self.prepare_image(rgb, device, opt, rotation, quality, None, false)?;
        let size = value.frame.total_bytes() + (value.preview.width() * value.preview.height() * 3) as usize;
        self.metrics.animation_misses += 1;
        self.animation.push_back((key, value.clone(), size));
        self.animation_bytes += size;
        while self.animation_bytes > ANIMATION_BUDGET_BYTES || self.animation.len() > ANIMATION_MAX_ENTRIES {
            if let Some((_, _, s)) = self.animation.pop_front() {
                self.animation_bytes -= s;
            }
        }
        Ok(value)
    }

    pub fn animation_cache(&self) -> (usize, usize) { (self.animation.len(), self.animation_bytes) }

    pub fn clear(&mut self) {
        self.release_source();
        self.static_cache.clear();
        self.overlay_bases.clear();
        self.animation.clear();
        self.animation_bytes = 0;
    }
}
