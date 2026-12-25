//! Transport-independent renderer for data-driven sensor themes (`sensor_theme_renderer.py`).
//!
//! Produces an RGBA canvas (or an RGB-equivalent opaque image) for a theme and current sensor values with
//! the same layout, caches and composition order as the Python renderer.

use std::collections::{HashMap, VecDeque};
use std::path::{Path, PathBuf};
use std::time::Instant;

use chrono::{DateTime, Local, TimeZone};
use image::{GrayImage, Rgba, RgbaImage};

use crate::media::{file_stamp, fit_media_frame, media_path, poster_frame, resource_path};
use crate::pil::{self, Rgba8, parse_color};
use crate::py::{pyround, round_half_even};
use crate::sensor::{ResolvedSensor, SensorScalar, SensorSource, format_sensor_value};
use crate::text::{FontKey, FontLibrary, PilText};
use crate::theme::{SensorTheme, ThemeElement, display_preset, media_background_kind};

/// Decode any supported still image (first frame for GIF/WebP animations) as RGBA.
pub fn load_rgba(path: &Path) -> Option<RgbaImage> {
    let reader = image::ImageReader::open(path).ok()?.with_guessed_format().ok()?;
    reader.decode().ok().map(|i| i.to_rgba8())
}

/// History samples for a graph: either bare values or (timestamp, value) pairs.
#[derive(Debug, Clone, PartialEq)]
pub enum HistorySample {
    Value(f64),
    Timed(f64, f64),
}

pub type History = HashMap<String, Vec<HistorySample>>;

/// How the output is shaped.
#[derive(Debug, Clone, Default)]
pub struct RenderOptions<'a> {
    pub asset_root: Option<&'a Path>,
    /// Final size (None = the theme canvas).
    pub output_size: Option<(u32, u32)>,
    /// contain / cover / stretch (None = the theme canvas scale mode).
    pub scale_mode: Option<&'a str>,
    /// Wall clock for clocks, dates and animations (None = now).
    pub now: Option<DateTime<Local>>,
    /// Keep the canvas transparent (sensor overlay over media); otherwise the result is opaque.
    pub transparent_background: bool,
}

/// Fixed-size LRU over (key -> value) used for the renderer caches.
/// Bytes a cached value holds (entry-count limits alone let 128 full-canvas layers or 32 decoded
/// photos reach gigabytes; Python had no byte cap, ONI now bounds both).
trait Weight {
    fn weight(&self) -> usize;
}

impl Weight for RgbaImage {
    fn weight(&self) -> usize { self.as_raw().len() }
}

struct Lru<K, V> {
    map: HashMap<K, V>,
    order: VecDeque<K>,
    limit: usize,
    max_bytes: usize,
    bytes: usize,
}

impl<K: std::hash::Hash + Eq + Clone, V: Weight> Lru<K, V> {
    fn new(limit: usize, max_bytes: usize) -> Self { Self { map: HashMap::new(), order: VecDeque::new(), limit, max_bytes, bytes: 0 } }
    fn get(&mut self, k: &K) -> Option<&V> {
        if self.map.contains_key(k) {
            if let Some(i) = self.order.iter().position(|x| x == k) {
                let key = self.order.remove(i).unwrap();
                self.order.push_back(key);
            }
        }
        self.map.get(k)
    }
    fn insert(&mut self, k: K, v: V) {
        self.bytes += v.weight();
        match self.map.insert(k.clone(), v) {
            None => self.order.push_back(k),
            Some(old) => self.bytes -= old.weight(),
        }
        // keep at least the newest entry even when it alone exceeds the byte budget
        while self.order.len() > self.limit || (self.bytes > self.max_bytes && self.order.len() > 1) {
            if let Some(old) = self.order.pop_front()
                && let Some(v) = self.map.remove(&old) {
                    self.bytes -= v.weight();
                }
        }
    }
    fn len(&self) -> usize { self.map.len() }
    #[cfg(test)]
    fn bytes(&self) -> usize { self.bytes }
}

pub const STATIC_LAYER_BUDGET_BYTES: usize = 96 * 1024 * 1024;
pub const IMAGE_CACHE_BUDGET_BYTES: usize = 128 * 1024 * 1024;

/// Renderer diagnostics (`diagnostics()`).
#[derive(Debug, Clone, Default, PartialEq)]
pub struct RenderDiagnostics {
    pub renders: u64,
    pub mean_render_ms: f64,
    pub max_render_ms: f64,
    pub image_cache_entries: usize,
    pub background_cache_hits: u64,
    pub image_cache_hits: u64,
    pub static_layer_entries: usize,
    pub static_layer_hits: u64,
    pub static_prefix_hits: u64,
}

