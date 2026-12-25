//! Studio 2 renderer (port of `studio2/render.py`): draws a document into an LCD-sized image the way the Python
//! app does with QPainter (anti-aliased paths, design-metric text, Qt's smooth scaler for blur), on tiny-skia.
//!
//! Per-layer images are cached by (layer settings, shown value) so a frame only redraws layers whose content
//! changed; backgrounds are cached by their settings and size.

use std::collections::{HashMap, VecDeque};
use std::f64::consts::PI;
use std::path::{Path as FsPath, PathBuf};

use chrono::{DateTime, Local};
use image::RgbaImage;
use serde_json::Value;
use tiny_skia::{
    BlendMode, FillRule, FilterQuality, GradientStop, LineCap, LineJoin, LinearGradient, Mask, Paint, Path, PathBuilder, Pixmap, PixmapPaint,
    Point, PremultipliedColorU8, Rect, Shader, SpreadMode, Stroke, StrokeDash, Transform,
};

use super::qt::{self, QtFont, qcolor};
use super::{SENSORS, canvas, design_size, sensor_meta};
use crate::render::{History, HistorySample};
use crate::sensor::{ResolvedSensor, SensorScalar, SensorSource};
use crate::text::FontLibrary;

/// Room around a layer for its shadow / glow.
pub const PAD: i64 = 24;
pub const LAYER_CACHE: usize = 160;
pub const ASSET_CACHE: usize = 24;

struct Lru<V> {
    map: HashMap<String, V>,
    order: VecDeque<String>,
    limit: usize,
}

impl<V> Lru<V> {
    fn new(limit: usize) -> Self { Self { map: HashMap::new(), order: VecDeque::new(), limit } }
    fn get(&mut self, k: &str) -> Option<&V> {
        if self.map.contains_key(k) {
            if let Some(i) = self.order.iter().position(|x| x == k) {
                let key = self.order.remove(i).unwrap();
                self.order.push_back(key);
            }
        }
        self.map.get(k)
    }
    fn insert(&mut self, k: String, v: V) {
        if self.map.insert(k.clone(), v).is_none() {
            self.order.push_back(k);
        }
        while self.order.len() > self.limit {
            if let Some(old) = self.order.pop_front() {
                self.map.remove(&old);
            }
        }
    }
    fn len(&self) -> usize { self.map.len() }
}

/// Renderer diagnostics (`diagnostics()`).
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Studio2Diagnostics {
    pub renders: u64,
    pub layer_cache: usize,
    pub layer_hits: u64,
    pub layer_misses: u64,
    pub asset_cache: usize,
}

/// Options of one render call.
#[derive(Debug, Clone, Default)]
pub struct Studio2RenderOptions<'a> {
    pub asset_root: Option<&'a FsPath>,
    pub output_size: Option<(u32, u32)>,
    pub now: Option<DateTime<Local>>,
    pub transparent_background: bool,
    /// Animation clock in seconds (None = `now` as a Unix timestamp).
    pub clock: Option<f64>,
    /// Leave this layer out (the editor draws the dragged layer itself).
    pub skip_layer: Option<&'a str>,
}

pub struct Studio2Renderer {
    pub fonts: FontLibrary,
    layers: Lru<Pixmap>,
    assets: Lru<Pixmap>,
    background: Option<(String, Pixmap)>,
    pub renders: u64,
    pub layer_hits: u64,
    pub layer_misses: u64,
}

impl Default for Studio2Renderer {
    fn default() -> Self { Self::new(FontLibrary::new()) }
}

#[derive(Clone, Copy, Debug)]
struct R {
    x: f64,
    y: f64,
    w: f64,
    h: f64,
}

impl R {
    fn new(x: f64, y: f64, w: f64, h: f64) -> Self { Self { x, y, w, h } }
    fn right(&self) -> f64 { self.x + self.w }
    fn bottom(&self) -> f64 { self.y + self.h }
    fn cx(&self) -> f64 { self.x + self.w / 2.0 }
    fn cy(&self) -> f64 { self.y + self.h / 2.0 }
    fn adjusted(&self, a: f64, b: f64, c: f64, d: f64) -> Self { Self::new(self.x + a, self.y + b, self.w - a + c, self.h - b + d) }
}

fn s(layer: &Value, k: &str) -> String { layer[k].as_str().unwrap_or("").to_string() }
fn f(layer: &Value, k: &str) -> f64 { layer[k].as_f64().unwrap_or(0.0) }
fn b(layer: &Value, k: &str) -> bool { layer[k].as_bool().unwrap_or(false) }
fn col(layer: &Value, k: &str) -> [u8; 4] { qcolor(layer[k].as_str().unwrap_or("#000000")) }

/// `fit_rect(src, box, fit)`.
fn fit_rect(sw: u32, sh: u32, bx: R, fit: &str) -> R {
    let (sw, sh) = (sw.max(1) as f64, sh.max(1) as f64);
    match fit {
        "stretch" => bx,
        "center" => R::new(bx.cx() - sw / 2.0, bx.cy() - sh / 2.0, sw, sh),
        _ => {
            let scale = if fit == "fill" { (bx.w / sw).max(bx.h / sh) } else { (bx.w / sw).min(bx.h / sh) };
            let (w, h) = (sw * scale, sh * scale);
            R::new(bx.cx() - w / 2.0, bx.cy() - h / 2.0, w, h)
        }
    }
}

fn unit_suffix(unit: &str) -> String { if unit.starts_with('°') || unit.starts_with('%') { unit.to_string() } else { format!(" {unit}") } }

/// `format_value(layer, sensor, binding_key, unit_key)`: (text, number).
pub fn format_value(layer: &Value, sensor: &ResolvedSensor, binding_key: &str) -> (String, Option<f64>) {
    let value = match &sensor.value {
        Some(v) if sensor.available => v,
        _ => return ("--".into(), None),
    };
    match value {
        SensorScalar::Int(_) | SensorScalar::Float(_) => {
            let number = value.as_f64().unwrap_or(0.0);
            let decimals = layer["decimals"].as_i64().unwrap_or(0).max(0) as usize;
            let own = layer.get("unit").and_then(Value::as_str).unwrap_or("");
            let unit = if !own.is_empty() {
                own.to_string()
            } else {
                let meta = sensor_meta(layer[binding_key].as_str().unwrap_or("")).1;
                if !meta.is_empty() { meta } else if !sensor.unit.is_empty() { unit_suffix(&sensor.unit) } else { String::new() }
            };
            (format!("{}{}", crate::py::fixed(number, decimals), unit), Some(number))
        }
        SensorScalar::Text(t) => (t.clone(), None),
        SensorScalar::Bool(v) => ((if *v { "True" } else { "False" }).into(), None),
    }
}

