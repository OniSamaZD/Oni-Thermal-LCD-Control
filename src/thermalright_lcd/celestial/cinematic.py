"""ONI Celestial cinematic layer (Home prototype): scroll-driven depth over the EXISTING Celestial artwork.

Layers, back to front (all children of the page, below its scroll area unless noted):
  1. page background (Celestial BG colour)
  2. BannerArt -- the unchanged Celestial banner render (same character, moon, flowers, same face-preserving
     geometry); it moves up slower than the content (parallax) as the page scrolls.
  3. DepthLayer -- soft nebula light, petals and light motes at three depths that follow scroll position, a gentle
     dimming of the artwork as glass passes over it, and the layered shadows of the glass panels.
  4. the scroll area: hero (title + quick start, a native window-drag surface) and GlassFrame panels that pass in
     front of the character. A GlassFrame shows a frosted copy of the artwork behind it: the artwork render is blurred
     ONCE per size (down/up-scaling, cached) and only re-positioned while scrolling -- nothing blurs per frame.

No timers run: everything is driven by scroll position, a one-shot reveal when a panel enters the viewport, a short
hover highlight and smooth wheel scrolling (an animation that ends when the target is reached). Motion modes
(motion.py) scale or disable each effect; Reduced Motion and Off keep the same layout with no depth motion.
"""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient, QTransform
from PySide6.QtWidgets import QFrame, QGraphicsOpacityEffect, QHBoxLayout, QVBoxLayout, QWidget

from .kit import BannerArt, px, section_header
from .motion import MOTION

ART_BAND = 190      # reference px: band height the banner artwork is scaled from (same as the shell banner)
HERO = 350          # reference px: hero height (same as the full shell banner)


