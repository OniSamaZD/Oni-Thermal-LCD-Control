//! Main-window placement with the Python app's semantics (gui.py):
//!
//! - `remember_window_position` + `window_geometry` `[x, y, w, h]` reopen the window where it was
//!   last placed, on that monitor (`_restore_safe_geometry` / `_recover_window_rect`). A saved
//!   rect that is no longer sufficiently visible (its monitor was unplugged) is clamped onto a
//!   visible monitor, or re-centred at the default size on the largest one.
//! - With no saved geometry, the default is 80 % of the work area (at most 1900 × 1100) of the
//!   monitor under the cursor, else the primary (`_set_default_window_geometry`).
//!
//! The saved rect uses Qt 6's per-monitor coordinate system so the Python and Rust apps read each
//! other's value: a monitor keeps its native (physical) origin and everything inside it is scaled
//! by that monitor's DPI factor. GPUI on Windows instead uses `physical / scale` of the target
//! display, so rects are converted through physical pixels with the right monitor's scale.

use gpui::{App, Bounds, DisplayId, Pixels, Window, WindowBounds, point, px, size};

/// Smallest main window (same as the GPUI `window_min_size`).
pub const MIN_SIZE: (i32, i32) = (1180, 720);

/// Integer rectangle with Qt `QRect` semantics (`right() = x + w - 1`).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub struct Rect {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

impl Rect {
    pub const fn new(x: i32, y: i32, w: i32, h: i32) -> Self { Self { x, y, w, h } }
    fn right(&self) -> i32 { self.x + self.w - 1 }
    fn bottom(&self) -> i32 { self.y + self.h - 1 }
    fn valid(&self) -> bool { self.w > 0 && self.h > 0 }
    fn intersected(&self, o: &Rect) -> Rect {
        let (l, t, r, b) = (self.x.max(o.x), self.y.max(o.y), self.right().min(o.right()), self.bottom().min(o.bottom()));
        if r < l || b < t { Rect::default() } else { Rect::new(l, t, r - l + 1, b - t + 1) }
    }
    fn area(&self) -> i64 { if self.valid() { self.w as i64 * self.h as i64 } else { 0 } }
    pub fn center(&self) -> (i32, i32) { ((self.x + self.right()) / 2, (self.y + self.bottom()) / 2) }
    pub fn contains(&self, (px, py): (i32, i32)) -> bool { px >= self.x && px <= self.right() && py >= self.y && py <= self.bottom() }
    /// `QRect(0, 0, w, h).moveCenter(area.center())`
    fn centered_in(w: i32, h: i32, area: &Rect) -> Rect {
        let (cx, cy) = area.center();
        Rect::new(cx - (w - 1) / 2, cy - (h - 1) / 2, w, h)
    }
}

/// One monitor: native (physical) rect and work area, DPI scale, and the GPUI display id.
#[derive(Clone, Debug, PartialEq)]
pub struct Monitor {
    pub id: u64,
    pub native: Rect,
    pub work_native: Rect,
    pub scale: f32,
    pub primary: bool,
}

impl Monitor {
    fn s(&self) -> f32 { if self.scale > 0.0 { self.scale } else { 1.0 } }
    /// native → Qt (origin kept, contents scaled by this monitor's factor)
    fn to_qt(&self, r: Rect) -> Rect {
        let (ox, oy, s) = (self.native.x, self.native.y, self.s());
        Rect::new(ox + ((r.x - ox) as f32 / s).round() as i32, oy + ((r.y - oy) as f32 / s).round() as i32, (r.w as f32 / s).round() as i32, (r.h as f32 / s).round() as i32)
    }
    /// Qt → native
    fn qt_to_native(&self, r: Rect) -> Rect {
        let (ox, oy, s) = (self.native.x, self.native.y, self.s());
        Rect::new(ox + ((r.x - ox) as f32 * s).round() as i32, oy + ((r.y - oy) as f32 * s).round() as i32, (r.w as f32 * s).round() as i32, (r.h as f32 * s).round() as i32)
    }
    /// `QScreen::geometry()`
    pub fn geometry(&self) -> Rect { self.to_qt(self.native) }
    /// `QScreen::availableGeometry()`
    pub fn available(&self) -> Rect { self.to_qt(self.work_native) }
}

/// First item with the largest key (Python `max()` keeps the first of equal items).
fn first_max<T>(items: &[T], key: impl Fn(&T) -> i64) -> Option<&T> {
    let mut best: Option<(&T, i64)> = None;
    for item in items {
        let k = key(item);
        if best.is_none_or(|(_, b)| k > b) {
            best = Some((item, k));
        }
    }
    best.map(|(item, _)| item)
}

