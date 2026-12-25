//! FFmpeg helper process for video (`playback.FfmpegScaledVideoSource`): FFmpeg decodes and scales
//! straight to the LCD size (cover = scale up + centre crop; letterbox = scale down + pad; free =
//! whole picture near cover size for pan/zoom), converts the frame rate with `fps=` and writes raw
//! RGB frames to a pipe. One bounded helper per playing video, one decoder thread, no console window.

use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdout, Command, Stdio};

use crate::MediaError;

/// How the decoded picture is fitted to `decode_size`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Cover {
    /// Fit/Center: scale down to fit and pad with black.
    Letterbox,
    /// Fill/Crop: scale up to cover and centre-crop.
    Fill,
    /// Moved/zoomed media: the whole picture at about the LCD's cover size; placement happens later.
    Free,
}

/// `ONI_LCD_FFMPEG`, then `ffmpeg(.exe)` next to the executable, then PATH.
pub fn locate_ffmpeg() -> Option<PathBuf> {
    if let Some(p) = std::env::var_os("ONI_LCD_FFMPEG").map(PathBuf::from).filter(|p| p.is_file()) {
        return Some(p);
    }
    let name = if cfg!(windows) { "ffmpeg.exe" } else { "ffmpeg" };
    if let Some(dir) = std::env::current_exe().ok().and_then(|e| e.parent().map(Path::to_path_buf)) {
        for candidate in [dir.join(name), dir.join("ffmpeg").join(name), dir.join("bin").join(name)] {
            if candidate.is_file() {
                return Some(candidate);
            }
        }
    }
    std::env::var_os("PATH").and_then(|paths| std::env::split_paths(&paths).map(|d| d.join(name)).find(|p| p.is_file()))
}

fn command(exe: &Path) -> Command {
    #[allow(unused_mut)]
    let mut c = Command::new(exe);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    c
}

/// Width, height and frame rate of the first video stream (parsed from `ffmpeg -i`).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Probe {
    pub width: u32,
    pub height: u32,
    pub fps: f64,
}

pub fn probe(exe: &Path, path: &Path) -> Result<Probe, MediaError> {
    let out = command(exe).args(["-hide_banner", "-i"]).arg(path).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::piped()).output().map_err(|e| MediaError::Video(e.to_string()))?;
    parse_probe(&String::from_utf8_lossy(&out.stderr)).ok_or_else(|| MediaError::Video(format!("no video stream in {}", path.display())))
}

/// Parse the "Stream #0:0...: Video: h264 ..., 1920x1080 [SAR..], ..., 59.94 fps, 60 tbr" line.
pub fn parse_probe(text: &str) -> Option<Probe> {
    let line = text.lines().find(|l| l.contains("Stream #") && l.contains("Video:"))?;
    let mut size = None;
    for token in line.split([',', ' ']) {
        if let Some((w, h)) = token.split_once('x') {
            if let (Ok(w), Ok(h)) = (w.parse::<u32>(), h.trim_end_matches(|c: char| !c.is_ascii_digit()).parse::<u32>()) {
                if w > 0 && h > 0 && size.is_none() {
                    size = Some((w, h));
                }
            }
        }
    }
    let rate = |unit: &str| -> Option<f64> {
        line.split(',').map(str::trim).find(|t| t.ends_with(unit)).and_then(|t| t.trim_end_matches(unit).trim().parse::<f64>().ok()).filter(|f| *f > 0.0)
    };
    let fps = rate(" fps").or_else(|| rate(" tbr")).unwrap_or(30.0);
    let (width, height) = size?;
    Some(Probe { width, height, fps })
}

/// `-vf` chain used per LCD (same as the Python per-LCD and shared decoders).
pub fn filter_chain(w: u32, h: u32, cover: Cover, output_fps: Option<f64>) -> String {
    let select = output_fps.map(|f| format!("fps={f:.6},")).unwrap_or_default();
    match cover {
        Cover::Free => format!("{select}scale={w}:{h}:flags=fast_bilinear"),
        Cover::Fill => format!("{select}scale={w}:{h}:force_original_aspect_ratio=increase:flags=fast_bilinear,crop={w}:{h}"),
        Cover::Letterbox => format!("{select}scale={w}:{h}:force_original_aspect_ratio=decrease:flags=fast_bilinear,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black"),
    }
}

pub struct FfmpegProcess {
    child: Child,
    stdout: ChildStdout,
    pub width: u32,
    pub height: u32,
    pub frame_bytes: usize,
    pub source_fps: f64,
    pub fps: f64,
    pub backend: String,
    closed: bool,
}

impl FfmpegProcess {
    #[allow(clippy::too_many_arguments)]
    pub fn spawn(exe: &Path, path: &Path, decode_size: (u32, u32), looped: bool, output_fps: Option<f64>, cover: Cover, hwaccel: Option<&str>) -> Result<Self, MediaError> {
        let p = probe(exe, path)?;
        let (mut w, mut h) = decode_size;
        if cover == Cover::Free {
            let scale = 1f64.min((w as f64 / p.width as f64).max(h as f64 / p.height as f64));
            w = ((p.width as f64 * scale).round() as u32).max(2);
            h = ((p.height as f64 * scale).round() as u32).max(2);
        }
        let mut c = command(exe);
        c.args(["-hide_banner", "-loglevel", "error", "-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1"]);
        if let Some(hw) = hwaccel {
            c.args(["-hwaccel", hw]);
        }
        if looped {
            c.args(["-stream_loop", "-1"]);
        }
        c.arg("-i").arg(path).args(["-an", "-sn", "-vf", &filter_chain(w, h, cover, output_fps), "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]);
        let mut child = c.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().map_err(|e| MediaError::Video(format!("ffmpeg: {e}")))?;
        let stdout = child.stdout.take().expect("piped");
        Ok(Self {
            child, stdout, width: w, height: h, frame_bytes: (w * h * 3) as usize, source_fps: p.fps, fps: output_fps.unwrap_or(p.fps),
            backend: hwaccel.map(|h| format!("Hardware ({h})")).unwrap_or_else(|| "CPU (FFmpeg scaled)".into()), closed: false,
        })
    }

    /// One frame of RGB24 (exact size) or None at the end of the stream.
    pub fn read_frame(&mut self) -> Option<Vec<u8>> {
        if self.closed {
            return None;
        }
        let mut buf = vec![0u8; self.frame_bytes];
        self.stdout.read_exact(&mut buf).ok()?;
        Some(buf)
    }

    pub fn close(&mut self) {
        if self.closed {
            return;
        }
        self.closed = true;
        // Only the helper this source started is stopped.
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Drop for FfmpegProcess {
    fn drop(&mut self) { self.close() }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn parses_ffmpeg_stream_line() {
        let text = "Input #0, mov,mp4\n  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(tv, bt709, progressive), 1920x1080 [SAR 1:1 DAR 16:9], 8000 kb/s, 59.94 fps, 59.94 tbr, 60k tbn (default)\n";
        assert_eq!(parse_probe(text), Some(Probe { width: 1920, height: 1080, fps: 59.94 }));
        assert_eq!(filter_chain(1280, 480, Cover::Fill, Some(30.0)), "fps=30.000000,scale=1280:480:force_original_aspect_ratio=increase:flags=fast_bilinear,crop=1280:480");
    }
}
