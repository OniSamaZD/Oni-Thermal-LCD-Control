//! Original demo artwork for Studio 2 (port of `studio2/demo.py`): a procedurally drawn anime-style girl
//! ("Oni-chan", ONI's own mascot design: silver-blue hair, small horns, cyber headphones, hoodie) over a
//! night-sky backdrop, plus a ready demo theme. Everything is drawn here with tiny-skia; no external art is used.

use serde_json::{Map, Value, json};
use tiny_skia::{Color, FillRule, GradientStop, LineCap, LinearGradient, Paint, Path, PathBuilder, Pixmap, Point, RadialGradient, Rect, Shader, SpreadMode, Stroke, Transform};

use super::{canvas, new_document, new_layer};

/// Asset member the demo document's background points at.
pub const DEMO_ASSET: &str = "assets/oni-chan-night.png";

#[derive(Clone, Copy)]
struct Rgba(u8, u8, u8, u8);

fn c(hex: &str, a: u8) -> Rgba {
    let v = u32::from_str_radix(hex.trim_start_matches('#'), 16).unwrap_or(0);
    Rgba((v >> 16) as u8, (v >> 8) as u8, v as u8, a)
}

impl Rgba {
    fn color(self) -> Color { Color::from_rgba8(self.0, self.1, self.2, self.3) }
    /// QColor::lighter(f): brighter by `f` percent (HSV value), saturation eased when value saturates.
    fn lighter(self, f: u32) -> Rgba {
        let k = f as f32 / 100.0;
        let ch = |x: u8| (x as f32 * k).round().min(255.0) as u8;
        let (r, g, b) = (ch(self.0), ch(self.1), ch(self.2));
        let mx = r.max(g).max(b) as f32;
        let over = (self.0.max(self.1).max(self.2) as f32 * k - 255.0).max(0.0);
        let lift = |x: u8| if mx > 0.0 { (x as f32 + over * (1.0 - x as f32 / 255.0)).min(255.0) as u8 } else { x };
        Rgba(lift(r), lift(g), lift(b), self.3)
    }
}

/// Small deterministic generator (the art is seeded like demo.py's `random.Random(n)`).
struct Rng(u64);

impl Rng {
    fn new(seed: u64) -> Self { Rng(seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) ^ 0x2545_F491_4F6C_DD1D) }
    fn next(&mut self) -> f64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 >> 11) as f64 / (1u64 << 53) as f64
    }
    fn uniform(&mut self, a: f64, b: f64) -> f64 { a + (b - a) * self.next() }
    fn int(&mut self, a: i64, b: i64) -> i64 { a + (self.next() * (b - a + 1) as f64) as i64 }
    fn choice<T: Copy>(&mut self, v: &[T]) -> T { v[((self.next() * v.len() as f64) as usize).min(v.len() - 1)] }
}

fn solid(col: Rgba) -> Paint<'static> {
    let mut p = Paint::default();
    p.set_color(col.color());
    p.anti_alias = true;
    p
}

fn shader(s: Option<Shader<'static>>, fallback: Rgba) -> Paint<'static> {
    let mut p = solid(fallback);
    if let Some(s) = s { p.shader = s; }
    p
}

fn linear(x0: f32, y0: f32, x1: f32, y1: f32, stops: &[(f32, Rgba)]) -> Paint<'static> {
    let st = stops.iter().map(|(o, c)| GradientStop::new(*o, c.color())).collect();
    shader(LinearGradient::new(Point::from_xy(x0, y0), Point::from_xy(x1, y1), st, SpreadMode::Pad, Transform::identity()), stops[0].1)
}

fn fill(pm: &mut Pixmap, path: Option<Path>, paint: &Paint) {
    if let Some(path) = path { pm.fill_path(&path, paint, FillRule::Winding, Transform::identity(), None); }
}

