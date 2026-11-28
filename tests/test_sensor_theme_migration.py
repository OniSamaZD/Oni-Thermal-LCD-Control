from __future__ import annotations

import unittest

from thermalright_lcd.hardware_monitor import MonitorElement,MonitorLayout
from thermalright_lcd.sensor_theme import SensorTheme
from thermalright_lcd.sensor_theme_migration import migrate_monitor_layout
from thermalright_lcd.settings import DisplayProfile


class SensorThemeMigrationTests(unittest.TestCase):
    def test_supported_legacy_layout_migrates_without_mutating_original(self):
        layout=MonitorLayout("Legacy","0416:5408",1920,462,elements=[
            MonitorElement("label + value",20,30,text="CPU",sensor_id="cpu.usage",group_id="metrics"),
            MonitorElement("gauge",400,40,180,180,sensor_id="gpu.usage"),
        ])
        before=layout.to_dict();result=migrate_monitor_layout(layout,"legacy-copy")
        self.assertEqual(layout.to_dict(),before);self.assertEqual(result.original,before);self.assertEqual(result.warnings,())
        self.assertEqual([item.type for item in result.theme.elements],["sensor_label_value","ring_gauge"])
        self.assertEqual(result.theme.canvas.width,1920)
        self.assertEqual(SensorTheme.from_dict(result.theme.to_dict()).id,"legacy-copy")

    def test_incomplete_legacy_widgets_are_reported_and_original_preserved(self):
        layout=MonitorLayout("Partial","0416:5302",1280,480,elements=[MonitorElement("panel",0,0),MonitorElement("gauge",50,50)])
        result=migrate_monitor_layout(layout,"partial")
        self.assertEqual(result.theme.elements,[]);self.assertEqual(len(result.warnings),2)
        self.assertEqual(len(result.original["elements"]),2)

    def test_profile_theme_fields_are_backward_compatible(self):
        legacy=DisplayProfile()
        self.assertEqual((legacy.sensor_theme_id,legacy.sensor_theme_fps,legacy.theme_overlay_opacity),("",2,1.0))
        current=DisplayProfile(sensor_theme_id="oni-blue-signature-916",sensor_theme_fps=5,theme_overlay_opacity=.75)
        self.assertEqual(current.sensor_theme_fps,5)


if __name__=="__main__":unittest.main()
