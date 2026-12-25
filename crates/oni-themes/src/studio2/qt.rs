//! The pieces of Qt the Studio 2 renderer relies on, reproduced for tiny-skia: colour parsing, `QTime/QDate::toString`
//! formats, `QImage::scaled` (smooth = Qt's imlib2 area scaler, fast = nearest), 90° rotations, premultiplication,
//! and text layout like `QFontMetricsF` / `QPainterPath::addText` (HarfBuzz shaping, unhinted outlines).

use chrono::{Datelike, NaiveDateTime, Timelike};
use tiny_skia::{Path, PathBuilder, Pixmap, PremultipliedColorU8, Transform};

use crate::text::{Face, FontKey, FontLibrary};

/// `qcolor("#rrggbb[aa]")` as straight RGBA.
pub fn qcolor(value: &str) -> [u8; 4] {
    let v = value.trim_start_matches('#');
    let h = |i: usize| v.get(i..i + 2).and_then(|s| u8::from_str_radix(s, 16).ok()).unwrap_or(0);
    [h(0), h(2), h(4), if v.len() >= 8 { h(6) } else { 255 }]
}

pub fn sk_color(c: [u8; 4]) -> tiny_skia::Color { tiny_skia::Color::from_rgba8(c[0], c[1], c[2], c[3]) }

/// Qt's `qPremultiply` (exact).
pub fn premultiply(c: [u8; 4]) -> PremultipliedColorU8 {
    let a = c[3] as u32;
    let m = |x: u8| {
        let t = x as u32 * a;
        ((t + (t >> 8) + 0x80) >> 8) as u8
    };
    PremultipliedColorU8::from_rgba(m(c[0]), m(c[1]), m(c[2]), c[3]).unwrap_or(PremultipliedColorU8::TRANSPARENT)
}

/// `convertToFormat(Format_RGBA8888)` from premultiplied pixels (Qt's `qUnpremultiply`).
pub fn unpremultiply(p: &Pixmap) -> image::RgbaImage {
    let mut out = image::RgbaImage::new(p.width(), p.height());
    for (dst, src) in out.pixels_mut().zip(p.pixels()) {
        let a = src.alpha() as u32;
        dst.0 = if a == 0 {
            [0, 0, 0, 0]
        } else if a == 255 {
            [src.red(), src.green(), src.blue(), 255]
        } else {
            let inv = (255u32 * 0x10000 + a / 2) / a;
            let f = |c: u8| ((c as u32 * inv + 0x8000) >> 16).min(255) as u8;
            [f(src.red()), f(src.green()), f(src.blue()), a as u8]
        };
    }
    out
}

/// Straight RGBA -> premultiplied pixmap (`QImage::convertToFormat(Format_ARGB32_Premultiplied)`).
pub fn to_pixmap(img: &image::RgbaImage) -> Option<Pixmap> {
    let mut p = Pixmap::new(img.width().max(1), img.height().max(1))?;
    for (dst, src) in p.pixels_mut().iter_mut().zip(img.pixels()) {
        *dst = premultiply(src.0);
    }
    Some(p)
}

// ---------------------------------------------------------------------------------------------- date/time formats

