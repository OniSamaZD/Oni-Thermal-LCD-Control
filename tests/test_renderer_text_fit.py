import unittest
from PIL import Image
from thermalright_lcd.sensor_theme import ThemeElement
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer


class RendererTextFitTests(unittest.TestCase):
    def _ink(self, text, width=70, height=18):
        element = ThemeElement("t", "T", "text", 0, 0, width, height, text=text, font_size=15, alignment="left")
        layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        SensorThemeRenderer()._draw_text(layer, element, text, None)
        return layer.getchannel("A").getbbox()

    def test_text_that_cannot_fit_at_minimum_size_is_ellipsized_not_clipped(self):
        box = self._ink("AMD Ryzen 9 9950X3D 16-Core Processor")
        self.assertIsNotNone(box)
        self.assertLess(box[2], 70)  # ink ends inside the element instead of being cut at its edge

    def test_text_that_fits_is_unchanged(self):
        short = self._ink("CPU")
        self.assertIsNotNone(short)
        self.assertLess(short[2], 40)


if __name__ == "__main__":
    unittest.main()
