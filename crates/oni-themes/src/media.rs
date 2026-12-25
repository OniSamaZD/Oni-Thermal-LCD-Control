//! Media backgrounds for sensor themes (`theme_media.py`): where the file is, whether it is missing, the
//! still poster frame for photos/GIFs (videos come from a decoder hook) and the shared frame placement.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, OnceLock};

use image::{Rgb, RgbImage, RgbaImage};

use crate::pil;
use crate::theme::{SensorTheme, media_background_kind};

/// theme.background_fit -> the media pipeline's fit mode name (oni-media `FitMode::parse`).
pub fn output_fit_mode(fit: &str) -> &'static str {
    match fit { "cover" => "Fill", "contain" => "Fit", "stretch" => "Stretch", _ => "Center" }
}

pub fn resource_path(root: &Path, member: &str) -> PathBuf { member.split('/').fold(root.to_path_buf(), |p, part| p.join(part)) }

pub fn media_path(theme: &SensorTheme, asset_root: Option<&Path>) -> Option<PathBuf> {
    if theme.background_media.is_empty() {
        return None;
    }
    asset_root.map(|r| resource_path(r, &theme.background_media))
}

/// The theme's media reference when the file is not present ("" when there is none or it exists).
pub fn missing_media(theme: &SensorTheme, asset_root: Option<&Path>) -> String {
    match media_path(theme, asset_root) {
        _ if theme.background_media.is_empty() => String::new(),
        Some(p) if p.is_file() => String::new(),
        _ => theme.background_media.clone(),
    }
}

/// Decodes the first frame of a video (registered by the media layer; None until then).
pub type VideoPosterHook = fn(&Path) -> Option<RgbImage>;
static VIDEO_POSTER: OnceLock<VideoPosterHook> = OnceLock::new();

pub fn set_video_poster_hook(hook: VideoPosterHook) { let _ = VIDEO_POSTER.set(hook); }

fn poster_cache() -> &'static Mutex<HashMap<(PathBuf, u128, u64), RgbImage>> {
    static CACHE: OnceLock<Mutex<HashMap<(PathBuf, u128, u64), RgbImage>>> = OnceLock::new();
    CACHE.get_or_init(Default::default)
}

pub(crate) fn file_stamp(path: &Path) -> Option<(u128, u64)> {
    let meta = std::fs::metadata(path).ok()?;
    if !meta.is_file() {
        return None;
    }
    let mtime = meta.modified().ok()?.duration_since(std::time::UNIX_EPOCH).ok()?.as_nanos();
    Some((mtime, meta.len()))
}

/// First frame of a photo, GIF or video (cached by path, mtime and size).
pub fn poster_frame(path: &Path) -> Option<RgbImage> {
    let (mtime, size) = file_stamp(path)?;
    let key = (path.to_path_buf(), mtime, size);
    if let Some(img) = poster_cache().lock().unwrap().get(&key) {
        return Some(img.clone());
    }
    let image = match media_background_kind(&path.to_string_lossy()) {
        "photo" | "gif" => crate::render::load_rgba(path).map(|i| image::DynamicImage::ImageRgba8(i).to_rgb8()),
        "video" => VIDEO_POSTER.get().and_then(|hook| hook(path)),
        _ => None,
    }?;
    let mut cache = poster_cache().lock().unwrap();
    if cache.len() >= 8 {
        if let Some(k) = cache.keys().next().cloned() {
            cache.remove(&k);
        }
    }
    cache.insert(key, image.clone());
    Some(image)
}

/// Place one media frame on an opaque black canvas the way the LCD media pipeline does.
/// cover = Fill, contain = Fit, stretch = Stretch; center/native never enlarge (a larger video frame
/// shrinks to fit, a larger GIF/photo frame is cropped).
pub fn fit_media_frame(frame: &RgbImage, size: (u32, u32), fit: &str, kind: &str) -> RgbImage {
    let (w, h) = size;
    if frame.dimensions() == size && matches!(fit, "cover" | "contain" | "stretch") {
        return frame.clone();
    }
    let rgba = image::DynamicImage::ImageRgb8(frame.clone()).to_rgba8();
    let bilinear = |img: &RgbaImage, nw: u32, nh: u32, crop| pil::resize_with(img, nw, nh, crop, fast_image_resize::ResizeAlg::Convolution(fast_image_resize::FilterType::Bilinear));
    let to_rgb = |img: RgbaImage| image::DynamicImage::ImageRgba8(img).to_rgb8();
    let cover = |img: &RgbaImage| {
        let (fw, fh) = (img.width() as f64, img.height() as f64);
        let target = w as f64 / h as f64;
        let (cw, ch) = if fw / fh > target { (fh * target, fh) } else { (fw, fw / target) };
        let (x0, y0) = ((fw - cw) / 2.0, (fh - ch) / 2.0);
        bilinear(img, w, h, Some((x0, y0, x0 + cw, y0 + ch)))
    };
    match fit {
        "stretch" => return to_rgb(bilinear(&rgba, w, h, None)),
        "cover" => return to_rgb(cover(&rgba)),
        _ => {}
    }
    let mut canvas = RgbImage::from_pixel(w, h, Rgb([0, 0, 0]));
    let ratio = if fit == "contain" {
        (w as f64 / frame.width() as f64).min(h as f64 / frame.height() as f64)
    } else if kind == "video" {
        1f64.min(w as f64 / frame.width() as f64).min(h as f64 / frame.height() as f64)
    } else {
        if frame.width() > w || frame.height() > h {
            return to_rgb(cover(&rgba));
        }
        1.0
    };
    let source = if ratio != 1.0 {
        let nw = crate::py::pyround(frame.width() as f64 * ratio).max(1) as u32;
        let nh = crate::py::pyround(frame.height() as f64 * ratio).max(1) as u32;
        to_rgb(bilinear(&rgba, nw, nh, None))
    } else {
        frame.clone()
    };
    image::imageops::replace(&mut canvas, &source, ((w as i64 - source.width() as i64) / 2) as i64, ((h as i64 - source.height() as i64) / 2) as i64);
    canvas
}
