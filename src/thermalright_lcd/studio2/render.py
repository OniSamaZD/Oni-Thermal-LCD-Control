"""Studio 2 renderer: draws a document with QPainter into an LCD-sized image.

Per-layer images are cached by (layer settings, shown value), so a frame only redraws layers whose content changed;
backgrounds are cached by their settings and size. Works without a GUI (QImage painting only), so the LCD runtime,
the editor canvas and the tests share exactly one drawing path.
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime
import json
import math
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QDate, QPointF, QRectF, QSize, Qt, QTime
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPainterPathStroker, QPen, QTransform)

from .model import CANVAS, SENSORS, design_size, sensor_meta

PAD = 24          # room around a layer for its shadow / glow
LAYER_CACHE = 160
ASSET_CACHE = 24


def qcolor(value: str) -> QColor:
    value = value.lstrip("#")
    r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    a = int(value[6:8], 16) if len(value) == 8 else 255
    return QColor(r, g, b, a)


def blur(image: QImage, radius: int) -> QImage:
    """Cheap, good-looking blur: scale down and back up twice (smooth), radius in pixels."""
    if radius <= 0:
        return image
    w, h = image.width(), image.height(); factor = max(2, min(32, radius))
    small = image.scaled(max(1, w // factor), max(1, h // factor), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    small = small.scaled(max(1, w // max(1, factor // 2)), max(1, h // max(1, factor // 2)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def pixelate(image: QImage, block: int) -> QImage:
    if block <= 1:
        return image
    w, h = image.width(), image.height()
    return image.scaled(max(1, w // block), max(1, h // block), Qt.IgnoreAspectRatio, Qt.FastTransformation).scaled(w, h, Qt.IgnoreAspectRatio, Qt.FastTransformation)


def fit_rect(src: QSize, box: QRectF, fit: str) -> QRectF:
    sw, sh = max(1, src.width()), max(1, src.height())
    if fit == "stretch":
        return QRectF(box)
    if fit == "center":
        return QRectF(box.center().x() - sw / 2, box.center().y() - sh / 2, sw, sh)
    scale = max(box.width() / sw, box.height() / sh) if fit == "fill" else min(box.width() / sw, box.height() / sh)
    w, h = sw * scale, sh * scale
    return QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h)


def format_value(layer: dict, sensor, binding_key: str = "binding", unit_key: str = "unit") -> tuple[str, float | None]:
    if sensor is None or not getattr(sensor, "available", False) or sensor.value is None:
        return "--", None
    value = sensor.value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value); decimals = int(layer.get("decimals", 0))
        unit = layer.get(unit_key) or sensor_meta(layer[binding_key])[1] or (_unit(sensor.unit) if getattr(sensor, "unit", "") else "")
        return f"{number:.{decimals}f}{unit}", number
    return str(value), None


def _unit(unit: str) -> str:
    return unit if unit.startswith(("°", "%")) else f" {unit}"


def sensor_label(layer: dict, sensor, binding_key: str = "binding", label_key: str = "label") -> str:
    """The layer's own label; otherwise the built-in name, or the provider's sensor name for provider sensors."""
    if layer.get(label_key):
        return layer[label_key]
    binding = layer[binding_key]
    if binding not in SENSORS and sensor is not None and getattr(sensor, "label", ""):
        return sensor.label[:28]
    return sensor_meta(binding)[0]


def format_time(layer: dict, now: datetime) -> str:
    if layer["type"] == "time":
        return QTime(now.hour, now.minute, now.second).toString(layer["format"])
    return QDate(now.year, now.month, now.day).toString(layer["format"])


class Studio2Renderer:
    def __init__(self) -> None:
        self._layers: OrderedDict[str, QImage] = OrderedDict()
        self._assets: OrderedDict[tuple, QImage] = OrderedDict()
        self._background: tuple[str, QImage] | None = None
        self.renders = 0; self.layer_hits = 0; self.layer_misses = 0

    # ------------------------------------------------------------------ public API (runtime protocol)
    def render(self, theme, resolved, *, history=None, asset_root=None, output_size=None, now=None, transparent_background=False,
               clock: float | None = None) -> Image.Image:
        doc = theme.doc if hasattr(theme, "doc") else theme
        image = self.render_qimage(doc, resolved or {}, history=history or {}, asset_root=asset_root, now=now or datetime.now(),
                                   transparent=transparent_background, clock=clock)
        target = output_size or CANVAS[doc["display"]]
        if (image.width(), image.height()) != tuple(target):
            image = image.scaled(target[0], target[1], Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        rgba = image.convertToFormat(QImage.Format_RGBA8888)
        pil = Image.frombuffer("RGBA", (rgba.width(), rgba.height()), bytes(rgba.constBits()), "raw", "RGBA", rgba.bytesPerLine(), 1).copy()
        self.renders += 1
        return pil if transparent_background else pil.convert("RGB")

    def diagnostics(self) -> dict:
        return {"engine": "studio2", "renders": self.renders, "layer_cache": len(self._layers), "layer_hits": self.layer_hits,
                "layer_misses": self.layer_misses, "asset_cache": len(self._assets)}

    def render_qimage(self, doc: dict, resolved, *, history=None, asset_root=None, now: datetime | None = None,
                      transparent: bool = False, clock: float | None = None, skip_layer: str | None = None) -> QImage:
        """The panel-oriented frame (portrait documents are rotated onto the landscape panel)."""
        now = now or datetime.now(); t = clock if clock is not None else now.timestamp()
        dw, dh = design_size(doc)
        canvas = QImage(dw, dh, QImage.Format_ARGB32_Premultiplied); canvas.fill(Qt.transparent)
        p = QPainter(canvas); p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        if not transparent:
            p.drawImage(0, 0, self._background_image(doc, asset_root, dw, dh, transparent))
        for layer in doc["layers"]:
            if layer["visible"] and layer["id"] != skip_layer:
                self._draw_layer(p, layer, resolved, history or {}, asset_root, now, t)
        p.end()
        rotation = doc["rotation"]
        if rotation:
            canvas = canvas.transformed(QTransform().rotate(rotation), Qt.SmoothTransformation)
        return canvas

    # ------------------------------------------------------------------ background
    def _background_image(self, doc, asset_root, w, h, transparent) -> QImage:
        bg = doc["background"]; key = json.dumps([bg, w, h, str(asset_root), transparent], sort_keys=True)
        if self._background and self._background[0] == key:
            return self._background[1]
        image = QImage(w, h, QImage.Format_ARGB32_Premultiplied); image.fill(qcolor(bg["color"]))
        p = QPainter(image); p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        if bg["kind"] == "gradient":
            a = math.radians(bg["angle"]); cx, cy = w / 2, h / 2; r = math.hypot(w, h) / 2
            grad = QLinearGradient(cx - math.cos(a) * r, cy - math.sin(a) * r, cx + math.cos(a) * r, cy + math.sin(a) * r)
            grad.setColorAt(0, qcolor(bg["color"])); grad.setColorAt(1, qcolor(bg["color2"])); p.fillRect(0, 0, w, h, grad)
        elif bg["kind"] in {"image", "video"} and bg["asset"]:
            src = self._asset(asset_root, bg["asset"], poster=bg["kind"] == "video")
            if src is not None:
                p.drawImage(fit_rect(src.size(), QRectF(0, 0, w, h), bg["fit"]), src)
        p.end()
        if bg["pixelate"]:
            image = pixelate(image, bg["pixelate"])
        if bg["blur"]:
            image = blur(image, bg["blur"])
        if bg["dim"]:
            p = QPainter(image); p.fillRect(0, 0, w, h, QColor(0, 0, 0, int(255 * bg["dim"]))); p.end()
        self._background = (key, image)
        return image

    def _asset(self, asset_root, name: str, poster: bool = False) -> QImage | None:
        if not name or asset_root is None:
            return None
        path = Path(asset_root).joinpath(*name.split("/"))
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            return None
        key = (str(path), stamp)
        if key in self._assets:
            self._assets.move_to_end(key); return self._assets[key]
        image = QImage(str(path))
        if image.isNull() and poster:
            image = self._video_poster(path)
        if image is None or image.isNull():
            return None
        image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        self._assets[key] = image
        while len(self._assets) > ASSET_CACHE:
            self._assets.popitem(last=False)
        return image

    @staticmethod
    def _video_poster(path: Path) -> QImage | None:
        try:
            import cv2
            cap = cv2.VideoCapture(str(path)); ok, frame = cap.read(); cap.release()
            if not ok:
                return None
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            return QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888).copy()
        except Exception:
            return None

    # ------------------------------------------------------------------ layers
    def _content_key(self, layer, resolved, history, now) -> tuple[str, bool]:
        """Cache key of what the layer shows; graphs and scrolling text are never cached."""
        kind = layer["type"]; extra = ""
        if kind in {"sensor", "ring", "gauge", "bar"}:
            extra = format_value(layer, resolved.get(layer["binding"]))[0]
        elif kind == "duo":
            extra = format_value(layer, resolved.get(layer["binding"]))[0] + "|" + format_value(layer, resolved.get(layer["binding2"]), "binding2")[0]
        elif kind in {"time", "date"}:
            extra = format_time(layer, now)
        elif kind == "graph":
            return "", False
        return json.dumps(layer, sort_keys=True) + "\x00" + extra, True

    def _draw_layer(self, p: QPainter, layer, resolved, history, asset_root, now, t) -> None:
        key, cacheable = self._content_key(layer, resolved, history, now)
        image = self._layers.get(key) if cacheable else None
        if image is None:
            self.layer_misses += 1
            image = self._layer_image(layer, resolved, history, asset_root, now)
            if cacheable:
                self._layers[key] = image
                while len(self._layers) > LAYER_CACHE:
                    self._layers.popitem(last=False)
        else:
            self.layer_hits += 1; self._layers.move_to_end(key)
        x, y, w, h = layer["x"], layer["y"], layer["w"], layer["h"]
        opacity = layer["opacity"]; dx = dy = 0.0; scale = 1.0; clip_scroll = None
        anim = layer["animation"]; speed = layer["anim_speed"]
        if anim == "fade":
            opacity *= 0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * 2.2 * speed))
        elif anim == "pulse":
            scale = 1.0 + 0.05 * math.sin(t * 3.0 * speed)
        elif anim == "float":
            dy = 7.0 * math.sin(t * 1.6 * speed)
        elif anim == "fly_in":
            cycle = 6.0 / speed; phase = (t % cycle) / cycle
            if phase < 0.18:
                k = 1 - (phase / 0.18); k = k * k * (3 - 2 * k)
                dx = -k * (w + x + 40); opacity *= 1 - k
        elif anim == "scroll":
            clip_scroll = (t * 90.0 * speed) % (w + image.width())
        p.save(); p.setOpacity(opacity)
        cx, cy = x + w / 2 + dx, y + h / 2 + dy
        p.translate(cx, cy); p.rotate(layer["rotation"]); p.scale(scale, scale)
        if clip_scroll is not None:
            p.setClipRect(QRectF(-w / 2, -h / 2, w, h))
            p.drawImage(QPointF(w / 2 - clip_scroll - PAD, -image.height() / 2), image)
        else:
            p.drawImage(QPointF(-image.width() / 2, -image.height() / 2), image)
        p.restore()

    def _layer_image(self, layer, resolved, history, asset_root, now) -> QImage:
        w, h = layer["w"], layer["h"]
        body = QImage(w + 2 * PAD, h + 2 * PAD, QImage.Format_ARGB32_Premultiplied); body.fill(Qt.transparent)
        p = QPainter(body); p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        p.translate(PAD, PAD)
        getattr(self, "_draw_" + layer["type"])(p, layer, QRectF(0, 0, w, h), resolved, history, asset_root, now)
        p.end()
        if not (layer["shadow"] or layer["glow"]):
            return body
        out = QImage(body.size(), QImage.Format_ARGB32_Premultiplied); out.fill(Qt.transparent)
        p = QPainter(out); p.setRenderHint(QPainter.SmoothPixmapTransform)
        if layer["glow"]:
            p.drawImage(0, 0, blur(self._tint(body, qcolor(layer["glow_color"])), 10)); p.drawImage(0, 0, blur(self._tint(body, qcolor(layer["glow_color"])), 4))
        if layer["shadow"]:
            p.drawImage(4, 5, blur(self._tint(body, qcolor(layer["shadow_color"])), 5))
        p.drawImage(0, 0, body); p.end()
        return out

    @staticmethod
    def _tint(image: QImage, color: QColor) -> QImage:
        tinted = QImage(image.size(), QImage.Format_ARGB32_Premultiplied); tinted.fill(color)
        p = QPainter(tinted); p.setCompositionMode(QPainter.CompositionMode_DestinationIn); p.drawImage(0, 0, image); p.end()
        return tinted

    # ------------------------------------------------------------------ text helpers
    @staticmethod
    def _font(layer, size_key="size", bold=None) -> QFont:
        font = QFont(layer.get("font", "Segoe UI")); font.setPixelSize(max(4, int(layer.get(size_key, 24))))
        font.setBold(layer.get("bold", False) if bold is None else bold); font.setItalic(layer.get("italic", False))
        font.setHintingPreference(QFont.PreferNoHinting)
        return font

    def _text(self, p: QPainter, text: str, font: QFont, rect: QRectF, color: QColor, align: str = "left",
              outline: int = 0, outline_color: QColor | None = None, valign: float = 0.5) -> None:
        metrics = QFontMetricsF(font); width = metrics.horizontalAdvance(text)
        if align == "center":
            x = rect.x() + (rect.width() - width) / 2
        elif align == "right":
            x = rect.right() - width
        else:
            x = rect.x()
        y = rect.y() + (rect.height() - metrics.height()) * valign + metrics.ascent()
        path = QPainterPath(); path.addText(QPointF(x, y), font, text)
        if outline:
            p.strokePath(path, QPen(outline_color or QColor(0, 0, 0), outline * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.fillPath(path, color)

    # ------------------------------------------------------------------ layer types
    def _draw_text(self, p, layer, r, *_):
        self._text(p, layer["text"], self._font(layer), r, qcolor(layer["color"]), layer["align"], layer["outline"], qcolor(layer["outline_color"]))

    def _draw_time(self, p, layer, r, _resolved, _history, _root, now):
        self._text(p, format_time(layer, now), self._font(layer), r, qcolor(layer["color"]), layer["align"], layer["outline"], qcolor(layer["outline_color"]))

    _draw_date = _draw_time

    def _value_color(self, layer, number):
        if number is not None and layer.get("critical") and number >= layer["critical"]:
            return qcolor(layer["critical_color"])
        if number is not None and layer.get("warn") and number >= layer["warn"]:
            return qcolor(layer["warn_color"])
        return qcolor(layer["color"])

    def _draw_sensor(self, p, layer, r, resolved, *_):
        text, number = format_value(layer, resolved.get(layer["binding"]))
        label = sensor_label(layer, resolved.get(layer["binding"]))
        if layer["show_label"]:
            lh = layer["label_size"] * 1.35
            self._text(p, label.upper(), self._font(layer, "label_size", bold=True), QRectF(r.x(), r.y(), r.width(), lh), qcolor(layer["label_color"]), layer["align"])
            r = QRectF(r.x(), r.y() + lh, r.width(), r.height() - lh)
        self._text(p, text, self._font(layer), r, self._value_color(layer, number), layer["align"], layer["outline"], qcolor(layer["outline_color"]))

    def _draw_duo(self, p, layer, r, resolved, *_):
        half = r.width() / 2
        for i, (bkey, lkey) in enumerate((("binding", "label"), ("binding2", "label2"))):
            box = QRectF(r.x() + i * half + 12, r.y(), half - 24, r.height())
            text, number = format_value(layer, resolved.get(layer[bkey]), bkey)
            lh = layer["label_size"] * 1.35
            self._text(p, sensor_label(layer, resolved.get(layer[bkey]), bkey, lkey).upper(), self._font(layer, "label_size", bold=True), QRectF(box.x(), box.y(), box.width(), lh), qcolor(layer["label_color"]), "center")
            self._text(p, text, self._font(layer), QRectF(box.x(), box.y() + lh, box.width(), box.height() - lh), qcolor(layer["color"]), "center", layer["outline"], qcolor(layer["outline_color"]))
        p.setPen(QPen(qcolor(layer["divider_color"]), 2)); p.drawLine(QPointF(r.center().x(), r.y() + 8), QPointF(r.center().x(), r.bottom() - 8))

    @staticmethod
    def _fraction(layer, number):
        if number is None:
            return 0.0
        span = layer["max"] - layer["min"]
        return max(0.0, min(1.0, (number - layer["min"]) / span)) if span else 0.0

    def _draw_ring(self, p, layer, r, resolved, *_):
        text, number = format_value(layer, resolved.get(layer["binding"]))
        side = min(r.width(), r.height()); t = layer["thickness"]
        box = QRectF(r.center().x() - side / 2 + t / 2, r.center().y() - side / 2 + t / 2, side - t, side - t)
        start = 90 - layer["start"]   # model: clockwise from 12 o'clock; Qt: counter-clockwise from 3 o'clock
        p.setPen(QPen(qcolor(layer["track"]), t, Qt.SolidLine, Qt.RoundCap)); p.drawArc(box, int(start * 16), int(-layer["sweep"] * 16))
        frac = self._fraction(layer, number)
        if frac > 0:
            # Qt's conical gradient runs counter-clockwise from `start`; the ring fills clockwise, i.e. from 1 downwards.
            span = max(0.01, min(0.999, abs(layer["sweep"]) / 360.0)); grad = QConicalGradient(box.center(), start)
            grad.setColorAt(0.0, qcolor(layer["color2"])); grad.setColorAt(1.0 - span, qcolor(layer["color2"])); grad.setColorAt(1.0, qcolor(layer["color"]))
            p.setPen(QPen(QBrush(grad), t, Qt.SolidLine, Qt.RoundCap)); p.drawArc(box, int(start * 16), int(-layer["sweep"] * frac * 16))
        inner = box.adjusted(t, t, -t, -t)
        if layer["show_value"]:
            vh = inner.height() * (0.62 if layer["show_label"] else 1.0)
            self._text(p, text, self._font(layer), QRectF(inner.x(), inner.y() + (inner.height() - vh) / 2 - (inner.height() * 0.08 if layer["show_label"] else 0), inner.width(), vh), qcolor(layer["text_color"]), "center")
        if layer["show_label"]:
            small = dict(layer, size=max(8, int(layer["size"] * 0.42)))
            self._text(p, sensor_label(layer, resolved.get(layer["binding"])).upper(), self._font(small, bold=True), QRectF(inner.x(), inner.center().y() + inner.height() * 0.18, inner.width(), inner.height() * 0.25), qcolor(layer["text_color"]), "center")

    def _draw_gauge(self, p, layer, r, resolved, *_):
        """Analogue dial: face, coloured scale, ticks, a needle (arrow) pointing at the value, value and label."""
        text, number = format_value(layer, resolved.get(layer["binding"])); frac = self._fraction(layer, number)
        side = min(r.width(), r.height()); c = r.center(); radius = side / 2 - 2
        p.setPen(Qt.NoPen); p.setBrush(qcolor(layer["face"])); p.drawEllipse(c, radius, radius)
        start, sweep = layer["start"], layer["sweep"]
        def point(angle_from_top, dist):
            a = math.radians(angle_from_top - 90)
            return QPointF(c.x() + math.cos(a) * dist, c.y() + math.sin(a) * dist)
        band = max(3.0, side * 0.045); arc_r = radius - band - side * 0.03
        box = QRectF(c.x() - arc_r, c.y() - arc_r, 2 * arc_r, 2 * arc_r)
        span = max(0.01, min(0.999, abs(sweep) / 360.0)); grad = QConicalGradient(c, 90 - start)
        grad.setColorAt(0.0, qcolor(layer["color2"])); grad.setColorAt(1.0 - span, qcolor(layer["color2"])); grad.setColorAt(1.0, qcolor(layer["color"]))
        p.setPen(QPen(QBrush(grad), band, Qt.SolidLine, Qt.FlatCap)); p.setBrush(Qt.NoBrush); p.drawArc(box, int((90 - start) * 16), int(-sweep * 16))
        n = max(1, layer["ticks"]); tick_pen = QPen(qcolor(layer["tick_color"]), max(1.0, side * 0.012), Qt.SolidLine, Qt.RoundCap)
        for i in range(n * 2 + 1):
            angle = start + sweep * i / (n * 2); major = i % 2 == 0
            p.setPen(tick_pen if major else QPen(qcolor(layer["tick_color"]), max(1.0, side * 0.006)))
            inner = arc_r - band / 2 - (side * 0.09 if major else side * 0.05)
            p.drawLine(point(angle, arc_r - band / 2 - side * 0.01), point(angle, inner))
        angle = start + sweep * frac; tip = point(angle, arc_r - band); tail = point(angle + 180, side * 0.08)
        left = point(angle - 90, side * 0.03); right = point(angle + 90, side * 0.03)
        needle = QPainterPath(tip); needle.lineTo(left); needle.lineTo(tail); needle.lineTo(right); needle.closeSubpath()
        p.setPen(Qt.NoPen); p.setBrush(qcolor(layer["needle"])); p.drawPath(needle)
        p.setBrush(qcolor(layer["tick_color"])); p.drawEllipse(c, side * 0.045, side * 0.045)
        p.setBrush(qcolor(layer["needle"])); p.drawEllipse(c, side * 0.022, side * 0.022)
        if layer["show_value"]:
            self._text(p, text, self._font(layer), QRectF(c.x() - radius * 0.7, c.y() + radius * 0.22, radius * 1.4, radius * 0.38), qcolor(layer["text_color"]), "center")
        if layer["show_label"]:
            small = dict(layer, size=max(8, int(layer["size"] * 0.5)))
            self._text(p, sensor_label(layer, resolved.get(layer["binding"])).upper(), self._font(small, bold=True), QRectF(c.x() - radius * 0.7, c.y() + radius * 0.58, radius * 1.4, radius * 0.22), qcolor(layer["text_color"]), "center")

    def _draw_bar(self, p, layer, r, resolved, *_):
        _text, number = format_value(layer, resolved.get(layer["binding"])); frac = self._fraction(layer, number)
        radius = min(layer["radius"], r.height() / 2, r.width() / 2)
        p.setPen(Qt.NoPen); p.setBrush(qcolor(layer["track"])); p.drawRoundedRect(r, radius, radius)
        if layer["vertical"]:
            fill = QRectF(r.x(), r.bottom() - r.height() * frac, r.width(), r.height() * frac); grad = QLinearGradient(0, r.bottom(), 0, r.top())
        else:
            fill = QRectF(r.x(), r.y(), r.width() * frac, r.height()); grad = QLinearGradient(r.left(), 0, r.right(), 0)
        grad.setColorAt(0, qcolor(layer["color"])); grad.setColorAt(1, qcolor(layer["color2"]))
        if frac > 0:
            p.setBrush(QBrush(grad)); p.drawRoundedRect(fill, radius, radius)
        if layer["segments"] > 1:
            p.setPen(QPen(QColor(0, 0, 0, 160), 2)); n = layer["segments"]
            for i in range(1, n):
                if layer["vertical"]:
                    yy = r.y() + r.height() * i / n; p.drawLine(QPointF(r.x(), yy), QPointF(r.right(), yy))
                else:
                    xx = r.x() + r.width() * i / n; p.drawLine(QPointF(xx, r.y()), QPointF(xx, r.bottom()))

    def _draw_graph(self, p, layer, r, resolved, history, *_):
        samples = list(history.get(layer["binding"], ()))
        if layer["grid"]:
            p.setPen(QPen(QColor(255, 255, 255, 30), 1))
            for i in range(1, 4):
                yy = r.y() + r.height() * i / 4; p.drawLine(QPointF(r.x(), yy), QPointF(r.right(), yy))
        if len(samples) < 2:
            return
        end = samples[-1][0]; start = end - layer["seconds"]
        values = [v for _, v in samples]
        lo, hi = (min(values), max(values)) if layer["auto_scale"] else (layer["min"], layer["max"])
        if hi - lo < 1e-9:
            hi = lo + 1.0
        pts = [QPointF(r.x() + r.width() * max(0.0, (ts - start) / layer["seconds"]), r.bottom() - r.height() * max(0.0, min(1.0, (v - lo) / (hi - lo)))) for ts, v in samples if ts >= start]
        if len(pts) < 2:
            return
        line = QPainterPath(pts[0])
        for pt in pts[1:]:
            line.lineTo(pt)
        if layer["fill"]:
            area = QPainterPath(line); area.lineTo(pts[-1].x(), r.bottom()); area.lineTo(pts[0].x(), r.bottom()); area.closeSubpath()
            grad = QLinearGradient(0, r.top(), 0, r.bottom()); c = qcolor(layer["fill_color"]); grad.setColorAt(0, c); c2 = QColor(c); c2.setAlpha(0); grad.setColorAt(1, c2)
            p.fillPath(area, QBrush(grad))
        p.setPen(QPen(qcolor(layer["color"]), layer["line_width"], Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); p.setBrush(Qt.NoBrush); p.drawPath(line)

    def _draw_image(self, p, layer, r, _resolved, _history, asset_root, _now):
        src = self._asset(asset_root, layer["asset"])
        if src is None:
            p.setPen(QPen(QColor(255, 255, 255, 90), 2, Qt.DashLine)); p.setBrush(Qt.NoBrush); p.drawRect(r.adjusted(1, 1, -1, -1)); return
        if layer["pixelate"]:
            src = pixelate(src, layer["pixelate"])
        clip = QPainterPath()
        if layer["mask"] == "circle":
            side = min(r.width(), r.height()); clip.addEllipse(QRectF(r.center().x() - side / 2, r.center().y() - side / 2, side, side))
        elif layer["mask"] == "rounded":
            clip.addRoundedRect(r, layer["radius"], layer["radius"])
        else:
            clip.addRect(r)
        p.save(); p.setClipPath(clip); p.drawImage(fit_rect(src.size(), r, layer["fit"]), src); p.restore()

    def _draw_shape(self, p, layer, r, *_):
        pen = QPen(qcolor(layer["stroke"]), layer["stroke_width"]) if layer["stroke_width"] else Qt.NoPen
        p.setPen(pen); p.setBrush(qcolor(layer["fill"]))
        if layer["shape"] == "ellipse":
            p.drawEllipse(r)
        elif layer["shape"] == "line":
            p.setPen(QPen(qcolor(layer["fill"]), max(1, layer["stroke_width"] or 4), Qt.SolidLine, Qt.RoundCap)); p.drawLine(r.topLeft(), r.bottomRight())
        else:
            p.drawRoundedRect(r, layer["radius"], layer["radius"])
