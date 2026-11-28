"""HWiNFO integration helper: is HWiNFO installed / running, is its Shared Memory Support on, and turn it on.

ONI reads HWiNFO's sensors only through HWiNFO's own "Shared Memory Support" (read-only). This module never touches
other programs: it changes HWiNFO's own SensorsSM setting and starts or restarts HWiNFO, and only when the user
presses the button. Writing HWiNFO's settings file in Program Files needs administrator rights, so that one step
runs through a single Windows elevation prompt (UAC) that the user can decline.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import sys

DOWNLOAD_URL = "https://www.hwinfo.com/download/"
MAPPING = r"Global\HWiNFO_SENS_SM2"


@dataclass(frozen=True)
class HwinfoStatus:
    installed: bool
    exe: str
    running: bool
    shared_memory_setting: bool | None   # None: settings file not found
    shared_memory_live: bool

    @property
    def ready(self) -> bool:
        return self.running and self.shared_memory_live

    def summary(self) -> str:
        if self.ready:
            return "HWiNFO sensors active"
        if not self.installed:
            return "HWiNFO is not installed"
        if not self.shared_memory_setting:
            return "HWiNFO Shared Memory Support is off"
        if not self.running:
            return "HWiNFO is not running"
        return "HWiNFO is starting (shared memory not available yet)"


def _candidates() -> list[Path]:
    roots = [os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
             str(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs")]
    out = [Path(root) / folder / exe for root in roots for folder in ("HWiNFO64", "HWiNFO") for exe in ("HWiNFO64.EXE", "HWiNFO64.exe", "HWiNFO.EXE")]
    if sys.platform == "win32":
        try:
            import winreg
            for hive, path in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                               (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                               (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")):
                try:
                    key = winreg.OpenKey(hive, path)
                except OSError:
                    continue
                for i in range(4096):
                    try:
                        sub = winreg.EnumKey(key, i)
                    except OSError:
                        break
                    if "hwinfo" not in sub.lower():
                        continue
                    try:
                        entry = winreg.OpenKey(key, sub)
                        location = winreg.QueryValueEx(entry, "InstallLocation")[0]
                        out.insert(0, Path(location) / "HWiNFO64.EXE")
                    except OSError:
                        pass
        except ImportError:
            pass
    return out


def find_exe() -> Path | None:
    running = _running_exe()
    if running:
        return running
    return next((path for path in _candidates() if path.is_file()), None)


def _running_exe() -> Path | None:
    try:
        import psutil
    except ImportError:
        return None
    for proc in psutil.process_iter(["name", "exe"]):
        name = (proc.info.get("name") or "").lower()
        if name.startswith("hwinfo") and name.endswith(".exe"):
            return Path(proc.info["exe"]) if proc.info.get("exe") else Path("HWiNFO64.EXE")
    return None


def ini_path(exe: Path) -> Path:
    return exe.with_suffix(".INI")


def shared_memory_setting(exe: Path | None) -> bool | None:
    if exe is None:
        return None
    ini = ini_path(exe)
    try:
        text = ini.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"^\s*SensorsSM\s*=\s*(\d+)", text, re.MULTILINE | re.IGNORECASE)
    return bool(match and match.group(1) == "1")


def shared_memory_live() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenFileMappingW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR); k32.OpenFileMappingW.restype = wintypes.HANDLE
    handle = k32.OpenFileMappingW(0x0004, False, MAPPING)
    if handle:
        k32.CloseHandle(handle)
    return bool(handle)


def status() -> HwinfoStatus:
    exe = find_exe(); running = _running_exe() is not None
    return HwinfoStatus(installed=exe is not None, exe=str(exe or ""), running=running,
                        shared_memory_setting=shared_memory_setting(exe), shared_memory_live=shared_memory_live())


def updated_ini_text(text: str) -> str:
    """HWiNFO's INI with SensorsSM=1; every other HWiNFO setting is kept as it is."""
    lines = text.splitlines()
    if not any(line.strip().lower() == "[settings]" for line in lines):
        lines = ["[Settings]"] + lines
    for key in ("SensorsSM",):
        pattern = re.compile(rf"^\s*{key}\s*=", re.IGNORECASE)
        if any(pattern.match(line) for line in lines):
            lines = [f"{key}=1" if pattern.match(line) else line for line in lines]
        else:
            index = next(i for i, line in enumerate(lines) if line.strip().lower() == "[settings]")
            lines.insert(index + 1, f"{key}=1")
    return "\r\n".join(lines) + "\r\n"


def activate(*, runner=None) -> str:
    """Make HWiNFO's sensors available to ONI. Returns a short message. Starts a UAC prompt only when needed."""
    st = status()
    if not st.installed:
        return "not_installed"
    exe = Path(st.exe); ini = ini_path(exe)
    need_setting = not st.shared_memory_setting
    if not need_setting and st.ready:
        return "already_active"
    if not need_setting and not st.running:
        _start(exe); return "started"
    try:
        text = ini.read_text(encoding="utf-8", errors="replace") if ini.is_file() else ""
    except OSError:
        text = ""
    new_text = updated_ini_text(text)
    try:   # works when HWiNFO lives in a user-writable folder
        ini.write_text(new_text, encoding="utf-8"); wrote = True
    except OSError:
        wrote = False
    script = _elevated_script(exe, ini, new_text if not wrote else None, restart=st.running or wrote)
    if not wrote or st.running:
        (runner or _run_elevated)(script)
        return "enabled_restarted" if st.running else "enabled_started"
    _start(exe); return "enabled_started"


def _start(exe: Path) -> None:
    os.startfile(str(exe)) if hasattr(os, "startfile") else subprocess.Popen([str(exe)])


def _elevated_script(exe: Path, ini: Path, ini_text: str | None, restart: bool) -> str:
    def q(value: str) -> str:
        return "'" + value.replace("'", "''") + "'"
    parts = ["$ErrorActionPreference='Stop'"]
    if ini_text is not None:
        parts.append(f"[IO.File]::WriteAllText({q(str(ini))}, {q(ini_text)})")
    if restart:
        parts.append("Get-Process | Where-Object { $_.ProcessName -like 'HWiNFO*' } | Stop-Process -Force; Start-Sleep -Milliseconds 800")
    parts.append(f"Start-Process -FilePath {q(str(exe))}")
    return "; ".join(parts)


def _run_elevated(script: str) -> None:
    """One UAC prompt; raises PermissionError when the user declines."""
    import ctypes
    import base64
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    result = ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe", f"-NoProfile -WindowStyle Hidden -EncodedCommand {encoded}", None, 0)
    if result <= 32:
        raise PermissionError("Administrator permission was not granted")
