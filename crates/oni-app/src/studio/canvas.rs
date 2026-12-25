//! The editing canvas used by both studios: the rendered LCD frame placed with zoom/pan inside the
//! canvas area, plus grid, selection boxes, resize handles, snapping guides and the marquee — painted
//! directly with the real element bounds, so pointer events map exactly onto design pixels.

use std::cell::Cell;
use std::rc::Rc;
use std::sync::Arc;

use gpui::{Bounds, BorderStyle, Corners, Hsla, IntoElement, Pixels, RenderImage, Styled, canvas, fill, outline, point, px, quad, size};

use super::geom::{Guide, Handle, ROTATE_OFFSET, Rect, View};
use crate::palette::Palette;
use crate::ui::hsla;

/// Margin (on-screen px) around the fitted design inside the canvas area.
pub const MARGIN: f64 = 18.0;

/// Everything the canvas paints this frame.
pub struct CanvasPaint {
    pub design: (f64, f64),
    pub zoom: f64,
    pub pan: (f64, f64),
    pub image: Option<Arc<RenderImage>>,
    pub grid: Option<f64>,
    /// all element boxes (hover outline), dimmed for hidden / locked
    pub boxes: Vec<(Rect, bool)>,
    pub selected: Vec<Rect>,
    /// rectangle that shows resize handles (single unlocked selection)
    pub handles: Option<Rect>,
    pub guides: Vec<Guide>,
    pub marquee: Option<Rect>,
    /// alignment target (Display Studio)
    pub target: Option<Rect>,
    /// rectangle that shows the rotation handle above it (Display Studio)
    pub rotate: Option<Rect>,
}

/// View for a canvas area of `bounds` (window pixels).
pub fn view_for(bounds: Bounds<Pixels>, design: (f64, f64), zoom: f64, pan: (f64, f64)) -> View {
    View::fit((f32::from(bounds.size.width) as f64, f32::from(bounds.size.height) as f64), design, zoom, pan, MARGIN)
}

/// Design point under a window position, given the measured canvas bounds.
pub fn to_design(cell: &Cell<Option<Bounds<Pixels>>>, pos: gpui::Point<Pixels>, design: (f64, f64), zoom: f64, pan: (f64, f64)) -> Option<((f64, f64), View)> {
    let b = cell.get()?;
    let view = view_for(b, design, zoom, pan);
    let local = ((f32::from(pos.x - b.origin.x)) as f64, (f32::from(pos.y - b.origin.y)) as f64);
    Some((view.to_design(local), view))
}

fn r2b(origin: gpui::Point<Pixels>, r: &Rect) -> Bounds<Pixels> {
    Bounds { origin: point(origin.x + px(r.x as f32), origin.y + px(r.y as f32)), size: size(px(r.w.max(0.0) as f32), px(r.h.max(0.0) as f32)) }
}

