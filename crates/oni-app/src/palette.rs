//! Colours of the modern shell. The design is drawn in the Celestial violet; every other ONI colour
//! theme re-hues it (same rule as the Python `kit.set_color_theme`): colours in the violet/blue band
//! (215–320°, easing out over 25°) turn to the theme's hue, everything else — skin tones, the
//! green/amber/red status colours, white text — stays as drawn. Monochrome takes the saturation out.

use gpui::{Hsla, Rgba, rgb};

pub const THEME_NAMES: [&str; 7] = ["ONI Blue", "Crimson", "Cyberpunk", "Neon Purple", "Emerald", "Monochrome", "ONI Celestial"];
pub const DEFAULT_THEME: &str = "ONI Blue";
const VIOLET_HUE: f32 = 262.0;

/// Hue shift (degrees) and saturation factor for a theme; Celestial is the identity.
pub fn theme_shift(name: &str) -> (f32, f32) {
    let (hue, sat) = match name {
        "ONI Celestial" => return (0.0, 1.0),
        "Crimson" => (350.0, 1.0),
        "Cyberpunk" => (183.0, 1.0),
        "Neon Purple" => (286.0, 1.0),
        "Emerald" => (158.0, 1.0),
        "Monochrome" => (VIOLET_HUE, 0.1),
        _ => (212.0, 1.0), // ONI Blue (and unknown names, like the Python fallback)
    };
    (hue - VIOLET_HUE, sat)
}

fn band_weight(hue: f32) -> f32 {
    if (215.0..=320.0).contains(&hue) {
        return 1.0;
    }
    let d = if hue < 215.0 { 215.0 - hue } else { hue - 320.0 };
    (1.0 - d / 25.0).max(0.0)
}

fn rgb_to_hls(r: f32, g: f32, b: f32) -> (f32, f32, f32) {
    let (maxc, minc) = (r.max(g).max(b), r.min(g).min(b));
    let l = (minc + maxc) / 2.0;
    if (maxc - minc).abs() < 1e-7 {
        return (0.0, l, 0.0);
    }
    let s = if l <= 0.5 { (maxc - minc) / (maxc + minc) } else { (maxc - minc) / (2.0 - maxc - minc) };
    let (rc, gc, bc) = ((maxc - r) / (maxc - minc), (maxc - g) / (maxc - minc), (maxc - b) / (maxc - minc));
    let h = if r == maxc { bc - gc } else if g == maxc { 2.0 + rc - bc } else { 4.0 + gc - rc };
    ((h / 6.0).rem_euclid(1.0), l, s)
}

fn hls_to_rgb(h: f32, l: f32, s: f32) -> (f32, f32, f32) {
    if s == 0.0 {
        return (l, l, l);
    }
    let m2 = if l <= 0.5 { l * (1.0 + s) } else { l + s - l * s };
    let m1 = 2.0 * l - m2;
    let v = |hue: f32| {
        let hue = hue.rem_euclid(1.0);
        if hue < 1.0 / 6.0 { m1 + (m2 - m1) * hue * 6.0 } else if hue < 0.5 { m2 } else if hue < 2.0 / 3.0 { m1 + (m2 - m1) * (2.0 / 3.0 - hue) * 6.0 } else { m1 }
    };
    (v(h + 1.0 / 3.0), v(h), v(h - 1.0 / 3.0))
}

/// One design colour (0xRRGGBB) in a theme.
pub fn tint_hex(hex: u32, shift: (f32, f32)) -> u32 {
    let (r, g, b) = tint_rgb(((hex >> 16) & 0xFF) as u8, ((hex >> 8) & 0xFF) as u8, (hex & 0xFF) as u8, shift);
    (r as u32) << 16 | (g as u32) << 8 | b as u32
}

