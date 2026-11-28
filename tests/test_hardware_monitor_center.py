import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from thermalright_lcd.oni_pages import OniHardwareMonitorPage
from thermalright_lcd.hardware_monitor_center import SensorFilter, SensorTableModel
from thermalright_lcd.sensor_theme import ThemeElement
from thermalright_lcd.sensor_theme_store import SensorThemeStore
from thermalright_lcd.sensors.manager import SemanticResolverCache, SensorSnapshot
from thermalright_lcd.sensors.models import SensorDefinition, SensorValue
from thermalright_lcd.settings import AppSettings, SettingsStore

APP = QApplication.instance() or QApplication([])


class HardwareMonitorCenterTests(unittest.TestCase):
    def test_duplicate_source_is_hidden_by_default_but_provenance_remains_available(self):
        stamp = time.time()
        values = (
            SensorValue(SensorDefinition("cpu.a", "HWiNFO", "CPU Usage", "CPU", "%", "cpu.usage"), 22, stamp),
            SensorValue(SensorDefinition("cpu.b", "Windows PDH", "CPU Usage", "CPU", "%", "cpu.usage"), 23, stamp),
        )
        model = SensorTableModel(set())
        proxy = SensorFilter()
        proxy.setSourceModel(model)
        model.update_snapshot(values, set())
        self.assertEqual(proxy.rowCount(), 1)
        self.assertEqual(proxy.data(proxy.index(0, 8)), "HWiNFO")
        proxy.show_duplicates = True
        proxy.beginFilterChange()
        proxy.endFilterChange()
        self.assertEqual(proxy.rowCount(), 2)

    def test_display_switch_selects_compatible_active_theme_and_ten_ready_bindings(self):
        with tempfile.TemporaryDirectory() as directory:
            stamp = time.time()
            definition = SensorDefinition("cpu.temp", "HWiNFO", "CPU Temperature", "CPU", "°C", "cputemperature")
            snapshot = SensorSnapshot(stamp, (SensorValue(definition, 54.5, stamp),), ())
            themes = SensorThemeStore(user_directory=Path(directory) / "themes")
            by_target = {target: next(item.theme.id for item in themes.list_builtin() if item.theme.canvas.preset == target)
                         for target in ("0416:5408", "0416:5302")}
            by_target["0416:5408"] = [item.theme.id for item in themes.list_builtin()
                                        if item.theme.canvas.preset == "0416:5408"][-1]
            class Owner:
                def __init__(self):
                    self.settings = AppSettings(sensor_theme_ids=by_target)
                    self.store = SettingsStore(Path(directory) / "settings.json")
                    self.monitor_service = SimpleNamespace(snapshot=snapshot)
                    self.cards = [SimpleNamespace(device_id=target) for target in by_target]
                def open_monitor_designer(self): pass
                def _definition_for_card(self, card): return SimpleNamespace(model=card.device_id)
                def _monitor_layout_names(self, _device_id): return ()
                def _monitor_layout_by_name(self, *_args): return None
                def _sensor_theme_store(self): return themes
            owner = Owner()
            page = OniHardwareMonitorPage(owner)
            page.tabs.setCurrentIndex(3)
            page.refresh()
            self.assertEqual(page.current_theme().theme.id, by_target["0416:5408"])
            self.assertEqual(page.quick_sensor.count() - 1, 10)
            page.quick_sensor.setCurrentIndex(1)
            self.assertEqual(page.binding_sensor.currentData(), "HWiNFO:cpu.temp")
            page.select_target("0416:5302")
            self.assertEqual(page.current_theme().theme.id, by_target["0416:5302"])
            self.assertTrue(all(themes.get(page.layout.itemData(i)[1]).theme.canvas.preset == "0416:5302"
                                for i in range(page.layout.count()) if page.layout.itemData(i)[0] == "theme"))
            page.close()

    def test_existing_snapshot_views_and_profile_binding_without_hardware_output(self):
        with tempfile.TemporaryDirectory() as directory:
            stamp = time.time()
            definition = SensorDefinition("cpu.temp", "HWiNFO", "CPU Temperature", "CPU", "°C", "cpu.temperature")
            snapshot = SensorSnapshot(stamp, (SensorValue(definition, 54.5, stamp),), ())
            class Service:
                generation = 1
                def __init__(self): self.snapshot = snapshot
                def poll(self): return self.snapshot
                def diagnostics(self): return {"generation": self.generation, "last_success_timestamp": stamp}
            class Owner:
                def __init__(self):
                    self.settings = AppSettings()
                    self.store = SettingsStore(Path(directory) / "settings.json")
                    self.themes = SensorThemeStore(user_directory=Path(directory) / "themes")
                    self.monitor_service = Service()
                    self.semantic_resolver = SemanticResolverCache()
                    self.cards = [SimpleNamespace(device_id="0416:5408")]
                def open_monitor_designer(self): pass
                def _definition_for_card(self, _card): return SimpleNamespace(model="Trofeo Vision 9.16")
                def _monitor_layout_names(self, _device_id): return ()
                def _monitor_layout_by_name(self, *_args): return None
                def _sensor_theme_store(self): return self.themes
            owner = Owner()
            page = OniHardwareMonitorPage(owner)
            page.show()
            APP.processEvents()
            page.telemetry.refresh(force=True)
            self.assertEqual(page.telemetry.overview_values["cpu_temp"].text(), "54.5 °C")
            page.tabs.setCurrentIndex(1)
            page.telemetry.refresh(force=True)
            self.assertEqual(page.telemetry.model.rowCount(), 1)
            self.assertEqual(page.telemetry.model.data(page.telemetry.model.index(0, 3)), "54.5 °C")
            page.telemetry.search.setText("no matching sensor")
            self.assertEqual(page.telemetry.proxy.rowCount(), 0)
            page.telemetry.search.setText("cpu temperature")
            self.assertEqual(page.telemetry.proxy.rowCount(), 1)
            page.telemetry._toggle_favorite(page.telemetry.proxy.index(0, 0))
            self.assertIn("HWiNFO:cpu.temp", owner.settings.sensor_favorites)
            page.tabs.setCurrentIndex(2)
            page.telemetry.refresh(force=True)
            self.assertEqual(page.telemetry.primary.count(), 1)
            page.tabs.setCurrentIndex(3)
            page.refresh_binding_options()
            self.assertGreater(page.binding_sensor.count(), 0)
            store = owner.themes
            theme = store.create("Binding test", preset="0416:5408")
            theme.elements.append(ThemeElement("cpu-reading", "CPU reading", "sensor_value", 20, 20, 200, 55, sensor_binding="cpu.temperature"))
            store.save(theme)
            page.refresh_binding_options()
            page.binding_theme.setCurrentIndex(page.binding_theme.findData(theme.id))
            page.binding_widget.setCurrentIndex(page.binding_widget.findData("cpu-reading"))
            page.binding_sensor.setCurrentIndex(page.binding_sensor.findData("HWiNFO:cpu.temp"))
            self.assertTrue(page.preview_sensor_binding())
            self.assertFalse(page.binding_preview.pixmap().isNull())
            self.assertTrue(page.save_sensor_binding())
            copy_id = owner.settings.monitor_theme_bindings[owner.settings.active_profile]["0416:5408"]
            self.assertNotEqual(copy_id, theme.id)
            self.assertEqual(store.get(copy_id).theme.elements[0].sensor_binding, "HWiNFO:cpu.temp")
            self.assertEqual(store.get(theme.id).theme.elements[0].sensor_binding, "cpu.temperature")
            page.tabs.setCurrentIndex(0)
            owner.monitor_service.snapshot = SensorSnapshot(stamp + 1, (), ())
            owner.monitor_service.generation = 2
            page.telemetry.refresh(force=True)
            self.assertEqual(page.telemetry.overview_values["cpu_temp"].text(), "--")
            self.assertEqual(owner.store.load().monitor_theme_bindings["Default"]["0416:5408"], copy_id)
            page.close()


if __name__ == "__main__":
    unittest.main()
