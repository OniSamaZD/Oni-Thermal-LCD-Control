# Physical FPS profiles — 2026-11-06

Each panel tested alone (the other stopped), 1080p60 fixture video, 2.5 s settle + 10 s measurement per target, real USB transport. Sustained = completed ≥ 95 % of the requested rate with 0 USB errors. CPU = ONI process share of the whole machine (16 threads); a game was running on the other monitor during this run (system CPU 25–54 %).

## 9.16" Trofeo Vision (PID 0416:5408)

| Menu target | Quality | Requested FPS | Real FPS | Dropped/stale | USB errors | CPU (machine) | RAM | USB MB/s | USB time median / p95 | Sustained |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| Auto | Balanced | 45.0 | 42.4 | 1 | 0 | 2.49 % | 230.8 MB | 2.54 | 17.3 / 31.1 ms | no (panel limit) |
| 10 | Balanced | 10.0 | 10.0 | 100 | 0 | 1.18 % | 234.1 MB | 0.6 | 13.8 / 20.8 ms | yes |
| 15 | Balanced | 15.0 | 15.0 | 53 | 0 | 1.62 % | 234.2 MB | 0.9 | 13.4 / 20.2 ms | yes |
| 20 | Balanced | 20.0 | 20.0 | 6 | 0 | 1.96 % | 232.3 MB | 1.2 | 13.6 / 20.7 ms | yes |
| 24 | Balanced | 24.0 | 24.0 | 5 | 0 | 1.89 % | 232.6 MB | 1.44 | 14.4 / 21.2 ms | yes |
| 30 | Balanced | 30.0 | 29.9 | 5 | 0 | 2.02 % | 233.1 MB | 1.8 | 14.0 / 21.3 ms | yes |
| 40 | Balanced | 40.0 | 39.7 | 0 | 0 | 2.48 % | 233.6 MB | 2.38 | 13.7 / 20.6 ms | yes |
| 50 | Balanced | 50.0 | 42.4 | 3 | 0 | 2.31 % | 234.5 MB | 2.54 | 23.8 / 31.3 ms | no (panel limit) |

## 6.86" Trofeo Vision (PID 0416:5302)

| Menu target | Quality | Requested FPS | Real FPS | Dropped/stale | USB errors | CPU (machine) | RAM | USB MB/s | USB time median / p95 | Sustained |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| Auto | Balanced | 30.0 | 29.8 | 0 | 0 | 1.89 % | 220.4 MB | 1.65 | 27.8 / 33.8 ms | yes |
| 10 | Balanced | 10.0 | 10.0 | 100 | 0 | 1.41 % | 222.4 MB | 0.55 | 27.8 / 37.0 ms | yes |
| 15 | Balanced | 15.0 | 14.98 | 50 | 0 | 1.44 % | 221.7 MB | 0.83 | 28.1 / 38.5 ms | yes |
| 20 | Balanced | 20.0 | 20.0 | 0 | 0 | 1.73 % | 222.0 MB | 1.1 | 27.9 / 37.4 ms | yes |
| 24 | Balanced | 24.0 | 24.0 | 0 | 0 | 1.48 % | 223.4 MB | 1.33 | 28.0 / 40.0 ms | yes |
| 30 | Balanced | 30.0 | 29.8 | 3 | 0 | 2.23 % | 224.1 MB | 1.65 | 28.1 / 31.3 ms | yes |
| 40 | Balanced | 40.0 | 34.0 | 0 | 0 | 2.19 % | 224.9 MB | 1.87 | 28.0 / 37.3 ms | no (panel limit) |
| 50 | Balanced | 50.0 | 33.9 | 0 | 0 | 2.22 % | 224.6 MB | 1.87 | 27.7 / 44.5 ms | no (panel limit) |
| 40 | Performance | 40.0 | 39.1 | 0 | 0 | 2.19 % | 225.5 MB | 1.56 | 20.3 / 30.5 ms | yes |
| 50 | Performance | 50.0 | 46.6 | 0 | 0 | 2.34 % | 224.8 MB | 1.86 | 20.4 / 27.0 ms | no (panel limit) |
| Auto | Extreme FPS | 54.0 | 52.8 | 1 | 0 | 2.62 % | 224.2 MB | 1.5 | 14.4 / 22.9 ms | yes |
| 40 | Extreme FPS | 40.0 | 39.5 | 0 | 0 | 2.33 % | 223.8 MB | 1.13 | 14.5 / 20.3 ms | yes |
| 50 | Extreme FPS | 50.0 | 49.3 | 1 | 0 | 2.67 % | 225.0 MB | 1.4 | 14.7 / 24.0 ms | yes |
| 30 | Balanced | 30.0 | 29.6 | 2 | 0 | 1.99 % | 225.1 MB | 1.64 | 27.9 / 45.6 ms | yes |

## Notes

- An earlier run the same day (9.16" first, then 6.86") saw the 6.86" fall to 2–10 FPS from the requested-50 step onward. It did not reproduce in two later runs (fresh order, and the full sequence again); no USB errors were logged. It is recorded here as an unexplained one-off, not as panel behaviour.
- Dropped frames at 10/15 FPS are timeline frames skipped on purpose (the 60 FPS source is sampled at the requested rate), not transport losses.
- Theme switch ONI Blue ⇄ ONI Celestial: 1406.2, 1872.0, 1523.6, 2231.1, 1936.6 ms (Qt application-wide stylesheet re-apply dominates).

## Low-rate video targets — 1 FPS and 2 FPS (2026-11-07)

Tested independently on each panel (hw_lab, video source, 20 s per rate, panel alone, then live switches 2 → 30 → 2 → 1
while playing). Interval statistics come from completed transport frames.

| Panel | Target | Completed FPS | Interval mean / stdev / max (ms) | USB errors | ONI CPU (machine) |
| --- | --- | ---: | --- | ---: | ---: |
| 9.16″ 5408 | 1 FPS | 1.000 | 999.8 / 7.6 / 1011.6 | 0 | 0.71 % |
| 9.16″ 5408 | 2 FPS | 2.000 | 499.7 / 6.0 / 512.8 | 0 | 0.80 % |
| 9.16″ 5408 | static photo (retention refresh) | 0.467 | ~2.1 s cached refresh | 0 | 0.31 % |
| 6.86″ 5302 | 1 FPS | 1.000 | 1000.1 / 0.8 / 1001.9 | 0 | 0.74 % |
| 6.86″ 5302 | 2 FPS | 2.000 | 500.0 / 1.4 / 503.0 | 0 | 0.42 % |
| 6.86″ 5302 | static photo (retention refresh) | 0.467 | ~2.1 s cached refresh | 0 | 0.36 % |

Live switches on both panels: 2 FPS → 30 FPS (29.97 / 29.86) → 2 FPS → 1 FPS, each step at target, 0 USB errors.
Timing is deadline-based (no busy waiting); at 1–2 FPS the panel receives a fresh frame more often than the 2 s
retention refresh, so no extra keepalive frames are sent. While the ONI window is visible the GUI preview still decodes
at its own 20 FPS cap; minimised, the preview drops to 0.1 FPS. Result: **1 FPS and 2 FPS are verified on both panels.**
Not checked by instrument: on-panel visual flicker (no camera); the USB/transport side showed no gaps.
