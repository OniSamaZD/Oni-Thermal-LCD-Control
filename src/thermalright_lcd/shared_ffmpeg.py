"""Shared FFmpeg video decoding for several LCDs (2026-11-10, opt-in: ONI_LCD_SHARED_FFMPEG=1, Windows only).

When the feature flag is on, every looped video that the LCD cards play is decoded by ONE ffmpeg process per video
file. Each LCD still gets its own output, scaled / letterboxed / cropped and frame-rate converted by ffmpeg exactly as
the per-LCD FfmpegScaledVideoSource does today, so quality, size and FPS per LCD are unchanged. The file is decoded
once instead of once per LCD (measured, two LCDs, same 1080p60 video: whole-tree CPU 108 -> 76 core-%, private memory
488 -> 347 MB, LCD FPS unchanged).

How it works:
  * ffmpeg reads the input at real time (-re) and writes each output into its own Windows named pipe; a reader
    thread per output drains its pipe continuously into a 2-frame "latest" slot, so a late LCD never stalls ffmpeg
    or the other LCD;
  * pipes have random names, FILE_FLAG_FIRST_PIPE_INSTANCE (no name squatting), reject remote clients, carry a DACL
    that only admits this Windows user (and SYSTEM), and only the ffmpeg process we started (checked by its PID) may
    write into them;
  * when an LCD joins or leaves, a new process with the new set of outputs is started from the current position
    (make-before-break): the running process keeps feeding every LCD until the new one has produced frames for all
    of its outputs, then the sources switch atomically and the old process is stopped. Two decoders run only during
    that hand-over;
  * if a new process cannot be started, nothing changes for the LCDs already running, and the joining LCD gets None
    (the caller then uses the existing per-LCD source).
Timing: every frame carries the monotonic presentation time (pts_seconds, never goes back across loops, as today);
the source also exposes source_pts (position inside the file) and loop_index.
"""
from __future__ import annotations

import collections
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

FLAG = "ONI_LCD_SHARED_FFMPEG"
PIPE_ACCESS_INBOUND = 0x1
FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
HANDOVER_LEAD_S = 0.25   # a new process starts this far ahead of the running position (its own start-up time)


def enabled() -> bool:
    return os.name == "nt" and os.environ.get(FLAG, "0") == "1"


def chain(fps: float, w: int, h: int, cover: bool) -> str:
    """The same filters FfmpegScaledVideoSource uses for one LCD."""
    select = f"fps={float(fps):.6f},"
    if cover: return select + f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=fast_bilinear,crop={w}:{h}"
    return select + f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=fast_bilinear,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black"


# ---- Windows named pipes with a current-user DACL ---------------------------------------------------------------------
_WIN = None


def _win():
    """kernel32 / advapi32 entry points and this user's SID string (resolved once)."""
    global _WIN
    if _WIN is not None: return _WIN
    import ctypes
    from ctypes import wintypes as w
    k32 = ctypes.WinDLL("kernel32", use_last_error=True); adv = ctypes.WinDLL("advapi32", use_last_error=True)

    class SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("nLength", w.DWORD), ("lpSecurityDescriptor", w.LPVOID), ("bInheritHandle", w.BOOL)]
    k32.CreateNamedPipeW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD, ctypes.POINTER(SECURITY_ATTRIBUTES)]; k32.CreateNamedPipeW.restype = w.HANDLE
    k32.GetNamedPipeClientProcessId.argtypes = [w.HANDLE, ctypes.POINTER(w.ULONG)]; k32.GetNamedPipeClientProcessId.restype = w.BOOL
    k32.GetCurrentProcess.restype = w.HANDLE; k32.LocalFree.argtypes = [w.HLOCAL]
    adv.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]; adv.OpenProcessToken.restype = w.BOOL
    adv.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD)]; adv.GetTokenInformation.restype = w.BOOL
    adv.ConvertSidToStringSidW.argtypes = [w.LPVOID, ctypes.POINTER(w.LPWSTR)]; adv.ConvertSidToStringSidW.restype = w.BOOL
    adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [w.LPCWSTR, w.DWORD, ctypes.POINTER(w.LPVOID), ctypes.POINTER(w.ULONG)]
    adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = w.BOOL
    token = w.HANDLE(); sid = None
    if adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):   # TOKEN_QUERY
        size = w.DWORD(0); adv.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))   # TokenUser
        buffer = ctypes.create_string_buffer(size.value)
        if adv.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            text = w.LPWSTR()
            if adv.ConvertSidToStringSidW(ctypes.cast(buffer, ctypes.POINTER(w.LPVOID))[0], ctypes.byref(text)): sid = text.value; k32.LocalFree(text)
        k32.CloseHandle(token)
    descriptor = w.LPVOID()
    sddl = f"D:P(A;;GA;;;SY)(A;;GA;;;{sid})" if sid else None   # protected DACL: SYSTEM + this user only
    if sddl and not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None): descriptor = w.LPVOID()
    attributes = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), descriptor, False) if descriptor.value else None
    _WIN = {"ctypes": ctypes, "w": w, "k32": k32, "attributes": attributes, "user_sid": sid}
    return _WIN


