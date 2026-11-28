"""Test and smoke runs never edit the user's real Windows startup entry."""
import os
import unittest
from unittest.mock import patch

from thermalright_lcd import startup


class SandboxTests(unittest.TestCase):
    def test_offscreen_runs_use_an_in_memory_registry(self):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            manager = startup.StartupManager(); self.assertIsInstance(manager.registry, startup._MemoryRegistry)
            manager.set_enabled(False, ""); manager.set_enabled(True, '"x.exe"'); self.assertEqual(manager.current_command(), '"x.exe"')

    def test_smoke_test_flag_is_sandboxed_too(self):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "windows", "ONI_LCD_GUI_SMOKE_TEST": "1"}):
            self.assertTrue(startup._sandboxed())


if __name__ == "__main__":
    unittest.main()