/// Port of `_recover_window_rect`: keep a sufficiently visible rect (clamped into the monitor it
/// overlaps most), otherwise the default size centred on the largest work area.
pub fn recover(candidate: Rect, areas: &[Rect], min: (i32, i32), prefer_default_size: bool) -> Rect {
    let areas: Vec<Rect> = areas.iter().copied().filter(Rect::valid).collect();
    if areas.is_empty() {
        return candidate;
    }
    let (min_w, min_h) = min;
    let overlap = |a: &Rect| candidate.intersected(a).area();
    let need_w = 180.min(80.max(candidate.w / 4));
    let need_h = 120.min(60.max(candidate.h / 4));
    let mut visible = areas.iter().any(|a| {
        let i = candidate.intersected(a);
        i.w >= need_w && i.h >= need_h
    });
    if visible && prefer_default_size {
        let best = first_max(&areas, overlap).unwrap();
        let ideal_w = ((best.w as f64 * 0.80) as i32).min(1900);
        let ideal_h = ((best.h as f64 * 0.80) as i32).min(1100);
        visible = candidate.w >= (ideal_w as f64 * 0.60) as i32 && candidate.h >= (ideal_h as f64 * 0.60) as i32;
    }
    if visible {
        let area = first_max(&areas, overlap).unwrap();
        let w = min_w.max(candidate.w.min(area.w));
        let h = min_h.max(candidate.h.min(area.h));
        let left = area.x.max(candidate.x.min(area.right() - w + 1));
        let top = area.y.max(candidate.y.min(area.bottom() - h + 1));
        return Rect::new(left, top, w, h);
    }
    let area = first_max(&areas, Rect::area).unwrap();
    let w = min_w.max(((area.w as f64 * 0.80) as i32).min(1900).min(area.w));
    let h = min_h.max(((area.h as f64 * 0.80) as i32).min(1100).min(area.h));
    Rect::centered_in(w, h, area)
}

/// `_set_default_window_geometry` on the given work area.
pub fn default_rect(area: Rect, min: (i32, i32)) -> Rect {
    let w = min.0.max(((area.w as f64 * 0.80) as i32).min(1900)).min(area.w);
    let h = min.1.max(((area.h as f64 * 0.80) as i32).min(1100)).min(area.h);
    Rect::centered_in(w, h, &area)
}

/// Where to open: the GPUI display and bounds in that display's logical pixels.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Placement {
    pub monitor: u64,
    /// Qt-space rect (what would be saved).
    pub qt: Rect,
    /// GPUI bounds: native / the monitor's scale.
    pub x: f32,
    pub y: f32,
    pub w: f32,
    pub h: f32,
}

/// The monitor whose (Qt) geometry contains the rect's centre, else the one it overlaps most,
/// else the primary.
fn monitor_for<'a>(qt: &Rect, monitors: &'a [Monitor]) -> Option<&'a Monitor> {
    monitors
        .iter()
        .find(|m| m.geometry().contains(qt.center()))
        .or_else(|| first_max(monitors, |m| qt.intersected(&m.geometry()).area()).filter(|m| qt.intersected(&m.geometry()).area() > 0))
        .or_else(|| monitors.iter().find(|m| m.primary))
        .or_else(|| monitors.first())
}

/// Initial placement. `saved` is `window_geometry` when `remember_window_position` is on;
/// `cursor` is the native cursor position (for the default placement).
pub fn initial(saved: Option<&[i64]>, monitors: &[Monitor], cursor: Option<(i32, i32)>, min: (i32, i32)) -> Option<Placement> {
    if monitors.is_empty() {
        return None;
    }
    let areas: Vec<Rect> = monitors.iter().map(Monitor::available).collect();
    let saved = saved.filter(|g| g.len() == 4 && g[2] > 0 && g[3] > 0).map(|g| {
        let c = |v: i64| v.clamp(i32::MIN as i64 / 4, i32::MAX as i64 / 4) as i32;
        Rect::new(c(g[0]), c(g[1]), c(g[2]), c(g[3]))
    });
    let qt = match saved {
        Some(rect) => recover(rect, &areas, min, true),
        None => {
            let screen = cursor
                .and_then(|p| monitors.iter().find(|m| m.native.contains(p)))
                .or_else(|| monitors.iter().find(|m| m.primary))
                .unwrap_or(&monitors[0]);
            default_rect(screen.available(), min)
        }
    };
    let m = monitor_for(&qt, monitors)?;
    let native = m.qt_to_native(qt);
    let s = m.s();
    Some(Placement { monitor: m.id, qt, x: native.x as f32 / s, y: native.y as f32 / s, w: native.w as f32 / s, h: native.h as f32 / s })
}

