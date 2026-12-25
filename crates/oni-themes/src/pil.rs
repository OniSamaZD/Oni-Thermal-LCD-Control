//! Pillow-compatible raster operations used by the sensor theme renderer.
//!
//! The Python renderer draws with Pillow: shapes are written straight into the layer (no source-over
//! blending: the ink replaces the pixel, anti-aliased edges interpolate all four channels), layers are
//! combined with `alpha_composite`, effects use Pillow's extended box blur. These functions reproduce
//! those semantics so renders match the Python app; shapes can optionally be anti-aliased.

use fast_image_resize::{FilterType, ResizeAlg, ResizeOptions, Resizer};
use image::{GrayImage, Luma, Rgba, RgbaImage};
use tiny_skia::{FillRule, LineCap, LineJoin, Mask, Path, PathBuilder, Stroke, Transform};

pub type Rgba8 = [u8; 4];

/// `_rgba("#RRGGBB[AA]" | "transparent")`.
pub fn parse_color(value: &str) -> Rgba8 {
    if value == "transparent" {
        return [0, 0, 0, 0];
    }
    let t = value.trim_start_matches('#');
    let hex = |i: usize| u8::from_str_radix(t.get(i..i + 2).unwrap_or("ff"), 16).unwrap_or(255);
    if t.len() >= 6 { [hex(0), hex(2), hex(4), if t.len() >= 8 { hex(6) } else { 255 }] } else { [0, 0, 0, 255] }
}

#[inline]
fn div255(v: u32) -> u32 { ((v >> 8) + v) >> 8 }

/// Pillow's `BLEND` macro: interpolate `a` towards `b` by `m` (0..=255).
#[inline]
fn blend(a: u8, b: u8, m: u8) -> u8 {
    // Pillow BLEND: DIV255(in1 * (255 - mask) + in2 * mask)
    let tmp = a as u32 * (255 - m as u32) + b as u32 * m as u32 + 128;
    (((tmp >> 8) + tmp) >> 8) as u8
}

/// `Image.alpha_composite` / `im.alpha_composite(src, (x, y))` (ImagingAlphaComposite, bit exact).
pub fn alpha_composite(dst: &mut RgbaImage, src: &RgbaImage, x: i64, y: i64) {
    const PRECISION: u32 = 7;
    let (dw, dh) = (dst.width() as i64, dst.height() as i64);
    for sy in 0..src.height() as i64 {
        let ty = y + sy;
        if ty < 0 || ty >= dh {
            continue;
        }
        for sx in 0..src.width() as i64 {
            let tx = x + sx;
            if tx < 0 || tx >= dw {
                continue;
            }
            let s = src.get_pixel(sx as u32, sy as u32).0;
            if s[3] == 0 {
                continue;
            }
            let d = dst.get_pixel_mut(tx as u32, ty as u32);
            let dp = d.0;
            let blend = dp[3] as u32 * (255 - s[3] as u32);
            let outa255 = s[3] as u32 * 255 + blend;
            let coef1 = (s[3] as u64 * 255 * 255 * (1 << PRECISION) / outa255 as u64) as u32;
            let coef2 = 255 * (1 << PRECISION) - coef1;
            let mut out = [0u8; 4];
            for c in 0..3 {
                let tmp = s[c] as u32 * coef1 + dp[c] as u32 * coef2 + (0x80 << PRECISION);
                out[c] = (div255(tmp) >> PRECISION) as u8;
            }
            out[3] = div255(outa255 + 0x80) as u8;
            d.0 = out;
        }
    }
}

/// Write `ink` through a coverage mask placed at (x, y), Pillow style (no blending, channel interpolation).
pub fn paint_mask(dst: &mut RgbaImage, mask: &GrayImage, x: i64, y: i64, ink: Rgba8) {
    let (dw, dh) = (dst.width() as i64, dst.height() as i64);
    for my in 0..mask.height() as i64 {
        let ty = y + my;
        if ty < 0 || ty >= dh {
            continue;
        }
        for mx in 0..mask.width() as i64 {
            let tx = x + mx;
            if tx < 0 || tx >= dw {
                continue;
            }
            let m = mask.get_pixel(mx as u32, my as u32).0[0];
            if m == 0 {
                continue;
            }
            let p = dst.get_pixel_mut(tx as u32, ty as u32);
            if m == 255 {
                p.0 = ink;
            } else {
                for c in 0..4 {
                    p.0[c] = blend(p.0[c], ink[c], m);
                }
            }
        }
    }
}