const DAYS: [&str; 7] = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const MONTHS: [&str; 12] = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/// `QTime(h, m, s).toString(format)` / `QDate(y, m, d).toString(format)` (C locale); `time` selects which fields
/// are expanded (a QTime ignores date tokens and vice versa, leaving them as literal text).
pub fn qt_format(now: &NaiveDateTime, format: &str, time: bool) -> String {
    let chars: Vec<char> = format.chars().collect();
    let ampm = time && {
        // Qt switches h/hh to 12-hour when the format has an AP/ap/A/a token outside quotes
        let mut quoted = false;
        let mut found = false;
        for c in &chars {
            if *c == '\'' {
                quoted = !quoted;
            } else if !quoted && (*c == 'a' || *c == 'A') {
                found = true;
            }
        }
        found
    };
    let mut out = String::new();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c == '\'' {
            // quoted text; '' is a literal quote
            if chars.get(i + 1) == Some(&'\'') {
                out.push('\'');
                i += 2;
                continue;
            }
            i += 1;
            while i < chars.len() {
                if chars[i] == '\'' {
                    if chars.get(i + 1) == Some(&'\'') {
                        out.push('\'');
                        i += 2;
                        continue;
                    }
                    break;
                }
                out.push(chars[i]);
                i += 1;
            }
            i += 1;
            continue;
        }
        let mut run = 1;
        while i + run < chars.len() && chars[i + run] == c {
            run += 1;
        }
        let mut used = run;
        let piece: Option<String> = if time {
            match c {
                'h' => {
                    used = run.min(2);
                    let mut h = now.hour();
                    if ampm {
                        h %= 12;
                        if h == 0 {
                            h = 12;
                        }
                    }
                    Some(if used == 2 { format!("{h:02}") } else { h.to_string() })
                }
                'H' => {
                    used = run.min(2);
                    Some(if used == 2 { format!("{:02}", now.hour()) } else { now.hour().to_string() })
                }
                'm' => {
                    used = run.min(2);
                    Some(if used == 2 { format!("{:02}", now.minute()) } else { now.minute().to_string() })
                }
                's' => {
                    used = run.min(2);
                    Some(if used == 2 { format!("{:02}", now.second()) } else { now.second().to_string() })
                }
                'z' => {
                    let ms = now.nanosecond() / 1_000_000;
                    if run >= 3 {
                        used = 3;
                        Some(format!("{ms:03}"))
                    } else {
                        used = 1;
                        let s = format!("{ms:03}");
                        let t = s.trim_end_matches('0');
                        Some(if t.is_empty() { "0".into() } else { t.to_string() })
                    }
                }
                'a' | 'A' => {
                    used = 1;
                    let pm = now.hour() >= 12;
                    let next = chars.get(i + 1).copied();
                    let s = if pm { "PM" } else { "AM" };
                    if next == Some('p') || next == Some('P') {
                        used = 2;
                    }
                    Some(if c == 'a' { s.to_lowercase() } else { s.to_string() })
                }
                't' => {
                    used = 1;
                    Some(String::new())
                }
                _ => None,
            }
        } else {
            match c {
                'd' => {
                    used = run.min(4);
                    let d = now.day();
                    Some(match used {
                        1 => d.to_string(),
                        2 => format!("{d:02}"),
                        3 => DAYS[now.weekday().num_days_from_monday() as usize][..3].to_string(),
                        _ => DAYS[now.weekday().num_days_from_monday() as usize].to_string(),
                    })
                }
                'M' => {
                    used = run.min(4);
                    let m = now.month();
                    Some(match used {
                        1 => m.to_string(),
                        2 => format!("{m:02}"),
                        3 => MONTHS[m as usize - 1][..3].to_string(),
                        _ => MONTHS[m as usize - 1].to_string(),
                    })
                }
                'y' => {
                    if run >= 4 {
                        used = 4;
                        Some(format!("{:04}", now.year()))
                    } else if run >= 2 {
                        used = 2;
                        Some(format!("{:02}", now.year().rem_euclid(100)))
                    } else {
                        used = 1;
                        None
                    }
                }
                _ => None,
            }
        };
        match piece {
            Some(p) => out.push_str(&p),
            None => {
                for _ in 0..used {
                    out.push(c);
                }
            }
        }
        i += used;
    }
    out
}

// ---------------------------------------------------------------------------------------------- image scaling

fn calc_points(s: i32, d: i32) -> Vec<i32> {
    let up = d >= s;
    let mut val: i64 = if up { 0x8000 * s as i64 / d as i64 - 0x8000 } else { 0 };
    let inc: i64 = ((s as i64) << 16) / d as i64;
    (0..d)
        .map(|_| {
            let p = (val >> 16).max(0) as i32;
            val += inc;
            p
        })
        .collect()
}

