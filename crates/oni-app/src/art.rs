//! Bundled artwork, re-hued per colour theme (cached), and the composed banner.

use std::cell::RefCell;
use std::collections::HashMap;
use std::sync::Arc;

use gpui::RenderImage;
use image::{Frame, Rgba, RgbaImage, imageops};

use crate::palette::{Palette, tint_rgb};

macro_rules! asset { ($p:literal) => { include_bytes!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/", $p)) } }

pub fn asset_bytes(name: &str) -> Option<&'static [u8]> {
    Some(match name {
        "header" => asset!("ui/celestial/header.png"),
        "header-hires" => asset!("ui/celestial/header-hires.png"),
        "logo-mask" => asset!("ui/celestial/logo-mask.png"),
        "sidebar-card" => asset!("ui/celestial/sidebar-card.png"),
        "app-icon" => asset!("ui/oni-thermal-lcd-icon.png"),
        "product-916" => asset!("ui/products/trofeo-vision-9-16-official.png"),
        "product-686" => asset!("ui/products/trofeo-vision-6-86-official.png"),
        _ => return None,
    })
}

pub const ART_W: f32 = 1422.0;
pub const ART_H: f32 = 190.0;
const HEADER_FACE_X: f32 = 545.0 / ART_W;
const FACE_BOX: (f32, f32) = (480.0 / ART_W, 610.0 / ART_W);

fn rgb_to_hsv(r: f32, g: f32, b: f32) -> (f32, f32, f32) {
    let (mx, mn) = (r.max(g).max(b), r.min(g).min(b));
    let d = mx - mn;
    let h = if d == 0.0 { 0.0 } else if mx == r { ((g - b) / d).rem_euclid(6.0) } else if mx == g { (b - r) / d + 2.0 } else { (r - g) / d + 4.0 } * 60.0;
    (h, if mx == 0.0 { 0.0 } else { d / mx }, mx)
}

fn hsv_to_rgb(h: f32, s: f32, v: f32) -> (f32, f32, f32) {
    let c = v * s;
    let hp = h.rem_euclid(360.0) / 60.0;
    let x = c * (1.0 - (hp % 2.0 - 1.0).abs());
    let (r, g, b) = match hp as u32 { 0 => (c, x, 0.0), 1 => (x, c, 0.0), 2 => (0.0, c, x), 3 => (0.0, x, c), 4 => (x, 0.0, c), _ => (c, 0.0, x) };
    (r + v - c, g + v - c, b + v - c)
}

/// Same rule as kit.themed_pixmap: pixels in the violet band turn to the theme hue.
pub fn recolour(img: &mut RgbaImage, (shift, saturation): (f32, f32)) {
    if shift == 0.0 && saturation == 1.0 {
        return;
    }
    let mut cache: HashMap<[u8; 3], [u8; 3]> = HashMap::new();
    for p in img.pixels_mut() {
        let key = [p[0], p[1], p[2]];
        let out = *cache.entry(key).or_insert_with(|| {
            let (h, s, v) = rgb_to_hsv(key[0] as f32 / 255.0, key[1] as f32 / 255.0, key[2] as f32 / 255.0);
            let w = if s * 255.0 > 10.0 { if (215.0..=320.0).contains(&h) { 1.0 } else { (1.0 - (h - 215.0).abs().min((h - 320.0).abs()) / 25.0).max(0.0) } } else { 0.0 };
            if w <= 0.0 {
                return key;
            }
            let (r, g, b) = hsv_to_rgb(h + shift * w, s * (1.0 - w * (1.0 - saturation)), v);
            [(r * 255.0).round() as u8, (g * 255.0).round() as u8, (b * 255.0).round() as u8]
        });
        p[0] = out[0];
        p[1] = out[1];
        p[2] = out[2];
    }
}

/// RGBA → gpui image (BGRA).
pub fn to_render_image(mut img: RgbaImage) -> Arc<RenderImage> {
    for p in img.pixels_mut() {
        p.0.swap(0, 2);
    }
    Arc::new(RenderImage::new([Frame::new(img)]))
}

thread_local! {
    static SOURCES: RefCell<HashMap<(&'static str, String), Arc<RgbaImage>>> = RefCell::new(HashMap::new());
    static IMAGES: RefCell<HashMap<(String, String), Arc<RenderImage>>> = RefCell::new(HashMap::new());
}

/// Drop every decoded / themed image (the window closed; they are rebuilt on the next open).
pub fn clear_caches() {
    SOURCES.with(|c| c.borrow_mut().clear());
    IMAGES.with(|c| c.borrow_mut().clear());
}

/// Decoded, themed RGBA artwork.
pub fn themed_rgba(name: &'static str, palette: &Palette) -> Arc<RgbaImage> {
    SOURCES.with(|c| {
        c.borrow_mut()
            .entry((name, palette.name.to_string()))
            .or_insert_with(|| {
                let mut img = image::load_from_memory(asset_bytes(name).unwrap_or_default()).map(|i| i.into_rgba8()).unwrap_or_else(|_| RgbaImage::new(1, 1));
                if !name.starts_with("product") && name != "app-icon" {
                    recolour(&mut img, palette.shift);
                }
                Arc::new(img)
            })
            .clone()
    })
}

/// Themed artwork as a gpui image.
pub fn image(name: &'static str, palette: &Palette) -> Arc<RenderImage> {
    let key = (name.to_string(), palette.name.to_string());
    if let Some(hit) = IMAGES.with(|c| c.borrow().get(&key).cloned()) {
        return hit;
    }
    let img = to_render_image((*themed_rgba(name, palette)).clone());
    IMAGES.with(|c| c.borrow_mut().insert(key, img.clone()));
    img
}

/// Any decoded file (thumbnails, previews) at a bounded size, cached by path.
pub fn file_image(path: &str, max_w: u32, max_h: u32) -> Option<Arc<RenderImage>> {
    let key = (format!("file:{path}"), format!("{max_w}x{max_h}"));
    if let Some(hit) = IMAGES.with(|c| c.borrow().get(&key).cloned()) {
        return Some(hit);
    }
    let img = image::open(path).ok()?.thumbnail(max_w, max_h).into_rgba8();
    let out = to_render_image(img);
    IMAGES.with(|c| c.borrow_mut().insert(key, out.clone()));
    Some(out)
}

/// Generated image (e.g. a media preview from raw pixels) cached under a key.
pub fn cached(key: &str, make: impl FnOnce() -> RgbaImage) -> Arc<RenderImage> {
    let k = (format!("gen:{key}"), String::new());
    if let Some(hit) = IMAGES.with(|c| c.borrow().get(&k).cloned()) {
        return hit;
    }
    let out = to_render_image(make());
    IMAGES.with(|c| c.borrow_mut().insert(k, out.clone()));
    out
}

fn lerp(a: u8, b: u8, t: f32) -> u8 { (a as f32 + (b as f32 - a as f32) * t).round() as u8 }

fn blend(dst: &mut Rgba<u8>, rgb: [u8; 3], a: f32) {
    for c in 0..3 {
        dst[c] = lerp(dst[c], rgb[c], a.clamp(0.0, 1.0));
    }
}

fn split(c: gpui::Rgba) -> [u8; 3] { [(c.r * 255.0) as u8, (c.g * 255.0) as u8, (c.b * 255.0) as u8] }

/// The banner: night sky, soft glows, stars, the character artwork kept whole around the face,
/// fade into the page background, and (compact banners) a left scrim behind the title.
pub fn banner(palette: &Palette, width: u32, height: u32, band: u32, compact: bool) -> Arc<RenderImage> {
    let key = format!("banner:{}:{width}x{height}:{band}:{compact}", palette.name);
    cached(&key, || {
        let (w, h) = (width.max(1), height.max(1));
        let bg = split(palette.bg);
        let (top, mid) = (split(palette.sky_top), split(palette.sky_mid));
        let mut img = RgbaImage::from_fn(w, h, |_, y| {
            let t = y as f32 / h as f32;
            let c = if t < 0.6 { [lerp(top[0], mid[0], t / 0.6), lerp(top[1], mid[1], t / 0.6), lerp(top[2], mid[2], t / 0.6)] } else { let u = (t - 0.6) / 0.4; [lerp(mid[0], bg[0], u), lerp(mid[1], bg[1], u), lerp(mid[2], bg[2], u)] };
            Rgba([c[0], c[1], c[2], 255])
        });
        for (fx, fy, radius, (r, g, b, a)) in [(0.12f32, 0.1f32, 0.35f32, (124u8, 58u8, 237u8, 55u8)), (0.86, 0.05, 0.3, (192, 132, 252, 45)), (0.5, 0.9, 0.5, (91, 33, 182, 30))] {
            let (cr, cg, cb) = tint_rgb(r, g, b, palette.shift);
            let (cx, cy, rad) = (w as f32 * fx, h as f32 * fy, w.max(h) as f32 * radius);
            for (x, y, p) in img.enumerate_pixels_mut() {
                let d = ((x as f32 - cx).powi(2) + (y as f32 - cy).powi(2)).sqrt() / rad;
                if d < 1.0 {
                    blend(p, [cr, cg, cb], (1.0 - d) * a as f32 / 255.0);
                }
            }
        }
        // stars (deterministic)
        let mut seed: u32 = 4711;
        let mut rnd = || { seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5; (seed as f32) / (u32::MAX as f32) };
        let (sr, sg, sb) = tint_rgb(230, 220, 255, palette.shift);
        for _ in 0..(w * h / 2600) {
            let (x, y, a, r) = (rnd() * w as f32, rnd() * h as f32 * 0.8, 40.0 + rnd() * 150.0, 0.5 + rnd() * 1.1);
            for dy in -2i32..=2 {
                for dx in -2i32..=2 {
                    let (px_, py_) = (x as i32 + dx, y as i32 + dy);
                    if px_ < 0 || py_ < 0 || px_ >= w as i32 || py_ >= h as i32 { continue; }
                    let d = ((dx as f32).powi(2) + (dy as f32).powi(2)).sqrt();
                    if d <= r { blend(img.get_pixel_mut(px_ as u32, py_ as u32), [sr, sg, sb], a / 255.0 * (1.0 - d / (r + 0.5))); }
                }
            }
        }
        // artwork: uniform scale from the band, max 2x, centred or cropped around the face
        let k = (band as f32 / ART_H).min(2.0);
        let (dw, dh) = ((ART_W * k).round() as u32, (ART_H * k).round() as u32);
        let master = if dh as f32 > ART_H * 1.05 { themed_rgba("header-hires", palette) } else { themed_rgba("header", palette) };
        let mut art = imageops::resize(&*master, dw, dh, imageops::FilterType::Lanczos3);
        let x = if dw as f32 >= w as f32 {
            let offset = HEADER_FACE_X * (w as f32 - dw as f32);
            let (lo, hi) = FACE_BOX;
            let span = (hi - lo) * dw as f32;
            let o = if span <= w as f32 { offset.max(-lo * dw as f32).min(w as f32 - hi * dw as f32) } else { w as f32 / 2.0 - (lo + hi) / 2.0 * dw as f32 };
            o.max(w as f32 - dw as f32).min(0.0)
        } else {
            // soft side edges where the sky continues
            for (ax, _, p) in art.enumerate_pixels_mut() {
                let t = ax as f32 / dw as f32;
                let e = if t < 0.12 { t / 0.12 } else if t > 0.88 { (1.0 - t) / 0.12 } else { 1.0 };
                p[3] = (p[3] as f32 * e) as u8;
            }
            (w as f32 - dw as f32) / 2.0
        };
        imageops::overlay(&mut img, &art, x.round() as i64, 0);
        let fade_top = dh as f32 * 0.74;
        let bottom = (dh as f32).min(h as f32);
        let deep = split(palette.tint(0x0f0824));
        let bgc = split(palette.bg);
        for (px_, py_, p) in img.enumerate_pixels_mut() {
            let y = py_ as f32;
            if y >= fade_top && y <= bottom { blend(p, deep, (y - fade_top) / (bottom - fade_top).max(1.0)); }
            if y > bottom { blend(p, deep, 1.0); }
            if compact {
                let span = (w as f32 * 0.5).min(760.0);
                let t = px_ as f32 / span;
                let a = if t < 0.55 { 225.0 - (225.0 - 150.0) * t / 0.55 } else if t < 1.0 { 150.0 * (1.0 - (t - 0.55) / 0.45) } else { 0.0 };
                blend(p, bgc, a / 255.0);
            }
            let low = h as f32 * 0.55;
            if y > low { blend(p, bgc, (y - low) / (h as f32 - low)); }
        }
        img
    })
}
