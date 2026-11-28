"""Original, code-rendered first-party Sensor Theme presets.

The presets deliberately contain no external artwork.  Each target has its own
native-coordinate composition so the 9.16 and 6.86 layouts are editable rather
than scaled screenshots of one another.
"""

from __future__ import annotations

from .sensor_theme import SensorTheme, ThemeCanvas, ThemeElement


_FAMILIES = (
    ("oni-cyberpunk", "ONI Cyberpunk", "Cyberpunk / Neon", "#050713", "#00D9FF", "#FF3DCE"),
    ("neon-purple", "Neon Purple", "Cyberpunk / Neon", "#090513", "#B66CFF", "#FF4FD8"),
    ("minimal-oled", "Minimal OLED", "Minimal / OLED", "#000000", "#F5F7FA", "#7B8794"),
    ("sci-fi-hud", "Sci-Fi HUD", "Sci-Fi / HUD", "#031018", "#49E6FF", "#FFB547"),
    ("industrial", "Industrial", "Industrial", "#111315", "#FFB020", "#D7DEE7"),
    ("gaming-performance", "Gaming Performance", "Gaming", "#070A12", "#62F58A", "#FF4D67"),
    ("elegant-glass", "Elegant Glass", "Elegant", "#0B1018", "#DCE8FF", "#75A7FF"),
    ("oni-blue-signature", "ONI Blue Signature", "ONI Signature", "#030B16", "#29C8FF", "#7267FF"),
)

_PREMIUM_FAMILIES = (
    ("premium-rog-red-cyber", "ASUS ROG — Red Cyber", "Gaming", "#FF3158", "#FF7A32", "dark"),
    ("premium-meg-gold-dragon", "MSI MEG — Gold Dragon", "Gaming", "#F4B942", "#FFF0B3", "dark"),
    ("premium-nzxt-ice", "NZXT — Ice Elite", "Elegant", "#2D9CFF", "#17283D", "light"),
    ("premium-aorus-holographic", "AORUS — Holographic Eagle", "Sci-Fi / HUD", "#28DFFF", "#D943FF", "dark"),
    ("premium-lian-li-industrial", "LIAN LI — Industrial Silver", "Industrial", "#F3F5F7", "#9AA7B4", "dark"),
)

_PROTOTYPE_FAMILIES = (
    ("premium-meg-mechanical-deck", "MSI MEG — Mechanical Control Deck", "Industrial"),
)

_FACTORY_FAMILIES = (
    ("premium-aether-holographic", "AETHER — Holographic HUD", "Sci-Fi / HUD"),
    ("premium-forge-industrial", "FORGE — Industrial Machine", "Industrial"),
    ("premium-silk-elegance", "SILK — Minimal Elegance", "Elegant"),
    ("premium-phantom-matrix", "PHANTOM — Cyberpunk Matrix", "Cyberpunk / Neon"),
    ("premium-chronos-instruments", "CHRONOS — Precision Instruments", "Elegant"),
)


def _element(element_id: str, kind: str, x: int, y: int, width: int, height: int, **values) -> ThemeElement:
    base = dict(id=element_id, name=element_id.replace("-", " ").title(), type=kind,
                x=x, y=y, width=width, height=height)
    base.update(values)
    return ThemeElement(**base)


def _wide(accent: str, secondary: str) -> list[ThemeElement]:
    return [
        _element("brand", "text", 48, 28, 360, 50, text="ONI // SYSTEM", font_size=29,
                 font_weight=700, text_color=accent, letter_spacing=2),
        _element("clock", "clock", 1500, 24, 360, 70, font_size=50, font_weight=700,
                 alignment="right", text_color="#F4F8FF"),
        _element("cpu-ring", "ring_gauge", 48, 112, 240, 240, sensor_binding="cpu.usage",
                 thickness=16, foreground_color=accent, value_color=accent, track_color="#1A2635"),
        _element("cpu-value", "sensor_label_value", 300, 126, 350, 92,
                 sensor_binding="cpu.temperature", text="CPU", unit="°C", font_size=48,
                 font_weight=700, text_color="#F4F8FF", value_color=accent),
        _element("cpu-graph", "area_graph", 300, 242, 500, 110, sensor_binding="cpu.usage",
                 foreground_color=accent, value_color=accent, fill=True, fill_color=f"{accent}30",
                 line_width=4, track_color="#152333"),
        _element("gpu-ring", "ring_gauge", 850, 112, 240, 240, sensor_binding="gpu.usage",
                 thickness=16, foreground_color=secondary, value_color=secondary, track_color="#1A2635"),
        _element("gpu-value", "sensor_label_value", 1100, 126, 350, 92,
                 sensor_binding="gpu.temperature", text="GPU", unit="°C", font_size=48,
                 font_weight=700, text_color="#F4F8FF", value_color=secondary),
        _element("gpu-graph", "line_graph", 1100, 242, 500, 110, sensor_binding="gpu.usage",
                 foreground_color=secondary, value_color=secondary, line_width=4, track_color="#152333"),
        _element("ram", "horizontal_bar", 48, 388, 760, 34, sensor_binding="memory.usage",
                 value_color=accent, foreground_color=accent, track_color="#172231", corner_radius=8),
        _element("fps", "fps", 1640, 346, 220, 82, sensor_binding="game.fps", unit=" FPS",
                 font_size=42, font_weight=700, alignment="right", text_color="#F4F8FF", value_color=secondary),
    ]


def _compact(accent: str, secondary: str) -> list[ThemeElement]:
    return [
        _element("brand", "text", 34, 24, 360, 46, text="ONI // SYSTEM", font_size=25,
                 font_weight=700, text_color=accent, letter_spacing=2),
        _element("clock", "clock", 930, 20, 310, 58, font_size=41, font_weight=700,
                 alignment="right", text_color="#F4F8FF"),
        _element("cpu-ring", "ring_gauge", 34, 102, 200, 200, sensor_binding="cpu.usage",
                 thickness=14, foreground_color=accent, value_color=accent, track_color="#1A2635"),
        _element("cpu-value", "sensor_label_value", 250, 116, 310, 78,
                 sensor_binding="cpu.temperature", text="CPU", unit="°C", font_size=40,
                 font_weight=700, text_color="#F4F8FF", value_color=accent),
        _element("cpu-graph", "area_graph", 250, 218, 330, 84, sensor_binding="cpu.usage",
                 foreground_color=accent, value_color=accent, fill=True, fill_color=f"{accent}30", line_width=3),
        _element("gpu-ring", "ring_gauge", 650, 102, 200, 200, sensor_binding="gpu.usage",
                 thickness=14, foreground_color=secondary, value_color=secondary, track_color="#1A2635"),
        _element("gpu-value", "sensor_label_value", 866, 116, 330, 78,
                 sensor_binding="gpu.temperature", text="GPU", unit="°C", font_size=40,
                 font_weight=700, text_color="#F4F8FF", value_color=secondary),
        _element("gpu-graph", "line_graph", 866, 218, 330, 84, sensor_binding="gpu.usage",
                 foreground_color=secondary, value_color=secondary, line_width=3),
        _element("ram", "horizontal_bar", 34, 364, 700, 36, sensor_binding="memory.usage",
                 value_color=accent, foreground_color=accent, track_color="#172231", corner_radius=8),
        _element("fps", "fps", 930, 342, 266, 72, sensor_binding="game.fps", unit=" FPS",
                 font_size=37, font_weight=700, alignment="right", text_color="#F4F8FF", value_color=secondary),
    ]


