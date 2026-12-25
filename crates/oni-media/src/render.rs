use std::path::Path;

use fast_image_resize::{FilterType, ResizeAlg, ResizeOptions, Resizer};
use image::{ImageDecoder, ImageReader, RgbImage, RgbaImage};

use crate::{FitMode, MediaError, media_placement, transform_active, visible_box};

/// Resampling used for a prepare: photos use Lanczos (Pillow LANCZOS); the video path uses area
/// averaging when shrinking and bilinear when enlarging (OpenCV INTER_AREA / INTER_LINEAR).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Filter {
    Lanczos,
    Video,
}

#[derive(Debug, Clone, Copy)]
pub struct RenderOptions {
    pub mode: FitMode,
    pub pan_x: i32,
    pub pan_y: i32,
    pub zoom: f64,
    /// 0..=100
    pub brightness: u8,
    pub filter: Filter,
}

impl Default for RenderOptions {
    fn default() -> Self { Self { mode: FitMode::Fit, pan_x: 0, pan_y: 0, zoom: 1.0, brightness: 100, filter: Filter::Lanczos } }
}

/// Decode a photo with its EXIF orientation applied (`ImageOps.exif_transpose(...).convert("RGB")`).
pub fn load_photo(path: &Path) -> Result<RgbImage, MediaError> {
    let mut decoder = ImageReader::open(path)?.with_guessed_format()?.into_decoder()?;
    let orientation = decoder.orientation().ok();
    let mut img = image::DynamicImage::from_decoder(decoder)?;
    if let Some(o) = orientation {
        img.apply_orientation(o);
    }
    Ok(img.into_rgb8())
}

/// Clockwise rotation by a multiple of 90 degrees (`Image.rotate(-rotation, expand=True)`).
pub fn rotate_quarter(img: RgbImage, degrees: i32) -> RgbImage {
    match degrees.rem_euclid(360) / 90 {
        1 => image::imageops::rotate90(&img),
        2 => image::imageops::rotate180(&img),
        3 => image::imageops::rotate270(&img),
        _ => img,
    }
}

fn resize(src: &RgbImage, crop: Option<(f64, f64, f64, f64)>, dw: u32, dh: u32, filter: Filter) -> Result<RgbImage, MediaError> {
    let (sw, sh) = crop.map(|c| (c.2 - c.0, c.3 - c.1)).unwrap_or((src.width() as f64, src.height() as f64));
    if crop.is_none() && (dw, dh) == (src.width(), src.height()) {
        return Ok(src.clone());
    }
    let alg = match filter {
        Filter::Lanczos => ResizeAlg::Convolution(FilterType::Lanczos3),
        Filter::Video if (dw as f64) < sw || (dh as f64) < sh => ResizeAlg::Convolution(FilterType::Box),
        Filter::Video => ResizeAlg::Convolution(FilterType::Bilinear),
    };
    let mut dst = RgbImage::new(dw.max(1), dh.max(1));
    let mut options = ResizeOptions::new().resize_alg(alg);
    if let Some((x0, y0, x1, y1)) = crop {
        options = options.crop(x0, y0, x1 - x0, y1 - y0);
    }
    Resizer::new().resize(src, &mut dst, &options).map_err(|e| MediaError::Resize(e.to_string()))?;
    Ok(dst)
}

/// Centered crop of `src` to the aspect of `size`, resized to `size` (`ImageOps.fit`, centering 0.5).
fn fit_cover(src: &RgbImage, size: (u32, u32), filter: Filter) -> Result<RgbImage, MediaError> {
    let (w, h) = (src.width() as f64, src.height() as f64);
    let target_ratio = size.0 as f64 / size.1 as f64;
    let (cw, ch) = if w / h > target_ratio { (h * target_ratio, h) } else { (w, w / target_ratio) };
    let (x0, y0) = ((w - cw) / 2.0, (h - ch) / 2.0);
    resize(src, Some((x0, y0, x0 + cw, y0 + ch)), size.0, size.1, filter)
}

/// `ImageOps.contain`: largest size that fits, aspect kept (may enlarge). Python's round() rounds
/// halves to even, so ties_even is used to land on the same pixel size.
fn contain_size(w: u32, h: u32, size: (u32, u32)) -> (u32, u32) {
    let im_ratio = w as f64 / h as f64;
    let dest_ratio = size.0 as f64 / size.1 as f64;
    if (im_ratio - dest_ratio).abs() < f64::EPSILON {
        return size;
    }
    if im_ratio > dest_ratio {
        (size.0, ((h as f64 / w as f64) * size.0 as f64).round_ties_even().max(1.0) as u32)
    } else {
        (((w as f64 / h as f64) * size.1 as f64).round_ties_even().max(1.0) as u32, size.1)
    }
}