/// The layer's own label; otherwise the built-in name, or the provider's sensor name for provider sensors.
pub fn sensor_label(layer: &Value, sensor: &ResolvedSensor, binding_key: &str, label_key: &str) -> String {
    let own = layer[label_key].as_str().unwrap_or("");
    if !own.is_empty() {
        return own.to_string();
    }
    let binding = layer[binding_key].as_str().unwrap_or("");
    if !SENSORS.iter().any(|x| x.0 == binding) && !sensor.label.is_empty() {
        return sensor.label.chars().take(28).collect();
    }
    sensor_meta(binding).0
}

pub fn format_time(layer: &Value, now: &DateTime<Local>) -> String {
    let fmt = layer["format"].as_str().unwrap_or("");
    qt::qt_format(&now.naive_local(), fmt, layer["type"] == "time")
}

fn upper(s: &str) -> String { s.to_uppercase() }

fn paint_color(c: [u8; 4]) -> Paint<'static> {
    let mut p = Paint::default();
    p.set_color_rgba8(c[0], c[1], c[2], c[3]);
    p.anti_alias = true;
    p
}

fn pen(width: f64, cap: LineCap, join: LineJoin) -> Stroke {
    // Qt: width 0 is a cosmetic 1-pixel pen
    Stroke { width: if width <= 0.0 { 1.0 } else { width as f32 }, line_cap: cap, line_join: join, ..Default::default() }
}

fn line_path(x0: f64, y0: f64, x1: f64, y1: f64) -> Option<Path> {
    let mut pb = PathBuilder::new();
    pb.move_to(x0 as f32, y0 as f32);
    pb.line_to(x1 as f32, y1 as f32);
    pb.finish()
}

const KAPPA: f64 = 0.552_284_749_830_793_4;

/// Qt-style elliptical arc (`drawArc` / `arcTo`): start and span in degrees, counter-clockwise from 3 o'clock
/// (screen coordinates, y down), negative span runs clockwise.
fn arc_path(r: R, start_deg: f64, span_deg: f64) -> Option<Path> {
    let (cx, cy, rx, ry) = (r.cx(), r.cy(), r.w / 2.0, r.h / 2.0);
    if span_deg == 0.0 {
        return None;
    }
    let span = span_deg.clamp(-360.0, 360.0);
    let n = (span.abs() / 90.0).ceil().max(1.0) as usize;
    let step = span / n as f64;
    let pt = |deg: f64| {
        let a = deg.to_radians();
        (cx + rx * a.cos(), cy - ry * a.sin())
    };
    let mut pb = PathBuilder::new();
    let (x0, y0) = pt(start_deg);
    pb.move_to(x0 as f32, y0 as f32);
    for i in 0..n {
        let a0 = (start_deg + step * i as f64).to_radians();
        let a1 = (start_deg + step * (i + 1) as f64).to_radians();
        let k = 4.0 / 3.0 * ((a1 - a0) / 4.0).tan();
        let (c0, s0, c1, s1) = (a0.cos(), a0.sin(), a1.cos(), a1.sin());
        let p1 = (cx + rx * (c0 - k * s0), cy - ry * (s0 + k * c0));
        let p2 = (cx + rx * (c1 + k * s1), cy - ry * (s1 - k * c1));
        let p3 = (cx + rx * c1, cy - ry * s1);
        pb.cubic_to(p1.0 as f32, p1.1 as f32, p2.0 as f32, p2.1 as f32, p3.0 as f32, p3.1 as f32);
    }
    pb.finish()
}

fn ellipse_path(r: R) -> Option<Path> { Rect::from_xywh(r.x as f32, r.y as f32, r.w as f32, r.h as f32).and_then(PathBuilder::from_oval) }

/// `QPainterPath::addRoundedRect(r, rx, ry)` (absolute radii, clamped to half the size).
fn rounded_rect_path(r: R, rx: f64, ry: f64) -> Option<Path> {
    let rx = rx.min(r.w / 2.0).max(0.0);
    let ry = ry.min(r.h / 2.0).max(0.0);
    if rx <= 0.0 || ry <= 0.0 {
        return Rect::from_xywh(r.x as f32, r.y as f32, r.w as f32, r.h as f32).map(PathBuilder::from_rect);
    }
    let (x, y, w, h) = (r.x, r.y, r.w, r.h);
    let (kx, ky) = (rx * KAPPA, ry * KAPPA);
    let mut pb = PathBuilder::new();
    let m = |v: f64| v as f32;
    pb.move_to(m(x + rx), m(y));
    pb.line_to(m(x + w - rx), m(y));
    pb.cubic_to(m(x + w - rx + kx), m(y), m(x + w), m(y + ry - ky), m(x + w), m(y + ry));
    pb.line_to(m(x + w), m(y + h - ry));
    pb.cubic_to(m(x + w), m(y + h - ry + ky), m(x + w - rx + kx), m(y + h), m(x + w - rx), m(y + h));
    pb.line_to(m(x + rx), m(y + h));
    pb.cubic_to(m(x + rx - kx), m(y + h), m(x), m(y + h - ry + ky), m(x), m(y + h - ry));
    pb.line_to(m(x), m(y + ry));
    pb.cubic_to(m(x), m(y + ry - ky), m(x + rx - kx), m(y), m(x + rx), m(y));
    pb.close();
    pb.finish()
}

/// A painter on a pixmap with a fixed transform (the layer painter is translated by PAD).
struct Painter<'a> {
    pm: &'a mut Pixmap,
    ts: Transform,
}

