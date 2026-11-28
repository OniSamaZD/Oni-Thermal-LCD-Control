import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QCheckBox
    from thermalright_lcd.device_connection import DisabledHardwareSender
    from thermalright_lcd.gui import MainWindow, application_stylesheet, product_photo
    from thermalright_lcd.interaction_effects import apply_interaction_effects
    from thermalright_lcd.themes import THEME_NAMES, theme_tokens
    HAS_QT = True
except ImportError:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class DisplayVisualTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([]);cls.old_style=cls.app.styleSheet();cls.old_theme=cls.app.property("oniThemeName");cls.old_effects=cls.app.property("oniEffectsEnabled")

    @classmethod
    def tearDownClass(cls):
        cls.app.setStyleSheet(cls.old_style);cls.app.setProperty("oniThemeName",cls.old_theme);cls.app.setProperty("oniEffectsEnabled",cls.old_effects)

    def window(self, folder):
        environment = patch.dict(os.environ, {"LOCALAPPDATA": folder})
        sender = patch("thermalright_lcd.gui.build_gui_sender", side_effect=lambda _: DisabledHardwareSender())
        environment.start(); sender.start(); self.addCleanup(environment.stop); self.addCleanup(sender.stop)
        window = MainWindow()
        def cleanup():window.shutdown();window.close();window.deleteLater();self.app.processEvents()
        self.addCleanup(cleanup);return window

    def test_repeated_layout_switch_preserves_loaded_preview_and_runtime_objects(self):
        with tempfile.TemporaryDirectory() as folder:
            media=[]
            for index,color in enumerate(("#5e36df", "#0b8fba")):
                path=Path(folder)/f"preview-{index}.png";Image.new("RGB",(640,240),color).save(path);media.append(path)
            window=self.window(folder);window.show();window.open_display_workspace()
            for card,path in zip(window.cards,media):self.assertTrue(card.load(path))
            QTest.qWait(80);sessions=tuple(card.session for card in window.cards);pipelines=tuple(card.pipeline for card in window.cards);parents=tuple(card.preview.parentWidget() for card in window.cards)
            for _ in range(5):
                for layout in ("side_by_side","stacked","side_by_side"):
                    window.set_display_layout(layout);window.resize(1280,800);QTest.qWait(90);self.app.processEvents()
                    for card in window.cards:
                        self.assertIs(card.preview_stack.currentWidget(),card.preview)
                        self.assertFalse(card.preview.pixmap().isNull())
                        self.assertGreater(card.preview.width(),80);self.assertGreater(card.preview.height(),20)
                        self.assertGreater(card.preview_frame.width(),card.preview.width());self.assertGreater(card.preview_frame.height(),card.preview.height())
            self.assertEqual(tuple(card.session for card in window.cards),sessions);self.assertEqual(tuple(card.pipeline for card in window.cards),pipelines);self.assertEqual(tuple(card.preview.parentWidget() for card in window.cards),parents)

    def test_verified_product_thumbnails_are_distinct_contained_resources_with_generic_fallback(self):
        wide=product_photo("0416:5408");compact=product_photo("0416:5302");generic=product_photo("community-ref:test")
        self.addCleanup(wide.deleteLater);self.addCleanup(compact.deleteLater);self.addCleanup(generic.deleteLater)
        self.assertNotEqual(wide.property("assetPath"),compact.property("assetPath"))
        for thumbnail in (wide,compact):
            path=Path(thumbnail.property("assetPath"));self.assertTrue(path.is_file());self.assertFalse(thumbnail.hasScaledContents());self.assertFalse(thumbnail.pixmap().isNull())
            with Image.open(path) as image:self.assertEqual(image.mode,"RGBA");self.assertLess(image.getextrema()[-1][0],image.getextrema()[-1][1])
        self.assertEqual(generic.property("assetPath"),"procedural:generic-device-thumbnail");self.assertFalse(generic.pixmap().isNull())
        wide.setFixedSize(44,24);wide._render_thumbnail();self.assertLessEqual(wide.pixmap().deviceIndependentSize().width(),wide.width());self.assertLessEqual(wide.pixmap().deviceIndependentSize().height(),wide.height())

    def test_checkbox_style_is_theme_adaptive_and_focus_is_indicator_local(self):
        base=application_stylesheet();self.assertNotIn("__ONI_CHECKMARK_ASSET__",base);self.assertIn("checkmark.svg",base)
        checkbox=QCheckBox("Include private raw identifiers");checkbox.show();self.addCleanup(checkbox.deleteLater)
        for name in THEME_NAMES:
            apply_interaction_effects(self.app,base,True,name);self.app.processEvents();style=self.app.styleSheet()
            self.assertIn("QCheckBox::indicator:focus",style);self.assertIn("QCheckBox:focus { border: none; }",style);self.assertNotIn("QDoubleSpinBox:focus, QCheckBox:focus",style)
            self.assertIn(theme_tokens(name).focus,style);self.assertGreaterEqual(checkbox.sizeHint().height(),19)
            checkbox.setChecked(True);checkbox.setEnabled(False);self.app.processEvents();checkbox.setEnabled(True)


if __name__ == "__main__":
    unittest.main()
