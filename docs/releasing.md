# Releasing ONI Thermal LCD Control

Nothing is published automatically. A maintainer builds, verifies and uploads a release by hand.

## 1. Version

The version lives in four places and must match:

| File | Field |
| --- | --- |
| `src/thermalright_lcd/__init__.py` | `__version__` (e.g. `0.2.0-beta.1`) |
| `pyproject.toml` | `version` (PEP 440 form, e.g. `0.2.0b1`) |
| `packaging/version_info.txt` | file/product version |
| `packaging/*.iss` | `AppVersion` |

The in-app version badge must show the same version. Tag releases as `vX.Y.Z` (pre-releases `vX.Y.Z-beta.N`).

## 2. Clean, reproducible environment

```powershell
py -3.12 -m venv .venv-release
.\.venv-release\Scripts\Activate.ps1
python -m pip install -r requirements.txt pyinstaller==6.22.0
python -m pip freeze > build-environment.txt   # attach to the release
```

Build from a clean checkout of the tag (`git clean -xdf` on a throw-away clone), never from a working folder that
contains logs, captures, profiles or local configuration.

## 3. Gate

```powershell
$env:PYTHONPATH = "src"; $env:QT_QPA_PLATFORM = "offscreen"
python tools\ui_lock.py check
python -m unittest discover -s tests -q
python -m pytest -q
```

Then the **physical acceptance** on real panels (see `docs/hardware-support.md`): both verified LCDs alone and
together, every offered FPS preset, low-rate 1/2 FPS, static retention, quality changes, unplug/replug, close while
playing, 15-minute dual soak. Unit tests alone are not a release gate.

## 4. Build

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build-portable.ps1
powershell -ExecutionPolicy Bypass -File packaging\build-installer.ps1
python packaging\collect_licenses.py
```

## 5. Checksums

```powershell
Get-ChildItem release -File | Get-FileHash -Algorithm SHA256 |
  ForEach-Object { "{0}  {1}" -f $_.Hash.ToLower(), $_.Name } | Set-Content release\SHA256SUMS.txt
```

Publish `SHA256SUMS.txt` with the release and quote it in the release notes. Binaries are unsigned.

## 6. Release contents checklist

- [ ] Portable ZIP, installer, `SHA256SUMS.txt`, `build-environment.txt`, collected third-party licenses
- [ ] No logs, captures, profiles, `config/device-allowlist.json`, personal paths or serial numbers in any file
- [ ] Only assets with confirmed redistribution rights
- [ ] `CHANGELOG.md` section for the version, known issues copied into the release notes