pub struct SensorThemeRenderer {
    pub fonts: FontLibrary,
    /// Anti-alias shapes (the Python renderer draws aliased Pillow shapes; true gives smoother edges).
    pub antialias_shapes: bool,
    /// Glyph coverage curve (FreeType's hinted rasterization draws slightly heavier edges than an unhinted one).
    pub text_gamma: f32,
    image_cache: Lru<(PathBuf, u128, u64), RgbaImage>,
    background_cache: Option<(String, RgbaImage)>,
    smooth_values: HashMap<String, (f64, f64, f64)>,
    render_times_ms: VecDeque<f64>,
    static_layers: Lru<String, RgbaImage>,
    prefix_cache: Option<(String, RgbaImage)>,
    pub background_cache_hits: u64,
    pub image_cache_hits: u64,
    pub static_layer_hits: u64,
    pub static_prefix_hits: u64,
    pub render_count: u64,
}

impl Default for SensorThemeRenderer {
    fn default() -> Self { Self::new(FontLibrary::new()) }
}

const TIME_OR_HISTORY_TYPES: [&str; 6] = ["line_graph", "area_graph", "clock", "date", "fps", "frametime"];
const DYNAMIC_TYPES: [&str; 8] = ["line_graph", "area_graph", "clock", "date", "fps", "frametime", "image", "icon"];

impl SensorThemeRenderer {
    pub fn new(fonts: FontLibrary) -> Self {
        Self {
            fonts, antialias_shapes: false, text_gamma: std::env::var("ONI_TEXT_GAMMA").ok().and_then(|v| v.parse().ok()).unwrap_or(1.0), image_cache: Lru::new(32, IMAGE_CACHE_BUDGET_BYTES), background_cache: None, smooth_values: HashMap::new(),
            render_times_ms: VecDeque::with_capacity(240), static_layers: Lru::new(128, STATIC_LAYER_BUDGET_BYTES), prefix_cache: None,
            background_cache_hits: 0, image_cache_hits: 0, static_layer_hits: 0, static_prefix_hits: 0, render_count: 0,
        }
    }

    pub fn diagnostics(&self) -> RenderDiagnostics {
        let n = self.render_times_ms.len() as f64;
        RenderDiagnostics {
            renders: self.render_count,
            mean_render_ms: if n > 0.0 { self.render_times_ms.iter().sum::<f64>() / n } else { 0.0 },
            max_render_ms: self.render_times_ms.iter().cloned().fold(0.0, f64::max),
            image_cache_entries: self.image_cache.len(),
            background_cache_hits: self.background_cache_hits,
            image_cache_hits: self.image_cache_hits,
            static_layer_entries: self.static_layers.len(),
            static_layer_hits: self.static_layer_hits,
            static_prefix_hits: self.static_prefix_hits,
        }
    }

    /// Render a theme. The result is RGBA; with `transparent_background == false` every pixel is opaque
    /// (exactly what the Python `convert("RGB")` would produce).
    pub fn render(&mut self, theme: &SensorTheme, values: &dyn SensorSource, history: &History, opts: &RenderOptions) -> RgbaImage {
        let started = Instant::now();
        self.render_count += 1;
        let now = opts.now.unwrap_or_else(Local::now);
        let mut canvas = self.cached_background(theme, opts.asset_root, opts.transparent_background);
        let ordered: Vec<&ThemeElement> = theme.ordered_elements().into_iter().filter(|e| e.visible).collect();
        let run = ordered.iter().take_while(|e| prefix_static(e)).count();
        let mut prefix_key = None;
        let mut start = 0;
        let area = theme.canvas.width as f64 * theme.canvas.height as f64;
        if run > 0 && ordered[..run].iter().any(|e| e.width * e.height >= 0.25 * area) {
            let bg_key = self.background_cache.as_ref().map(|b| b.0.clone()).unwrap_or_default();
            let key = format!("{bg_key}\u{0}{}", ordered[..run].iter().map(|e| element_key(e, opts.asset_root)).collect::<Vec<_>>().join("\u{1}"));
            if let Some((k, img)) = &self.prefix_cache {
                if *k == key {
                    canvas = img.clone();
                    start = run;
                    self.static_prefix_hits += 1;
                }
            }
            prefix_key = Some(key);
        }
        for (index, element) in ordered.iter().enumerate().skip(start) {
            let static_key = static_key(element, opts.asset_root);
            let cached = static_key.as_ref().and_then(|k| self.static_layers.get(k).cloned());
            let mut layer = if let Some(layer) = cached {
                self.static_layer_hits += 1;
                layer
            } else {
                let sensor = if element.sensor_binding.is_empty() { ResolvedSensor::missing("") } else { values.resolve(&element.sensor_binding) };
                let layer = self.element_layer(element, sensor, history, opts.asset_root, now);
                if let Some(k) = static_key {
                    self.static_layers.insert(k, layer.clone());
                }
                layer
            };
            let mut opacity = element.opacity;
            if matches!(element.animation.as_str(), "fade" | "pulse") {
                let ts = now.timestamp_micros() as f64 / 1e6;
                let phase = ts.rem_euclid(element.animation_duration) / element.animation_duration;
                let wave = (1.0 - (phase * std::f64::consts::TAU).cos()) / 2.0;
                let floor = if element.animation == "fade" { 0.25 } else { 0.65 };
                opacity *= floor + (1.0 - floor) * wave;
            }
            if opacity < 1.0 {
                pil::scale_alpha(&mut layer, opacity);
            }
            if element.rotation % 360.0 != 0.0 {
                layer = pil::rotate_expand(&layer, element.rotation);
            }
            let x = pyround(element.x + (element.width - layer.width() as f64) / 2.0);
            let y = pyround(element.y + (element.height - layer.height() as f64) / 2.0);
            pil::alpha_composite(&mut canvas, &layer, x, y);
            if let Some(key) = &prefix_key {
                if index + 1 == run {
                    self.prefix_cache = Some((key.clone(), canvas.clone()));
                }
            }
        }
        let result = match opts.output_size {
            None => canvas,
            Some(size) => scale(&canvas, size, opts.scale_mode.unwrap_or(&theme.canvas.scale_mode)),
        };
        let result = if opts.transparent_background { result } else { flatten(result) };
        if self.render_times_ms.len() == 240 {
            self.render_times_ms.pop_front();
        }
        self.render_times_ms.push_back(started.elapsed().as_secs_f64() * 1000.0);
        result
    }

