//! Canvas geometry shared by both editors: view mapping, hit testing, resize handles and the two
//! snapping rules (Display Studio: grid + edge/centre targets; Studio 2: edge/centre targets only).

/// A rectangle in design (LCD) pixels.
#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct Rect {
    pub x: f64,
    pub y: f64,
    pub w: f64,
    pub h: f64,
}

impl Rect {
    pub const fn new(x: f64, y: f64, w: f64, h: f64) -> Self { Self { x, y, w, h } }
    pub fn contains(&self, (px, py): (f64, f64)) -> bool { px >= self.x && py >= self.y && px <= self.x + self.w && py <= self.y + self.h }
    pub fn right(&self) -> f64 { self.x + self.w }
    pub fn bottom(&self) -> f64 { self.y + self.h }
    pub fn center(&self) -> (f64, f64) { (self.x + self.w / 2.0, self.y + self.h / 2.0) }
    pub fn union(&self, o: &Rect) -> Rect {
        let (x0, y0) = (self.x.min(o.x), self.y.min(o.y));
        let (x1, y1) = (self.right().max(o.right()), self.bottom().max(o.bottom()));
        Rect::new(x0, y0, x1 - x0, y1 - y0)
    }
    pub fn intersects(&self, o: &Rect) -> bool { self.x < o.right() && o.x < self.right() && self.y < o.bottom() && o.y < self.bottom() }
}

/// Resize handles: the four corners and the four edge midpoints.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Handle { N, S, E, W, NE, NW, SE, SW }

impl Handle {
    pub const ALL: [Handle; 8] = [Handle::NW, Handle::N, Handle::NE, Handle::E, Handle::SE, Handle::S, Handle::SW, Handle::W];
    pub const CORNERS: [Handle; 4] = [Handle::NW, Handle::NE, Handle::SE, Handle::SW];
    pub fn west(self) -> bool { matches!(self, Handle::W | Handle::NW | Handle::SW) }
    pub fn east(self) -> bool { matches!(self, Handle::E | Handle::NE | Handle::SE) }
    pub fn north(self) -> bool { matches!(self, Handle::N | Handle::NE | Handle::NW) }
    pub fn south(self) -> bool { matches!(self, Handle::S | Handle::SE | Handle::SW) }
    /// Handle position on a rectangle (fractions of width / height).
    pub fn anchor(self) -> (f64, f64) {
        let fx = if self.west() { 0.0 } else if self.east() { 1.0 } else { 0.5 };
        let fy = if self.north() { 0.0 } else if self.south() { 1.0 } else { 0.5 };
        (fx, fy)
    }
}

/// A snapping guide line drawn while dragging: vertical at x or horizontal at y (design pixels).
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Guide { V(f64), H(f64) }

/// How the design canvas sits inside the on-screen canvas area.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct View {
    /// on-screen pixels per design pixel
    pub scale: f64,
    /// on-screen position of the design origin, relative to the canvas area
    pub origin: (f64, f64),
}

impl View {
    /// Fit `design` into `area` with a margin, then apply the user zoom (1 = fit) and pan.
    pub fn fit(area: (f64, f64), design: (f64, f64), zoom: f64, pan: (f64, f64), margin: f64) -> View {
        let avail = ((area.0 - 2.0 * margin).max(1.0), (area.1 - 2.0 * margin).max(1.0));
        let scale = (avail.0 / design.0.max(1.0)).min(avail.1 / design.1.max(1.0)) * zoom.clamp(0.1, 16.0);
        let (w, h) = (design.0 * scale, design.1 * scale);
        View { scale, origin: ((area.0 - w) / 2.0 + pan.0, (area.1 - h) / 2.0 + pan.1) }
    }
    pub fn to_design(&self, (x, y): (f64, f64)) -> (f64, f64) { ((x - self.origin.0) / self.scale, (y - self.origin.1) / self.scale) }
    pub fn to_view(&self, (x, y): (f64, f64)) -> (f64, f64) { (self.origin.0 + x * self.scale, self.origin.1 + y * self.scale) }
    pub fn rect_to_view(&self, r: &Rect) -> Rect { let (x, y) = self.to_view((r.x, r.y)); Rect::new(x, y, r.w * self.scale, r.h * self.scale) }
}