/// Pillow `fill_mask_L` (ImageDraw.text / draw_bitmap): on RGBA targets the
/// colour channels use full coverage where the destination is fully
/// transparent, so text edges keep the ink colour instead of fading to black.
pub fn paint_text_mask(dst: &mut RgbaImage, mask: &GrayImage, x: i64, y: i64, ink: Rgba8) {
    let (dw, dh) = (dst.width() as i64, dst.height() as i64);
    for my in 0..mask.height() as i64 {
        let ty = y + my;
        if ty < 0 || ty >= dh {
            continue;
        }
        for mx in 0..mask.width() as i64 {
            let tx = x + mx;
            if tx < 0 || tx >= dw {
                continue;
            }
            let m = mask.get_pixel(mx as u32, my as u32).0[0];
            let p = dst.get_pixel_mut(tx as u32, ty as u32);
            let out_a = p.0[3] as u32;
            for c in 0..4 {
                let mut cm = m;
                if c != 3 && cm != 0 {
                    cm = (255 - (255 - cm as u32) * (1 - (255 - out_a) / 255)) as u8;
                }
                p.0[c] = blend(p.0[c], ink[c], cm);
            }
        }
    }
}

/// Rasterize a path into a coverage mask of the given size.
pub fn path_mask(path: &Path, width: u32, height: u32, rule: FillRule, anti_alias: bool) -> GrayImage {
    let mut mask = GrayImage::new(width.max(1), height.max(1));
    let Some(mut m) = Mask::new(width.max(1), height.max(1)) else { return mask };
    m.fill_path(path, rule, anti_alias, Transform::identity());
    mask.copy_from_slice(m.data());
    mask
}

/// Paint a filled path straight into the layer (Pillow shape drawing).
pub fn fill_path(dst: &mut RgbaImage, path: &Path, rule: FillRule, ink: Rgba8, anti_alias: bool) {
    let mask = path_mask(path, dst.width(), dst.height(), rule, anti_alias);
    paint_mask(dst, &mask, 0, 0, ink);
}

fn push_rounded_rect(pb: &mut PathBuilder, x0: f32, y0: f32, x1: f32, y1: f32, r: f32) {
    let r = r.min((x1 - x0) / 2.0).min((y1 - y0) / 2.0).max(0.0);
    if r <= 0.0 {
        pb.move_to(x0, y0);
        pb.line_to(x1, y0);
        pb.line_to(x1, y1);
        pb.line_to(x0, y1);
        pb.close();
        return;
    }
    const K: f32 = 0.552_284_8;
    let k = r * K;
    pb.move_to(x0 + r, y0);
    pb.line_to(x1 - r, y0);
    pb.cubic_to(x1 - r + k, y0, x1, y0 + r - k, x1, y0 + r);
    pb.line_to(x1, y1 - r);
    pb.cubic_to(x1, y1 - r + k, x1 - r + k, y1, x1 - r, y1);
    pb.line_to(x0 + r, y1);
    pb.cubic_to(x0 + r - k, y1, x0, y1 - r + k, x0, y1 - r);
    pb.line_to(x0, y0 + r);
    pb.cubic_to(x0, y0 + r - k, x0 + r - k, y0, x0 + r, y0);
    pb.close();
}

/// `draw.rounded_rectangle(box, radius, fill=ink)` with an inclusive Pillow box.
pub fn rounded_rectangle(dst: &mut RgbaImage, b: (f32, f32, f32, f32), radius: f32, ink: Rgba8, anti_alias: bool) {
    if b.2 < b.0 || b.3 < b.1 {
        return;
    }
    let mut pb = PathBuilder::new();
    push_rounded_rect(&mut pb, b.0, b.1, b.2 + 1.0, b.3 + 1.0, radius);
    if let Some(path) = pb.finish() {
        fill_path(dst, &path, FillRule::Winding, ink, anti_alias);
    }
}

/// `draw.rounded_rectangle(box, radius, outline=ink, width=w)`: the outline is drawn inside the box.
pub fn rounded_rectangle_outline(dst: &mut RgbaImage, b: (f32, f32, f32, f32), radius: f32, ink: Rgba8, width: f32, anti_alias: bool) {
    let mut pb = PathBuilder::new();
    let (x0, y0, x1, y1) = (b.0, b.1, b.2 + 1.0, b.3 + 1.0);
    push_rounded_rect(&mut pb, x0, y0, x1, y1, radius);
    if x1 - x0 > 2.0 * width && y1 - y0 > 2.0 * width {
        push_rounded_rect(&mut pb, x0 + width, y0 + width, x1 - width, y1 - width, (radius - width).max(0.0));
    }
    if let Some(path) = pb.finish() {
        fill_path(dst, &path, FillRule::EvenOdd, ink, anti_alias);
    }
}

