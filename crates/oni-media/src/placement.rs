/// (left, top, drawn_width, drawn_height) in canvas pixels.
pub type Placement = (f64, f64, f64, f64);
/// (x0, y0, x1, y1) canvas pixels showing media.
pub type CanvasBox = (u32, u32, u32, u32);
/// (x0, y0, x1, y1) matching rectangle in source pixels.
pub type SourceBox = (f64, f64, f64, f64);

pub const ZOOM_MIN: f64 = 0.1;
pub const ZOOM_MAX: f64 = 8.0;

/// `media.FitMode`. Stored in settings by its display name.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default)]
pub enum FitMode {
    #[default]
    Fit,
    Fill,
    Stretch,
    Crop,
    Center,
}

impl FitMode {
    pub fn name(self) -> &'static str {
        match self { Self::Fit => "Fit", Self::Fill => "Fill", Self::Stretch => "Stretch", Self::Crop => "Crop", Self::Center => "Center" }
    }
    pub fn parse(s: &str) -> Self {
        match s { "Fill" => Self::Fill, "Stretch" => Self::Stretch, "Crop" => Self::Crop, "Center" => Self::Center, _ => Self::Fit }
    }
}

/// True when the user moved or scaled the media (the untouched case keeps the fast paths).
pub fn transform_active(zoom: f64, pan_x: i32, pan_y: i32) -> bool { (zoom - 1.0).abs() > 1e-3 || pan_x != 0 || pan_y != 0 }

/// Where the source lands on the canvas: (left, top, drawn_width, drawn_height).
pub fn media_placement(width: u32, height: u32, size: (u32, u32), mode: FitMode, zoom: f64, pan_x: f64, pan_y: f64) -> Placement {
    let (cw, ch) = (size.0 as f64, size.1 as f64);
    let (w, h) = (width.max(1) as f64, height.max(1) as f64);
    let (sx, sy) = match mode {
        FitMode::Stretch => (cw / w, ch / h),
        FitMode::Fill | FitMode::Crop => { let s = (cw / w).max(ch / h); (s, s) }
        FitMode::Center => { let s = 1f64.min(cw / w).min(ch / h); (s, s) }
        FitMode::Fit => { let s = (cw / w).min(ch / h); (s, s) }
    };
    let z = zoom.clamp(ZOOM_MIN, ZOOM_MAX);
    let (dw, dh) = (w * sx * z, h * sy * z);
    ((cw - dw) / 2.0 + pan_x, (ch - dh) / 2.0 + pan_y, dw, dh)
}

/// Canvas box (x0, y0, x1, y1) showing media and the matching source box, or None when nothing is visible.
pub fn visible_box(width: u32, height: u32, size: (u32, u32), placement: Placement) -> Option<(CanvasBox, SourceBox)> {
    let (left, top, dw, dh) = placement;
    let x0 = left.floor().max(0.0) as i64;
    let y0 = top.floor().max(0.0) as i64;
    let x1 = ((left + dw).ceil() as i64).min(size.0 as i64);
    let y1 = ((top + dh).ceil() as i64).min(size.1 as i64);
    if x1 - x0 < 1 || y1 - y0 < 1 {
        return None;
    }
    let (fx, fy) = (width as f64 / dw, height as f64 / dh);
    let src = (
        ((x0 as f64 - left) * fx).max(0.0),
        ((y0 as f64 - top) * fy).max(0.0),
        (width as f64).min((x1 as f64 - left) * fx),
        (height as f64).min((y1 as f64 - top) * fy),
    );
    if src.2 - src.0 <= 0.0 || src.3 - src.1 <= 0.0 {
        return None;
    }
    Some(((x0 as u32, y0 as u32, x1 as u32, y1 as u32), src))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fit_letterboxes_and_fill_covers() {
        let (l, t, w, h) = media_placement(1000, 1000, (1920, 462), FitMode::Fit, 1.0, 0.0, 0.0);
        assert_eq!((l, t, w, h), (729.0, 0.0, 462.0, 462.0));
        let (l, t, w, h) = media_placement(1000, 1000, (1920, 462), FitMode::Fill, 1.0, 0.0, 0.0);
        assert_eq!((l, w, h), (0.0, 1920.0, 1920.0));
        assert_eq!(t, -729.0);
        let (_, _, w, _) = media_placement(100, 100, (1920, 462), FitMode::Center, 1.0, 0.0, 0.0);
        assert_eq!(w, 100.0);
        assert!(visible_box(100, 100, (1920, 462), (5000.0, 0.0, 100.0, 100.0)).is_none());
    }
}
