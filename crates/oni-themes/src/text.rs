//! Fonts and text drawing.
//!
//! `FontLibrary` resolves a theme's font (an embedded `fonts/…` file, a system family such as "Segoe UI",
//! or the bundled Inter fallback) and caches parsed faces. `PilText` reproduces Pillow's basic text layout
//! (pixel-size em, ascender line anchor "la", integer advances like a hinted FreeType face, ink bounding
//! boxes, stroke) closely enough that layouts measure and wrap the same as the Python renderer.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use ab_glyph::{Font, FontArc, PxScale, point};
use image::{GrayImage, Luma};

static INTER_REGULAR: &[u8] = include_bytes!("../../../assets/fonts/Inter-Regular.ttf");
static INTER_BOLD: &[u8] = include_bytes!("../../../assets/fonts/Inter-Bold.ttf");

/// Font request: an explicit file wins; otherwise a family with a bold/italic style.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct FontKey {
    pub file: Option<PathBuf>,
    pub family: String,
    pub bold: bool,
    pub italic: bool,
}

/// A parsed face plus the metrics FreeType uses (hhea ascender/descender, units per em).
#[derive(Clone)]
pub struct Face {
    /// The font file (FreeType opens the same bytes).
    pub data: Arc<Vec<u8>>,
    pub font: FontArc,
    pub units_per_em: f32,
    pub hhea_ascender: f32,
    pub hhea_descender: f32,
    pub hhea_line_gap: f32,
}

fn read_u16(d: &[u8], o: usize) -> Option<u16> { d.get(o..o + 2).map(|b| u16::from_be_bytes([b[0], b[1]])) }
fn read_i16(d: &[u8], o: usize) -> Option<i16> { read_u16(d, o).map(|v| v as i16) }

fn table(d: &[u8], tag: &[u8; 4]) -> Option<usize> {
    let n = read_u16(d, 4)? as usize;
    for i in 0..n {
        let rec = 12 + i * 16;
        if d.get(rec..rec + 4)? == tag {
            let off = u32::from_be_bytes(d.get(rec + 8..rec + 12)?.try_into().ok()?) as usize;
            return Some(off);
        }
    }
    None
}

impl Face {
    pub fn parse(data: Vec<u8>) -> Option<Self> {
        let (upem, asc, desc, gap) = {
            let head = table(&data, b"head")?;
            let hhea = table(&data, b"hhea")?;
            (read_u16(&data, head + 18)? as f32, read_i16(&data, hhea + 4)? as f32, read_i16(&data, hhea + 6)? as f32, read_i16(&data, hhea + 8)? as f32)
        };
        let data = Arc::new(data);
        let font = FontArc::try_from_vec(data.as_ref().clone()).ok()?;
        Some(Self { data, font, units_per_em: upem, hhea_ascender: asc, hhea_descender: desc, hhea_line_gap: gap })
    }

    /// ab_glyph scale whose em equals `px` pixels (ab_glyph scales by ascent-descent height).
    pub fn px_scale(&self, px: f32) -> PxScale {
        let height = self.font.height_unscaled();
        PxScale::from(px * height / self.units_per_em)
    }

    pub fn scale(&self, px: f32) -> f32 { px / self.units_per_em }
}

/// System font directories searched for families (Windows fonts folder first).
fn system_font_dirs() -> Vec<PathBuf> {
    let mut dirs = Vec::new();
    if let Ok(windir) = std::env::var("WINDIR") {
        dirs.push(Path::new(&windir).join("Fonts"));
    }
    if let Ok(local) = std::env::var("LOCALAPPDATA") {
        dirs.push(Path::new(&local).join("Microsoft").join("Windows").join("Fonts"));
    }
    dirs.push(PathBuf::from(r"C:\Windows\Fonts"));
    dirs
}

/// Resolves and caches font faces.
#[derive(Clone, Default)]
pub struct FontLibrary {
    cache: Arc<Mutex<HashMap<FontKey, Option<Face>>>>,
    /// family (lowercase) -> [regular, bold, italic, bold italic] files, consulted before system folders.
    overrides: Arc<Mutex<HashMap<String, [Option<PathBuf>; 4]>>>,
    /// When true, system font folders are not searched (deterministic tests).
    pub skip_system: bool,
}

