"""Offline structural, safe-zone, and glyph QA for Factory manifests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Mapping

from PIL import Image

from thermalright_lcd.sensor_theme import SUPPORTED_SENSOR_BINDINGS, ResolvedSensor, SensorTheme, ThemeElement, format_sensor_value

from .compiler import FactoryCompiler
from .datasets import QA_DATASETS
from .layout import Box, resolve_region
from .manifest import ManifestError, PremiumThemeManifest, Region, SafeZone
from .typography import FitStatus, TypographyEngine


class Severity(str, Enum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


@dataclass(frozen=True, slots=True)
class Finding:
    severity: Severity
    theme: str
    target: str
    dataset: str
    component: str
    reason: str
    details: dict[str, object]


@dataclass(frozen=True, slots=True)
class ValidationReport:
    findings: tuple[Finding, ...]

    @property
    def passed(self) -> bool:
        return not any(item.severity is Severity.FAIL for item in self.findings)

    def for_dataset(self, name: str) -> tuple[Finding, ...]:
        return tuple(item for item in self.findings if item.dataset == name)


class FactoryValidator:
    TEXT_TYPES = frozenset({"text", "sensor_value", "sensor_label", "sensor_label_value", "value_unit", "clock", "date", "fps", "frametime"})

    def __init__(self, compiler: FactoryCompiler | None = None, typography: TypographyEngine | None = None) -> None:
        self.compiler = compiler or FactoryCompiler()
        self.typography = typography or TypographyEngine()

    def validate(
        self,
        manifest: PremiumThemeManifest,
        *,
        asset_root: Path | None = None,
        asset_roots: Mapping[str, Path] | None = None,
    ) -> ValidationReport:
        findings: list[Finding] = []
        requested = manifest.qa.get("datasets", tuple(QA_DATASETS))
        if not isinstance(requested, list) or not requested or any(item not in QA_DATASETS for item in requested):
            raise ManifestError("qa.datasets contains an unsupported dataset")
        for target in manifest.targets:
            target_asset_root = Path(asset_roots[target.id]) if asset_roots and target.id in asset_roots else asset_root
            try:
                theme = self.compiler.compile(manifest, target.id)
            except ManifestError as exc:
                findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", "manifest", "MALFORMED", error=str(exc)))
                continue
            findings.extend(self._validate_structure(manifest, target, theme, target_asset_root))
            for dataset_name in requested:
                findings.extend(self._validate_dataset(manifest, target, theme, dataset_name, QA_DATASETS[dataset_name], target_asset_root))
        if not findings:
            findings.append(self._finding(Severity.PASS, manifest.id, "*", "*", "manifest", "VALID"))
        return ValidationReport(tuple(findings))

    def _validate_structure(self, manifest, target, theme, asset_root: Path | None) -> list[Finding]:
        findings: list[Finding] = []
        canvas = Box(0, 0, target.width, target.height)
        regions = {item.id: resolve_region(item, (target.width, target.height)) for item in target.regions}
        zones = {item.id: self._zone_box(item, target.width, target.height) for item in target.safe_zones}
        zone_defs = {item.id: item for item in target.safe_zones}
        token_ids = {item.id for item in manifest.typography}
        for region in target.regions:
            box = regions[region.id]
            if not canvas.contains(box):
                findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", region.id, "REGION_OUT_OF_BOUNDS"))
            if region.safe_zone:
                if region.safe_zone not in zones:
                    findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", region.id, "MISSING_SAFE_ZONE", safe_zone=region.safe_zone))
                elif zone_defs[region.safe_zone].kind in {"telemetry_safe", "graph_safe"} and not zones[region.safe_zone].contains(box):
                    findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", region.id, "SAFE_ZONE_VIOLATION", safe_zone=region.safe_zone))
        for component in target.components:
            if component.region not in regions:
                findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", component.id, "MISSING_REGION"))
            for role, token_id in component.typography.items():
                if token_id not in token_ids:
                    findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", component.id, "INVALID_TYPOGRAPHY_TOKEN", role=role, token=token_id))
        provenance = theme.metadata["factory"]["provenance"]
        component_boxes = []
        for component in target.components:
            if component.region in regions:
                component_boxes.append((component, regions[component.region]))
        if target.artwork and asset_root is not None and not asset_root.joinpath(*target.artwork.split("/")).is_file():
            findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", "artwork", "MISSING_ASSET", asset=target.artwork))
        if asset_root is not None:
            for zone in target.safe_zones:
                if zone.mask and not asset_root.joinpath(*zone.mask.split("/")).is_file():
                    findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", zone.id, "MISSING_MASK_ASSET", asset=zone.mask))
                elif zone.mask:
                    findings.extend(self._mask_findings(manifest.id, target, zone, asset_root, component_boxes))
        for index, (component, box) in enumerate(component_boxes):
            if not bool(component.options.get("exclusive", False)):
                continue
            for other, other_box in component_boxes[index + 1:]:
                if bool(other.options.get("exclusive", False)) and box.intersects(other_box):
                    findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", component.id, "COMPONENT_COLLISION", other=other.id))
        for element in theme.elements:
            item = provenance[element.id]
            parent = regions[item["region"]]
            child = Box(element.x, element.y, element.width, element.height)
            if element.sensor_binding and element.sensor_binding not in SUPPORTED_SENSOR_BINDINGS and ":" not in element.sensor_binding:
                findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", element.id, "INVALID_BINDING", binding=element.sensor_binding))
            if not parent.contains(child):
                findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", element.id, "CHILD_OUTSIDE_PARENT"))
            for zone_id, zone in zones.items():
                zone_def = zone_defs[zone_id]
                if zone_def.kind in {"forbidden_text", "subject_protection", "decorative_only"} and element.type in self.TEXT_TYPES and child.intersects(zone):
                    findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", element.id, "FORBIDDEN_INTERSECTION", safe_zone=zone_id))
                if zone_def.kind == "protected_border" and child.intersects(zone):
                    findings.append(self._finding(Severity.FAIL, manifest.id, target.id, "STRUCTURE", element.id, "PROTECTED_BORDER_VIOLATION", safe_zone=zone_id))
        return findings

    def _validate_dataset(self, manifest, target, theme: SensorTheme, dataset_name: str, values: Mapping[str, object], asset_root: Path | None) -> list[Finding]:
        findings: list[Finding] = []
        tokens = {item.id: item for item in manifest.typography}
        provenance = theme.metadata["factory"]["provenance"]
        glyphs: list[tuple[str, str, Box]] = []
        now = datetime(2026, 12, 31, 23, 59)
        for element in theme.elements:
            if element.type not in self.TEXT_TYPES:
                continue
            text = self._text(element, values, now)
            token_id = provenance[element.id]["typography"]
            if not token_id:
                continue
            token = tokens[token_id]
            result = self.typography.fit(text, Box(element.x, element.y, element.width, element.height), token, asset_root=asset_root)
            if result.status in {FitStatus.TOO_SMALL, FitStatus.CLIPPED}:
                findings.append(self._finding(
                    Severity.FAIL, manifest.id, target.id, dataset_name, element.id, result.status.value,
                    font_size=result.font_size, minimum_size=token.minimum_size,
                    required_width=round(result.required_width, 2), available_width=round(element.width - 2 * token.padding, 2),
                ))
            glyphs.append((element.id, provenance[element.id]["component"], result.glyph_box))
        for index, (element_id, component_id, box) in enumerate(glyphs):
            for other_id, other_component, other in glyphs[index + 1:]:
                if component_id == other_component:
                    # Internal layout intentionally owns collisions within its panel.
                    pass
                if box.intersects(other):
                    findings.append(self._finding(Severity.FAIL, manifest.id, target.id, dataset_name, element_id, "COLLISION", other=other_id))
        if not any(item.dataset == dataset_name and item.target == target.id and item.severity is Severity.FAIL for item in findings):
            findings.append(self._finding(Severity.PASS, manifest.id, target.id, dataset_name, "*", "DATASET_VALID"))
        return findings

    @staticmethod
    def _text(element: ThemeElement, values: Mapping[str, object], now: datetime) -> str:
        if element.type == "text": return element.text
        if element.type == "clock": return now.strftime(element.time_format)
        if element.type == "date": return now.strftime(element.date_format)
        raw = values.get(element.sensor_binding)
        sensor = ResolvedSensor(element.sensor_binding, raw, available=raw is not None)
        if element.type == "sensor_label": return element.text or element.sensor_binding
        if element.type == "sensor_label_value": return f"{element.text or element.sensor_binding}  {format_sensor_value(element, sensor)}"
        return format_sensor_value(element, sensor)

    @staticmethod
    def _zone_box(zone: SafeZone, width: int, height: int) -> Box:
        box = resolve_region(Region(zone.id, zone.x, zone.y, zone.width, zone.height, zone.units), (width, height))
        if zone.spacing:
            return Box(box.x - zone.spacing, box.y - zone.spacing, box.width + 2 * zone.spacing, box.height + 2 * zone.spacing)
        return box

    def _mask_findings(self, theme_id, target, zone, asset_root, component_boxes) -> list[Finding]:
        path = asset_root.joinpath(*zone.mask.split("/"))
        try:
            with Image.open(path) as source:
                if source.width * source.height > 20_000_000:
                    raise ManifestError("safe-zone mask exceeds bounded pixel count")
                if source.size != (target.width, target.height):
                    return [self._finding(Severity.FAIL, theme_id, target.id, "STRUCTURE", zone.id, "MASK_DIMENSION_MISMATCH", actual=source.size, expected=(target.width, target.height))]
                mask = source.convert("L")
                findings = []
                for component, box in component_boxes:
                    left, top = max(0, round(box.x)), max(0, round(box.y))
                    right, bottom = min(mask.width, round(box.right)), min(mask.height, round(box.bottom))
                    if right <= left or bottom <= top:
                        continue
                    crop = mask.crop((left, top, right, bottom))
                    histogram = crop.histogram(); protected = sum(histogram[1:]); total = crop.width * crop.height
                    ratio = protected / total if total else 0.0
                    if ratio > zone.fail_threshold:
                        severity, reason = Severity.FAIL, "MASK_INTERSECTION"
                    elif ratio > zone.warn_threshold:
                        severity, reason = Severity.WARN, "MASK_INTERSECTION"
                    else:
                        continue
                    findings.append(self._finding(severity, theme_id, target.id, "STRUCTURE", component.id, reason, safe_zone=zone.id, protected_intersection=round(ratio, 6)))
                return findings
        except OSError as exc:
            return [self._finding(Severity.FAIL, theme_id, target.id, "STRUCTURE", zone.id, "INVALID_MASK_ASSET", error=str(exc))]

    @staticmethod
    def _finding(severity, theme, target, dataset, component, reason, **details) -> Finding:
        return Finding(severity, theme, target, dataset, component, reason, details)
