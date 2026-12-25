"""Tests that replay private hardware material (USB captures, the reviewed local device allowlist and frames captured
from the developer's own panels) are skipped when that material is not present. It identifies one physical device
and is never published; on the development machine the tests run as before."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PRIVATE_FIXTURES = {
    "test_device_connection.py": ("config/device-allowlist.json", "captures/generated/test-media"),
    "test_dual_live.py": ("config/device-allowlist.json",),
    "test_encoder.py": ("captures/generated/test-media",),
    "test_hardware_monitor_center.py": ("config/device-allowlist.json",),
    "test_jpeg_compat.py": ("analysis", "captures/generated/test-media"),
    "test_live_state.py": ("config/device-allowlist.json", "analysis/session-report.json"),
    "test_real_transport.py": ("config/device-allowlist.json",),
    "test_sessions.py": ("captures/generated", "config/device-allowlist.json"),
    "test_transactions.py": ("captures/originals", "config/device-allowlist.json"),
}


def pytest_collection_modifyitems(config, items):
    for item in items:
        needed = PRIVATE_FIXTURES.get(Path(str(item.fspath)).name)
        missing = [path for path in needed or () if not (ROOT / path).exists()]
        if missing:
            item.add_marker(pytest.mark.skip(reason=f"private hardware fixture not included in the public repository: {', '.join(missing)}"))


# Since the modern shell became the layout for every colour theme, the older GUI tests (written when only
# "ONI Celestial" used it) run with the layout they were written for: the classic sidebar for every theme but
# ONI Celestial. Files listed here exercise the current default instead.
MODERN_LAYOUT_TESTS = {"test_modern_shell.py", "test_gui_startup_mode.py"}


@pytest.fixture(autouse=True)
def _layout_for_legacy_gui_tests(request):
    if Path(str(request.node.fspath)).name in MODERN_LAYOUT_TESTS:
        yield; return
    try:
        from thermalright_lcd import gui
        from thermalright_lcd.themes import CELESTIAL_THEME, normalize_theme_name
    except Exception:
        yield; return
    original = gui.MainWindow._sync_celestial_shell

    def legacy_sync(self):
        if hasattr(self, "settings"):
            self.settings.classic_layout = normalize_theme_name(self.settings.theme_name) != CELESTIAL_THEME
        return original(self)

    gui.MainWindow._sync_celestial_shell = legacy_sync
    try:
        yield
    finally:
        gui.MainWindow._sync_celestial_shell = original
