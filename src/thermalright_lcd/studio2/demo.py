"""Original demo artwork for Studio 2: a procedurally drawn anime-style girl ("Oni-chan", ONI's own mascot design:
silver-blue hair, small horns, cyber headphones, hoodie) over a night-sky backdrop, plus a ready demo theme.
Everything is drawn here with QPainter; no external art is used."""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

from .model import CANVAS, new_document, new_layer


def _c(hexstr, a=255):
    c = QColor(hexstr); c.setAlpha(a); return c


def draw_backdrop(p: QPainter, w: int, h: int) -> None:
    sky = QLinearGradient(0, 0, w, h); sky.setColorAt(0, _c("#0a0b24")); sky.setColorAt(0.55, _c("#1d1046")); sky.setColorAt(1, _c("#3a1250"))
    p.fillRect(0, 0, w, h, sky)
    rnd = random.Random(7)
    for _ in range(int(w * h / 2600)):
        x, y = rnd.uniform(0, w), rnd.uniform(0, h * 0.8); r = rnd.choice((0.8, 1.0, 1.3, 1.8))
        p.setPen(Qt.NoPen); p.setBrush(_c("#ffffff", rnd.randint(60, 210))); p.drawEllipse(QPointF(x, y), r, r)
    moon = QRadialGradient(QPointF(w * 0.62, h * 0.30), h * 0.28); moon.setColorAt(0, _c("#ffe9f6", 230)); moon.setColorAt(0.55, _c("#f6b6ff", 70)); moon.setColorAt(1, _c("#f6b6ff", 0))
    p.setBrush(moon); p.drawEllipse(QPointF(w * 0.62, h * 0.30), h * 0.28, h * 0.28)
    # city skyline
    rnd = random.Random(3); x = 0.0
    while x < w:
        bw = rnd.uniform(w * 0.02, w * 0.05); bh = rnd.uniform(h * 0.18, h * 0.45)
        p.setBrush(_c("#0b0a1e", 235)); p.drawRect(QRectF(x, h - bh, bw + 1, bh))
        for wy in range(int(h - bh + 8), h - 6, 14):
            for wx in range(int(x + 5), int(x + bw - 5), 11):
                if rnd.random() < 0.28:
                    p.setBrush(_c(rnd.choice(("#ffd36e", "#7cf3ff", "#ff7ad9")), 190)); p.drawRect(QRectF(wx, wy, 4, 6))
        x += bw
    glow = QLinearGradient(0, h, 0, h * 0.55); glow.setColorAt(0, _c("#ff3fb4", 90)); glow.setColorAt(1, _c("#ff3fb4", 0)); p.fillRect(0, int(h * 0.55), w, h, glow)


