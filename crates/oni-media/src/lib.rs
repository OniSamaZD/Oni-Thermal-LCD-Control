//! Frame preparation, ported from `media.py`: placement (fit / fill / stretch / crop / center, free
//! pan and zoom), rotation, brightness, sensor-overlay compositing and JPEG encoding, plus the
//! bounded caches of `MediaPipeline`.

mod jpeg;
mod placement;
mod render;

pub use jpeg::{QualityProfile, Pid5302ReportQuality, encode_jpeg};
pub use placement::{CanvasBox, FitMode, Placement, SourceBox, ZOOM_MAX, ZOOM_MIN, media_placement, transform_active, visible_box};
pub use render::{Filter, RenderOptions, load_photo, render, rotate_quarter};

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
}