def _premium_wide(accent: str, secondary: str, tone: str) -> list[ThemeElement]:
    text = "#111923" if tone == "light" else "#F7FAFF"
    muted = "#34475A" if tone == "light" else "#AFC0CF"
    panel = "#EAF5FFCC" if tone == "light" else "#03070DCC"
    track = "#A8B9C8" if tone == "light" else "#263545"
    return [
        _element("cpu-gauge", "ring_gauge", 390, 102, 230, 230, sensor_binding="cpu.usage",
                 thickness=13, foreground_color=accent, value_color=accent, track_color=track,
                 background_color=panel, corner_radius=115, glow=tone == "dark", glow_color=f"{accent}70"),
        _element("cpu-model", "sensor_value", 632, 54, 310, 32, sensor_binding="cpu.model",
                 font_size=18, font_weight=600, text_color=muted, value_color=muted,
                 background_color=panel, corner_radius=5, padding=6),
        _element("cpu-temp", "sensor_label_value", 632, 92, 310, 82, sensor_binding="cpu.temperature",
                 text="CPU", unit="°C", font_size=43, font_weight=700, text_color=text, value_color=accent,
                 background_color=panel, corner_radius=8, padding=10),
        _element("cpu-clock", "sensor_label_value", 632, 180, 310, 52, sensor_binding="cpu.clock",
                 text="CLOCK", unit=" MHz", font_size=23, font_weight=600, text_color=muted, value_color=text,
                 background_color=panel, corner_radius=6, padding=8),
        _element("cpu-graph", "area_graph", 632, 244, 310, 88, sensor_binding="cpu.usage",
                 foreground_color=accent, value_color=accent, fill=True, fill_color=f"{accent}35",
                 track_color=track, line_width=3, background_color=panel, corner_radius=6),
        _element("gpu-gauge", "ring_gauge", 1020, 102, 230, 230, sensor_binding="gpu.usage",
                 thickness=13, foreground_color=secondary, value_color=secondary, track_color=track,
                 background_color=panel, corner_radius=115, glow=tone == "dark", glow_color=f"{secondary}70"),
        _element("gpu-model", "sensor_value", 1262, 54, 300, 32, sensor_binding="gpu.model",
                 font_size=18, font_weight=600, text_color=muted, value_color=muted,
                 background_color=panel, corner_radius=5, padding=6),
        _element("gpu-temp", "sensor_label_value", 1262, 92, 300, 82, sensor_binding="gpu.temperature",
                 text="GPU", unit="°C", font_size=43, font_weight=700, text_color=text, value_color=secondary,
                 background_color=panel, corner_radius=8, padding=10),
        _element("gpu-clock", "sensor_label_value", 1262, 180, 300, 52, sensor_binding="gpu.clock",
                 text="CLOCK", unit=" MHz", font_size=23, font_weight=600, text_color=muted, value_color=text,
                 background_color=panel, corner_radius=6, padding=8),
        _element("gpu-graph", "line_graph", 1262, 244, 300, 88, sensor_binding="gpu.usage",
                 foreground_color=secondary, value_color=secondary, track_color=track, line_width=3,
                 background_color=panel, corner_radius=6),
        _element("ram", "sensor_label_value", 1580, 92, 220, 64, sensor_binding="memory.usage",
                 text="RAM", unit="%", font_size=28, font_weight=700, text_color=text, value_color=accent,
                 background_color=panel, corner_radius=7, padding=8),
        _element("ram-total", "sensor_label_value", 1580, 58, 106, 28, sensor_binding="memory.total",
                 text="RAM", unit=" GB", font_size=14, font_weight=600, text_color=muted, value_color=text,
                 background_color=panel, corner_radius=5, padding=4),
        _element("vram-total", "sensor_label_value", 1694, 58, 106, 28, sensor_binding="gpu.memory_total",
                 text="VRAM", unit=" GB", font_size=14, font_weight=600, text_color=muted, value_color=text,
                 background_color=panel, corner_radius=5, padding=4),
        _element("vram", "sensor_label_value", 1580, 166, 220, 64, sensor_binding="gpu.memory_usage",
                 text="VRAM", unit="%", font_size=28, font_weight=700, text_color=text, value_color=secondary,
                 background_color=panel, corner_radius=7, padding=8),
        _element("fps", "fps", 1580, 240, 220, 64, sensor_binding="game.fps", unit=" FPS",
                 font_size=31, font_weight=700, alignment="right", text_color=text, value_color=accent,
                 background_color=panel, corner_radius=7, padding=8),
        _element("clock", "clock", 1580, 316, 220, 54, font_size=31, font_weight=700,
                 alignment="right", text_color=text, background_color=panel, corner_radius=7, padding=8),
        _element("date", "date", 1580, 374, 220, 34, font_size=16, font_weight=600,
                 alignment="right", date_format="%d.%m.%Y  %a", text_color=muted,
                 background_color=panel, corner_radius=5, padding=5),
    ]


def _premium_compact(accent: str, secondary: str, tone: str) -> list[ThemeElement]:
    text = "#111923" if tone == "light" else "#F7FAFF"
    muted = "#34475A" if tone == "light" else "#AFC0CF"
    panel = "#EAF5FFCC" if tone == "light" else "#03070DCC"
    track = "#A8B9C8" if tone == "light" else "#263545"
    return [
        _element("cpu-gauge", "ring_gauge", 250, 118, 178, 178, sensor_binding="cpu.usage",
                 thickness=11, foreground_color=accent, value_color=accent, track_color=track,
                 background_color=panel, corner_radius=89, glow=tone == "dark", glow_color=f"{accent}70"),
        _element("cpu-model", "sensor_value", 438, 68, 236, 28, sensor_binding="cpu.model",
                 font_size=15, font_weight=600, text_color=muted, value_color=muted,
                 background_color=panel, corner_radius=5, padding=5),
        _element("cpu-temp", "sensor_label_value", 438, 102, 236, 70, sensor_binding="cpu.temperature",
                 text="CPU", unit="°C", font_size=35, font_weight=700, text_color=text, value_color=accent,
                 background_color=panel, corner_radius=7, padding=8),
        _element("cpu-clock", "sensor_label_value", 438, 180, 236, 45, sensor_binding="cpu.clock",
                 text="CLOCK", unit=" MHz", font_size=19, font_weight=600, text_color=muted, value_color=text,
                 background_color=panel, corner_radius=5, padding=7),
        _element("cpu-graph", "area_graph", 438, 238, 236, 66, sensor_binding="cpu.usage",
                 foreground_color=accent, value_color=accent, fill=True, fill_color=f"{accent}35",
                 track_color=track, line_width=3, background_color=panel, corner_radius=5),
        _element("gpu-gauge", "ring_gauge", 694, 118, 178, 178, sensor_binding="gpu.usage",
                 thickness=11, foreground_color=secondary, value_color=secondary, track_color=track,
                 background_color=panel, corner_radius=89, glow=tone == "dark", glow_color=f"{secondary}70"),
        _element("gpu-model", "sensor_value", 882, 68, 218, 28, sensor_binding="gpu.model",
                 font_size=15, font_weight=600, text_color=muted, value_color=muted,
                 background_color=panel, corner_radius=5, padding=5),
        _element("gpu-temp", "sensor_label_value", 882, 102, 218, 70, sensor_binding="gpu.temperature",
                 text="GPU", unit="°C", font_size=35, font_weight=700, text_color=text, value_color=secondary,
                 background_color=panel, corner_radius=7, padding=8),
        _element("gpu-graph", "line_graph", 882, 184, 218, 66, sensor_binding="gpu.usage",
                 foreground_color=secondary, value_color=secondary, track_color=track, line_width=3,
                 background_color=panel, corner_radius=5),
        _element("ram", "sensor_label_value", 1108, 102, 144, 58, sensor_binding="memory.usage",
                 text="RAM", unit="%", font_size=23, font_weight=700, text_color=text, value_color=accent,
                 background_color=panel, corner_radius=6, padding=6),
        _element("ram-total", "sensor_label_value", 1108, 70, 68, 26, sensor_binding="memory.total",
                 text="RAM", unit="G", font_size=12, font_weight=600, text_color=muted, value_color=text,
                 background_color=panel, corner_radius=5, padding=3),
        _element("vram-total", "sensor_label_value", 1182, 70, 70, 26, sensor_binding="gpu.memory_total",
                 text="VRAM", unit="G", font_size=12, font_weight=600, text_color=muted, value_color=text,
                 background_color=panel, corner_radius=5, padding=3),
        _element("vram", "sensor_label_value", 1108, 168, 144, 58, sensor_binding="gpu.memory_usage",
                 text="VRAM", unit="%", font_size=22, font_weight=700, text_color=text, value_color=secondary,
                 background_color=panel, corner_radius=6, padding=6),
        _element("fps", "fps", 1108, 234, 144, 54, sensor_binding="game.fps", unit=" FPS",
                 font_size=24, font_weight=700, alignment="right", text_color=text, value_color=accent,
                 background_color=panel, corner_radius=6, padding=6),
        _element("clock", "clock", 966, 326, 286, 54, font_size=32, font_weight=700,
                 alignment="right", text_color=text, background_color=panel, corner_radius=6, padding=7),
        _element("date", "date", 966, 386, 286, 32, font_size=16, font_weight=600,
                 alignment="right", date_format="%d.%m.%Y  %a", text_color=muted,
                 background_color=panel, corner_radius=5, padding=5),
    ]


