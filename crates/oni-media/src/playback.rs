//! Frame sources for animated media (`playback.py`): GIF / animated WebP decoded lazily with the
//! image crate (only the current frame is kept), video through the FFmpeg helper.

use std::fs::File;
use std::io::BufReader;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use image::codecs::gif::GifDecoder;
use image::codecs::webp::WebPDecoder;
use image::{AnimationDecoder, Frames, RgbImage};

use crate::MediaError;
use crate::ffmpeg::{Cover, FfmpegProcess, locate_ffmpeg};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MediaKind {
    Photo,
    Animation,
    Video,
}

pub const PHOTO_EXTENSIONS: [&str; 7] = ["jpg", "jpeg", "png", "bmp", "tif", "tiff", "webp"];
pub const ANIMATION_EXTENSIONS: [&str; 2] = ["gif", "webp"];
pub const VIDEO_EXTENSIONS: [&str; 6] = ["mp4", "webm", "mkv", "mov", "avi", "m4v"];

/// Kind by extension; a single-frame GIF/WebP counts as a photo.
pub fn media_kind(path: &Path) -> Option<MediaKind> {
    let ext = path.extension()?.to_str()?.to_lowercase();
    if VIDEO_EXTENSIONS.contains(&ext.as_str()) {
        return Some(MediaKind::Video);
    }
    if ANIMATION_EXTENSIONS.contains(&ext.as_str()) {
        return Some(if AnimationSource::open(path, false).map(|s| s.animated).unwrap_or(false) { MediaKind::Animation } else { MediaKind::Photo });
    }
    PHOTO_EXTENSIONS.contains(&ext.as_str()).then_some(MediaKind::Photo)
}

/// Timeline-correct frame selection: output FPS never changes duration.
pub fn timeline_frame_indices(source_fps: f64, target_fps: f64, duration_seconds: f64) -> Result<Vec<usize>, MediaError> {
    if source_fps <= 0.0 || target_fps <= 0.0 || duration_seconds <= 0.0 {
        return Err(MediaError::Video("FPS and duration must be positive".into()));
    }
    let count = ((duration_seconds * target_fps).round() as usize).max(1);
    let maximum = ((duration_seconds * source_fps).round() as i64 - 1).max(0) as usize;
    Ok((0..count).map(|i| maximum.min((i as f64 * source_fps / target_fps) as usize)).collect())
}

#[derive(Clone)]
pub struct MediaFrame {
    pub image: Arc<RgbImage>,
    pub duration_seconds: f64,
    pub index: usize,
    /// Monotonic presentation time; never goes back across loops for video, restarts per loop for GIF.
    pub pts_seconds: f64,
}

pub trait FrameSource: Send {
    fn next_frame(&mut self) -> Option<MediaFrame>;
    /// Skip up to `count` frames cheaply; sequential pipes return 0 (the scheduler rebases instead).
    fn skip(&mut self, count: usize) -> usize;
    fn sequential_stream(&self) -> bool { false }
    fn backend(&self) -> &str;
    fn close(&mut self);
}

enum Decoder {
    Gif(Frames<'static>),
}

// SAFETY: `Frames` boxes the concrete GifDecoder<BufReader<File>> / WebPDecoder<BufReader<File>>
// frame iterators, which own only Send data (a file reader and plain buffers); the box merely
// erases the Send bound. The decoder is used by one thread at a time (moved, never shared).
unsafe impl Send for Decoder {}

/// GIF / animated WebP, lazily decoded.
pub struct AnimationSource {
    path: PathBuf,
    looped: bool,
    frames: Option<Decoder>,
    pending: Option<image::Frame>,
    pub animated: bool,
    index: usize,
    pts: f64,
}

fn open_frames(path: &Path) -> Result<Frames<'static>, MediaError> {
    let reader = BufReader::new(File::open(path)?);
    let ext = path.extension().and_then(|e| e.to_str()).unwrap_or("").to_lowercase();
    Ok(if ext == "webp" { WebPDecoder::new(reader)?.into_frames() } else { GifDecoder::new(reader)?.into_frames() })
}

impl AnimationSource {
    pub fn open(path: &Path, looped: bool) -> Result<Self, MediaError> {
        let mut frames = open_frames(path)?;
        let first = frames.next().transpose()?;
        let second = frames.next().transpose()?;
        let animated = first.is_some() && second.is_some();
        let mut s = Self { path: path.to_path_buf(), looped, frames: None, pending: None, animated, index: 0, pts: 0.0 };
        // restart so the first next_frame returns frame 0 (keeps only one decoded frame around)
        drop((first, second));
        s.frames = Some(Decoder::Gif(open_frames(path)?));
        Ok(s)
    }