impl FontLibrary {
    pub fn new() -> Self { Self::default() }

    /// Deterministic library: families resolve only through overrides and the bundled Inter fallback.
    pub fn bundled_only() -> Self { Self { skip_system: true, ..Self::default() } }

    /// Map a family to explicit files (regular, bold, italic, bold italic; missing styles fall back).
    pub fn set_family(&self, family: &str, files: [Option<PathBuf>; 4]) {
        self.overrides.lock().unwrap().insert(family.to_lowercase(), files);
        self.cache.lock().unwrap().clear();
    }

    fn candidates(&self, key: &FontKey) -> Vec<PathBuf> {
        let mut out = Vec::new();
        if let Some(file) = &key.file {
            out.push(file.clone());
        }
        let style = (key.bold as usize) + 2 * (key.italic as usize);
        if let Some(files) = self.overrides.lock().unwrap().get(&key.family.to_lowercase()) {
            for idx in [style, if key.bold { 1 } else { 0 }, 0] {
                if let Some(p) = &files[idx] {
                    out.push(p.clone());
                }
            }
        }
        if !self.skip_system {
            let family = if key.family.is_empty() { "Segoe UI" } else { key.family.as_str() };
            // the same file names the Python renderer asks FreeType for
            let mut names: Vec<String> = Vec::new();
            match (key.bold, key.italic) {
                (true, true) => names.extend([format!("{family} Bold Italic.ttf"), "segoeuiz.ttf".into()]),
                (true, false) => names.extend([format!("{family} Bold.ttf"), "segoeuib.ttf".into()]),
                (false, true) => names.extend([format!("{family} Italic.ttf"), "segoeuii.ttf".into()]),
                _ => {}
            }
            names.extend([format!("{family}.ttf"), "segoeui.ttf".into()]);
            if family.eq_ignore_ascii_case("Segoe UI") {
                // Windows file names of the Segoe UI family
                let segoe = match (key.bold, key.italic) { (true, true) => "segoeuiz.ttf", (true, false) => "segoeuib.ttf", (false, true) => "segoeuii.ttf", _ => "segoeui.ttf" };
                names.insert(0, segoe.into());
            }
            for dir in system_font_dirs() {
                for n in &names {
                    out.push(dir.join(n));
                }
            }
        }
        out
    }

    /// The face for a request; falls back to the bundled Inter (Bold for bold requests).
    pub fn face(&self, key: &FontKey) -> Face {
        if let Some(Some(face)) = self.cache.lock().unwrap().get(key) {
            return face.clone();
        }
        let mut found = None;
        for path in self.candidates(key) {
            if let Ok(bytes) = std::fs::read(&path) {
                if let Some(face) = Face::parse(bytes) {
                    found = Some(face);
                    break;
                }
            }
        }
        let face = found.unwrap_or_else(|| Face::parse(if key.bold { INTER_BOLD.to_vec() } else { INTER_REGULAR.to_vec() }).expect("bundled font"));
        self.cache.lock().unwrap().insert(key.clone(), Some(face.clone()));
        face
    }
}

/// Bundled Inter faces (regular, bold).
pub fn bundled_inter() -> (Face, Face) { (Face::parse(INTER_REGULAR.to_vec()).unwrap(), Face::parse(INTER_BOLD.to_vec()).unwrap()) }

// ---------------------------------------------------------------------------------------------- Pillow layout

/// A face at a pixel size with Pillow-basic-layout semantics: FreeType's hinted advances (26.6) and
/// grid-fitted glyph boxes, the "la" anchor at the hinted ascender, glyphs placed on whole pixels.
/// With the `freetype` feature the glyphs come from FreeType itself (identical to Pillow); otherwise
/// ab_glyph outlines are used with the same metrics model.
pub struct PilText<'a> {
    pub face: &'a Face,
    pub size: u32,
    /// Coverage curve for the ab_glyph rasterizer (< 1 thickens edges like hinting); FreeType ignores it.
    pub gamma: f32,
}

/// Placed glyph: index, pen position (26.6, from the text origin) and its 26.6 advance.
struct Placed {
    ch: char,
    pen: i64,
}

#[inline]
fn pixel(x: i64) -> i64 { ((x + 32) & -64) >> 6 }