/// `draw.arc(box, start, end, fill, width)`: a ring sector between the box ellipse and the ellipse inset
/// by `width`, angles in degrees clockwise from 3 o'clock, radial ends.
pub fn arc(dst: &mut RgbaImage, b: (f32, f32, f32, f32), start: f64, end: f64, ink: Rgba8, width: f32, anti_alias: bool) {
    let (x0, y0, x1, y1) = (b.0 as f64, b.1 as f64, b.2 as f64 + 1.0, b.3 as f64 + 1.0);
    let (cx, cy) = ((x0 + x1) / 2.0, (y0 + y1) / 2.0);
    let (a, bb) = ((x1 - x0) / 2.0, (y1 - y0) / 2.0);
    let (ia, ib) = ((a - width as f64).max(0.0), (bb - width as f64).max(0.0));
    let (mut s, mut e) = (start, end);
    if e < s {
        // Pillow normalizes so that end >= start
        while e < s {
            e += 360.0;
        }
    }
    let full = e - s >= 360.0;
    if full {
        s = 0.0;
        e = 360.0;
    }
    let sweep = e - s;
    if sweep <= 0.0 {
        return;
    }
    let steps = ((sweep / 360.0) * (a.max(bb) * 2.0 * std::f64::consts::PI / 2.0)).ceil().clamp(8.0, 4096.0) as usize;
    let pt = |rx: f64, ry: f64, deg: f64| {
        let t = deg.to_radians();
        ((cx + rx * t.cos()) as f32, (cy + ry * t.sin()) as f32)
    };
    let mut pb = PathBuilder::new();
    if full {
        for ring in [(a, bb), (ia, ib)] {
            for i in 0..=steps {
                let (x, y) = pt(ring.0, ring.1, 360.0 * i as f64 / steps as f64);
                if i == 0 { pb.move_to(x, y) } else { pb.line_to(x, y) }
            }
            pb.close();
        }
        if let Some(path) = pb.finish() {
            fill_path(dst, &path, FillRule::EvenOdd, ink, anti_alias);
        }
        return;
    }
    for i in 0..=steps {
        let (x, y) = pt(a, bb, s + sweep * i as f64 / steps as f64);
        if i == 0 { pb.move_to(x, y) } else { pb.line_to(x, y) }
    }
    for i in (0..=steps).rev() {
        let (x, y) = pt(ia, ib, s + sweep * i as f64 / steps as f64);
        pb.line_to(x, y);
    }
    pb.close();
    if let Some(path) = pb.finish() {
        fill_path(dst, &path, FillRule::Winding, ink, anti_alias);
    }
}

/// Pixel coordinate for the integer rasterisers. Far off-canvas points (a glitched sensor reading on
/// a fixed-scale graph) are pulled into ±2^24 so edge arithmetic cannot overflow i32; anything that
/// far away is invisible either way. NaN becomes 0.
fn ipt(v: f64) -> i32 { if v.is_nan() { 0 } else { v.clamp(-16_777_216.0, 16_777_216.0) as i32 } }

/// `draw.polygon(points, fill=ink)` (Pillow pixel-centre coordinates).
pub fn polygon(dst: &mut RgbaImage, points: &[(f64, f64)], ink: Rgba8, anti_alias: bool) {
    if points.len() < 3 {
        return;
    }
    if !anti_alias {
        // Exact port of Pillow's ImagingDrawPolygon (fill, draw32: plain writes).
        let xy: Vec<(i32, i32)> = points.iter().map(|(x, y)| (ipt(*x), ipt(*y))).collect();
        draw::polygon_fill(dst, &xy, ink);
        return;
    }
    let mut pb = PathBuilder::new();
    for (i, (x, y)) in points.iter().enumerate() {
        let (x, y) = (*x as f32 + 0.5, *y as f32 + 0.5);
        if i == 0 { pb.move_to(x, y) } else { pb.line_to(x, y) }
    }
    pb.close();
    if let Some(path) = pb.finish() {
        fill_path(dst, &path, FillRule::Winding, ink, anti_alias);
    }
}

/// `draw.line(points, fill=ink, width=w, joint="curve")`.
///
/// Without anti-aliasing this is Pillow's `draw_lines` (Bresenham for width 1,
/// ImagingDrawWideLine quads otherwise); the curve joints Pillow adds for
/// width > 4 are drawn as filled discs.
pub fn polyline(dst: &mut RgbaImage, points: &[(f64, f64)], ink: Rgba8, width: f32, anti_alias: bool) {
    if points.len() < 2 {
        return;
    }
    if !anti_alias {
        let w = (width.max(1.0)) as i32;
        let ip: Vec<(i32, i32)> = points.iter().map(|(x, y)| (ipt(*x), ipt(*y))).collect();
        if w == 1 {
            for seg in ip.windows(2) {
                draw::line(dst, seg[0], seg[1], ink);
            }
            let last = ip[ip.len() - 1];
            draw::point(dst, last.0, last.1, ink);
        } else {
            for seg in ip.windows(2) {
                draw::wide_line(dst, seg[0], seg[1], ink, w);
            }
            if w > 4 {
                for i in 1..points.len() - 1 {
                    let (px, py) = points[i];
                    let r = w as f32 / 2.0 - 1.0;
                    if let Some(c) = PathBuilder::from_circle(px as f32 + 0.5, py as f32 + 0.5, r.max(0.5)) {
                        fill_path(dst, &c, FillRule::Winding, ink, false);
                    }
                }
            }
        }
        return;
    }
    let mut pb = PathBuilder::new();
    for (i, (x, y)) in points.iter().enumerate() {
        let (x, y) = (*x as f32 + 0.5, *y as f32 + 0.5);
        if i == 0 { pb.move_to(x, y) } else { pb.line_to(x, y) }
    }
    let Some(path) = pb.finish() else { return };
    let stroke = Stroke { width: width.max(1.0), line_cap: LineCap::Butt, line_join: LineJoin::Round, ..Default::default() };
    if let Some(outline) = path.stroke(&stroke, 1.0) {
        fill_path(dst, &outline, FillRule::Winding, ink, anti_alias);
    }
}

