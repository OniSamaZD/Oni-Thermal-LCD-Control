"""ONI Celestial UI kit: scale, stylesheet, icons, artwork layers and small widgets shared by the Celestial shell.

Everything is sized in "reference pixels" (the 1672 x 941 reference design) and converted with px(): the Celestial
shell picks one scale per window size bucket (logical pixels, so Windows DPI scaling is already included) and is
rebuilt when the bucket changes. Stylesheets are written in reference pixels too and converted by scale_css()."""

from __future__ import annotations

import math
import random
import re
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

BG = "#0b0719"; PANEL = "#130c26"; PANEL_2 = "#1a1033"; BORDER = "#34205f"; BORDER_SOFT = "#251845"
ACCENT = "#8b5cf6"; ACCENT_2 = "#a855f7"; ACCENT_HI = "#c084fc"; TEXT = "#f4efff"; MUTED = "#a99cc9"; FAINT = "#7c6f9f"
GOOD = "#22c55e"; WARN = "#fbbf24"; BAD = "#fb7185"
PALETTE_NAMES = ("BG", "PANEL", "PANEL_2", "BORDER", "BORDER_SOFT", "ACCENT", "ACCENT_2", "ACCENT_HI", "TEXT", "MUTED", "FAINT", "GOOD", "WARN", "BAD")
_BASE_PALETTE = {name: globals()[name] for name in PALETTE_NAMES}


# ---- colour themes ----------------------------------------------------------------------------------------------------
# The modern shell is drawn in the Celestial violet. Every other ONI colour theme re-hues that design instead of having
# a second layout: colours (and artwork pixels) in the violet band are turned to the theme's hue, everything else
# (skin tones, the green/amber/red status colours, white text) stays as drawn. Monochrome takes the saturation out.
VIOLET_HUE = 262.0
THEME_HUES = {"ONI Celestial": None, "ONI Blue": (212.0, 1.0), "Crimson": (350.0, 1.0), "Cyberpunk": (183.0, 1.0),
              "Neon Purple": (286.0, 1.0), "Emerald": (158.0, 1.0), "Monochrome": (VIOLET_HUE, .1)}


class _ThemeState:
    name = "ONI Celestial"; shift = 0.0; saturation = 1.0


THEME = _ThemeState()


def _band_weight(hue: float) -> float:
    """1 inside the violet/blue band the design is drawn in (215..320 degrees), easing to 0 over 25 degrees."""
    if 215 <= hue <= 320: return 1.0
    distance = 215 - hue if hue < 215 else hue - 320
    return max(0.0, 1 - distance / 25)


def _tint_rgb(r: int, g: int, b: int) -> tuple[int, int, int]:
    if THEME.shift == 0 and THEME.saturation == 1: return r, g, b
    import colorsys
    h, l, sat = colorsys.rgb_to_hls(r / 255, g / 255, b / 255); weight = _band_weight(h * 360) if sat > .04 else 0.0
    if weight <= 0: return r, g, b
    h = (h + THEME.shift * weight / 360) % 1; sat = sat * (1 - weight * (1 - THEME.saturation))
    nr, ng, nb = colorsys.hls_to_rgb(h, l, sat); return round(nr * 255), round(ng * 255), round(nb * 255)


_TINT_CACHE: dict = {}
_THEMED_VALUES: set = set()


def tint(color: str) -> str:
    """A design colour ('#rrggbb') in the active colour theme. Palette constants are already themed and pass through."""
    if THEME.shift == 0 and THEME.saturation == 1: return color
    if color in _THEMED_VALUES: return color
    key = (THEME.name, color)
    if key not in _TINT_CACHE:
        value = color.lstrip("#")
        if len(value) != 6: return color
        r, g, b = _tint_rgb(int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)); _TINT_CACHE[key] = f"#{r:02x}{g:02x}{b:02x}"
    return _TINT_CACHE[key]


def tc(r: int, g: int, b: int, a: int = 255) -> QColor:
    """QColor(r, g, b, a) of a design colour, in the active colour theme."""
    nr, ng, nb = _tint_rgb(r, g, b); return QColor(nr, ng, nb, a)


def tint_css(css: str) -> str:
    """Every #rrggbb and rgb()/rgba() in a stylesheet, in the active colour theme."""
    if THEME.shift == 0 and THEME.saturation == 1: return css
    css = re.sub(r"#[0-9a-fA-F]{6}\b", lambda m: tint(m.group(0)), css)
    def rgba(m):
        r, g, b = _tint_rgb(int(m.group(2)), int(m.group(3)), int(m.group(4))); return f"{m.group(1)}({r}, {g}, {b}{m.group(5)})"
    return re.sub(r"(rgba?)\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*((?:,\s*[\d.]+\s*)?)\)", rgba, css)


_PIXMAP_CACHE: dict = {}


def themed_pixmap(path) -> QPixmap:
    """An artwork file re-hued for the active colour theme (cached; the Celestial theme loads the file as is)."""
    path = str(path)
    if THEME.shift == 0 and THEME.saturation == 1: return QPixmap(path)
    key = (THEME.name, path)
    if key not in _PIXMAP_CACHE:
        try:
            import numpy as np
            from PIL import Image
            from PySide6.QtGui import QImage
            with Image.open(path) as source: image = source.convert("RGBA")
            rgb = np.asarray(image.convert("RGB").convert("HSV"), dtype=np.int16).copy(); alpha = np.asarray(image)[:, :, 3]
            hue = rgb[:, :, 0].astype(np.float32) * (360 / 255); sat = rgb[:, :, 1]
            weight = np.clip(np.where((hue >= 215) & (hue <= 320), 1.0, 1 - np.minimum(np.abs(hue - 215), np.abs(hue - 320)) / 25), 0, 1)
            weight = np.where(sat > 10, weight, 0).astype(np.float32)
            rgb[:, :, 0] = np.round((hue + THEME.shift * weight) % 360 * (255 / 360)).astype(np.int16)
            rgb[:, :, 1] = np.round(sat * (1 - weight * (1 - THEME.saturation))).astype(np.int16)
            turned = Image.fromarray(rgb.astype(np.uint8), "HSV").convert("RGB"); turned.putalpha(Image.fromarray(alpha))
            data = turned.tobytes(); qimage = QImage(data, turned.width, turned.height, turned.width * 4, QImage.Format_RGBA8888).copy()
            _PIXMAP_CACHE[key] = QPixmap.fromImage(qimage)
        except Exception:
            _PIXMAP_CACHE[key] = QPixmap(path)
    return _PIXMAP_CACHE[key]


def layout_tip_css() -> str:
    """The 'use Oni maximized' hint as a glass card that matches the modern shell."""
    return tint_css(f"QFrame#layoutRecommendation {{ background: rgba(14, 9, 30, 238); border: 1px solid {_BASE_PALETTE['BORDER']}; border-radius: 10px; }}"
                    f" QFrame#layoutRecommendation QLabel {{ color: {_BASE_PALETTE['TEXT']}; background: transparent; font-size: 12px; }}"
                    f" QFrame#layoutRecommendation QToolButton {{ color: {_BASE_PALETTE['MUTED']}; background: transparent; border: none; }}")


def set_color_theme(name: str) -> bool:
    """Switch the modern shell's colours to an ONI theme. Returns True when anything changed (the shell is then rebuilt
    by its controller). Updates these module constants and the copies the page modules imported."""
    hue = THEME_HUES.get(name, THEME_HUES["ONI Blue"])
    shift, saturation = (0.0, 1.0) if hue is None else (hue[0] - VIOLET_HUE, hue[1])
    if (THEME.name, THEME.shift, THEME.saturation) == (name, shift, saturation): return False
    THEME.name, THEME.shift, THEME.saturation = name, shift, saturation
    _THEMED_VALUES.clear(); values = {key: tint(value) for key, value in _BASE_PALETTE.items()}
    globals().update(values); _THEMED_VALUES.update(v for k, v in values.items() if v != _BASE_PALETTE[k])
    for module_name in ("pages", "devices", "shell", "studio", "cinematic"):
        module = sys.modules.get(f"{__package__}.{module_name}")
        if module is None: continue
        for key, value in values.items():
            if hasattr(module, key): setattr(module, key, value)
    return True