/// How Pillow accumulates overlapping glyph coverage: a + t * (255 - a) / 255.
#[inline]
pub(crate) fn accumulate(t: u8, a: u8) -> u8 {
    if t == 0 {
        return a;
    }
    let m = t as u32 * (255 - a as u32) + 128;
    (a as u32 + (((m >> 8) + m) >> 8)).min(255) as u8
}

impl<'a> PilText<'a> {
    pub fn new(face: &'a Face, size: u32) -> Self { Self { face, size: size.max(1), gamma: 1.0 } }

    pub fn with_gamma(mut self, gamma: f32) -> Self {
        self.gamma = gamma;
        self
    }

    /// FreeType 16.16 scale for this pixel size (`FT_Set_Pixel_Sizes`).
    fn ft_scale(&self) -> i64 {
        let size_26_6 = self.size as i64 * 64;
        ((size_26_6 << 16) + self.face.units_per_em as i64 / 2) / self.face.units_per_em as i64
    }

    fn ft_mulfix(a: i64, b: i64) -> i64 {
        let p = a * b;
        if p >= 0 { (p + 0x8000) >> 16 } else { -((-p + 0x8000) >> 16) }
    }

    /// Hinted ascender in pixels (`PIXEL(size->metrics.ascender)`).
    pub fn ascender(&self) -> f32 {
        #[cfg(feature = "freetype")]
        if let Some(a) = ft::ascender(self.face, self.size) {
            return pixel(a) as f32;
        }
        let v = Self::ft_mulfix(self.face.hhea_ascender as i64, self.ft_scale());
        (((v + 63) & !63) / 64) as f32
    }

    /// Hinted horizontal advance of one character, 26.6.
    fn advance_26_6(&self, ch: char) -> i64 {
        #[cfg(feature = "freetype")]
        if let Some(a) = ft::advance(self.face, self.size, ch) {
            return a;
        }
        let id = self.face.font.glyph_id(ch);
        let v = Self::ft_mulfix(self.face.font.h_advance_unscaled(id).round() as i64, self.ft_scale());
        (v + 32) & !63
    }

    /// Kerning between two characters as Pillow's basic layout applies it: the grid-fitted 'kern' table
    /// delta, converted to pixels and added (as a 26.6 value) to the previous advance.
    fn kerning(&self, a: char, b: char) -> i64 {
        #[cfg(feature = "freetype")]
        if let Some(k) = ft::kerning(self.face, self.size, a, b) {
            return pixel(k);
        }
        let (ia, ib) = (self.face.font.glyph_id(a), self.face.font.glyph_id(b));
        if ia.0 == 0 || ib.0 == 0 {
            return 0;
        }
        let k = self.face.font.kern_unscaled(ia, ib);
        if k == 0.0 {
            return 0;
        }
        let v = Self::ft_mulfix(k.round() as i64, self.ft_scale());
        pixel((v + 32) & !63)
    }

    fn advances(&self, text: &str) -> Vec<(char, i64)> {
        let mut out: Vec<(char, i64)> = Vec::with_capacity(text.len());
        for ch in text.chars() {
            if let Some(last) = out.last_mut() {
                let k = self.kerning(last.0, ch);
                last.1 += k;
            }
            out.push((ch, self.advance_26_6(ch)));
        }
        out
    }

    fn layout(&self, text: &str) -> (Vec<Placed>, i64) {
        let mut pen = 0i64;
        let mut out = Vec::with_capacity(text.len());
        for (ch, adv) in self.advances(text) {
            out.push(Placed { ch, pen });
            pen += adv;
        }
        (out, pen)
    }

    /// `draw.textlength(text, font)`.
    pub fn length(&self, text: &str) -> f32 { (self.layout(text).1 as f64 / 64.0) as f32 }

    /// Advance of one character (used by letter-spaced text).
    pub fn char_length(&self, c: char) -> f32 { (self.advance_26_6(c) as f64 / 64.0) as f32 }

    /// Grid-fitted box of one glyph in pixels, y up: (x_min, y_min, x_max, y_max).
    fn glyph_cbox(&self, ch: char) -> Option<(i64, i64, i64, i64)> {
        #[cfg(feature = "freetype")]
        if let Some(b) = ft::cbox(self.face, self.size, ch) {
            return b;
        }
        let id = self.face.font.glyph_id(ch);
        let o = self.face.font.outline(id)?;
        let s = self.face.scale(self.size as f32) as f64;
        let (ymin, ymax) = (o.bounds.min.y.min(o.bounds.max.y) as f64, o.bounds.min.y.max(o.bounds.max.y) as f64);
        // hinting snaps the vertical extents to whole pixels
        Some(((o.bounds.min.x as f64 * s).floor() as i64, (ymin * s).round() as i64, (o.bounds.max.x as f64 * s).ceil() as i64, (ymax * s).round() as i64))
    }

    /// `draw.textbbox((0, 0), text, font)` (`bounding_box_and_anchors` with anchor "la").
    pub fn bbox(&self, text: &str) -> (f32, f32, f32, f32) {
        let (placed, total) = self.layout(text);
        let (mut x_min, mut x_max, mut y_min, mut y_max) = (0i64, 0i64, 0i64, 0i64);
        let advances = self.advances(text);
        let mut position = 0i64;
        for (p, (_, adv)) in placed.iter().zip(&advances) {
            let px = pixel(position);
            position += adv;
            x_max = x_max.max(pixel(position));
            if let Some((bx0, by0, bx1, by1)) = self.glyph_cbox(p.ch) {
                x_max = x_max.max(bx1 + px);
                x_min = x_min.min(bx0 + px);
                y_max = y_max.max(by1);
                y_min = y_min.min(by0);
            }
        }
        let _ = total;
        if placed.is_empty() {
            return (0.0, 0.0, 0.0, 0.0);
        }
        let y_anchor = self.ascender() as i64;
        let (x_offset, y_offset) = (x_min, y_anchor - y_max);
        (x_offset as f32, y_offset as f32, (x_offset + x_max - x_min) as f32, (y_offset + y_max - y_min) as f32)
    }

    /// Coverage mask of `text` drawn by `ImageDraw.text((ox, oy), text)` inside a canvas of the given size,
    /// optionally stroked by `stroke` pixels (FreeType stroker, round caps and joins).
    pub fn mask(&self, text: &str, ox: f32, oy: f32, width: u32, height: u32, stroke: u32) -> GrayImage {
        let mut mask = GrayImage::new(width.max(1), height.max(1));
        let (placed, _) = self.layout(text);
        // ImageDraw pastes at int(xy) and renders the fractional start into the glyph positions.
        let (ix, fx) = (ox.trunc() as i64, ox.fract() as f64);
        let (iy, fy) = (oy.trunc() as i64, oy.fract() as f64);
        let start_x = (fx * 64.0).round() as i64;
        let start_y = (fy * 64.0).round() as i64;
        let baseline = iy + self.ascender() as i64 - pixel(-start_y);
        for p in &placed {
            let gx = ix + pixel(start_x + p.pen);
            #[cfg(feature = "freetype")]
            if ft::blit(self.face, self.size, p.ch, stroke, gx, baseline, &mut mask) {
                continue;
            }
            self.blit_ab(p.ch, gx, baseline, stroke, &mut mask);
        }
        mask
    }

    fn blit_ab(&self, ch: char, gx: i64, baseline: i64, stroke: u32, mask: &mut GrayImage) {
        let id = self.face.font.glyph_id(ch);
        let glyph = id.with_scale_and_position(self.face.px_scale(self.size as f32), point(gx as f32, baseline as f32));
        let Some(g) = self.face.font.outline_glyph(glyph) else { return };
        let b = g.px_bounds();
        let pad = stroke as i32;
        let (w, h) = ((b.width() as i32 + 2 * pad).max(1) as u32, (b.height() as i32 + 2 * pad).max(1) as u32);
        let mut local = GrayImage::new(w, h);
        g.draw(|x, y, c| {
            let c = if self.gamma != 1.0 { c.clamp(0.0, 1.0).powf(self.gamma) } else { c };
            let px = local.get_pixel_mut(x + pad as u32, y + pad as u32);
            px.0[0] = (px.0[0] as f32 + c * 255.0).min(255.0).round() as u8;
        });
        if stroke > 0 {
            local = dilate(&local, stroke);
        }
        let (ox, oy) = (b.min.x as i64 - pad as i64, b.min.y as i64 - pad as i64);
        for (x, y, v) in local.enumerate_pixels() {
            let (tx, ty) = (ox + x as i64, oy + y as i64);
            if v.0[0] > 0 && tx >= 0 && ty >= 0 && (tx as u32) < mask.width() && (ty as u32) < mask.height() {
                let t = mask.get_pixel_mut(tx as u32, ty as u32);
                t.0[0] = accumulate(t.0[0], v.0[0]);
            }
        }
    }
}

#[cfg(feature = "freetype")]
mod ft {
    //! Glyphs through FreeType, as Pillow renders them (FT_LOAD_DEFAULT, FT_RENDER_MODE_NORMAL).
    use std::cell::RefCell;
    use std::collections::HashMap;
    use std::rc::Rc;