fn calc_apoints(s: i32, d: i32, up: bool) -> Vec<i32> {
    let mut out = Vec::with_capacity(d as usize);
    if up {
        let mut val: i64 = 0x8000 * s as i64 / d as i64 - 0x8000;
        let inc: i64 = ((s as i64) << 16) / d as i64;
        for _ in 0..d {
            let pos = (val >> 16) as i32;
            out.push(if pos < 0 || pos >= s - 1 { 0 } else { ((val >> 8) - ((val >> 8) & !0xff)) as i32 });
            val += inc;
        }
    } else {
        let mut val: i64 = 0;
        let inc: i64 = ((s as i64) << 16) / d as i64;
        let cp = (((d as i64) << 14) + s as i64 - 1) / s as i64;
        for _ in 0..d {
            let ap = (((0x10000 - (val & 0xffff)) * cp) >> 16) as i32;
            out.push(ap | ((cp as i32) << 16));
            val += inc;
        }
    }
    out
}

#[inline]
fn px(p: &[[u8; 4]], i: usize) -> [i32; 4] {
    let v = p[i];
    [v[0] as i32, v[1] as i32, v[2] as i32, v[3] as i32]
}

/// INTERPOLATE_PIXEL_256 on one channel (Qt computes two channels per 32-bit word; the result is identical).
#[inline]
fn lerp256(a: u8, wa: i32, b: u8, wb: i32) -> u8 { (((a as i32 * wa) + (b as i32 * wb)) >> 8) as u8 }

fn helper(src: &[[u8; 4]], mut idx: usize, xyap: i32, cxy: i32, step: usize) -> [i32; 4] {
    let p = px(src, idx);
    let mut acc = [p[0] * xyap, p[1] * xyap, p[2] * xyap, p[3] * xyap];
    let mut j = (1 << 14) - xyap;
    while j > cxy {
        idx += step;
        let p = px(src, idx);
        for c in 0..4 {
            acc[c] += p[c] * cxy;
        }
        j -= cxy;
    }
    idx += step;
    let p = px(src, idx);
    for c in 0..4 {
        acc[c] += p[c] * j;
    }
    acc
}