    /// Render for a display preset (e.g. "0416:5408").
    pub fn render_for_display(&mut self, theme: &SensorTheme, values: &dyn SensorSource, history: &History, display: &str, asset_root: Option<&Path>, transparent: bool) -> Option<RgbaImage> {
        let size = display_preset(display)?;
        Some(self.render(theme, values, history, &RenderOptions { asset_root, output_size: Some(size), scale_mode: None, now: None, transparent_background: transparent }))
    }

    /// Gallery thumbnail (contain into 480x120 by default).
    pub fn thumbnail(&mut self, theme: &SensorTheme, values: &dyn SensorSource, asset_root: Option<&Path>, size: (u32, u32)) -> RgbaImage {
        self.render(theme, values, &History::new(), &RenderOptions { asset_root, output_size: Some(size), scale_mode: Some("contain"), now: None, transparent_background: false })
    }

    fn cached_background(&mut self, theme: &SensorTheme, asset_root: Option<&Path>, transparent: bool) -> RgbaImage {
        let path = if !theme.background_asset.is_empty() { asset_root.map(|r| resource_path(r, &theme.background_asset)) } else { None };
        let stamp = path.as_deref().and_then(file_stamp);
        let media = media_path(theme, asset_root);
        let media_stamp = media.as_deref().and_then(file_stamp);
        let key = format!("{:?}", (theme.canvas.width, theme.canvas.height, &theme.background_color, &theme.background_gradient, &theme.background_asset, &theme.background_fit, theme.background_opacity.to_bits(), transparent, stamp, &theme.background_media, media_stamp));
        if let Some((k, img)) = &self.background_cache {
            if *k == key {
                self.background_cache_hits += 1;
                return img.clone();
            }
        }
        let (w, h) = (theme.canvas.width, theme.canvas.height);
        let mut canvas = RgbaImage::from_pixel(w, h, Rgba(if transparent { [0, 0, 0, 0] } else { parse_color(&theme.background_color) }));
        if !theme.background_gradient.is_empty() && !transparent {
            let stops: Vec<Rgba8> = theme.background_gradient.iter().map(|c| parse_color(c)).collect();
            pil::alpha_composite(&mut canvas, &pil::gradient((w, h), &stops), 0, 0);
        }
        if media_stamp.is_some() && !transparent {
            if let Some(media) = &media {
                if let Some(poster) = poster_frame(media) {
                    let fitted = fit_media_frame(&poster, (w, h), &theme.background_fit, media_background_kind(&media.to_string_lossy()));
                    let fitted = image::DynamicImage::ImageRgb8(fitted).to_rgba8();
                    pil::alpha_composite(&mut canvas, &fitted, 0, 0);
                }
            }
        }
        if let Some(path) = &path {
            if !transparent || !theme.background_media.is_empty() {
                if let Some(source) = load_rgba(path) {
                    let mut background = background_layer(&source, (w, h), &theme.background_fit);
                    if theme.background_opacity < 1.0 {
                        pil::scale_alpha(&mut background, theme.background_opacity);
                    }
                    pil::alpha_composite(&mut canvas, &background, 0, 0);
                }
            }
        }
        self.background_cache = Some((key, canvas.clone()));
        canvas
    }