/// Bit-exact ports of libImaging/Draw.c primitives (RGBA layer, blend off).
pub mod draw {
    use super::Rgba8;
    use image::RgbaImage;

    #[derive(Clone, Copy, Debug, Default)]
    struct Edge {
        x0: i32,
        y0: i32,
        xmin: i32,
        ymin: i32,
        xmax: i32,
        ymax: i32,
        dx: f32,
    }

    fn round_up(f: f32) -> i32 {
        if f >= 0.0 { ((f + 0.5) as f64).floor() as i32 } else { -(((f.abs() + 0.5) as f64).floor() as i32) }
    }

    fn round_down(f: f32) -> i32 {
        if f >= 0.0 { ((f - 0.5) as f64).ceil() as i32 } else { -(((f.abs() - 0.5) as f64).ceil() as i32) }
    }

    fn round_up_d(f: f64) -> i32 {
        if f >= 0.0 { (f + 0.5f32 as f64).floor() as i32 } else { -((f.abs() + 0.5).floor() as i32) }
    }

    fn round_down_d(f: f64) -> i32 {
        if f >= 0.0 { (f - 0.5).ceil() as i32 } else { -((f.abs() - 0.5).ceil() as i32) }
    }

    fn add_edge(x0: i32, y0: i32, x1: i32, y1: i32) -> Edge {
        let mut e = Edge { x0, y0, xmin: x0.min(x1), xmax: x0.max(x1), ymin: y0.min(y1), ymax: y0.max(y1), dx: 0.0 };
        if y0 != y1 {
            // i64: far off-canvas coordinates (saturated f64 -> i32) must not overflow
            e.dx = ((x1 as i64 - x0 as i64) as f64 / (y1 as i64 - y0 as i64) as f64) as f32;
        }
        e
    }

    pub fn point(im: &mut RgbaImage, x: i32, y: i32, ink: Rgba8) {
        if x >= 0 && y >= 0 && (x as u32) < im.width() && (y as u32) < im.height() {
            im.get_pixel_mut(x as u32, y as u32).0 = ink;
        }
    }

    pub fn hline(im: &mut RgbaImage, mut x0: i32, y0: i32, mut x1: i32, ink: Rgba8) {
        let (w, h) = (im.width() as i32, im.height() as i32);
        if y0 < 0 || y0 >= h {
            return;
        }
        if x0 < 0 {
            x0 = 0;
        } else if x0 >= w {
            return;
        }
        if x1 < 0 {
            return;
        } else if x1 >= w {
            x1 = w - 1;
        }
        while x0 <= x1 {
            im.get_pixel_mut(x0 as u32, y0 as u32).0 = ink;
            x0 += 1;
        }
    }

    /// Bresenham `line()` (end point excluded).
    pub fn line(im: &mut RgbaImage, a: (i32, i32), b: (i32, i32), ink: Rgba8) {
        let (mut x0, mut y0) = a;
        let (x1, y1) = b;
        let mut dy = y1 - y0;
        let ys;
        if dy < 0 {
            dy = -dy;
            ys = -1;
        } else if dy == 0 {
            if x1 > x0 {
                hline(im, x0, y0, x1 - 1, ink);
            } else if x0 > x1 {
                hline(im, x1 + 1, y0, x0, ink);
            }
            return;
        } else {
            ys = 1;
        }
        let mut dx = x1 - x0;
        let xs = if dx < 0 {
            dx = -dx;
            -1
        } else {
            1
        };
        if dx == 0 {
            for _ in 0..dy {
                point(im, x0, y0, ink);
                y0 += ys;
            }
        } else if dx > dy {
            let n = dx;
            dy += dy;
            let mut e = dy - dx;
            dx += dx;
            for _ in 0..n {
                point(im, x0, y0, ink);
                if e >= 0 {
                    y0 += ys;
                    e -= dx;
                }
                e += dy;
                x0 += xs;
            }
        } else {
            let n = dy;
            dx += dx;
            let mut e = dx - dy;
            dy += dy;
            for _ in 0..n {
                point(im, x0, y0, ink);
                if e >= 0 {
                    x0 += xs;
                    e -= dy;
                }
                e += dx;
                y0 += ys;
            }
        }
    }

