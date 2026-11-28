# ONI Thermal LCD Control

> A lightweight Windows controller for Thermalright and compatible USB LCD displays.

[![Release](https://img.shields.io/github/v/release/OniSamaZD/Oni-Thermal-LCD-Control?display_name=tag)](https://github.com/OniSamaZD/Oni-Thermal-LCD-Control/releases/latest)
[![Windows](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4)](#installation)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-22C55E)](LICENSE)

ONI provides a responsive desktop workspace for controlling multiple USB LCDs, playing media, composing live sensor dashboards, and restoring per-display output after restart. ONI uses native Windows device and process discovery in normal GUI operation—no PowerShell, CIM, or WMI subprocess is required. Two application themes are included: **ONI Blue** and **ONI Celestial**.

ONI is an independent project and is not an official Thermalright application. Thermalright and other product names are trademarks of their respective owners.

## Screenshots

Rendered by ONI itself with two simulated displays and neutral demo media.

![ONI Celestial dashboard](docs/screenshots/celestial-home.png)

<details>
<summary>More screenshots</summary>

### Display Controls — media, output, fit, framing, frame rate and brightness per LCD

![Display Controls](docs/screenshots/celestial-displays.png)

### Media Library — one click shows a picture on the selected display

![Media Library](docs/screenshots/celestial-media.png)

### Sensor themes

![Sensor themes](docs/screenshots/celestial-themes.png)

### Display Studio and Sensor Studio 2

![Display Studio](docs/screenshots/celestial-studio.png)

![Sensor Studio 2](docs/screenshots/celestial-studio2.png)

### Hardware Monitor and Performance

![Hardware Monitor](docs/screenshots/celestial-monitor.png)

![Performance](docs/screenshots/celestial-performance.png)

### Supported devices

![Supported devices](docs/screenshots/celestial-devices.png)

### Classic theme (ONI Blue)

![ONI Blue](docs/screenshots/classic-home.png)

</details>

## Features

- 🖥 **Display Studio** — per-display management, multi-display output, Side-by-Side and Stacked workspaces, and responsive layouts.
- 🖼 **Media output** — images, video and animated GIFs. Pick a file and it is on the LCD immediately.
- 🎯 **Framing** — drag the preview to move the picture, scroll to zoom (10–800 %), arrow keys to nudge, double-click to reset; Fit, Fill, Stretch, Center and rotation.
- 📊 **Sensor themes** — visual hardware-monitor layouts and Sensor + Media composition where supported.
- ☀ **Display controls** — brightness and output settings are maintained independently per display.
- ⚡ **Native discovery** — native Windows metadata, HID, WinUSB and SCSI discovery with stable physical-device/session identity and fast rescans.
- 🔄 **Restore** — safe persisted output configurations can resume after application restart.
- 🛡 **Conflict detection** — detects known conflicting Thermalright utilities through native Windows process enumeration without launching PowerShell.
- 📦 **Distribution** — both an installer and a portable ZIP are available.

## Verified hardware

These paths have been tested against real development hardware:

| Display | VID:PID | Render geometry | Transport |
| --- | --- | ---: | --- |
| Thermalright Trofeo Vision 9.16 LCD | `0416:5408` | `1920 × 462` | WinUSB |
| Thermalright Trofeo Vision 6.86 LCD | `0416:5302` | `1280 × 480` | HID |

Frame-rate menus offer only targets each panel was measured to sustain (9.16″: 1–40 FPS, maximum ~42 FPS;
6.86″: up to 20/30/40/50 FPS depending on the encoder quality profile). See [Supported hardware](docs/hardware-support.md).

### Experimental/community hardware

Additional devices shown in the Supported Displays catalog are **Experimental** unless explicitly marked Verified. Their implementations are based on available protocol references and automated tests but may still require community hardware validation. Unknown or ambiguous devices remain fail-closed. ASUS ROG Ryuo IV is recognised but not supported; see [the research notes](docs/asus-ryuo-iv.md).

## Installation

### Installer

1. Open the [latest GitHub Release](https://github.com/OniSamaZD/Oni-Thermal-LCD-Control/releases/latest).
2. Download `Oni-Thermal-LCD-Control-Setup.exe`.
3. Run the installer and launch **Oni Thermal LCD Control**.

The current Windows binaries are unsigned, so Windows SmartScreen may display a warning. Verify SHA-256 values against the release's `SHA256SUMS.txt` before running a download.

### Portable

1. Download the `Oni-Thermal-LCD-Control-<version>-Windows-x64-portable.zip` file from the latest release.
2. Extract the **entire** archive to a writable folder.
3. Run `Oni Thermal LCD Control.exe` from the extracted folder.

Do not run the executable directly from inside the ZIP.

## Supported media

ONI accepts common image, video and animated GIF formats supported by the bundled Pillow/PyAV runtime. Each display has independent media selection, playback, transform and output-mode controls.

## Sensor themes and hardware monitoring

Sensor themes support positioned text, values, images, bars, gauges, graphs, clocks and other visual elements. Themes can use live sensor bindings, configurable styling and bounded graph history. See [Sensor Themes](docs/sensor-themes.md) and the [layout schema](docs/oni-sensor-layout-schema.md).

## Multi-display support

Connected hardware is discovered dynamically; the support catalog never creates fake Connected Displays. Each physical display receives its own session, output mode, media/theme state and render geometry.

## Performance and architecture

- Asynchronous startup keeps the shell responsive while devices are discovered.
- Native discovery measured around 100 ms during source validation on the development machine; results are hardware- and system-dependent.
- Latest-frame queues are bounded to avoid playback catch-up backlogs.
- Static-frame caching avoids unnecessary encode/send work.
- Normal production playback uses software PyAV decoding; experimental hardware decode is not enabled by default.

Architecture and performance notes are available under [`docs/`](docs/).

## Troubleshooting

- Extract portable builds completely before launch.
- Close Thermalright tools such as TRCC/USBLCD if ONI reports a conflict.
- Confirm that the display uses its expected Windows driver/transport.
- Use **Diagnostics** and include the display model, VID:PID, Windows version and reproduction steps in bug reports.
- Do not copy another machine's legacy `device-allowlist.json` or disable device-safety checks.

Reviewed `0416:5408` and `0416:5302` devices use the built-in public onboarding path; no private allowlist or manual JSON editing is required.

## Development status

Every release is gated on the UI-lock check, the full unittest/pytest regression suites, and a physical acceptance run
on both verified panels (FPS presets, low-rate output, simultaneous output, reconnect, shutdown and a 15-minute dual
soak). Results are development-system measurements and are not guarantees for every PC or experimental device.
Known issues are listed in [CHANGELOG.md](CHANGELOG.md).

## Development

Python 3.12 is the validated source environment.

```powershell
py -3.12 -m pip install -r requirements.txt
$env:PYTHONPATH = "src"
py -3.12 -m thermalright_lcd.gui
```

Run the regression suites:

```powershell
$env:PYTHONPATH = "src"
py -3.12 -m unittest discover -s tests -q
py -3.12 -m pytest -q
py -3.12 tools\ui_lock.py check
```

A few regression tests replay USB captures and a reviewed device allowlist from the maintainer's own panels. That
material identifies one physical device and is not published, so those tests are skipped automatically when it is
absent (`tests/conftest.py`).

See [CONTRIBUTING.md](CONTRIBUTING.md), [packaging notes](docs/packaging.md), [releasing](docs/releasing.md), [security](SECURITY.md) and [device safety](docs/safety.md) before changing device support.

## Roadmap

- Physical-size-aware LCD previews
- Connected-device status in the Supported Displays catalog
- Richer UI interactions and effects
- Broader community-display validation
- Further hardware-monitor and sensor-theme improvements

## Credits

ONI Thermal LCD Control is developed and tested as an independent project.

Built with **ChatGPT + Codex** and **Claude**.

Hardware protocol validation and testing are performed against real development hardware where explicitly marked as Verified. Open-source protocol references and third-party components retain their respective licenses and credits; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## License

Released under the [MIT License](LICENSE).
