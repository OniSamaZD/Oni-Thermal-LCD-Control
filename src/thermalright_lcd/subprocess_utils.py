from __future__ import annotations

import os
import subprocess


def hidden_subprocess_kwargs(platform: str | None = None) -> dict:
    """Scoped flags for GUI-owned commands; never patches subprocess globally."""
    platform = os.name if platform is None else platform
    if platform != "nt": return {}
    startup = subprocess.STARTUPINFO();startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=subprocess.SW_HIDE
    return {"creationflags":subprocess.CREATE_NO_WINDOW,"startupinfo":startup}


def consoleless_subprocess_kwargs(platform: str | None = None) -> dict:
    """For console helpers whose stdin/stdout/stderr are ALL redirected (the FFmpeg decode pipe): DETACHED_PROCESS
    instead of CREATE_NO_WINDOW, so Windows does not create a hidden conhost.exe per helper (2026-11-10, measured:
    same frames, errors, EOF, stop, crash and parent-kill behaviour; one conhost.exe fewer per playing video)."""
    flags = hidden_subprocess_kwargs(platform)
    if flags: flags["creationflags"] = subprocess.DETACHED_PROCESS
    return flags