    use freetype::face::{KerningMode, LoadFlag};
    use freetype::{Library, RenderMode};
    use image::GrayImage;

    use super::Face;

    struct Cached {
        face: freetype::Face,
        advances: HashMap<char, i64>,
        cboxes: HashMap<char, Option<(i64, i64, i64, i64)>>,
    }

    thread_local! {
        static LIB: Option<Library> = Library::init().ok();
        static FACES: RefCell<HashMap<(usize, u32), Rc<RefCell<Cached>>>> = RefCell::new(HashMap::new());
    }

    fn with_face<R>(face: &Face, size: u32, f: impl FnOnce(&mut Cached) -> R) -> Option<R> {
        let key = (std::sync::Arc::as_ptr(&face.data) as usize, size);
        let cached = FACES.with(|faces| faces.borrow().get(&key).cloned());
        let cached = match cached {
            Some(c) => c,
            None => {
                let ftface = LIB.with(|lib| {
                    let lib = lib.as_ref()?;
                    let f = lib.new_memory_face(face.data.as_ref().clone(), 0).ok()?;
                    f.set_pixel_sizes(0, size).ok()?;
                    Some(f)
                })?;
                let c = Rc::new(RefCell::new(Cached { face: ftface, advances: HashMap::new(), cboxes: HashMap::new() }));
                FACES.with(|faces| {
                    let mut faces = faces.borrow_mut();
                    if faces.len() > 256 {
                        faces.clear();
                    }
                    faces.insert(key, c.clone());
                });
                c
            }
        };
        let mut c = cached.borrow_mut();
        Some(f(&mut c))
    }

