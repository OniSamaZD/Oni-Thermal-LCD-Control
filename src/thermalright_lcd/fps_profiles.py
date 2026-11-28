"""Per-LCD frame-rate profiles built from the physical measurements in docs/physical-fps-validation.md.

These numbers are MEASURED completed-transport rates on the two exact panels with the known safe protocol. They are
not hardware guarantees: the UI shows them as "measured", keeps the user's requested target, the live measured rate
and the panel's measured ceiling apart, and never offers a preset above the measured ceiling as if it were supported.

Nothing here changes the transport scheduler: requested targets still resolve through output_rate / persistence, and
static or sensor-theme content keeps its own cached-frame persistence cadence (keepalive) unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass

# Completed physical FPS (each panel tested ALONE, 1080p60 fixture, 10 s per target, 0 USB errors) on 2026-11-06 with the
# current transport code; Quality-profile value for PID 5302 from 2026-08-27. A menu target is offered as verified only
# when it is at or below the panel's measured ceiling for the selected encoder quality.
# PID 5408 is bound by its per-frame exact ACK (quality-independent); PID 5302 by HID report throughput (quality-bound).
MEASURED_CEILING = {
    "0416:5408": {"Quality": 42.4, "Balanced": 42.4, "Performance": 42.4, "Extreme FPS": 42.4},
    "0416:5302": {"Quality": 20.333, "Balanced": 34.0, "Performance": 46.6, "Extreme FPS": 52.8},
}
# Headline values the user validated on the real panels earlier (best profile).
HEADLINE_CEILING = {"0416:5408": 42.353, "0416:5302": 53.325}
EVIDENCE = {
    "0416:5408": "Physical test 2026-11-06: 10/15/20/24/30/40 FPS sustained exactly; 50 and Auto (45) complete ~42.4 FPS (exact ACK after each frame).",
    "0416:5302": "Physical test 2026-11-06: Balanced 10–30 sustained, ceiling ~34; Performance 40 sustained, ceiling ~46.6; Extreme FPS 40/50 sustained, ceiling ~52.8; Quality ~20.3 (2026-08-27).",
}
# Cached-frame refresh: 0.5 and 1 FPS were stable on both panels; 0.2 FPS and below flickered (persistence evidence).
STABLE_STATIC_FLOOR_FPS = 0.5
UNSTABLE_AT_OR_BELOW_FPS = 0.2

LOW_POWER_FPS = 10
# Low-rate video targets ("1 FPS"/"2 FPS" labels). Offered as verified only for panels where a physical test passed
# (cadence, jitter, USB stability, retention); otherwise shown as experimental.
# Physical test 2026-11-07 (hw_lab, each panel alone, 20 s per rate + 2>30>2>1 live switches): 1.00/2.00 FPS completed,
# interval stdev 0.8-8.5 ms, worst interval 1011.7 ms at 1 FPS / 514.9 ms at 2 FPS, 0 USB errors on both panels.
LOW_RATE_LABELS = ("1 FPS", "2 FPS")
VERIFIED_LOW_RATES: dict[str, set[str]] = {"0416:5408": {"1 FPS", "2 FPS"}, "0416:5302": {"1 FPS", "2 FPS"}}
PRESET_STEPS = (10, 15, 20, 24, 30, 40, 50)
AUTO_LABEL = "Auto (Recommended)"


@dataclass(frozen=True, slots=True)
class FpsChoice:
    text: str        # what the Celestial menu shows
    label: str       # the persisted output-rate label (resolve_output_rate understands it)
    verified: bool   # at or below the measured ceiling for this panel + quality
    tip: str


def measured_ceiling(device_id: str, quality: str = "Balanced") -> float | None:
    table = MEASURED_CEILING.get(device_id)
    if table is None: return None
    return table.get(quality, table.get("Balanced"))


def choices(device_id: str, quality: str = "Balanced", current_label: str | None = None) -> list[FpsChoice]:
    """Auto, a low-power preset and fixed targets that the panel has been measured to sustain at this quality.
    A saved target above the measured ceiling is kept selectable (so the profile is not silently changed) but is
    marked as not verified."""
    ceiling = measured_ceiling(device_id, quality)
    if ceiling is None:   # an unreviewed panel: offer Auto only plus whatever is saved
        result = [FpsChoice("Auto", AUTO_LABEL, True, "Automatic rate for this display")]
    else:
        result = [FpsChoice(f"Auto · up to ~{ceiling:.0f} FPS", AUTO_LABEL, True,
                            f"Plays at the media's own rate up to what this panel completes (~{ceiling:.1f} FPS measured at {quality}).\n{EVIDENCE[device_id]}")]
        for low in LOW_RATE_LABELS:
            ok = low in VERIFIED_LOW_RATES.get(device_id, set())
            text = f"{low} · lowest power" if low == "1 FPS" else low
            result.append(FpsChoice(text if ok else f"{low} · experimental", low, ok,
                                    f"Requested {low} for video/GIF (static and sensor content keep their own refresh)." + ("\nPhysically verified on this panel." if ok else "\nNot yet physically verified on this panel.")))
        for fps in PRESET_STEPS:
            if fps > ceiling + .05: continue
            text = f"Low power · {fps} FPS" if fps == LOW_POWER_FPS else f"{fps} FPS"
            result.append(FpsChoice(text, str(fps), True, f"Requested {fps} FPS · measured sustainable on this panel at {quality} (ceiling ~{ceiling:.1f} FPS)"))
    if current_label and all(c.label != current_label for c in result):
        try: value = float(current_label.replace("FPS", "").strip())
        except (TypeError, ValueError): value = None
        if value is not None:
            limit = f"~{ceiling:.0f}" if ceiling else "unmeasured"
            result.append(FpsChoice(f"{current_label} FPS · above measured max ({limit})", current_label, False,
                                    f"Saved target {current_label} FPS is above what this panel completed in physical tests ({limit} FPS at {quality}).\nThe LCD will run at its real transport limit; the measured rate is shown separately."))
    return result


def rate_summary(device_id: str, quality: str, target_label: str, measured_fps: float, playing: bool) -> str:
    """'Target · Measured · Panel max' line for the Celestial display panel."""
    ceiling = measured_ceiling(device_id, quality)
    target = "Auto" if target_label in (AUTO_LABEL, "Auto", "Automatic") else target_label if target_label.endswith("FPS") else f"{target_label} FPS"
    measured = f"{measured_fps:.1f} FPS" if playing else "—"
    limit = f"~{ceiling:.1f} FPS (measured, {quality})" if ceiling else "not measured"
    return f"Target {target} · Measured {measured} · Panel max {limit}"