fn stroke(pm: &mut Pixmap, path: Option<Path>, col: Rgba, width: f32) {
    if let Some(path) = path {
        let st = Stroke { width, line_cap: LineCap::Round, ..Stroke::default() };
        pm.stroke_path(&path, &solid(col), &st, Transform::identity(), None);
    }
}

fn rect(x: f32, y: f32, w: f32, h: f32) -> Option<Path> { Rect::from_xywh(x, y, w.max(0.01), h.max(0.01)).map(PathBuilder::from_rect) }
fn oval(x: f32, y: f32, w: f32, h: f32) -> Option<Path> { Rect::from_xywh(x, y, w.max(0.01), h.max(0.01)).and_then(PathBuilder::from_oval) }
fn circle(cx: f32, cy: f32, r: f32) -> Option<Path> { PathBuilder::from_circle(cx, cy, r.max(0.01)) }

fn rounded(x: f32, y: f32, w: f32, h: f32, r: f32) -> Option<Path> {
    let r = r.min(w / 2.0).min(h / 2.0);
    let k = 0.552_284_8 * r;
    let mut b = PathBuilder::new();
    b.move_to(x + r, y);
    b.line_to(x + w - r, y);
    b.cubic_to(x + w - r + k, y, x + w, y + r - k, x + w, y + r);
    b.line_to(x + w, y + h - r);
    b.cubic_to(x + w, y + h - r + k, x + w - r + k, y + h, x + w - r, y + h);
    b.line_to(x + r, y + h);
    b.cubic_to(x + r - k, y + h, x, y + h - r + k, x, y + h - r);
    b.line_to(x, y + r);
    b.cubic_to(x, y + r - k, x + r - k, y, x + r, y);
    b.close();
    b.finish()
}

/// QPainter::drawArc(rect, start, span): degrees counter-clockwise from 3 o'clock.
fn arc(x: f32, y: f32, w: f32, h: f32, start: f32, span: f32) -> Option<Path> {
    let (cx, cy, rx, ry) = (x + w / 2.0, y + h / 2.0, w / 2.0, h / 2.0);
    let mut b = PathBuilder::new();
    let steps = 48;
    for i in 0..=steps {
        let a = (start + span * i as f32 / steps as f32).to_radians();
        let (px, py) = (cx + rx * a.cos(), cy - ry * a.sin());
        if i == 0 { b.move_to(px, py) } else { b.line_to(px, py) }
    }
    b.finish()
}

fn line(x0: f32, y0: f32, x1: f32, y1: f32) -> Option<Path> {
    let mut b = PathBuilder::new();
    b.move_to(x0, y0);
    b.line_to(x1, y1);
    b.finish()
}

fn draw_backdrop(pm: &mut Pixmap, w: f32, h: f32) {
    fill(pm, rect(0.0, 0.0, w, h), &linear(0.0, 0.0, w, h, &[(0.0, c("#0a0b24", 255)), (0.55, c("#1d1046", 255)), (1.0, c("#3a1250", 255))]));
    let mut rnd = Rng::new(7);
    for _ in 0..((w * h / 2600.0) as i64) {
        let (x, y) = (rnd.uniform(0.0, w as f64) as f32, rnd.uniform(0.0, h as f64 * 0.8) as f32);
        let r = rnd.choice(&[0.8f32, 1.0, 1.3, 1.8]);
        let a = rnd.int(60, 210) as u8;
        fill(pm, circle(x, y, r), &solid(c("#ffffff", a)));
    }
    let (mx, my, mr) = (w * 0.62, h * 0.30, h * 0.28);
    let stops = vec![GradientStop::new(0.0, c("#ffe9f6", 230).color()), GradientStop::new(0.55, c("#f6b6ff", 70).color()), GradientStop::new(1.0, c("#f6b6ff", 0).color())];
    let moon = shader(RadialGradient::new(Point::from_xy(mx, my), 0.0, Point::from_xy(mx, my), mr, stops, SpreadMode::Pad, Transform::identity()), c("#f6b6ff", 70));
    fill(pm, circle(mx, my, mr), &moon);
    // city skyline
    let mut rnd = Rng::new(3);
    let mut x = 0.0f64;
    while x < w as f64 {
        let bw = rnd.uniform(w as f64 * 0.02, w as f64 * 0.05);
        let bh = rnd.uniform(h as f64 * 0.18, h as f64 * 0.45);
        fill(pm, rect(x as f32, (h as f64 - bh) as f32, (bw + 1.0) as f32, bh as f32), &solid(c("#0b0a1e", 235)));
        let mut wy = (h as f64 - bh + 8.0) as i64;
        while wy < h as i64 - 6 {
            let mut wx = (x + 5.0) as i64;
            while wx < (x + bw - 5.0) as i64 {
                if rnd.next() < 0.28 {
                    let col = rnd.choice(&["#ffd36e", "#7cf3ff", "#ff7ad9"]);
                    fill(pm, rect(wx as f32, wy as f32, 4.0, 6.0), &solid(c(col, 190)));
                }
                wx += 11;
            }
            wy += 14;
        }
        x += bw;
    }
    let y0 = (h * 0.55).floor();
    fill(pm, rect(0.0, y0, w, h - y0), &linear(0.0, h, 0.0, h * 0.55, &[(0.0, c("#ff3fb4", 90)), (1.0, c("#ff3fb4", 0))]));
}