/// `QImage::scaled(w, h, IgnoreAspectRatio, SmoothTransformation)` for premultiplied ARGB (qSmoothScaleImage).
pub fn smooth_scale(src: &Pixmap, dw: u32, dh: u32) -> Pixmap {
    let (sw, sh) = (src.width() as i32, src.height() as i32);
    let (dw, dh) = (dw.max(1) as i32, dh.max(1) as i32);
    if (sw, sh) == (dw, dh) {
        return src.clone();
    }
    let pixels: Vec<[u8; 4]> = src.pixels().iter().map(|p| [p.red(), p.green(), p.blue(), p.alpha()]).collect();
    // guard for reads one past the end that the C code makes with zero weight
    let mut padded = pixels.clone();
    padded.extend(std::iter::repeat([0u8; 4]).take(sw as usize + 2));
    let xup = dw >= sw;
    let yup = dh >= sh;
    let xpoints = calc_points(sw, dw);
    let ypoints = calc_points(sh, dh);
    let xap = calc_apoints(sw, dw, xup);
    let yap = calc_apoints(sh, dh, yup);
    let sow = sw as usize;
    let mut out = Pixmap::new(dw as u32, dh as u32).unwrap();
    let data = out.pixels_mut();
    for y in 0..dh as usize {
        let row = ypoints[y] as usize * sow;
        for x in 0..dw as usize {
            let s = row + xpoints[x] as usize;
            let rgba: [u8; 4] = if xup && yup {
                let ya = yap[y];
                let xa = xap[x];
                let p0 = padded[s];
                if ya > 0 {
                    if xa > 0 {
                        let (p1, p2, p3) = (padded[s + 1], padded[s + sow], padded[s + sow + 1]);
                        let mut o = [0u8; 4];
                        for c in 0..4 {
                            let top = lerp256(p0[c], 256 - xa, p1[c], xa);
                            let bot = lerp256(p2[c], 256 - xa, p3[c], xa);
                            o[c] = lerp256(top, 256 - ya, bot, ya);
                        }
                        o
                    } else {
                        let p2 = padded[s + sow];
                        let mut o = [0u8; 4];
                        for c in 0..4 {
                            o[c] = lerp256(p0[c], 256 - ya, p2[c], ya);
                        }
                        o
                    }
                } else if xa > 0 {
                    let p1 = padded[s + 1];
                    let mut o = [0u8; 4];
                    for c in 0..4 {
                        o[c] = lerp256(p0[c], 256 - xa, p1[c], xa);
                    }
                    o
                } else {
                    p0
                }
            } else if xup {
                // up x, down y
                let cy = yap[y] >> 16;
                let ya = yap[y] & 0xffff;
                let mut a = helper(&padded, s, ya, cy, sow);
                let xa = xap[x];
                if xa > 0 {
                    let b = helper(&padded, s + 1, ya, cy, sow);
                    for c in 0..4 {
                        a[c] = (a[c] * (256 - xa) + b[c] * xa) >> 8;
                    }
                }
                [(a[0] >> 14) as u8, (a[1] >> 14) as u8, (a[2] >> 14) as u8, (a[3] >> 14) as u8]
            } else if yup {
                // down x, up y
                let cx = xap[x] >> 16;
                let xa = xap[x] & 0xffff;
                let mut a = helper(&padded, s, xa, cx, 1);
                let ya = yap[y];
                if ya > 0 {
                    let b = helper(&padded, s + sow, xa, cx, 1);
                    for c in 0..4 {
                        a[c] = (a[c] * (256 - ya) + b[c] * ya) >> 8;
                    }
                }
                [(a[0] >> 14) as u8, (a[1] >> 14) as u8, (a[2] >> 14) as u8, (a[3] >> 14) as u8]
            } else {
                let cy = yap[y] >> 16;
                let ya = yap[y] & 0xffff;
                let cx = xap[x] >> 16;
                let xa = xap[x] & 0xffff;
                let mut sp = s;
                let rx = helper(&padded, sp, xa, cx, 1);
                let mut acc = [0i64; 4];
                for c in 0..4 {
                    acc[c] = ((rx[c] >> 4) as i64) * ya as i64;
                }
                let mut j = (1 << 14) - ya;
                while j > cy {
                    sp += sow;
                    let rx = helper(&padded, sp, xa, cx, 1);
                    for c in 0..4 {
                        acc[c] += ((rx[c] >> 4) as i64) * cy as i64;
                    }
                    j -= cy;
                }
                sp += sow;
                let rx = helper(&padded, sp, xa, cx, 1);
                for c in 0..4 {
                    acc[c] += ((rx[c] >> 4) as i64) * j as i64;
                }
                [(acc[0] >> 24) as u8, (acc[1] >> 24) as u8, (acc[2] >> 24) as u8, (acc[3] >> 24) as u8]
            };
            let a = rgba[3];
            data[y * dw as usize + x] = PremultipliedColorU8::from_rgba(rgba[0].min(a), rgba[1].min(a), rgba[2].min(a), a).unwrap();
        }
    }
    out
}

/// `QImage::scaled(w, h, IgnoreAspectRatio, FastTransformation)`: nearest neighbour exactly like Qt's
/// `qt_scale_image_32bit` (16.16 fixed-point stepping from the first pixel centre).
pub fn fast_scale(src: &Pixmap, dw: u32, dh: u32) -> Pixmap {
    let (sw, sh) = (src.width(), src.height());
    let (dw, dh) = (dw.max(1), dh.max(1));
    if (sw, sh) == (dw, dh) {
        return src.clone();
    }
    // transformed() scales by newSize / size; the painter maps the source rect onto that target
    let mx = dw as f64 / sw as f64;
    let my = dh as f64 / sh as f64;
    let (tw, th) = (sw as f64 * mx, sh as f64 * my);
    let sx = sw as f64 / tw;
    let sy = sh as f64 / th;
    let ix = (65536.0 * sx) as i64;
    let iy = (65536.0 * sy) as i64;
    let basex = (0.5 * sx * 65536.0).ceil() as i64 - 1;
    let basey = (0.5 * sy * 65536.0).ceil() as i64 - 1;
    let mut out = Pixmap::new(dw, dh).unwrap();
    let s = src.pixels();
    let d = out.pixels_mut();
    for y in 0..dh as i64 {
        let syi = (basey + iy * y) >> 16;
        if syi < 0 || syi >= sh as i64 {
            continue;
        }
        for x in 0..dw as i64 {
            let sxi = (basex + ix * x) >> 16;
            if sxi < 0 || sxi >= sw as i64 {
                continue;
            }
            d[(y * dw as i64 + x) as usize] = s[(syi * sw as i64 + sxi) as usize];
        }
    }
    out
}

