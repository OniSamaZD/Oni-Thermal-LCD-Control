"""Per-display live runtime for data-driven sensor themes.

This module is deliberately transport agnostic.  It renders at most one image
when a display is due; the GUI remains the sole owner of DisplaySession and of
the physical device handle.
"""

from __future__ import annotations

from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime
import math
from pathlib import Path
import time
from typing import Iterable, Mapping

from PIL import Image

from .sensor_theme import DISPLAY_PRESETS, SensorBindingResolver, SensorTheme
from .sensor_theme_renderer import SensorThemeRenderer
from .sensors import SensorValue


SENSOR_THEME_FPS = (1, 2, 5, 10, 15, 30)
MAX_HISTORY_SAMPLES = 36_000


@dataclass(slots=True)
class ActiveSensorTheme:
    device_id: str
    theme: SensorTheme
    asset_root: Path | None
    fps: int
    persisted_theme_id: str
    output_mode: str = "hardware_monitor"
    overlay_opacity: float = 1.0
    renderer: SensorThemeRenderer = field(default_factory=SensorThemeRenderer)
    history: dict[str, deque[tuple[float, float]]] = field(default_factory=dict)
    history_durations: dict[str, float] = field(default_factory=dict)
    bindings: tuple[str, ...] = ()
    has_time: bool = False
    has_animation: bool = False
    next_frame_at: float = 0.0
    last_signature: tuple[object, ...] | None = None
    rendered_once: bool = False
    render_count: int = 0
    skipped_count: int = 0
    error_count: int = 0
    last_error: str = ""