def draw_girl(p: QPainter, cx: float, base: float, s: float) -> None:
    """Bust portrait; cx = horizontal centre, base = bottom edge, s = head height scale (px)."""
    p.save(); p.setRenderHint(QPainter.Antialiasing)
    hair = _c("#c9d8ff"); hair_dark = _c("#7f93d6"); skin = _c("#ffe1d2"); skin_shade = _c("#f4bfae"); hood = _c("#2a2f55"); accent = _c("#ff5fc0"); cyan = _c("#5ff2ff")
    head_cy = base - s * 1.55
    # back hair
    back = QPainterPath(); back.moveTo(cx - s * 0.62, head_cy - s * 0.1)
    back.cubicTo(cx - s * 0.85, head_cy + s * 0.6, cx - s * 0.75, base - s * 0.35, cx - s * 0.45, base - s * 0.2)
    back.lineTo(cx + s * 0.45, base - s * 0.2)
    back.cubicTo(cx + s * 0.75, base - s * 0.35, cx + s * 0.85, head_cy + s * 0.6, cx + s * 0.62, head_cy - s * 0.1); back.closeSubpath()
    g = QLinearGradient(0, head_cy - s, 0, base); g.setColorAt(0, hair); g.setColorAt(1, hair_dark); p.setPen(Qt.NoPen); p.setBrush(g); p.drawPath(back)
    # hoodie / shoulders
    body = QPainterPath(); body.moveTo(cx - s * 1.25, base); body.cubicTo(cx - s * 1.15, base - s * 0.55, cx - s * 0.55, base - s * 0.72, cx - s * 0.22, base - s * 0.74)
    body.lineTo(cx + s * 0.22, base - s * 0.74); body.cubicTo(cx + s * 0.55, base - s * 0.72, cx + s * 1.15, base - s * 0.55, cx + s * 1.25, base); body.closeSubpath()
    hg = QLinearGradient(0, base - s * 0.8, 0, base); hg.setColorAt(0, hood.lighter(130)); hg.setColorAt(1, hood); p.setBrush(hg); p.drawPath(body)
    p.setPen(QPen(accent, s * 0.035, Qt.SolidLine, Qt.RoundCap)); p.drawLine(QPointF(cx - s * 0.16, base - s * 0.62), QPointF(cx - s * 0.2, base - s * 0.3)); p.drawLine(QPointF(cx + s * 0.16, base - s * 0.62), QPointF(cx + s * 0.2, base - s * 0.3))
    p.setPen(Qt.NoPen)
    # neck
    p.setBrush(skin_shade); p.drawRoundedRect(QRectF(cx - s * 0.13, head_cy + s * 0.32, s * 0.26, s * 0.42), s * 0.08, s * 0.08)
    # face
    face = QPainterPath(); face.moveTo(cx - s * 0.48, head_cy - s * 0.2)
    face.cubicTo(cx - s * 0.5, head_cy + s * 0.25, cx - s * 0.22, head_cy + s * 0.5, cx, head_cy + s * 0.56)
    face.cubicTo(cx + s * 0.22, head_cy + s * 0.5, cx + s * 0.5, head_cy + s * 0.25, cx + s * 0.48, head_cy - s * 0.2)
    face.cubicTo(cx + s * 0.45, head_cy - s * 0.65, cx - s * 0.45, head_cy - s * 0.65, cx - s * 0.48, head_cy - s * 0.2)
    p.setBrush(skin); p.drawPath(face)
    # eyes
    for side in (-1, 1):
        ex = cx + side * s * 0.21; ey = head_cy + s * 0.04
        p.setBrush(_c("#ffffff")); p.drawEllipse(QRectF(ex - s * 0.11, ey - s * 0.12, s * 0.22, s * 0.25))
        iris = QLinearGradient(0, ey - s * 0.12, 0, ey + s * 0.13); iris.setColorAt(0, _c("#3b2a8f")); iris.setColorAt(1, cyan)
        p.setBrush(iris); p.drawEllipse(QRectF(ex - s * 0.08, ey - s * 0.1, s * 0.16, s * 0.22))
        p.setBrush(_c("#140c30")); p.drawEllipse(QRectF(ex - s * 0.04, ey - s * 0.04, s * 0.08, s * 0.11))
        p.setBrush(_c("#ffffff")); p.drawEllipse(QRectF(ex - s * 0.055 * side - s * 0.025, ey - s * 0.075, s * 0.05, s * 0.05))
        p.setPen(QPen(_c("#2a1d4a"), s * 0.03, Qt.SolidLine, Qt.RoundCap))
        lash = QPainterPath(); lash.moveTo(ex - s * 0.12, ey - s * 0.08); lash.quadTo(ex, ey - s * 0.18, ex + s * 0.12, ey - s * 0.09); p.setBrush(Qt.NoBrush); p.drawPath(lash)
        p.setPen(QPen(hair_dark, s * 0.022, Qt.SolidLine, Qt.RoundCap)); brow = QPainterPath(); brow.moveTo(ex - s * 0.1, ey - s * 0.22); brow.quadTo(ex, ey - s * 0.27, ex + s * 0.1, ey - s * 0.23); p.drawPath(brow)
        p.setPen(Qt.NoPen); p.setBrush(_c("#ff8fb0", 90)); p.drawEllipse(QRectF(ex - s * 0.09, ey + s * 0.17, s * 0.18, s * 0.07))
    # mouth (small smile)
    p.setPen(QPen(_c("#c0576b"), s * 0.022, Qt.SolidLine, Qt.RoundCap)); m = QPainterPath(); m.moveTo(cx - s * 0.06, head_cy + s * 0.36); m.quadTo(cx, head_cy + s * 0.41, cx + s * 0.06, head_cy + s * 0.36); p.setBrush(Qt.NoBrush); p.drawPath(m); p.setPen(Qt.NoPen)
    # fringe
    fringe = QPainterPath(); fringe.moveTo(cx - s * 0.55, head_cy - s * 0.05)
    tips = [(-0.42, 0.02), (-0.3, -0.12), (-0.2, 0.06), (-0.06, -0.1), (0.06, 0.08), (0.2, -0.08), (0.32, 0.04), (0.45, -0.1), (0.55, 0.0)]
    fringe.cubicTo(cx - s * 0.6, head_cy - s * 0.7, cx + s * 0.6, head_cy - s * 0.7, cx + s * 0.58, head_cy - s * 0.05)
    for tx, ty in reversed(tips):
        fringe.lineTo(cx + tx * s, head_cy + ty * s - s * 0.12 * (1 if (tx * 10) % 2 else 0.4))
    fringe.closeSubpath(); g2 = QLinearGradient(0, head_cy - s * 0.7, 0, head_cy + s * 0.1); g2.setColorAt(0, hair.lighter(108)); g2.setColorAt(1, hair_dark); p.setBrush(g2); p.drawPath(fringe)
    p.setPen(QPen(_c("#ffffff", 140), s * 0.02, Qt.SolidLine, Qt.RoundCap)); p.drawArc(QRectF(cx - s * 0.35, head_cy - s * 0.58, s * 0.7, s * 0.3), 30 * 16, 120 * 16); p.setPen(Qt.NoPen)
    # side locks
    for side in (-1, 1):
        lock = QPainterPath(); lock.moveTo(cx + side * s * 0.46, head_cy - s * 0.2); lock.cubicTo(cx + side * s * 0.6, head_cy + s * 0.4, cx + side * s * 0.52, head_cy + s * 0.8, cx + side * s * 0.4, head_cy + s * 0.95)
        lock.lineTo(cx + side * s * 0.36, head_cy + s * 0.4); lock.closeSubpath(); p.setBrush(g2); p.drawPath(lock)
    # small horns (ONI)
    for side in (-1, 1):
        horn = QPainterPath(); bx = cx + side * s * 0.28; by = head_cy - s * 0.52
        horn.moveTo(bx - s * 0.06, by); horn.quadTo(bx + side * s * 0.02, by - s * 0.3, bx + side * s * 0.12, by - s * 0.34); horn.quadTo(bx + side * s * 0.06, by - s * 0.12, bx + s * 0.07, by); horn.closeSubpath()
        hgrad = QLinearGradient(0, by - s * 0.34, 0, by); hgrad.setColorAt(0, accent.lighter(140)); hgrad.setColorAt(1, accent); p.setBrush(hgrad); p.drawPath(horn)
    # headphones
    p.setPen(QPen(_c("#1b1f3a"), s * 0.07, Qt.SolidLine, Qt.RoundCap)); p.setBrush(Qt.NoBrush); p.drawArc(QRectF(cx - s * 0.62, head_cy - s * 0.72, s * 1.24, s * 1.1), 15 * 16, 150 * 16); p.setPen(Qt.NoPen)
    for side in (-1, 1):
        cup = QRectF(cx + side * s * 0.58 - s * 0.13, head_cy - s * 0.12, s * 0.26, s * 0.36)
        p.setBrush(_c("#1b1f3a")); p.drawRoundedRect(cup, s * 0.09, s * 0.09)
        p.setBrush(cyan); p.drawRoundedRect(cup.adjusted(s * 0.06, s * 0.08, -s * 0.06, -s * 0.08), s * 0.04, s * 0.04)
    p.restore()