/// The canvas element (fills its parent).
pub fn paint_canvas(spec: CanvasPaint, cell: Rc<Cell<Option<Bounds<Pixels>>>>, p: Palette) -> impl IntoElement {
    let cell2 = cell.clone();
    canvas(
        move |bounds, _, _| cell2.set(Some(bounds)),
        move |bounds, _, window, _| {
            cell.set(Some(bounds));
            let view = view_for(bounds, spec.design, spec.zoom, spec.pan);
            let o = bounds.origin;
            let page = view.rect_to_view(&Rect::new(0.0, 0.0, spec.design.0, spec.design.1));
            let page_b = r2b(o, &page);
            window.with_content_mask(Some(gpui::ContentMask { bounds }), |window| {
                // soft shadow + black panel under the frame
                let shadow = Rect::new(page.x - 6.0, page.y - 6.0, page.w + 12.0, page.h + 12.0);
                window.paint_quad(quad(r2b(o, &shadow), Corners::all(px(10.0)), hsla(p.accent, 0.08), px(0.0), gpui::transparent_black(), BorderStyle::Solid));
                window.paint_quad(fill(page_b, gpui::black()));
                if let Some(img) = &spec.image {
                    let _ = window.paint_image(bounds, page_b, Corners::all(px(0.0)), img.clone(), 0, false);
                }
                // grid
                if let Some(g) = spec.grid.filter(|g| *g * view.scale >= 6.0) {
                    let line: Hsla = hsla(p.accent_hi, 0.13);
                    let mut x = g;
                    while x < spec.design.0 {
                        let vx = view.to_view((x, 0.0)).0;
                        window.paint_quad(fill(r2b(o, &Rect::new(vx, page.y, 1.0, page.h)), line));
                        x += g;
                    }
                    let mut y = g;
                    while y < spec.design.1 {
                        let vy = view.to_view((0.0, y)).1;
                        window.paint_quad(fill(r2b(o, &Rect::new(page.x, vy, page.w, 1.0)), line));
                        y += g;
                    }
                }
                window.paint_quad(outline(page_b, hsla(p.accent_hi, 0.55), BorderStyle::Solid));
                for (r, dim) in &spec.boxes {
                    let v = view.rect_to_view(r);
                    window.paint_quad(outline(r2b(o, &v), hsla(p.text, if *dim { 0.10 } else { 0.18 }), BorderStyle::Dashed));
                }
                if let Some(t) = &spec.target {
                    let v = view.rect_to_view(t);
                    window.paint_quad(quad(r2b(o, &v), Corners::all(px(2.0)), hsla(p.warn, 0.10), px(1.5), p.warn, BorderStyle::Dashed));
                }
                for r in &spec.selected {
                    let v = view.rect_to_view(r);
                    window.paint_quad(quad(r2b(o, &v), Corners::all(px(1.0)), hsla(p.accent, 0.10), px(1.5), p.accent_hi, BorderStyle::Solid));
                }
                if let Some(r) = &spec.handles {
                    let v = view.rect_to_view(r);
                    for h in Handle::ALL {
                        let (fx, fy) = h.anchor();
                        let (cx, cy) = (v.x + v.w * fx, v.y + v.h * fy);
                        let size = if Handle::CORNERS.contains(&h) { 9.0 } else { 7.0 };
                        let hb = Rect::new(cx - size / 2.0, cy - size / 2.0, size, size);
                        window.paint_quad(quad(r2b(o, &hb), Corners::all(px(2.0)), gpui::white(), px(1.5), p.accent, BorderStyle::Solid));
                    }
                }
                if let Some(r) = &spec.rotate {
                    let v = view.rect_to_view(r);
                    let (hx, hy) = (v.x + v.w / 2.0, v.y - ROTATE_OFFSET);
                    window.paint_quad(fill(r2b(o, &Rect::new(hx - 0.5, hy, 1.0, ROTATE_OFFSET)), hsla(p.accent_hi, 0.8)));
                    let knob = Rect::new(hx - 6.0, hy - 6.0, 12.0, 12.0);
                    window.paint_quad(quad(r2b(o, &knob), Corners::all(px(6.0)), p.accent_hi, px(2.0), gpui::white(), BorderStyle::Solid));
                }
                for g in &spec.guides {
                    let r = match *g {
                        Guide::V(x) => { let vx = view.to_view((x, 0.0)).0; Rect::new(vx, page.y - 8.0, 1.0, page.h + 16.0) }
                        Guide::H(y) => { let vy = view.to_view((0.0, y)).1; Rect::new(page.x - 8.0, vy, page.w + 16.0, 1.0) }
                    };
                    window.paint_quad(fill(r2b(o, &r), gpui::Rgba { r: 1.0, g: 0.37, b: 0.75, a: 0.95 }));
                }
                if let Some(m) = &spec.marquee {
                    let v = view.rect_to_view(m);
                    window.paint_quad(quad(r2b(o, &v), Corners::all(px(0.0)), hsla(p.accent, 0.12), px(1.0), p.accent_hi, BorderStyle::Dashed));
                }
            });
        },
    )
    .size_full()
}
