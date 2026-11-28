# Changelog

All notable changes to Oni Thermal LCD Control are documented here. This project follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and uses semantic versioning.

## [Unreleased]

### Added

- One-click media: choosing a photo, video or GIF (file dialog, drag and drop, Home "Recent Media", a click in the
  Media Library, "Add Media") shows it on the selected LCD at once; the output choice switches to Media and is saved.
- Free framing for every display: drag the preview to move the picture, scroll to zoom (10–800 %), arrow keys to
  nudge (Shift = 10 px), double-click to reset, right-click for fit and rotation; zoom slider, move, Center, Rotate and
  Reset buttons on Home and Display Controls. Panning works at any zoom; the picture can be smaller than the screen.
- Sensor Studio 2 is reachable from the classic themes (sidebar button). "Stretch" in fit chips and default-fit menus.
- ASUS ROG Ryuo IV is recognised (`0b05:1c76` / `1c75:1c76`) and listed as unsupported, with research notes in
  `docs/asus-ryuo-iv.md`.

### Changed

- Sync playback decodes once in an external FFmpeg helper instead of in-process PyAV (a 4K HEVC clip cost ~160 % CPU
  inside the GUI process; now ~50 %). PyAV remains the fallback.
- While the window is hidden ONI trims its working set and freezes the Python heap, so its RAM does not creep up.
- Duplicate buttons and links removed from Home, Hardware Monitor and Diagnostics.

### Fixed

- Sensor tiles never print a reading in another unit as a percentage (RAM showed values such as "11091%").
- Off-screen test runs and the packaging smoke test no longer edit the user's real "Start with Windows" entry.
- After Play the saved output mode stayed "stopped", so media was not restored at the next start.

### Added (earlier, unreleased)

- ONI Celestial application theme: navigation rail, Display Studio, Monitor, Themes and Settings pages, responsive
  from 1280×800 to 5120×1440, double-click title bar to maximise/restore.
- Celestial Supported Devices page (rail, below Display Controls): verified models from the existing catalog with live
  connection state, detected transport, VID:PID, verified frame rates, features, selection and a jump to Display
  Controls; unverified USB displays are shown with output disabled. Display Controls is now in the Celestial rail.
- Per-display FPS profiles built from physical measurements: the menu offers only targets each panel sustained at the
  selected quality, and shows requested target, measured rate and measured panel maximum separately.
- 1 FPS and 2 FPS low-rate video targets, physically verified on both supported panels.
- Windows CI workflow (UI lock + regression suite), `SECURITY.md`, release and hardware-support documentation.
- Release documentation and reproducible Windows installer pipeline; ONI-themed startup splash screen.

### Changed

- Removed FPS presets that the panels cannot complete (9.16″: 50/60; 6.86″: above the per-quality maximum). A saved
  target above the measured maximum stays selectable but is labelled “above measured max”.
- Faster Celestial page switching (Monitor ~300 → ~60 ms, Home ~120 → ~45 ms, Themes ~110 → ~25 ms at 2560×1440).
- Background display rescans are joined after the event loop ends, so closing the window no longer waits on them.

### Fixed

- Changing the FPS target or quality profile during playback froze both LCDs for ~2 s (the next frame waited for the
  2 s retention deadline). Measured physically on both panels and fixed in the display session scheduler.
- Turning on Sensor + Media while a video/GIF was already playing dropped the LCD to the sensor refresh rate (2 FPS);
  the media keeps its own output rate now.
- With Auto FPS, changing the quality profile during playback kept the old rate (6.86″ stayed at ~30 FPS after
  Balanced → Performance); the source is reopened at the new quality's target.

### Known issues

- Switching between ONI Blue and Celestial takes about 1.4–2.2 s (global Qt style repolish); LCD output keeps running.
- One transient 6.86″ frame-rate collapse (to 2–10 FPS) was seen once on 2026-11-06 and has not been reproduced; cause
  not identified.

## [0.1.1] - 2026-09-28

### Changed

- Made startup device discovery asynchronous so the application shell appears immediately.
- Replaced normal GUI PowerShell/CIM discovery with much faster native Windows metadata and SCSI enumeration.
- Improved discovery, rescan, physical-identity, and per-display session reliability.
- Corrected Side-by-Side sizing on smaller windows while preserving preview aspect ratios.
- Improved playback scheduling and bounded static-content caching stability.
- Completed extended native-discovery, lifecycle, dual-display output, responsive-layout, and regression validation.

### Notes

- Physical output remains verified on `0416:5302` and `0416:5408`; other community-device paths remain Experimental until validated on their hardware.

## [0.1.0] - 2026-09-19

### Added

- Dual Thermalright LCD workspace for USB IDs `0416:5408` and `0416:5302`.
- Photo, video, GIF, sensor-theme, profile, hardware-monitor, performance, settings, and diagnostics workflows.
- Fail-closed per-device authorization and captured-frame transport validation.
- ONI dark navy and electric-blue application theme.
- PyInstaller portable Windows build.
