use crate::ProtocolError;

/// "vvvv:pppp" identity of a reviewed panel.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct DeviceId {
    pub vid: u16,
    pub pid: u16,
}

impl DeviceId {
    pub const fn new(vid: u16, pid: u16) -> Self { Self { vid, pid } }
    pub fn parse(text: &str) -> Option<Self> {
        let (v, p) = text.split_once(':')?;
        Some(Self { vid: u16::from_str_radix(v, 16).ok()?, pid: u16::from_str_radix(p, 16).ok()? })
    }
}

impl std::fmt::Display for DeviceId {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result { write!(f, "{:04x}:{:04x}", self.vid, self.pid) }
}

pub const PID_5408: DeviceId = DeviceId::new(0x0416, 0x5408);
pub const PID_5302: DeviceId = DeviceId::new(0x0416, 0x5302);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Transport {
    /// WinUSB bulk pipes on interface 0 (GUID-registered device interface).
    WinUsb { interface_guid: &'static str, out_endpoint: u8, in_endpoint: u8 },
    /// HID MI_00, report ID 0. Report sizes include the report ID byte.
    Hid { interface_tag: &'static str, input_report_bytes: u16, output_report_bytes: u16 },
}

/// Reviewed public definition (no machine-specific IDs; those are discovered at runtime).
#[derive(Debug, Clone, Copy)]
pub struct DeviceSpec {
    pub id: DeviceId,
    pub manufacturer: &'static str,
    pub model: &'static str,
    /// JPEG size the panel accepts.
    pub encoded_size: (u32, u32),
    /// Physical size the panel reports.
    pub nominal_size: (u32, u32),
    pub transport: Transport,
    /// Size of one host write (5408: 4096-byte bulk transfer, 5302: 512-byte report payload).
    pub host_payload_size: usize,
    pub frame_ack_required: bool,
    pub physical_profile_id: &'static str,
    pub maximum_fps: u32,
}

pub const REVIEWED: [DeviceSpec; 2] = [
    DeviceSpec {
        id: PID_5408, manufacturer: "Thermalright", model: "Trofeo Vision 9.16 LCD",
        encoded_size: (1920, 462), nominal_size: (1920, 480),
        transport: Transport::WinUsb { interface_guid: "{3876E417-E089-4BCC-BBF8-47ABA55E46FB}", out_endpoint: 0x09, in_endpoint: 0x81 },
        host_payload_size: 4096, frame_ack_required: true, physical_profile_id: "trofeo-vision-916", maximum_fps: 30,
    },
    DeviceSpec {
        id: PID_5302, manufacturer: "Thermalright", model: "Trofeo Vision LCD 6.86",
        encoded_size: (1280, 480), nominal_size: (1280, 480),
        transport: Transport::Hid { interface_tag: "vid_0416&pid_5302&mi_00", input_report_bytes: 37, output_report_bytes: 513 },
        host_payload_size: 512, frame_ack_required: false, physical_profile_id: "trofeo-vision-686", maximum_fps: 30,
    },
];

impl DeviceSpec {
    pub fn get(id: DeviceId) -> Option<&'static DeviceSpec> { REVIEWED.iter().find(|d| d.id == id) }
}

/// Initialization / readiness / ACK constants (`reviewed_devices.reviewed_lifecycle`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Lifecycle {
    pub init: Vec<u8>,
    /// Length of the readiness response to read.
    pub ready_len: usize,
    /// Exact per-frame ACK (5408 only).
    pub ack: Option<Vec<u8>>,
}

impl Lifecycle {
    pub fn for_device(id: DeviceId) -> Result<Self, ProtocolError> {
        if id == PID_5408 {
            let mut init = vec![0u8; 2048];
            init[0] = 0x02; init[1] = 0xFF; init[8] = 1;
            let mut ack = vec![0u8; 512];
            ack[0] = 0x03; ack[1] = 0xFF; ack[8] = 1;
            Ok(Self { init, ready_len: 512, ack: Some(ack) })
        } else if id == PID_5302 {
            let mut init = vec![0u8; 512];
            init[..4].copy_from_slice(&[0xDA, 0xDB, 0xDC, 0xDD]);
            init[12] = 1;
            Ok(Self { init, ready_len: 36, ack: None })
        } else {
            Err(ProtocolError::UnsupportedDevice(id.to_string()))
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ReadyFields {
    Pid5408 { physical_width: u16, physical_height: u16, excluded_rows: u8 },
    Pid5302 { identity_ascii: &'static str, command: u16 },
}

/// Reviewed-fields readiness validation (`live_state.validate_ready`, policy "reviewed-fields").
pub fn validate_ready(id: DeviceId, data: &[u8]) -> Result<ReadyFields, ProtocolError> {
    if id == PID_5408 {
        if data.len() != 512 || data[..2] != [0x03, 0xFF] {
            return Err(ProtocolError::Readiness("malformed 5408 readiness response"));
        }
        let w = u16::from_le_bytes([data[24], data[25]]);
        let h = u16::from_le_bytes([data[28], data[29]]);
        let rows = data[44];
        if (w, h, rows) != (1920, 480, 18) {
            return Err(ProtocolError::Readiness("5408 mandatory mode fields mismatch"));
        }
        return Ok(ReadyFields::Pid5408 { physical_width: w, physical_height: h, excluded_rows: rows });
    }
    if id == PID_5302 {
        if data.len() != 36 || data[..8] != [0xDA, 0xDB, 0xDC, 0xDD, 0x01, 0x80, 0x00, 0x00] || &data[20..27] != b"AP4S122" {
            return Err(ProtocolError::Readiness("5302 identity/readiness mismatch"));
        }
        return Ok(ReadyFields::Pid5302 { identity_ascii: "AP4S122", command: 0x8001 });
    }
    Err(ProtocolError::UnsupportedDevice(id.to_string()))
}