/// Handle under the pointer (design coordinates); `radius` is in on-screen pixels.
pub fn hit_handle(rect: &Rect, view: &View, p: (f64, f64), radius: f64) -> Option<Handle> {
    let v = view.to_view(p);
    let r = view.rect_to_view(rect);
    Handle::ALL.into_iter().find(|h| {
        let (fx, fy) = h.anchor();
        let (hx, hy) = (r.x + r.w * fx, r.y + r.h * fy);
        (v.0 - hx).abs() <= radius && (v.1 - hy).abs() <= radius
    })
}

/// Offset (on-screen px) of the rotation handle above a selection's top edge.
pub const ROTATE_OFFSET: f64 = 26.0;

/// Rotation handle centre in view pixels for a selection rectangle.
pub fn rotate_handle_view(rect: &Rect, view: &View) -> (f64, f64) {
    let r = view.rect_to_view(rect);
    (r.x + r.w / 2.0, r.y - ROTATE_OFFSET)
}

/// The rotation handle is under the design point `p`.
pub fn hit_rotate_handle(rect: &Rect, view: &View, p: (f64, f64), radius: f64) -> bool {
    let v = view.to_view(p);
    let (hx, hy) = rotate_handle_view(rect, view);
    (v.0 - hx).hypot(v.1 - hy) <= radius
}

/// Angle (degrees, clockwise from "up", -180..=180) of `p` around `center`; snapped to `step`° when given.
pub fn rotation_angle(center: (f64, f64), p: (f64, f64), step: Option<f64>) -> f64 {
    let mut a = (p.1 - center.1).atan2(p.0 - center.0).to_degrees() + 90.0;
    if let Some(st) = step.filter(|s| *s > 0.0) { a = (a / st).round() * st; }
    while a > 180.0 { a -= 360.0; }
    while a <= -180.0 { a += 360.0; }
    (a * 10.0).round() / 10.0
}

fn round_to(v: f64, step: f64) -> f64 { if step > 1.0 { (v / step).round() * step } else { v } }

/// Display Studio snap rule (`SensorThemeScene.snap_position`): grid first, then the closest edge or centre
/// target of the canvas and the other visible elements within max(3, 0.6 × grid).
pub fn snap_display_studio(pos: (f64, f64), size: (f64, f64), canvas: (f64, f64), others: &[Rect], grid: Option<f64>) -> ((f64, f64), Vec<Guide>) {
    let (mut x, mut y) = pos;
    let g = grid.unwrap_or(1.0);
    if g > 1.0 {
        x = round_to(x, g);
        y = round_to(y, g);
    }
    let threshold = 3f64.max(g * 0.6);
    let (w, h) = size;
    let mut xt: Vec<(f64, bool)> = vec![(0.0, false), ((canvas.0 - w) / 2.0, true), (canvas.0 - w, false)];
    let mut yt: Vec<(f64, bool)> = vec![(0.0, false), ((canvas.1 - h) / 2.0, true), (canvas.1 - h, false)];
    for o in others {
        xt.extend([(o.x, false), (o.center().0 - w / 2.0, true), (o.right() - w, false)]);
        yt.extend([(o.y, false), (o.center().1 - h / 2.0, true), (o.bottom() - h, false)]);
    }
    let mut guides = Vec::new();
    let cx = xt.iter().copied().min_by(|a, b| (x - a.0).abs().total_cmp(&(x - b.0).abs())).unwrap();
    let cy = yt.iter().copied().min_by(|a, b| (y - a.0).abs().total_cmp(&(y - b.0).abs())).unwrap();
    if (x - cx.0).abs() <= threshold {
        x = cx.0;
        guides.push(Guide::V(if cx.1 { x + w / 2.0 } else { x }));
    }
    if (y - cy.0).abs() <= threshold {
        y = cy.0;
        guides.push(Guide::H(if cy.1 { y + h / 2.0 } else { y }));
    }
    ((x, y), guides)
}

