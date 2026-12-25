use jpeg_encoder::{ColorType, Encoder, PixelDensity, SamplingFactor};

use crate::MediaError;

/// `media.QUALITY_PROFILES`: the per-display "quality" choice.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum QualityProfile {
    Quality,
    #[default]
    Balanced,
    Performance,
    ExtremeFps,
}

impl QualityProfile {
    pub fn jpeg_quality(self) -> u8 {
        match self { Self::Quality => 95, Self::Balanced => 88, Self::Performance => 75, Self::ExtremeFps => 45 }
    }
    pub fn name(self) -> &'static str {
        match self { Self::Quality => "Quality", Self::Balanced => "Balanced", Self::Performance => "Performance", Self::ExtremeFps => "Extreme FPS" }
    }
    pub fn parse(s: &str) -> Self {
        match s { "Quality" => Self::Quality, "Performance" => Self::Performance, "Extreme FPS" => Self::ExtremeFps, _ => Self::Balanced }
    }
}

/// Baseline, non-optimized, 4:2:0, 96 dpi: the same settings ONI uses with Pillow/OpenCV.
pub fn encode_jpeg(rgb: &[u8], width: u32, height: u32, quality: u8) -> Result<Vec<u8>, MediaError> {
    let mut out = Vec::with_capacity((width * height / 4) as usize);
    let mut enc = Encoder::new(&mut out, quality.clamp(1, 100));
    enc.set_sampling_factor(SamplingFactor::F_2_2);
    enc.set_density(PixelDensity::dpi(96));
    enc.set_progressive(false);
    enc.set_optimized_huffman_tables(false);
    enc.encode(rgb, width as u16, height as u16, ColorType::Rgb).map_err(|e| MediaError::Jpeg(e.to_string()))?;
    Ok(out)
}

/// One bounded, near-boundary correction from Q45 to Q44 for PID 5302: when a Q45 frame spills a
/// few bytes into one more 512-byte report, a Q44 encode that saves that report is used instead.
#[derive(Debug, Clone, Copy)]
pub struct Pid5302ReportQuality {
    pub max_boundary_distance: usize,
    pub corrective_encodes: u64,
    pub corrections_used: u64,
}

impl Default for Pid5302ReportQuality {
    fn default() -> Self { Self { max_boundary_distance: 384, corrective_encodes: 0, corrections_used: 0 } }
}

impl Pid5302ReportQuality {
    pub fn should_correct(&self, jpeg_len: usize) -> bool {
        let total = 20 + jpeg_len;
        let reports = total.div_ceil(512);
        let distance = total - (reports - 1) * 512;
        reports > 1 && distance <= self.max_boundary_distance
    }
    /// Returns the bytes to send and the quality used.
    pub fn choose(&mut self, primary: Vec<u8>, corrected: Vec<u8>) -> (Vec<u8>, u8) {
        self.corrective_encodes += 1;
        if corrected.len() + 20 <= ((primary.len() + 20).div_ceil(512) - 1) * 512 {
            self.corrections_used += 1;
            (corrected, 44)
        } else {
            (primary, 45)
        }
    }
}