    fn raw_next(&mut self) -> Option<image::Frame> {
        if let Some(f) = self.pending.take() {
            return Some(f);
        }
        let Decoder::Gif(frames) = self.frames.as_mut()?;
        match frames.next() {
            Some(Ok(f)) => Some(f),
            _ if self.looped && self.index > 0 => {
                self.frames = open_frames(&self.path).ok().map(Decoder::Gif);
                self.index = 0;
                self.pts = 0.0;
                let Decoder::Gif(frames) = self.frames.as_mut()?;
                frames.next().and_then(Result::ok)
            }
            _ => None,
        }
    }

    fn delay_seconds(f: &image::Frame) -> f64 {
        let (n, d) = f.delay().numer_denom_ms();
        let ms = if d == 0 { 100.0 } else { n as f64 / d as f64 };
        (ms / 1000.0).max(0.01)
    }
}

impl FrameSource for AnimationSource {
    fn next_frame(&mut self) -> Option<MediaFrame> {
        let f = self.raw_next()?;
        let duration = Self::delay_seconds(&f);
        let rgb = image::DynamicImage::ImageRgba8(f.into_buffer()).into_rgb8();
        let frame = MediaFrame { image: Arc::new(rgb), duration_seconds: duration, index: self.index, pts_seconds: self.pts };
        self.index += 1;
        self.pts += duration;
        Some(frame)
    }
    fn skip(&mut self, count: usize) -> usize {
        let mut skipped = 0;
        for _ in 0..count {
            let Some(f) = self.raw_next() else { break };
            self.pts += Self::delay_seconds(&f);
            self.index += 1;
            skipped += 1;
        }
        skipped
    }
    fn backend(&self) -> &str { "image (GIF/WebP)" }
    fn close(&mut self) { self.frames = None; self.pending = None; }
}

/// Video through the FFmpeg helper (sequential pipe).
pub struct VideoSource {
    process: FfmpegProcess,
    index: usize,
}

impl VideoSource {
    pub fn open(path: &Path, decode_size: (u32, u32), looped: bool, output_fps: Option<f64>, cover: Cover) -> Result<Self, MediaError> {
        let exe = locate_ffmpeg().ok_or_else(|| MediaError::Video("ffmpeg executable is unavailable".into()))?;
        let hw = std::env::var("ONI_LCD_HW_DECODE").ok().filter(|s| !s.is_empty());
        Ok(Self { process: FfmpegProcess::spawn(&exe, path, decode_size, looped, output_fps, cover, hw.as_deref())?, index: 0 })
    }
    pub fn fps(&self) -> f64 { self.process.fps }
    pub fn size(&self) -> (u32, u32) { (self.process.width, self.process.height) }
}

impl FrameSource for VideoSource {
    fn next_frame(&mut self) -> Option<MediaFrame> {
        let data = self.process.read_frame()?;
        let img = RgbImage::from_raw(self.process.width, self.process.height, data)?;
        let fps = self.process.fps;
        let f = MediaFrame { image: Arc::new(img), duration_seconds: 1.0 / fps, index: self.index, pts_seconds: self.index as f64 / fps };
        self.index += 1;
        Some(f)
    }
    fn skip(&mut self, count: usize) -> usize {
        let mut n = 0;
        while n < count && self.process.read_frame().is_some() {
            self.index += 1;
            n += 1;
        }
        n
    }
    fn sequential_stream(&self) -> bool { true }
    fn backend(&self) -> &str { &self.process.backend }
    fn close(&mut self) { self.process.close() }
}

/// `open_frame_source`: animated GIF/WebP or video; `decode_size` is the LCD size.
pub fn open_frame_source(path: &Path, looped: bool, decode_size: (u32, u32), output_fps: Option<f64>, cover: Cover) -> Result<Box<dyn FrameSource>, MediaError> {
    if !path.is_file() {
        return Err(MediaError::Io(std::io::Error::new(std::io::ErrorKind::NotFound, format!("file not found: {}", path.display()))));
    }
    let ext = path.extension().and_then(|e| e.to_str()).unwrap_or("").to_lowercase();
    if ANIMATION_EXTENSIONS.contains(&ext.as_str()) {
        let s = AnimationSource::open(path, looped)?;
        if s.animated {
            return Ok(Box::new(s));
        }
    }
    if VIDEO_EXTENSIONS.contains(&ext.as_str()) {
        return Ok(Box::new(VideoSource::open(path, decode_size, looped, output_fps, cover)?));
    }
    Err(MediaError::Video(format!("not animated/video media: .{ext}")))
}
