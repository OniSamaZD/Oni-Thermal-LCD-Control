"""ONI Celestial motion modes.

  Full Cinematic  parallax depth, drifting petals/light that follow scroll, card reveals, slide + crossfade page
                  transitions, smooth wheel scrolling, animated rail selection and sensor values.
  Balanced        the same with shorter / smaller motion and fewer particles (default when Windows animations are on).
  Reduced Motion  no parallax or particle motion, no reveals or smooth scrolling; a short crossfade between pages.
  Off             no animation at all.

The saved setting is AppSettings.celestial_motion; "" means automatic: Balanced, or Reduced Motion when Windows
"Animation effects" are turned off (SPI_GETCLIENTAREAANIMATION). Nothing here runs a timer: every animation is
started by a user action (scroll, navigation, hover, a new sensor value) and stops when it is done.
"""
from __future__ import annotations

import ctypes
import sys

FULL = "Full Cinematic"; BALANCED = "Balanced"; REDUCED = "Reduced Motion"; OFF = "Off"
MODES = (FULL, BALANCED, REDUCED, OFF)
AUTO = ""


def windows_animations_enabled() -> bool:
    if sys.platform != "win32": return True
    try:
        value = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(value), 0): return bool(value.value)   # SPI_GETCLIENTAREAANIMATION
    except Exception: pass
    return True


def resolve(saved: str) -> str:
    if saved in MODES: return saved
    return BALANCED if windows_animations_enabled() else REDUCED


class _Motion:
    mode = BALANCED

    # tuning per mode --------------------------------------------------------------------------------------------------
    @property
    def animated(self) -> bool: return self.mode != OFF
    @property
    def depth(self) -> bool: return self.mode in (FULL, BALANCED)          # parallax, particles, reveals, smooth scroll
    @property
    def parallax(self) -> float: return {FULL: .42, BALANCED: .6}.get(self.mode, 1.0)   # artwork speed relative to content
    @property
    def particles(self) -> int: return {FULL: 46, BALANCED: 22}.get(self.mode, 0)
    @property
    def transition_ms(self) -> int: return {FULL: 280, BALANCED: 200, REDUCED: 120}.get(self.mode, 0)
    @property
    def slide(self) -> float: return {FULL: 34.0, BALANCED: 18.0}.get(self.mode, 0.0)    # reference px
    @property
    def ui_ms(self) -> int: return {FULL: 320, BALANCED: 240, REDUCED: 0}.get(self.mode, 0)  # rail glow, value tweens


MOTION = _Motion()