def _compose_meg_gold_dragon(elements: list[ThemeElement], suffix: str) -> list[ThemeElement]:
    """Align editable telemetry with the two independently composed MEG canvases."""
    by_id = {element.id: element for element in elements}
    if suffix == "916":
        placements = {
            "cpu-gauge": (292, 103, 256, 256), "cpu-model": (565, 48, 365, 40),
            "cpu-temp": (565, 94, 365, 76), "cpu-clock": (565, 178, 365, 52),
            "cpu-graph": (565, 240, 365, 94), "gpu-gauge": (1012, 103, 256, 256),
            "gpu-model": (1285, 48, 320, 40), "gpu-temp": (1285, 94, 320, 76),
            "gpu-clock": (1285, 178, 320, 52), "gpu-graph": (1285, 240, 320, 94),
            "ram": (1640, 94, 255, 64), "ram-total": (1640, 48, 120, 40),
            "vram-total": (1768, 48, 127, 40), "vram": (1640, 166, 255, 64),
            "fps": (1640, 238, 255, 64), "clock": (1640, 314, 255, 56),
            "date": (1640, 378, 255, 42),
        }
        brand = [
            _element("meg-brand-msi", "text", 24, 145, 191, 62, text="msi", font_size=47,
                     font_weight=700, text_color="#FFF3C5", alignment="center"),
            _element("meg-brand-name", "text", 24, 211, 191, 58, text="MEG", font_size=40,
                     font_weight=700, text_color="#F4B942", alignment="center", letter_spacing=3),
        ]
    else:
        placements = {
            "cpu-gauge": (292, 142, 216, 216), "cpu-model": (520, 62, 165, 32),
            "cpu-temp": (520, 100, 165, 68), "cpu-clock": (520, 176, 165, 48),
            "cpu-graph": (520, 232, 165, 74), "gpu-gauge": (692, 142, 216, 216),
            "gpu-model": (920, 62, 175, 32), "gpu-temp": (920, 100, 175, 68),
            "gpu-graph": (920, 176, 175, 48), "ram": (1110, 100, 145, 60),
            "ram-total": (1110, 62, 70, 32), "vram-total": (1185, 62, 70, 32),
            "vram": (1110, 168, 145, 60), "fps": (1110, 236, 145, 58),
            "clock": (920, 330, 335, 54), "date": (920, 392, 335, 34),
        }
        brand = [
            _element("meg-brand-msi", "text", 20, 168, 205, 58, text="msi", font_size=43,
                     font_weight=700, text_color="#FFF3C5", alignment="center"),
            _element("meg-brand-name", "text", 20, 228, 205, 54, text="MEG", font_size=36,
                     font_weight=700, text_color="#F4B942", alignment="center", letter_spacing=3),
        ]
    for element_id, (x, y, width, height) in placements.items():
        element = by_id[element_id]
        element.x, element.y, element.width, element.height = x, y, width, height
        element.background_color = "transparent"
        element.corner_radius = 0
    for gauge_id in ("cpu-gauge", "gpu-gauge"):
        gauge = by_id[gauge_id]
        gauge.track_color = "#00000000"
        gauge.background_color = "transparent"
        gauge.thickness = 10 if suffix == "916" else 9
        gauge.glow = False
    if suffix == "686":
        by_id["cpu-temp"].font_size = 28
        by_id["cpu-clock"].font_size = 16
        by_id["gpu-temp"].font_size = 28
        by_id["gpu-model"].font_size = 13
        brand.append(_element(
            "gpu-clock", "sensor_label_value", 920, 232, 175, 74,
            sensor_binding="gpu.clock", text="CLOCK", unit=" MHz", font_size=16,
            font_weight=600, text_color="#AFC0CF", value_color="#FFF3C5",
            background_color="transparent", padding=5,
        ))
    gauge_readout_size = 28 if suffix == "916" else 23
    for prefix, label, x, y, width, height in (
        ("cpu", "CPU LOAD", *placements["cpu-gauge"]),
        ("gpu", "GPU LOAD", *placements["gpu-gauge"]),
    ):
        inset = round(width * 0.19)
        brand.append(_element(
            f"{prefix}-usage-readout", "sensor_label_value",
            x + inset, y + inset, width - 2 * inset, height - 2 * inset,
            sensor_binding=f"{prefix}.usage", text=label, unit="%", font_size=gauge_readout_size,
            font_weight=700, alignment="center", vertical_alignment="middle",
            text_color="#D4B56A", value_color="#FFF7D6", background_color="transparent",
        ))
    return brand + elements