/// The value to save for GPUI window bounds `(x, y, w, h)` (logical for the window's current
/// scale factor `window_scale`).
pub fn to_saved(logical: (f32, f32, f32, f32), window_scale: f32, monitors: &[Monitor]) -> [i64; 4] {
    let s = if window_scale > 0.0 { window_scale } else { 1.0 };
    let native = Rect::new((logical.0 * s).round() as i32, (logical.1 * s).round() as i32, (logical.2 * s).round() as i32, (logical.3 * s).round() as i32);
    let m = monitors
        .iter()
        .find(|m| m.native.contains(native.center()))
        .or_else(|| first_max(monitors, |m| native.intersected(&m.native).area()).filter(|m| native.intersected(&m.native).area() > 0));
    let qt = match m {
        Some(m) => m.to_qt(native),
        None => Rect::new((logical.0).round() as i32, (logical.1).round() as i32, (logical.2).round() as i32, (logical.3).round() as i32),
    };
    [qt.x as i64, qt.y as i64, qt.w as i64, qt.h as i64]
}

// ---------------------------------------------------------------------------------------------
// GPUI / platform glue

/// The monitors right now.
pub fn monitors(cx: &App) -> Vec<Monitor> {
    #[cfg(windows)]
    {
        let _ = cx;
        win::monitors()
    }
    #[cfg(not(windows))]
    {
        let primary = cx.primary_display().map(|d| d.id());
        let r = |b: Bounds<Pixels>| Rect::new(b.origin.x.as_f32() as i32, b.origin.y.as_f32() as i32, b.size.width.as_f32() as i32, b.size.height.as_f32() as i32);
        cx.displays()
            .iter()
            .map(|d| Monitor { id: u64::from(d.id()), native: r(d.bounds()), work_native: r(d.visible_bounds()), scale: 1.0, primary: Some(d.id()) == primary })
            .collect()
    }
}

/// Native cursor position.
pub fn cursor() -> Option<(i32, i32)> {
    #[cfg(windows)]
    {
        win::cursor()
    }
    #[cfg(not(windows))]
    {
        None
    }
}

/// `(display, bounds, maximized)` for `WindowOptions` from the saved geometry (None: no monitors).
pub fn window_options(saved: Option<&[i64]>, cx: &App) -> Option<(DisplayId, Bounds<Pixels>)> {
    let p = initial(saved, &monitors(cx), cursor(), MIN_SIZE)?;
    Some((DisplayId::new(p.monitor), Bounds { origin: point(px(p.x), px(p.y)), size: size(px(p.w), px(p.h)) }))
}

/// The window's normal (restored) rect as it would be saved, and whether it is maximized.
pub fn current(window: &Window, cx: &App) -> Option<(Vec<i64>, bool)> {
    let (b, maximized) = match window.window_bounds() {
        WindowBounds::Windowed(b) => (b, false),
        WindowBounds::Maximized(b) => (b, true),
        WindowBounds::Fullscreen(b) => (b, false),
    };
    if b.size.width.as_f32() < 1.0 || b.size.height.as_f32() < 1.0 {
        return None;
    }
    let logical = (b.origin.x.as_f32(), b.origin.y.as_f32(), b.size.width.as_f32(), b.size.height.as_f32());
    let scale = if cfg!(windows) { window.scale_factor() } else { 1.0 };
    Some((to_saved(logical, scale, &monitors(cx)).to_vec(), maximized))
}

#[cfg(windows)]
mod win {
    use super::{Monitor, Rect};
    use windows_sys::Win32::Foundation::{LPARAM, POINT, RECT};
    use windows_sys::Win32::Graphics::Gdi::{EnumDisplayMonitors, GetMonitorInfoW, HDC, HMONITOR, MONITORINFO};
    use windows_sys::Win32::UI::HiDpi::{GetDpiForMonitor, MDT_EFFECTIVE_DPI};
    use windows_sys::Win32::UI::WindowsAndMessaging::{GetCursorPos, MONITORINFOF_PRIMARY};

    fn rect(r: RECT) -> Rect { Rect::new(r.left, r.top, r.right - r.left, r.bottom - r.top) }

    unsafe extern "system" fn each(m: HMONITOR, _: HDC, _: *mut RECT, data: LPARAM) -> windows_sys::core::BOOL {
        // SAFETY: `data` is the `&mut Vec<Monitor>` passed to EnumDisplayMonitors below.
        let out = unsafe { &mut *(data as *mut Vec<Monitor>) };
        let mut info: MONITORINFO = unsafe { std::mem::zeroed() };
        info.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
        if unsafe { GetMonitorInfoW(m, &mut info) } != 0 {
            let (mut dx, mut dy) = (96u32, 96u32);
            let ok = unsafe { GetDpiForMonitor(m, MDT_EFFECTIVE_DPI, &mut dx, &mut dy) } == 0;
            out.push(Monitor {
                id: m as u64,
                native: rect(info.rcMonitor),
                work_native: rect(info.rcWork),
                scale: if ok && dx > 0 { dx as f32 / 96.0 } else { 1.0 },
                primary: info.dwFlags & MONITORINFOF_PRIMARY != 0,
            });
        }
        1
    }

