import ast
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
GUI = ROOT / "src" / "thermalright_lcd" / "gui.py"


class GuiStartupModeTests(unittest.TestCase):
    def test_manual_launch_is_not_hidden_by_saved_startup_preference(self):
        source = GUI.read_text(encoding="utf-8")
        ast.parse(source)
        self.assertNotIn("if self.settings.start_minimized:QTimer.singleShot(0,self.hide)", source)
        self.assertIn('"--start-minimized" in sys.argv', source)
        self.assertIn('"--start-to-tray" in sys.argv', source)

    def test_smoke_hold_is_bounded_and_clean(self):
        source = GUI.read_text(encoding="utf-8")
        self.assertIn("ONI_LCD_GUI_SMOKE_HOLD_MS", source)
        self.assertIn("QTimer.singleShot(hold_ms,w.exit_application)", source)


class HiddenLaunchTests(unittest.TestCase):
    def test_windows_startup_launch_never_shows_a_window(self):
        """--start-minimized/--start-to-tray: no splash and no main window, not even for one frame."""
        import os, subprocess, sys, tempfile, textwrap
        script = textwrap.dedent('''
            import sys
            from unittest.mock import patch
            sys.argv = ["oni", "--start-minimized"]
            from thermalright_lcd import gui, splash
            shown = []
            real_main_show, real_splash_show = gui.MainWindow.show, splash.OniSplash.show
            def record(name, real):
                def show(self, *a, **k): shown.append(name); return real(self, *a, **k)
                return show
            with patch.object(gui.MainWindow, "show", record("window", real_main_show)), patch.object(splash.OniSplash, "show", record("splash", real_splash_show)), \\
                 patch.object(gui.MainWindow, "setVisible", lambda self, v: shown.append("window") if v else None):
                gui.main()
            print("SHOWN=" + ",".join(shown))
        ''')
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, LOCALAPPDATA=folder, QT_QPA_PLATFORM="offscreen", ONI_LCD_GUI_SMOKE_TEST="1", ONI_LCD_GUI_SMOKE_HOLD_MS="900",
                       ONI_LCD_INSTANCE_NAME="OniHiddenLaunchTest", PYTHONPATH=os.pathsep.join([str(ROOT / "src"), *filter(None, [os.environ.get("PYTHONPATH")])]))
            result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, timeout=120)
        lines = [line for line in result.stdout.splitlines() if line.startswith("SHOWN=")]
        self.assertEqual(lines, ["SHOWN="], result.stdout[-2000:] + result.stderr[-2000:])
        self.assertEqual(result.stdout.split("SHOWN=")[-1].strip(), "")