def _mechanical_deck_elements(suffix: str) -> list[ThemeElement]:
    """Editable live telemetry aligned to the approved MSI M2 artwork blueprint."""
    gold = "#F2C96D"
    pale_gold = "#FFF1BE"
    muted = "#BDAA78"
    cpu_graph = "#F0A92E"
    gpu_graph = "#FFF0A3"
    transparent = "transparent"

    def live(element_id: str, kind: str, binding: str, x: int, y: int, width: int, height: int,
             *, text: str = "", unit: str = "", font_size: int = 22, value_color: str = pale_gold,
             alignment: str = "left", **values) -> ThemeElement:
        return _element(
            element_id, kind, x, y, width, height, sensor_binding=binding, text=text, unit=unit,
            font_size=font_size, font_weight=700, text_color=muted, value_color=value_color,
            alignment=alignment, vertical_alignment="middle", background_color=transparent,
            border_color=transparent, padding=2, animation="none", **values,
        )

    def label(element_id: str, text: str, x: int, y: int, width: int, height: int,
              *, font_size: int = 13, alignment: str = "left") -> ThemeElement:
        return _element(
            element_id, "text", x, y, width, height, text=text, font_size=font_size,
            font_weight=700, text_color=muted, alignment=alignment, vertical_alignment="middle",
            background_color=transparent, border_color=transparent, padding=1,
        )

    if suffix == "916":
        elements = [
            label("cpu-temp-label", "TEMPERATURE", 140, 52, 145, 20, font_size=14, alignment="center"),
            live("cpu-temp", "sensor_value", "cpu.temperature", 140, 73, 145, 48,
                 unit="°C", font_size=36, alignment="center"),
            label("cpu-usage-label", "UTILIZATION", 305, 52, 145, 20, font_size=14, alignment="center"),
            live("cpu-usage", "sensor_value", "cpu.usage", 305, 75, 145, 44,
                 unit="%", font_size=30, value_color=gold, alignment="center"),
            label("cpu-clock-label", "CLOCK", 470, 52, 145, 20, font_size=14, alignment="center"),
            live("cpu-clock", "sensor_value", "cpu.clock", 470, 78, 145, 38,
                 unit=" MHz", decimal_precision=0, font_size=22, alignment="center"),
            label("gpu-temp-label", "TEMPERATURE", 1290, 52, 145, 20, font_size=14, alignment="center"),
            live("gpu-temp", "sensor_value", "gpu.temperature", 1290, 73, 145, 48,
                 unit="°C", font_size=36, alignment="center"),
            label("gpu-usage-label", "UTILIZATION", 1455, 52, 145, 20, font_size=14, alignment="center"),
            live("gpu-usage", "sensor_value", "gpu.usage", 1455, 75, 145, 44,
                 unit="%", font_size=30, value_color=gold, alignment="center"),
            label("gpu-clock-label", "CLOCK", 1620, 52, 145, 20, font_size=14, alignment="center"),
            live("gpu-clock", "sensor_value", "gpu.clock", 1620, 78, 145, 38,
                 unit=" MHz", decimal_precision=0, font_size=22, alignment="center"),
            live("cpu-history", "area_graph", "cpu.usage", 350, 198, 1220, 102,
                 value_color=cpu_graph, foreground_color=cpu_graph, fill=True, fill_color="#E7962038",
                 line_width=3, history_duration=60, automatic_scale=False, scale_min=0, scale_max=100),
            live("gpu-history", "line_graph", "gpu.usage", 350, 198, 1220, 102,
                 value_color=gpu_graph, foreground_color=gpu_graph, line_width=3,
                 history_duration=60, automatic_scale=False, scale_min=0, scale_max=100),
            _element("history-legend", "text", 750, 174, 420, 20, text="CPU / GPU HISTORY · 60 SEC",
                     font_size=16, font_weight=700, text_color=muted, alignment="center",
                     background_color=transparent),
            label("ram-label", "RAM", 125, 365, 70, 22, font_size=13, alignment="center"),
            live("ram", "sensor_value", "memory.usage", 205, 359, 110, 42,
                 unit="%", font_size=27, value_color=gold, alignment="center"),
            live("ram-total", "sensor_value", "memory.total", 325, 365, 135, 30,
                 unit=" GB TOTAL", font_size=16, value_color=muted, alignment="center"),
            label("vram-label", "VRAM", 615, 365, 75, 22, font_size=13, alignment="center"),
            live("vram", "sensor_value", "gpu.memory_usage", 700, 359, 110, 42,
                 unit="%", font_size=27, alignment="center"),
            live("vram-total", "sensor_value", "gpu.memory_total", 820, 365, 135, 30,
                 unit=" GB TOTAL", font_size=16, value_color=muted, alignment="center"),
            label("fps-label", "FPS", 1135, 365, 65, 22, font_size=13, alignment="center"),
            live("fps", "fps", "game.fps", 1210, 359, 190, 42,
                 font_size=28, alignment="center", value_color=gold),
            label("time-label", "TIME", 1530, 365, 60, 22, font_size=12, alignment="center"),
            _element("clock", "clock", 1595, 358, 120, 42, font_size=28, font_weight=700,
                     text_color=pale_gold, alignment="center", background_color=transparent),
            _element("date", "date", 1720, 367, 110, 24, font_size=13, font_weight=600,
                     text_color=muted, alignment="center", date_format="%d.%m.%Y", background_color=transparent),
        ]
    else:
        elements = [
            label("cpu-heading", "CPU", 67, 48, 190, 30, font_size=20, alignment="center"),
            label("cpu-temp-label", "TEMPERATURE", 67, 105, 190, 20, font_size=14, alignment="center"),
            live("cpu-temp", "sensor_value", "cpu.temperature", 67, 126, 190, 62,
                 unit="°C", font_size=44, alignment="center"),
            label("cpu-usage-label", "UTILIZATION", 67, 204, 190, 20, font_size=14, alignment="center"),
            live("cpu-usage", "sensor_value", "cpu.usage", 67, 225, 190, 48,
                 unit="%", font_size=32, value_color=gold, alignment="center"),
            label("cpu-clock-label", "CLOCK", 67, 286, 190, 19, font_size=13, alignment="center"),
            live("cpu-clock", "sensor_value", "cpu.clock", 67, 306, 190, 34,
                 unit=" MHz", decimal_precision=0, font_size=22, alignment="center"),
            label("gpu-heading", "GPU", 1023, 48, 190, 30, font_size=20, alignment="center"),
            label("gpu-temp-label", "TEMPERATURE", 1023, 105, 190, 20, font_size=14, alignment="center"),
            live("gpu-temp", "sensor_value", "gpu.temperature", 1023, 126, 190, 62,
                 unit="°C", font_size=44, alignment="center"),
            label("gpu-usage-label", "UTILIZATION", 1023, 204, 190, 20, font_size=14, alignment="center"),
            live("gpu-usage", "sensor_value", "gpu.usage", 1023, 225, 190, 48,
                 unit="%", font_size=32, value_color=gold, alignment="center"),
            label("gpu-clock-label", "CLOCK", 1023, 286, 190, 19, font_size=13, alignment="center"),
            live("gpu-clock", "sensor_value", "gpu.clock", 1023, 306, 190, 34,
                 unit=" MHz", decimal_precision=0, font_size=22, alignment="center"),
            live("cpu-history", "area_graph", "cpu.usage", 327, 169, 626, 108,
                 value_color=cpu_graph, foreground_color=cpu_graph, fill=True, fill_color="#E7962038",
                 line_width=3, history_duration=60, automatic_scale=False, scale_min=0, scale_max=100),
            live("gpu-history", "line_graph", "gpu.usage", 327, 169, 626, 108,
                 value_color=gpu_graph, foreground_color=gpu_graph, line_width=3,
                 history_duration=60, automatic_scale=False, scale_min=0, scale_max=100),
            _element("history-legend", "text", 430, 139, 420, 24, text="CPU / GPU HISTORY · 60 SEC",
                     font_size=15, font_weight=700, text_color=muted, alignment="center",
                     background_color=transparent),
            label("time-label", "TIME", 350, 48, 50, 24, font_size=12),
            _element("clock", "clock", 405, 38, 105, 42, font_size=28, font_weight=700,
                     text_color=pale_gold, alignment="center", background_color=transparent),
            _element("date", "date", 515, 49, 90, 22, font_size=12, font_weight=600,
                     text_color=muted, alignment="center", date_format="%d.%m.%Y", background_color=transparent),
            label("fps-label", "FPS", 694, 48, 46, 24, font_size=12),
            live("fps", "fps", "game.fps", 750, 38, 180, 42,
                 font_size=28, alignment="center", value_color=gold),
            label("ram-label", "RAM", 305, 351, 80, 22, font_size=14, alignment="center"),
            live("ram", "sensor_value", "memory.usage", 390, 374, 105, 44,
                 unit="%", font_size=28, value_color=gold, alignment="center"),
            live("ram-total", "sensor_value", "memory.total", 495, 381, 110, 30,
                 unit=" GB TOTAL", font_size=14, value_color=muted, alignment="center"),
            label("vram-label", "VRAM", 700, 351, 80, 22, font_size=14, alignment="center"),
            live("vram", "sensor_value", "gpu.memory_usage", 785, 374, 105, 44,
                 unit="%", font_size=28, alignment="center"),
            live("vram-total", "sensor_value", "gpu.memory_total", 890, 381, 105, 30,
                 unit=" GB TOTAL", font_size=14, value_color=muted, alignment="center"),
        ]
    return elements


