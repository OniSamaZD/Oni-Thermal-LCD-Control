//! Frame preparation, ported from `media.py`: placement (fit / fill / stretch / crop / center, free
//! pan and zoom), rotation, brightness, sensor-overlay compositing and JPEG encoding, plus the
//! bounded caches of `MediaPipeline`.

mod jpeg;
mod placement;
mod render;
pub mod ffmpeg;
pub mod pipeline;
pub mod playback;

pub use jpeg::{QualityProfile, Pid5302ReportQuality, encode_jpeg};
pub use placement::{CanvasBox, FitMode, Placement, SourceBox, ZOOM_MAX, ZOOM_MIN, media_placement, transform_active, visible_box};
pub use render::{Filter, RenderOptions, load_photo, render, rotate_quarter};
pub use pipeline::{MediaPipeline, Prepared, QUALITY_PROFILES, quality_for};
pub use playback::{FrameSource, MediaFrame, MediaKind, media_kind, open_frame_source, timeline_frame_indices};

#[derive(Debug, thiserror::Error)]
pub enum MediaError {
    #[error("image: {0}")]
    Image(#[from] image::ImageError),
    #[error("io: {0}")]
    Io(#[from] std::io::Error),
    #[error("jpeg: {0}")]
    Jpeg(String),
    #[error("resize: {0}")]
    Resize(String),
    #[error("protocol: {0}")]
    Protocol(#[from] oni_protocol::ProtocolError),
    #[error("video: {0}")]
    Video(String),
}