    /// ImagingDrawWideLine.
    pub fn wide_line(im: &mut RgbaImage, a: (i32, i32), b: (i32, i32), ink: Rgba8, width: i32) {
        let (x0, y0) = a;
        let (x1, y1) = b;
        let dx = x1 - x0;
        let dy = y1 - y0;
        if dx == 0 && dy == 0 {
            point(im, x0, y0, ink);
            return;
        }
        let big = (dx as f64).hypot(dy as f64);
        let small = (width - 1) as f64 / 2.0;
        let ratio_max = round_up_d(small) as f64 / big;
        let ratio_min = round_down_d(small) as f64 / big;
        let dxmin = round_down_d(ratio_min * dy as f64);
        let dxmax = round_down_d(ratio_max * dy as f64);
        let dymin = round_down_d(ratio_min * dx as f64);
        let dymax = round_down_d(ratio_max * dx as f64);
        let v = [(x0 - dxmin, y0 + dymax), (x1 - dxmin, y1 + dymax), (x1 + dxmax, y1 - dymin), (x0 + dxmax, y0 - dymin)];
        let edges: Vec<Edge> = (0..4).map(|i| add_edge(v[i].0, v[i].1, v[(i + 1) % 4].0, v[(i + 1) % 4].1)).collect();
        polygon_generic(im, &edges, ink);
    }

    /// ImagingDrawPolygon with fill.
    pub fn polygon_fill(im: &mut RgbaImage, xy: &[(i32, i32)], ink: Rgba8) {
        let count = xy.len();
        if count == 0 {
            return;
        }
        let mut e: Vec<Edge> = Vec::with_capacity(count);
        let mut i = 0;
        while i + 1 < count {
            let (x0, y0) = xy[i];
            let (x1, y1) = xy[i + 1];
            if y0 == y1 && i != 0 && y0 == xy[i - 1].1 {
                if let Some(last) = e.last_mut() {
                    if x1 > x0 && x0 > xy[i - 1].0 {
                        last.xmax = x1;
                        i += 1;
                        continue;
                    } else if x1 < x0 && x0 < xy[i - 1].0 {
                        last.xmin = x1;
                        i += 1;
                        continue;
                    }
                }
            }
            e.push(add_edge(x0, y0, x1, y1));
            i += 1;
        }
        if xy[i] != xy[0] {
            e.push(add_edge(xy[i].0, xy[i].1, xy[0].0, xy[0].1));
        }
        polygon_generic(im, &e, ink);
    }

    fn polygon_generic(im: &mut RgbaImage, e: &[Edge], ink: Rgba8) {
        if e.is_empty() {
            return;
        }
        let mut ymin = im.height() as i32 - 1;
        let mut ymax = 0;
        let mut table: Vec<Edge> = Vec::with_capacity(e.len());
        for edge in e {
            ymin = ymin.min(edge.ymin);
            ymax = ymax.max(edge.ymax);
            if edge.ymin == edge.ymax {
                hline(im, edge.xmin, edge.ymin, edge.xmax, ink);
                continue;
            }
            table.push(*edge);
        }
        if ymin < 0 {
            ymin = 0;
        }
        if ymax > im.height() as i32 {
            ymax = im.height() as i32;
        }
        let at = |edge: &Edge, y: i32| -> f32 { (y as i64 - edge.y0 as i64) as f32 * edge.dx + edge.x0 as f32 };
        let mut xx: Vec<f32> = Vec::with_capacity(table.len() * 2);
        let mut y = ymin;
        while y <= ymax {
            xx.clear();
            for (i, current) in table.iter().enumerate() {
                if y >= current.ymin && y <= current.ymax {
                    xx.push(at(current, y));
                    if y == current.ymax && y < ymax {
                        let v = *xx.last().unwrap();
                        xx.push(v);
                    } else if (y == current.ymin || y == current.ymax) && current.dx != 0.0 {
                        for other in table.iter().take(i) {
                            if (y != other.ymin && y != other.ymax) || other.dx == 0.0 {
                                continue;
                            }
                            let last = *xx.last().unwrap();
                            if last.round() == at(other, y).round() {
                                let offset = if y == current.ymax { -1 } else { 1 };
                                let adj = at(current, y + offset);
                                if y + offset >= other.ymin && y + offset <= other.ymax {
                                    let adj_other = at(other, y + offset);
                                    let n = xx.len() - 1;
                                    if last > adj + 1.0 && last > adj_other + 1.0 {
                                        xx[n] = adj.max(adj_other).round() + 1.0;
                                    } else if last < adj - 1.0 && last < adj_other - 1.0 {
                                        xx[n] = adj.min(adj_other).round() - 1.0;
                                    }
                                    break;
                                }
                            }
                        }
                    }
                }
            }
            xx.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
            let mut k = 1;
            while k < xx.len() {
                hline(im, round_up(xx[k - 1]), y, round_down(xx[k]), ink);
                k += 2;
            }
            y += 1;
        }
    }
}

