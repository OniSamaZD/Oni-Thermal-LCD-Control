# Sensor Theme Engine 2.0 — Local Release-Readiness Report

This document describes the local v0.2.0 development checkpoint. It is not a
claim of physical-LCD validation and it does not change any published release.

## Feature inventory

- Shared provider health and stale-value policy; missing live readings render as `--`.
- Searchable gallery with categories, tags, favorites, recents, compatibility details and a bounded thumbnail cache.
- Sixteen original, editable ONI presets: eight families with independent 1920×462 and 1280×480 layouts.
- Exact-pixel Designer with multi-select, alignment/distribution, layers, groups, group transforms, reusable templates, gradients, undo/redo, animation controls, sample/live/missing previews and resource packaging.
- Media, Sensor Theme, and Sensor Theme + Media modes through the existing per-display `DisplaySession` and `OutputOwnership` path.
- Per-profile Sensor Theme identity/FPS/overlay opacity fields with backward-compatible defaults.
- Non-destructive legacy `MonitorLayout` conversion. Unsupported legacy widgets remain in the preserved original payload and produce explicit warnings; compatibility mode remains available.
- Bounded background/image/font caches, bounded graph history, render signatures, skip counters, complexity and timing diagnostics.

## Compatibility and migration

- Existing schema-v1 themes remain readable. New optional functionality is declared through `oni_engine` capabilities (`gradients` and `groups`).
- Existing settings without gallery/profile fields load with safe defaults.
- Legacy layouts are never deleted or overwritten by migration.
- Existing Hardware Monitor renderer/designer remains available where conversion parity is incomplete.

## Security findings

- Theme packages retain bounded member/count/size checks and path-traversal rejection.
- Resource paths remain package-relative and prevalidated.
- Malformed local themes are isolated and reported without crashing the gallery.
- External content is data only; theme loading does not execute scripts.

## Performance

Offline Pillow benchmark (20 renders, same local machine):

- 1920×462: median 3.345 ms, mean 4.123 ms.
- 1280×480: median 2.649 ms, mean 3.168 ms.
- Background cache: 19 hits after the first render in each run.

These are offline renderer measurements, not physical USB/LCD performance.
Caches and histories are bounded; animations use the existing central runtime
timer and do not create per-widget timers.

## Validation

- Isolated-process pytest: 672 tests plus 22 subtests passed across all 67 test files.
- Isolated-process unittest: all 428 discovered tests passed. Isolation avoids the known shared-`QApplication` historical-widget repolish pathology without changing assertions.
- UI-lock: 24/24 protected regions pass; baseline unchanged.
- Python compileall and `git diff --check`: pass.

## Known limitations and remaining gates

- Physical LCD output for this milestone was not exercised; physical appearance,
  transport completion and sustained device performance remain NOT VERIFIED.
- Legacy widget kinds without safe Sensor Theme equivalents stay in compatibility mode.
- Overlay position and z-order are represented by exact theme element coordinates;
  the current milestone exposes whole-overlay opacity but not a separate desktop
  control for translating an entire theme at runtime.
- Frozen-build resource inspection confirms source modules are discoverable by the
  existing package entry graph; a new executable was intentionally not built.
