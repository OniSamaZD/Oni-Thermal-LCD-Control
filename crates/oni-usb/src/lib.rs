//! Transports for the reviewed panels and the validated long-lived session that sends frames.
//!
//! Mirrors `device_connection.GeneratedFrameConnection` + `live_state.RealUsbTransport` +
//! `windows_hid.RealHidTransport`: capture-derived initialization and readiness, an independent
//! protocol check before every frame, the exact PID 5408 ACK, fail-closed on any error and
//! no automatic retries (the next frame reopens from a fresh, validated handle).

mod error;
mod session;
#[cfg(windows)]
pub mod windows;

pub use error::UsbError;
pub use session::{Connection, FrameMetric, Link, LinkFactory, Timeouts};

#[cfg(windows)]
pub use windows::{SystemLinkFactory, discover, thermalright_conflicts, Discovered};