fn paste(canvas: &mut RgbImage, piece: &RgbImage, x: i64, y: i64) { image::imageops::replace(canvas, piece, x, y) }

/// Prepare one LCD canvas (`media.render_image` without the JPEG step).
pub fn render(src: &RgbImage, size: (u32, u32), opt: &RenderOptions, overlay: Option<&RgbaImage>) -> Result<RgbImage, MediaError> {
    let (tw, th) = size;
    let mut out = if transform_active(opt.zoom, opt.pan_x, opt.pan_y) {
        let mut canvas = RgbImage::new(tw, th);
        let placement = media_placement(src.width(), src.height(), size, opt.mode, opt.zoom, opt.pan_x as f64, opt.pan_y as f64);
        if let Some(((x0, y0, x1, y1), source)) = visible_box(src.width(), src.height(), size, placement) {
            let piece = resize(src, Some(source), x1 - x0, y1 - y0, opt.filter)?;
            paste(&mut canvas, &piece, x0 as i64, y0 as i64);
        }
        canvas
    } else {
        match opt.mode {
            FitMode::Stretch => resize(src, None, tw, th, opt.filter)?,
            FitMode::Fill | FitMode::Crop => fit_cover(src, size, opt.filter)?,
            FitMode::Fit | FitMode::Center => {
                let mut canvas = RgbImage::new(tw, th);
                let work = if opt.mode == FitMode::Fit {
                    let (w, h) = contain_size(src.width(), src.height(), size);
                    resize(src, None, w, h, opt.filter)?
                } else if src.width() > tw || src.height() > th {
                    fit_cover(src, size, opt.filter)?
                } else {
                    src.clone()
                };
                paste(&mut canvas, &work, ((tw - work.width()) / 2) as i64, ((th - work.height()) / 2) as i64);
                canvas
            }
        }
    };
    apply_brightness(&mut out, opt.brightness, opt.filter);
    if let Some(layer) = overlay {
        composite(&mut out, layer);
    }
    Ok(out)
}

/// Brightness 0..=100. The photo path matches Pillow's `ImageEnhance.Brightness` (blend with black,
/// truncated to u8); the video path matches OpenCV's `cv2.multiply` (saturating, rounded).
pub(crate) fn apply_brightness(img: &mut RgbImage, brightness: u8, filter: Filter) {
    let b = brightness.min(100);
    if b == 100 {
        return;
    }
    let f = b as f32 / 100.0;
    match filter {
        Filter::Lanczos => img.iter_mut().for_each(|p| *p = (*p as f32 * f) as u8),
        Filter::Video => img.iter_mut().for_each(|p| *p = (*p as f32 * f).round_ties_even().min(255.0) as u8),
    }
}

/// Straight-alpha "over" (Pillow alpha_composite onto an opaque base).
fn composite(base: &mut RgbImage, layer: &RgbaImage) {
    let scaled;
    let layer = if layer.dimensions() != base.dimensions() {
        scaled = image::imageops::resize(layer, base.width(), base.height(), image::imageops::FilterType::Triangle);
        &scaled
    } else {
        layer
    };
    for (d, s) in base.pixels_mut().zip(layer.pixels()) {
        let a = s[3] as u32;
        if a == 0 {
            continue;
        }
        for c in 0..3 {
            d[c] = ((s[c] as u32 * a + d[c] as u32 * (255 - a) + 127) / 255) as u8;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn photo_brightness_truncates_like_pillow() {
        // values from Pillow: ImageEnhance.Brightness(im).enhance(0.8)
        let mut img = RgbImage::from_raw(4, 1, vec![100, 101, 255, 3, 7, 9, 250, 199, 1, 50, 51, 52]).unwrap();
        apply_brightness(&mut img, 80, Filter::Lanczos);
        assert_eq!(img.as_raw(), &vec![80, 80, 204, 2, 5, 7, 200, 159, 0, 40, 40, 41]);
    }

    #[test]
    fn contain_rounds_half_to_even_like_python() {
        // 5:2 into 4x3 -> height = 2/5*4 = 1.6 -> 2 ; 3 x 2 into 5x5 -> 3.3333 ; tie case: 4x10 into 5x5 -> 2.0
        assert_eq!(contain_size(5, 2, (4, 3)), (4, 2));
        // tie: w/h*H = 1/2*5 = 2.5 -> Python round -> 2
        assert_eq!(contain_size(1, 2, (10, 5)), (2, 5));
        // tie: 2.5*... 3/2*... height = 2/... = 3.5 -> 4
        assert_eq!(contain_size(2, 1, (7, 10)), (7, 4));
    }
}