def _factory_elements(slug: str, suffix: str) -> list[ThemeElement]:
    """Five deliberately distinct, editable premium dashboard architectures."""
    wide = suffix == "916"
    transparent = "transparent"

    def item(element_id: str, kind: str, binding: str, box: tuple[int, int, int, int],
             *, text: str = "", unit: str = "", font: int = 24, color: str = "#FFFFFF",
             align: str = "center", **values) -> ThemeElement:
        return _element(
            element_id, kind, *box, sensor_binding=binding, text=text, unit=unit,
            font_size=font, font_weight=700, text_color=color, value_color=color,
            alignment=align, vertical_alignment="middle", background_color=transparent,
            border_color=transparent, padding=4, **values,
        )

    def text(element_id: str, value: str, box: tuple[int, int, int, int], *, font: int = 16,
             color: str = "#AAB7C6", align: str = "center", spacing: int = 0) -> ThemeElement:
        return _element(
            element_id, "text", *box, text=value, font_size=font, font_weight=700,
            text_color=color, alignment=align, vertical_alignment="middle",
            background_color=transparent, border_color=transparent, letter_spacing=spacing,
        )

    def clock_date(clock_box: tuple[int, int, int, int], date_box: tuple[int, int, int, int],
                   color: str, muted: str) -> list[ThemeElement]:
        return [
            _element("clock", "clock", *clock_box, font_size=30 if wide else 25, font_weight=700,
                     text_color=color, alignment="center", background_color=transparent),
            _element("date", "date", *date_box, font_size=14 if wide else 12, font_weight=600,
                     text_color=muted, alignment="center", date_format="%d.%m.%Y",
                     background_color=transparent),
        ]

    if slug == "premium-aether-holographic":
        cyan, ice, muted = "#26E9FF", "#DDFBFF", "#69AEBB"
        if wide:
            elements = [
                text("title", "AETHER // HOLOGRAPHIC TELEMETRY", (48, 24, 600, 34), font=20, color=cyan, align="left", spacing=2),
                item("cpu-ring", "ring_gauge", "cpu.usage", (82, 98, 248, 248), color=cyan,
                     thickness=14, foreground_color=cyan, track_color="#164A5A", glow=True, glow_color="#26E9FF66"),
                item("cpu-temp", "sensor_label_value", "cpu.temperature", (112, 160, 188, 92), text="CPU", unit="°C", font=42, color=ice),
                item("cpu-load-value", "sensor_label_value", "cpu.usage", (126, 253, 160, 32), text="LOAD", unit="%", font=20, color=cyan),
                item("gpu-ring", "ring_gauge", "gpu.usage", (1590, 98, 248, 248), color="#7C8CFF",
                     thickness=14, foreground_color="#7C8CFF", track_color="#232D62", glow=True, glow_color="#7C8CFF66"),
                item("gpu-temp", "sensor_label_value", "gpu.temperature", (1620, 160, 188, 92), text="GPU", unit="°C", font=42, color=ice),
                item("gpu-load-value", "sensor_label_value", "gpu.usage", (1634, 253, 160, 32), text="LOAD", unit="%", font=20, color="#8B79FF"),
                item("cpu-model", "sensor_value", "cpu.model", (372, 72, 470, 34), font=16, color=ice, align="left"),
                item("gpu-model", "sensor_value", "gpu.model", (1078, 72, 470, 34), font=16, color=ice, align="right"),
                item("history-cpu", "area_graph", "cpu.usage", (420, 154, 745, 124), color=cyan,
                     foreground_color=cyan, fill=True, fill_color="#26E9FF22", line_width=3, scale_min=0, scale_max=100),
                item("history-gpu", "line_graph", "gpu.usage", (1175, 154, 405, 124), color="#8B79FF",
                     foreground_color="#8B79FF", line_width=3, scale_min=0, scale_max=100),
                item("cpu-clock", "sensor_label_value", "cpu.clock", (380, 306, 300, 52), text="CPU CLOCK", unit=" MHz", font=22, color=ice),
                item("gpu-clock", "sensor_label_value", "gpu.clock", (1240, 306, 300, 52), text="GPU CLOCK", unit=" MHz", font=22, color=ice),
                item("ram", "sensor_label_value", "memory.usage", (700, 306, 230, 52), text="RAM", unit="%", font=24, color=cyan),
                item("ram-total", "sensor_label_value", "memory.total", (700, 366, 230, 36), text="TOTAL", unit=" GB", font=16, color=ice),
                item("vram", "sensor_label_value", "gpu.memory_usage", (990, 306, 230, 52), text="VRAM", unit="%", font=24, color="#8B79FF"),
                item("vram-total", "sensor_label_value", "gpu.memory_total", (990, 366, 230, 36), text="TOTAL", unit=" GB", font=16, color=ice),
                item("fps", "fps", "game.fps", (1488, 374, 180, 50), unit=" FPS", font=27, color=cyan),
            ] + clock_date((1680, 372, 190, 34), (1680, 408, 190, 24), ice, muted)
        else:
            elements = [
                text("title", "AETHER // HUD", (34, 20, 330, 28), font=17, color=cyan, align="left", spacing=2),
                item("cpu-ring", "ring_gauge", "cpu.usage", (42, 116, 190, 190), color=cyan, thickness=12, foreground_color=cyan, track_color="#164A5A"),
                item("cpu-temp", "sensor_label_value", "cpu.temperature", (65, 164, 144, 78), text="CPU", unit="°C", font=34, color=ice),
                item("cpu-load-value", "sensor_label_value", "cpu.usage", (72, 243, 130, 29), text="LOAD", unit="%", font=17, color=cyan),
                item("gpu-ring", "ring_gauge", "gpu.usage", (1048, 116, 190, 190), color="#7C8CFF", thickness=12, foreground_color="#7C8CFF", track_color="#232D62"),
                item("gpu-temp", "sensor_label_value", "gpu.temperature", (1071, 164, 144, 78), text="GPU", unit="°C", font=34, color=ice),
                item("gpu-load-value", "sensor_label_value", "gpu.usage", (1078, 243, 130, 29), text="LOAD", unit="%", font=17, color="#8B79FF"),
                item("cpu-model", "sensor_value", "cpu.model", (270, 60, 350, 30), font=14, color=ice, align="left"),
                item("gpu-model", "sensor_value", "gpu.model", (660, 60, 350, 30), font=14, color=ice, align="right"),
                item("history-cpu", "area_graph", "cpu.usage", (286, 132, 490, 126), color=cyan, foreground_color=cyan, fill=True, fill_color="#26E9FF22", line_width=3, scale_min=0, scale_max=100),
                item("history-gpu", "line_graph", "gpu.usage", (786, 132, 252, 126), color="#8B79FF", foreground_color="#8B79FF", line_width=3, scale_min=0, scale_max=100),
                item("cpu-clock", "sensor_label_value", "cpu.clock", (56, 332, 250, 48), text="CPU MHz", unit="", font=20, color=ice),
                item("ram", "sensor_label_value", "memory.usage", (330, 322, 180, 48), text="RAM", unit="%", font=22, color=cyan),
                item("ram-total", "sensor_label_value", "memory.total", (330, 374, 180, 34), text="TOTAL", unit=" GB", font=14, color=ice),
                item("vram", "sensor_label_value", "gpu.memory_usage", (530, 322, 180, 48), text="VRAM", unit="%", font=22, color="#8B79FF"),
                item("vram-total", "sensor_label_value", "gpu.memory_total", (530, 374, 180, 34), text="TOTAL", unit=" GB", font=14, color=ice),
                item("gpu-clock", "sensor_label_value", "gpu.clock", (730, 332, 250, 48), text="GPU MHz", unit="", font=20, color=ice),
                item("fps", "fps", "game.fps", (1018, 332, 210, 48), unit=" FPS", font=25, color=cyan),
            ] + clock_date((1018, 386, 210, 34), (1018, 422, 210, 22), ice, muted)
    elif slug == "premium-forge-industrial":
        orange, hot, muted = "#FF8A1F", "#FFD39B", "#AFA59A"
        if wide:
            elements = [
                text("title", "FORGE // MACHINE LOAD", (54, 24, 430, 34), font=21, color=orange, align="left", spacing=2),
                item("cpu-temp", "sensor_label_value", "cpu.temperature", (58, 96, 310, 86), text="CPU CORE", unit="°C", font=42, color=hot, align="left"),
                item("cpu-usage", "vertical_bar", "cpu.usage", (390, 82, 58, 210), color=orange, foreground_color=orange, track_color="#38271B", corner_radius=5),
                item("cpu-clock", "sensor_label_value", "cpu.clock", (58, 192, 310, 54), text="CLOCK", unit=" MHz", font=23, color=hot, align="left"),
                item("cpu-model", "sensor_value", "cpu.model", (58, 260, 310, 36), font=15, color=muted, align="left"),
                text("cpu-usage-label", "LOAD", (338, 296, 56, 28), font=14, color=orange),
                item("cpu-usage-value", "sensor_value", "cpu.usage", (394, 296, 72, 28), unit="%", font=15, color=hot),
                item("history-cpu", "area_graph", "cpu.usage", (500, 78, 700, 132), color=orange, foreground_color=orange, fill=True, fill_color="#FF8A1F2A", line_width=3),
                item("history-gpu", "line_graph", "gpu.usage", (500, 224, 700, 108), color="#FFE2A8", foreground_color="#FFE2A8", line_width=3),
                item("gpu-temp", "sensor_label_value", "gpu.temperature", (1270, 92, 300, 82), text="GPU CORE", unit="°C", font=40, color=hot, align="left"),
                item("gpu-usage", "ring_gauge", "gpu.usage", (1598, 72, 250, 250), color=orange, foreground_color=orange, track_color="#3A291C", thickness=18),
                item("gpu-usage-value", "sensor_label_value", "gpu.usage", (1640, 158, 166, 56), text="LOAD", unit="%", font=25, color=hot),
                item("gpu-clock", "sensor_label_value", "gpu.clock", (1270, 186, 300, 54), text="CLOCK", unit=" MHz", font=23, color=hot, align="left"),
                item("gpu-model", "sensor_value", "gpu.model", (1270, 258, 300, 36), font=15, color=muted, align="left"),
                item("ram", "horizontal_bar", "memory.usage", (60, 374, 410, 32), color=orange, foreground_color=orange, track_color="#34261D", corner_radius=4),
                item("ram-total", "sensor_label_value", "memory.total", (60, 332, 200, 34), text="RAM", unit=" GB", font=17, color=hot, align="left"),
                item("ram-usage-value", "sensor_value", "memory.usage", (290, 332, 160, 34), unit="%", font=18, color=orange, align="right"),
                item("vram", "horizontal_bar", "gpu.memory_usage", (500, 374, 410, 32), color="#FFC15B", foreground_color="#FFC15B", track_color="#34261D", corner_radius=4),
                item("vram-total", "sensor_label_value", "gpu.memory_total", (500, 332, 200, 34), text="VRAM", unit=" GB", font=17, color=hot, align="left"),
                item("vram-usage-value", "sensor_value", "gpu.memory_usage", (735, 332, 160, 34), unit="%", font=18, color="#FFC15B", align="right"),
                item("fps", "fps", "game.fps", (1240, 354, 220, 60), unit=" FPS", font=31, color=orange),
            ] + clock_date((1500, 350, 190, 38), (1500, 392, 190, 24), hot, muted)
        else:
            elements = [
                text("title", "FORGE // INDUSTRIAL", (34, 20, 360, 30), font=18, color=orange, align="left", spacing=2),
                item("cpu-temp", "sensor_label_value", "cpu.temperature", (42, 82, 260, 72), text="CPU", unit="°C", font=36, color=hot, align="left"),
                item("cpu-usage", "vertical_bar", "cpu.usage", (316, 72, 52, 190), color=orange, foreground_color=orange, track_color="#38271B", corner_radius=4),
                item("cpu-clock", "sensor_label_value", "cpu.clock", (42, 164, 260, 48), text="CLOCK", unit=" MHz", font=20, color=hot, align="left"),
                item("cpu-model", "sensor_value", "cpu.model", (42, 226, 260, 48), font=14, color=muted, align="left"),
                item("history-cpu", "area_graph", "cpu.usage", (410, 86, 450, 104), color=orange, foreground_color=orange, fill=True, fill_color="#FF8A1F2A", line_width=3),
                item("history-gpu", "line_graph", "gpu.usage", (410, 208, 450, 90), color="#FFE2A8", foreground_color="#FFE2A8", line_width=3),
                item("gpu-model", "sensor_value", "gpu.model", (900, 70, 320, 22), font=12, color=muted, align="right"),
                item("gpu-temp", "sensor_label_value", "gpu.temperature", (910, 98, 146, 58), text="GPU", unit="°C", font=29, color=hot, align="left"),
                item("gpu-usage", "ring_gauge", "gpu.usage", (1062, 150, 176, 176), color=orange, foreground_color=orange, track_color="#3A291C", thickness=14),
                item("gpu-usage-value", "sensor_label_value", "gpu.usage", (1084, 214, 132, 48), text="LOAD", unit="%", font=21, color=hot),
                text("gpu-clock-label", "CORE CLOCK", (910, 168, 146, 22), font=13, color=orange, align="left"),
                item("gpu-clock", "sensor_value", "gpu.clock", (910, 192, 146, 32), unit=" MHz", font=21, color=hot, align="left"),
                text("cpu-usage-label", "LOAD", (260, 276, 52, 22), font=12, color=orange),
                item("cpu-usage-value", "sensor_value", "cpu.usage", (312, 276, 68, 22), unit="%", font=13, color=hot),
                item("ram", "horizontal_bar", "memory.usage", (42, 364, 330, 30), color=orange, foreground_color=orange, track_color="#34261D", corner_radius=4),
                item("ram-total", "sensor_label_value", "memory.total", (42, 322, 180, 34), text="RAM", unit=" GB", font=16, color=hot, align="left"),
                item("ram-usage-value", "sensor_value", "memory.usage", (230, 322, 140, 34), unit="%", font=18, color=orange, align="right"),
                item("vram", "horizontal_bar", "gpu.memory_usage", (410, 364, 330, 30), color="#FFC15B", foreground_color="#FFC15B", track_color="#34261D", corner_radius=4),
                item("vram-total", "sensor_label_value", "gpu.memory_total", (410, 322, 180, 34), text="VRAM", unit=" GB", font=16, color=hot, align="left"),
                item("vram-usage-value", "sensor_value", "gpu.memory_usage", (600, 322, 135, 34), unit="%", font=18, color="#FFC15B", align="right"),
                item("fps", "fps", "game.fps", (794, 354, 190, 52), unit=" FPS", font=28, color=orange),
            ] + clock_date((1010, 354, 210, 34), (1010, 392, 210, 24), hot, muted)
    elif slug == "premium-silk-elegance":
        ink, silver, blue = "#17212E", "#667587", "#4B8FB8"
        if wide:
            elements = [
                text("title", "SILK", (70, 34, 240, 48), font=34, color=ink, align="left", spacing=5),
                item("cpu-model", "sensor_value", "cpu.model", (70, 94, 500, 32), font=16, color=silver, align="left"),
                item("cpu-temp", "sensor_value", "cpu.temperature", (70, 132, 320, 104), unit="°C", font=70, color=ink, align="left"),
                item("cpu-usage", "sensor_label_value", "cpu.usage", (400, 150, 180, 62), text="CPU LOAD", unit="%", font=25, color=blue),
                item("cpu-clock", "sensor_label_value", "cpu.clock", (70, 246, 310, 46), text="CLOCK", unit=" MHz", font=20, color=silver, align="left"),
                item("gpu-model", "sensor_value", "gpu.model", (1350, 94, 500, 32), font=16, color=silver, align="right"),
                item("gpu-temp", "sensor_value", "gpu.temperature", (1530, 132, 320, 104), unit="°C", font=70, color=ink, align="right"),
                item("gpu-usage", "sensor_label_value", "gpu.usage", (1340, 150, 180, 62), text="GPU LOAD", unit="%", font=25, color=blue),
                item("gpu-clock", "sensor_label_value", "gpu.clock", (1540, 246, 310, 46), text="CLOCK", unit=" MHz", font=20, color=silver, align="right"),
                text("history-title", "CPU / GPU HISTORY · 60 SEC", (760, 48, 400, 22), font=13, color=silver),
                item("history-cpu", "line_graph", "cpu.usage", (610, 122, 700, 72), color=blue, foreground_color=blue, line_width=3),
                item("history-gpu", "line_graph", "gpu.usage", (610, 210, 700, 82), color="#99AABC", foreground_color="#99AABC", line_width=3),
                item("ram", "horizontal_bar", "memory.usage", (190, 354, 520, 18), color=blue, foreground_color=blue, track_color="#D5DCE3", corner_radius=9),
                item("ram-usage-value", "sensor_value", "memory.usage", (490, 314, 210, 30), unit="%", font=18, color=blue, align="right"),
                item("ram-total", "sensor_label_value", "memory.total", (190, 382, 260, 34), text="RAM TOTAL", unit=" GB", font=16, color=ink, align="left"),
                item("vram", "horizontal_bar", "gpu.memory_usage", (760, 354, 520, 18), color="#7D8D9C", foreground_color="#7D8D9C", track_color="#D5DCE3", corner_radius=9),
                item("vram-usage-value", "sensor_value", "gpu.memory_usage", (1060, 314, 210, 30), unit="%", font=18, color=silver, align="right"),
                item("vram-total", "sensor_label_value", "gpu.memory_total", (760, 382, 260, 34), text="VRAM TOTAL", unit=" GB", font=16, color=ink, align="left"),
                item("fps", "fps", "game.fps", (1330, 350, 180, 58), unit=" FPS", font=29, color=ink),
            ] + clock_date((1580, 348, 230, 42), (1580, 394, 230, 24), ink, silver)
        else:
            elements = [
                text("title", "SILK", (48, 26, 190, 42), font=30, color=ink, align="left", spacing=5),
                item("cpu-model", "sensor_value", "cpu.model", (48, 86, 390, 30), font=14, color=silver, align="left"),
                item("cpu-temp", "sensor_value", "cpu.temperature", (48, 120, 220, 88), unit="°C", font=58, color=ink, align="left"),
                item("cpu-usage", "sensor_label_value", "cpu.usage", (278, 134, 134, 54), text="CPU", unit="%", font=22, color=blue),
                item("cpu-clock", "sensor_label_value", "cpu.clock", (48, 218, 300, 42), text="CLOCK", unit=" MHz", font=18, color=silver, align="left"),
                item("gpu-model", "sensor_value", "gpu.model", (842, 86, 390, 30), font=14, color=silver, align="right"),
                item("gpu-temp", "sensor_value", "gpu.temperature", (1000, 120, 232, 88), unit="°C", font=58, color=ink, align="right"),
                item("gpu-usage", "sensor_label_value", "gpu.usage", (868, 134, 124, 54), text="GPU", unit="%", font=22, color=blue),
                item("gpu-clock", "sensor_label_value", "gpu.clock", (980, 218, 252, 42), text="CLOCK", unit=" MHz", font=18, color=silver, align="right"),
                text("history-title", "CPU / GPU HISTORY · 60 SEC", (470, 48, 340, 22), font=13, color=silver),
                item("history-cpu", "line_graph", "cpu.usage", (430, 116, 420, 72), color=blue, foreground_color=blue, line_width=3),
                item("history-gpu", "line_graph", "gpu.usage", (430, 202, 420, 72), color="#8999A9", foreground_color="#8999A9", line_width=3),
                item("ram", "horizontal_bar", "memory.usage", (58, 340, 360, 16), color=blue, foreground_color=blue, track_color="#D5DCE3", corner_radius=8),
                item("ram-usage-value", "sensor_value", "memory.usage", (278, 302, 136, 30), unit="%", font=17, color=blue, align="right"),
                item("ram-total", "sensor_label_value", "memory.total", (58, 368, 210, 32), text="RAM", unit=" GB", font=15, color=ink, align="left"),
                item("vram", "horizontal_bar", "gpu.memory_usage", (458, 340, 360, 16), color="#7D8D9C", foreground_color="#7D8D9C", track_color="#D5DCE3", corner_radius=8),
                item("vram-usage-value", "sensor_value", "gpu.memory_usage", (678, 302, 136, 30), unit="%", font=17, color=silver, align="right"),
                item("vram-total", "sensor_label_value", "gpu.memory_total", (458, 368, 210, 32), text="VRAM", unit=" GB", font=15, color=ink, align="left"),
                item("fps", "fps", "game.fps", (850, 338, 150, 52), unit=" FPS", font=26, color=ink),
            ] + clock_date((1018, 336, 210, 38), (1018, 378, 210, 24), ink, silver)
    elif slug == "premium-phantom-matrix":
        magenta, violet, pale = "#FF35E8", "#8B5CFF", "#F6E9FF"
        if wide:
            elements = [
                text("title", "PHANTOM / MATRIX", (52, 24, 420, 36), font=22, color=magenta, align="left", spacing=3),
                item("cpu-model", "sensor_value", "cpu.model", (52, 78, 520, 34), font=15, color=pale, align="left"),
                item("cpu-temp", "sensor_label_value", "cpu.temperature", (52, 120, 310, 82), text="CPU", unit="°C", font=40, color=magenta, align="left"),
                item("cpu-usage", "arc_gauge", "cpu.usage", (385, 88, 245, 180), color=magenta, foreground_color=magenta, track_color="#451347", thickness=15),
                item("cpu-usage-value", "sensor_value", "cpu.usage", (430, 155, 170, 54), unit="%", font=32, color=pale),
                item("cpu-clock", "sensor_label_value", "cpu.clock", (52, 216, 310, 52), text="CLOCK", unit=" MHz", font=21, color=pale, align="left"),
                item("history-cpu", "area_graph", "cpu.usage", (660, 68, 760, 150), color=magenta, foreground_color=magenta, fill=True, fill_color="#FF35E827", line_width=3),
                item("history-gpu", "line_graph", "gpu.usage", (770, 234, 650, 104), color=violet, foreground_color=violet, line_width=4),
                item("gpu-model", "sensor_value", "gpu.model", (1450, 62, 410, 34), font=15, color=pale, align="right"),
                item("gpu-temp", "sensor_label_value", "gpu.temperature", (1510, 108, 350, 74), text="GPU", unit="°C", font=38, color=violet, align="right"),
                item("gpu-usage", "sensor_label_value", "gpu.usage", (1510, 190, 350, 52), text="UTIL", unit="%", font=25, color=magenta, align="right"),
                item("gpu-clock", "sensor_label_value", "gpu.clock", (1510, 250, 350, 50), text="CLOCK", unit=" MHz", font=21, color=pale, align="right"),
                item("ram", "sensor_label_value", "memory.usage", (70, 340, 240, 54), text="RAM", unit="%", font=25, color=magenta, align="left"),
                item("ram-total", "sensor_label_value", "memory.total", (320, 340, 220, 54), text="TOTAL", unit=" GB", font=18, color=pale, align="left"),
                item("vram", "sensor_label_value", "gpu.memory_usage", (570, 356, 220, 52), text="VRAM", unit="%", font=24, color=violet),
                item("vram-total", "sensor_label_value", "gpu.memory_total", (800, 356, 220, 52), text="TOTAL", unit=" GB", font=18, color=pale),
                item("fps", "fps", "game.fps", (1100, 360, 180, 52), unit=" FPS", font=27, color=magenta),
            ] + clock_date((1480, 358, 180, 38), (1670, 364, 180, 28), pale, violet)
        else:
            elements = [
                text("title", "PHANTOM / MATRIX", (34, 22, 360, 32), font=19, color=magenta, align="left", spacing=2),
                item("cpu-model", "sensor_value", "cpu.model", (34, 70, 400, 30), font=13, color=pale, align="left"),
                item("cpu-temp", "sensor_label_value", "cpu.temperature", (34, 108, 250, 70), text="CPU", unit="°C", font=34, color=magenta, align="left"),
                item("cpu-usage", "arc_gauge", "cpu.usage", (285, 88, 190, 150), color=magenta, foreground_color=magenta, track_color="#451347", thickness=13),
                item("cpu-usage-value", "sensor_value", "cpu.usage", (320, 142, 130, 48), unit="%", font=27, color=pale),
                item("cpu-clock", "sensor_label_value", "cpu.clock", (34, 190, 250, 46), text="CLOCK", unit=" MHz", font=18, color=pale, align="left"),
                item("history-cpu", "area_graph", "cpu.usage", (500, 70, 440, 128), color=magenta, foreground_color=magenta, fill=True, fill_color="#FF35E827", line_width=3),
                item("history-gpu", "line_graph", "gpu.usage", (560, 214, 380, 92), color=violet, foreground_color=violet, line_width=3),
                item("gpu-model", "sensor_value", "gpu.model", (960, 66, 286, 32), font=13, color=pale, align="right"),
                item("gpu-temp", "sensor_label_value", "gpu.temperature", (976, 108, 270, 64), text="GPU", unit="°C", font=32, color=violet, align="right"),
                item("gpu-usage", "sensor_label_value", "gpu.usage", (976, 180, 270, 46), text="UTIL", unit="%", font=21, color=magenta, align="right"),
                item("gpu-clock", "sensor_label_value", "gpu.clock", (976, 232, 270, 44), text="CLOCK", unit=" MHz", font=18, color=pale, align="right"),
                item("ram", "sensor_label_value", "memory.usage", (42, 342, 180, 48), text="RAM", unit="%", font=22, color=magenta, align="left"),
                item("ram-total", "sensor_label_value", "memory.total", (230, 342, 175, 48), text="TOTAL", unit=" GB", font=15, color=pale, align="left"),
                item("vram", "sensor_label_value", "gpu.memory_usage", (420, 354, 180, 46), text="VRAM", unit="%", font=21, color=violet),
                item("vram-total", "sensor_label_value", "gpu.memory_total", (608, 354, 170, 46), text="TOTAL", unit=" GB", font=15, color=pale),
                item("fps", "fps", "game.fps", (800, 356, 150, 46), unit=" FPS", font=24, color=magenta),
            ] + clock_date((984, 344, 230, 38), (984, 386, 230, 24), pale, violet)
    else:  # CHRONOS
        gold, cream, muted = "#D9A441", "#FFF0C7", "#B5A078"
        if wide:
            elements = [
                text("title", "CHRONOS / PRECISION ENGINE", (54, 27, 650, 34), font=22, color=gold, align="left", spacing=2),
                text("cpu-heading", "01  /  PROCESSOR", (74, 111, 250, 28), font=18, color=gold, align="left"),
                item("cpu-model", "sensor_value", "cpu.model", (350, 111, 960, 28), font=17, color=muted, align="right"),
                text("cpu-temp-label", "TEMPERATURE", (74, 151, 240, 20), font=14, color=muted, align="left"),
                item("cpu-temp", "sensor_value", "cpu.temperature", (74, 172, 250, 52), unit="°C", font=48, color=cream, align="left"),
                text("cpu-load-label", "UTILIZATION", (350, 151, 175, 20), font=14, color=muted, align="left"),
                item("cpu-usage", "sensor_value", "cpu.usage", (350, 173, 175, 49), unit="%", font=34, color=cream, align="left"),
                text("cpu-clock-label", "CORE CLOCK", (560, 151, 210, 20), font=14, color=muted, align="left"),
                item("cpu-clock", "sensor_value", "cpu.clock", (560, 173, 215, 49), unit=" MHz", font=29, color=cream, align="left"),
                text("cpu-bar-label", "LOAD INDEX", (808, 151, 300, 20), font=14, color=muted, align="left"),
                item("cpu-bar", "horizontal_bar", "cpu.usage", (808, 186, 558, 18), color=gold, foreground_color=gold, track_color="#443420", corner_radius=3),
                text("gpu-heading", "02  /  GRAPHICS", (74, 255, 250, 28), font=18, color=gold, align="left"),
                item("gpu-model", "sensor_value", "gpu.model", (350, 255, 960, 28), font=17, color=muted, align="right"),
                text("gpu-temp-label", "TEMPERATURE", (74, 295, 240, 20), font=14, color=muted, align="left"),
                item("gpu-temp", "sensor_value", "gpu.temperature", (74, 316, 250, 52), unit="°C", font=48, color=cream, align="left"),
                text("gpu-load-label", "UTILIZATION", (350, 295, 175, 20), font=14, color=muted, align="left"),
                item("gpu-usage", "sensor_value", "gpu.usage", (350, 317, 175, 49), unit="%", font=34, color=cream, align="left"),
                text("gpu-clock-label", "CORE CLOCK", (560, 295, 210, 20), font=14, color=muted, align="left"),
                item("gpu-clock", "sensor_value", "gpu.clock", (560, 317, 215, 49), unit=" MHz", font=29, color=cream, align="left"),
                text("gpu-bar-label", "LOAD INDEX", (808, 295, 300, 20), font=14, color=muted, align="left"),
                item("gpu-bar", "horizontal_bar", "gpu.usage", (808, 330, 558, 18), color="#E6C17C", foreground_color="#E6C17C", track_color="#443420", corner_radius=3),
                item("ram", "sensor_label_value", "memory.usage", (74, 392, 200, 30), text="RAM", unit="%", font=20, color=gold, align="left"),
                item("ram-total", "sensor_value", "memory.total", (280, 392, 130, 30), unit=" GB", font=16, color=muted, align="left"),
                item("vram", "sensor_label_value", "gpu.memory_usage", (472, 392, 220, 30), text="VRAM", unit="%", font=20, color=gold, align="left"),
                item("vram-total", "sensor_value", "gpu.memory_total", (696, 392, 130, 30), unit=" GB", font=16, color=muted, align="left"),
                item("fps", "fps", "game.fps", (1112, 391, 245, 32), unit=" FPS", font=23, color=cream, align="right"),
            ] + clock_date((1060, 25, 140, 35), (1220, 29, 190, 27), cream, muted)
        else:
            elements = [
                text("title", "CHRONOS / PRECISION", (38, 25, 440, 32), font=20, color=gold, align="left", spacing=2),
                text("cpu-heading", "01 / PROCESSOR", (382, 108, 220, 26), font=16, color=gold, align="left"),
                item("cpu-model", "sensor_value", "cpu.model", (610, 108, 590, 26), font=15, color=muted, align="right"),
                text("cpu-temp-label", "TEMP", (382, 150, 190, 18), font=13, color=muted, align="left"),
                item("cpu-temp", "sensor_value", "cpu.temperature", (382, 168, 200, 54), unit="°C", font=43, color=cream, align="left"),
                text("cpu-load-label", "LOAD", (610, 150, 155, 18), font=13, color=muted, align="left"),
                item("cpu-usage", "sensor_value", "cpu.usage", (610, 169, 155, 50), unit="%", font=31, color=cream, align="left"),
                text("cpu-clock-label", "CLOCK", (794, 150, 185, 18), font=13, color=muted, align="left"),
                item("cpu-clock", "sensor_value", "cpu.clock", (794, 169, 190, 50), unit=" MHz", font=25, color=cream, align="left"),
                item("cpu-bar", "horizontal_bar", "cpu.usage", (1010, 188, 195, 17), color=gold, foreground_color=gold, track_color="#443420", corner_radius=3),
                text("gpu-heading", "02 / GRAPHICS", (382, 256, 220, 26), font=16, color=gold, align="left"),
                item("gpu-model", "sensor_value", "gpu.model", (610, 256, 590, 26), font=15, color=muted, align="right"),
                text("gpu-temp-label", "TEMP", (382, 298, 190, 18), font=13, color=muted, align="left"),
                item("gpu-temp", "sensor_value", "gpu.temperature", (382, 316, 200, 54), unit="°C", font=43, color=cream, align="left"),
                text("gpu-load-label", "LOAD", (610, 298, 155, 18), font=13, color=muted, align="left"),
                item("gpu-usage", "sensor_value", "gpu.usage", (610, 317, 155, 50), unit="%", font=31, color=cream, align="left"),
                text("gpu-clock-label", "CLOCK", (794, 298, 185, 18), font=13, color=muted, align="left"),
                item("gpu-clock", "sensor_value", "gpu.clock", (794, 317, 190, 50), unit=" MHz", font=25, color=cream, align="left"),
                item("gpu-bar", "horizontal_bar", "gpu.usage", (1010, 336, 195, 17), color="#E6C17C", foreground_color="#E6C17C", track_color="#443420", corner_radius=3),
                item("ram", "sensor_label_value", "memory.usage", (382, 409, 150, 30), text="RAM", unit="%", font=17, color=gold, align="left"),
                item("ram-total", "sensor_value", "memory.total", (532, 409, 108, 30), unit=" GB", font=15, color=muted, align="left"),
                item("vram", "sensor_label_value", "gpu.memory_usage", (664, 409, 165, 30), text="VRAM", unit="%", font=17, color=gold, align="left"),
                item("vram-total", "sensor_value", "gpu.memory_total", (829, 409, 108, 30), unit=" GB", font=15, color=muted, align="left"),
                item("fps", "fps", "game.fps", (1008, 407, 195, 32), unit=" FPS", font=20, color=cream, align="right"),
            ] + clock_date((1010, 25, 95, 35), (1110, 28, 140, 30), cream, muted)
    return elements