/// `transformed(QTransform().rotate(deg))` for 90/180/270 (Qt rotates these exactly).
pub fn rotate_right_angle(src: &Pixmap, degrees: i64) -> Pixmap {
    let (w, h) = (src.width(), src.height());
    let s = src.pixels();
    match degrees.rem_euclid(360) {
        90 => {
            let mut out = Pixmap::new(h, w).unwrap();
            let d = out.pixels_mut();
            for y in 0..h {
                for x in 0..w {
                    // clockwise: (x, y) -> (h - 1 - y, x)
                    d[(x * h + (h - 1 - y)) as usize] = s[(y * w + x) as usize];
                }
            }
            out
        }
        180 => {
            let mut out = Pixmap::new(w, h).unwrap();
            let d = out.pixels_mut();
            for i in 0..(w * h) as usize {
                d[(w * h) as usize - 1 - i] = s[i];
            }
            out
        }
        270 => {
            let mut out = Pixmap::new(h, w).unwrap();
            let d = out.pixels_mut();
            for y in 0..h {
                for x in 0..w {
                    d[((w - 1 - x) * h + y) as usize] = s[(y * w + x) as usize];
                }
            }
            out
        }
        _ => src.clone(),
    }
}

// ---------------------------------------------------------------------------------------------- text

/// `QFont(family)` with a pixel size, bold and italic (PreferNoHinting): design metrics, HarfBuzz shaping.
pub struct QtFont {
    pub face: Face,
    pub size: f64,
    /// Synthesised italic (the face itself is upright): FreeType's oblique shear.
    pub oblique: bool,
}

fn fixed_trunc(v: f64) -> f64 { (v * 64.0).trunc() / 64.0 }

impl QtFont {
    pub fn new(fonts: &FontLibrary, family: &str, size: i64, bold: bool, italic: bool) -> Self {
        let face = fonts.face(&FontKey { file: None, family: family.to_string(), bold, italic });
        let is_italic = ttf_parser::Face::parse(&face.data, 0).map(|f| f.is_italic() || f.is_oblique()).unwrap_or(false);
        Self { face, size: size.max(4) as f64, oblique: italic && !is_italic }
    }

    fn scale(&self) -> f64 { self.size / self.face.units_per_em as f64 }

    /// `QFontMetricsF::ascent()`.
    pub fn ascent(&self) -> f64 { fixed_trunc(self.face.hhea_ascender as f64 * self.scale()) }
    /// `QFontMetricsF::descent()`.
    pub fn descent(&self) -> f64 { fixed_trunc(-(self.face.hhea_descender as f64) * self.scale()) }
    /// `QFontMetricsF::height()`.
    pub fn height(&self) -> f64 { self.ascent() + self.descent() }

    /// Shaped glyphs: (glyph id, x offset in px, y offset in px, advance in px).
    pub fn shape(&self, text: &str) -> Vec<(u16, f64, f64, f64)> {
        let Some(face) = rustybuzz::Face::from_slice(&self.face.data, 0) else { return Vec::new() };
        let mut buffer = rustybuzz::UnicodeBuffer::new();
        buffer.push_str(text);
        buffer.guess_segment_properties();
        let glyphs = rustybuzz::shape(&face, &[], buffer);
        let s = self.scale();
        let ppem64 = self.size * 64.0;
        let upem = self.face.units_per_em as f64;
        glyphs
            .glyph_infos()
            .iter()
            .zip(glyphs.glyph_positions())
            .map(|(info, pos)| {
                let gid = info.glyph_id as u16;
                let nominal = face.glyph_hor_advance(ttf_parser::GlyphId(gid)).unwrap_or(0) as f64;
                // Qt: the glyph's own advance (16.16 linear advance truncated to 26.6) plus the HarfBuzz
                // positioning delta (kerning) at a 26.6 scale.
                let adv = fixed_trunc(nominal * s);
                let delta = ((pos.x_advance as f64 - nominal) * ppem64 / upem).round() / 64.0;
                let xo = (pos.x_offset as f64 * ppem64 / upem).round() / 64.0;
                let yo = (pos.y_offset as f64 * ppem64 / upem).round() / 64.0;
                (gid, xo, yo, adv + delta)
            })
            .collect()
    }