    fn element_layer(&mut self, element: &ThemeElement, mut sensor: ResolvedSensor, history: &History, asset_root: Option<&Path>, now: DateTime<Local>) -> RgbaImage {
        let size = ((pyround(element.width).max(1)) as u32, (pyround(element.height).max(1)) as u32);
        let mut layer = RgbaImage::new(size.0, size.1);
        if element.animation == "smooth" {
            sensor = self.smooth_sensor(element, sensor, now);
        }
        let aa = self.antialias_shapes;
        let radius = pyround(element.corner_radius.min(size.0.min(size.1) as f64 / 2.0)).max(0) as f32;
        let full_box = (0.0, 0.0, size.0 as f32 - 1.0, size.1 as f32 - 1.0);
        if element.background_color != "transparent" && !element.background_color.is_empty() {
            pil::rounded_rectangle(&mut layer, full_box, radius, parse_color(&element.background_color), aa);
        }
        if !element.fill_gradient.is_empty() {
            let stops: Vec<Rgba8> = element.fill_gradient.iter().map(|c| parse_color(c)).collect();
            let mut gradient = pil::gradient(size, &stops);
            if radius > 0.0 {
                let mut mask_img = RgbaImage::new(size.0, size.1);
                pil::rounded_rectangle(&mut mask_img, full_box, radius, [255, 255, 255, 255], aa);
                let mask = pil::alpha_channel(&mask_img);
                let alpha = pil::multiply_masks(&pil::alpha_channel(&gradient), &mask);
                for (p, a) in gradient.pixels_mut().zip(alpha.pixels()) {
                    p.0[3] = a.0[0];
                }
            }
            pil::alpha_composite(&mut layer, &gradient, 0, 0);
        }
        match element.r#type.as_str() {
            "text" | "sensor_value" | "sensor_label" | "sensor_label_value" | "value_unit" | "clock" | "date" | "fps" | "frametime" => {
                let text = match element.r#type.as_str() {
                    "text" => element.text.clone(),
                    "sensor_label" => first_nonempty(&[&element.text, &sensor.label, &element.sensor_binding]),
                    "sensor_value" | "value_unit" | "fps" | "frametime" => format_sensor_value(element, &sensor),
                    "sensor_label_value" => format!("{}  {}", first_nonempty(&[&element.text, &sensor.label, &element.sensor_binding]), format_sensor_value(element, &sensor)),
                    "clock" => strftime(&now, &element.time_format),
                    _ => strftime(&now, &element.date_format),
                };
                self.draw_text(&mut layer, element, &text, asset_root);
            }
            "progress_bar" | "progress_indicator" | "horizontal_bar" | "vertical_bar" => draw_bar(&mut layer, element, &sensor, aa),
            "ring_gauge" | "arc_gauge" => draw_gauge(&mut layer, element, &sensor, aa),
            "line_graph" | "area_graph" => draw_graph(&mut layer, element, &sensor, history, aa),
            "image" | "icon" => self.draw_image(&mut layer, element, asset_root),
            _ => {}
        }
        if element.border_width > 0.0 && element.border_color != "transparent" && !element.border_color.is_empty() {
            let width = pyround(element.border_width).max(1) as f32;
            pil::rounded_rectangle_outline(&mut layer, full_box, radius, parse_color(&element.border_color), width, aa);
        }
        effects(layer, element)
    }

    fn smooth_sensor(&mut self, element: &ThemeElement, sensor: ResolvedSensor, now: DateTime<Local>) -> ResolvedSensor {
        if !sensor.available {
            self.smooth_values.remove(&element.id);
            return sensor;
        }
        let Some(target) = sensor.value.as_ref().and_then(SensorScalar::as_f64) else { return sensor };
        let timestamp = now.timestamp_micros() as f64 / 1e6;
        let Some(&(start_value, previous_target, started)) = self.smooth_values.get(&element.id) else {
            self.smooth_values.insert(element.id.clone(), (target, target, timestamp));
            return sensor;
        };
        let progress = ((timestamp - started) / element.animation_duration).clamp(0.0, 1.0);
        let current = start_value + (previous_target - start_value) * (progress * progress * (3.0 - 2.0 * progress));
        let mut value = current;
        if target != previous_target {
            self.smooth_values.insert(element.id.clone(), (current, target, timestamp));
        } else if progress >= 1.0 {
            self.smooth_values.insert(element.id.clone(), (target, target, timestamp));
            value = target;
        }
        ResolvedSensor { binding: sensor.binding, value: Some(SensorScalar::Float(value)), unit: sensor.unit, label: sensor.label, available: true }
    }

    fn font_key(&self, element: &ThemeElement, asset_root: Option<&Path>) -> FontKey {
        let file = if !element.font_file.is_empty() { asset_root.map(|r| resource_path(r, &element.font_file)) } else { None };
        FontKey { file, family: if element.font_family.is_empty() { "Segoe UI".into() } else { element.font_family.clone() }, bold: element.font_weight >= 600, italic: element.italic }
    }

    fn draw_text(&mut self, layer: &mut RgbaImage, element: &ThemeElement, text: &str, asset_root: Option<&Path>) {
        let face = self.fonts.face(&self.font_key(element, asset_root));
        let mut size = pyround(element.font_size).max(1) as u32;
        let spacing = element.letter_spacing as f32;
        let (lw, lh) = (layer.width() as f32, layer.height() as f32);
        let padding = (element.padding as f32).min(lw / 2.0).min(lh / 2.0);
        let available_width = (lw - 2.0 * padding).max(1.0);
        let available_height = (lh - 2.0 * padding).max(1.0);
        let count = text.chars().count();
        let spaced = |font: &PilText, t: &str, n: usize| font.length(t) + (n.saturating_sub(1)) as f32 * spacing;
        // Shrink only when required, keeping existing typography for values that already fit.
        while size > 9 {
            let font = PilText::new(&face, size);
            let measured = spaced(&font, text, count);
            let b = font.bbox(if text.is_empty() { " " } else { text });
            if measured <= available_width && b.3 - b.1 <= available_height {
                break;
            }
            size -= 1;
        }
        let font = PilText::new(&face, size).with_gamma(self.text_gamma);
        let mut text: String = text.to_string();
        if !text.is_empty() && spaced(&font, &text, count) > available_width {
            let mut chars: Vec<char> = text.chars().collect();
            while chars.len() > 1 {
                let candidate: String = chars.iter().collect::<String>() + "…";
                if font.length(&candidate) + chars.len() as f32 * spacing <= available_width {
                    break;
                }
                chars.pop();
            }
            text = chars.iter().collect::<String>().trim_end().to_string() + "…";
        }
        let widths: Vec<f32> = text.chars().map(|c| font.char_length(c)).collect();
        let text_width = if spacing != 0.0 { widths.iter().sum::<f32>() + (widths.len().saturating_sub(1)) as f32 * spacing } else { font.length(&text) };
        let b = font.bbox(if text.is_empty() { " " } else { &text });
        let text_height = b.3 - b.1;
        let x = match element.alignment.as_str() {
            "left" => padding,
            "center" => (lw - text_width) / 2.0,
            _ => lw - text_width - padding,
        };
        let y = match element.vertical_alignment.as_str() {
            "top" => padding - b.1,
            "middle" => (lh - text_height) / 2.0 - b.1,
            _ => lh - text_height - padding - b.1,
        };
        let fill = parse_color(&element.text_color);
        let stroke = pyround(element.text_outline_width).max(0) as u32;
        let stroke_fill = parse_color(&element.text_outline_color);
        let mut draw = |s: &str, ox: f32| {
            // Pillow pastes at the integer part and renders the fraction inside the glyph bitmap
            if stroke > 0 {
                let m = font.mask(s, ox, y, layer.width(), layer.height(), stroke);
                pil::paint_text_mask(layer, &m, 0, 0, stroke_fill);
            }
            let m = font.mask(s, ox, y, layer.width(), layer.height(), 0);
            pil::paint_text_mask(layer, &m, 0, 0, fill);
        };
        if spacing != 0.0 {
            let mut cursor = x;
            for (c, w) in text.chars().zip(widths) {
                draw(&c.to_string(), cursor);
                cursor += w + spacing;
            }
        } else {
            draw(&text, x);
        }
    }

    fn draw_image(&mut self, layer: &mut RgbaImage, element: &ThemeElement, asset_root: Option<&Path>) {
        let Some(root) = asset_root else { return };
        let path = resource_path(root, &element.asset);
        let Some((mtime, len)) = file_stamp(&path) else {
            let ink = parse_color(&element.critical_color);
            let (w, h) = (layer.width() as f64 - 1.0, layer.height() as f64 - 1.0);
            pil::polyline(layer, &[(0.0, 0.0), (w, h)], ink, 2.0, false);
            pil::polyline(layer, &[(w, 0.0), (0.0, h)], ink, 2.0, false);
            return;
        };
        let key = (path.clone(), mtime, len);
        let image = if let Some(img) = self.image_cache.get(&key) {
            self.image_cache_hits += 1;
            img.clone()
        } else {
            let Some(img) = load_rgba(&path) else { return };
            self.image_cache.insert(key, img.clone());
            img
        };
        let size = layer.dimensions();
        let placed = match element.image_fit.as_str() {
            "stretch" => pil::resize_lanczos(&image, size.0, size.1, None),
            "cover" => pil::fit_cover(&image, size),
            "crop" => {
                let c = &element.crop;
                let (iw, ih) = (image.width() as f64, image.height() as f64);
                let b = (round_half_even(c[0] * iw), round_half_even(c[1] * ih), round_half_even(c[2] * iw), round_half_even(c[3] * ih));
                pil::resize_lanczos(&image, size.0, size.1, Some(b))
            }
            _ => pil::thumbnail(&image, size),
        };
        let x = (size.0 as i64 - placed.width() as i64).div_euclid(2);
        let y = (size.1 as i64 - placed.height() as i64).div_euclid(2);
        pil::alpha_composite(layer, &placed, x, y);
    }
}