def create_pipe(name: str, in_buffer: int) -> int:
    win = _win(); ctypes = win["ctypes"]; attributes = win["attributes"]
    handle = win["k32"].CreateNamedPipeW(name, PIPE_ACCESS_INBOUND | FILE_FLAG_FIRST_PIPE_INSTANCE, PIPE_REJECT_REMOTE_CLIENTS, 1, 0, in_buffer, 0,
                                         ctypes.byref(attributes) if attributes is not None else None)
    if not handle or handle == ctypes.c_void_p(-1).value: raise OSError(ctypes.get_last_error(), f"CreateNamedPipe failed for {name}")
    return handle


def _client_pid(handle) -> int:
    win = _win(); pid = win["w"].ULONG(0)
    return pid.value if win["k32"].GetNamedPipeClientProcessId(handle, win["ctypes"].byref(pid)) else -1


# ---- one process ------------------------------------------------------------------------------------------------------
class _Output:
    """One LCD's stream inside one process: its pipe, reader thread and 2-frame slot."""
    def __init__(self, w: int, h: int, fps: float, cover: bool):
        self.w, self.h, self.fps, self.cover = int(w), int(h), float(fps), bool(cover); self.frame_bytes = self.w * self.h * 3
        self.slot = collections.deque(maxlen=2); self.cond = threading.Condition(); self.produced = 0; self.overwritten = 0
        self.eof = False; self.moved = False; self.handle = None; self.file = None; self.thread = None; self.rejected_client = None
        self.start_offset = 0.0   # file position (s) of this process' first frame

    def spec(self): return (self.w, self.h, self.fps, self.cover)


def probe_duration(path) -> float:
    try:
        import cv2
        capture = cv2.VideoCapture(str(path)); frames = capture.get(cv2.CAP_PROP_FRAME_COUNT); fps = capture.get(cv2.CAP_PROP_FPS); capture.release()
        return frames / fps if frames > 0 and fps > 0 else 0.0
    except Exception: return 0.0