/// Horizontal gradient strip repeated over the height (`_gradient`).
pub fn gradient(size: (u32, u32), colors: &[Rgba8]) -> RgbaImage {
    let (w, h) = (size.0.max(1), size.1.max(1));
    match colors {
        [] => return RgbaImage::new(w, h),
        [one] => return RgbaImage::from_pixel(w, h, Rgba(*one)),
        _ => {}
    }
    let segments = colors.len() - 1;
    let mut row = Vec::with_capacity(w as usize);
    for x in 0..w {
        let position = if w == 1 { 0.0 } else { x as f64 / (w - 1) as f64 * segments as f64 };
        let index = (segments - 1).min(position as usize);
        let fraction = position - index as f64;
        let mut px = [0u8; 4];
        for c in 0..4 {
            px[c] = crate::py::round_half_even(colors[index][c] as f64 * (1.0 - fraction) + colors[index + 1][c] as f64 * fraction) as u8;
        }
        row.push(px);
    }
    RgbaImage::from_fn(w, h, |x, _| Rgba(row[x as usize]))
}

/// `putalpha(getchannel("A").point(lambda v: round(v * factor)))`.
pub fn scale_alpha(img: &mut RgbaImage, factor: f64) {
    let lut: Vec<u8> = (0..256).map(|v| crate::py::round_half_even(v as f64 * factor).clamp(0.0, 255.0) as u8).collect();
    for p in img.pixels_mut() {
        p.0[3] = lut[p.0[3] as usize];
    }
}

// ---------------------------------------------------------------------------------------------- blur

fn gaussian_box_radius(radius: f32, passes: u32) -> f32 {
    let sigma2 = radius * radius / passes as f32;
    let big_l = (12.0 * sigma2 + 1.0).sqrt();
    let l = ((big_l - 1.0) / 2.0).floor();
    let mut a = (2.0 * l + 1.0) * (l * (l + 1.0) - 3.0 * sigma2);
    a /= 6.0 * (sigma2 - (l + 1.0) * (l + 1.0));
    l + a
}

fn line_box_blur(out: &mut [u8], input: &[u8], lastx: usize, radius: usize, edge_a: usize, edge_b: usize, ww: u32, fw: u32) {
    let px = |i: usize| input[i] as u32;
    let mut acc: u32 = px(0) * (radius as u32 + 1);
    for x in 0..edge_a.saturating_sub(1) {
        acc += px(x);
    }
    acc += px(lastx) * (radius as u32 + 1 - edge_a as u32);
    let save = |out: &mut [u8], x: usize, bulk: u32| out[x] = ((bulk + (1 << 23)) >> 24) as u8;
    let mv = |acc: &mut u32, sub: usize, add: usize| *acc = acc.wrapping_add(px(add)).wrapping_sub(px(sub));
    let far = |acc: u32, left: usize, right: usize| acc.wrapping_mul(ww).wrapping_add((px(left) + px(right)).wrapping_mul(fw));
    if edge_a <= edge_b {
        for x in 0..edge_a {
            mv(&mut acc, 0, x + radius);
            save(out, x, far(acc, 0, x + radius + 1));
        }
        for x in edge_a..edge_b {
            mv(&mut acc, x - radius - 1, x + radius);
            save(out, x, far(acc, x - radius - 1, x + radius + 1));
        }
        for x in edge_b..=lastx {
            mv(&mut acc, x - radius - 1, lastx);
            save(out, x, far(acc, x - radius - 1, lastx));
        }
    } else {
        for x in 0..edge_b {
            mv(&mut acc, 0, x + radius);
            save(out, x, far(acc, 0, x + radius + 1));
        }
        for x in edge_b..edge_a {
            mv(&mut acc, 0, lastx);
            save(out, x, far(acc, 0, lastx));
        }
        for x in edge_a..=lastx {
            mv(&mut acc, x - radius - 1, lastx);
            save(out, x, far(acc, x - radius - 1, lastx));
        }
    }
}

fn horizontal_box_blur(img: &GrayImage, float_radius: f32) -> GrayImage {
    let (w, h) = img.dimensions();
    let radius = float_radius as usize;
    let ww = ((1u64 << 24) as f32 / (float_radius * 2.0 + 1.0)) as u32;
    let fw = (((1u64 << 24) as u64 - (radius as u64 * 2 + 1) * ww as u64) / 2) as u32;
    let edge_a = (radius + 1).min(w as usize);
    let edge_b = (w as usize).saturating_sub(radius + 1);
    let mut out = GrayImage::new(w, h);
    let src = img.as_raw();
    let dst: &mut [u8] = &mut out;
    for y in 0..h as usize {
        let row = &src[y * w as usize..(y + 1) * w as usize];
        line_box_blur(&mut dst[y * w as usize..(y + 1) * w as usize], row, w as usize - 1, radius, edge_a, edge_b, ww, fw);
    }
    out
}

