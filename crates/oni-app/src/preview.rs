//! Small LCD previews for the interface: the display's media placed with its fit mode, zoom and
//! pan (same placement rule as oni-media / media.py), at preview resolution.

use std::sync::Arc;

use gpui::RenderImage;
use image::{RgbaImage, imageops};

use crate::art;

fn placement(w: f32, h: f32, cw: f32, ch: f32, mode: &str, zoom: f32, pan: (f32, f32)) -> (f32, f32, f32, f32) {
    let (sx, sy) = match mode {
        "Stretch" => (cw / w, ch / h),
        "Fill" | "Crop" => { let k = (cw / w).max(ch / h); (k, k) }
        "Center" => { let k = 1f32.min(cw / w).min(ch / h); (k, k) }
        _ => { let k = (cw / w).min(ch / h); (k, k) }
    };
    let z = zoom.clamp(0.1, 8.0);
    let (dw, dh) = (w * sx * z, h * sy * z);
    ((cw - dw) / 2.0 + pan.0, (ch - dh) / 2.0 + pan.1, dw, dh)
}

/// Preview of `path` on an LCD of `lcd` size, `out_w` pixels wide.
pub fn lcd_preview(path: Option<&str>, lcd: (u32, u32), mode: &str, zoom: f32, pan: (i32, i32), brightness: u8, out_w: u32) -> Arc<RenderImage> {
    let out_h = (out_w as f32 * lcd.1 as f32 / lcd.0 as f32).round().max(1.0) as u32;
    let key = format!("lcd:{}:{}x{}:{mode}:{zoom:.3}:{}:{}:{brightness}:{out_w}", path.unwrap_or("-"), lcd.0, lcd.1, pan.0, pan.1);
    art::cached(&key, || {
        let mut canvas = RgbaImage::from_pixel(out_w, out_h, image::Rgba([0, 0, 0, 255]));
        let Some(src) = path.and_then(|p| image::open(p).ok()) else { return canvas };
        let k = out_w as f32 / lcd.0 as f32;
        let (l, t, dw, dh) = placement(src.width() as f32, src.height() as f32, lcd.0 as f32, lcd.1 as f32, mode, zoom, (pan.0 as f32, pan.1 as f32));
        let (dw_px, dh_px) = ((dw * k).round().max(1.0) as u32, (dh * k).round().max(1.0) as u32);
        if dw_px > 8 * out_w || dh_px > 8 * out_h { return canvas; }
        let scaled = src.resize_exact(dw_px, dh_px, imageops::FilterType::Triangle).into_rgba8();
        imageops::overlay(&mut canvas, &scaled, (l * k).round() as i64, (t * k).round() as i64);
        if brightness < 100 {
            let f = brightness as f32 / 100.0;
            for p in canvas.pixels_mut() { for c in 0..3 { p[c] = (p[c] as f32 * f) as u8; } }
        }
        canvas
    })
}

/// A sensor theme preview: background with the foreground layer on top.
pub fn theme_preview(background: Option<&std::path::Path>, foreground: Option<&std::path::Path>, out_w: u32) -> Option<Arc<RenderImage>> {
    let bg_path = background?;
    let key = format!("theme:{}:{out_w}", bg_path.display());
    let bg = bg_path.to_path_buf();
    let fg = foreground.map(|p| p.to_path_buf());
    Some(art::cached(&key, move || {
        let Ok(base) = image::open(&bg) else { return RgbaImage::new(out_w, out_w / 4) };
        let out_h = (out_w as f32 * base.height() as f32 / base.width() as f32).round().max(1.0) as u32;
        let mut canvas = base.resize_exact(out_w, out_h, imageops::FilterType::Triangle).into_rgba8();
        if let Some(top) = fg.and_then(|p| image::open(p).ok()) {
            let top = top.resize_exact(out_w, out_h, imageops::FilterType::Triangle).into_rgba8();
            imageops::overlay(&mut canvas, &top, 0, 0);
        }
        canvas
    }))
}