    pub fn monitors() -> Vec<Monitor> {
        let mut out: Vec<Monitor> = Vec::new();
        // SAFETY: the callback only runs during this call; `out` outlives it.
        unsafe { EnumDisplayMonitors(std::ptr::null_mut(), std::ptr::null(), Some(each), &mut out as *mut Vec<Monitor> as LPARAM) };
        out
    }

    pub fn cursor() -> Option<(i32, i32)> {
        let mut p = POINT { x: 0, y: 0 };
        (unsafe { GetCursorPos(&mut p) } != 0).then_some((p.x, p.y))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The user's desk: Philips 49" 5120×1440 primary at 100 %, ASUS 27" 2560×1440 at 125 % to its left.
    fn desk() -> Vec<Monitor> {
        vec![
            Monitor { id: 1, native: Rect::new(0, 0, 5120, 1440), work_native: Rect::new(0, 0, 5120, 1392), scale: 1.0, primary: true },
            Monitor { id: 2, native: Rect::new(-2560, 0, 2560, 1440), work_native: Rect::new(-2560, 0, 2560, 1392), scale: 1.25, primary: false },
        ]
    }

    #[test]
    fn saved_geometry_reopens_on_its_monitor() {
        // saved by Python on the ASUS: Qt coords keep the monitor origin -2560 and scale by 1.25
        let saved = [-2400i64, 60, 1672, 941];
        let p = initial(Some(&saved), &desk(), Some((100, 100)), MIN_SIZE).unwrap();
        assert_eq!(p.monitor, 2, "never the primary when a saved geometry exists");
        assert_eq!(p.qt, Rect::new(-2400, 60, 1672, 941));
        // native = -2560 + 160*1.25 = -2360 → GPUI logical -2360/1.25
        assert_eq!((p.x, p.y), (-2360.0 / 1.25, 75.0 / 1.25));
        assert_eq!((p.w, p.h), (2090.0 / 1.25, 1176.0 / 1.25));
        // and saving it back gives the same value
        assert_eq!(to_saved((p.x, p.y, p.w, p.h), 1.25, &desk()), saved);
    }

    #[test]
    fn saved_on_primary_stays_there() {
        let saved = [3000i64, 200, 1800, 1000];
        let p = initial(Some(&saved), &desk(), None, MIN_SIZE).unwrap();
        assert_eq!(p.monitor, 1);
        assert_eq!((p.x, p.y, p.w, p.h), (3000.0, 200.0, 1800.0, 1000.0));
        assert_eq!(to_saved((3000.0, 200.0, 1800.0, 1000.0), 1.0, &desk()), saved);
    }

    #[test]
    fn unplugged_monitor_falls_back_onto_a_visible_one() {
        let only_primary = vec![desk().remove(0)];
        let p = initial(Some(&[-2400, 60, 1672, 941]), &only_primary, None, MIN_SIZE).unwrap();
        assert_eq!(p.monitor, 1);
        // default size centred on the largest work area: 80 % capped at 1900×1100
        assert_eq!(p.qt, Rect::new(1610, 146, 1900, 1100));
    }

    #[test]
    fn partly_off_screen_is_clamped_in() {
        let p = initial(Some(&[4500, 900, 1700, 1000]), &desk(), None, MIN_SIZE).unwrap();
        assert_eq!(p.qt, Rect::new(3420, 392, 1700, 1000));
    }

    #[test]
    fn default_without_saved_geometry_uses_cursor_monitor() {
        let p = initial(None, &desk(), Some((-1000, 500)), MIN_SIZE).unwrap();
        assert_eq!(p.monitor, 2);
        let p = initial(None, &desk(), None, MIN_SIZE).unwrap();
        assert_eq!(p.monitor, 1);
        assert_eq!(p.qt, Rect::new(1610, 146, 1900, 1100));
    }

    #[test]
    fn recover_matches_python() {
        // tiny saved window with prefer_default_size → default size on the best monitor
        let areas = [Rect::new(0, 0, 1920, 1040)];
        assert_eq!(recover(Rect::new(10, 10, 400, 300), &areas, MIN_SIZE, true), Rect::new(192, 104, 1536, 832));
        // invisible → largest area
        assert_eq!(recover(Rect::new(9000, 9000, 1600, 900), &areas, (100, 100), false), Rect::new(192, 104, 1536, 832));
        // a visible window keeps its size without prefer_default_size
        assert_eq!(recover(Rect::new(10, 10, 400, 300), &areas, (100, 100), false), Rect::new(10, 10, 400, 300));
    }
}
