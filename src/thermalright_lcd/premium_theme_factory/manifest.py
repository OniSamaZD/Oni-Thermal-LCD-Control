"""Strict, bounded, data-only manifest model for Premium Theme Factory v2."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import PurePosixPath
import json
import math
import re
from typing import Any, Mapping


FACTORY_FORMAT = "oni-premium-theme"
FACTORY_SCHEMA_VERSION = 2
MAX_TARGETS = 16
MAX_REGIONS = 256
MAX_COMPONENTS = 256
MAX_TOKENS = 64
MAX_CANVAS_EDGE = 8192
REGION_UNITS = frozenset({"pixel", "normalized"})
ALIGNMENTS = frozenset({"start", "center", "end", "stretch"})
SAFE_ZONE_TYPES = frozenset({
    "telemetry_safe", "graph_safe", "decorative_only", "forbidden_text",
    "protected_border", "subject_protection",
})
COMPONENT_TYPES = frozenset({
    "CPU_PANEL", "GPU_PANEL", "RAM_PANEL", "VRAM_PANEL", "FPS_PANEL",
    "CLOCK_PANEL", "DATE_PANEL", "HISTORY_GRAPH", "SENSOR_LABEL",
    "SENSOR_VALUE", "CAPACITY_VALUE",
})


class ManifestError(ValueError):
    """The manifest is malformed, unsafe, or outside bounded limits."""


def _mapping(raw: object, name: str) -> Mapping[str, object]:
    if not isinstance(raw, Mapping):
        raise ManifestError(f"{name} must be an object")
    return raw


def _strict(raw: Mapping[str, object], allowed: set[str], name: str) -> None:
    unknown = set(raw) - allowed
    if unknown:
        raise ManifestError(f"unknown {name} fields: {', '.join(sorted(unknown))}")


def _identifier(value: object, name: str) -> str:
    text = str(value)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", text):
        raise ManifestError(f"invalid {name}: {text!r}")
    return text


def _number(value: object, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ManifestError(f"{name} must be numeric") from exc
    if not math.isfinite(result):
        raise ManifestError(f"{name} must be finite")
    return result


def _safe_resource(value: object, prefix: str) -> str:
    text = str(value or "")
    if not text:
        return ""
    member = PurePosixPath(text)
    if member.is_absolute() or ".." in member.parts or "\\" in text or ":" in text:
        raise ManifestError(f"unsafe asset path: {text}")
    if not member.parts or member.parts[0] != prefix:
        raise ManifestError(f"factory resources must be under {prefix}/")
    return member.as_posix()


def _safe_asset(value: object) -> str:
    return _safe_resource(value, "assets")


@dataclass(frozen=True, slots=True)
class TypographyToken:
    id: str
    font_family: str = "Segoe UI"
    font_file: str = ""
    preferred_size: float = 24
    minimum_size: float = 12
    maximum_size: float = 48
    weight: int = 400
    italic: bool = False
    alignment: str = "center"
    padding: float = 2
    color: str = "#F2F6FF"

    def __post_init__(self) -> None:
        _identifier(self.id, "typography token id")
        if not self.font_family or len(self.font_family) > 128:
            raise ManifestError("font_family must be a non-empty bounded string")
        object.__setattr__(self, "font_file", _safe_resource(self.font_file, "fonts") if self.font_file else "")
        for key in ("preferred_size", "minimum_size", "maximum_size", "padding"):
            object.__setattr__(self, key, _number(getattr(self, key), key))
        if not 1 <= self.minimum_size <= self.preferred_size <= self.maximum_size <= 512:
            raise ManifestError("typography sizes must satisfy 1 <= minimum <= preferred <= maximum <= 512")
        if not 100 <= int(self.weight) <= 900:
            raise ManifestError("typography weight is outside 100..900")
        if self.alignment not in {"left", "center", "right"}:
            raise ManifestError("invalid typography alignment")
        if self.padding < 0:
            raise ManifestError("typography padding cannot be negative")

    @classmethod
    def from_dict(cls, token_id: str, raw: object) -> "TypographyToken":
        values = dict(_mapping(raw, f"typography.{token_id}"))
        _strict(values, {"font_family", "font_file", "preferred_size", "minimum_size", "maximum_size", "weight", "italic", "alignment", "padding", "color"}, "typography token")
        return cls(id=token_id, **values)


@dataclass(frozen=True, slots=True)
class Region:
    id: str
    x: float
    y: float
    width: float
    height: float
    units: str = "pixel"
    padding: float = 0
    gap: float = 0
    alignment: str = "stretch"
    min_width: float | None = None
    max_width: float | None = None
    min_height: float | None = None
    max_height: float | None = None
    safe_zone: str = ""
    z_index: int = 0

    def __post_init__(self) -> None:
        _identifier(self.id, "region id")
        for key in ("x", "y", "width", "height", "padding", "gap"):
            object.__setattr__(self, key, _number(getattr(self, key), key))
        if self.units not in REGION_UNITS or self.alignment not in ALIGNMENTS:
            raise ManifestError("invalid region units or alignment")
        limit = 1 if self.units == "normalized" else MAX_CANVAS_EDGE
        if self.x < 0 or self.y < 0 or self.width <= 0 or self.height <= 0 or self.x + self.width > limit or self.y + self.height > limit:
            raise ManifestError(f"region {self.id} is outside its coordinate space")
        if self.padding < 0 or self.gap < 0 or self.padding * 2 >= min(self.width, self.height):
            raise ManifestError(f"region {self.id} has invalid padding/gap")
        for low, high, axis in ((self.min_width, self.max_width, "width"), (self.min_height, self.max_height, "height")):
            if low is not None and _number(low, f"min_{axis}") < 0:
                raise ManifestError(f"min_{axis} cannot be negative")
            if high is not None and _number(high, f"max_{axis}") <= 0:
                raise ManifestError(f"max_{axis} must be positive")
            if low is not None and high is not None and float(low) > float(high):
                raise ManifestError(f"min_{axis} exceeds max_{axis}")

    @classmethod
    def from_dict(cls, region_id: str, raw: object) -> "Region":
        values = dict(_mapping(raw, f"region.{region_id}"))
        _strict(values, {"x", "y", "width", "height", "units", "padding", "gap", "alignment", "min_width", "max_width", "min_height", "max_height", "safe_zone", "z_index"}, "region")
        return cls(id=region_id, **values)


@dataclass(frozen=True, slots=True)
class SafeZone:
    id: str
    kind: str
    x: float
    y: float
    width: float
    height: float
    units: str = "pixel"
    spacing: float = 0
    mask: str = ""
    warn_threshold: float = 0
    fail_threshold: float = 0

    def __post_init__(self) -> None:
        _identifier(self.id, "safe-zone id")
        if self.kind not in SAFE_ZONE_TYPES:
            raise ManifestError(f"invalid safe-zone type: {self.kind}")
        Region(self.id, self.x, self.y, self.width, self.height, self.units)
        if _number(self.spacing, "safe-zone spacing") < 0:
            raise ManifestError("safe-zone spacing cannot be negative")
        object.__setattr__(self, "mask", _safe_asset(self.mask))
        object.__setattr__(self, "warn_threshold", _number(self.warn_threshold, "mask warn threshold"))
        object.__setattr__(self, "fail_threshold", _number(self.fail_threshold, "mask fail threshold"))
        if not 0 <= self.warn_threshold <= self.fail_threshold <= 1:
            raise ManifestError("mask thresholds must satisfy 0 <= warn <= fail <= 1")

    @classmethod
    def from_dict(cls, zone_id: str, raw: object) -> "SafeZone":
        values = dict(_mapping(raw, f"safe_zone.{zone_id}"))
        _strict(values, {"kind", "x", "y", "width", "height", "units", "spacing", "mask", "warn_threshold", "fail_threshold"}, "safe zone")
        return cls(id=zone_id, **values)


@dataclass(frozen=True, slots=True)
class ComponentInstance:
    id: str
    type: str
    region: str
    bindings: dict[str, str] = field(default_factory=dict)
    typography: dict[str, str] = field(default_factory=dict)
    options: dict[str, object] = field(default_factory=dict)
    z_index: int = 0

    def __post_init__(self) -> None:
        _identifier(self.id, "component id")
        if self.type not in COMPONENT_TYPES:
            raise ManifestError(f"invalid component type: {self.type}")
        _identifier(self.region, "component region")
        if not isinstance(self.bindings, dict) or not all(isinstance(k, str) and isinstance(v, str) and v for k, v in self.bindings.items()):
            raise ManifestError("component bindings must be non-empty string mappings")
        if not isinstance(self.typography, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in self.typography.items()):
            raise ManifestError("component typography must be string mappings")
        try:
            encoded_options = json.dumps(self.options)
        except (TypeError, ValueError, RecursionError) as exc:
            raise ManifestError("component options must be bounded JSON data") from exc
        if len(self.options) > 32 or len(encoded_options.encode("utf-8")) > 64 * 1024:
            raise ManifestError("component options are unreasonably large")

    @classmethod
    def from_dict(cls, raw: object) -> "ComponentInstance":
        values = dict(_mapping(raw, "component"))
        _strict(values, {"id", "type", "region", "bindings", "typography", "options", "z_index"}, "component")
        return cls(**values)


@dataclass(frozen=True, slots=True)
class TargetComposition:
    id: str
    width: int
    height: int
    regions: tuple[Region, ...]
    components: tuple[ComponentInstance, ...]
    safe_zones: tuple[SafeZone, ...] = ()
    artwork: str = ""
    background_color: str = "#000000"

    def __post_init__(self) -> None:
        _identifier(self.id.replace(":", "-"), "target id")
        if not 1 <= int(self.width) <= MAX_CANVAS_EDGE or not 1 <= int(self.height) <= MAX_CANVAS_EDGE:
            raise ManifestError("target canvas dimensions are invalid")
        if len(self.regions) > MAX_REGIONS or len(self.components) > MAX_COMPONENTS:
            raise ManifestError("target has too many regions/components")
        if len({item.id for item in self.regions}) != len(self.regions):
            raise ManifestError("duplicate region ids")
        if len({item.id for item in self.components}) != len(self.components):
            raise ManifestError("duplicate component ids")
        if len({item.id for item in self.safe_zones}) != len(self.safe_zones):
            raise ManifestError("duplicate safe-zone ids")
        for region in self.regions:
            if region.units == "pixel" and (region.x + region.width > self.width or region.y + region.height > self.height):
                raise ManifestError(f"region {region.id} exceeds target canvas")
        for zone in self.safe_zones:
            if zone.units == "pixel" and (zone.x + zone.width > self.width or zone.y + zone.height > self.height):
                raise ManifestError(f"safe zone {zone.id} exceeds target canvas")
        object.__setattr__(self, "artwork", _safe_asset(self.artwork))

    @classmethod
    def from_dict(cls, target_id: str, raw: object) -> "TargetComposition":
        values = dict(_mapping(raw, f"target.{target_id}"))
        _strict(values, {"width", "height", "regions", "components", "safe_zones", "artwork", "background_color"}, "target")
        regions_raw = _mapping(values.pop("regions", {}), "regions")
        zones_raw = _mapping(values.pop("safe_zones", {}), "safe_zones")
        components_raw = values.pop("components", ())
        if not isinstance(components_raw, list):
            raise ManifestError("components must be an array")
        return cls(
            id=target_id,
            regions=tuple(Region.from_dict(key, value) for key, value in regions_raw.items()),
            safe_zones=tuple(SafeZone.from_dict(key, value) for key, value in zones_raw.items()),
            components=tuple(ComponentInstance.from_dict(value) for value in components_raw),
            **values,
        )


@dataclass(frozen=True, slots=True)
class PremiumThemeManifest:
    id: str
    name: str
    metadata: dict[str, object]
    design_tokens: dict[str, object]
    typography: tuple[TypographyToken, ...]
    bindings: dict[str, str]
    targets: tuple[TargetComposition, ...]
    qa: dict[str, object]
    format: str = FACTORY_FORMAT
    schema_version: int = FACTORY_SCHEMA_VERSION

    def __post_init__(self) -> None:
        _identifier(self.id, "theme id")
        if self.format != FACTORY_FORMAT or self.schema_version != FACTORY_SCHEMA_VERSION:
            raise ManifestError("unsupported premium theme manifest format/version")
        if not self.name or len(self.name) > 128:
            raise ManifestError("theme name is required and bounded")
        if not 1 <= len(self.targets) <= MAX_TARGETS or len(self.typography) > MAX_TOKENS:
            raise ManifestError("manifest target/token count is invalid")
        if len({item.id for item in self.targets}) != len(self.targets):
            raise ManifestError("duplicate target ids")
        if len({item.id for item in self.typography}) != len(self.typography):
            raise ManifestError("duplicate typography ids")
        for value, name in ((self.metadata, "metadata"), (self.design_tokens, "design_tokens"), (self.qa, "qa")):
            if not isinstance(value, dict):
                raise ManifestError(f"{name} must be an object")
        if not isinstance(self.bindings, dict) or not all(isinstance(k, str) and isinstance(v, str) and v for k, v in self.bindings.items()):
            raise ManifestError("bindings must be string mappings")

    @classmethod
    def from_dict(cls, raw: Mapping[str, object]) -> "PremiumThemeManifest":
        values = dict(_mapping(raw, "manifest"))
        _strict(values, {"format", "schema_version", "id", "name", "metadata", "design_tokens", "typography", "bindings", "targets", "qa"}, "manifest")
        typography_raw = _mapping(values.pop("typography", {}), "typography")
        targets_raw = _mapping(values.pop("targets", {}), "targets")
        values.setdefault("format", FACTORY_FORMAT)
        values.setdefault("schema_version", FACTORY_SCHEMA_VERSION)
        values.setdefault("metadata", {})
        values.setdefault("design_tokens", {})
        values.setdefault("bindings", {})
        values.setdefault("qa", {"datasets": ["NORMAL", "WORST_CASE", "MISSING", "LONG"]})
        return cls(
            typography=tuple(TypographyToken.from_dict(key, value) for key, value in typography_raw.items()),
            targets=tuple(TargetComposition.from_dict(key, value) for key, value in targets_raw.items()),
            **values,
        )

    def target(self, target_id: str) -> TargetComposition:
        try:
            return next(item for item in self.targets if item.id == target_id)
        except StopIteration as exc:
            raise ManifestError(f"unknown target: {target_id}") from exc

    def to_dict(self) -> dict[str, object]:
        """Return a stable data-only representation suitable for hashing."""
        return deepcopy({
            "format": self.format, "schema_version": self.schema_version, "id": self.id,
            "name": self.name, "metadata": self.metadata, "design_tokens": self.design_tokens,
            "typography": {item.id: {key: getattr(item, key) for key in (
                "font_family", "font_file", "preferred_size", "minimum_size", "maximum_size",
                "weight", "italic", "alignment", "padding", "color",
            )} for item in self.typography},
            "bindings": self.bindings,
            "targets": {target.id: {
                "width": target.width, "height": target.height, "artwork": target.artwork,
                "background_color": target.background_color,
                "regions": {region.id: {key: getattr(region, key) for key in (
                    "x", "y", "width", "height", "units", "padding", "gap", "alignment",
                    "min_width", "max_width", "min_height", "max_height", "safe_zone", "z_index",
                )} for region in target.regions},
                "safe_zones": {zone.id: {key: getattr(zone, key) for key in ("kind", "x", "y", "width", "height", "units", "spacing", "mask", "warn_threshold", "fail_threshold")} for zone in target.safe_zones},
                "components": [{key: getattr(component, key) for key in ("id", "type", "region", "bindings", "typography", "options", "z_index")} for component in target.components],
            } for target in self.targets},
            "qa": self.qa,
        })