class SensorThemeOutputRuntime:
    """Bounded scheduler state for independent LCD theme outputs.

    The caller owns the timer, sensor service, encoder, and DisplaySession.  A
    runtime instance therefore cannot open a USB session or create a polling
    thread accidentally.
    """

    def __init__(self, *, clock=time.perf_counter) -> None:
        self.clock = clock
        self._states: dict[str, ActiveSensorTheme] = {}
        self.resolver = SensorBindingResolver()

    @property
    def active_device_ids(self) -> tuple[str, ...]:
        return tuple(self._states)

    def state(self, device_id: str) -> ActiveSensorTheme | None:
        return self._states.get(device_id)

    def needs_updates(self, device_id: str) -> bool:
        state = self._states.get(device_id)
        if state is None:
            return False
        if not state.rendered_once:
            return True
        if getattr(state.theme, "engine", "") == "studio2":
            return state.theme.needs_live_updates()
        return any(
            element.visible and (bool(element.sensor_binding) or element.type in {"clock", "date", "line_graph", "area_graph"} or element.animation != "none")
            for element in state.theme.elements
        )

    def apply(
        self, device_id: str, theme: SensorTheme, *, asset_root: Path | None = None,
        fps: int = 2, persisted_theme_id: str | None = None,
        output_mode: str = "hardware_monitor", overlay_opacity: float = 1.0,
    ) -> ActiveSensorTheme:
        if device_id not in DISPLAY_PRESETS:
            raise ValueError(f"unsupported display: {device_id}")
        fps = int(fps)
        if fps not in SENSOR_THEME_FPS:
            raise ValueError(f"unsupported sensor theme FPS: {fps}")
        if getattr(theme, "engine", "") == "studio2":
            return self._apply_studio2(device_id, theme, asset_root, fps, persisted_theme_id, output_mode, overlay_opacity)
        # Runtime state is detached from the editor so unsaved edits can keep
        # rendering safely while the user continues editing the document.
        runtime_theme = SensorTheme.from_dict(deepcopy(theme.to_dict()))
        durations: dict[str, float] = {}
        for element in runtime_theme.elements:
            if element.visible and element.type in {"line_graph", "area_graph"}:
                durations[element.sensor_binding] = max(
                    durations.get(element.sensor_binding, 0.0), float(element.history_duration),
                )
        history = {
            binding: deque(maxlen=min(MAX_HISTORY_SAMPLES, max(2, math.ceil(duration * fps) + 2)))
            for binding, duration in durations.items()
        }
        state = ActiveSensorTheme(
            device_id=device_id,
            theme=runtime_theme,
            asset_root=Path(asset_root) if asset_root is not None else None,
            fps=fps,
            persisted_theme_id=persisted_theme_id or runtime_theme.id,
            output_mode=str(output_mode), overlay_opacity=max(0.0,min(1.0,float(overlay_opacity))),
            history=history,
            history_durations=durations,
            bindings=tuple(sorted({element.sensor_binding for element in runtime_theme.elements if element.visible and element.sensor_binding})),
            has_time=any(element.visible and element.type in {"clock", "date"} for element in runtime_theme.elements),
            has_animation=any(element.visible and element.animation != "none" for element in runtime_theme.elements),
        )
        self._states[device_id] = state
        return state

    def _apply_studio2(self, device_id, theme, asset_root, fps, persisted_theme_id, output_mode, overlay_opacity) -> ActiveSensorTheme:
        """Studio 2 documents (second engine) bring their own renderer; scheduling, history and output are shared."""
        runtime_theme = theme.clone()
        durations = runtime_theme.history_durations()
        history = {
            binding: deque(maxlen=min(MAX_HISTORY_SAMPLES, max(2, math.ceil(duration * fps) + 2)))
            for binding, duration in durations.items()
        }
        state = ActiveSensorTheme(
            device_id=device_id, theme=runtime_theme, asset_root=Path(asset_root) if asset_root is not None else None, fps=fps,
            persisted_theme_id=persisted_theme_id or runtime_theme.id, output_mode=str(output_mode),
            overlay_opacity=max(0.0, min(1.0, float(overlay_opacity))), renderer=runtime_theme.create_renderer(),
            history=history, history_durations=durations, bindings=runtime_theme.bindings(),
            has_time=runtime_theme.has_time(), has_animation=runtime_theme.has_animation(),
        )
        self._states[device_id] = state
        return state

    def stop(self, device_id: str) -> ActiveSensorTheme | None:
        return self._states.pop(device_id, None)

    def clear(self) -> None:
        self._states.clear()

    def render_due(
        self, device_id: str, values: Mapping[str, object] | Iterable[SensorValue], *,
        monotonic_now: float | None = None, wall_time: datetime | None = None,
    ) -> Image.Image | None:
        state = self._states.get(device_id)
        if state is None:
            return None
        now = self.clock() if monotonic_now is None else float(monotonic_now)
        interval = 1.0 / state.fps
        # The Qt timer that drives this fires a few ms early or late; a frame that is due within 15 % of an interval is
        # rendered now instead of waiting one more tick (that wait made 10 FPS themes deliver ~9.1 FPS).
        if now + 1e-9 < state.next_frame_at - interval * 0.15:
            state.skipped_count += 1
            return None
        if state.next_frame_at <= 0:
            state.next_frame_at = now + interval
        else:
            missed = max(0, math.floor((now - state.next_frame_at) / interval))
            state.next_frame_at += (missed + 1) * interval

        resolved = self.resolver.resolve_many(state.bindings, values)
        self._sample_history(state, resolved, now)
        signature = self._signature(state, resolved, wall_time or datetime.now())
        has_graph = bool(state.history)
        if state.rendered_once and not has_graph and not state.has_time and not state.has_animation and signature == state.last_signature:
            state.skipped_count += 1
            return None
        try:
            image = state.renderer.render(
                state.theme, resolved, history=state.history, asset_root=state.asset_root,
                output_size=DISPLAY_PRESETS[device_id], now=wall_time,
                transparent_background=state.output_mode == "media_with_sensor_overlay",
            )
            if state.output_mode == "media_with_sensor_overlay" and state.overlay_opacity < 1:
                image.putalpha(image.getchannel("A").point(lambda value:round(value*state.overlay_opacity)))
        except Exception as exc:
            state.error_count += 1; state.last_error = str(exc)
            return None
        state.last_signature = signature
        state.rendered_once = True
        state.render_count += 1
        state.last_error = ""
        return image

    def _sample_history(
        self, state: ActiveSensorTheme, values: Mapping[str, object], now: float,
    ) -> None:
        for binding, samples in state.history.items():
            resolved = self.resolver.resolve(binding, values)
            if resolved.available:
                try:
                    samples.append((now, float(resolved.value)))
                except (TypeError, ValueError):
                    pass
            cutoff = now - state.history_durations[binding]
            while samples and samples[0][0] < cutoff:
                samples.popleft()

    def _signature(
        self, state: ActiveSensorTheme, values: Mapping[str, object] | Iterable[SensorValue], wall_time: datetime,
    ) -> tuple[object, ...]:
        resolved = []
        for binding in state.bindings:
            value = self.resolver.resolve(binding, values)
            resolved.append((binding, value.available, value.value, value.unit, value.label))
        time_key = wall_time.replace(microsecond=0) if state.has_time else None
        return (*resolved, time_key)

    def diagnostics(self) -> dict[str, dict[str, object]]:
        return {
            device_id: {
                "theme_id": state.theme.id,
                "output_mode": state.output_mode,
                "fps": state.fps,
                "render_count": state.render_count,
                "skipped_count": state.skipped_count,
                "error_count": state.error_count,
                "last_error": state.last_error,
                "history_samples": sum(len(samples) for samples in state.history.values()),
                "element_count": len(state.theme.doc["layers"]) if getattr(state.theme, "engine", "") == "studio2" else len(state.theme.elements),
                "animated_elements": (sum(item["animation"] != "none" for item in state.theme.doc["layers"]) if getattr(state.theme, "engine", "") == "studio2"
                                      else sum(item.animation != "none" for item in state.theme.elements)),
                "resolver_cache": {
                    "hits": self.resolver.cache_hits,
                    "misses": self.resolver.cache_misses,
                    "snapshots": len(self.resolver._snapshot_cache),
                    "limit": self.resolver.snapshot_cache_size,
                },
                "renderer": state.renderer.diagnostics(),
            }
            for device_id, state in self._states.items()
        }
