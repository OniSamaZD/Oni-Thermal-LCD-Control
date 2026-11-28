"""HWiNFO helper and window: INI edit keeps other settings, activation steps, sensor list and shared favourites."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from thermalright_lcd import hwinfo_setup
from thermalright_lcd.sensors.models import SensorDefinition, SensorValue
from thermalright_lcd.studio2 import model

APP = QApplication.instance() or QApplication([])


class IniTests(unittest.TestCase):
    def test_turns_on_shared_memory_and_keeps_everything_else(self):
        text = "[Settings]\r\nSensorsOnly=1\r\nSensorsSM=0\r\nTheme=2\r\n"
        out = hwinfo_setup.updated_ini_text(text)
        self.assertIn("SensorsSM=1", out); self.assertIn("SensorsOnly=1", out); self.assertIn("Theme=2", out); self.assertNotIn("SensorsSM=0", out)
        self.assertIn("SensorsSM=1", hwinfo_setup.updated_ini_text("[Settings]\r\nTheme=2\r\n"))
        self.assertTrue(hwinfo_setup.updated_ini_text("").startswith("[Settings]"))

    def test_setting_read_from_ini(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "HWiNFO64.EXE"; exe.write_bytes(b"")
            self.assertIsNone(hwinfo_setup.shared_memory_setting(exe))
            exe.with_suffix(".INI").write_text("[Settings]\nSensorsSM=1\n"); self.assertTrue(hwinfo_setup.shared_memory_setting(exe))
            exe.with_suffix(".INI").write_text("[Settings]\nSensorsSM=0\n"); self.assertFalse(hwinfo_setup.shared_memory_setting(exe))

    def test_activate_paths(self):
        def st(**kw):
            base = dict(installed=True, exe=str(Path(tempfile.gettempdir()) / "nope" / "HWiNFO64.EXE"), running=True, shared_memory_setting=True, shared_memory_live=True); base.update(kw)
            return hwinfo_setup.HwinfoStatus(**base)
        with mock.patch.object(hwinfo_setup, "status", return_value=st(installed=False, exe="")):
            self.assertEqual(hwinfo_setup.activate(), "not_installed")
        with mock.patch.object(hwinfo_setup, "status", return_value=st()):
            self.assertEqual(hwinfo_setup.activate(), "already_active")
        with mock.patch.object(hwinfo_setup, "status", return_value=st(running=False, shared_memory_live=False)), mock.patch.object(hwinfo_setup, "_start") as start:
            self.assertEqual(hwinfo_setup.activate(), "started"); start.assert_called_once()
        scripts = []
        with mock.patch.object(hwinfo_setup, "status", return_value=st(shared_memory_setting=False, shared_memory_live=False)):
            self.assertEqual(hwinfo_setup.activate(runner=scripts.append), "enabled_restarted")
        self.assertIn("SensorsSM=1", scripts[0]); self.assertIn("Stop-Process", scripts[0]); self.assertIn("Start-Process", scripts[0])
        self.assertNotIn("Stop-Process -Name", scripts[0])


class StatusTextTests(unittest.TestCase):
    def test_summary(self):
        S = hwinfo_setup.HwinfoStatus
        self.assertEqual(S(True, "x", True, True, True).summary(), "HWiNFO sensors active")
        self.assertIn("not installed", S(False, "", False, None, False).summary())
        self.assertIn("Shared Memory Support is off", S(True, "x", True, False, False).summary())
        self.assertIn("not running", S(True, "x", False, True, False).summary())


class DialogAndBindingTests(unittest.TestCase):
    def _owner(self):
        values = [SensorValue.now(SensorDefinition("t1", "HWiNFO", "CPU (Tctl/Tdie)", "CPU", "°C"), 51.5),
                  SensorValue.now(SensorDefinition("f1", "HWiNFO", "CPU Fan", "Fans", "RPM"), 900),
                  SensorValue.now(SensorDefinition("x", "Windows Basic", "CPU Utilization", "CPU", "%"), 12.0)]
        saved = []
        return SimpleNamespace(settings=SimpleNamespace(sensor_favorites=["Windows Basic:x"]), store=SimpleNamespace(save=saved.append),
                               monitor_service=SimpleNamespace(poll=lambda: SimpleNamespace(values=values))), saved

    def test_dialog_lists_hwinfo_sensors_and_shares_choices(self):
        from thermalright_lcd.hwinfo_dialog import HwinfoSensorsDialog
        owner, saved = self._owner()
        with mock.patch.object(hwinfo_setup, "status", return_value=hwinfo_setup.HwinfoStatus(True, "x", True, True, True)):
            dialog = HwinfoSensorsDialog(owner)
        self.assertEqual(dialog.table.rowCount(), 2)   # only HWiNFO sensors
        row = next(r for r in range(2) if dialog.table.item(r, 2).text() == "CPU (Tctl/Tdie)")
        self.assertEqual(dialog.table.item(row, 3).text(), "51.5")
        dialog.table.item(row, 0).setCheckState(Qt.Checked)
        self.assertEqual(owner.settings.sensor_favorites, ["Windows Basic:x", "HWiNFO:t1"]); self.assertTrue(saved)
        dialog.temps_only.setChecked(True); self.assertEqual(sum(not dialog.table.isRowHidden(r) for r in range(2)), 1)
        dialog.close()

    def test_studio2_accepts_provider_sensor_bindings(self):
        from datetime import datetime
        from thermalright_lcd.sensor_theme import SensorBindingResolver
        from thermalright_lcd.studio2.render import Studio2Renderer
        layer = model.new_layer("gauge", (1920, 462), binding="HWiNFO:t1")
        self.assertEqual(layer["binding"], "HWiNFO:t1"); self.assertEqual(model.new_layer("sensor", (1920, 462), binding="bad")["binding"], "cpu.temperature")
        doc = model.new_document(); doc["layers"] = [layer, model.new_layer("sensor", (1920, 462), binding="HWiNFO:t1")]
        owner, _ = self._owner(); values = owner.monitor_service.poll().values
        resolved = SensorBindingResolver().resolve_many(model.Studio2Theme(doc).bindings(), values)
        self.assertEqual(resolved["HWiNFO:t1"].value, 51.5)
        image = Studio2Renderer().render(model.Studio2Theme(doc), resolved, now=datetime(2026, 1, 1))
        self.assertEqual(image.size, (1920, 462))


if __name__ == "__main__":
    unittest.main()
