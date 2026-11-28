"""Conformance fixtures; these do not replace production theme definitions."""

from __future__ import annotations

from .manifest import PremiumThemeManifest


def msi_m2_manifest() -> PremiumThemeManifest:
    common_components = {
        "cpu": {"type": "CPU_PANEL", "bindings": {"temperature": "cpu.temperature", "usage": "cpu.usage", "clock": "cpu.clock"}},
        "gpu": {"type": "GPU_PANEL", "bindings": {"temperature": "gpu.temperature", "usage": "gpu.usage", "clock": "gpu.clock"}},
        "ram": {"type": "RAM_PANEL", "bindings": {"usage": "memory.usage", "capacity": "memory.total"}},
        "vram": {"type": "VRAM_PANEL", "bindings": {"usage": "gpu.memory_usage", "capacity": "gpu.memory_total"}},
        "fps": {"type": "FPS_PANEL", "bindings": {"value": "game.fps"}},
        "clock": {"type": "CLOCK_PANEL"}, "date": {"type": "DATE_PANEL"},
        "history": {"type": "HISTORY_GRAPH", "bindings": {"cpu": "cpu.usage", "gpu": "gpu.usage"}},
    }
    typography = {
        "label": {"preferred_size": 14, "minimum_size": 11, "maximum_size": 16, "weight": 700, "alignment": "center", "padding": 1, "color": "#BDAA78"},
        "value": {"preferred_size": 28, "minimum_size": 14, "maximum_size": 44, "weight": 700, "alignment": "center", "padding": 2, "color": "#FFF1BE"},
        "primary": {"preferred_size": 36, "minimum_size": 18, "maximum_size": 44, "weight": 700, "alignment": "center", "padding": 2, "color": "#FFF1BE"},
        "secondary": {"preferred_size": 24, "minimum_size": 14, "maximum_size": 32, "weight": 700, "alignment": "center", "padding": 2, "color": "#F2C96D"},
        "capacity": {"preferred_size": 16, "minimum_size": 11, "maximum_size": 18, "weight": 600, "alignment": "center", "padding": 1, "color": "#BDAA78"},
    }
    def component(component_id, region, *, orientation=None):
        base = common_components[component_id]
        options = {} if orientation is None else {"orientation": orientation, "gap": 8, "inner_gap": 2}
        tokens = {"label": "label", "primary": "primary", "secondary": "secondary", "capacity": "capacity", "default": "value"}
        if component_id == "date":
            tokens["primary"] = "capacity"
        return {"id": component_id, "type": base["type"], "region": region, "bindings": base.get("bindings", {}), "typography": tokens, "options": options}
    targets = {
        "0416:5408": {
            "width": 1920, "height": 462, "artwork": "assets/background.webp", "background_color": "#050403",
            "regions": {
                "cpu": {"x": 140, "y": 52, "width": 475, "height": 69, "gap": 8, "safe_zone": "telemetry"},
                "gpu": {"x": 1290, "y": 52, "width": 475, "height": 69, "gap": 8, "safe_zone": "telemetry"},
                "history": {"x": 350, "y": 198, "width": 1220, "height": 102, "safe_zone": "graph"},
                "ram": {"x": 125, "y": 359, "width": 335, "height": 42, "safe_zone": "telemetry"},
                "vram": {"x": 615, "y": 359, "width": 340, "height": 42, "safe_zone": "telemetry"},
                "fps": {"x": 1135, "y": 359, "width": 265, "height": 42, "safe_zone": "telemetry"},
                "clock": {"x": 1595, "y": 358, "width": 120, "height": 42, "safe_zone": "telemetry"},
                "date": {"x": 1720, "y": 367, "width": 110, "height": 24, "safe_zone": "telemetry"},
            },
            "safe_zones": {
                "telemetry": {"kind": "telemetry_safe", "x": 20, "y": 16, "width": 1880, "height": 430},
                "graph": {"kind": "graph_safe", "x": 330, "y": 170, "width": 1260, "height": 150},
                "border-top": {"kind": "protected_border", "x": 0, "y": 0, "width": 1920, "height": 10},
            },
            "components": [component("cpu", "cpu", orientation="row"), component("gpu", "gpu", orientation="row"), component("history", "history"), component("ram", "ram"), component("vram", "vram"), component("fps", "fps"), component("clock", "clock"), component("date", "date")],
        },
        "0416:5302": {
            "width": 1280, "height": 480, "artwork": "assets/background.webp", "background_color": "#050403",
            "regions": {
                "cpu": {"x": 67, "y": 105, "width": 190, "height": 235, "gap": 8, "safe_zone": "telemetry"},
                "gpu": {"x": 1023, "y": 105, "width": 190, "height": 235, "gap": 8, "safe_zone": "telemetry"},
                "history": {"x": 327, "y": 169, "width": 626, "height": 108, "safe_zone": "graph"},
                "ram": {"x": 305, "y": 365, "width": 300, "height": 53, "safe_zone": "telemetry"},
                "vram": {"x": 700, "y": 365, "width": 295, "height": 53, "safe_zone": "telemetry"},
                "fps": {"x": 694, "y": 38, "width": 236, "height": 42, "safe_zone": "telemetry"},
                "clock": {"x": 405, "y": 38, "width": 105, "height": 42, "safe_zone": "telemetry"},
                "date": {"x": 515, "y": 49, "width": 90, "height": 22, "safe_zone": "telemetry"},
            },
            "safe_zones": {
                "telemetry": {"kind": "telemetry_safe", "x": 20, "y": 16, "width": 1240, "height": 448},
                "graph": {"kind": "graph_safe", "x": 310, "y": 135, "width": 660, "height": 160},
                "border-top": {"kind": "protected_border", "x": 0, "y": 0, "width": 1280, "height": 10},
            },
            "components": [component("cpu", "cpu", orientation="column"), component("gpu", "gpu", orientation="column"), component("history", "history"), component("ram", "ram"), component("vram", "vram"), component("fps", "fps"), component("clock", "clock"), component("date", "date")],
        },
    }
    return PremiumThemeManifest.from_dict({
        "format": "oni-premium-theme", "schema_version": 2,
        "id": "factory-msi-m2-conformance", "name": "MSI M2 Factory Conformance",
        "metadata": {"author": "ONI", "description": "Offline semantic conformance fixture; not a production replacement.", "hardware_name_policy": "disabled"},
        "design_tokens": {"colors": {"gold": "#F2C96D", "pale_gold": "#FFF1BE"}, "spacing": {"small": 4, "medium": 8}},
        "typography": typography,
        "bindings": {}, "targets": targets,
        "qa": {"datasets": ["NORMAL", "WORST_CASE", "MISSING", "LONG"]},
    })