/// Studio 2 snap rule (`Studio2Canvas._snap`): canvas edges/centre and other layers' edges, first match within
/// 8 on-screen pixels.
pub fn snap_studio2(pos: (f64, f64), size: (f64, f64), canvas: (f64, f64), others: &[Rect], view_scale: f64) -> ((f64, f64), Vec<Guide>) {
    let (mut x, mut y) = pos;
    let (w, h) = size;
    let tol = 8.0 / view_scale.max(0.1);
    let mut tx = vec![0.0, canvas.0 / 2.0 - w / 2.0, canvas.0 - w];
    let mut ty = vec![0.0, canvas.1 / 2.0 - h / 2.0, canvas.1 - h];
    for o in others {
        tx.extend([o.x, o.x + o.w - w]);
        ty.extend([o.y, o.y + o.h - h]);
    }
    let mut guides = Vec::new();
    if let Some(&t) = tx.iter().find(|t| (x - **t).abs() <= tol) {
        x = t;
        guides.push(Guide::V(t + if t == canvas.0 / 2.0 - w / 2.0 { w / 2.0 } else { 0.0 }));
    }
    if let Some(&t) = ty.iter().find(|t| (y - **t).abs() <= tol) {
        y = t;
        guides.push(Guide::H(t + if t == canvas.1 / 2.0 - h / 2.0 { h / 2.0 } else { 0.0 }));
    }
    ((x, y), guides)
}

/// Display Studio resize (`SensorThemeElementItem.mouseMoveEvent`): edges move by the drag delta, snap to the
/// grid when snapping is on, stay at least 10 px and inside the canvas.
pub fn resize_display_studio(orig: Rect, handle: Handle, delta: (f64, f64), grid: Option<f64>, canvas: (f64, f64)) -> Rect {
    let (mut left, mut top, mut right, mut bottom) = (0.0, 0.0, orig.w, orig.h);
    if handle.west() { left = (right - 10.0).min(delta.0).max(-orig.x); }
    if handle.east() { right = (left + 10.0).max(orig.w + delta.0); }
    if handle.north() { top = (bottom - 10.0).min(delta.1).max(-orig.y); }
    if handle.south() { bottom = (top + 10.0).max(orig.h + delta.1); }
    let g = grid.unwrap_or(1.0);
    let (left, top, right, bottom) = (round_to(left, g), round_to(top, g), round_to(right, g), round_to(bottom, g));
    let (nx, ny) = (orig.x + left, orig.y + top);
    let w = 10f64.max((canvas.0 - nx).min(right - left));
    let h = 10f64.max((canvas.1 - ny).min(bottom - top));
    Rect::new(nx, ny, (w * 1000.0).round() / 1000.0, (h * 1000.0).round() / 1000.0)
}

