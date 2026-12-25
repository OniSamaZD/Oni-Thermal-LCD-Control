use thiserror::Error;

#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum UsbError {
    #[error("{0} timeout")]
    Timeout(String),
    #[error("{0}: device disconnected")]
    Disconnected(String),
    #[error("{0}: endpoint stall/general failure")]
    Stall(String),
    #[error("device re-enumerated")]
    Reenumerated,
    #[error("{0}")]
    Transport(String),
    /// A safety rule refused the operation (wrong device, failed validation, conflicting app...).
    #[error("{0}")]
    Safety(String),
}