class DepthLayer(QWidget):
    """Particles, light and glass shadows; repaints only when the scroll position (or size) changes."""
    def __init__(self, scene, parent):
        super().__init__(parent); self.scene = scene; self.setAttribute(Qt.WA_TransparentForMouseEvents); self._seeded_for = None; self._motes = []

    def _seed(self):
        key = (self.width(), MOTION.particles)
        if key == self._seeded_for: return
        self._seeded_for = key; rng = random.Random(1186); span = max(1, self.height()) * 2.2; self._motes = []
        for index in range(MOTION.particles):
            depth = (.22, .48, .78)[index % 3]
            self._motes.append((rng.random(), rng.random() * span, depth, .6 + rng.random() * .8, rng.random() * 360, index % 4 != 0))

    def _sprite(self, petal: bool, size: float, depth: float) -> QPixmap:
        cache = self.__dict__.setdefault("_sprites", {}); unit = px(10); ratio = self.devicePixelRatioF()
        key = (petal, round(size, 2), depth, unit, ratio)
        sprite = cache.get(key)
        if sprite is None:
            alpha = int(70 + 120 * depth)
            r = unit * size * (.7 + depth) if petal else unit * .55 * size * (.6 + depth) * 3
            side = max(2, int(r * 2 + 2)); sprite = QPixmap(round(side * ratio), round(side * ratio)); sprite.setDevicePixelRatio(ratio); sprite.fill(Qt.transparent)
            p = QPainter(sprite); p.setRenderHint(QPainter.Antialiasing); p.translate(side / 2, side / 2); p.setPen(Qt.NoPen)
            if petal:
                g = QLinearGradient(-r, 0, r, 0); g.setColorAt(0, QColor(233, 213, 255, alpha)); g.setColorAt(1, QColor(192, 132, 252, int(alpha * .55)))
                path = QPainterPath(); path.moveTo(-r, 0); path.quadTo(0, -r * .62, r, 0); path.quadTo(0, r * .62, -r, 0); p.setBrush(g); p.drawPath(path)
            else:
                glow = QRadialGradient(QPointF(0, 0), r); glow.setColorAt(0, QColor(243, 232, 255, alpha)); glow.setColorAt(1, QColor(243, 232, 255, 0)); p.setBrush(glow); p.drawEllipse(QPointF(0, 0), r, r)
            p.end(); cache[key] = sprite
        return sprite

    def _shadow(self, width: int, height: int):
        cache = self.__dict__.setdefault("_shadows", {}); ratio = self.devicePixelRatioF(); grow = px(18); key = (width, height, ratio, grow)
        if key not in cache:
            if len(cache) > 24: cache.clear()
            radius = px(16); canvas = QPixmap(round((width + grow * 2) * ratio), round((height + grow * 2) * ratio)); canvas.setDevicePixelRatio(ratio); canvas.fill(Qt.transparent)
            p = QPainter(canvas); p.setRenderHint(QPainter.Antialiasing); p.setPen(Qt.NoPen); rect = QRectF(grow, grow * .4, width, height)
            for g, alpha in ((px(18), 10), (px(10), 18), (px(4), 30)):
                p.setBrush(QColor(3, 0, 12, alpha)); p.drawRoundedRect(rect.adjusted(-g, -g * .4, g, g * 1.3), radius + g, radius + g)
            p.end(); cache[key] = canvas
        return cache[key], grow

    def _nebula(self, w, art_h):
        key = (w, art_h, self.devicePixelRatioF())
        if getattr(self, "_nebula_key", None) != key:
            ratio = self.devicePixelRatioF(); height = max(1, int(art_h * 3.6)); canvas = QPixmap(max(1, round(w * ratio)), max(1, round(height * ratio))); canvas.setDevicePixelRatio(ratio); canvas.fill(Qt.transparent)
            painter = QPainter(canvas); painter.setRenderHint(QPainter.Antialiasing)
            for fx, fy, radius, color in ((.2, 1.15, .55, QColor(109, 40, 217, 46)), (.82, 1.9, .5, QColor(168, 85, 247, 34)), (.45, 2.8, .6, QColor(76, 29, 149, 40))):
                glow = QRadialGradient(w * fx, art_h * fy, w * radius); glow.setColorAt(0, color); glow.setColorAt(1, QColor(color.red(), color.green(), color.blue(), 0)); painter.fillRect(QRectF(0, 0, w, height), glow)
            painter.end(); self._nebula_key = key; self._nebula_pixmap = canvas
        return self._nebula_pixmap

    def paintEvent(self, _event):
        painter = QPainter(self); painter.setRenderHint(QPainter.Antialiasing); scroll = self.scene.scroll_value(); w, h = self.width(), self.height()
        art = self.scene.art.geometry()
        # nebula light below the artwork band (moves a little slower than content): rendered once per size, then only
        # re-positioned (three full-window radial gradients per frame cost ~15 ms at 5120 x 1440)
        nebula = self._nebula(w, art.height()); top = -scroll * (.3 if MOTION.depth else 1.0)
        source_top = max(0.0, -top); visible = min(float(h), nebula.height() / nebula.devicePixelRatio() - source_top)
        if visible > 0:
            ratio = nebula.devicePixelRatio(); painter.drawPixmap(QRectF(0, max(0.0, top), w, visible), nebula, QRectF(0, source_top * ratio, w * ratio, visible * ratio))
        # the artwork dims slightly as the glass panels pass over it
        if MOTION.depth and art.bottom() > 0:
            progress = max(0.0, min(1.0, scroll / max(1, art.height()))); painter.fillRect(art.intersected(self.rect()), QColor(8, 4, 20, int(120 * progress)))
        # petals and light motes: pre-rendered sprites, only positioned per frame (Python paint work holds the GIL that
        # the LCD sender threads need, so per-frame path/gradient construction is avoided)
        self._seed()
        for fx, y, depth, size, angle, petal in self._motes:
            sy = (y - scroll * depth) % (h + px(80)) - px(40); sx = fx * w + math.sin((y + scroll * depth) / 140.0) * px(18) * depth
            sprite = self._sprite(petal, size, depth); half = sprite.deviceIndependentSize() / 2
            if petal:
                painter.save(); painter.translate(sx, sy); painter.rotate(angle + scroll * .08 * depth); painter.drawPixmap(QPointF(-half.width(), -half.height()), sprite); painter.restore()
            else: painter.drawPixmap(QPointF(sx - half.width(), sy - half.height()), sprite)
        # layered soft shadows under the glass panels (one cached pixmap per panel size)
        for frame in self.scene.frames:
            if not frame.isVisible() or frame.reveal <= 0: continue
            top_left = frame.mapTo(self.scene.page, QPoint(0, 0))
            if top_left.y() + frame.height() < -px(30) or top_left.y() > h + px(30): continue
            shadow, offset = self._shadow(frame.width(), frame.height())
            if frame.reveal < 1: painter.setOpacity(frame.reveal)
            painter.drawPixmap(QPointF(top_left.x() - offset, top_left.y() - offset * .4), shadow); painter.setOpacity(1.0)
        painter.end()