impl Painter<'_> {
    fn fill(&mut self, path: Option<Path>, paint: &Paint) {
        if let Some(p) = path {
            self.pm.fill_path(&p, paint, FillRule::Winding, self.ts, None);
        }
    }
    fn fill_color(&mut self, path: Option<Path>, c: [u8; 4]) { self.fill(path, &paint_color(c)); }
    fn stroke(&mut self, path: Option<Path>, paint: &Paint, stroke: &Stroke) {
        if let Some(p) = path {
            self.pm.stroke_path(&p, paint, stroke, self.ts, None);
        }
    }
    fn stroke_color(&mut self, path: Option<Path>, c: [u8; 4], stroke: &Stroke) { self.stroke(path, &paint_color(c), stroke); }

    /// Stroke with a QConicalGradient brush (Qt: angle in degrees, stops at positions, repeat spread).
    fn stroke_conical(&mut self, path: Option<Path>, stroke: &Stroke, center: (f64, f64), angle_deg: f64, stops: &[(f64, [u8; 4])]) {
        let Some(path) = path else { return };
        let Some(outline) = path.stroke(stroke, 1.0) else { return };
        let (w, h) = (self.pm.width(), self.pm.height());
        let Some(mut mask) = Mask::new(w, h) else { return };
        mask.fill_path(&outline, FillRule::Winding, true, self.ts);
        let inv = self.ts.invert().unwrap_or_default();
        let table = gradient_table(stops);
        let a0 = angle_deg.to_radians();
        let data = mask.data();
        let pixels = self.pm.pixels_mut();
        for y in 0..h {
            for x in 0..w {
                let cov = data[(y * w + x) as usize];
                if cov == 0 {
                    continue;
                }
                let mut p = Point::from_xy(x as f32 + 0.5, y as f32 + 0.5);
                inv.map_point(&mut p);
                let (rx, ry) = (p.x as f64 - center.0, p.y as f64 - center.1);
                let angle = ry.atan2(rx) + a0;
                let pos = 1.0 - angle / (2.0 * PI);
                let mut ipos = (pos * 1023.0 + 0.5) as i64; // int(): truncation toward zero
                ipos = ipos.rem_euclid(1024);
                let c = table[ipos as usize];
                let src = scale_premul(c, cov as u32);
                let i = (y * w + x) as usize;
                pixels[i] = source_over(pixels[i], src);
            }
        }
    }
}

/// 1024-entry colour table like Qt's gradient cache (premultiplied colours interpolated linearly).
fn gradient_table(stops: &[(f64, [u8; 4])]) -> Vec<[u8; 4]> {
    let pm: Vec<(f64, [f64; 4])> = stops
        .iter()
        .map(|(p, c)| {
            let a = c[3] as f64 / 255.0;
            (*p, [c[0] as f64 * a, c[1] as f64 * a, c[2] as f64 * a, c[3] as f64])
        })
        .collect();
    (0..1024)
        .map(|i| {
            let t = i as f64 / 1023.0;
            let mut c = pm[0].1;
            if t >= pm[pm.len() - 1].0 {
                c = pm[pm.len() - 1].1;
            } else {
                for w in pm.windows(2) {
                    if t >= w[0].0 && t <= w[1].0 {
                        let span = w[1].0 - w[0].0;
                        let k = if span > 0.0 { (t - w[0].0) / span } else { 1.0 };
                        for ch in 0..4 {
                            c[ch] = w[0].1[ch] + (w[1].1[ch] - w[0].1[ch]) * k;
                        }
                        break;
                    }
                }
            }
            [c[0].round() as u8, c[1].round() as u8, c[2].round() as u8, c[3].round() as u8]
        })
        .collect()
}

fn mul255(a: u32, b: u32) -> u32 {
    let t = a * b;
    (t + (t >> 8) + 0x80) >> 8
}

fn scale_premul(c: [u8; 4], cov: u32) -> [u8; 4] { [mul255(c[0] as u32, cov) as u8, mul255(c[1] as u32, cov) as u8, mul255(c[2] as u32, cov) as u8, mul255(c[3] as u32, cov) as u8] }

fn source_over(dst: PremultipliedColorU8, s: [u8; 4]) -> PremultipliedColorU8 {
    let ia = 255 - s[3] as u32;
    let r = (s[0] as u32 + mul255(dst.red() as u32, ia)).min(255);
    let g = (s[1] as u32 + mul255(dst.green() as u32, ia)).min(255);
    let bb = (s[2] as u32 + mul255(dst.blue() as u32, ia)).min(255);
    let a = (s[3] as u32 + mul255(dst.alpha() as u32, ia)).min(255);
    PremultipliedColorU8::from_rgba(r.min(a) as u8, g.min(a) as u8, bb.min(a) as u8, a as u8).unwrap_or(PremultipliedColorU8::TRANSPARENT)
}

/// `blur(image, radius)`: scale down and back up twice with Qt's smooth scaler.
pub fn blur(image: &Pixmap, radius: i64) -> Pixmap {
    if radius <= 0 {
        return image.clone();
    }
    let (w, h) = (image.width() as i64, image.height() as i64);
    let factor = radius.clamp(2, 32);
    let small = qt::smooth_scale(image, (w / factor).max(1) as u32, (h / factor).max(1) as u32);
    let half = (factor / 2).max(1);
    let small = qt::smooth_scale(&small, (w / half).max(1) as u32, (h / half).max(1) as u32);
    qt::smooth_scale(&small, w as u32, h as u32)
}

/// `pixelate(image, block)`.
pub fn pixelate(image: &Pixmap, block: i64) -> Pixmap {
    if block <= 1 {
        return image.clone();
    }
    let (w, h) = (image.width() as i64, image.height() as i64);
    let small = qt::fast_scale(image, (w / block).max(1) as u32, (h / block).max(1) as u32);
    qt::fast_scale(&small, w as u32, h as u32)
}

/// `_tint`: the colour, shaped by the image's alpha (CompositionMode_DestinationIn).
fn tint(image: &Pixmap, c: [u8; 4]) -> Pixmap {
    let pc = qt::premultiply(c);
    let mut out = image.clone();
    for p in out.pixels_mut() {
        let a = p.alpha() as u32;
        *p = PremultipliedColorU8::from_rgba(mul255(pc.red() as u32, a) as u8, mul255(pc.green() as u32, a) as u8, mul255(pc.blue() as u32, a) as u8, mul255(pc.alpha() as u32, a) as u8)
            .unwrap_or(PremultipliedColorU8::TRANSPARENT);
    }
    out
}

fn draw_pixmap(dst: &mut Pixmap, src: &Pixmap, ts: Transform, opacity: f32, mask: Option<&Mask>) {
    let integral = ts.sx == 1.0 && ts.sy == 1.0 && ts.kx == 0.0 && ts.ky == 0.0 && ts.tx.fract() == 0.0 && ts.ty.fract() == 0.0;
    let paint = PixmapPaint {
        opacity,
        blend_mode: BlendMode::SourceOver,
        quality: if integral { FilterQuality::Nearest } else { FilterQuality::Bilinear },
    };
    dst.draw_pixmap(0, 0, src.as_ref(), &paint, ts, mask);
}

