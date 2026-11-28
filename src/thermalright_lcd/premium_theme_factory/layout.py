"""Small deterministic layout subset used by Factory components."""

from __future__ import annotations

from dataclasses import dataclass

from .manifest import ManifestError, Region


@dataclass(frozen=True, slots=True)
class Box:
    x: float
    y: float
    width: float
    height: float

    @property
    def right(self) -> float: return self.x + self.width

    @property
    def bottom(self) -> float: return self.y + self.height

    def inset(self, amount: float) -> "Box":
        if amount < 0 or amount * 2 >= min(self.width, self.height):
            raise ManifestError("inset consumes the layout box")
        return Box(self.x + amount, self.y + amount, self.width - 2 * amount, self.height - 2 * amount)

    def intersects(self, other: "Box") -> bool:
        return self.x < other.right and self.right > other.x and self.y < other.bottom and self.bottom > other.y

    def contains(self, other: "Box", tolerance: float = 1e-6) -> bool:
        return self.x - tolerance <= other.x and self.y - tolerance <= other.y and self.right + tolerance >= other.right and self.bottom + tolerance >= other.bottom


def resolve_region(region: Region, canvas: tuple[int, int]) -> Box:
    width, height = canvas
    if region.units == "normalized":
        box = Box(region.x * width, region.y * height, region.width * width, region.height * height)
    else:
        box = Box(region.x, region.y, region.width, region.height)
    if region.min_width is not None and box.width < region.min_width or region.max_width is not None and box.width > region.max_width:
        raise ManifestError(f"region {region.id} violates width constraints")
    if region.min_height is not None and box.height < region.min_height or region.max_height is not None and box.height > region.max_height:
        raise ManifestError(f"region {region.id} violates height constraints")
    canvas_box = Box(0, 0, width, height)
    if not canvas_box.contains(box):
        raise ManifestError(f"region {region.id} exceeds target canvas")
    return box


def Row(box: Box, count: int, *, gap: float = 0, padding: float = 0) -> tuple[Box, ...]:
    return _linear(box, count, gap=gap, padding=padding, horizontal=True)


def Column(box: Box, count: int, *, gap: float = 0, padding: float = 0) -> tuple[Box, ...]:
    return _linear(box, count, gap=gap, padding=padding, horizontal=False)


def Stack(box: Box, count: int, *, padding: float = 0) -> tuple[Box, ...]:
    inner = box.inset(padding) if padding else box
    if count < 1:
        raise ManifestError("Stack requires at least one child")
    return tuple(inner for _ in range(count))


def _linear(box: Box, count: int, *, gap: float, padding: float, horizontal: bool) -> tuple[Box, ...]:
    if count < 1 or gap < 0 or padding < 0:
        raise ManifestError("invalid linear layout parameters")
    inner = box.inset(padding) if padding else box
    extent = inner.width if horizontal else inner.height
    item_extent = (extent - gap * (count - 1)) / count
    if item_extent <= 0:
        raise ManifestError("layout children have no usable space")
    return tuple(
        Box(inner.x + index * (item_extent + gap), inner.y, item_extent, inner.height)
        if horizontal else Box(inner.x, inner.y + index * (item_extent + gap), inner.width, item_extent)
        for index in range(count)
    )