pub fn tint_rgb(r: u8, g: u8, b: u8, (shift, saturation): (f32, f32)) -> (u8, u8, u8) {
    if shift == 0.0 && saturation == 1.0 {
        return (r, g, b);
    }
    let (h, l, s) = rgb_to_hls(r as f32 / 255.0, g as f32 / 255.0, b as f32 / 255.0);
    let weight = if s > 0.04 { band_weight(h * 360.0) } else { 0.0 };
    if weight <= 0.0 {
        return (r, g, b);
    }
    let h = (h + shift * weight / 360.0).rem_euclid(1.0);
    let s = s * (1.0 - weight * (1.0 - saturation));
    let (nr, ng, nb) = hls_to_rgb(h, l, s);
    ((nr * 255.0).round() as u8, (ng * 255.0).round() as u8, (nb * 255.0).round() as u8)
}

/// The themed palette. Field names follow the Python kit constants.
#[derive(Clone, Copy, Debug)]
pub struct Palette {
    pub name: &'static str,
    pub shift: (f32, f32),
    pub bg: Rgba,
    pub panel: Rgba,
    pub panel_2: Rgba,
    pub border: Rgba,
    pub border_soft: Rgba,
    pub accent: Rgba,
    pub accent_2: Rgba,
    pub accent_hi: Rgba,
    pub text: Rgba,
    pub muted: Rgba,
    pub faint: Rgba,
    pub good: Rgba,
    pub warn: Rgba,
    pub bad: Rgba,
    /// Deep accent surfaces (selected nav, primary buttons).
    pub deep: Rgba,
    pub glass: Rgba,
    pub sky_top: Rgba,
    pub sky_mid: Rgba,
    /// Text on accent surfaces: white, or the page background when the accent is light (Cyberpunk, Emerald).
    pub on_accent: Rgba,
}

impl Palette {
    pub fn for_theme(name: &str) -> Self {
        let name: &'static str = THEME_NAMES.iter().copied().find(|n| *n == name).unwrap_or(DEFAULT_THEME);
        let shift = theme_shift(name);
        let t = |hex: u32| rgb(tint_hex(hex, shift));
        Self {
            name,
            shift,
            bg: t(0x0b0719),
            panel: t(0x130c26),
            panel_2: t(0x1a1033),
            border: t(0x34205f),
            border_soft: t(0x251845),
            accent: t(0x8b5cf6),
            accent_2: t(0xa855f7),
            accent_hi: t(0xc084fc),
            text: t(0xf4efff),
            muted: t(0xa99cc9),
            faint: t(0x7c6f9f),
            good: rgb(0x22c55e),
            warn: rgb(0xfbbf24),
            bad: rgb(0xfb7185),
            deep: t(0x2a1659),
            glass: t(0x160d2e),
            sky_top: t(0x140b2e),
            sky_mid: t(0x0f0824),
            on_accent: { let a = t(0x8b5cf6); let lum = 0.2126 * a.r + 0.7152 * a.g + 0.0722 * a.b; if lum > 0.52 { t(0x07060d) } else { rgb(0xffffff) } },
        }
    }
    /// A design colour literal in this theme.
    pub fn tint(&self, hex: u32) -> Rgba { rgb(tint_hex(hex, self.shift)) }
    pub fn alpha(c: Rgba, a: f32) -> Hsla { let mut h: Hsla = c.into(); h.a = a; h }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn celestial_is_identity_and_status_colours_stay() {
        assert_eq!(tint_hex(0x8b5cf6, theme_shift("ONI Celestial")), 0x8b5cf6);
        for name in THEME_NAMES {
            for fixed in [0x22c55e, 0xfbbf24, 0xfb7185, 0xffffff, 0x000000] {
                assert_eq!(tint_hex(fixed, theme_shift(name)), fixed, "{name}");
            }
        }
    }
    #[test]
    fn matches_python_kit_tint() {
        // values from kit.tint with set_color_theme(...) in the Python app
        assert_eq!(tint_hex(0x8b5cf6, theme_shift("ONI Blue")), 0x5cadf6);
        assert_eq!(tint_hex(0x0b0719, theme_shift("ONI Blue")), 0x071219);
        assert_eq!(tint_hex(0x8b5cf6, theme_shift("Crimson")), 0xf65c7f);
        assert_eq!(tint_hex(0xc084fc, theme_shift("Emerald")), 0x84fce0);
        assert_eq!(tint_hex(0x8b5cf6, theme_shift("Monochrome")), 0xa6a1b1);
    }
}