fn transpose(img: &GrayImage) -> GrayImage {
    let (w, h) = img.dimensions();
    GrayImage::from_fn(h, w, |x, y| *img.get_pixel(y, x))
}

/// `ImageFilter.GaussianBlur(radius)` on an 8-bit channel (three extended box passes per axis).
pub fn gaussian_blur(img: &GrayImage, radius: f32) -> GrayImage {
    let r = gaussian_box_radius(radius, 3);
    if r == 0.0 {
        return img.clone();
    }
    let mut cur = img.clone();
    for _ in 0..3 {
        cur = horizontal_box_blur(&cur, r);
    }
    let mut t = transpose(&cur);
    for _ in 0..3 {
        t = horizontal_box_blur(&t, r);
    }
    transpose(&t)
}

pub fn alpha_channel(img: &RgbaImage) -> GrayImage { GrayImage::from_fn(img.width(), img.height(), |x, y| Luma([img.get_pixel(x, y).0[3]])) }

/// `ImageChops.multiply` of a constant alpha with a mask (both 8-bit): a*b/255, truncated (Chops.c).
pub fn multiply_alpha(constant: u8, mask: &GrayImage) -> GrayImage {
    GrayImage::from_fn(mask.width(), mask.height(), |x, y| Luma([(mask.get_pixel(x, y).0[0] as u32 * constant as u32 / 255) as u8]))
}

/// `ImageChops.multiply` of two masks.
pub fn multiply_masks(a: &GrayImage, b: &GrayImage) -> GrayImage {
    GrayImage::from_fn(a.width(), a.height(), |x, y| Luma([(a.get_pixel(x, y).0[0] as u32 * b.get_pixel(x, y).0[0] as u32 / 255) as u8]))
}

/// A solid layer with the given alpha channel.
pub fn colored_with_alpha(color: Rgba8, alpha: &GrayImage) -> RgbaImage {
    RgbaImage::from_fn(alpha.width(), alpha.height(), |x, y| Rgba([color[0], color[1], color[2], alpha.get_pixel(x, y).0[0]]))
}

// ---------------------------------------------------------------------------------------------- resampling

/// LANCZOS resize of an RGBA image (premultiplied internally, like Pillow), optional source box.
pub fn resize_lanczos(src: &RgbaImage, w: u32, h: u32, crop: Option<(f64, f64, f64, f64)>) -> RgbaImage {
    resize_with(src, w, h, crop, ResizeAlg::Convolution(FilterType::Lanczos3))
}

pub fn resize_bilinear(src: &RgbaImage, w: u32, h: u32) -> RgbaImage { resize_with(src, w, h, None, ResizeAlg::Convolution(FilterType::Bilinear)) }

pub fn resize_with(src: &RgbaImage, w: u32, h: u32, crop: Option<(f64, f64, f64, f64)>, alg: ResizeAlg) -> RgbaImage {
    let (w, h) = (w.max(1), h.max(1));
    if crop.is_none() && (w, h) == src.dimensions() {
        return src.clone();
    }
    let mut dst = RgbaImage::new(w, h);
    let mut options = ResizeOptions::new().resize_alg(alg);
    if let Some((x0, y0, x1, y1)) = crop {
        options = options.crop(x0, y0, x1 - x0, y1 - y0);
    }
    if Resizer::new().resize(src, &mut dst, &options).is_err() {
        return RgbaImage::new(w, h);
    }
    dst
}

/// `ImageOps.fit(image, size, LANCZOS)` (centred crop to the target aspect, then resize).
pub fn fit_cover(src: &RgbaImage, size: (u32, u32)) -> RgbaImage {
    let (w, h) = (src.width() as f64, src.height() as f64);
    let target = size.0 as f64 / size.1 as f64;
    let (cw, ch) = if w / h > target { (h * target, h) } else { (w, w / target) };
    let (x0, y0) = ((w - cw) / 2.0, (h - ch) / 2.0);
    resize_lanczos(src, size.0, size.1, Some((x0, y0, x0 + cw, y0 + ch)))
}

/// `Image.thumbnail(size, LANCZOS)`: shrink to fit, aspect kept, never enlarge.
pub fn thumbnail(src: &RgbaImage, size: (u32, u32)) -> RgbaImage {
    let (x, y) = (size.0 as f64, size.1 as f64);
    let (w, h) = (src.width() as f64, src.height() as f64);
    if x >= w && y >= h {
        return src.clone();
    }
    let aspect = w / h;
    let pick = |n: f64, key: &dyn Fn(f64) -> f64| -> f64 {
        let (lo, hi) = (n.floor(), n.ceil());
        (if key(lo) <= key(hi) { lo } else { hi }).max(1.0)
    };
    let (nx, ny) = if x / y >= aspect {
        (pick(y * aspect, &|n| (aspect - n / y).abs()), y)
    } else {
        (x, pick(x / aspect, &|n| if n == 0.0 { 0.0 } else { (aspect - x / n).abs() }))
    };
    resize_lanczos(src, nx as u32, ny as u32, None)
}

