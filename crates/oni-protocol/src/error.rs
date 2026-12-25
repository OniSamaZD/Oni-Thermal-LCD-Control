use thiserror::Error;

#[derive(Debug, Error, PartialEq, Eq)]
pub enum ProtocolError {
    #[error("complete JPEG SOI/EOI required")]
    NotAJpeg,
    #[error("JPEG must be {0}x{1}")]
    WrongDimensions(u32, u32),
    #[error("unsupported device {0}")]
    UnsupportedDevice(String),
    #[error("{0}")]
    Readiness(&'static str),
}