    pub fn ascender(face: &Face, size: u32) -> Option<i64> { with_face(face, size, |c| c.face.size_metrics().map(|m| m.ascender as i64)).flatten() }

    pub fn advance(face: &Face, size: u32, ch: char) -> Option<i64> {
        with_face(face, size, |c| {
            if let Some(a) = c.advances.get(&ch) {
                return Some(*a);
            }
            let index = c.face.get_char_index(ch as usize).unwrap_or(0);
            c.face.load_glyph(index, LoadFlag::DEFAULT).ok()?;
            let a = c.face.glyph().metrics().horiAdvance as i64;
            c.advances.insert(ch, a);
            Some(a)
        })
        .flatten()
    }

    pub fn cbox(face: &Face, size: u32, ch: char) -> Option<Option<(i64, i64, i64, i64)>> {
        with_face(face, size, |c| {
            if let Some(b) = c.cboxes.get(&ch) {
                return *b;
            }
            let index = c.face.get_char_index(ch as usize).unwrap_or(0);
            let b = (|| {
                c.face.load_glyph(index, LoadFlag::DEFAULT).ok()?;
                let g = c.face.glyph().get_glyph().ok()?;
                let b = g.get_cbox(freetype::ffi::FT_GLYPH_BBOX_PIXELS);
                Some((b.xMin as i64, b.yMin as i64, b.xMax as i64, b.yMax as i64))
            })();
            c.cboxes.insert(ch, b);
            b
        })
    }