def demo_art(display: str) -> QImage:
    w, h = CANVAS[display]
    image = QImage(w, h, QImage.Format_ARGB32_Premultiplied); image.fill(Qt.black)
    p = QPainter(image); p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    draw_backdrop(p, w, h)
    s = h * 0.40; draw_girl(p, w - s * 1.45, h + s * 0.05, s)
    p.end()
    return image


def demo_document(display: str = "0416:5408") -> dict:
    """The demo theme: original art as background image, live sensors on the left."""
    w, h = CANVAS[display]; doc = new_document(display, "Oni-chan Night City (demo)")
    doc["background"].update({"kind": "image", "asset": "assets/oni-chan-night.png", "fit": "fill"})
    big = h > 470; pad = 36
    L = []
    L.append(new_layer("shape", (w, h), x=pad - 14, y=pad - 14, w=int(w * (0.56 if w > 1500 else 0.52)), h=h - 2 * (pad - 14), fill="#0a0b24a6", stroke="#5ff2ff55", stroke_width=2, radius=26, name="Panel"))
    L.append(new_layer("time", (w, h), x=pad, y=pad - 6, w=300, h=86, size=72, color="#ffffff", glow=True, glow_color="#5ff2ffaa", name="Clock"))
    L.append(new_layer("date", (w, h), x=pad + 4, y=pad + 80, w=330, h=40, size=24, format="ddd dd MMM", color="#c9d8ff", name="Date"))
    L.append(new_layer("ring", (w, h), binding="cpu.usage", x=pad + 360, y=pad, w=170, h=170, size=34, thickness=14, color="#5ff2ff", color2="#ff5fc0", name="CPU ring"))
    L.append(new_layer("gauge", (w, h), binding="gpu.usage", x=pad + 560, y=pad - 6, w=182, h=182, size=26, color="#5ff2ff", color2="#ff5fc0", needle="#ffd36e", name="GPU gauge"))
    L.append(new_layer("duo", (w, h), binding="cpu.temperature", binding2="gpu.temperature", label="CPU °C", label2="GPU °C", x=pad, y=h - pad - 120, w=330, h=112, size=40, name="Temps", shadow=True))
    if w > 1500:
        L.append(new_layer("graph", (w, h), binding="cpu.usage", x=pad + 360, y=h - pad - 126, w=370, h=118, color="#5ff2ff", fill_color="#5ff2ff40", grid=True, name="CPU history"))
        L.append(new_layer("sensor", (w, h), binding="memory.usage", label="RAM", x=pad + 760, y=pad + 6, w=200, h=100, size=46, color="#ffd36e", name="RAM"))
        L.append(new_layer("bar", (w, h), binding="memory.usage", x=pad + 760, y=pad + 116, w=200, h=18, color="#ffd36e", color2="#ff5fc0", name="RAM bar"))
        L.append(new_layer("text", (w, h), text="ONI · STAY COOL", x=pad + 760, y=h - pad - 70, w=260, h=50, size=26, color="#ff9be0", animation="fade", name="Tagline"))
    else:
        L.append(new_layer("bar", (w, h), binding="memory.usage", x=pad + 360, y=h - pad - 60, w=370, h=20, color="#ffd36e", color2="#ff5fc0", name="RAM bar"))
        L.append(new_layer("text", (w, h), text="ONI · STAY COOL", x=pad + 360, y=h - pad - 120, w=370, h=46, size=26, color="#ff9be0", animation="fade", name="Tagline"))
    doc["layers"] = L
    return doc