class _Process:
    """One ffmpeg process decoding `path` once into len(specs) outputs."""
    def __init__(self, ffmpeg: str, path: Path, loop: bool, duration: float, specs):
        self.ffmpeg = ffmpeg; self.path = Path(path); self.loop = loop; self.duration = duration
        self.outputs = [_Output(*spec) for spec in specs]; self.process = None; self.stopping = False; self.stderr_tail = collections.deque(maxlen=20); self.start_s = 0.0

    def start(self, offset: float) -> bool:
        import _winapi
        started = time.perf_counter(); names = []
        try:
            for o in self.outputs:
                name = rf"\\.\pipe\oni-lcd-{uuid.uuid4().hex}"; names.append(name); o.handle = create_pipe(name, o.frame_bytes * 2); o.pipe_name = name
        except OSError:
            self._close_handles(); return False
        graph = f"[0:v]split={len(self.outputs)}" + "".join(f"[s{i}]" for i in range(len(self.outputs))) + ";" + ";".join(
            f"[s{i}]{chain(o.fps, o.w, o.h, o.cover)}[o{i}]" for i, o in enumerate(self.outputs))
        command = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1", "-re"]
        if self.loop: command += ["-stream_loop", "-1"]
        if self.loop and self.duration > 0:
            offset %= self.duration   # seek inside the file; later loops restart at 0
            # a seek into the last second is followed at once by ffmpeg's loop re-open (measured: 0.9-1.2 s without frames
            # on the 9.16" LCD); start at the beginning instead - the loop point comes up to a second early, no freeze
            if self.duration - offset < 1.0: offset = 0.0
        for o in self.outputs: o.start_offset = offset if offset > 0.05 else 0.0
        if offset > 0.05: command += ["-ss", f"{offset:.3f}"]
        command += ["-i", str(self.path), "-an", "-sn", "-filter_complex", graph]
        for i, name in enumerate(names): command += ["-map", f"[o{i}]", "-pix_fmt", "bgr24", "-f", "rawvideo", "-y", name]
        startup = subprocess.STARTUPINFO(); startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW; startup.wShowWindow = subprocess.SW_HIDE
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                            creationflags=subprocess.DETACHED_PROCESS, startupinfo=startup)
        except OSError:
            self._close_handles(); return False
        threading.Thread(target=self._drain_stderr, args=(self.process,), name="shared-ffmpeg-stderr", daemon=True).start()
        for o in self.outputs:
            o.thread = threading.Thread(target=self._read, args=(o, self.process.pid), name="shared-ffmpeg-reader", daemon=True); o.thread.start()
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            # flowing, not just a first frame: after a seek, -re also paces the discarded frames between the previous key
            # frame and the seek point, so ffmpeg can emit one frame and then stall for up to a GOP (measured once:
            # 461 ms on the 9.16" LCD). The running process keeps feeding the LCDs until frames really flow.
            if all(o.produced >= 3 for o in self.outputs): self.start_s = time.perf_counter() - started; return True
            if self.process.poll() is not None or any(o.rejected_client is not None for o in self.outputs): break
            time.sleep(.005)
        self.stop(); return False

    def _drain_stderr(self, process):
        for line in iter(process.stderr.readline, b""): self.stderr_tail.append(line.decode("utf-8", "replace").strip())

    def _read(self, o: _Output, ffmpeg_pid: int):
        import _winapi, msvcrt
        handle = o.handle
        try: _winapi.ConnectNamedPipe(handle, False)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 535:
                with o.cond: o.eof = True; o.cond.notify_all()
                return
        pid = _client_pid(handle)
        if pid != ffmpeg_pid:   # checked BEFORE any byte is read: only the ffmpeg we started may write frames
            o.rejected_client = pid; _winapi.CloseHandle(handle); o.handle = None
            with o.cond: o.eof = True; o.cond.notify_all()
            return
        stream = open(msvcrt.open_osfhandle(handle, os.O_RDONLY), "rb", buffering=0); o.file = stream; o.handle = None
        while not self.stopping:
            buf = bytearray(o.frame_bytes); view = memoryview(buf); got = 0
            while got < o.frame_bytes:
                try: n = stream.readinto(view[got:])
                except (OSError, ValueError): n = 0
                if not n: break
                got += n
            if got < o.frame_bytes: break
            with o.cond:
                if len(o.slot) == o.slot.maxlen: o.overwritten += 1
                o.slot.append((buf, o.produced)); o.produced += 1; o.cond.notify_all()
        if not self.stopping:   # the process ended on its own (crash, end of a non-looped file)
            with o.cond: o.eof = True; o.cond.notify_all()

    def _close_handles(self):
        import _winapi
        for o in self.outputs:
            try:
                if o.file is not None: o.file.close()
                elif o.handle is not None: _winapi.CloseHandle(o.handle)
            except (OSError, ValueError): pass
            o.file = None; o.handle = None

    def stop(self):
        """Process first (its exit breaks the pipes, readers return), then handles: closing a pipe while a reader is
        inside a synchronous ReadFile on it would block."""
        self.stopping = True; process = self.process
        if process is not None and process.poll() is None:
            process.terminate()
            try: process.wait(2)
            except subprocess.TimeoutExpired: process.kill(); process.wait(2)
        for o in self.outputs:   # a reader still waiting in ConnectNamedPipe (ffmpeg ended before opening this pipe)
            if o.thread is not None and o.thread.is_alive() and o.file is None and getattr(o, "pipe_name", None):
                try: open(o.pipe_name, "wb").close()   # connect once ourselves: the client PID check rejects it, the reader returns
                except OSError: pass
        for o in self.outputs:
            if o.thread is not None and o.thread is not threading.current_thread(): o.thread.join(2)
        self._close_handles()