class GlassFrame(QFrame):
    """Frosted violet glass: blurred artwork behind it, tint, top sheen, hairline border, hover highlight."""
    def __init__(self, scene):
        super().__init__(); self.scene = scene; self.setObjectName("celGlass"); self.setAttribute(Qt.WA_StyledBackground, False)
        self.reveal = 1.0; self.revealed = not MOTION.depth; self._glow = 0.0; self._glow_anim = None
        if not self.revealed:
            self.reveal = 0.0; effect = QGraphicsOpacityEffect(self); effect.setOpacity(0.0); self.setGraphicsEffect(effect)
        scene.frames.append(self)

    def start_reveal(self, delay_ms: int = 0):
        if self.revealed: return
        self.revealed = True; effect = self.graphicsEffect()
        animation = QVariantAnimation(self); animation.setDuration(460 if MOTION.mode == "Full Cinematic" else 340); animation.setStartValue(0.0); animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.OutCubic)
        def step(t):
            self.reveal = float(t)
            if isinstance(effect, QGraphicsOpacityEffect): effect.setOpacity(float(t))
        def done():
            self.reveal = 1.0; self.setGraphicsEffect(None); self.scene.depth.update()   # no offscreen rendering once visible
        animation.valueChanged.connect(step); animation.finished.connect(done)
        QTimer.singleShot(delay_ms, self, animation.start)

    def enterEvent(self, event):
        super().enterEvent(event); self._animate_glow(1.0)

    def leaveEvent(self, event):
        super().leaveEvent(event); self._animate_glow(0.0)

    def _animate_glow(self, target: float):
        if not MOTION.ui_ms: self._glow = target; self.update(); return
        if self._glow_anim is None:
            self._glow_anim = QVariantAnimation(self); self._glow_anim.setEasingCurve(QEasingCurve.OutCubic); self._glow_anim.valueChanged.connect(self._set_glow)
        self._glow_anim.stop(); self._glow_anim.setDuration(180); self._glow_anim.setStartValue(self._glow); self._glow_anim.setEndValue(target); self._glow_anim.start()

    def _set_glow(self, value):
        self._glow = float(value); self.update()

    def _decorate(self, painter, rect, radius):
        """Tint, top sheen and gradient border: everything that sits ABOVE the frosted artwork and does not move."""
        tint = 168 if MOTION.depth else 205   # more opaque without depth motion: maximum readability
        painter.setPen(Qt.NoPen); painter.setBrush(QColor(24, 13, 48, tint)); painter.drawRoundedRect(rect, radius, radius)
        sheen = QLinearGradient(0, 0, 0, rect.height() * .45); sheen.setColorAt(0, QColor(255, 255, 255, int(20 + 14 * self._glow))); sheen.setColorAt(1, QColor(255, 255, 255, 0))
        painter.setBrush(sheen); painter.drawRoundedRect(QRectF(rect.left(), rect.top(), rect.width(), rect.height() * .45), radius, radius)
        border = QLinearGradient(0, 0, rect.width(), rect.height()); border.setColorAt(0, QColor(216, 180, 254, int(120 + 80 * self._glow))); border.setColorAt(.5, QColor(139, 92, 246, int(70 + 60 * self._glow))); border.setColorAt(1, QColor(88, 28, 135, 90))
        painter.setPen(QPen(border, 1.0)); painter.setBrush(Qt.NoBrush); painter.drawRoundedRect(rect, radius, radius)

    def _overlay(self, rect, radius):
        """The decoration rendered once into a transparent pixmap. Source-over compositing is associative, so drawing
        this pixmap gives the same pixels as drawing the three layers one by one - but it is one call per frame instead
        of gradients and paths rebuilt in Python on every scroll step. Rebuilt when anything it depends on changes."""
        ratio = self.devicePixelRatioF(); key = (self.width(), self.height(), ratio, radius, round(self._glow, 3), MOTION.depth)
        if getattr(self, "_overlay_key", None) != key:
            canvas = QPixmap(max(1, round(self.width() * ratio)), max(1, round(self.height() * ratio))); canvas.setDevicePixelRatio(ratio); canvas.fill(Qt.transparent)
            p = QPainter(canvas); p.setRenderHint(QPainter.Antialiasing); self._decorate(p, rect, radius); p.end()
            self._overlay_key = key; self._overlay_pixmap = canvas
        return self._overlay_pixmap

    def paintEvent(self, _event):
        painter = QPainter(self); painter.setRenderHint(QPainter.Antialiasing); radius = px(16); rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(Qt.NoPen); painter.setBrush(QColor(11, 7, 25, 255)); painter.drawRoundedRect(rect, radius, radius)
        blurred = self.scene.blurred()
        if blurred is not None:   # frosted artwork: the cached blur as a brush texture, positioned like the artwork layer
            origin = self.scene.art.pos() - self.mapTo(self.scene.page, QPoint(0, 0)); art_rect = QRectF(origin, blurred.deviceIndependentSize()) & rect
            if not art_rect.isEmpty():
                brush = QBrush(blurred); brush.setTransform(QTransform.fromTranslate(origin.x(), origin.y())); painter.setBrush(brush)
                painter.setClipRect(art_rect); painter.drawRoundedRect(rect, radius, radius); painter.setClipping(False)   # a texture brush tiles: limit it to the artwork band
        if 0.0 < self._glow < 1.0: self._decorate(painter, rect, radius)   # mid hover animation (180 ms): not worth caching
        else: painter.drawPixmap(0, 0, self._overlay(rect, radius))
        painter.end()


