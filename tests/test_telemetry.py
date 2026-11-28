"""Opt-in LCD telemetry: off by default, reads existing counters only, one JSON line per display per interval."""
import json
import os
import tempfile
import time
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QObject
    from PySide6.QtWidgets import QApplication
    HAS_QT = True
except ImportError:
    HAS_QT = False


def fake_card(device_id):
    metrics = SimpleNamespace(sent=0, content_sends=0, errors=0, last_error="")
    session = SimpleNamespace(metrics=metrics, frame_timings=deque(maxlen=240), state=SimpleNamespace(value="Displaying"))
    card = SimpleNamespace(device_id=device_id, session=session, pipeline=SimpleNamespace(total_prepares=0), drops=0)
    card.drop_count = lambda: card.drops
    return card


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class TelemetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def test_off_unless_requested(self):
        from thermalright_lcd.telemetry import requested_path, start_if_requested
        self.assertIsNone(requested_path(["oni.exe"], {}))
        self.assertIsNone(start_if_requested(QObject(), ["oni.exe"], {}))
        self.assertEqual(requested_path(["oni.exe"], {"ONI_LCD_TELEMETRY": "C:/t.jsonl"}), Path("C:/t.jsonl"))
        self.assertEqual(requested_path(["oni.exe", "--telemetry=x.jsonl"], {}), Path("x.jsonl"))

    def test_one_line_per_display_with_interval_deltas(self):
        from thermalright_lcd.telemetry import LcdTelemetry
        cards = [fake_card("0416:5408"), fake_card("0416:5302")]
        window = QObject(); window.cards = cards
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "t.jsonl"; telemetry = LcdTelemetry(window, path, interval_s=60)
            try:
                big = cards[0]; big.session.metrics.sent = 84; big.session.metrics.content_sends = 84; big.pipeline.total_prepares = 85; big.drops = 1
                big.session.metrics.errors = 1; big.session.metrics.last_error = "timeout"
                now = time.perf_counter()
                for i in range(10): big.session.frame_timings.append({"physical_completion": now + i * .001, "queue_age_ms": 5.0 + i, "transport_ms": 20.0 + i})
                time.sleep(.05); telemetry.write()
                rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            finally: telemetry.stop()
        self.assertEqual([row["device"] for row in rows], ["0416:5408", "0416:5302"])
        first = rows[0]
        for key in ("delivered_fps", "content_fps", "produced_fps", "dropped_frames", "usb_errors", "queue_age_ms", "write_duration_ms", "interval_s"): self.assertIn(key, first)
        self.assertEqual(first["dropped_frames"], 1); self.assertEqual(first["usb_errors"], 1); self.assertEqual(first["last_error"], "timeout")
        self.assertGreater(first["delivered_fps"], 0); self.assertEqual(first["write_duration_ms"]["p50"], 25.0)
        self.assertEqual(rows[1]["delivered_fps"], 0.0)

    def test_session_counts_transport_errors(self):
        from thermalright_lcd.runtime import SessionMetrics
        self.assertEqual(SessionMetrics().errors, 0)


if __name__ == "__main__":
    unittest.main()
