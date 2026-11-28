"""Deterministic expansion of semantic Factory components to SensorTheme v1."""

from __future__ import annotations

from copy import deepcopy

from thermalright_lcd.sensor_theme import DISPLAY_PRESETS, SensorTheme, ThemeCanvas, ThemeElement

from .layout import Box, Column, Row, Stack, resolve_region
from .manifest import ComponentInstance, ManifestError, PremiumThemeManifest, TargetComposition, TypographyToken


class FactoryCompiler:
    def compile(self, manifest: PremiumThemeManifest, target_id: str) -> SensorTheme:
        target = manifest.target(target_id)
        regions = {item.id: resolve_region(item, (target.width, target.height)) for item in target.regions}
        tokens = {item.id: item for item in manifest.typography}
        elements: list[ThemeElement] = []
        provenance: dict[str, dict[str, object]] = {}
        for component in target.components:
            if component.region not in regions:
                raise ManifestError(f"component {component.id} references missing region {component.region}")
            children = self._expand(component, regions[component.region], tokens, manifest.bindings)
            for element, token_id in children:
                if any(existing.id == element.id for existing in elements):
                    raise ManifestError(f"component expansion produced duplicate element id: {element.id}")
                elements.append(element)
                provenance[element.id] = {"component": component.id, "region": component.region, "typography": token_id}
        metadata = deepcopy(manifest.metadata)
        metadata.update({
            "factory": {
                "format": manifest.format, "schema_version": manifest.schema_version,
                "manifest_id": manifest.id, "target": target.id,
                "provenance": provenance,
                "qa": deepcopy(manifest.qa),
            },
            "compatible_devices": [target.id],
            "oni_engine": {"minimum_version": 2, "capabilities": ["basic-elements", "graphs", "images"]},
        })
        return SensorTheme(
            id=f"{manifest.id}-{target.id.replace(':', '-').casefold()}", name=f"{manifest.name} · {target.id}",
            canvas=ThemeCanvas(target.width, target.height, target.id if target.id in DISPLAY_PRESETS else "custom"), elements=elements,
            description=str(manifest.metadata.get("description", "Factory-compiled premium sensor theme.")),
            author=str(manifest.metadata.get("author", "ONI")), background_color=target.background_color,
            background_asset=target.artwork, background_fit="stretch" if target.artwork else "cover",
            metadata=metadata,
        )

    def _expand(self, component: ComponentInstance, box: Box, tokens: dict[str, TypographyToken], global_bindings: dict[str, str]) -> list[tuple[ThemeElement, str]]:
        def token(role: str, fallback: str) -> tuple[str, TypographyToken]:
            token_id = component.typography.get(role, component.typography.get("default", fallback))
            if token_id not in tokens:
                raise ManifestError(f"component {component.id} references missing typography token {token_id}")
            return token_id, tokens[token_id]
        def binding(role: str, fallback: str = "") -> str:
            key = component.bindings.get(role, fallback)
            resolved = global_bindings.get(key, key)
            if not resolved:
                raise ManifestError(f"component {component.id} has no binding for {role}")
            return resolved
        def text(element_id: str, kind: str, child: Box, token_role: str, fallback_token: str, *, value: str = "", sensor: str = "", unit: str = "", precision: int = 1) -> tuple[ThemeElement, str]:
            token_id, style = token(token_role, fallback_token)
            return ThemeElement(
                id=f"{component.id}.{element_id}", name=f"{component.id} {element_id}", type=kind,
                x=child.x, y=child.y, width=child.width, height=child.height, z_index=component.z_index,
                text=value, sensor_binding=sensor, unit=unit, decimal_precision=precision,
                font_family=style.font_family, font_file=style.font_file, font_size=style.preferred_size,
                font_weight=style.weight, italic=style.italic, alignment=style.alignment,
                vertical_alignment="middle", padding=style.padding, text_color=style.color,
                background_color="transparent", border_color="transparent",
            ), token_id
        typ = component.type
        output: list[tuple[ThemeElement, str]] = []
        if typ in {"CPU_PANEL", "GPU_PANEL"}:
            prefix = "cpu" if typ == "CPU_PANEL" else "gpu"
            orientation = str(component.options.get("orientation", "row"))
            groups = Row(box, 3, gap=float(component.options.get("gap", 8))) if orientation == "row" else Column(box, 3, gap=float(component.options.get("gap", 8)))
            specs = (("temperature", "TEMPERATURE", "°C", 1), ("usage", "UTILIZATION", "%", 1), ("clock", "CLOCK", " MHz", 0))
            for group, (role, label, unit, precision) in zip(groups, specs):
                label_box, value_box = Column(group, 2, gap=float(component.options.get("inner_gap", 2)))
                output.append(text(f"{role}.label", "text", label_box, "label", "label", value=label))
                output.append(text(role, "sensor_value", value_box, "primary" if role == "temperature" else "secondary", "value", sensor=binding(role, f"{prefix}.{role}"), unit=unit, precision=precision))
        elif typ in {"RAM_PANEL", "VRAM_PANEL"}:
            prefix = "memory" if typ == "RAM_PANEL" else "gpu.memory"
            cells = Row(box, 3, gap=float(component.options.get("gap", 4)))
            output.append(text("label", "text", cells[0], "label", "label", value="RAM" if typ == "RAM_PANEL" else "VRAM"))
            output.append(text("usage", "sensor_value", cells[1], "primary", "value", sensor=binding("usage", f"{prefix}.usage"), unit="%"))
            output.append(text("capacity", "sensor_value", cells[2], "capacity", "value", sensor=binding("capacity", f"{prefix}.total"), unit=" GB TOTAL"))
        elif typ == "FPS_PANEL":
            cells = Row(box, 2, gap=float(component.options.get("gap", 4)))
            output.append(text("label", "text", cells[0], "label", "label", value="FPS"))
            output.append(text("value", "fps", cells[1], "primary", "value", sensor=binding("value", "game.fps"), precision=1))
        elif typ == "CLOCK_PANEL":
            output.append(text("value", "clock", box, "primary", "value"))
        elif typ == "DATE_PANEL":
            element, token_id = text("value", "date", box, "primary", "value")
            element.date_format = str(component.options.get("format", "%d.%m.%Y"))
            output.append((element, token_id))
        elif typ == "HISTORY_GRAPH":
            for role, kind, color, fill in (("cpu", "area_graph", "#F0A92E", True), ("gpu", "line_graph", "#FFF0A3", False)):
                output.append((ThemeElement(
                    id=f"{component.id}.{role}", name=f"{component.id} {role}", type=kind,
                    x=box.x, y=box.y, width=box.width, height=box.height, z_index=component.z_index,
                    sensor_binding=binding(role, f"{role}.usage"), value_color=color, foreground_color=color,
                    fill=fill, fill_color="#E7962038", line_width=3, history_duration=float(component.options.get("duration", 60)),
                    automatic_scale=False, scale_min=0, scale_max=100, background_color="transparent",
                ), ""))
        elif typ in {"SENSOR_LABEL", "SENSOR_VALUE", "CAPACITY_VALUE"}:
            kind = "text" if typ == "SENSOR_LABEL" else "sensor_value"
            output.append(text("value", kind, box, "default", "value", value=str(component.options.get("text", "")), sensor="" if kind == "text" else binding("value"), unit=str(component.options.get("unit", "")), precision=int(component.options.get("precision", 1))))
        else:
            raise ManifestError(f"unsupported component expansion: {typ}")
        return output