/// Bust portrait; `cx` = horizontal centre, `base` = bottom edge, `s` = head height scale (px).
fn draw_girl(pm: &mut Pixmap, cx: f32, base: f32, s: f32) {
    let hair = c("#c9d8ff", 255);
    let hair_dark = c("#7f93d6", 255);
    let skin = c("#ffe1d2", 255);
    let skin_shade = c("#f4bfae", 255);
    let hood = c("#2a2f55", 255);
    let accent = c("#ff5fc0", 255);
    let cyan = c("#5ff2ff", 255);
    let head_cy = base - s * 1.55;
    // back hair
    let mut b = PathBuilder::new();
    b.move_to(cx - s * 0.62, head_cy - s * 0.1);
    b.cubic_to(cx - s * 0.85, head_cy + s * 0.6, cx - s * 0.75, base - s * 0.35, cx - s * 0.45, base - s * 0.2);
    b.line_to(cx + s * 0.45, base - s * 0.2);
    b.cubic_to(cx + s * 0.75, base - s * 0.35, cx + s * 0.85, head_cy + s * 0.6, cx + s * 0.62, head_cy - s * 0.1);
    b.close();
    fill(pm, b.finish(), &linear(0.0, head_cy - s, 0.0, base, &[(0.0, hair), (1.0, hair_dark)]));
    // hoodie / shoulders
    let mut b = PathBuilder::new();
    b.move_to(cx - s * 1.25, base);
    b.cubic_to(cx - s * 1.15, base - s * 0.55, cx - s * 0.55, base - s * 0.72, cx - s * 0.22, base - s * 0.74);
    b.line_to(cx + s * 0.22, base - s * 0.74);
    b.cubic_to(cx + s * 0.55, base - s * 0.72, cx + s * 1.15, base - s * 0.55, cx + s * 1.25, base);
    b.close();
    fill(pm, b.finish(), &linear(0.0, base - s * 0.8, 0.0, base, &[(0.0, hood.lighter(130)), (1.0, hood)]));
    stroke(pm, line(cx - s * 0.16, base - s * 0.62, cx - s * 0.2, base - s * 0.3), accent, s * 0.035);
    stroke(pm, line(cx + s * 0.16, base - s * 0.62, cx + s * 0.2, base - s * 0.3), accent, s * 0.035);
    // neck
    fill(pm, rounded(cx - s * 0.13, head_cy + s * 0.32, s * 0.26, s * 0.42, s * 0.08), &solid(skin_shade));
    // face
    let mut b = PathBuilder::new();
    b.move_to(cx - s * 0.48, head_cy - s * 0.2);
    b.cubic_to(cx - s * 0.5, head_cy + s * 0.25, cx - s * 0.22, head_cy + s * 0.5, cx, head_cy + s * 0.56);
    b.cubic_to(cx + s * 0.22, head_cy + s * 0.5, cx + s * 0.5, head_cy + s * 0.25, cx + s * 0.48, head_cy - s * 0.2);
    b.cubic_to(cx + s * 0.45, head_cy - s * 0.65, cx - s * 0.45, head_cy - s * 0.65, cx - s * 0.48, head_cy - s * 0.2);
    b.close();
    fill(pm, b.finish(), &solid(skin));
    // eyes
    for side in [-1.0f32, 1.0] {
        let (ex, ey) = (cx + side * s * 0.21, head_cy + s * 0.04);
        fill(pm, oval(ex - s * 0.11, ey - s * 0.12, s * 0.22, s * 0.25), &solid(c("#ffffff", 255)));
        fill(pm, oval(ex - s * 0.08, ey - s * 0.1, s * 0.16, s * 0.22), &linear(0.0, ey - s * 0.12, 0.0, ey + s * 0.13, &[(0.0, c("#3b2a8f", 255)), (1.0, cyan)]));
        fill(pm, oval(ex - s * 0.04, ey - s * 0.04, s * 0.08, s * 0.11), &solid(c("#140c30", 255)));
        fill(pm, oval(ex - s * 0.055 * side - s * 0.025, ey - s * 0.075, s * 0.05, s * 0.05), &solid(c("#ffffff", 255)));
        let mut b = PathBuilder::new();
        b.move_to(ex - s * 0.12, ey - s * 0.08);
        b.quad_to(ex, ey - s * 0.18, ex + s * 0.12, ey - s * 0.09);
        stroke(pm, b.finish(), c("#2a1d4a", 255), s * 0.03);
        let mut b = PathBuilder::new();
        b.move_to(ex - s * 0.1, ey - s * 0.22);
        b.quad_to(ex, ey - s * 0.27, ex + s * 0.1, ey - s * 0.23);
        stroke(pm, b.finish(), hair_dark, s * 0.022);
        fill(pm, oval(ex - s * 0.09, ey + s * 0.17, s * 0.18, s * 0.07), &solid(c("#ff8fb0", 90)));
    }
    // mouth (small smile)
    let mut b = PathBuilder::new();
    b.move_to(cx - s * 0.06, head_cy + s * 0.36);
    b.quad_to(cx, head_cy + s * 0.41, cx + s * 0.06, head_cy + s * 0.36);
    stroke(pm, b.finish(), c("#c0576b", 255), s * 0.022);
    // fringe
    let mut b = PathBuilder::new();
    b.move_to(cx - s * 0.55, head_cy - s * 0.05);
    let tips: [(f32, f32); 9] = [(-0.42, 0.02), (-0.3, -0.12), (-0.2, 0.06), (-0.06, -0.1), (0.06, 0.08), (0.2, -0.08), (0.32, 0.04), (0.45, -0.1), (0.55, 0.0)];
    b.cubic_to(cx - s * 0.6, head_cy - s * 0.7, cx + s * 0.6, head_cy - s * 0.7, cx + s * 0.58, head_cy - s * 0.05);
    for (tx, ty) in tips.iter().rev() {
        // Python: `1 if (tx * 10) % 2 else 0.4` (float modulo takes the divisor's sign)
        let k = if ((*tx as f64) * 10.0).rem_euclid(2.0) != 0.0 { 1.0 } else { 0.4 };
        b.line_to(cx + tx * s, head_cy + ty * s - s * 0.12 * k);
    }
    b.close();
    let fringe_paint = linear(0.0, head_cy - s * 0.7, 0.0, head_cy + s * 0.1, &[(0.0, hair.lighter(108)), (1.0, hair_dark)]);
    fill(pm, b.finish(), &fringe_paint);
    stroke(pm, arc(cx - s * 0.35, head_cy - s * 0.58, s * 0.7, s * 0.3, 30.0, 120.0), c("#ffffff", 140), s * 0.02);
    // side locks
    for side in [-1.0f32, 1.0] {
        let mut b = PathBuilder::new();
        b.move_to(cx + side * s * 0.46, head_cy - s * 0.2);
        b.cubic_to(cx + side * s * 0.6, head_cy + s * 0.4, cx + side * s * 0.52, head_cy + s * 0.8, cx + side * s * 0.4, head_cy + s * 0.95);
        b.line_to(cx + side * s * 0.36, head_cy + s * 0.4);
        b.close();
        fill(pm, b.finish(), &fringe_paint);
    }
    // small horns (ONI)
    for side in [-1.0f32, 1.0] {
        let (bx, by) = (cx + side * s * 0.28, head_cy - s * 0.52);
        let mut b = PathBuilder::new();
        b.move_to(bx - s * 0.06, by);
        b.quad_to(bx + side * s * 0.02, by - s * 0.3, bx + side * s * 0.12, by - s * 0.34);
        b.quad_to(bx + side * s * 0.06, by - s * 0.12, bx + s * 0.07, by);
        b.close();
        fill(pm, b.finish(), &linear(0.0, by - s * 0.34, 0.0, by, &[(0.0, accent.lighter(140)), (1.0, accent)]));
    }
    // headphones
    stroke(pm, arc(cx - s * 0.62, head_cy - s * 0.72, s * 1.24, s * 1.1, 15.0, 150.0), c("#1b1f3a", 255), s * 0.07);
    for side in [-1.0f32, 1.0] {
        let (x, y, w, h) = (cx + side * s * 0.58 - s * 0.13, head_cy - s * 0.12, s * 0.26, s * 0.36);
        fill(pm, rounded(x, y, w, h, s * 0.09), &solid(c("#1b1f3a", 255)));
        fill(pm, rounded(x + s * 0.06, y + s * 0.08, w - s * 0.12, h - s * 0.16, s * 0.04), &solid(cyan));
    }
}