/// Draw `src` into the rectangle `target` (QPainter::drawImage(QRectF, QImage), smooth transform).
fn draw_into(dst: &mut Pixmap, base: Transform, src: &Pixmap, target: R, mask: Option<&Mask>) {
    let ts = base.pre_translate(target.x as f32, target.y as f32).pre_scale((target.w / src.width() as f64) as f32, (target.h / src.height() as f64) as f32);
    draw_pixmap(dst, src, ts, 1.0, mask);
}

impl Studio2Renderer {
    pub fn new(fonts: FontLibrary) -> Self {
        Self { fonts, layers: Lru::new(LAYER_CACHE), assets: Lru::new(ASSET_CACHE), background: None, renders: 0, layer_hits: 0, layer_misses: 0 }
    }

    pub fn diagnostics(&self) -> Studio2Diagnostics {
        Studio2Diagnostics { renders: self.renders, layer_cache: self.layers.len(), layer_hits: self.layer_hits, layer_misses: self.layer_misses, asset_cache: self.assets.len() }
    }

    /// The runtime protocol: a straight-alpha RGBA frame at the output size (opaque unless transparent).
    pub fn render(&mut self, doc: &Value, resolved: &dyn SensorSource, history: &History, opts: &Studio2RenderOptions) -> RgbaImage {
        let now = opts.now.unwrap_or_else(Local::now);
        let mut image = self.render_pixmap(doc, resolved, history, opts.asset_root, &now, opts.transparent_background, opts.clock, opts.skip_layer);
        let target = opts.output_size.or_else(|| canvas(doc["display"].as_str().unwrap_or(""))).unwrap_or((image.width(), image.height()));
        if (image.width(), image.height()) != target {
            image = qt::smooth_scale(&image, target.0, target.1);
        }
        let mut out = qt::unpremultiply(&image);
        if !opts.transparent_background {
            // PIL convert("RGB") drops alpha
            for p in out.pixels_mut() {
                p.0[3] = 255;
            }
        }
        self.renders += 1;
        out
    }

    /// The panel-oriented frame, premultiplied (portrait documents are rotated onto the landscape panel).
    #[allow(clippy::too_many_arguments)]
    pub fn render_pixmap(
        &mut self, doc: &Value, resolved: &dyn SensorSource, history: &History, asset_root: Option<&FsPath>, now: &DateTime<Local>, transparent: bool,
        clock: Option<f64>, skip_layer: Option<&str>,
    ) -> Pixmap {
        let t = clock.unwrap_or_else(|| now.timestamp() as f64 + now.timestamp_subsec_nanos() as f64 / 1e9);
        let (dw, dh) = design_size(doc);
        let mut canvas_pm = Pixmap::new(dw, dh).expect("canvas size");
        if !transparent {
            let bg = self.background_image(doc, asset_root, dw, dh, transparent);
            draw_pixmap(&mut canvas_pm, &bg, Transform::identity(), 1.0, None);
        }
        for layer in doc["layers"].as_array().into_iter().flatten() {
            if b(layer, "visible") && Some(layer["id"].as_str().unwrap_or("")) != skip_layer {
                self.draw_layer(&mut canvas_pm, layer, resolved, history, asset_root, now, t);
            }
        }
        let rotation = doc["rotation"].as_f64().unwrap_or(0.0) as i64;
        if rotation != 0 { qt::rotate_right_angle(&canvas_pm, rotation) } else { canvas_pm }
    }

    fn background_image(&mut self, doc: &Value, asset_root: Option<&FsPath>, w: u32, h: u32, transparent: bool) -> Pixmap {
        let bg = &doc["background"];
        let key = format!("{}|{w}|{h}|{:?}|{transparent}", bg, asset_root);
        if let Some((k, img)) = &self.background {
            if *k == key {
                return img.clone();
            }
        }
        let mut image = Pixmap::new(w, h).unwrap();
        let base = qt::premultiply(col(bg, "color"));
        image.pixels_mut().fill(base);
        let kind = s(bg, "kind");
        if kind == "gradient" {
            let a = f(bg, "angle").to_radians();
            let (cx, cy) = (w as f64 / 2.0, h as f64 / 2.0);
            let r = (w as f64).hypot(h as f64) / 2.0;
            let shader = LinearGradient::new(
                Point::from_xy((cx - a.cos() * r) as f32, (cy - a.sin() * r) as f32),
                Point::from_xy((cx + a.cos() * r) as f32, (cy + a.sin() * r) as f32),
                vec![GradientStop::new(0.0, qt::sk_color(col(bg, "color"))), GradientStop::new(1.0, qt::sk_color(col(bg, "color2")))],
                SpreadMode::Pad,
                Transform::identity(),
            );
            if let Some(shader) = shader {
                let paint = Paint { shader, anti_alias: true, ..Default::default() };
                image.fill_rect(Rect::from_xywh(0.0, 0.0, w as f32, h as f32).unwrap(), &paint, Transform::identity(), None);
            }
        } else if (kind == "image" || kind == "video") && !s(bg, "asset").is_empty() {
            if let Some(src) = self.asset(asset_root, &s(bg, "asset"), kind == "video") {
                let target = fit_rect(src.width(), src.height(), R::new(0.0, 0.0, w as f64, h as f64), &s(bg, "fit"));
                draw_into(&mut image, Transform::identity(), &src, target, None);
            }
        }
        let px = bg["pixelate"].as_i64().unwrap_or(0);
        if px != 0 {
            image = pixelate(&image, px);
        }
        let bl = bg["blur"].as_i64().unwrap_or(0);
        if bl != 0 {
            image = blur(&image, bl);
        }
        let dim = f(bg, "dim");
        if dim != 0.0 {
            let mut paint = Paint::default();
            paint.set_color_rgba8(0, 0, 0, (255.0 * dim) as u8);
            image.fill_rect(Rect::from_xywh(0.0, 0.0, w as f32, h as f32).unwrap(), &paint, Transform::identity(), None);
        }
        self.background = Some((key, image.clone()));
        image
    }

    fn asset(&mut self, asset_root: Option<&FsPath>, name: &str, poster: bool) -> Option<Pixmap> {
        let root = asset_root?;
        if name.is_empty() {
            return None;
        }
        let path: PathBuf = name.split('/').fold(root.to_path_buf(), |p, part| p.join(part));
        let (stamp, _) = crate::media::file_stamp(&path)?;
        let key = format!("{}|{stamp}", path.display());
        if let Some(img) = self.assets.get(&key) {
            return Some(img.clone());
        }
        let rgba = match crate::render::load_rgba(&path) {
            Some(img) => Some(img),
            None if poster => crate::media::poster_frame(&path).map(|i| image::DynamicImage::ImageRgb8(i).to_rgba8()),
            None => None,
        }?;
        let pm = qt::to_pixmap(&rgba)?;
        self.assets.insert(key, pm.clone());
        Some(pm)
    }

