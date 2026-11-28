"""Transport-independent Pillow renderer for data-driven sensor themes."""

from __future__ import annotations

from datetime import datetime
from collections import OrderedDict, deque
from io import BytesIO
import math
import json
import time
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from .sensor_theme import (
    DISPLAY_PRESETS,
    ResolvedSensor,
    SensorBindingResolver,
    SensorTheme,
    ThemeElement,
    format_sensor_value,
)
from .sensors import SensorValue
from .theme_media import fit_media_frame, media_path, poster_frame
from .sensor_theme import media_background_kind


def _rgba(value: str) -> tuple[int, int, int, int]:
    if value == "transparent":
        return (0, 0, 0, 0)
    text = value.removeprefix("#")
    if len(text) == 6:
        text += "ff"
    return tuple(int(text[index:index + 2], 16) for index in range(0, 8, 2))


def _gradient(size: tuple[int, int], colors: Sequence[str]) -> Image.Image:
    """Create a bounded horizontal gradient without external assets."""
    width, height = size
    stops = [_rgba(value) for value in colors]
    strip = Image.new("RGBA", (max(1, width), 1))
    pixels = strip.load()
    segments = len(stops) - 1
    for x in range(width):
        position = 0.0 if width == 1 else x / (width - 1) * segments
        index = min(segments - 1, int(position)); fraction = position - index
        pixels[x, 0] = tuple(round(stops[index][channel] * (1 - fraction) + stops[index + 1][channel] * fraction) for channel in range(4))
    return strip.resize((width, height))


