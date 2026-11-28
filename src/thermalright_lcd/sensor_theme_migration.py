"""Non-destructive legacy Hardware Monitor to Sensor Theme conversion."""

from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy

from .hardware_monitor import MonitorLayout
from .sensor_theme import SensorTheme, ThemeCanvas, ThemeElement, ThemeValidationError


_KINDS={"text value":"sensor_value","label + value":"sensor_label_value","horizontal bar":"horizontal_bar",
        "vertical bar":"vertical_bar","gauge":"ring_gauge","line graph":"line_graph","sparkline":"line_graph",
        "percentage":"sensor_value","static label":"text","clock":"clock","date":"date"}


@dataclass(frozen=True,slots=True)
class LegacyMigrationResult:
    theme:SensorTheme|None
    warnings:tuple[str,...]
    original:dict


def migrate_monitor_layout(layout:MonitorLayout,theme_id:str)->LegacyMigrationResult:
    """Convert supported legacy widgets while retaining the original payload."""
    warnings=[];elements=[]
    for source in layout.elements:
        kind=_KINDS.get(source.kind)
        if kind is None:
            warnings.append(f"{source.id}: unsupported legacy widget '{source.kind}'")
            continue
        binding=source.sensor_id or layout.bindings.get(source.id,"")
        if kind not in {"text","clock","date"} and not binding:
            warnings.append(f"{source.id}: sensor binding is missing");continue
        raw={"id":source.id[:64],"name":source.custom_label or source.text or source.kind,"type":kind,
             "x":source.x,"y":source.y,"width":source.width,"height":source.height,"rotation":source.rotation,
             "opacity":source.opacity/255,"visible":source.visible,"locked":source.locked,"z_index":source.z_index,
             "group_id":source.group_id,"text":source.text,"font_family":source.font_family,"font_size":source.font_size,
             "font_weight":source.font_weight,"alignment":source.align,"vertical_alignment":source.vertical_align,
             "text_color":source.color,"background_color":source.background or "transparent","border_color":source.border_color or "transparent",
             "border_width":source.border_width,"padding":source.padding,"sensor_binding":binding,"unit":source.unit,
             "decimal_precision":source.decimals,"prefix":source.prefix,"suffix":source.suffix,"minimum":source.minimum,"maximum":source.maximum}
        allowed={key:value for key,value in raw.items() if key in ThemeElement.__dataclass_fields__}
        try:elements.append(ThemeElement.from_dict(allowed))
        except ThemeValidationError as exc:warnings.append(f"{source.id}: {exc}")
    theme=SensorTheme(theme_id,layout.name,ThemeCanvas(layout.width,layout.height,layout.target if layout.target in {"0416:5408","0416:5302"} else "custom"),elements,
                      description="Migrated non-destructively from a legacy Hardware Monitor layout.",background_color=layout.background,
                      metadata={"legacy_monitor_layout":deepcopy(layout.to_dict()),"migration_warnings":warnings,"oni_engine":{"minimum_version":2,"capabilities":["basic-elements","graphs","groups"]}})
    return LegacyMigrationResult(theme,tuple(warnings),deepcopy(layout.to_dict()))