fn first_nonempty(values: &[&String]) -> String { values.iter().find(|v| !v.is_empty()).map(|v| (*v).clone()).unwrap_or_default() }

fn prefix_static(e: &ThemeElement) -> bool { e.sensor_binding.is_empty() && e.animation == "none" && !TIME_OR_HISTORY_TYPES.contains(&e.r#type.as_str()) }

fn stamp_string(root: Option<&Path>, member: &str) -> String {
    if member.is_empty() {
        return "None".into();
    }
    format!("{:?}", root.map(|r| resource_path(r, member)).as_deref().and_then(file_stamp))
}

fn element_key(e: &ThemeElement, root: Option<&Path>) -> String {
    format!("{}|{}|{}", crate::theme::python_json_signature(&e.to_value()), stamp_string(root, &e.asset), stamp_string(root, &e.font_file))
}

fn static_key(e: &ThemeElement, root: Option<&Path>) -> Option<String> {
    if !e.sensor_binding.is_empty() || e.animation != "none" || DYNAMIC_TYPES.contains(&e.r#type.as_str()) {
        return None;
    }
    Some(format!("{}|{:?}|{}", crate::theme::python_json_signature(&e.to_value()), root, stamp_string(root, &e.font_file)))
}

/// Opaque result: the Python renderer converts RGBA -> RGB (alpha dropped, colour kept).
pub fn flatten(mut img: RgbaImage) -> RgbaImage {
    for p in img.pixels_mut() {
        p.0[3] = 255;
    }
    img
}

/// `_scale`: fit the canvas to the output size (stretch / cover / contain with a transparent letterbox).
pub fn scale(source: &RgbaImage, size: (u32, u32), mode: &str) -> RgbaImage {
    let (w, h) = (size.0.max(1), size.1.max(1));
    if source.dimensions() == (w, h) && mode != "cover" && mode != "contain" {
        return source.clone();
    }
    if mode == "stretch" {
        return pil::resize_lanczos(source, w, h, None);
    }
    let (sw, sh) = (source.width() as f64, source.height() as f64);
    let ratio = if mode == "cover" { (w as f64 / sw).max(h as f64 / sh) } else { (w as f64 / sw).min(h as f64 / sh) };
    let (nw, nh) = (pyround(sw * ratio).max(1) as u32, pyround(sh * ratio).max(1) as u32);
    let resized = if (nw, nh) == source.dimensions() { source.clone() } else { pil::resize_lanczos(source, nw, nh, None) };
    if mode == "cover" {
        let (left, top) = ((nw - w) / 2, (nh - h) / 2);
        return image::imageops::crop_imm(&resized, left, top, w, h).to_image();
    }
    let mut out = RgbaImage::new(w, h);
    pil::alpha_composite(&mut out, &resized, ((w as i64 - nw as i64).div_euclid(2)) as i64, ((h as i64 - nh as i64).div_euclid(2)) as i64);
    out
}

/// `_background_layer`.
pub fn background_layer(source: &RgbaImage, size: (u32, u32), mode: &str) -> RgbaImage {
    let (w, h) = size;
    match mode {
        "stretch" => pil::resize_lanczos(source, w, h, None),
        "center" | "native" => {
            let mut out = RgbaImage::new(w, h);
            pil::alpha_composite(&mut out, source, (w as i64 - source.width() as i64).div_euclid(2), (h as i64 - source.height() as i64).div_euclid(2));
            out
        }
        _ => scale(source, size, if mode == "cover" { "cover" } else { "contain" }),
    }
}

fn ratio(element: &ThemeElement, sensor: &ResolvedSensor) -> f64 {
    if !sensor.available {
        return 0.0;
    }
    match sensor.value.as_ref().and_then(SensorScalar::as_f64) {
        Some(v) => ((v - element.minimum) / (element.maximum - element.minimum)).clamp(0.0, 1.0),
        None => 0.0,
    }
}

fn value_color(element: &ThemeElement, sensor: &ResolvedSensor) -> Rgba8 {
    let Some(value) = sensor.value.as_ref().and_then(SensorScalar::as_f64) else { return parse_color(&element.value_color) };
    if element.critical_threshold.is_some_and(|t| value >= t) {
        return parse_color(&element.critical_color);
    }
    if element.warning_threshold.is_some_and(|t| value >= t) {
        return parse_color(&element.warning_color);
    }
    parse_color(&element.value_color)
}

fn draw_bar(layer: &mut RgbaImage, element: &ThemeElement, sensor: &ResolvedSensor, aa: bool) {
    let (width, height) = (layer.width() as f64, layer.height() as f64);
    let r = ratio(element, sensor);
    let radius = pyround(element.corner_radius.min(width.min(height) / 2.0)).max(0) as f32;
    pil::rounded_rectangle(layer, (0.0, 0.0, width as f32 - 1.0, height as f32 - 1.0), radius, parse_color(&element.track_color), aa);
    let color = value_color(element, sensor);
    let direction = element.direction.as_str();
    let vertical = element.r#type == "vertical_bar" || matches!(direction, "bottom_to_top" | "top_to_bottom");
    let (amount, b) = if vertical {
        let amount = pyround(height * r) as f64;
        (amount, if direction != "top_to_bottom" { (0.0, height - amount, width - 1.0, height - 1.0) } else { (0.0, 0.0, width - 1.0, (amount - 1.0).max(0.0)) })
    } else {
        let amount = pyround(width * r) as f64;
        (amount, if direction == "right_to_left" { (width - amount, 0.0, width - 1.0, height - 1.0) } else { (0.0, 0.0, (amount - 1.0).max(0.0), height - 1.0) })
    };
    if amount > 0.0 {
        pil::rounded_rectangle(layer, (b.0 as f32, b.1 as f32, b.2 as f32, b.3 as f32), radius, color, aa);
    }
}

fn draw_gauge(layer: &mut RgbaImage, element: &ThemeElement, sensor: &ResolvedSensor, aa: bool) {
    let (width, height) = (layer.width() as f64, layer.height() as f64);
    let inset = (element.thickness / 2.0).ceil().max(1.0);
    let b = (inset, inset, width - inset - 1.0, height - inset - 1.0);
    if b.2 <= b.0 || b.3 <= b.1 {
        return;
    }
    let (start, mut end) = (element.start_angle, element.end_angle);
    let mut sweep = end - start;
    let r = ratio(element, sensor);
    if element.r#type == "ring_gauge" && (sweep.abs() - 270.0).abs() <= 1e-9 * 270f64.max(sweep.abs()) {
        end = start + 360.0;
        sweep = 360.0;
    }
    let thickness = pyround(element.thickness).max(1) as f32;
    let bf = (b.0 as f32, b.1 as f32, b.2 as f32, b.3 as f32);
    pil::arc(layer, bf, start, end, parse_color(&element.track_color), thickness, aa);
    let color = value_color(element, sensor);
    if element.direction == "counterclockwise" {
        pil::arc(layer, bf, start - sweep * r, start, color, thickness, aa);
    } else {
        pil::arc(layer, bf, start, start + sweep * r, color, thickness, aa);
    }
}

fn history_values(raw: &[HistorySample], duration: f64) -> Vec<f64> {
    let mut values = Vec::new();
    let mut timestamps = Vec::new();
    for item in raw {
        match item {
            HistorySample::Timed(t, v) => {
                timestamps.push(*t);
                values.push(*v);
            }
            HistorySample::Value(v) => values.push(*v),
        }
    }
    if !timestamps.is_empty() && timestamps.len() == values.len() {
        let cutoff = timestamps[timestamps.len() - 1] - duration;
        return timestamps.iter().zip(values).filter(|(t, _)| **t >= cutoff).map(|(_, v)| v).collect();
    }
    values
}

fn draw_graph(layer: &mut RgbaImage, element: &ThemeElement, sensor: &ResolvedSensor, history: &History, aa: bool) {
    let mut points = history_values(history.get(&element.sensor_binding).map(Vec::as_slice).unwrap_or(&[]), element.history_duration);
    if points.is_empty() && sensor.available {
        if let Some(v) = sensor.value.as_ref().and_then(SensorScalar::as_f64) {
            points = vec![v];
        }
    }
    // Non-finite readings (a sensor glitch) cannot be placed; Pillow would raise on them.
    points.retain(|v| v.is_finite());
    if element.smoothing && points.len() > 2 {
        points = (0..points.len()).map(|i| {
            let window = &points[i.saturating_sub(2)..=i];
            window.iter().sum::<f64>() / window.len() as f64
        }).collect();
    }
    if points.len() < 2 {
        return;
    }
    let (mut minimum, mut maximum) = if element.automatic_scale {
        (points.iter().cloned().fold(f64::MAX, f64::min), points.iter().cloned().fold(f64::MIN, f64::max))
    } else {
        (element.scale_min, element.scale_max)
    };
    if (minimum - maximum).abs() <= 1e-9 * minimum.abs().max(maximum.abs()) {
        minimum -= 1.0;
        maximum += 1.0;
    }
    let (width, height) = (layer.width() as f64, layer.height() as f64);
    let n = points.len() as f64;
    // Readings far outside a fixed scale are held within 64 graph heights of the plot: the visible
    // part of such a spike is a near-vertical line either way, and the rasterisers stay bounded.
    let band = 64.0 * height.max(1.0);
    let coordinates: Vec<(f64, f64)> = points.iter().enumerate().map(|(i, v)| (i as f64 * (width - 1.0) / (n - 1.0), ((height - 1.0) - (v - minimum) / (maximum - minimum) * (height - 1.0)).clamp(-band, height + band))).collect();
    if element.fill {
        let mut poly = vec![(coordinates[0].0, height - 1.0)];
        poly.extend(coordinates.iter().cloned());
        poly.push((coordinates[coordinates.len() - 1].0, height - 1.0));
        pil::polygon(layer, &poly, parse_color(&element.fill_color), aa);
    }
    pil::polyline(layer, &coordinates, value_color(element, sensor), pyround(element.line_width).max(1) as f32, aa);
}

fn effects(layer: RgbaImage, element: &ThemeElement) -> RgbaImage {
    if !element.shadow && !element.glow {
        return layer;
    }
    let mut result = RgbaImage::new(layer.width(), layer.height());
    let alpha = pil::alpha_channel(&layer);
    if element.glow {
        let blurred = pil::gaussian_blur(&alpha, element.glow_strength.max(0.1) as f32);
        let c = parse_color(&element.glow_color);
        let glow = pil::colored_with_alpha(c, &pil::multiply_alpha(c[3], &blurred));
        pil::alpha_composite(&mut result, &glow, 0, 0);
    }
    if element.shadow {
        let blurred = pil::gaussian_blur(&alpha, element.shadow_blur.max(0.1) as f32);
        let c = parse_color(&element.shadow_color);
        let shadow = pil::colored_with_alpha(c, &pil::multiply_alpha(c[3], &blurred));
        pil::alpha_composite(&mut result, &shadow, pyround(element.shadow_offset_x), pyround(element.shadow_offset_y));
    }
    pil::alpha_composite(&mut result, &layer, 0, 0);
    result
}

/// Python `datetime.strftime` for the directives themes use (English names, like the C locale).
pub fn strftime<Tz: TimeZone>(now: &DateTime<Tz>, format: &str) -> String
where
    Tz::Offset: std::fmt::Display,
{
    // chrono's directives match C strftime for %H %M %S %I %p %A %a %B %b %d %m %Y %y %j %e;
    // %-d / %-m style padding modifiers are platform extensions Python passes through on Windows as-is.
    let mut out = String::new();
    let mut chars = format.chars().peekable();
    while let Some(c) = chars.next() {
        if c != '%' {
            out.push(c);
            continue;
        }
        match chars.next() {
            Some(d @ ('H' | 'M' | 'S' | 'I' | 'p' | 'A' | 'a' | 'B' | 'b' | 'd' | 'm' | 'Y' | 'y' | 'j' | 'f' | 'Z' | 'z' | 'w' | 'U' | 'W' | 'c' | 'x' | 'X')) => {
                out.push_str(&now.format(&format!("%{d}")).to_string());
            }
            Some('%') => out.push('%'),
            Some(other) => {
                out.push('%');
                out.push(other);
            }
            None => out.push('%'),
        }
    }
    out
}

/// A grey mask filled with one value (helper for callers building overlays).
pub fn solid_mask(w: u32, h: u32, v: u8) -> GrayImage { GrayImage::from_pixel(w, h, image::Luma([v])) }

#[cfg(test)]
mod cache_tests {
    use super::*;

    #[test]
    fn layer_cache_is_bounded_by_bytes_and_entries() {
        let mut lru: Lru<u32, RgbaImage> = Lru::new(128, 10 * 1920 * 462 * 4);
        for i in 0..40 {
            lru.insert(i, RgbaImage::new(1920, 462));
        }
        assert_eq!(lru.len(), 10);
        assert!(lru.bytes() <= 10 * 1920 * 462 * 4);
        assert!(lru.get(&39).is_some() && lru.get(&0).is_none());
        // replacing an entry keeps the byte count exact
        lru.insert(39, RgbaImage::new(10, 10));
        assert_eq!(lru.bytes(), 9 * 1920 * 462 * 4 + 400);
        // a single oversized entry is still cached (newest kept)
        let mut small: Lru<u32, RgbaImage> = Lru::new(4, 100);
        small.insert(1, RgbaImage::new(100, 100));
        assert_eq!(small.len(), 1);
        small.insert(2, RgbaImage::new(1, 1));
        assert_eq!(small.len(), 1);
        let mut many: Lru<u32, RgbaImage> = Lru::new(3, usize::MAX);
        for i in 0..10 { many.insert(i, RgbaImage::new(1, 1)); }
        assert_eq!(many.len(), 3);
    }
}