/// Studio 2 resize (`Studio2Canvas.mouseMoveEvent`): at least 8 px, Shift keeps the aspect ratio; integer result.
pub fn resize_studio2(orig: Rect, handle: Handle, delta: (f64, f64), keep_ratio: bool) -> Rect {
    let (mut x0, mut y0, mut x1, mut y1) = (orig.x, orig.y, orig.right(), orig.bottom());
    if handle.west() { x0 = (x1 - 8.0).min(x0 + delta.0); }
    if handle.east() { x1 = (x0 + 8.0).max(x1 + delta.0); }
    if handle.north() { y0 = (y1 - 8.0).min(y0 + delta.1); }
    if handle.south() { y1 = (y0 + 8.0).max(y1 + delta.1); }
    if keep_ratio && orig.h > 0.0 {
        let ratio = orig.w / orig.h;
        let h = (x1 - x0) / ratio;
        if handle.north() { y0 = y1 - h; } else { y1 = y0 + h; }
    }
    Rect::new(x0.round(), y0.round(), (x1 - x0).round(), (y1 - y0).round())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn view_round_trip_and_fit() {
        let v = View::fit((1000.0, 400.0), (1920.0, 462.0), 1.0, (0.0, 0.0), 20.0);
        assert!((v.scale - 960.0 / 1920.0).abs() < 1e-9);
        let p = v.to_design(v.to_view((123.0, 45.0)));
        assert!((p.0 - 123.0).abs() < 1e-9 && (p.1 - 45.0).abs() < 1e-9);
        let z = View::fit((1000.0, 400.0), (1920.0, 462.0), 2.0, (10.0, -5.0), 20.0);
        assert!((z.scale - 2.0 * v.scale).abs() < 1e-9);
    }

    #[test]
    fn display_studio_snaps_to_grid_then_targets() {
        // grid 40: 57 -> 40; centre target for a 100-wide item on a 1920 canvas is 910
        let ((x, y), g) = snap_display_studio((57.0, 18.0), (100.0, 50.0), (1920.0, 462.0), &[], Some(40.0));
        assert_eq!((x, y), (40.0, 0.0));
        assert!(g.contains(&Guide::H(0.0)));
        let ((x, _), g) = snap_display_studio((908.0, 200.0), (100.0, 50.0), (1920.0, 462.0), &[], None);
        assert_eq!(x, 910.0);
        assert!(g.contains(&Guide::V(960.0)));
        // aligns to another element's left edge
        let ((x, _), _) = snap_display_studio((302.0, 300.0), (50.0, 20.0), (1920.0, 462.0), &[Rect::new(300.0, 10.0, 80.0, 40.0)], None);
        assert_eq!(x, 300.0);
    }

    #[test]
    fn studio2_snap_tolerance_follows_zoom() {
        let others = [Rect::new(500.0, 100.0, 100.0, 50.0)];
        let ((x, _), _) = snap_studio2((505.0, 300.0), (40.0, 40.0), (1920.0, 462.0), &others, 1.0);
        assert_eq!(x, 500.0);
        let ((x, _), _) = snap_studio2((505.0, 300.0), (40.0, 40.0), (1920.0, 462.0), &others, 4.0);
        assert_eq!(x, 505.0, "8 screen px at 4x zoom is 2 design px");
    }

    #[test]
    fn resize_rules() {
        let r = resize_display_studio(Rect::new(100.0, 100.0, 200.0, 100.0), Handle::SE, (37.0, 1000.0), Some(20.0), (1920.0, 462.0));
        assert_eq!((r.w, r.h), (240.0, 362.0), "grid rounds, canvas clamps the height");
        let r = resize_display_studio(Rect::new(100.0, 100.0, 200.0, 100.0), Handle::W, (500.0, 0.0), None, (1920.0, 462.0));
        assert_eq!((r.x, r.w), (290.0, 10.0), "never below 10 px");
        let r = resize_studio2(Rect::new(0.0, 0.0, 200.0, 100.0), Handle::SE, (100.0, 7.0), true);
        assert_eq!((r.w, r.h), (300.0, 150.0), "shift keeps the ratio");
        let r = resize_studio2(Rect::new(0.0, 0.0, 200.0, 100.0), Handle::NW, (300.0, 300.0), false);
        assert_eq!((r.w, r.h), (8.0, 8.0));
    }

    #[test]
    fn handles_hit_in_screen_pixels() {
        let v = View { scale: 0.5, origin: (10.0, 10.0) };
        let r = Rect::new(100.0, 100.0, 200.0, 100.0);
        let corner = v.to_design((10.0 + 150.0 + 2.0, 10.0 + 50.0 - 3.0)); // near the top-right corner on screen
        assert_eq!(hit_handle(&r, &v, corner, 6.0), Some(Handle::NE));
        assert_eq!(hit_handle(&r, &v, (200.0, 150.0), 6.0), None);
    }
}