/// The demo artwork at the display's canvas size.
pub fn demo_art(display: &str) -> Pixmap {
    let (w, h) = canvas(display).unwrap_or((1920, 462));
    let mut pm = Pixmap::new(w, h).expect("canvas size");
    pm.fill(Color::BLACK);
    let (wf, hf) = (w as f32, h as f32);
    draw_backdrop(&mut pm, wf, hf);
    let s = hf * 0.40;
    draw_girl(&mut pm, wf - s * 1.45, hf + s * 0.05, s);
    pm
}

/// PNG bytes of [`demo_art`].
pub fn demo_art_png(display: &str) -> Vec<u8> { demo_art(display).encode_png().unwrap_or_default() }

fn layer(kind: &str, canvas: (u32, u32), fields: Value) -> Value {
    let overrides: Map<String, Value> = fields.as_object().cloned().unwrap_or_default();
    new_layer(kind, canvas, &overrides).unwrap_or(Value::Null)
}

/// The demo theme: original art as background image, live sensors on the left.
pub fn demo_document(display: &str) -> Value {
    let (w, h) = canvas(display).unwrap_or((1920, 462));
    let cv = (w, h);
    let (wi, hi) = (w as i64, h as i64);
    let mut doc = new_document(display, "Oni-chan Night City (demo)");
    if let Some(bg) = doc["background"].as_object_mut() {
        bg.insert("kind".into(), json!("image"));
        bg.insert("asset".into(), json!(DEMO_ASSET));
        bg.insert("fit".into(), json!("fill"));
    }
    let pad = 36i64;
    let panel_w = (wi as f64 * if wi > 1500 { 0.56 } else { 0.52 }) as i64;
    let mut l = vec![
        layer("shape", cv, json!({"x": pad - 14, "y": pad - 14, "w": panel_w, "h": hi - 2 * (pad - 14), "fill": "#0a0b24a6", "stroke": "#5ff2ff55", "stroke_width": 2, "radius": 26, "name": "Panel"})),
        layer("time", cv, json!({"x": pad, "y": pad - 6, "w": 300, "h": 86, "size": 72, "color": "#ffffff", "glow": true, "glow_color": "#5ff2ffaa", "name": "Clock"})),
        layer("date", cv, json!({"x": pad + 4, "y": pad + 80, "w": 330, "h": 40, "size": 24, "format": "ddd dd MMM", "color": "#c9d8ff", "name": "Date"})),
        layer("ring", cv, json!({"binding": "cpu.usage", "x": pad + 360, "y": pad, "w": 170, "h": 170, "size": 34, "thickness": 14, "color": "#5ff2ff", "color2": "#ff5fc0", "name": "CPU ring"})),
        layer("gauge", cv, json!({"binding": "gpu.usage", "x": pad + 560, "y": pad - 6, "w": 182, "h": 182, "size": 26, "color": "#5ff2ff", "color2": "#ff5fc0", "needle": "#ffd36e", "name": "GPU gauge"})),
        layer("duo", cv, json!({"binding": "cpu.temperature", "binding2": "gpu.temperature", "label": "CPU °C", "label2": "GPU °C", "x": pad, "y": hi - pad - 120, "w": 330, "h": 112, "size": 40, "name": "Temps", "shadow": true})),
    ];
    if wi > 1500 {
        l.push(layer("graph", cv, json!({"binding": "cpu.usage", "x": pad + 360, "y": hi - pad - 126, "w": 370, "h": 118, "color": "#5ff2ff", "fill_color": "#5ff2ff40", "grid": true, "name": "CPU history"})));
        l.push(layer("sensor", cv, json!({"binding": "memory.usage", "label": "RAM", "x": pad + 760, "y": pad + 6, "w": 200, "h": 100, "size": 46, "color": "#ffd36e", "name": "RAM"})));
        l.push(layer("bar", cv, json!({"binding": "memory.usage", "x": pad + 760, "y": pad + 116, "w": 200, "h": 18, "color": "#ffd36e", "color2": "#ff5fc0", "name": "RAM bar"})));
        l.push(layer("text", cv, json!({"text": "ONI · STAY COOL", "x": pad + 760, "y": hi - pad - 70, "w": 260, "h": 50, "size": 26, "color": "#ff9be0", "animation": "fade", "name": "Tagline"})));
    } else {
        l.push(layer("bar", cv, json!({"binding": "memory.usage", "x": pad + 360, "y": hi - pad - 60, "w": 370, "h": 20, "color": "#ffd36e", "color2": "#ff5fc0", "name": "RAM bar"})));
        l.push(layer("text", cv, json!({"text": "ONI · STAY COOL", "x": pad + 360, "y": hi - pad - 120, "w": 370, "h": 46, "size": 26, "color": "#ff9be0", "animation": "fade", "name": "Tagline"})));
    }
    l.retain(|x| !x.is_null());
    doc["layers"] = Value::Array(l);
    doc
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn demo_document_is_valid_for_both_displays() {
        for (display, layers) in [("0416:5408", 10), ("0416:5302", 8)] {
            let doc = super::super::normalize_document(&demo_document(display)).expect("normalizes");
            assert_eq!(doc["layers"].as_array().unwrap().len(), layers);
            assert_eq!(doc["background"]["asset"], DEMO_ASSET);
            assert_eq!(doc["background"]["kind"], "image");
            let art = demo_art(display);
            assert_eq!((art.width(), art.height()), canvas(display).unwrap());
            // not a blank frame: the backdrop and portrait put many distinct colours in
            let distinct: std::collections::HashSet<[u8; 4]> = art.pixels().iter().step_by(97).map(|p| [p.red(), p.green(), p.blue(), p.alpha()]).collect();
            assert!(distinct.len() > 200, "{}", distinct.len());
            assert!(demo_art_png(display).starts_with(&[0x89, b'P', b'N', b'G']));
        }
    }
}
