# Publishing checklist (maintainer)

This tree was exported from the development repository with private material removed. Before pushing:

1. `python tools/ui_lock.py check` and `python -m pytest -q` (Windows, `PYTHONPATH=src`, `QT_QPA_PLATFORM=offscreen`).
2. Never add: `config/device-allowlist.json`, `captures/`, `analysis/`, `claude_setup/`, `dist*/`, `build/`, logs,
   `settings.json` from `%LOCALAPPDATA%\OniThermalLcd`, or USB captures. They identify one physical device or PC.
3. Artwork redistribution: confirm rights for `assets/ui/celestial/*` (Celestial artwork), `assets/ui/*.jpg`,
   `assets/products/*` (vendor product photos) and the bundled sensor-theme backgrounds (see THIRD_PARTY_NOTICES.md).
4. Commit with your GitHub no-reply e-mail address, not a personal one.