/// `Image.rotate(-degrees, expand=True, resample=BICUBIC)` for an RGBA layer.
pub fn rotate_expand(src: &RgbaImage, clockwise_degrees: f64) -> RgbaImage {
    let angle_ccw = (-clockwise_degrees).rem_euclid(360.0);
    if angle_ccw == 0.0 {
        return src.clone();
    }
    if angle_ccw == 180.0 {
        return image::imageops::rotate180(src);
    }
    if angle_ccw == 90.0 {
        return image::imageops::rotate270(src);
    }
    if angle_ccw == 270.0 {
        return image::imageops::rotate90(src);
    }
    let (w, h) = (src.width() as f64, src.height() as f64);
    let r = |v: f64| (v * 1e15).round() / 1e15;
    let a = -angle_ccw.to_radians();
    let mut m = [r(a.cos()), r(a.sin()), 0.0, r(-a.sin()), r(a.cos()), 0.0];
    let tf = |m: &[f64; 6], x: f64, y: f64| (m[0] * x + m[1] * y + m[2], m[3] * x + m[4] * y + m[5]);
    let (cx, cy) = (w / 2.0, h / 2.0);
    let (tx, ty) = tf(&m, -cx, -cy);
    m[2] = tx + cx;
    m[5] = ty + cy;
    let (mut xs, mut ys) = (Vec::new(), Vec::new());
    for (x, y) in [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)] {
        let (px, py) = tf(&m, x, y);
        xs.push(px);
        ys.push(py);
    }
    let maxf = |v: &[f64]| v.iter().cloned().fold(f64::MIN, f64::max);
    let minf = |v: &[f64]| v.iter().cloned().fold(f64::MAX, f64::min);
    let nw = (maxf(&xs).ceil() - minf(&xs).floor()) as u32;
    let nh = (maxf(&ys).ceil() - minf(&ys).floor()) as u32;
    let (tx, ty) = tf(&m, -((nw as f64) - w) / 2.0, -((nh as f64) - h) / 2.0);
    m[2] = tx;
    m[5] = ty;
    let cubic = |x: f64| -> f64 {
        let a = -0.5;
        let x = x.abs();
        if x < 1.0 { ((a + 2.0) * x - (a + 3.0)) * x * x + 1.0 } else if x < 2.0 { (((x - 5.0) * x + 8.0) * x - 4.0) * a } else { 0.0 }
    };
    let (sw, sh) = (src.width() as i64, src.height() as i64);
    RgbaImage::from_fn(nw.max(1), nh.max(1), |ox, oy| {
        let (fx, fy) = (ox as f64 + 0.5, oy as f64 + 0.5);
        let xin = m[0] * fx + m[1] * fy + m[2];
        let yin = m[3] * fx + m[4] * fy + m[5];
        if xin < 0.0 || yin < 0.0 || xin >= w || yin >= h {
            return Rgba([0, 0, 0, 0]);
        }
        let (xc, yc) = (xin - 0.5, yin - 0.5);
        let (x0, y0) = (xc.floor() as i64, yc.floor() as i64);
        let mut acc = [0f64; 4];
        for j in -1..=2 {
            let wy = cubic(yc - (y0 + j) as f64);
            let sy = (y0 + j).clamp(0, sh - 1) as u32;
            for i in -1..=2 {
                let wx = cubic(xc - (x0 + i) as f64);
                let sx = (x0 + i).clamp(0, sw - 1) as u32;
                let p = src.get_pixel(sx, sy).0;
                for c in 0..4 {
                    acc[c] += p[c] as f64 * wx * wy;
                }
            }
        }
        Rgba([acc[0].round().clamp(0.0, 255.0) as u8, acc[1].round().clamp(0.0, 255.0) as u8, acc[2].round().clamp(0.0, 255.0) as u8, acc[3].round().clamp(0.0, 255.0) as u8])
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn composite_matches_pillow_formula() {
        let mut d = RgbaImage::from_pixel(1, 1, Rgba([10, 20, 30, 255]));
        let s = RgbaImage::from_pixel(1, 1, Rgba([200, 100, 50, 128]));
        alpha_composite(&mut d, &s, 0, 0);
        // Pillow 13: Image.alpha_composite(Image.new("RGBA",(1,1),(10,20,30,255)), Image.new("RGBA",(1,1),(200,100,50,128))) -> (105, 60, 40, 255)
        assert_eq!(d.get_pixel(0, 0).0, [105, 60, 40, 255]);
    }
    #[test]
    fn color_parse() {
        assert_eq!(parse_color("#2BC8FF80"), [0x2B, 0xC8, 0xFF, 0x80]);
        assert_eq!(parse_color("transparent"), [0, 0, 0, 0]);
    }
}