def glass_card(scene, title: str, icon: str, *actions: QWidget):
    frame = GlassFrame(scene); layout = QVBoxLayout(frame); layout.setContentsMargins(px(16), px(14), px(16), px(16)); layout.setSpacing(px(10))
    layout.addLayout(section_header(title, *actions, icon=icon)); return frame, layout


class CinematicScene(QObject):
    """Owns the depth layers of one CelestialPage and drives them from its scroll position."""
    def __init__(self, page):
        super().__init__(page); self.page = page; self.frames: list[GlassFrame] = []; self._blur_key = None; self._blur = None
        self.art = BannerArt(px(ART_BAND), page); self.art.setFixedHeight(px(HERO)); self.art.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.depth = DepthLayer(self, page)
        self.art.lower(); self.depth.stackUnder(page.scroll)
        viewport = page.scroll.viewport(); viewport.setAutoFillBackground(False); viewport.setStyleSheet("background: transparent;"); self._viewport = viewport
        page.scroll.verticalScrollBar().valueChanged.connect(self._scrolled); viewport.installEventFilter(self); page.installEventFilter(self)
        self._wheel = QVariantAnimation(self); self._wheel.setEasingCurve(QEasingCurve.OutCubic); self._wheel.valueChanged.connect(lambda v: page.scroll.verticalScrollBar().setValue(int(round(float(v))))); self._target = None

    def scroll_value(self) -> int:
        return self.page.scroll.verticalScrollBar().value()

    def hero(self) -> QWidget:
        """The title area of the page: native drag surface (HTCAPTION) with the page's title card and banner panel."""
        hero = QWidget(); hero.setProperty("celDrag", True); hero.setFixedHeight(px(HERO) - px(8)); row = QHBoxLayout(hero); row.setContentsMargins(px(4), 0, px(4), px(6)); row.setSpacing(px(12))
        return hero

    def blurred(self) -> QPixmap | None:
        source = getattr(self.art, "_cache", None)
        if source is None or source.isNull(): return None
        key = (self.art._cache_key, source.cacheKey())
        if key != self._blur_key:
            ratio = source.devicePixelRatio(); small = source.scaled(max(1, source.width() // 14), max(1, source.height() // 14), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            blur = small.scaled(source.width(), source.height(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation); blur.setDevicePixelRatio(ratio)
            self._blur_key = key; self._blur = blur
        return self._blur

    def _layout(self):
        page = self.page; self.art.setGeometry(0, self.art.y(), page.width(), px(HERO)); self.depth.setGeometry(page.rect())
        # Scroll room for the story on every window size: the glass panels can always be scrolled up over the artwork.
        room = page.scroll.viewport().height() + round(px(HERO) * .85)
        if page.content.minimumHeight() != room: page.content.setMinimumHeight(room)
        self._scrolled(self.scroll_value())

    def _scrolled(self, value):
        self.art.move(0, -round(value * MOTION.parallax)); self.depth.update(); self.check_reveals()

    def check_reveals(self):
        if not MOTION.depth: return
        viewport = self.page.scroll.viewport(); limit = viewport.height() - px(24); order = 0
        for frame in self.frames:
            if frame.revealed or not frame.isVisible(): continue
            top = frame.mapTo(viewport, QPoint(0, 0)).y()
            if top < limit: frame.start_reveal(70 * order); order += 1

    def eventFilter(self, obj, event):
        try: return self._filter(obj, event)
        except RuntimeError: return False   # page widgets already being destroyed (theme switch / rebuild)

    def _filter(self, obj, event):
        kind = event.type()
        if obj is self.page and kind in (QEvent.Resize, QEvent.Show): self._layout()
        elif obj is self._viewport and kind == QEvent.Wheel and MOTION.depth and event.pixelDelta().isNull():
            bar = self.page.scroll.verticalScrollBar(); steps = event.angleDelta().y() / 120.0
            if steps:
                start = self._target if (self._wheel.state() == QVariantAnimation.Running and self._target is not None) else bar.value()
                self._target = max(bar.minimum(), min(bar.maximum(), start - steps * px(150)))
                self._wheel.stop(); self._wheel.setDuration(380 if MOTION.mode == "Full Cinematic" else 260); self._wheel.setStartValue(float(bar.value())); self._wheel.setEndValue(float(self._target)); self._wheel.start()
                return True
        return False
