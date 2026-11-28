"""The startup splash opens on the screen the main window will open on (saved position), else on the primary screen."""
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from thermalright_lcd.splash import OniSplash

APP = QApplication.instance() or QApplication([])
ICON = Path(__file__).resolve().parents[1] / "assets" / "oni-thermal-lcd-icon.png"


def test_default_is_primary_screen_center():
    splash = OniSplash(ICON); assert splash.preferred_screen is None
    splash.center_on_screen(); area = QApplication.primaryScreen().availableGeometry()
    assert abs(splash.geometry().center().x() - area.center().x()) <= 1 and abs(splash.geometry().center().y() - area.center().y()) <= 1
    splash.close()


def test_preferred_screen_is_used():
    class FakeScreen:
        def availableGeometry(self):
            from PySide6.QtCore import QRect
            return QRect(1264, -1440, 2560, 1400)
    splash = OniSplash(ICON); splash.preferred_screen = FakeScreen(); splash.center_on_screen()
    assert abs(splash.geometry().center().x() - (1264 + 1280)) <= 1 and abs(splash.geometry().center().y() - (-1440 + 700)) <= 1
    splash.close()


def test_main_sets_preferred_screen_only_for_a_remembered_position():
    source = (Path(__file__).resolve().parents[1] / "src" / "thermalright_lcd" / "gui.py").read_text(encoding="utf-8")
    assert "initial.remember_window_position and len(initial.window_geometry)==4:splash.preferred_screen=app.screenAt(" in source