    /// Render one glyph with its pen origin at (gx, baseline) into the mask. False when FreeType is unusable.
    pub fn blit(face: &Face, size: u32, ch: char, stroke: u32, gx: i64, baseline: i64, mask: &mut GrayImage) -> bool {
        let done = with_face(face, size, |c| -> Option<()> {
            let index = c.face.get_char_index(ch as usize).unwrap_or(0);
            let (buffer, width, rows, pitch, left, top);
            if stroke > 0 {
                c.face.load_glyph(index, LoadFlag::NO_BITMAP).ok()?;
                let glyph = c.face.glyph().get_glyph().ok()?;
                let stroker = LIB.with(|lib| lib.as_ref().and_then(|l| l.new_stroker().ok()))?;
                stroker.set((stroke as i64 * 64) as _, freetype::stroker::StrokerLineCap::Round, freetype::stroker::StrokerLineJoin::Round, 0);
                let stroked = glyph.stroke(&stroker).ok()?;
                let bitmap_glyph = stroked.to_bitmap(RenderMode::Normal, None).ok()?;
                let bm = bitmap_glyph.bitmap();
                buffer = bm.buffer().to_vec();
                (width, rows, pitch) = (bm.width(), bm.rows(), bm.pitch());
                (left, top) = (bitmap_glyph.left(), bitmap_glyph.top());
            } else {
                c.face.load_glyph(index, LoadFlag::DEFAULT | LoadFlag::RENDER).ok()?;
                let slot = c.face.glyph();
                let bm = slot.bitmap();
                buffer = bm.buffer().to_vec();
                (width, rows, pitch) = (bm.width(), bm.rows(), bm.pitch());
                (left, top) = (slot.bitmap_left(), slot.bitmap_top());
            }
            let (x0, y0) = (gx + left as i64, baseline - top as i64);
            for row in 0..rows as i64 {
                let ty = y0 + row;
                if ty < 0 || ty >= mask.height() as i64 {
                    continue;
                }
                for col in 0..width as i64 {
                    let tx = x0 + col;
                    if tx < 0 || tx >= mask.width() as i64 {
                        continue;
                    }
                    let v = buffer[(row * pitch.unsigned_abs() as i64 + col) as usize];
                    if v > 0 {
                        let t = mask.get_pixel_mut(tx as u32, ty as u32);
                        t.0[0] = super::accumulate(t.0[0], v);
                    }
                }
            }
            Some(())
        });
        matches!(done, Some(Some(())))
    }

    pub fn kerning(face: &Face, size: u32, a: char, b: char) -> Option<i64> {
        with_face(face, size, |c| {
            if !c.face.has_kerning() {
                return Some(0);
            }
            let ia = c.face.get_char_index(a as usize).unwrap_or(0);
            let ib = c.face.get_char_index(b as usize).unwrap_or(0);
            if ia == 0 || ib == 0 {
                return Some(0);
            }
            Some(c.face.get_kerning(ia, ib, KerningMode::KerningDefault).map(|v| v.x as i64).unwrap_or(0))
        })
        .flatten()
    }
}

/// Grey-scale dilation with a disc (stroke outline of the glyph coverage).
pub fn dilate(mask: &GrayImage, radius: u32) -> GrayImage {
    let r = radius as i32;
    let offsets: Vec<(i32, i32)> = (-r..=r).flat_map(|dy| (-r..=r).map(move |dx| (dx, dy))).filter(|(dx, dy)| dx * dx + dy * dy <= r * r + r).collect();
    let (w, h) = (mask.width() as i32, mask.height() as i32);
    GrayImage::from_fn(mask.width(), mask.height(), |x, y| {
        let mut m = 0u8;
        for (dx, dy) in &offsets {
            let (sx, sy) = (x as i32 + dx, y as i32 + dy);
            if sx >= 0 && sy >= 0 && sx < w && sy < h {
                m = m.max(mask.get_pixel(sx as u32, sy as u32).0[0]);
                if m == 255 {
                    break;
                }
            }
        }
        Luma([m])
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn advances_like_pillow() {
        let (_, bold) = bundled_inter();
        let t = PilText::new(&bold, 19);
        let got: Vec<f32> = "PHANTOM / MATRIX".chars().map(|c| t.char_length(c)).collect();
        assert_eq!(got, vec![12., 14., 14., 14., 13., 15., 18., 5., 7., 5., 18., 14., 13., 12., 5., 14.]);
        let t24 = PilText::new(&bold, 24);
        assert_eq!(t24.ascender(), 24.0);
        assert_eq!(t24.length("PHANTOM / MATRIX"), 245.0);
        let b = t24.bbox("M");
        assert_eq!((b.1, b.3), (7.0, 24.0));
    }
}
