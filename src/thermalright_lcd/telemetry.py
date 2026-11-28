"""Opt-in, read-only LCD telemetry for packaged builds (2026-11-10).

Nothing runs unless it is asked for: start ONI with the environment variable ONI_LCD_TELEMETRY=<file> (or the
command-line option --telemetry=<file>). Then one JSON line per display is appended to that file every few seconds.
It only READS counters the LCD workers already keep while they send frames (no new work on the transport or media
threads, no process polling, no extra USB traffic):

  delivered_fps      completed physical LCD commits per second (content + keep-alive)
  content_fps        completed content frames per second
  produced_fps       frames prepared (decode -> scale -> JPEG) per second
  dropped_frames     frames replaced or dropped before reaching the LCD during the interval
  queue_age_ms       p50 / p95 time a finished frame waited for the transport
  write_duration_ms  p50 / p95 time of one physical frame write (USB / HID, incl. acknowledgement)
  usb_errors         transport errors during the interval (+ the last error text)
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer

INTERVAL_S = 5.0


def requested_path(argv=None, environ=None) -> Path | None:
    argv = sys.argv if argv is None else argv; environ = os.environ if environ is None else environ
    for arg in argv[1:]:
        if arg.startswith("--telemetry="): return Path(arg.split("=", 1)[1]).expanduser()
    value = environ.get("ONI_LCD_TELEMETRY", "").strip()
    return Path(value).expanduser() if value else None


def _pct(values, q):
    values = sorted(values); return round(values[min(len(values) - 1, int(len(values) * q))], 1) if values else None


class LcdTelemetry(QObject):
    """Every INTERVAL_S: one JSON line per display card, computed from counters the workers already maintain."""
    def __init__(self, window, path: Path, interval_s: float = INTERVAL_S):
        super().__init__(window); self.window = window; self.path = Path(path); self.path.parent.mkdir(parents=True, exist_ok=True)
        self._last = {}; self._t = time.perf_counter(); self._snapshot()
        self.timer = QTimer(self); self.timer.setInterval(int(interval_s * 1000)); self.timer.timeout.connect(self.write); self.timer.start()

    def _counters(self, card):
        session = card.session; metrics = session.metrics
        return {"sent": metrics.sent, "content": metrics.content_sends, "prepares": getattr(card.pipeline, "total_prepares", 0),
                "drops": card.drop_count(), "errors": getattr(metrics, "errors", 0)}

    def _snapshot(self):
        self._last = {card.device_id: self._counters(card) for card in getattr(self.window, "cards", ())}; self._t = time.perf_counter()

    def rows(self):
        now = time.perf_counter(); dt = max(1e-6, now - self._t); since = self._t; out = []
        for card in getattr(self.window, "cards", ()):
            before = self._last.get(card.device_id); after = self._counters(card)
            if before is None: continue
            timings = [f for f in list(card.session.frame_timings) if f.get("physical_completion", 0) >= since]
            out.append({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "interval_s": round(dt, 2), "device": card.device_id,
                        "state": card.session.state.value, "delivered_fps": round((after["sent"] - before["sent"]) / dt, 2),
                        "content_fps": round((after["content"] - before["content"]) / dt, 2), "produced_fps": round((after["prepares"] - before["prepares"]) / dt, 2),
                        "dropped_frames": after["drops"] - before["drops"], "usb_errors": after["errors"] - before["errors"],
                        "last_error": card.session.metrics.last_error or "",
                        "queue_age_ms": {"p50": _pct([f["queue_age_ms"] for f in timings], .5), "p95": _pct([f["queue_age_ms"] for f in timings], .95)},
                        "write_duration_ms": {"p50": _pct([f["transport_ms"] for f in timings], .5), "p95": _pct([f["transport_ms"] for f in timings], .95)}})
        self._snapshot(); return out

    def write(self):
        try:
            rows = self.rows()
            with open(self.path, "a", encoding="utf-8") as handle:
                for row in rows: handle.write(json.dumps(row) + "\n")
        except (OSError, RuntimeError): pass   # telemetry must never disturb the application

    def stop(self):
        self.timer.stop()


def start_if_requested(window, argv=None, environ=None):
    path = requested_path(argv, environ)
    return LcdTelemetry(window, path) if path is not None else None