def asset_path(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
    return base / "assets" / "ui" / "celestial" / name


CHEVRON = asset_path("chevron-down.png").as_posix()
KNOB_ON = asset_path("switch-on.png").as_posix(); KNOB_OFF = asset_path("switch-off.png").as_posix(); THERMO = asset_path("thermo.png").as_posix()
# Character faces in the artwork, as fractions of the image (measured on the assets): kept in view at every window size.
ART_W, ART_H = 1422, 190   # header.png: the reference artwork above the title card (header-hires.png: 2x Lanczos master)
HEADER_FACE = (545 / ART_W, 70 / ART_H); HEADER_FACE_BOX = (480 / ART_W, 10 / ART_H, 610 / ART_W, 125 / ART_H)
CARD_FACE = (113 / 219, 40 / 162)
DISPLAY_SHORT = {"0416:5408": "9.16\"", "0416:5302": "6.86\""}


# ---- scale ------------------------------------------------------------------------------------------------------------
class _Scale:
    value = 1.0


SCALE = _Scale()
REFERENCE_SIZE = (1672, 941)


def px(value) -> int:
    """Reference pixels -> logical pixels at the current Celestial scale."""
    scaled = float(value) * SCALE.value
    if scaled == 0: return 0
    return int(round(scaled)) if abs(scaled) >= 1 else (1 if scaled > 0 else -1)


def scale_for(width: int, height: int) -> float:
    """One scale per window size, in 0.1 steps. Logical pixels are used, so Windows DPI scaling is already applied:
    1280x800 -> 0.9, 1672x941 -> 1.0, 1920x1080 -> 1.1, 2560x1440 -> 1.5, 3840x2160 (100%) -> 2.2, 5120x1440 -> 1.5."""
    value = min(height / REFERENCE_SIZE[1], width / 1500)
    return round(max(.9, min(2.2, value)) * 10) / 10


def scale_css(text: str) -> str:
    """Scale every 'Npx' in a stylesheet (1px hairlines stay 1px)."""
    def convert(match):
        value = float(match.group(1))
        return match.group(0) if abs(value) <= 1 else f"{px(value)}px"
    return re.sub(r"(-?\d+(?:\.\d+)?)px", convert, text)


def label(text: str = "", size: float = 13, weight: int = 400, color: str | None = None, *, wrap: bool = False, rich: bool = False) -> QLabel:
    color = TEXT if color is None else (tint(color) if color.startswith("#") else color)
    widget = QLabel(text); widget.setStyleSheet(f"font-size: {px(size)}px; font-weight: {weight}; color: {color}; background: transparent;")
    if wrap: widget.setWordWrap(True)
    if rich: widget.setTextFormat(Qt.RichText)
    return widget


STYLE_TEMPLATE = """
*[celbg="true"] {{ background: {BG}; }}
#celestialRail {{ border-right: 1px solid {BORDER_SOFT}; }}
*[cel="true"] QLabel {{ color: {TEXT}; background: transparent; }}
QLabel#celMuted {{ color: {MUTED}; }}
QLabel#celFaint {{ color: {FAINT}; font-size: 11px; }}
QLabel#celSection {{ color: {TEXT}; font-size: 15px; font-weight: 600; }}
QPushButton#celNav {{ min-height: 58px; max-height: 58px; text-align: left; padding: 0; border: 1px solid transparent; border-radius: 14px; background: rgba(28, 18, 52, 150); }}
QPushButton#celNav:hover {{ background: rgba(60, 34, 110, 170); border-color: {BORDER}; }}
QPushButton#celNav:checked {{ background: transparent; border: 1px solid {ACCENT_HI}; }}
QFrame#celNavGlow {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6d28d9, stop:1 #9333ea); border: none; border-radius: 14px; }}
QPushButton#celNav:pressed {{ background: #5b21b6; }}
QPushButton#celButton {{ color: {TEXT}; background: rgba(24, 15, 46, 210); border: 1px solid {BORDER}; border-radius: 10px; padding: 8px 18px; font-size: 14px; font-weight: 600; }}
QPushButton#celTool {{ color: {TEXT}; background: rgba(24, 15, 46, 210); border: 1px solid {BORDER}; border-radius: 9px; padding: 0; min-height: 0; }}
QPushButton#celTool:checked {{ background: #5b21b6; border-color: {ACCENT_HI}; }}
QPushButton#celFlat {{ background: transparent; border: none; border-radius: 8px; padding: 0; min-height: 0; }}
QPushButton#celFlat:hover {{ background: rgba(76, 44, 140, 120); }}
QPushButton#celFlat:pressed {{ background: #4c1d95; }}
QPushButton#celFlat:checked {{ background: rgba(124, 58, 237, 150); }}
QFrame#celGroup {{ background: rgba(12, 8, 26, 200); border: 1px solid {BORDER}; border-radius: 9px; }}
QFrame#celSep {{ background: {BORDER_SOFT}; border: none; }}
QPushButton#celRow {{ color: {TEXT}; text-align: left; background: rgba(14, 9, 30, 210); border: 1px solid {BORDER}; border-radius: 10px; padding: 8px 12px; font-size: 13px; font-weight: 600; min-height: 20px; }}
QPushButton#celRow:hover {{ border-color: {ACCENT}; background: rgba(56, 32, 104, 200); }}
QPushButton#celWin {{ background: transparent; border: none; border-radius: 6px; padding: 0; min-height: 0; }}
QPushButton#celWin:hover, QPushButton#celWin[nchover="true"] {{ background: rgba(255, 255, 255, 40); }}
QPushButton#celWinClose:hover {{ background: #c42b1c; }}
QPushButton#celWinClose {{ background: transparent; border: none; border-radius: 6px; padding: 0; min-height: 0; }}
QPushButton#celButton:hover, QPushButton#celTool:hover {{ background: rgba(64, 36, 118, 220); border-color: {ACCENT}; }}
QPushButton#celButton:pressed, QPushButton#celTool:pressed {{ background: #4c1d95; }}
QPushButton#celButton:disabled, QPushButton#celTool:disabled {{ color: #5d5480; border-color: #24183f; background: rgba(20, 13, 38, 160); }}
QPushButton#celPrimary {{ color: white; border: 1px solid {ACCENT_HI}; border-radius: 10px; padding: 8px 20px; font-size: 14px; font-weight: 700;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c3aed, stop:1 #a855f7); }}
QPushButton#celPrimary:hover {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8b5cf6, stop:1 #c084fc); }}
QPushButton#celPrimary:pressed {{ background: #6d28d9; }}
QPushButton#celPrimary:disabled {{ color: #9f93c2; background: #3b2a63; border-color: #4c3a77; }}
QPushButton#celDeep {{ color: white; border: 1px solid #6d28d9; border-radius: 10px; padding: 8px 20px; font-size: 14px; font-weight: 700; background: #3b1478; }}
QPushButton#celDeep:hover {{ background: #4c1d95; border-color: {ACCENT_HI}; }}
QPushButton#celTab {{ color: {MUTED}; background: transparent; border: none; border-radius: 9px; padding: 8px 16px; font-size: 13px; font-weight: 600; }}
QPushButton#celTab:hover {{ color: {TEXT}; background: rgba(76, 44, 140, 110); }}
QPushButton#celTab:checked {{ color: white; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6d28d9, stop:1 #9333ea); }}
QFrame#celTitleCard {{ background: rgba(17, 10, 34, 236); border: 1px solid {BORDER}; border-radius: 16px; }}
QFrame#celPanel {{ background: rgba(19, 12, 38, 228); border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#celBar {{ background: rgba(19, 12, 38, 235); border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#celCard {{ background: rgba(14, 9, 30, 210); border: 1px solid {BORDER}; border-radius: 14px; }}
*[cel="true"] QComboBox, *[cel="true"] QLineEdit {{ color: {TEXT}; background: rgba(12, 8, 26, 230); border: 1px solid {BORDER}; border-radius: 8px; padding: 6px 10px; min-height: 22px; }}
*[cel="true"] QComboBox:hover, *[cel="true"] QLineEdit:focus {{ border-color: {ACCENT}; }}
*[cel="true"] QComboBox QAbstractItemView {{ color: {TEXT}; background: {PANEL_2}; selection-background-color: #5b21b6; border: 1px solid {BORDER}; }}
*[cel="true"] QComboBox::drop-down {{ border: none; width: 26px; }}
*[cel="true"] QComboBox::down-arrow {{ image: url("{CHEVRON}"); width: 12px; height: 12px; }}
*[cel="true"] QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
*[cel="true"] QScrollBar::handle:vertical {{ background: #6d28d9; border-radius: 3px; min-height: 30px; }}
*[cel="true"] QScrollBar::add-line:vertical, *[cel="true"] QScrollBar::sub-line:vertical {{ height: 0; }}
*[cel="true"] QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 2px; }}
*[cel="true"] QScrollBar::handle:horizontal {{ background: #6d28d9; border-radius: 3px; min-width: 30px; }}
*[cel="true"] QScrollBar::add-line:horizontal, *[cel="true"] QScrollBar::sub-line:horizontal {{ width: 0; }}
QListWidget#celList {{ background: transparent; border: none; outline: 0; color: {TEXT}; }}
QListWidget#celList::item {{ border: 1px solid {BORDER_SOFT}; border-radius: 10px; margin: 3px 2px; padding: 0; background: rgba(24, 15, 46, 200); }}
QListWidget#celList::item:hover {{ border-color: {ACCENT}; background: rgba(56, 32, 104, 210); }}
QListWidget#celList::item:selected {{ border-color: {ACCENT_HI}; background: rgba(91, 33, 182, 200); color: white; }}
QSlider#celSlider::groove:horizontal {{ height: 6px; border-radius: 3px; background: #2a1d4d; }}
QSlider#celSlider::sub-page:horizontal {{ border-radius: 3px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c3aed, stop:1 #c084fc); }}
QSlider#celSlider::handle:horizontal {{ width: 16px; margin: -6px 0; border-radius: 8px; background: white; border: 2px solid {ACCENT}; }}
QProgressBar#celMeter {{ background: #241843; border: none; border-radius: 3px; max-height: 6px; }}
QProgressBar#celMeter::chunk {{ border-radius: 3px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6d28d9, stop:1 #c084fc); }}
QCheckBox#celSwitch {{ color: {TEXT}; spacing: 10px; }}
QCheckBox#celSwitch::indicator {{ width: 38px; height: 20px; border-radius: 10px; background: #2a1d4d; border: 1px solid {BORDER}; }}
QCheckBox#celSwitch::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT_HI}; image: url("{KNOB_ON}"); }}
QCheckBox#celSwitch::indicator:unchecked {{ image: url("{KNOB_OFF}"); }}
QCheckBox#celSwitch::indicator:disabled {{ background: #2a1d4d; border: 1px solid {BORDER}; }}
QFrame#celTile {{ background: rgba(14, 9, 30, 215); border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#celTile:hover {{ border-color: {ACCENT}; }}
QFrame#celTileActive {{ background: rgba(46, 22, 92, 220); border: 1px solid {ACCENT_HI}; border-radius: 12px; }}
QPushButton#celLink {{ color: {ACCENT_HI}; background: transparent; border: none; font-size: 13px; font-weight: 600; padding: 4px 6px; min-height: 0; }}
QPushButton#celLink:hover {{ color: white; }}
QPushButton#celChip {{ color: {MUTED}; background: rgba(20, 13, 40, 200); border: 1px solid {BORDER}; border-radius: 9px; padding: 6px 14px; font-size: 13px; font-weight: 600; min-height: 0; }}
QPushButton#celChip:hover {{ color: {TEXT}; border-color: {ACCENT}; }}
QPushButton#celChip:checked {{ color: white; border-color: {ACCENT_HI}; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6d28d9, stop:1 #9333ea); }}
QPushButton#celDanger {{ color: #ffd5dc; background: rgba(60, 14, 30, 200); border: 1px solid #7f1d3a; border-radius: 10px; padding: 8px 18px; font-size: 14px; font-weight: 600; }}
QPushButton#celDanger:hover {{ background: #7f1d3a; }}
*[cel="true"] QCheckBox {{ color: {TEXT}; font-size: 13px; spacing: 10px; background: transparent; }}
*[cel="true"] QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid {BORDER}; background: rgba(12, 8, 26, 230); }}
*[cel="true"] QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT_HI}; }}
*[cel="true"] QComboBox, *[cel="true"] QLineEdit {{ font-size: 13px; }}
*[cel="true"] QComboBox QAbstractItemView {{ font-size: 13px; }}
*[cel="true"] QToolTip {{ color: {TEXT}; background: {PANEL_2}; border: 1px solid {BORDER}; }}
QListWidget#celGrid {{ background: transparent; border: none; outline: 0; color: {TEXT}; font-size: 12px; }}
QListWidget#celGrid::item {{ border: 1px solid {BORDER_SOFT}; border-radius: 10px; background: rgba(20, 13, 40, 200); color: {TEXT}; }}
QListWidget#celGrid::item:hover {{ border-color: {ACCENT}; }}
QListWidget#celGrid::item:selected {{ border-color: {ACCENT_HI}; background: rgba(91, 33, 182, 170); color: white; }}
QScrollArea#celScroll, QScrollArea#celScroll > QWidget > QWidget {{ background: transparent; border: none; }}
*[cel="true"] QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
*[cel="true"] QScrollBar::handle:vertical {{ background: #6d28d9; border-radius: 3px; min-height: 30px; }}
*[cel="true"] QScrollBar::add-line:vertical, *[cel="true"] QScrollBar::sub-line:vertical {{ height: 0; }}
QFrame#celPanel[selected="true"] {{ border: 1px solid {ACCENT_HI}; }}
QLabel#celPill {{ font-size: 12px; font-weight: 500; color: #ddd3fb; padding: 3px 10px; border-radius: 9px; border: 1px solid {BORDER}; background: rgba(32, 20, 62, 210); }}
QLabel#celPillStrong {{ font-size: 12px; font-weight: 600; color: white; padding: 3px 10px; border-radius: 9px; border: 1px solid {ACCENT_HI}; background: #5b21b6; }}
QFrame#celDevice {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(30, 17, 60, 236), stop:1 rgba(14, 9, 30, 236)); border: 1px solid {BORDER}; border-radius: 16px; }}
QFrame#celDevice:hover {{ border-color: {ACCENT}; }}
QFrame#celDevice[offline="true"] {{ background: rgba(14, 9, 30, 205); border: 1px solid {BORDER_SOFT}; }}
QFrame#celDevice[selected="true"] {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(70, 30, 135, 236), stop:1 rgba(20, 11, 42, 236)); border: 1px solid {ACCENT_HI}; }}
QPushButton#celNav[compact="true"] {{ min-height: 44px; max-height: 44px; }}
QFrame#celHost {{ background: rgba(14, 9, 30, 200); border: 1px solid {BORDER}; border-radius: 14px; }}
"""


# ---- icons: original line glyphs drawn with QPainter (crisp at any DPI, no third-party icon assets) -------------
def _glyph(painter: QPainter, name: str, r: QRectF) -> None:
    x, y, w, h = r.x(), r.y(), r.width(), r.height(); cx, cy = r.center().x(), r.center().y()
    p = QPainterPath()
    if name == "home":
        p.moveTo(x + w * .12, cy - h * .02); p.lineTo(cx, y + h * .14); p.lineTo(x + w * .88, cy - h * .02)
        p.addRoundedRect(QRectF(x + w * .24, cy - h * .06, w * .52, h * .44), 3, 3); p.addRect(QRectF(cx - w * .08, cy + h * .14, w * .16, h * .24))
    elif name == "studio":
        p.addRoundedRect(QRectF(x + w * .1, y + h * .18, w * .8, h * .58), 4, 4); p.moveTo(x + w * .22, y + h * .64); p.lineTo(x + w * .42, y + h * .44); p.lineTo(x + w * .56, y + h * .56); p.lineTo(x + w * .72, y + h * .36)
        p.moveTo(cx - w * .16, y + h * .88); p.lineTo(cx + w * .16, y + h * .88)
    elif name == "studio2":   # needle gauge: dial arc, needle and hub
        p.arcMoveTo(QRectF(x + w * .14, y + h * .2, w * .72, w * .72), 200); p.arcTo(QRectF(x + w * .14, y + h * .2, w * .72, w * .72), 200, -220)
        p.moveTo(cx, y + h * .56); p.lineTo(x + w * .7, y + h * .34); p.addEllipse(QPointF(cx, y + h * .56), w * .06, w * .06)
        p.moveTo(x + w * .24, y + h * .86); p.lineTo(x + w * .76, y + h * .86)
    elif name == "media":
        p.addRoundedRect(QRectF(x + w * .12, y + h * .2, w * .76, h * .6), 4, 4); p.addEllipse(QPointF(x + w * .34, y + h * .4), w * .07, w * .07)
        p.moveTo(x + w * .16, y + h * .74); p.lineTo(x + w * .42, y + h * .52); p.lineTo(x + w * .58, y + h * .64); p.lineTo(x + w * .84, y + h * .44)
    elif name == "themes":
        for i in range(6):
            a = math.tau * i / 6; p.addEllipse(QPointF(cx + math.cos(a) * w * .26, cy + math.sin(a) * h * .26), w * .1, w * .1)
        p.addEllipse(QPointF(cx, cy), w * .12, w * .12)
    elif name == "profiles":
        for i in range(3):
            o = h * (.22 + i * .2); p.moveTo(x + w * .14, y + o + h * .08); p.lineTo(cx, y + o - h * .04); p.lineTo(x + w * .86, y + o + h * .08); p.lineTo(cx, y + o + h * .2); p.closeSubpath()
    elif name == "monitor":
        p.addRoundedRect(QRectF(x + w * .2, y + h * .2, w * .6, h * .6), 4, 4); p.addRect(QRectF(x + w * .36, y + h * .36, w * .28, h * .28))
        for k in (.32, .5, .68):
            p.moveTo(x + w * k, y + h * .08); p.lineTo(x + w * k, y + h * .2); p.moveTo(x + w * k, y + h * .8); p.lineTo(x + w * k, y + h * .92)
            p.moveTo(x + w * .08, y + h * k); p.lineTo(x + w * .2, y + h * k); p.moveTo(x + w * .8, y + h * k); p.lineTo(x + w * .92, y + h * k)
    elif name == "performance":
        p.moveTo(cx, y + h * .12); p.lineTo(x + w * .88, y + h * .84); p.lineTo(x + w * .12, y + h * .84); p.closeSubpath()
        p.moveTo(cx, y + h * .42); p.lineTo(cx, y + h * .62); p.addEllipse(QPointF(cx, y + h * .72), 1.2, 1.2)
    elif name == "settings":
        for i in range(8):
            a = math.tau * i / 8; p.moveTo(cx + math.cos(a) * w * .26, cy + math.sin(a) * h * .26); p.lineTo(cx + math.cos(a) * w * .38, cy + math.sin(a) * h * .38)
        p.addEllipse(QPointF(cx, cy), w * .27, w * .27); p.addEllipse(QPointF(cx, cy), w * .11, w * .11)
    elif name == "plus":
        p.addEllipse(QPointF(cx, cy), w * .38, w * .38); p.moveTo(cx - w * .18, cy); p.lineTo(cx + w * .18, cy); p.moveTo(cx, cy - h * .18); p.lineTo(cx, cy + h * .18)
    elif name == "image":
        p.addRoundedRect(QRectF(x + w * .14, y + h * .18, w * .72, h * .64), 3, 3); p.moveTo(x + w * .2, y + h * .74); p.lineTo(x + w * .44, y + h * .5); p.lineTo(x + w * .6, y + h * .62); p.lineTo(x + w * .8, y + h * .44)
    elif name == "template":
        for dx in (0, .4):
            for dy in (0, .4): p.addRoundedRect(QRectF(x + w * (.14 + dx), y + h * (.14 + dy), w * .32, h * .32), 2, 2)
    elif name == "folder":
        p.moveTo(x + w * .1, y + h * .3); p.lineTo(x + w * .38, y + h * .3); p.lineTo(x + w * .46, y + h * .4); p.lineTo(x + w * .9, y + h * .4); p.lineTo(x + w * .9, y + h * .78); p.lineTo(x + w * .1, y + h * .78); p.closeSubpath()
    elif name == "monitor-screen":
        p.addRoundedRect(QRectF(x + w * .12, y + h * .18, w * .76, h * .5), 3, 3); p.moveTo(cx, y + h * .68); p.lineTo(cx, y + h * .82); p.moveTo(cx - w * .16, y + h * .82); p.lineTo(cx + w * .16, y + h * .82)
    elif name == "play":
        p.moveTo(x + w * .3, y + h * .2); p.lineTo(x + w * .8, cy); p.lineTo(x + w * .3, y + h * .8); p.closeSubpath()
    elif name == "pause":
        p.addRect(QRectF(x + w * .28, y + h * .2, w * .14, h * .6)); p.addRect(QRectF(x + w * .58, y + h * .2, w * .14, h * .6))
    elif name == "step":
        p.moveTo(x + w * .22, y + h * .22); p.lineTo(x + w * .62, cy); p.lineTo(x + w * .22, y + h * .78); p.closeSubpath(); p.moveTo(x + w * .74, y + h * .22); p.lineTo(x + w * .74, y + h * .78)
    elif name == "check":
        p.moveTo(x + w * .18, cy); p.lineTo(x + w * .42, y + h * .74); p.lineTo(x + w * .84, y + h * .28)
    elif name == "undo":
        p.moveTo(x + w * .3, y + h * .3); p.lineTo(x + w * .14, y + h * .46); p.lineTo(x + w * .3, y + h * .62); p.moveTo(x + w * .14, y + h * .46); p.cubicTo(x + w * .6, y + h * .3, x + w * .9, y + h * .6, x + w * .7, y + h * .8)
    elif name == "redo":
        p.moveTo(x + w * .7, y + h * .3); p.lineTo(x + w * .86, y + h * .46); p.lineTo(x + w * .7, y + h * .62); p.moveTo(x + w * .86, y + h * .46); p.cubicTo(x + w * .4, y + h * .3, x + w * .1, y + h * .6, x + w * .3, y + h * .8)
    elif name == "minus":
        p.moveTo(x + w * .24, cy); p.lineTo(x + w * .76, cy)
    elif name == "fit":
        for sx, sy in ((0, 0), (1, 0), (0, 1), (1, 1)):
            ox, oy = x + w * (.16 if sx == 0 else .84), y + h * (.16 if sy == 0 else .84); dx, dy = (w * .2 if sx == 0 else -w * .2), (h * .2 if sy == 0 else -h * .2)
            p.moveTo(ox + dx, oy); p.lineTo(ox, oy); p.lineTo(ox, oy + dy)
    elif name == "grid":
        for dx in (0, .36):
            for dy in (0, .36): p.addRect(QRectF(x + w * (.16 + dx), y + h * (.16 + dy), w * .3, h * .3))
    elif name in {"canvas", "layers", "layouts", "effects", "animations", "widgets"}:
        if name == "canvas": p.moveTo(x + w * .14, y + h * .34); p.lineTo(cx, y + h * .16); p.lineTo(x + w * .86, y + h * .34); p.lineTo(cx, y + h * .52); p.closeSubpath(); p.moveTo(x + w * .14, y + h * .56); p.lineTo(cx, y + h * .74); p.lineTo(x + w * .86, y + h * .56)
        if name == "widgets": p.addRoundedRect(QRectF(x + w * .16, y + h * .16, w * .68, h * .68), 4, 4); p.addEllipse(QPointF(cx, cy), w * .16, w * .16)
        if name == "layers":
            for k in (.28, .5, .72): p.addRoundedRect(QRectF(x + w * .16, y + h * (k - .08), w * .68, h * .16), 2, 2)
        if name == "layouts": p.addRoundedRect(QRectF(x + w * .14, y + h * .16, w * .72, h * .68), 3, 3); p.moveTo(x + w * .42, y + h * .16); p.lineTo(x + w * .42, y + h * .84); p.moveTo(x + w * .42, cy); p.lineTo(x + w * .86, cy)
        if name == "effects": p.moveTo(x + w * .2, y + h * .82); p.lineTo(x + w * .52, y + h * .18); p.moveTo(x + w * .38, y + h * .5); p.lineTo(x + w * .82, y + h * .5); p.moveTo(x + w * .62, y + h * .62); p.lineTo(x + w * .82, y + h * .84)
        if name == "animations": p.moveTo(x + w * .26, y + h * .2); p.lineTo(x + w * .8, cy); p.lineTo(x + w * .26, y + h * .8); p.closeSubpath()
    elif name in {"text", "gauge", "graph", "clock", "shape", "video"}:
        if name == "text": p.moveTo(x + w * .2, y + h * .24); p.lineTo(x + w * .8, y + h * .24); p.moveTo(cx, y + h * .24); p.lineTo(cx, y + h * .8)
        if name == "gauge": p.arcMoveTo(QRectF(x + w * .14, y + h * .2, w * .72, h * .72), 200); p.arcTo(QRectF(x + w * .14, y + h * .2, w * .72, h * .72), 200, -220); p.moveTo(cx, cy + h * .06); p.lineTo(x + w * .68, y + h * .38)
        if name == "graph": p.moveTo(x + w * .14, y + h * .14); p.lineTo(x + w * .14, y + h * .86); p.lineTo(x + w * .86, y + h * .86); p.moveTo(x + w * .2, y + h * .7); p.lineTo(x + w * .42, y + h * .46); p.lineTo(x + w * .58, y + h * .58); p.lineTo(x + w * .82, y + h * .26)
        if name == "clock": p.addEllipse(QPointF(cx, cy), w * .36, w * .36); p.moveTo(cx, cy); p.lineTo(cx, y + h * .28); p.moveTo(cx, cy); p.lineTo(x + w * .66, y + h * .6)
        if name == "shape": p.moveTo(cx, y + h * .14); p.lineTo(x + w * .86, cy); p.lineTo(cx, y + h * .86); p.lineTo(x + w * .14, cy); p.closeSubpath()
        if name == "video": p.addRoundedRect(QRectF(x + w * .12, y + h * .24, w * .52, h * .52), 3, 3); p.moveTo(x + w * .64, y + h * .4); p.lineTo(x + w * .88, y + h * .28); p.lineTo(x + w * .88, y + h * .72); p.lineTo(x + w * .64, y + h * .6)
    if name == "bell":
        p.moveTo(x + w * .26, y + h * .7); p.cubicTo(x + w * .3, y + h * .62, x + w * .28, y + h * .2, cx, y + h * .2); p.cubicTo(x + w * .72, y + h * .2, x + w * .7, y + h * .62, x + w * .74, y + h * .7); p.closeSubpath()
        p.moveTo(cx - w * .08, y + h * .8); p.lineTo(cx + w * .08, y + h * .8)
    elif name == "win-min": p.moveTo(x + w * .22, cy); p.lineTo(x + w * .78, cy)
    elif name == "win-max": p.addRect(QRectF(x + w * .24, y + h * .24, w * .52, h * .52))
    elif name == "win-restore": p.addRect(QRectF(x + w * .22, y + h * .34, w * .44, h * .44)); p.moveTo(x + w * .36, y + h * .34); p.lineTo(x + w * .36, y + h * .2); p.lineTo(x + w * .8, y + h * .2); p.lineTo(x + w * .8, y + h * .64); p.lineTo(x + w * .66, y + h * .64)
    elif name == "win-close": p.moveTo(x + w * .24, y + h * .24); p.lineTo(x + w * .76, y + h * .76); p.moveTo(x + w * .76, y + h * .24); p.lineTo(x + w * .24, y + h * .76)
    elif name == "loop":
        p.moveTo(x + w * .2, cy + h * .04); p.lineTo(x + w * .2, y + h * .34); p.lineTo(x + w * .74, y + h * .34); p.moveTo(x + w * .62, y + h * .22); p.lineTo(x + w * .76, y + h * .34); p.lineTo(x + w * .62, y + h * .46)
        p.moveTo(x + w * .8, cy - h * .04); p.lineTo(x + w * .8, y + h * .66); p.lineTo(x + w * .26, y + h * .66); p.moveTo(x + w * .38, y + h * .54); p.lineTo(x + w * .24, y + h * .66); p.lineTo(x + w * .38, y + h * .78)
    elif name == "volume":
        p.moveTo(x + w * .14, y + h * .4); p.lineTo(x + w * .3, y + h * .4); p.lineTo(x + w * .5, y + h * .22); p.lineTo(x + w * .5, y + h * .78); p.lineTo(x + w * .3, y + h * .6); p.lineTo(x + w * .14, y + h * .6); p.closeSubpath()
        p.arcMoveTo(QRectF(x + w * .4, y + h * .32, w * .28, h * .36), -50); p.arcTo(QRectF(x + w * .4, y + h * .32, w * .28, h * .36), -50, 100)
        p.arcMoveTo(QRectF(x + w * .36, y + h * .18, w * .5, h * .64), -55); p.arcTo(QRectF(x + w * .36, y + h * .18, w * .5, h * .64), -55, 110)
    elif name == "pulse":
        p.moveTo(x + w * .06, cy); p.lineTo(x + w * .3, cy); p.lineTo(x + w * .4, y + h * .2); p.lineTo(x + w * .56, y + h * .82); p.lineTo(x + w * .66, cy); p.lineTo(x + w * .94, cy)
    elif name == "chevron-right": p.moveTo(x + w * .38, y + h * .22); p.lineTo(x + w * .66, cy); p.lineTo(x + w * .38, y + h * .78)
    elif name == "move":
        p.moveTo(cx, y + h * .12); p.lineTo(cx, y + h * .88); p.moveTo(x + w * .12, cy); p.lineTo(x + w * .88, cy)
        for a, b, c in (((cx - w * .1, y + h * .24), (cx, y + h * .12), (cx + w * .1, y + h * .24)), ((cx - w * .1, y + h * .76), (cx, y + h * .88), (cx + w * .1, y + h * .76)),
                        ((x + w * .24, cy - h * .1), (x + w * .12, cy), (x + w * .24, cy + h * .1)), ((x + w * .76, cy - h * .1), (x + w * .88, cy), (x + w * .76, cy + h * .1))):
            p.moveTo(*a); p.lineTo(*b); p.lineTo(*c)
    elif name == "square": p.addRoundedRect(QRectF(x + w * .2, y + h * .2, w * .6, h * .6), 2, 2)
    elif name == "sparkle":
        p.moveTo(cx, y + h * .1); p.quadTo(cx, cy, x + w * .9, cy); p.quadTo(cx, cy, cx, y + h * .9); p.quadTo(cx, cy, x + w * .1, cy); p.quadTo(cx, cy, cx, y + h * .1)
    elif name == "thermo":
        p.addRoundedRect(QRectF(cx - w * .1, y + h * .1, w * .2, h * .56), w * .1, w * .1); p.addEllipse(QPointF(cx, y + h * .74), w * .16, w * .16)
    elif name in ("sliders", "displays"):
        for k, knob in ((.3, .36), (.5, .66), (.7, .44)):
            p.moveTo(x + w * .14, y + h * k); p.lineTo(x + w * .86, y + h * k); p.addEllipse(QPointF(x + w * knob, y + h * k), w * .07, w * .07)
    elif name == "devices":   # a wide and a compact panel: the two verified LCD formats
        p.addRoundedRect(QRectF(x + w * .06, y + h * .2, w * .62, h * .24), 2, 2); p.addRoundedRect(QRectF(x + w * .3, y + h * .52, w * .48, h * .28), 2, 2)
        p.moveTo(x + w * .86, y + h * .3); p.lineTo(x + w * .94, y + h * .3); p.moveTo(x + w * .86, y + h * .66); p.lineTo(x + w * .94, y + h * .66)
    painter.drawPath(p)


def celestial_icon(name: str, size: int = 22, color: str | None = None, *, filled: bool = False) -> QIcon:
    color = TEXT if color is None else (tint(color) if color.startswith("#") else color)
    pixmap = QPixmap(size * 2, size * 2); pixmap.fill(Qt.transparent); pixmap.setDevicePixelRatio(2)
    painter = QPainter(pixmap); painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor(color), max(1.4, size / 14), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(QColor(color) if filled else Qt.NoBrush)
    _glyph(painter, name, QRectF(1, 1, size - 2, size - 2)); painter.end()
    return QIcon(pixmap)




def stylesheet() -> str:
    """The Celestial stylesheet at the current scale."""
    colors = dict(_BASE_PALETTE, CHEVRON=CHEVRON, KNOB_ON=KNOB_ON, KNOB_OFF=KNOB_OFF)   # design colours; tint_css themes them once
    return scale_css(tint_css(STYLE_TEMPLATE.format(**colors)))


def grid_tile() -> QPixmap:
    """Dark canvas backdrop with a faint grid, as behind the reference canvas."""
    step = max(12, px(24)); tile = QPixmap(step, step); tile.fill(QColor(tint("#0b0718"))); painter = QPainter(tile); painter.setPen(QPen(tc(46, 30, 84, 150), 1))
    painter.drawLine(0, 0, step - 1, 0); painter.drawLine(0, 0, 0, step - 1); painter.end(); return tile


def media_path_for(theme, asset_root):
    from ..theme_media import media_path
    return media_path(theme, asset_root) if theme is not None else None


class IconTile(QWidget):
    """Rounded, glowing icon square used in the navigation rail and the widget list (size in logical pixels)."""
    def __init__(self, name: str, size: int, parent=None):
        super().__init__(parent); self.name = name; self.active = False; self.setFixedSize(size, size); self.setAttribute(Qt.WA_TransparentForMouseEvents)

    _cache: dict = {}   # (name, active, w, h, dpr) -> pixmap, shared by all tiles: the look depends on nothing else

    def _render(self, painter, w, h):
        painter.setRenderHint(QPainter.Antialiasing); r = QRectF(0, 0, w, h).adjusted(1, 1, -1, -1); radius = r.width() * .25
        gradient = QLinearGradient(r.topLeft(), r.bottomRight())
        gradient.setColorAt(0, QColor(tint("#7c3aed" if self.active else "#2a1752"))); gradient.setColorAt(1, QColor(tint("#a855f7" if self.active else "#160d2e")))
        painter.setBrush(gradient); painter.setPen(QPen(QColor(ACCENT_HI if self.active else BORDER), 1)); painter.drawRoundedRect(r, radius, radius)
        painter.setPen(QPen(QColor(tint("#ffffff") if self.active else ACCENT_HI), max(1.5, r.width() / 24), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); painter.setBrush(Qt.NoBrush)
        inset = r.width() * .24; _glyph(painter, self.name, r.adjusted(inset, inset, -inset, -inset)); painter.end()

    def paintEvent(self, _event):
        # performance (2026-11-10): every tile in a scrolled page repainted its gradient + glyph paths on each scroll
        # step (~19 tiles per frame on Celestial Home); now drawn once per look and copied
        w, h, ratio = self.width(), self.height(), self.devicePixelRatioF(); key = (self.name, bool(self.active), w, h, ratio)
        sprite = IconTile._cache.get(key)
        if sprite is None:
            if len(IconTile._cache) > 256: IconTile._cache.clear()
            sprite = QPixmap(max(1, round(w * ratio)), max(1, round(h * ratio))); sprite.setDevicePixelRatio(ratio); sprite.fill(Qt.transparent)
            self._render(QPainter(sprite), w, h); IconTile._cache[key] = sprite
        painter = QPainter(self); painter.drawPixmap(0, 0, sprite); painter.end()


class NavButton(QPushButton):
    def __init__(self, icon: str, title: str, subtitle: str, parent=None):
        super().__init__(parent); self.setObjectName("celNav"); self.setCheckable(True); self.setFixedHeight(px(60)); self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"{title} — {subtitle}"); self.setAccessibleName(title)
        row = QHBoxLayout(self); row.setContentsMargins(px(10), px(8), px(10), px(8)); row.setSpacing(px(12))
        self.tile = IconTile(icon, px(42)); row.addWidget(self.tile)
        text = QVBoxLayout(); text.setSpacing(px(1)); self.title = label(title, 15, 600, "white"); self.subtitle = label(subtitle, 11, 400, MUTED)
        for item in (self.title, self.subtitle): item.setAttribute(Qt.WA_TransparentForMouseEvents)
        text.addWidget(self.title); text.addWidget(self.subtitle); row.addLayout(text, 1)
        self.toggled.connect(self._toggled)

    def set_compact(self, on: bool):
        """Short windows: one-line destinations so every rail item stays reachable."""
        if bool(self.property("compact")) == on: return
        self.setProperty("compact", on); self.setFixedHeight(px(46 if on else 60)); self.subtitle.setVisible(not on); self.tile.setFixedSize(px(34 if on else 42), px(34 if on else 42))
        self.style().unpolish(self); self.style().polish(self)

    def _toggled(self, on: bool):
        self.tile.active = on; self.tile.update(); self.subtitle.setStyleSheet(f"font-size: {px(11)}px; color: {'#ede4ff' if on else MUTED}; background: transparent;")


class ArtLabel(QWidget):
    """Draws an artwork asset with cover scaling, rounded corners and optional fades.

    The image is only ever scaled uniformly (never stretched or squashed). `focus` is the point of interest in the
    source (the character's face) as fractions of its width/height; it keeps the same relative position in the widget
    at every size, and `keep` (a fraction box) stays fully visible whenever it fits."""
    def __init__(self, asset: str, *, radius: int = 14, fade_left: bool = False, fade_bottom: bool = False, focus: tuple[float, float] = (.5, .5),
                 keep: tuple[float, float, float, float] | None = None, parent=None):
        super().__init__(parent); self.pixmap = themed_pixmap((asset_path(asset))); self.radius = radius; self.fade_left = fade_left; self.fade_bottom = fade_bottom
        self.focus = focus; self.keep = keep; self._scaled = None; self._scaled_for = QSize()

    def art_rect(self, width: float | None = None, height: float | None = None) -> QRectF:
        width = float(self.width() if width is None else width); height = float(self.height() if height is None else height)
        if self.pixmap.isNull() or width <= 0 or height <= 0: return QRectF()
        scale = max(width / self.pixmap.width(), height / self.pixmap.height())
        drawn_w, drawn_h = self.pixmap.width() * scale, self.pixmap.height() * scale
        fx, fy = self.focus; x, y = fx * (width - drawn_w), fy * (height - drawn_h)
        if self.keep is not None:
            x0, y0, x1, y1 = self.keep; x = fit_axis(x, width, drawn_w, x0, x1); y = fit_axis(y, height, drawn_h, y0, y1)
        return QRectF(x, y, drawn_w, drawn_h)

    def paintEvent(self, _event):
        painter = QPainter(self); painter.setRenderHint(QPainter.Antialiasing); painter.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = QRectF(self.rect()); clip = QPainterPath(); clip.addRoundedRect(rect, self.radius, self.radius); painter.setClipPath(clip)
        painter.fillRect(rect, QColor(BG)); target = self.art_rect()
        if not target.isEmpty():
            ratio = self.devicePixelRatioF(); wanted = QSize(round(target.width() * ratio), round(target.height() * ratio))
            if self._scaled is None or self._scaled_for != wanted:
                self._scaled = self.pixmap.scaled(wanted, Qt.KeepAspectRatio, Qt.SmoothTransformation); self._scaled.setDevicePixelRatio(ratio); self._scaled_for = wanted
            painter.drawPixmap(target.topLeft(), self._scaled)
        if self.fade_left:
            g = QLinearGradient(0, 0, rect.width() * .42, 0); g.setColorAt(0, tc(11, 7, 25, 235)); g.setColorAt(1, tc(11, 7, 25, 0)); painter.fillRect(rect, g)
        if self.fade_bottom:
            g = QLinearGradient(0, rect.height() * .62, 0, rect.height()); g.setColorAt(0, tc(11, 7, 25, 0)); g.setColorAt(1, tc(11, 7, 25, 255)); painter.fillRect(rect, g)
        painter.end()


def fit_axis(offset, view, drawn, lo, hi):
    """Shift along one axis so the kept span [lo, hi] is fully visible (centred when it is larger than the view),
    while the image still covers the whole view."""
    span = (hi - lo) * drawn
    if span <= view: offset = min(max(offset, -lo * drawn), view - hi * drawn)
    else: offset = view / 2 - (lo + hi) / 2 * drawn
    return min(0.0, max(view - drawn, offset))


class BannerArt(QWidget):
    """The Celestial banner: a night sky layer plus the character artwork as an independent, controlled layer.

    * The artwork is scaled uniformly from the band height (never stretched), and never beyond MAX_ART_SCALE of the
      reference, so on 4K / ultrawide windows the character does not balloon or blur.
    * When the window is wider than the artwork, the art is centred and the procedural night sky continues on both
      sides behind soft edge fades (no stretching, no repeated tiles); when narrower, it is cropped around the face
      (HEADER_FACE / HEADER_FACE_BOX keep the whole face visible).
    * The face sits in the top part of the band, above `clear_from` (where the title card and controls begin), so the
      character never covers buttons or important text."""
    MAX_ART_SCALE = 2.0   # absolute, relative to the 1422 x 190 crop (1:1 of the 2x Lanczos master): no blur, no ballooning

    def __init__(self, art_height: int, parent=None):
        super().__init__(parent); self.band_height = art_height; self.source = themed_pixmap((asset_path("header.png"))); self.source2x = themed_pixmap((asset_path("header-hires.png")))
        for master in (self.source, self.source2x): master.setDevicePixelRatio(1)   # sizes below are device pixels
        self.compact = False; self.inset = 0; self._cache_key = None; self._cache = None; self.setAttribute(Qt.WA_TransparentForMouseEvents, False)

    def art_geometry(self, width: float | None = None) -> QRectF:
        width = float(self.width() if width is None else width); band = float(self.band_height)
        if width <= 0 or band <= 0: return QRectF()
        k = min(band / ART_H, self.MAX_ART_SCALE)
        drawn_w, drawn_h = ART_W * k, ART_H * k
        if drawn_w >= width:
            x = fit_axis(HEADER_FACE[0] * (width - drawn_w), width, drawn_w, HEADER_FACE_BOX[0], HEADER_FACE_BOX[2])
        else:
            x = (width - drawn_w) / 2
        return QRectF(x, 0, drawn_w, drawn_h)

    def _render(self) -> QPixmap:
        ratio = self.devicePixelRatioF(); size = self.size(); canvas = QPixmap(round(size.width() * ratio), round(size.height() * ratio)); canvas.setDevicePixelRatio(ratio)
        canvas.fill(QColor(BG)); painter = QPainter(canvas); painter.setRenderHint(QPainter.Antialiasing); painter.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = QRectF(0, 0, size.width(), size.height())
        sky = QLinearGradient(0, 0, 0, rect.height()); sky.setColorAt(0, QColor(tint("#140b2e"))); sky.setColorAt(.6, QColor(tint("#0f0824"))); sky.setColorAt(1, QColor(BG)); painter.fillRect(rect, sky)
        for fx, fy, radius, color in ((.12, .1, .35, tc(124, 58, 237, 55)), (.86, .05, .3, tc(192, 132, 252, 45)), (.5, .9, .5, tc(91, 33, 182, 30))):
            glow = QRadialGradient(rect.width() * fx, rect.height() * fy, max(rect.width(), rect.height()) * radius); glow.setColorAt(0, color); glow.setColorAt(1, QColor(color.red(), color.green(), color.blue(), 0)); painter.fillRect(rect, glow)
        art = self.art_geometry(rect.width())
        if not art.isEmpty() and art.width() < rect.width() - 1:
            # Ambient layer for windows wider than the artwork: the same picture reduced to a few pixels and enlarged
            # again (uniform scale, so naturally blurred and never stretched) gives the sky the artwork's own colours.
            tiny = self.source.scaled(48, 7, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            ambient = tiny.scaled(QSize(round(rect.width() * ratio), round(art.height() * 1.25 * ratio)), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation); ambient.setDevicePixelRatio(ratio)
            painter.setOpacity(.5); painter.drawPixmap(QPointF((rect.width() - ambient.width() / ratio) / 2, 0), ambient); painter.setOpacity(1)
        stars = random.Random(4711)
        for _ in range(int(rect.width() * rect.height() / 2600)):
            x = stars.random() * rect.width(); y = stars.random() * rect.height() * .8; alpha = int(40 + stars.random() * 150); radius = .5 + stars.random() * 1.1
            painter.setPen(Qt.NoPen); painter.setBrush(tc(230, 220, 255, alpha)); painter.drawEllipse(QPointF(x, y), radius, radius)
        if not art.isEmpty():
            master = self.source2x if (art.height() * ratio > ART_H * 1.05 and not self.source2x.isNull()) else self.source
            scaled = master.scaled(QSize(round(art.width() * ratio), round(art.height() * ratio)), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(1)
            if art.width() < rect.width() - 1:   # soft side edges where the sky continues
                faded = QPixmap(scaled.size()); faded.setDevicePixelRatio(1); faded.fill(Qt.transparent); fp = QPainter(faded); fp.drawPixmap(0, 0, scaled)
                fp.setCompositionMode(QPainter.CompositionMode_DestinationIn); edge = QLinearGradient(0, 0, faded.width(), 0)
                edge.setColorAt(0, tc(0, 0, 0, 0)); edge.setColorAt(.12, tc(0, 0, 0, 255)); edge.setColorAt(.88, tc(0, 0, 0, 255)); edge.setColorAt(1, tc(0, 0, 0, 0))
                fp.fillRect(faded.rect(), edge); fp.end(); scaled = faded
            scaled.setDevicePixelRatio(ratio); painter.drawPixmap(art.topLeft(), scaled)
            bottom = min(art.bottom(), rect.height()); fade_top = art.top() + art.height() * .74
            g = QLinearGradient(0, fade_top, 0, max(fade_top + 1, bottom)); g.setColorAt(0, tc(15, 8, 36, 0)); g.setColorAt(1, tc(15, 8, 36, 255))
            painter.fillRect(QRectF(0, fade_top, rect.width(), bottom - fade_top + 1), g)
        if self.compact:   # compact banners carry the page title on the left: keep it readable over the artwork
            side = QLinearGradient(self.inset, 0, self.inset + min(rect.width() * .5, 760 * SCALE.value), 0); side.setColorAt(0, tc(11, 7, 25, 225)); side.setColorAt(.55, tc(11, 7, 25, 150)); side.setColorAt(1, tc(11, 7, 25, 0))
            painter.fillRect(QRectF(0, 0, rect.width(), rect.height()), side)
        low = QLinearGradient(0, rect.height() * .55, 0, rect.height()); low.setColorAt(0, tc(11, 7, 25, 0)); low.setColorAt(1, tc(11, 7, 25, 255))
        painter.fillRect(QRectF(0, rect.height() * .55, rect.width(), rect.height() * .45 + 1), low)
        painter.end(); return canvas

    def paintEvent(self, _event):
        # Full (Home/Studio) and compact (other pages) banners alternate on every page switch: keep the last few
        # renders (a 5120 x 525 render takes tens of ms; each cached one is ~10 MB at ultrawide) instead of one.
        key = (self.width(), self.height(), self.devicePixelRatioF(), SCALE.value, self.compact, self.inset)
        cache = self.__dict__.setdefault("_renders", {})
        if key in cache: self._cache = cache.pop(key)
        elif key != self._cache_key: self._cache = self._render()
        cache[key] = self._cache; self._cache_key = key
        while len(cache) > 3: cache.pop(next(iter(cache)))
        painter = QPainter(self); painter.drawPixmap(0, 0, self._cache); painter.end()


class WindowDrag(QObject):
    """Frameless Celestial window: pressing on banner artwork or the brand moves the window, double-click maximizes."""
    def __init__(self, window):
        super().__init__(window); self.window = window; self._last_press = None; self.native = False

    def eventFilter(self, obj, event):
        # With the native Windows frame (winframe.NativeFrame) these areas are HTCAPTION: Windows moves, snaps and
        # maximizes the window itself and the presses never reach Qt. This path is the non-Windows fallback.
        if self.native: return False
        try: frameless = bool(self.window.windowFlags() & Qt.FramelessWindowHint)
        except RuntimeError: return False   # window already being destroyed
        if not frameless: return False
        if event.type() == QEvent.MouseButtonDblClick and event.button() == Qt.LeftButton:
            self._toggle(); return True
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            # Windows' system move loop swallows the second click of a double-click, so Qt never reports
            # MouseButtonDblClick here: detect it from two presses within the system double-click interval.
            now = time.monotonic(); point = event.globalPosition().toPoint(); last = self._last_press; self._last_press = (now, point)
            limit = QApplication.doubleClickInterval() / 1000; slop = max(4, QApplication.startDragDistance())
            if last is not None and now - last[0] <= limit and (point - last[1]).manhattanLength() <= slop * 2:
                self._last_press = None; self._toggle(); return True
            handle = self.window.windowHandle()
            if handle is not None and handle.startSystemMove(): return True
        return False

    def _toggle(self):
        self.window.showNormal() if self.window.isMaximized() else self.window.showMaximized()


class ResizeWatcher(QObject):
    def __init__(self, callback):
        super().__init__(); self.callback = callback

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            try: self.callback()
            except RuntimeError: pass   # window already being destroyed
        return False


class TitleControls(QWidget):
    """Notifications, minimize, maximize/restore and close, drawn over the artwork like the reference."""
    def __init__(self, window, parent, notifications):
        super().__init__(parent); self.window = window; row = QHBoxLayout(self); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(px(6))
        self.bell = self._button("bell", "Status & diagnostics", notifications)
        self.minimize = self._button("win-min", "Minimize", window.showMinimized)
        self.maximize = self._button("win-max", "Maximize", lambda: window.showNormal() if window.isMaximized() else window.showMaximized())
        self.close_button = self._button("win-close", "Close", window.close, "celWinClose")
        for button in (self.bell, self.minimize, self.maximize, self.close_button): row.addWidget(button)
        self.setFixedSize(4 * px(38) + 3 * px(6), px(34))

    def _button(self, icon, tip, slot, name="celWin"):
        button = QPushButton(); button.setObjectName(name); button.setFixedSize(px(38), px(34)); button.setIcon(celestial_icon(icon, px(18), "#f2eeff")); button.setIconSize(QSize(px(18), px(18)))
        button.setToolTip(tip); button.setAccessibleName(tip); button.setCursor(Qt.PointingHandCursor); button.clicked.connect(slot); return button

    def sync(self):
        maximized = self.window.isMaximized(); self.maximize.setIcon(celestial_icon("win-restore" if maximized else "win-max", px(18), "#f2eeff")); self.maximize.setToolTip("Restore" if maximized else "Maximize")


# ---- small building blocks for the Celestial pages -------------------------------------------------------------------
def panel(name: str = "celPanel") -> QFrame:
    frame = QFrame(); frame.setObjectName(name); return frame


def section_header(title: str, *actions: QWidget, icon: str | None = None) -> QHBoxLayout:
    row = QHBoxLayout(); row.setSpacing(px(8))
    if icon:
        glyph = QLabel(); glyph.setPixmap(celestial_icon(icon, px(18), ACCENT_HI).pixmap(px(18), px(18))); row.addWidget(glyph)
    row.addWidget(label(title, 16, 600)); row.addStretch(1)
    for action in actions: row.addWidget(action)
    return row


def button(text: str, icon: str | None = None, *, kind: str = "celButton", slot=None, tip: str = "") -> QPushButton:
    widget = QPushButton(text); widget.setObjectName(kind); widget.setCursor(Qt.PointingHandCursor); widget.setMinimumHeight(px(40))
    if icon: widget.setIcon(celestial_icon(icon, px(18), "#ffffff")); widget.setIconSize(QSize(px(18), px(18)))
    if tip: widget.setToolTip(tip)
    if slot is not None: widget.clicked.connect(lambda _=False: slot())
    font = QFont(widget.font()); font.setPixelSize(px(14)); font.setWeight(QFont.Bold)   # the QSS font: layouts may never squeeze the label
    widget.setMinimumWidth(QFontMetrics(font).horizontalAdvance(text) + (px(18) + px(6) if icon else 0) + px(38))
    return widget


class ElidedLabel(QLabel):
    """A one-line label that shortens long text with "…" (full text in the tooltip) instead of widening its column."""
    def __init__(self, text: str = "", parent=None):
        super().__init__(parent); self._full = ""; self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred); self.setText(text)

    def setText(self, text: str):
        self._full = text or ""; self.setToolTip(self._full); self._apply()

    def text(self) -> str:
        return self._full

    def resizeEvent(self, event):
        super().resizeEvent(event); self._apply()

    def _apply(self):
        QLabel.setText(self, self.fontMetrics().elidedText(self._full, Qt.ElideMiddle, max(12, self.width())))


class Sparkline(QWidget):
    """A small history line (values 0..100) for live meters; repaints only when a sample is added."""
    def __init__(self, color: str | None = None, parent=None):
        super().__init__(parent); self.values: list[float] = []; self.color = QColor(ACCENT_HI if color is None else color); self.setMinimumHeight(px(36)); self.setMaximumHeight(px(56))

    def add(self, value: float, keep: int = 60):
        self.values.append(max(0.0, min(100.0, float(value)))); del self.values[:-keep]; self.update()

    def paintEvent(self, _event):
        if len(self.values) < 2:  # no history yet: a faint baseline, so the tile never looks broken
            painter = QPainter(self); painter.setPen(QPen(QColor(self.color.red(), self.color.green(), self.color.blue(), 70), 1, Qt.DashLine)); painter.drawLine(0, self.height() - 2, self.width(), self.height() - 2); painter.end(); return
        # performance (2026-11-10): the line only changes when a sample arrives, but a scrolled page repainted it on
        # every scroll step; render once per (history, size, scale, colour, pen) and copy the pixmap
        w, h, ratio = self.width(), self.height(), self.devicePixelRatioF(); key = (tuple(self.values), w, h, ratio, self.color.rgba(), px(2))
        if getattr(self, "_line_key", None) != key:
            canvas = QPixmap(max(1, round(w * ratio)), max(1, round(h * ratio))); canvas.setDevicePixelRatio(ratio); canvas.fill(Qt.transparent)
            self._render(QPainter(canvas), w, h); self._line_key = key; self._line = canvas
        painter = QPainter(self); painter.drawPixmap(0, 0, self._line); painter.end()

    def _render(self, painter, w, h):
        painter.setRenderHint(QPainter.Antialiasing); step = w / (len(self.values) - 1)
        path = QPainterPath(); path.moveTo(0, h - self.values[0] / 100 * (h - 2) - 1)
        for index, value in enumerate(self.values[1:], start=1): path.lineTo(index * step, h - value / 100 * (h - 2) - 1)
        fill = QPainterPath(path); fill.lineTo(w, h); fill.lineTo(0, h); fill.closeSubpath()
        g = QLinearGradient(0, 0, 0, h); g.setColorAt(0, QColor(self.color.red(), self.color.green(), self.color.blue(), 90)); g.setColorAt(1, QColor(self.color.red(), self.color.green(), self.color.blue(), 0))
        painter.fillPath(fill, g); painter.setPen(QPen(self.color, max(1.5, px(2)))); painter.drawPath(path); painter.end()


class MetricTile(QFrame):
    """Label, big value, optional detail and a sparkline."""
    def __init__(self, title: str, icon: str, *, spark: bool = True, parent=None):
        super().__init__(parent); self.setObjectName("celTile"); layout = QVBoxLayout(self); layout.setContentsMargins(px(14), px(12), px(14), px(12)); layout.setSpacing(px(4))
        head = QHBoxLayout(); head.setSpacing(px(8)); head.addWidget(IconTile(icon, px(28))); self.title = label(title, 13, 600, MUTED); head.addWidget(self.title); head.addStretch(1)
        self.detail = label("", 12, 400, FAINT); head.addWidget(self.detail); layout.addLayout(head)
        self.value = label("—", 28, 700, "white"); layout.addWidget(self.value); layout.addStretch(1)  # values stay top-aligned across tiles
        self.spark = Sparkline() if spark else None
        if self.spark is not None: layout.addWidget(self.spark)

    def set(self, value: str, detail: str = "", sample: float | None = None):
        """Numeric values glide to the new reading (motion modes with UI animation); text values switch directly."""
        from .motion import MOTION
        self.detail.setText(detail)
        if self.spark is not None and sample is not None: self.spark.add(sample)
        match = re.match(r"^(-?\d+(?:\.\d+)?)(.*)$", value or ""); old = getattr(self, "_number", None)
        anim = getattr(self, "_tween", None)
        if anim is not None: anim.stop()
        if match is None or old is None or not MOTION.ui_ms or not self.isVisible():
            self._number = float(match.group(1)) if match else None; self.value.setText(value); return
        target = float(match.group(1)); suffix = match.group(2); decimals = len(match.group(1).split(".")[1]) if "." in match.group(1) else 0
        if abs(target - old) < 10 ** -decimals: self._number = target; self.value.setText(value); return
        from PySide6.QtCore import QEasingCurve, QVariantAnimation
        if anim is None:
            anim = self._tween = QVariantAnimation(self); anim.setEasingCurve(QEasingCurve.OutCubic); anim.valueChanged.connect(self._tween_step)
        self._format = (decimals, suffix); anim.setDuration(MOTION.ui_ms * 2); anim.setStartValue(float(old)); anim.setEndValue(target); anim.start()

    def _tween_step(self, current):
        decimals, suffix = getattr(self, "_format", (0, "")); self._number = float(current); self.value.setText(f"{float(current):.{decimals}f}{suffix}")
