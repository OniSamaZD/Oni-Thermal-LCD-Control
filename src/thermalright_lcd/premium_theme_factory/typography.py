"""Glyph-based fitting that refuses unreadable silent shrinking."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .layout import Box
from .manifest import TypographyToken


class FitStatus(str, Enum):
    FITS = "FITS"
    READABLE = "READABLE"
    TOO_SMALL = "TOO_SMALL"
    CLIPPED = "CLIPPED"
    COLLISION = "COLLISION"


@dataclass(frozen=True, slots=True)
class FitResult:
    status: FitStatus
    font_size: int
    glyph_box: Box
    required_width: float
    required_height: float
    reason: str = ""


class TypographyEngine:
    def __init__(self) -> None:
        self._fonts: dict[tuple[str, int, int, bool], ImageFont.ImageFont] = {}

    def font(self, token: TypographyToken, size: int, asset_root: Path | None = None) -> ImageFont.ImageFont:
        key = (token.font_file or token.font_family, size, token.weight, token.italic)
        if key in self._fonts:
            return self._fonts[key]
        candidates = []
        if token.font_file and asset_root is not None:
            candidates.append(str(asset_root.joinpath(*token.font_file.split("/"))))
        family = token.font_family
        if token.weight >= 600 and token.italic:
            candidates.extend((f"{family} Bold Italic.ttf", "segoeuiz.ttf"))
        elif token.weight >= 600:
            candidates.extend((f"{family} Bold.ttf", "segoeuib.ttf"))
        elif token.italic:
            candidates.extend((f"{family} Italic.ttf", "segoeuii.ttf"))
        candidates.extend((f"{family}.ttf", "segoeui.ttf"))
        for candidate in candidates:
            try:
                result = ImageFont.truetype(candidate, size)
                break
            except OSError:
                result = None
        if result is None:
            result = ImageFont.load_default(size=max(8, size))
        if len(self._fonts) >= 128:
            self._fonts.pop(next(iter(self._fonts)))
        self._fonts[key] = result
        return result

    def fit(self, text: str, region: Box, token: TypographyToken, *, asset_root: Path | None = None) -> FitResult:
        draw = ImageDraw.Draw(Image.new("L", (1, 1)))
        available_width = max(0.0, region.width - 2 * token.padding)
        available_height = max(0.0, region.height - 2 * token.padding)
        preferred = min(int(round(token.preferred_size)), int(round(token.maximum_size)))
        minimum = max(1, int(round(token.minimum_size)))
        selected = None
        last = (0.0, 0.0, (0, 0, 0, 0))
        for size in range(preferred, minimum - 1, -1):
            font = self.font(token, size, asset_root)
            bbox = draw.textbbox((0, 0), text or " ", font=font)
            width, height = draw.textlength(text, font=font), bbox[3] - bbox[1]
            last = (width, height, bbox)
            if width <= available_width and height <= available_height:
                selected = size
                break
        if selected is None:
            # Determine whether an unreadable size would geometrically fit.
            unreadable = False
            for size in range(minimum - 1, 0, -1):
                font = self.font(token, size, asset_root)
                bbox = draw.textbbox((0, 0), text or " ", font=font)
                width, height = draw.textlength(text, font=font), bbox[3] - bbox[1]
                if width <= available_width and height <= available_height:
                    selected, last, unreadable = size, (width, height, bbox), True
                    break
            if selected is None:
                selected = minimum
                font = self.font(token, selected, asset_root)
                bbox = draw.textbbox((0, 0), text or " ", font=font)
                last = (draw.textlength(text, font=font), bbox[3] - bbox[1], bbox)
            status = FitStatus.TOO_SMALL if unreadable else FitStatus.CLIPPED
        else:
            status = FitStatus.READABLE if selected < preferred else FitStatus.FITS
        width, height, _bbox = last
        x = region.x + token.padding if token.alignment == "left" else region.x + (region.width - width) / 2 if token.alignment == "center" else region.right - token.padding - width
        y = region.y + (region.height - height) / 2
        return FitResult(status, selected, Box(x, y, width, height), width, height, status.value)
