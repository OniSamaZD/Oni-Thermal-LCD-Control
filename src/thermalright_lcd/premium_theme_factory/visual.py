"""Lossless visual comparison, debug overlays, and thumbnail simulation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageOps

from .layout import Box, resolve_region
from .manifest import PremiumThemeManifest, Region, TargetComposition


@dataclass(frozen=True, slots=True)
class VisualMetrics:
    dimensions_match: bool
    changed_pixel_ratio: float
    mean_absolute_difference: float
    perceptual_similarity: float
    passed: bool


def compare_images(actual: Image.Image, expected: Image.Image, *, pixel_delta: int = 12,
                   max_changed_ratio: float = 0.02, max_mean_difference: float = 2.0,
                   min_perceptual_similarity: float = 0.95) -> VisualMetrics:
    if actual.size != expected.size:
        return VisualMetrics(False, 1.0, 255.0, 0.0, False)
    left, right = actual.convert("RGB"), expected.convert("RGB")
    difference = ImageChops.difference(left, right)
    histogram = difference.histogram(); pixel_count = left.width * left.height
    changed = 0
    absolute = 0
    for channel in range(3):
        channel_histogram = histogram[channel * 256:(channel + 1) * 256]
        absolute += sum(level * count for level, count in enumerate(channel_histogram))
    # A pixel is counted once if any channel exceeds the tolerance.
    red, green, blue = difference.split()
    mask = ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda value: 255 if value > pixel_delta else 0)
    changed = sum(mask.histogram()[1:])
    ratio = changed / pixel_count if pixel_count else 1.0
    mean = absolute / (pixel_count * 3) if pixel_count else 255.0
    similarity = _dhash_similarity(left, right)
    return VisualMetrics(True, ratio, mean, similarity,
                         ratio <= max_changed_ratio and mean <= max_mean_difference and similarity >= min_perceptual_similarity)


def difference_image(actual: Image.Image, expected: Image.Image) -> Image.Image:
    if actual.size != expected.size:
        canvas = Image.new("RGB", (max(actual.width, expected.width), max(actual.height, expected.height)), "black")
        canvas.paste(actual.convert("RGB"), (0, 0)); return canvas
    return ImageEnhance.Contrast(ImageChops.difference(actual.convert("RGB"), expected.convert("RGB"))).enhance(4)


def _dhash_similarity(left: Image.Image, right: Image.Image) -> float:
    def bits(image):
        gray = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
        pixels = list(gray.get_flattened_data())
        return tuple(pixels[row * 9 + column] > pixels[row * 9 + column + 1] for row in range(8) for column in range(8))
    a, b = bits(left), bits(right)
    return 1.0 - sum(x != y for x, y in zip(a, b)) / len(a)


def debug_overlay(image: Image.Image, manifest: PremiumThemeManifest, target: TargetComposition,
                  glyph_boxes: dict[str, Box] | None = None, collisions: set[str] | None = None) -> Image.Image:
    output = image.convert("RGBA"); draw = ImageDraw.Draw(output, "RGBA")
    zone_colors = {
        "telemetry_safe": (0, 190, 255, 125), "graph_safe": (0, 255, 140, 125),
        "decorative_only": (255, 170, 0, 135), "forbidden_text": (255, 30, 30, 155),
        "protected_border": (255, 0, 180, 155), "subject_protection": (180, 80, 255, 155),
    }
    for zone in target.safe_zones:
        box = resolve_region(Region(zone.id, zone.x, zone.y, zone.width, zone.height, zone.units), (target.width, target.height))
        draw.rectangle((box.x, box.y, box.right, box.bottom), outline=zone_colors[zone.kind], width=3)
        draw.text((box.x + 3, box.y + 3), f"DEBUG ZONE {zone.id}", fill=zone_colors[zone.kind])
    for region in target.regions:
        box = resolve_region(region, (target.width, target.height))
        draw.rectangle((box.x, box.y, box.right, box.bottom), outline=(40, 190, 255, 190), width=2)
        draw.text((box.x + 3, box.y + 3), f"DEBUG REGION {region.id}", fill=(40, 190, 255, 220))
    collisions = collisions or set()
    for element_id, box in (glyph_boxes or {}).items():
        color = (255, 30, 30, 235) if element_id in collisions else (80, 255, 100, 210)
        draw.rectangle((box.x, box.y, box.right, box.bottom), outline=color, width=2)
    draw.rectangle((0, 0, output.width - 1, output.height - 1), outline=(255, 0, 0, 255), width=2)
    draw.text((8, output.height - 22), "DEBUG OVERLAY — NOT PRODUCTION OUTPUT", fill=(255, 80, 80, 255))
    return output


def thumbnail_simulation(image: Image.Image, size: tuple[int, int], native_text_heights: list[float]) -> tuple[Image.Image, dict[str, object]]:
    contained = ImageOps.contain(image.convert("RGB"), size, Image.Resampling.LANCZOS)
    output = Image.new("RGB", size, "black"); output.paste(contained, ((size[0] - contained.width) // 2, (size[1] - contained.height) // 2))
    scale = min(size[0] / image.width, size[1] / image.height)
    effective = [height * scale for height in native_text_heights]
    gray = output.convert("L"); histogram = gray.histogram(); total = output.width * output.height
    dark = sum(histogram[:16]) / total; bright = sum(histogram[220:]) / total
    metrics = {
        "size": list(size), "scale": scale,
        "minimum_effective_text_height": min(effective, default=0.0),
        "median_effective_text_height": sorted(effective)[len(effective) // 2] if effective else 0.0,
        "emphasized_values_survive": max(effective, default=0.0) >= 7.0,
        "visually_empty": dark > 0.985, "visually_overbright": bright > 0.70,
    }
    return output, metrics


def update_golden(actual_path: Path, golden_path: Path, *, enabled: bool) -> bool:
    if not enabled:
        return False
    golden_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(actual_path) as image:
        image.save(golden_path, "PNG")
    return True