    /// Cache key of what the layer shows; graphs are never cached.
    fn content_key(&self, layer: &Value, resolved: &dyn SensorSource, now: &DateTime<Local>) -> Option<String> {
        let kind = s(layer, "type");
        let extra = match kind.as_str() {
            "sensor" | "ring" | "gauge" | "bar" => format_value(layer, &resolved.resolve(&s(layer, "binding")), "binding").0,
            "duo" => format!(
                "{}|{}",
                format_value(layer, &resolved.resolve(&s(layer, "binding")), "binding").0,
                format_value(layer, &resolved.resolve(&s(layer, "binding2")), "binding2").0
            ),
            "time" | "date" => format_time(layer, now),
            "graph" => return None,
            _ => String::new(),
        };
        Some(format!("{}\u{0}{}", layer, extra))
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_layer(&mut self, canvas_pm: &mut Pixmap, layer: &Value, resolved: &dyn SensorSource, history: &History, asset_root: Option<&FsPath>, now: &DateTime<Local>, t: f64) {
        let key = self.content_key(layer, resolved, now);
        let cached = key.as_deref().and_then(|k| self.layers.get(k).cloned());
        let image = match cached {
            Some(img) => {
                self.layer_hits += 1;
                img
            }
            None => {
                self.layer_misses += 1;
                let img = self.layer_image(layer, resolved, history, asset_root, now);
                if let Some(k) = key {
                    self.layers.insert(k, img.clone());
                }
                img
            }
        };
        let (x, y, w, h) = (f(layer, "x"), f(layer, "y"), f(layer, "w"), f(layer, "h"));
        let mut opacity = f(layer, "opacity");
        let (mut dx, mut dy, mut scale) = (0.0, 0.0, 1.0);
        let mut clip_scroll = None;
        let speed = f(layer, "anim_speed");
        match s(layer, "animation").as_str() {
            "fade" => opacity *= 0.35 + 0.65 * (0.5 + 0.5 * (t * 2.2 * speed).sin()),
            "pulse" => scale = 1.0 + 0.05 * (t * 3.0 * speed).sin(),
            "float" => dy = 7.0 * (t * 1.6 * speed).sin(),
            "fly_in" => {
                let cycle = 6.0 / speed;
                let phase = t.rem_euclid(cycle) / cycle;
                if phase < 0.18 {
                    let mut k = 1.0 - phase / 0.18;
                    k = k * k * (3.0 - 2.0 * k);
                    dx = -k * (w + x + 40.0);
                    opacity *= 1.0 - k;
                }
            }
            "scroll" => clip_scroll = Some((t * 90.0 * speed).rem_euclid(w + image.width() as f64)),
            _ => {}
        }
        let (cx, cy) = (x + w / 2.0 + dx, y + h / 2.0 + dy);
        let ts = Transform::from_translate(cx as f32, cy as f32).pre_rotate(f(layer, "rotation") as f32).pre_scale(scale as f32, scale as f32);
        let (iw, ih) = (image.width() as f64, image.height() as f64);
        if let Some(scroll) = clip_scroll {
            let mut mask = Mask::new(canvas_pm.width(), canvas_pm.height()).unwrap();
            if let Some(rect) = Rect::from_xywh((-w / 2.0) as f32, (-h / 2.0) as f32, w as f32, h as f32) {
                mask.fill_path(&PathBuilder::from_rect(rect), FillRule::Winding, true, ts);
            }
            let its = ts.pre_translate((w / 2.0 - scroll - PAD as f64) as f32, (-ih / 2.0) as f32);
            draw_pixmap(canvas_pm, &image, its, opacity as f32, Some(&mask));
        } else {
            let its = ts.pre_translate((-iw / 2.0) as f32, (-ih / 2.0) as f32);
            draw_pixmap(canvas_pm, &image, its, opacity as f32, None);
        }
    }

    fn layer_image(&mut self, layer: &Value, resolved: &dyn SensorSource, history: &History, asset_root: Option<&FsPath>, now: &DateTime<Local>) -> Pixmap {
        let (w, h) = (f(layer, "w"), f(layer, "h"));
        let mut body = Pixmap::new((w as i64 + 2 * PAD) as u32, (h as i64 + 2 * PAD) as u32).unwrap();
        {
            let mut p = Painter { pm: &mut body, ts: Transform::from_translate(PAD as f32, PAD as f32) };
            let r = R::new(0.0, 0.0, w, h);
            match s(layer, "type").as_str() {
                "text" => self.draw_text_layer(&mut p, layer, r),
                "time" | "date" => {
                    let text = format_time(layer, now);
                    let font = self.font(layer, "size", None);
                    self.text(&mut p, &text, &font, r, col(layer, "color"), &s(layer, "align"), layer["outline"].as_i64().unwrap_or(0), Some(col(layer, "outline_color")), 0.5);
                }
                "sensor" => self.draw_sensor(&mut p, layer, r, resolved),
                "duo" => self.draw_duo(&mut p, layer, r, resolved),
                "ring" => self.draw_ring(&mut p, layer, r, resolved),
                "gauge" => self.draw_gauge(&mut p, layer, r, resolved),
                "bar" => self.draw_bar(&mut p, layer, r, resolved),
                "graph" => self.draw_graph(&mut p, layer, r, history),
                "image" => self.draw_image(&mut p, layer, r, asset_root),
                "shape" => self.draw_shape(&mut p, layer, r),
                _ => {}
            }
        }
        if !(b(layer, "shadow") || b(layer, "glow")) {
            return body;
        }
        let mut out = Pixmap::new(body.width(), body.height()).unwrap();
        if b(layer, "glow") {
            let tinted = tint(&body, col(layer, "glow_color"));
            draw_pixmap(&mut out, &blur(&tinted, 10), Transform::identity(), 1.0, None);
            draw_pixmap(&mut out, &blur(&tinted, 4), Transform::identity(), 1.0, None);
        }
        if b(layer, "shadow") {
            let tinted = tint(&body, col(layer, "shadow_color"));
            draw_pixmap(&mut out, &blur(&tinted, 5), Transform::from_translate(4.0, 5.0), 1.0, None);
        }
        draw_pixmap(&mut out, &body, Transform::identity(), 1.0, None);
        out
    }

    // ------------------------------------------------------------------ text helpers

    fn font(&self, layer: &Value, size_key: &str, bold: Option<bool>) -> QtFont {
        let family = layer.get("font").and_then(Value::as_str).unwrap_or("Segoe UI");
        let size = layer.get(size_key).and_then(Value::as_f64).map(|v| v as i64).unwrap_or(24).max(4);
        let bold = bold.unwrap_or_else(|| layer.get("bold").and_then(Value::as_bool).unwrap_or(false));
        let italic = layer.get("italic").and_then(Value::as_bool).unwrap_or(false);
        QtFont::new(&self.fonts, family, size, bold, italic)
    }

    #[allow(clippy::too_many_arguments)]
    fn text(&self, p: &mut Painter, text: &str, font: &QtFont, rect: R, color: [u8; 4], align: &str, outline: i64, outline_color: Option<[u8; 4]>, valign: f64) {
        let width = font.advance(text);
        let x = match align {
            "center" => rect.x + (rect.w - width) / 2.0,
            "right" => rect.right() - width,
            _ => rect.x,
        };
        let y = rect.y + (rect.h - font.height()) * valign + font.ascent();
        let path = font.path(text, x, y);
        if outline != 0 {
            let c = outline_color.unwrap_or([0, 0, 0, 255]);
            p.stroke_color(path.clone(), c, &pen((outline * 2) as f64, LineCap::Round, LineJoin::Round));
        }
        p.fill_color(path, color);
    }

    // ------------------------------------------------------------------ layer types

    fn draw_text_layer(&self, p: &mut Painter, layer: &Value, r: R) {
        let font = self.font(layer, "size", None);
        self.text(p, &s(layer, "text"), &font, r, col(layer, "color"), &s(layer, "align"), layer["outline"].as_i64().unwrap_or(0), Some(col(layer, "outline_color")), 0.5);
    }

    fn value_color(layer: &Value, number: Option<f64>) -> [u8; 4] {
        if let Some(n) = number {
            let crit = layer.get("critical").and_then(Value::as_f64).unwrap_or(0.0);
            if crit != 0.0 && n >= crit {
                return col(layer, "critical_color");
            }
            let warn = layer.get("warn").and_then(Value::as_f64).unwrap_or(0.0);
            if warn != 0.0 && n >= warn {
                return col(layer, "warn_color");
            }
        }
        col(layer, "color")
    }

    fn draw_sensor(&self, p: &mut Painter, layer: &Value, mut r: R, resolved: &dyn SensorSource) {
        let sensor = resolved.resolve(&s(layer, "binding"));
        let (text, number) = format_value(layer, &sensor, "binding");
        let label = sensor_label(layer, &sensor, "binding", "label");
        if b(layer, "show_label") {
            let lh = f(layer, "label_size") * 1.35;
            let font = self.font(layer, "label_size", Some(true));
            self.text(p, &upper(&label), &font, R::new(r.x, r.y, r.w, lh), col(layer, "label_color"), &s(layer, "align"), 0, None, 0.5);
            r = R::new(r.x, r.y + lh, r.w, r.h - lh);
        }
        let font = self.font(layer, "size", None);
        self.text(p, &text, &font, r, Self::value_color(layer, number), &s(layer, "align"), layer["outline"].as_i64().unwrap_or(0), Some(col(layer, "outline_color")), 0.5);
    }

    fn draw_duo(&self, p: &mut Painter, layer: &Value, r: R, resolved: &dyn SensorSource) {
        let half = r.w / 2.0;
        for (i, (bkey, lkey)) in [("binding", "label"), ("binding2", "label2")].into_iter().enumerate() {
            let bx = R::new(r.x + i as f64 * half + 12.0, r.y, half - 24.0, r.h);
            let sensor = resolved.resolve(&s(layer, bkey));
            let (text, _number) = format_value(layer, &sensor, bkey);
            let lh = f(layer, "label_size") * 1.35;
            let lfont = self.font(layer, "label_size", Some(true));
            self.text(p, &upper(&sensor_label(layer, &sensor, bkey, lkey)), &lfont, R::new(bx.x, bx.y, bx.w, lh), col(layer, "label_color"), "center", 0, None, 0.5);
            let vfont = self.font(layer, "size", None);
            self.text(p, &text, &vfont, R::new(bx.x, bx.y + lh, bx.w, bx.h - lh), col(layer, "color"), "center", layer["outline"].as_i64().unwrap_or(0), Some(col(layer, "outline_color")), 0.5);
        }
        p.stroke_color(line_path(r.cx(), r.y + 8.0, r.cx(), r.bottom() - 8.0), col(layer, "divider_color"), &pen(2.0, LineCap::Square, LineJoin::Bevel));
    }

    fn fraction(layer: &Value, number: Option<f64>) -> f64 {
        let Some(n) = number else { return 0.0 };
        let (lo, hi) = (f(layer, "min"), f(layer, "max"));
        let span = hi - lo;
        if span != 0.0 { ((n - lo) / span).clamp(0.0, 1.0) } else { 0.0 }
    }

    fn draw_ring(&self, p: &mut Painter, layer: &Value, r: R, resolved: &dyn SensorSource) {
        let sensor = resolved.resolve(&s(layer, "binding"));
        let (text, number) = format_value(layer, &sensor, "binding");
        let side = r.w.min(r.h);
        let t = f(layer, "thickness");
        let bx = R::new(r.cx() - side / 2.0 + t / 2.0, r.cy() - side / 2.0 + t / 2.0, side - t, side - t);
        let start = 90.0 - f(layer, "start");
        let sweep = f(layer, "sweep");
        // drawArc takes 1/16 degree integers (Python int() truncates)
        let a16 = (start * 16.0).trunc() / 16.0;
        p.stroke_color(arc_path(bx, a16, (-sweep * 16.0).trunc() / 16.0), col(layer, "track"), &pen(t, LineCap::Round, LineJoin::Bevel));
        let frac = Self::fraction(layer, number);
        if frac > 0.0 {
            let span = (sweep.abs() / 360.0).clamp(0.01, 0.999);
            let stops = [(0.0, col(layer, "color2")), (1.0 - span, col(layer, "color2")), (1.0, col(layer, "color"))];
            p.stroke_conical(arc_path(bx, a16, (-sweep * frac * 16.0).trunc() / 16.0), &pen(t, LineCap::Round, LineJoin::Bevel), (bx.cx(), bx.cy()), start, &stops);
        }
        let inner = bx.adjusted(t, t, -t, -t);
        let show_label = b(layer, "show_label");
        if b(layer, "show_value") {
            let vh = inner.h * if show_label { 0.62 } else { 1.0 };
            let font = self.font(layer, "size", None);
            let ry = inner.y + (inner.h - vh) / 2.0 - if show_label { inner.h * 0.08 } else { 0.0 };
            self.text(p, &text, &font, R::new(inner.x, ry, inner.w, vh), col(layer, "text_color"), "center", 0, None, 0.5);
        }
        if show_label {
            let mut small = layer.clone();
            small["size"] = Value::from(8i64.max((f(layer, "size") * 0.42) as i64));
            let font = self.font(&small, "size", Some(true));
            self.text(p, &upper(&sensor_label(layer, &sensor, "binding", "label")), &font, R::new(inner.x, inner.cy() + inner.h * 0.18, inner.w, inner.h * 0.25), col(layer, "text_color"), "center", 0, None, 0.5);
        }
    }

    fn draw_gauge(&self, p: &mut Painter, layer: &Value, r: R, resolved: &dyn SensorSource) {
        let sensor = resolved.resolve(&s(layer, "binding"));
        let (text, number) = format_value(layer, &sensor, "binding");
        let frac = Self::fraction(layer, number);
        let side = r.w.min(r.h);
        let (cx, cy) = (r.cx(), r.cy());
        let radius = side / 2.0 - 2.0;
        p.fill_color(ellipse_path(R::new(cx - radius, cy - radius, 2.0 * radius, 2.0 * radius)), col(layer, "face"));
        let (start, sweep) = (f(layer, "start"), f(layer, "sweep"));
        let point = |angle_from_top: f64, dist: f64| {
            let a = (angle_from_top - 90.0).to_radians();
            (cx + a.cos() * dist, cy + a.sin() * dist)
        };
        let band = (side * 0.045).max(3.0);
        let arc_r = radius - band - side * 0.03;
        let bx = R::new(cx - arc_r, cy - arc_r, 2.0 * arc_r, 2.0 * arc_r);
        let span = (sweep.abs() / 360.0).clamp(0.01, 0.999);
        let stops = [(0.0, col(layer, "color2")), (1.0 - span, col(layer, "color2")), (1.0, col(layer, "color"))];
        p.stroke_conical(
            arc_path(bx, ((90.0 - start) * 16.0).trunc() / 16.0, (-sweep * 16.0).trunc() / 16.0),
            &pen(band, LineCap::Butt, LineJoin::Bevel),
            (cx, cy),
            90.0 - start,
            &stops,
        );
        let n = layer["ticks"].as_i64().unwrap_or(10).max(1);
        let tick = col(layer, "tick_color");
        for i in 0..(n * 2 + 1) {
            let angle = start + sweep * i as f64 / (n * 2) as f64;
            let major = i % 2 == 0;
            let stroke = if major { pen((side * 0.012).max(1.0), LineCap::Round, LineJoin::Bevel) } else { pen((side * 0.006).max(1.0), LineCap::Square, LineJoin::Bevel) };
            let inner = arc_r - band / 2.0 - if major { side * 0.09 } else { side * 0.05 };
            let (x0, y0) = point(angle, arc_r - band / 2.0 - side * 0.01);
            let (x1, y1) = point(angle, inner);
            p.stroke_color(line_path(x0, y0, x1, y1), tick, &stroke);
        }
        let angle = start + sweep * frac;
        let tip = point(angle, arc_r - band);
        let tail = point(angle + 180.0, side * 0.08);
        let left = point(angle - 90.0, side * 0.03);
        let right = point(angle + 90.0, side * 0.03);
        let mut pb = PathBuilder::new();
        pb.move_to(tip.0 as f32, tip.1 as f32);
        pb.line_to(left.0 as f32, left.1 as f32);
        pb.line_to(tail.0 as f32, tail.1 as f32);
        pb.line_to(right.0 as f32, right.1 as f32);
        pb.close();
        p.fill_color(pb.finish(), col(layer, "needle"));
        let hub = side * 0.045;
        p.fill_color(ellipse_path(R::new(cx - hub, cy - hub, 2.0 * hub, 2.0 * hub)), tick);
        let pin = side * 0.022;
        p.fill_color(ellipse_path(R::new(cx - pin, cy - pin, 2.0 * pin, 2.0 * pin)), col(layer, "needle"));
        if b(layer, "show_value") {
            let font = self.font(layer, "size", None);
            self.text(p, &text, &font, R::new(cx - radius * 0.7, cy + radius * 0.22, radius * 1.4, radius * 0.38), col(layer, "text_color"), "center", 0, None, 0.5);
        }
        if b(layer, "show_label") {
            let mut small = layer.clone();
            small["size"] = Value::from(8i64.max((f(layer, "size") * 0.5) as i64));
            let font = self.font(&small, "size", Some(true));
            self.text(p, &upper(&sensor_label(layer, &sensor, "binding", "label")), &font, R::new(cx - radius * 0.7, cy + radius * 0.58, radius * 1.4, radius * 0.22), col(layer, "text_color"), "center", 0, None, 0.5);
        }
    }

    fn draw_bar(&self, p: &mut Painter, layer: &Value, r: R, resolved: &dyn SensorSource) {
        let (_text, number) = format_value(layer, &resolved.resolve(&s(layer, "binding")), "binding");
        let frac = Self::fraction(layer, number);
        let radius = f(layer, "radius").min(r.h / 2.0).min(r.w / 2.0);
        p.fill_color(rounded_rect_path(r, radius, radius), col(layer, "track"));
        let vertical = b(layer, "vertical");
        let (fill, g0, g1) = if vertical {
            (R::new(r.x, r.bottom() - r.h * frac, r.w, r.h * frac), (0.0, r.bottom()), (0.0, r.y))
        } else {
            (R::new(r.x, r.y, r.w * frac, r.h), (r.x, 0.0), (r.right(), 0.0))
        };
        if frac > 0.0 {
            if let Some(shader) = LinearGradient::new(
                Point::from_xy(g0.0 as f32, g0.1 as f32),
                Point::from_xy(g1.0 as f32, g1.1 as f32),
                vec![GradientStop::new(0.0, qt::sk_color(col(layer, "color"))), GradientStop::new(1.0, qt::sk_color(col(layer, "color2")))],
                SpreadMode::Pad,
                Transform::identity(),
            ) {
                let paint = Paint { shader, anti_alias: true, ..Default::default() };
                p.fill(rounded_rect_path(fill, radius, radius), &paint);
            } else {
                p.fill_color(rounded_rect_path(fill, radius, radius), col(layer, "color"));
            }
        }
        let n = layer["segments"].as_i64().unwrap_or(0);
        if n > 1 {
            let stroke = pen(2.0, LineCap::Square, LineJoin::Bevel);
            for i in 1..n {
                let path = if vertical {
                    let yy = r.y + r.h * i as f64 / n as f64;
                    line_path(r.x, yy, r.right(), yy)
                } else {
                    let xx = r.x + r.w * i as f64 / n as f64;
                    line_path(xx, r.y, xx, r.bottom())
                };
                p.stroke_color(path, [0, 0, 0, 160], &stroke);
            }
        }
    }

    fn draw_graph(&self, p: &mut Painter, layer: &Value, r: R, history: &History) {
        let samples: Vec<(f64, f64)> = history
            .get(&s(layer, "binding"))
            .map(|v| {
                v.iter()
                    .enumerate()
                    .map(|(i, smp)| match smp {
                        HistorySample::Timed(t, v) => (*t, *v),
                        HistorySample::Value(v) => (i as f64, *v),
                    })
                    .collect()
            })
            .unwrap_or_default();
        if b(layer, "grid") {
            let stroke = pen(1.0, LineCap::Square, LineJoin::Bevel);
            for i in 1..4 {
                let yy = r.y + r.h * i as f64 / 4.0;
                p.stroke_color(line_path(r.x, yy, r.right(), yy), [255, 255, 255, 30], &stroke);
            }
        }
        if samples.len() < 2 {
            return;
        }
        let seconds = f(layer, "seconds");
        let end = samples[samples.len() - 1].0;
        let start = end - seconds;
        let (mut lo, mut hi) = if b(layer, "auto_scale") {
            let vals = samples.iter().map(|x| x.1);
            (vals.clone().fold(f64::INFINITY, f64::min), vals.fold(f64::NEG_INFINITY, f64::max))
        } else {
            (f(layer, "min"), f(layer, "max"))
        };
        if hi - lo < 1e-9 {
            hi = lo + 1.0;
        }
        if lo.is_nan() {
            lo = 0.0;
        }
        let pts: Vec<(f64, f64)> = samples
            .iter()
            .filter(|(ts, _)| *ts >= start)
            .map(|(ts, v)| (r.x + r.w * ((ts - start) / seconds).max(0.0), r.bottom() - r.h * ((v - lo) / (hi - lo)).clamp(0.0, 1.0)))
            .collect();
        if pts.len() < 2 {
            return;
        }
        let mut pb = PathBuilder::new();
        pb.move_to(pts[0].0 as f32, pts[0].1 as f32);
        for pt in &pts[1..] {
            pb.line_to(pt.0 as f32, pt.1 as f32);
        }
        let line = pb.finish();
        if b(layer, "fill") {
            let mut ab = PathBuilder::new();
            ab.move_to(pts[0].0 as f32, pts[0].1 as f32);
            for pt in &pts[1..] {
                ab.line_to(pt.0 as f32, pt.1 as f32);
            }
            ab.line_to(pts[pts.len() - 1].0 as f32, r.bottom() as f32);
            ab.line_to(pts[0].0 as f32, r.bottom() as f32);
            ab.close();
            let c = col(layer, "fill_color");
            if let Some(shader) = LinearGradient::new(
                Point::from_xy(0.0, r.y as f32),
                Point::from_xy(0.0, r.bottom() as f32),
                vec![GradientStop::new(0.0, qt::sk_color(c)), GradientStop::new(1.0, qt::sk_color([c[0], c[1], c[2], 0]))],
                SpreadMode::Pad,
                Transform::identity(),
            ) {
                let paint = Paint { shader, anti_alias: true, ..Default::default() };
                p.fill(ab.finish(), &paint);
            }
        }
        p.stroke_color(line, col(layer, "color"), &pen(f(layer, "line_width"), LineCap::Round, LineJoin::Round));
    }

    fn draw_image(&mut self, p: &mut Painter, layer: &Value, r: R, asset_root: Option<&FsPath>) {
        let Some(mut src) = self.asset(asset_root, &s(layer, "asset"), false) else {
            let mut stroke = pen(2.0, LineCap::Square, LineJoin::Bevel);
            stroke.dash = StrokeDash::new(vec![8.0, 4.0], 0.0);
            let rr = r.adjusted(1.0, 1.0, -1.0, -1.0);
            p.stroke_color(Rect::from_xywh(rr.x as f32, rr.y as f32, rr.w as f32, rr.h as f32).map(PathBuilder::from_rect), [255, 255, 255, 90], &stroke);
            return;
        };
        let px = layer["pixelate"].as_i64().unwrap_or(0);
        if px != 0 {
            src = pixelate(&src, px);
        }
        let clip = match s(layer, "mask").as_str() {
            "circle" => {
                let side = r.w.min(r.h);
                ellipse_path(R::new(r.cx() - side / 2.0, r.cy() - side / 2.0, side, side))
            }
            "rounded" => rounded_rect_path(r, f(layer, "radius"), f(layer, "radius")),
            _ => Rect::from_xywh(r.x as f32, r.y as f32, r.w as f32, r.h as f32).map(PathBuilder::from_rect),
        };
        let Some(clip) = clip else { return };
        let mut mask = Mask::new(p.pm.width(), p.pm.height()).unwrap();
        mask.fill_path(&clip, FillRule::Winding, true, p.ts);
        let target = fit_rect(src.width(), src.height(), r, &s(layer, "fit"));
        let ts = p.ts;
        draw_into(p.pm, ts, &src, target, Some(&mask));
    }

    fn draw_shape(&self, p: &mut Painter, layer: &Value, r: R) {
        let sw = f(layer, "stroke_width");
        let fill = col(layer, "fill");
        match s(layer, "shape").as_str() {
            "ellipse" => {
                p.fill_color(ellipse_path(r), fill);
                if sw != 0.0 {
                    p.stroke_color(ellipse_path(r), col(layer, "stroke"), &pen(sw, LineCap::Square, LineJoin::Bevel));
                }
            }
            "line" => {
                let w = if sw != 0.0 { sw } else { 4.0 }.max(1.0);
                p.stroke_color(line_path(r.x, r.y, r.right(), r.bottom()), fill, &pen(w, LineCap::Round, LineJoin::Bevel));
            }
            _ => {
                let rad = f(layer, "radius");
                p.fill_color(rounded_rect_path(r, rad, rad), fill);
                if sw != 0.0 {
                    p.stroke_color(rounded_rect_path(r, rad, rad), col(layer, "stroke"), &pen(sw, LineCap::Square, LineJoin::Bevel));
                }
            }
        }
    }
}

#[allow(dead_code)]
fn unused(_: Shader) {}
