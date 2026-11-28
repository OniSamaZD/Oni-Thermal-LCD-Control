from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from PIL import Image

from thermalright_lcd.sensor_theme import SensorTheme,ThemeCanvas,ThemeElement
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme_runtime import MAX_HISTORY_SAMPLES,SensorThemeOutputRuntime


class SensorThemePerformanceTests(unittest.TestCase):
    def test_background_font_and_image_caches_are_bounded_and_observable(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/"assets").mkdir();Image.new("RGBA",(32,32),"red").save(root/"assets"/"sample.png")
            theme=SensorTheme("cache","Cache",ThemeCanvas(320,120),[
                ThemeElement("label","Label","text",0,0,120,40,text="ONI"),
                ThemeElement("image","Image","image",130,0,80,80,asset="assets/sample.png"),
            ],background_gradient=["#001122","#224466"])
            renderer=SensorThemeRenderer()
            for _ in range(3):
                image=renderer.render(theme,{},asset_root=root);image.close()
            diagnostics=renderer.diagnostics()
            self.assertGreaterEqual(diagnostics["background_cache_hits"],2)
            self.assertGreaterEqual(diagnostics["image_cache_hits"],2)
            self.assertLessEqual(diagnostics["font_cache_entries"],64);self.assertLessEqual(diagnostics["image_cache_entries"],32)
            self.assertEqual(len(renderer.render_times_ms),3)

    def test_runtime_diagnostics_report_skips_complexity_and_bounded_history(self):
        theme=SensorTheme("graph","Graph",ThemeCanvas(320,120),[ThemeElement("graph","Graph","line_graph",0,0,300,100,sensor_binding="cpu.usage",history_duration=1)])
        runtime=SensorThemeOutputRuntime(clock=lambda:0);state=runtime.apply("0416:5302",theme,fps=30)
        for index in range(120):
            image=runtime.render_due("0416:5302",{"cpu.usage":index%100},monotonic_now=index/60)
            if image:image.close()
        details=runtime.diagnostics()["0416:5302"]
        self.assertEqual(details["element_count"],1);self.assertGreater(details["skipped_count"],0)
        self.assertLessEqual(details["history_samples"],MAX_HISTORY_SAMPLES)
        self.assertIn("mean_render_ms",details["renderer"])


if __name__=="__main__":unittest.main()