# ---- what an LCD card sees --------------------------------------------------------------------------------------------
class SharedVideoSource:
    """A FrameSource (like FfmpegScaledVideoSource) backed by a shared ffmpeg process."""
    sequential_stream = True

    def __init__(self, registry, key, out: _Output, duration: float, loop: bool, path):
        self.registry = registry; self.key = key; self.out = out; self.closed = False; self.duration = duration
        self.width, self.height = out.w, out.h; self.frame_bytes = out.frame_bytes; self.fps = out.fps; self.source_fps = out.fps
        self.index = 0; self.loop = loop; self.path = Path(path); self.backend = "Shared FFmpeg (one decoder for all LCDs)"; self.repeated = 0; self._content_pts = 0.0

    def spec(self): return self.out.spec()

    @property
    def presentation_pts(self) -> float: return self.index / self.fps   # monotonic across loops (next frame's time)

    @property
    def source_pts(self) -> float: return self._content_pts   # position in the file of the last delivered frame

    @property
    def loop_index(self) -> int: return int(self.presentation_pts // self.duration) if self.duration > 0 else 0

    def _move_to(self, out: _Output):
        """Hand-over: called by the registry once the new process has frames for this LCD."""
        old = self.out; self.out = out
        with old.cond: old.moved = True; old.cond.notify_all()

    def next_frame(self):
        import numpy as np
        from .playback import MediaFrame
        deadline = time.monotonic() + 2.0
        while not self.closed:
            o = self.out
            with o.cond:
                if not o.slot and not o.eof and not o.moved: o.cond.wait(max(0.0, deadline - time.monotonic()))
                if o.slot:
                    buf, produced_index = o.slot.popleft()
                    # file position of THIS frame: counts frames ffmpeg produced (also those overwritten in the slot),
                    # so hand-overs seek to where the content really is, not to how many frames this LCD took
                    position = o.start_offset + produced_index / o.fps; self._content_pts = position % self.duration if self.duration > 0 else position
                elif o.moved and time.monotonic() < deadline: continue   # switched process: read the new output
                else: return None
            bgr = np.frombuffer(buf, dtype=np.uint8).reshape((o.h, o.w, 3))   # a fresh bytearray per frame: writable, no copy
            frame = MediaFrame(None, 1 / self.fps, self.index, self.index / self.fps, bgr); self.index += 1; return frame
        return None

    def skip(self, count):
        skipped = 0
        for _ in range(max(0, count)):
            if self.next_frame() is None: break
            skipped += 1
        return skipped

    def close(self):
        if self.closed: return
        self.closed = True; self.registry.release(self)


class SharedFfmpegRegistry:
    """One running _Process per video file; LCD sources join and leave with a make-before-break hand-over."""
    def __init__(self, ffmpeg: str | None = None):
        import shutil
        self.ffmpeg = ffmpeg or shutil.which("ffmpeg"); self.lock = threading.RLock()
        self.processes: dict[str, _Process] = {}; self.sources: dict[str, list] = {}; self.durations: dict[str, float] = {}; self.handovers = 0

    def _offset(self, sources, lead):
        return max((s.source_pts for s in sources), default=0.0) + (lead if sources else 0.0)

    def _replace(self, key, path, loop, sources, joining_spec=None):
        """Start a process for the sources (+ an optional joining one); on success switch every source to it and stop
        the previous process. Returns the new process or None (then nothing changed)."""
        old = self.processes.get(key)
        specs = [s.spec() for s in sources] + ([joining_spec] if joining_spec else [])
        if not specs: return None
        lead = (old.start_s if old is not None and old.start_s else HANDOVER_LEAD_S) if sources else 0.0
        new = _Process(self.ffmpeg, Path(path), loop, self.durations[key], specs)
        if not new.start(self._offset(sources, lead)): return None
        for source, out in zip(sources, new.outputs): source._move_to(out)
        self.processes[key] = new; self.handovers += 1
        if old is not None: old.stop()
        return new

    def open(self, path, decode_size, output_fps, cover: bool, loop: bool):
        if not self.ffmpeg or not decode_size or not output_fps or float(output_fps) < 5 or not loop: return None
        key = str(Path(path).resolve()).casefold()
        with self.lock:
            if key not in self.durations: self.durations[key] = probe_duration(path)
            sources = self.sources.setdefault(key, [])
            spec = (int(decode_size[0]), int(decode_size[1]), float(output_fps), bool(cover))
            new = self._replace(key, path, loop, list(sources), joining_spec=spec)
            if new is None:
                if not sources: self.sources.pop(key, None)
                return None
            source = SharedVideoSource(self, key, new.outputs[-1], self.durations[key], loop, path)
            if sources: source.index = int(round(max(s.presentation_pts for s in sources) * source.fps))   # joins at the shared position
            sources.append(source); return source

    def release(self, source: SharedVideoSource):
        with self.lock:
            sources = self.sources.get(source.key, [])
            if source in sources: sources.remove(source)
            if not sources:
                process = self.processes.pop(source.key, None); self.sources.pop(source.key, None)
                if process is not None: process.stop()
                return
            # the others keep their process until the smaller one is running; if it cannot start, they keep the old one
            # (it still feeds the departed LCD's output, which nobody reads: the reader drains it)
            self._replace(source.key, source.path, source.loop, list(sources))

    def shutdown(self):
        with self.lock:
            for process in self.processes.values(): process.stop()
            for sources in self.sources.values():
                for source in sources:
                    with source.out.cond: source.out.eof = True; source.out.cond.notify_all()
            self.processes.clear(); self.sources.clear()

    def stats(self) -> dict:
        with self.lock:
            return {"handovers": self.handovers, "processes": {key: {"pid": p.process.pid if p.process else None, "start_s": round(p.start_s, 3),
                    "outputs": [{"size": [o.w, o.h], "fps": o.fps, "produced": o.produced, "overwritten": o.overwritten} for o in p.outputs]} for key, p in self.processes.items()}}


_REGISTRY: SharedFfmpegRegistry | None = None


def open_shared_source(path, decode_size, output_fps, cover: bool, loop: bool):
    """The shared source for this LCD, or None (feature off, not applicable, or failed): the caller then uses the
    existing per-LCD FfmpegScaledVideoSource."""
    global _REGISTRY
    if not enabled(): return None
    from . import shared_loopsync
    if shared_loopsync.enabled():   # opt-in on top: hand-overs at the loop boundary (no -ss with -stream_loop)
        return shared_loopsync.open_source(path, decode_size, output_fps, cover, loop)
    if _REGISTRY is None: _REGISTRY = SharedFfmpegRegistry()
    try: return _REGISTRY.open(path, decode_size, output_fps, cover, loop)
    except Exception: return None


def shutdown():
    if _REGISTRY is not None: _REGISTRY.shutdown()
    from . import shared_loopsync
    shared_loopsync.shutdown()