    /// `QFontMetricsF::horizontalAdvance(text)`.
    pub fn advance(&self, text: &str) -> f64 { self.shape(text).iter().map(|g| g.3).sum() }

    /// `QPainterPath::addText(QPointF(x, baseline), font, text)`.
    pub fn path(&self, text: &str, x: f64, baseline: f64) -> Option<Path> {
        let face = ttf_parser::Face::parse(&self.face.data, 0).ok()?;
        let s = self.scale() as f32;
        let mut pb = PathBuilder::new();
        let mut pen = x;
        for (gid, xo, yo, adv) in self.shape(text) {
            let ox = (pen + xo) as f32;
            let oy = (baseline - yo) as f32;
            let shear = if self.oblique { 0x366A as f32 / 65536.0 } else { 0.0 };
            let mut b = Outline { pb: &mut pb, s, ox, oy, shear };
            face.outline_glyph(ttf_parser::GlyphId(gid), &mut b);
            pen += adv;
        }
        pb.finish()
    }
}

struct Outline<'a> {
    pb: &'a mut PathBuilder,
    s: f32,
    ox: f32,
    oy: f32,
    shear: f32,
}

impl Outline<'_> {
    fn p(&self, x: f32, y: f32) -> (f32, f32) {
        let (x, y) = (x * self.s, y * self.s);
        (self.ox + x + y * self.shear, self.oy - y)
    }
}

impl ttf_parser::OutlineBuilder for Outline<'_> {
    fn move_to(&mut self, x: f32, y: f32) {
        let (a, b) = self.p(x, y);
        self.pb.move_to(a, b);
    }
    fn line_to(&mut self, x: f32, y: f32) {
        let (a, b) = self.p(x, y);
        self.pb.line_to(a, b);
    }
    fn quad_to(&mut self, x1: f32, y1: f32, x: f32, y: f32) {
        let (a, b) = self.p(x1, y1);
        let (c, d) = self.p(x, y);
        self.pb.quad_to(a, b, c, d);
    }
    fn curve_to(&mut self, x1: f32, y1: f32, x2: f32, y2: f32, x: f32, y: f32) {
        let (a, b) = self.p(x1, y1);
        let (c, d) = self.p(x2, y2);
        let (e, f) = self.p(x, y);
        self.pb.cubic_to(a, b, c, d, e, f);
    }
    fn close(&mut self) { self.pb.close(); }
}

/// Identity helper for callers composing transforms.
pub fn translate(x: f64, y: f64) -> Transform { Transform::from_translate(x as f32, y as f32) }

#[cfg(test)]
mod tests {
    use super::*;
    use chrono::NaiveDate;

    #[test]
    fn formats() {
        let t = NaiveDate::from_ymd_opt(2026, 12, 25).unwrap().and_hms_opt(14, 37, 5).unwrap();
        assert_eq!(qt_format(&t, "hh:mm:ss AP", true), "02:37:05 PM");
        assert_eq!(qt_format(&t, "HH:mm", true), "14:37");
        assert_eq!(qt_format(&t, "dddd, d MMMM", false), "Friday, 25 December");
        assert_eq!(qt_format(&t, "ddd dd MMM", false), "Fri 25 Dec");
        assert_eq!(qt_format(&t, "MM/dd/yyyy", false), "12/25/2026");
        assert_eq!(qt_format(&t, "'at' HH", true), "at 14");
    }
}
