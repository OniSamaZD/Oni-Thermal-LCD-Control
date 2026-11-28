# Supported hardware

| Display | VID:PID | Render size | Transport | Status |
| --- | --- | ---: | --- | --- |
| Thermalright Trofeo Vision 9.16″ | `0416:5408` | 1920 × 462 | WinUSB, exact per-frame ACK | **Verified** |
| Thermalright Trofeo Vision 6.86″ | `0416:5302` | 1280 × 480 | HID reports | **Verified** |
| Other catalog entries | — | — | — | Experimental (protocol references only) |

Unknown or ambiguous devices stay fail-closed. See `docs/safety.md`.

## Measured frame rates

Measured on the development PC with the current transport (each panel alone, 1080p60 test video,
0 USB errors). These are measurements, not guarantees; the app shows the requested target, the live measured rate
and the panel's measured maximum separately. Full data: `docs/physical-fps-profiles-20261106.md`.

### 9.16″ `0416:5408`

| Target | Result |
| --- | --- |
| 1 FPS, 2 FPS | sustained (verified 2026-11-07) |
| 10 / 15 / 20 / 24 / 30 / 40 | sustained |
| 50, Auto | completes ~42.4 FPS (panel maximum, quality-independent) |

### 6.86″ `0416:5302`

| Quality profile | Sustained targets (plus 1 and 2 FPS) | Measured maximum |
| --- | --- | ---: |
| Quality | up to 20 | ~20.3 |
| Balanced | up to 30 | ~34.0 |
| Performance | up to 40 | ~46.6 |
| Extreme FPS | up to 50 | ~52.8 |

Static images and sensor themes are not re-sent every frame: a cached frame is refreshed about every 2 s so the panel
keeps the picture (0.5–1 FPS refresh was stable, 0.2 FPS and below flickered).