def builtin_sensor_themes() -> tuple[SensorTheme, ...]:
    output: list[SensorTheme] = []
    for slug, family, category, background, accent, secondary in _FAMILIES:
        for suffix, preset, size, builder, display in (
            ("916", "0416:5408", (1920, 462), _wide, "Thermalright Trofeo Vision 9.16"),
            ("686", "0416:5302", (1280, 480), _compact, "Thermalright Trofeo Vision 6.86"),
        ):
            output.append(SensorTheme(
                f"{slug}-{suffix}", f"{family} · {display.split()[-1]}\"",
                ThemeCanvas(*size, preset), builder(accent, secondary),
                description=f"A native {size[0]} × {size[1]} {family} dashboard.",
                author="ONI", background_color=background,
                metadata={
                    "family": family, "category": category,
                    "tags": [slug.replace("-", " "), "dashboard", "performance", suffix],
                    "compatible_devices": [preset],
                    "oni_engine": {"minimum_version": 2, "capabilities": ["basic-elements", "graphs"]},
                },
            ))
    for slug, family, category, accent, secondary, tone in _PREMIUM_FAMILIES:
        for suffix, preset, size, builder, display in (
            ("916", "0416:5408", (1920, 462), _premium_wide, "9.16"),
            ("686", "0416:5302", (1280, 480), _premium_compact, "6.86"),
        ):
            elements = builder(accent, secondary, tone)
            if slug == "premium-meg-gold-dragon":
                elements = _compose_meg_gold_dragon(elements, suffix)
            output.append(SensorTheme(
                f"{slug}-{suffix}", f"{family} · {display}\"",
                ThemeCanvas(*size, preset), elements,
                description=f"A reference-matched premium {family} dashboard for {size[0]} × {size[1]}.",
                author="ONI", background_color="#000000", background_asset="assets/background.webp",
                background_fit="stretch", metadata={
                    "family": family, "category": category,
                    "tags": ["premium", "reference matched", slug.replace("premium-", "").replace("-", " "), suffix],
                    "compatible_devices": [preset],
                    "oni_engine": {"minimum_version": 2, "capabilities": ["basic-elements", "graphs", "images"]},
                },
            ))
    for slug, family, category in _PROTOTYPE_FAMILIES:
        for suffix, preset, size, display in (
            ("916", "0416:5408", (1920, 462), "9.16"),
            ("686", "0416:5302", (1280, 480), "6.86"),
        ):
            output.append(SensorTheme(
                f"{slug}-{suffix}", f"{family} · {display}\"",
                ThemeCanvas(*size, preset), _mechanical_deck_elements(suffix),
                description=f"An exact-native working MSI M2 telemetry prototype for {size[0]} × {size[1]}.",
                author="ONI", background_color="#050403", background_asset="assets/background.webp",
                background_fit="stretch", metadata={
                    "family": family, "category": category,
                    "tags": ["premium", "prototype", "mechanical", "telemetry", "msi meg", suffix],
                    "compatible_devices": [preset],
                    "animation_modes": {
                        "off": {"fps": 1, "description": "Live values without interpolation or decorative motion."},
                        "low": {"fps": 5, "description": "Bounded history graphs using the shared display scheduler."},
                    },
                    "oni_engine": {"minimum_version": 2, "capabilities": ["basic-elements", "graphs", "images"]},
                },
            ))
    for slug, family, category in _FACTORY_FAMILIES:
        for suffix, preset, size, display in (
            ("916", "0416:5408", (1920, 462), "9.16"),
            ("686", "0416:5302", (1280, 480), "6.86"),
        ):
            output.append(SensorTheme(
                f"{slug}-{suffix}", f"{family} · {display}\"",
                ThemeCanvas(*size, preset), _factory_elements(slug, suffix),
                description=f"An original exact-native {family} dashboard for {size[0]} × {size[1]}.",
                author="ONI", background_color="#05070A", background_asset="assets/background.webp",
                background_fit="stretch", metadata={
                    "family": family, "category": category,
                    "tags": ["premium", "factory", slug.replace("premium-", "").replace("-", " "), suffix],
                    "compatible_devices": [preset],
                    "oni_engine": {"minimum_version": 2, "capabilities": ["basic-elements", "graphs", "images"]},
                },
            ))
    return tuple(output)


BUILTIN_SENSOR_THEMES = builtin_sensor_themes()
BUILTIN_THEME_CATEGORIES = tuple(dict.fromkeys(item[2] for item in _FAMILIES))
