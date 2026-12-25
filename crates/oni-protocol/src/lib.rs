//! Frame encoders, validators and session constants for the reviewed Thermalright LCDs.
//!
//! Every byte here matches the Python implementation (`encoder.py`, `reviewed_devices.py`,
//! `live_state.validate_ready`). The golden tests in `tests/` compare against frames produced by it.

mod device;
mod error;
mod frame;
mod jpeg;

pub use device::{DeviceId, DeviceSpec, Lifecycle, ReadyFields, Transport, validate_ready, PID_5302, PID_5408, REVIEWED};
pub use error::ProtocolError;
pub use frame::{EncodedFrame, Validation, encode, encode_5302, encode_5408, jpeg_payload, validate};
pub use jpeg::jpeg_dimensions;