class SensorThemeRenderer:
    """Render themes to images without importing or mutating device/session code."""

    def __init__(self, resolver: SensorBindingResolver | None = None) -> None:
        self.resolver = resolver or SensorBindingResolver()
        self._font_cache: OrderedDict[tuple[str, int, int, bool], ImageFont.ImageFont] = OrderedDict()
        self._image_cache: OrderedDict[tuple[str,int,int],Image.Image] = OrderedDict()
        self._background_cache: tuple[str,Image.Image] | None = None
        self._smooth_values: dict[str, tuple[float, float, float]] = {}
        self.render_times_ms: deque[float] = deque(maxlen=240)
        self.background_cache_hits=0;self.image_cache_hits=0
        # Finished layers of elements whose pixels cannot change between frames (no binding, no animation,
        # no clock/graph). Keyed by the element's full serialized state, so any edit is a cache miss.
        # Composition order is untouched, so z-order with dynamic layers stays exact.
        self._static_layers: OrderedDict[tuple, Image.Image] = OrderedDict()
        self.static_layer_hits=0
        self._prefix_cache: tuple[tuple, Image.Image] | None = None
        self.static_prefix_hits=0
        self.render_count = 0

    def render(
        self,
        theme: SensorTheme,
        values: Mapping[str, object] | Iterable[SensorValue],
        *,
        history: Mapping[str, Sequence[object]] | None = None,
        asset_root: Path | None = None,
        output_size: tuple[int, int] | str | None = None,
        scale_mode: str | None = None,
        now: datetime | None = None,
        transparent_background: bool = False,
    ) -> Image.Image:
        started=time.perf_counter();self.render_count += 1
        asset_root = Path(asset_root) if asset_root is not None else None
        now = now or datetime.now()
        canvas=self._cached_background(theme,asset_root,transparent_background)
        ordered=[element for element in sorted(theme.elements, key=lambda item: item.z_index) if element.visible]
        # Static prefix: the bottom-most run of elements that cannot change between frames (e.g. a full-canvas
        # foreground artwork) is composited once onto the background and reused. Only worth it when the run holds a
        # large layer (a full-canvas alpha composite costs ~6 ms; small layers ~0.2 ms). The key covers the background
        # and every prefix element's full state and files, and composition order is unchanged, so output is identical.
        run=0
        while run<len(ordered) and self._prefix_static(ordered[run]):run+=1
        prefix_key=None;start=0
        if run and any(e.width*e.height>=.25*theme.canvas.width*theme.canvas.height for e in ordered[:run]):
            prefix_key=(self._background_cache[0],tuple(self._prefix_element_key(e,asset_root) for e in ordered[:run]))
            if self._prefix_cache is not None and self._prefix_cache[0]==prefix_key:
                canvas.close();canvas=self._prefix_cache[1].copy();start=run;self.static_prefix_hits+=1
        for index,element in enumerate(ordered[start:],start):
            static_key = self._static_key(element, asset_root)
            cached = self._static_layers.get(static_key) if static_key is not None else None
            if cached is not None:
                self.static_layer_hits += 1; self._static_layers.move_to_end(static_key)
                layer = cached.copy()
            else:
                sensor = self.resolver.resolve(element.sensor_binding, values) if element.sensor_binding else ResolvedSensor("", None)
                layer = self._element_layer(element, sensor, history or {}, asset_root, now)
                if static_key is not None:
                    self._static_layers[static_key] = layer.copy()
                    while len(self._static_layers) > 128:
                        self._static_layers.popitem(last=False)[1].close()
            animated_opacity = element.opacity
            if element.animation in {"fade", "pulse"}:
                phase = (now.timestamp() % element.animation_duration) / element.animation_duration
                wave = (1 - math.cos(phase * math.tau)) / 2
                floor = .25 if element.animation == "fade" else .65
                animated_opacity *= floor + (1 - floor) * wave
            if animated_opacity < 1:
                alpha = layer.getchannel("A").point(lambda value: round(value * animated_opacity))
                layer.putalpha(alpha)
            if element.rotation % 360:
                layer = layer.rotate(-element.rotation, expand=True, resample=Image.Resampling.BICUBIC)
            x = round(element.x + (element.width - layer.width) / 2)
            y = round(element.y + (element.height - layer.height) / 2)
            canvas.alpha_composite(layer, (x, y))
            if prefix_key is not None and index==run-1:
                if self._prefix_cache is not None:self._prefix_cache[1].close()
                self._prefix_cache=(prefix_key,canvas.copy())
        if output_size is None:
            result=canvas if transparent_background else canvas.convert("RGB");self.render_times_ms.append((time.perf_counter()-started)*1000);return result
        if isinstance(output_size, str):
            if output_size not in DISPLAY_PRESETS:
                raise ValueError(f"unknown output display preset: {output_size}")
            output_size = DISPLAY_PRESETS[output_size]
        scaled=self._scale(canvas, output_size, scale_mode or theme.canvas.scale_mode)
        result=scaled if transparent_background else scaled.convert("RGB");self.render_times_ms.append((time.perf_counter()-started)*1000);return result

    def _cached_background(self,theme:SensorTheme,asset_root:Path|None,transparent:bool)->Image.Image:
        path=asset_root.joinpath(*theme.background_asset.split("/")) if theme.background_asset and asset_root else None
        stamp=(path.stat().st_mtime_ns,path.stat().st_size) if path and path.is_file() else None
        media=media_path(theme,asset_root);media_stamp=(media.stat().st_mtime_ns,media.stat().st_size) if media and media.is_file() else None
        key=json.dumps((theme.canvas.width,theme.canvas.height,theme.background_color,theme.background_gradient,theme.background_asset,theme.background_fit,theme.background_opacity,transparent,stamp,theme.background_media,media_stamp),sort_keys=True)
        if self._background_cache and self._background_cache[0]==key:self.background_cache_hits+=1;return self._background_cache[1].copy()
        canvas=Image.new("RGBA",(theme.canvas.width,theme.canvas.height),(0,0,0,0) if transparent else _rgba(theme.background_color))
        if theme.background_gradient and not transparent:canvas.alpha_composite(_gradient(canvas.size,theme.background_gradient))
        if media_stamp and not transparent:
            # A complete image on its own (thumbnail, gallery, hardware-monitor output): show the media's first frame.
            # With transparent=True the caller composites the live media frame underneath instead.
            poster=poster_frame(media)
            if poster is not None:
                fitted=fit_media_frame(poster,canvas.size,theme.background_fit,media_background_kind(media.name)).convert("RGBA");poster.close()
                canvas.alpha_composite(fitted);fitted.close()
        if path and (not transparent or theme.background_media):
            try:
                with Image.open(path) as source:background=self._background_layer(source.convert("RGBA"),canvas.size,theme.background_fit)
                if theme.background_opacity<1:background.putalpha(background.getchannel("A").point(lambda value:round(value*theme.background_opacity)))
                canvas.alpha_composite(background);background.close()
            except (OSError,ValueError):pass
        if self._background_cache:self._background_cache[1].close()
        self._background_cache=(key,canvas.copy());return canvas

    _DYNAMIC_TYPES = frozenset({"line_graph", "area_graph", "clock", "date", "fps", "frametime", "image", "icon"})

    _TIME_OR_HISTORY_TYPES = frozenset({"line_graph", "area_graph", "clock", "date", "fps", "frametime"})

    def _prefix_static(self, element: ThemeElement) -> bool:
        return not element.sensor_binding and element.animation == "none" and element.type not in self._TIME_OR_HISTORY_TYPES

    @staticmethod
    def _file_stamp(asset_root: Path | None, member: str) -> tuple | None:
        path = asset_root.joinpath(*member.split("/")) if member and asset_root else None
        return (path.stat().st_mtime_ns, path.stat().st_size) if path is not None and path.is_file() else None

    def _prefix_element_key(self, element: ThemeElement, asset_root: Path | None) -> tuple:
        return (json.dumps(element.to_dict(), sort_keys=True, default=str), self._file_stamp(asset_root, element.asset), self._file_stamp(asset_root, element.font_file))

    def _static_key(self, element: ThemeElement, asset_root: Path | None) -> tuple | None:
        # image/icon already have their own decoded-asset cache; everything bound, animated or time-based is live.
        if element.sensor_binding or element.animation != "none" or element.type in self._DYNAMIC_TYPES:
            return None
        font = asset_root.joinpath(*element.font_file.split("/")) if element.font_file and asset_root else None
        font_stamp = (font.stat().st_mtime_ns, font.stat().st_size) if font is not None and font.is_file() else None
        return (json.dumps(element.to_dict(), sort_keys=True, default=str), str(asset_root), font_stamp)

    def diagnostics(self)->dict[str,object]:
        timings=tuple(self.render_times_ms)
        return {"renders":self.render_count,"mean_render_ms":sum(timings)/len(timings) if timings else 0.0,"max_render_ms":max(timings,default=0.0),
                "font_cache_entries":len(self._font_cache),"image_cache_entries":len(self._image_cache),"background_cache_hits":self.background_cache_hits,"image_cache_hits":self.image_cache_hits,
                "static_layer_entries":len(self._static_layers),"static_layer_hits":self.static_layer_hits,"static_prefix_hits":self.static_prefix_hits}

    def thumbnail(
        self, theme: SensorTheme, values: Mapping[str, object] | Iterable[SensorValue],
        *, asset_root: Path | None = None, size: tuple[int, int] = (480, 120),
    ) -> Image.Image:
        return self.render(theme, values, asset_root=asset_root, output_size=size, scale_mode="contain")

    @staticmethod
    def _scale(source: Image.Image, output_size: tuple[int, int], mode: str) -> Image.Image:
        width, height = map(int, output_size)
        if width < 1 or height < 1:
            raise ValueError("output dimensions must be positive")
        if mode == "stretch":
            return source.resize((width, height), Image.Resampling.LANCZOS)
        ratio = max(width / source.width, height / source.height) if mode == "cover" else min(width / source.width, height / source.height)
        resized = source.resize((max(1, round(source.width * ratio)), max(1, round(source.height * ratio))), Image.Resampling.LANCZOS)
        if mode == "cover":
            left, top = (resized.width - width) // 2, (resized.height - height) // 2
            return resized.crop((left, top, left + width, top + height))
        # Transparent letterbox: an overlay (transparent_background=True) must stay see-through; an opaque render
        # is converted to RGB by the caller, which turns these transparent bars black exactly as before.
        out = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        out.alpha_composite(resized, ((width - resized.width) // 2, (height - resized.height) // 2))
        return out

    @staticmethod
    def _background_layer(source: Image.Image, size: tuple[int, int], mode: str) -> Image.Image:
        width,height=size
        if mode=="stretch":return source.resize(size,Image.Resampling.LANCZOS)
        if mode in {"center","native"}:
            out=Image.new("RGBA",size,(0,0,0,0));out.alpha_composite(source,((width-source.width)//2,(height-source.height)//2));return out
        ratio=max(width/source.width,height/source.height) if mode=="cover" else min(width/source.width,height/source.height)
        resized=source.resize((max(1,round(source.width*ratio)),max(1,round(source.height*ratio))),Image.Resampling.LANCZOS)
        if mode=="cover":
            left,top=(resized.width-width)//2,(resized.height-height)//2
            return resized.crop((left,top,left+width,top+height))
        out=Image.new("RGBA",size,(0,0,0,0));out.alpha_composite(resized,((width-resized.width)//2,(height-resized.height)//2));return out

    def _element_layer(
        self, element: ThemeElement, sensor: ResolvedSensor, history: Mapping[str, Sequence[object]],
        asset_root: Path | None, now: datetime,
    ) -> Image.Image:
        size = (max(1, round(element.width)), max(1, round(element.height)))
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer, "RGBA")
        if element.animation == "smooth":
            sensor = self._smooth_sensor(element, sensor, now)
        radius = max(0, round(min(element.corner_radius, min(size) / 2)))
        if element.background_color != "transparent":
            draw.rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius, fill=_rgba(element.background_color))
        if element.fill_gradient:
            gradient = _gradient(size, element.fill_gradient)
            if radius:
                mask=Image.new("L",size,0);ImageDraw.Draw(mask).rounded_rectangle((0,0,size[0]-1,size[1]-1),radius,fill=255);gradient.putalpha(ImageChops.multiply(gradient.getchannel("A"),mask))
            layer.alpha_composite(gradient);draw=ImageDraw.Draw(layer,"RGBA")

        if element.type in {"text", "sensor_value", "sensor_label", "sensor_label_value", "value_unit", "clock", "date", "fps", "frametime"}:
            if element.type == "text":
                text = element.text
            elif element.type == "sensor_label":
                text = element.text or sensor.label or element.sensor_binding
            elif element.type in {"sensor_value", "value_unit", "fps", "frametime"}:
                text = format_sensor_value(element, sensor)
            elif element.type == "sensor_label_value":
                text=f"{element.text or sensor.label or element.sensor_binding}  {format_sensor_value(element,sensor)}"
            elif element.type == "clock":
                text = now.strftime(element.time_format)
            else:
                text = now.strftime(element.date_format)
            self._draw_text(layer, element, text, asset_root)
        elif element.type in {"progress_bar", "progress_indicator", "horizontal_bar", "vertical_bar"}:
            self._draw_bar(draw, element, sensor)
        elif element.type in {"ring_gauge", "arc_gauge"}:
            self._draw_gauge(draw, element, sensor)
        elif element.type in {"line_graph", "area_graph"}:
            self._draw_graph(draw, element, sensor, history)
        elif element.type in {"image", "icon"}:
            self._draw_image(layer, element, asset_root)

        if element.border_width > 0 and element.border_color != "transparent":
            draw.rounded_rectangle(
                (0, 0, size[0] - 1, size[1] - 1), radius,
                outline=_rgba(element.border_color), width=max(1, round(element.border_width)),
            )

        return self._effects(layer, element)

    def _smooth_sensor(self, element: ThemeElement, sensor: ResolvedSensor, now: datetime) -> ResolvedSensor:
        if not sensor.available:
            self._smooth_values.pop(element.id, None)
            return sensor
        try:
            target = float(sensor.value)
        except (TypeError, ValueError):
            return sensor
        timestamp = now.timestamp(); previous = self._smooth_values.get(element.id)
        if previous is None:
            self._smooth_values[element.id] = (target, target, timestamp)
            return sensor
        start_value, previous_target, started = previous
        progress = max(0.0, min(1.0, (timestamp - started) / element.animation_duration))
        current = start_value + (previous_target - start_value) * (progress * progress * (3 - 2 * progress))
        if target != previous_target:
            self._smooth_values[element.id] = (current, target, timestamp)
            value = current
        else:
            value = current
            if progress >= 1:
                self._smooth_values[element.id] = (target, target, timestamp)
                value = target
        return ResolvedSensor(sensor.binding, value, sensor.unit, sensor.label, True)

    def _font(self, element: ThemeElement, asset_root: Path | None, size_override: int | None = None) -> ImageFont.ImageFont:
        size = max(1, round(element.font_size) if size_override is None else int(size_override))
        key = (element.font_file or element.font_family, size, element.font_weight, element.italic)
        if key in self._font_cache:
            self._font_cache.move_to_end(key);return self._font_cache[key]
        candidates: list[str] = []
        if element.font_file and asset_root is not None:
            candidates.append(str(asset_root / PureResource(element.font_file)))
        family = element.font_family or "Segoe UI"
        if element.font_weight >= 600 and element.italic:
            candidates.extend((f"{family} Bold Italic.ttf", "segoeuiz.ttf"))
        elif element.font_weight >= 600:
            candidates.extend((f"{family} Bold.ttf", "segoeuib.ttf"))
        elif element.italic:
            candidates.extend((f"{family} Italic.ttf", "segoeuii.ttf"))
        candidates.extend((f"{family}.ttf", "segoeui.ttf"))
        for candidate in candidates:
            try:
                font = ImageFont.truetype(candidate, size)
                self._font_cache[key] = font
                while len(self._font_cache)>64:self._font_cache.popitem(last=False)
                return font
            except OSError:
                continue
        font = ImageFont.load_default(size=max(8, size))
        self._font_cache[key] = font
        while len(self._font_cache)>64:self._font_cache.popitem(last=False)
        return font

    def _draw_text(self, layer: Image.Image, element: ThemeElement, text: str, asset_root: Path | None) -> None:
        draw = ImageDraw.Draw(layer, "RGBA")
        font = self._font(element, asset_root)
        spacing = element.letter_spacing
        padding = min(element.padding, layer.width / 2, layer.height / 2)
        available_width = max(1.0, layer.width - 2 * padding)
        available_height = max(1.0, layer.height - 2 * padding)
        # Long hardware names are dynamic. Shrink only when required, keeping
        # existing theme typography unchanged for values that already fit.
        while font.size > 9:
            measured = draw.textlength(text, font=font) + max(0, len(text) - 1) * spacing
            bounds = draw.textbbox((0, 0), text or " ", font=font)
            if measured <= available_width and bounds[3] - bounds[1] <= available_height:
                break
            font = self._font(element, asset_root, font.size - 1)
        # Still too wide at the minimum size: end with an ellipsis instead of clipping a glyph mid-way.
        if text and draw.textlength(text, font=font) + max(0, len(text) - 1) * spacing > available_width:
            while len(text) > 1 and draw.textlength(text + "…", font=font) + len(text) * spacing > available_width:
                text = text[:-1]
            text = text.rstrip() + "…"
        if spacing:
            widths = [draw.textlength(character, font=font) for character in text]
            text_width = sum(widths) + max(0, len(text) - 1) * spacing
        else:
            text_width = draw.textlength(text, font=font)
        bbox = draw.textbbox((0, 0), text or " ", font=font)
        text_height = bbox[3] - bbox[1]
        x = padding if element.alignment == "left" else (layer.width - text_width) / 2 if element.alignment == "center" else layer.width - text_width - padding
        y = padding - bbox[1] if element.vertical_alignment == "top" else (layer.height - text_height) / 2 - bbox[1] if element.vertical_alignment == "middle" else layer.height - text_height - padding - bbox[1]
        fill = _rgba(element.text_color)
        stroke_width = max(0, round(element.text_outline_width)); stroke_fill = _rgba(element.text_outline_color)
        if spacing:
            cursor = x
            for character, width in zip(text, widths):
                draw.text((cursor, y), character, font=font, fill=fill, stroke_width=stroke_width, stroke_fill=stroke_fill)
                cursor += width + spacing
        else:
            draw.text((x, y), text, font=font, fill=fill, stroke_width=stroke_width, stroke_fill=stroke_fill)

    @staticmethod
    def _ratio(element: ThemeElement, sensor: ResolvedSensor) -> float:
        try:
            return max(0.0, min(1.0, (float(sensor.value) - element.minimum) / (element.maximum - element.minimum))) if sensor.available else 0.0
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _value_color(element: ThemeElement, sensor: ResolvedSensor) -> tuple[int, int, int, int]:
        try:
            value = float(sensor.value)
        except (TypeError, ValueError):
            return _rgba(element.value_color)
        if element.critical_threshold is not None and value >= element.critical_threshold:
            return _rgba(element.critical_color)
        if element.warning_threshold is not None and value >= element.warning_threshold:
            return _rgba(element.warning_color)
        return _rgba(element.value_color)

    def _draw_bar(self, draw: ImageDraw.ImageDraw, element: ThemeElement, sensor: ResolvedSensor) -> None:
        width, height = draw._image.size
        ratio = self._ratio(element, sensor)
        radius = max(0, round(min(element.corner_radius, min(width, height) / 2)))
        draw.rounded_rectangle((0, 0, width - 1, height - 1), radius, fill=_rgba(element.track_color))
        color = self._value_color(element, sensor)
        direction = element.direction
        vertical = element.type == "vertical_bar" or direction in {"bottom_to_top", "top_to_bottom"}
        if vertical:
            amount = round(height * ratio)
            box = (0, height - amount, width - 1, height - 1) if direction != "top_to_bottom" else (0, 0, width - 1, max(0, amount - 1))
        else:
            amount = round(width * ratio)
            box = (width - amount, 0, width - 1, height - 1) if direction == "right_to_left" else (0, 0, max(0, amount - 1), height - 1)
        if amount > 0:
            draw.rounded_rectangle(box, radius, fill=color)

    def _draw_gauge(self, draw: ImageDraw.ImageDraw, element: ThemeElement, sensor: ResolvedSensor) -> None:
        width, height = draw._image.size
        inset = max(1, math.ceil(element.thickness / 2))
        box = (inset, inset, width - inset - 1, height - inset - 1)
        if box[2] <= box[0] or box[3] <= box[1]:
            return
        start, end = element.start_angle, element.end_angle
        sweep = end - start
        ratio = self._ratio(element, sensor)
        if element.type == "ring_gauge" and math.isclose(abs(sweep), 270.0):
            end = start + 360.0
            sweep = 360.0
        draw.arc(box, start=start, end=end, fill=_rgba(element.track_color), width=max(1, round(element.thickness)))
        value_end = start + sweep * ratio
        if element.direction == "counterclockwise":
            draw.arc(box, start=start - sweep * ratio, end=start, fill=self._value_color(element, sensor), width=max(1, round(element.thickness)))
        else:
            draw.arc(box, start=start, end=value_end, fill=self._value_color(element, sensor), width=max(1, round(element.thickness)))

    def _draw_graph(
        self, draw: ImageDraw.ImageDraw, element: ThemeElement, sensor: ResolvedSensor,
        history: Mapping[str, Sequence[object]],
    ) -> None:
        points = self._history_values(history.get(element.sensor_binding, ()), element.history_duration)
        if not points and sensor.available:
            try:
                points = [float(sensor.value)]
            except (TypeError, ValueError):
                points = []
        if element.smoothing and len(points) > 2:
            points = [sum(points[max(0, index - 2):index + 1]) / len(points[max(0, index - 2):index + 1]) for index in range(len(points))]
        if len(points) < 2:
            return
        minimum, maximum = (min(points), max(points)) if element.automatic_scale else (element.scale_min, element.scale_max)
        if math.isclose(minimum, maximum):
            minimum, maximum = minimum - 1, maximum + 1
        width, height = draw._image.size
        coordinates = [
            (index * (width - 1) / (len(points) - 1), (height - 1) - (value - minimum) / (maximum - minimum) * (height - 1))
            for index, value in enumerate(points)
        ]
        if element.fill:
            draw.polygon([(coordinates[0][0], height - 1), *coordinates, (coordinates[-1][0], height - 1)], fill=_rgba(element.fill_color))
        draw.line(coordinates, fill=self._value_color(element, sensor), width=max(1, round(element.line_width)), joint="curve")

    @staticmethod
    def _history_values(raw: Sequence[object], duration: float) -> list[float]:
        values: list[float] = []
        timestamps: list[float] = []
        for item in raw:
            try:
                if isinstance(item, (tuple, list)) and len(item) == 2:
                    timestamps.append(float(item[0]))
                    values.append(float(item[1]))
                else:
                    values.append(float(item))
            except (TypeError, ValueError):
                continue
        if timestamps and len(timestamps) == len(values):
            cutoff = timestamps[-1] - duration
            return [value for timestamp, value in zip(timestamps, values) if timestamp >= cutoff]
        return values

    def _draw_image(self,layer: Image.Image, element: ThemeElement, asset_root: Path | None) -> None:
        if asset_root is None:
            return
        path = asset_root / PureResource(element.asset)
        if not path.is_file():
            draw = ImageDraw.Draw(layer)
            draw.line((0, 0, layer.width - 1, layer.height - 1), fill=_rgba(element.critical_color), width=2)
            draw.line((layer.width - 1, 0, 0, layer.height - 1), fill=_rgba(element.critical_color), width=2)
            return
        stat=path.stat();key=(str(path.resolve()),stat.st_mtime_ns,stat.st_size);cached=self._image_cache.get(key)
        if cached is not None:self.image_cache_hits+=1;self._image_cache.move_to_end(key);image=cached.copy()
        else:
            with Image.open(path) as opened:image=opened.convert("RGBA")
            self._image_cache[key]=image.copy()
            while len(self._image_cache)>32:
                _key,old=self._image_cache.popitem(last=False);old.close()
        if element.image_fit == "stretch":
            image = image.resize(layer.size, Image.Resampling.LANCZOS)
        elif element.image_fit == "cover":
            image = ImageOps.fit(image, layer.size, Image.Resampling.LANCZOS)
        elif element.image_fit == "crop":
            left, top, right, bottom = element.crop
            image = image.crop((round(left * image.width), round(top * image.height), round(right * image.width), round(bottom * image.height)))
            image = image.resize(layer.size, Image.Resampling.LANCZOS)
        else:
            image.thumbnail(layer.size, Image.Resampling.LANCZOS)
        layer.alpha_composite(image, ((layer.width - image.width) // 2, (layer.height - image.height) // 2))

    @staticmethod
    def _effects(layer: Image.Image, element: ThemeElement) -> Image.Image:
        if not element.shadow and not element.glow:
            return layer
        result = Image.new("RGBA", layer.size, (0, 0, 0, 0))
        alpha = layer.getchannel("A")
        if element.glow:
            glow_alpha = alpha.filter(ImageFilter.GaussianBlur(max(0.1, element.glow_strength)))
            glow = Image.new("RGBA", layer.size, _rgba(element.glow_color))
            glow.putalpha(ImageChops.multiply(glow.getchannel("A"), glow_alpha))
            result.alpha_composite(glow)
        if element.shadow:
            shadow_alpha = alpha.filter(ImageFilter.GaussianBlur(max(0.1, element.shadow_blur)))
            shadow = Image.new("RGBA", layer.size, _rgba(element.shadow_color))
            shadow.putalpha(ImageChops.multiply(shadow.getchannel("A"), shadow_alpha))
            result.alpha_composite(shadow, (round(element.shadow_offset_x), round(element.shadow_offset_y)))
        result.alpha_composite(layer)
        return result


def PureResource(value: str) -> Path:
    """Convert a prevalidated POSIX package member to a local relative path."""
    return Path(*value.split("/"))
