"""Shared FFmpeg with hand-overs at the LOOP BOUNDARY (2026-11-11, opt-in, Windows):
ONI_LCD_SHARED_FFMPEG=1 together with ONI_LCD_SHARED_LOOPSYNC=1. Both are off by default.

Why: the first Shared FFmpeg version started a new process at the current position when an LCD joined or left
(input -ss + -stream_loop -1 + -re). That combination stalls 1.0-1.75 s at EVERY loop wrap of the new process
(measured, exp_loopwrap). Here -ss is never combined with -stream_loop:
  * the shared process ("cur") always starts at the file start: -stream_loop -1, real time, one output per LCD,
    reader threads drain each output into a small slot (a late LCD never stalls ffmpeg or the other LCD);
  * when the set of LCDs changes, a successor process (again from the start) is pre-started just before the
    running one reaches the end of the file. Each running LCD switches when its own content reaches the loop point.
    The switch frame is found by CONTENT (the successor's first frames compared byte-for-byte, sparse signature,
    with the running process' frames) and CONFIRMED by the frame count; identical frames around the loop point
    (black or still intro/outro) are resolved by the frame count or the hand-over is not forced at all;
  * a joining LCD plays its own non-looped segment (-ss without -stream_loop is fine), paced by the LCD like the
    per-LCD decoder, aligned so that it reaches the end of the file just after the shared process; it then moves to
    its output in the successor at frame 0. If that is not ready, a pre-started next segment (file start) continues
    seamlessly and the merge happens one loop later. Until the merge the cost is today's per-LCD decoder, never more;
  * a leaving LCD: the others stay on the running process until the next loop point;
  * LCDs opened before the first frame is pulled start in ONE process (two LCDs starting together);
  * nothing is ever forced: no successor, no match, an ambiguous match -> the running process keeps looping.
Measured in isolation (Windows, 1080p60 test videos whose frames carry their own number): 5 s / 2 min / 20 min
videos, 34+34 join/leave cycles incl. 50 ms before the end, black intro/outro: the LCD that keeps playing showed 0
repeated, 0 skipped and 0 backward frames, and the same frame-interval distribution with and without hand-overs.
"""
from __future__ import annotations

import collections
import itertools
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

FLAG = "ONI_LCD_SHARED_LOOPSYNC"

WIN = os.name == "nt"
SIG_STRIDE = 1021            # sparse signature: ~1/1000 of the frame bytes, exact comparison
SUCC_CAP = 40                # frames a successor output may buffer before its LCD switches (then: backlog + 1)
TEMP_CAP = 3                 # temp segments: back-pressure, at most this many frames read ahead
GATHER_S = 0.25             # LCDs opened within this time of the first one start in the same process
LIVE_CAP = 2                 # running shared outputs: newest frames kept (as the first Shared FFmpeg version)
HANDOVER_CAP = 3             # ... while a successor starts: a one-frame burst after the short ffmpeg stall it causes
                             # is absorbed instead of dropping a frame (measured: 3 all the time = older frames, the
                             # 6.86" scheduler then dropped ~4 frames/min; 2 all the time = 2 single-frame skips / 69
                             # hand-overs)
SUCC_LEAD_S = 0.35           # initial: start the successor this long before the predicted wrap (learned per chain)
SEEK_LEAD_S = 0.30           # initial: start-up time of a seeking temp segment (learned per chain)


def vf_chain(fps, w, h, cover):
    """Identical to thermalright_lcd.shared_ffmpeg.chain / FfmpegScaledVideoSource."""
    select = f"fps={float(fps):.6f},"
    if cover: return select + f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=fast_bilinear,crop={w}:{h}"
    return select + f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=fast_bilinear,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black"


def sig(buf): return bytes(buf[::SIG_STRIDE])


_JANITOR = None
_JANITOR_LOCK = threading.Lock()


def _janitor(fn, *args):
    """Stopping segments and telling the registry happen off the caller's thread (never under a chain lock), on a
    small FIXED pool - no thread is created per stop."""
    global _JANITOR
    with _JANITOR_LOCK:
        if _JANITOR is None:
            from concurrent.futures import ThreadPoolExecutor
            _JANITOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="oni-loopsync-janitor")
    _JANITOR.submit(fn, *args)


STOP_DIAG = collections.deque(maxlen=50)   # readers that did not end when their segment stopped (diagnostics)


class Out:
    """One output stream of one segment."""
    def __init__(self, w, h, fps, cover, cap, backpressure):
        self.w, self.h, self.fps, self.cover = int(w), int(h), float(fps), bool(cover); self.frame_bytes = self.w * self.h * 3
        self.cap = cap; self.backpressure = backpressure; self.q = collections.deque(); self.cond = threading.Condition()
        self.produced = 0; self.dropped = 0; self.eof = False; self.sigs = collections.deque(maxlen=128); self.first_sigs = []
        self.t_first = None; self.last = (None, None); self.corr = None; self.ambiguous = False; self.on_frame = None; self.dead = False
        self.handle = None; self.fifo = None; self.file = None; self.thread = None; self.rejected = None; self.seg = None

    def spec(self): return (self.w, self.h, self.fps, self.cover)


class Segment:
    ids = itertools.count(1)

    def __init__(self, ffmpeg, path, specs, start=0.0, loop=False, realtime=True, cap=SUCC_CAP, backpressure=False):
        assert not (loop and start > 0), "never -ss together with -stream_loop"
        self.id = next(Segment.ids); self.ffmpeg = ffmpeg; self.path = str(path); self.start = float(start); self.loop = loop; self.realtime = realtime
        self.outs = [Out(*s, cap=cap, backpressure=backpressure) for s in specs]
        for o in self.outs: o.seg = self
        self.proc = None; self.stopping = False; self.stopped = False; self.stop_lock = threading.Lock(); self.t_spawn = None; self.tmp = None; self.err = collections.deque(maxlen=20); self.on_first = None

    def __repr__(self): return f"Seg#{self.id}({'loop' if self.loop else f'ss={self.start:.2f}'},{len(self.outs)}out)"

    # ---- pipes ----
    def _make_pipe(self, o):
        if WIN:
            from .shared_ffmpeg import create_pipe
            name = rf"\\.\pipe\oni-chain-{uuid.uuid4().hex}"; o.handle = create_pipe(name, o.frame_bytes * 2); o.pipe_name = name; return name
        if self.tmp is None: self.tmp = tempfile.mkdtemp(prefix="oni-chain-")
        o.fifo = os.path.join(self.tmp, f"o{len(os.listdir(self.tmp))}"); os.mkfifo(o.fifo, 0o600); return o.fifo

    def _open_reader(self, o, pid):
        if WIN:
            import _winapi, msvcrt
            from .shared_ffmpeg import _client_pid
            try: _winapi.ConnectNamedPipe(o.handle, False)
            except OSError as exc:
                if getattr(exc, "winerror", None) != 535: return None
            client = _client_pid(o.handle)
            if client != pid: o.rejected = client; _winapi.CloseHandle(o.handle); o.handle = None; return None
            stream = open(msvcrt.open_osfhandle(o.handle, os.O_RDONLY), "rb", buffering=0); o.handle = None; return stream
        try: return open(o.fifo, "rb", buffering=0)
        except OSError: return None

    def spawn(self) -> bool:
        names = []
        try:
            for o in self.outs: names.append(self._make_pipe(o))
        except OSError:
            self._close(); return False
        n = len(self.outs)
        graph = f"[0:v]split={n}" + "".join(f"[s{i}]" for i in range(n)) + ";" + ";".join(f"[s{i}]{vf_chain(o.fps, o.w, o.h, o.cover)}[o{i}]" for i, o in enumerate(self.outs))
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1"]
        # real time WITHOUT the default 0.5 s initial burst (0 means "default" in ffmpeg 6.1, so 0.01; -re alone bursts the first 0.5 s at full speed: a
        # successor would be 0.5 s ahead of the running process and a fresh LCD would skip its first frames)
        if self.realtime: cmd += ["-readrate", "1", "-readrate_initial_burst", "0.01"]
        if self.loop: cmd += ["-stream_loop", "-1"]
        if self.start > 0.0005: cmd += ["-ss", f"{self.start:.3f}"]
        cmd += ["-i", self.path, "-an", "-sn", "-filter_complex", graph]
        for i, name in enumerate(names): cmd += ["-map", f"[o{i}]", "-pix_fmt", "bgr24", "-f", "rawvideo", "-y", name]
        kwargs = {}
        if WIN:
            si = subprocess.STARTUPINFO(); si.dwFlags |= subprocess.STARTF_USESHOWWINDOW; si.wShowWindow = subprocess.SW_HIDE
            kwargs = {"creationflags": subprocess.DETACHED_PROCESS, "startupinfo": si}
        self.t_spawn = time.perf_counter()
        try: self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **kwargs)
        except OSError:
            self._close(); return False
        self.err_thread = threading.Thread(target=self._drain_err, daemon=True); self.err_thread.start()
        for o in self.outs:
            o.thread = threading.Thread(target=self._read, args=(o, self.proc.pid), daemon=True, name=f"chain-reader-{self.id}"); o.thread.start()
        return True

    def _drain_err(self):
        for line in iter(self.proc.stderr.readline, b""): self.err.append(line.decode("utf-8", "replace").strip())

    def _read(self, o, pid):
        stream = self._open_reader(o, pid); o.file = stream
        if stream is not None:
            while not self.stopping:
                if o.backpressure:
                    with o.cond:
                        while len(o.q) >= o.cap and not self.stopping: o.cond.wait(0.1)
                    if self.stopping: break
                buf = bytearray(o.frame_bytes); view = memoryview(buf); got = 0
                while got < o.frame_bytes:
                    try: n = stream.readinto(view[got:])
                    except (OSError, ValueError): n = 0
                    if not n: break
                    got += n
                if got < o.frame_bytes: break
                s = sig(buf); t = time.perf_counter()
                with o.cond:
                    idx = o.produced
                    if idx < 3: o.first_sigs.append(s)
                    if o.t_first is None:
                        o.t_first = t; first = self.on_first
                        if first is not None: first(self, t - self.t_spawn)
                    o.sigs.append((idx, s, t)); o.last = (idx, t); o.q.append((buf, idx, t))
                    if len(o.q) > o.cap: o.q.popleft(); o.dropped += 1
                    o.produced += 1; o.cond.notify_all()
                cb = o.on_frame
                if cb is not None: cb(o)
        with o.cond: o.eof = True; o.cond.notify_all()
        cb = o.on_frame
        if cb is not None: cb(o)

    def _close(self):
        for o in self.outs:
            try:
                if o.file is not None: o.file.close()
                elif o.handle is not None:
                    import _winapi; _winapi.CloseHandle(o.handle)
            except (OSError, ValueError): pass
            o.file = None; o.handle = None
        if self.tmp: shutil.rmtree(self.tmp, ignore_errors=True); self.tmp = None

    def stop(self):
        # exclusive and idempotent: several threads may ask (promotion, release, end of file); the first one does it
        # all - a second caller must never wait on a process handle the first one has already closed
        with self.stop_lock:
            if self.stopped: return
            self._stop()
            self.stopped = True

    def _stop(self):
        self.stopping = True
        for o in self.outs:
            with o.cond: o.cond.notify_all()
        p = self.proc
        if p is not None and p.poll() is None:
            p.kill()   # hard stop (Windows: TerminateProcess, as terminate(); POSIX: SIGKILL - ffmpeg may sit on SIGTERM)
            try: p.wait(2)
            except subprocess.TimeoutExpired: pass
        for o in self.outs:   # a reader still waiting for ffmpeg to open its pipe: connect once ourselves so it returns
            if o.thread is None or not o.thread.is_alive() or o.file is not None: continue
            try:
                if o.fifo: os.close(os.open(o.fifo, os.O_WRONLY | os.O_NONBLOCK))
                elif getattr(o, "pipe_name", None): open(o.pipe_name, "wb").close()   # PID check then rejects this client
            except OSError: pass
        for o in self.outs:
            if o.thread is not None and o.thread is not threading.current_thread(): o.thread.join(2)
        stuck = [f"out{i}:{'connected' if o.file is not None else 'waiting'}" for i, o in enumerate(self.outs) if o.thread is not None and o.thread.is_alive()]
        if stuck: STOP_DIAG.append({"seg": repr(self), "stuck_readers": stuck})
        self._close()
        for o in self.outs:   # frames still queued in a stopped segment are never read: free them
            with o.cond: o.q.clear()
        if p is not None and os.name == "nt":   # the process handle is released at once, not at garbage collection
            try: p._handle.Close()
            except Exception: pass
        if p is not None and p.stderr is not None:   # the stderr pipe handle is released at once, not at garbage collection
            t = getattr(self, "err_thread", None)
            if t is not None and t is not threading.current_thread():
                t.join(1)
                if t.is_alive(): STOP_DIAG.append({"seg": repr(self), "stuck": "stderr reader"})
            try: p.stderr.close()
            except OSError: pass
        # break the reference cycles (segment <-> outputs, callbacks -> chain) so everything of this segment is freed
        # at once by reference counting, not only when the cyclic garbage collector happens to run (measured in the
        # app: ~100 handles per 16 stop/play cycles waited for gc.collect())
        for o in self.outs:
            o.on_frame = None; o.sigs.clear(); o.first_sigs = []
        self.on_first = None; self.outs = []; self.err_thread = None

    def alive(self): return self.proc is not None and not self.stopping and not self.stopped and self.proc.poll() is None


class Src:
    """What one LCD reads. role: 'member' (reads the shared segment) or 'joiner' (reads its temp chain)."""
    def __init__(self, chain, spec):
        self.chain = chain; self.spec = tuple(spec); self.w, self.h, self.fps = int(spec[0]), int(spec[1]), float(spec[2])
        self.out = None; self.pending = None; self.min_idx = 0; self.last_idx = None; self.closed = False; self.role = "member"
        self.index = 0; self.last_t = None; self.merge_ok = True; self.temp = None; self.temp_next = None; self.temp_loop = None; self.switches = []; self.waits = 0

    def _take(self, item):
        buf, idx, t = item; self.last_idx = idx; self.last_t = t; self.index += 1; o = self.out
        # after a hand-over the slot may have been widened (hand-over burst, successor backlog): back to the normal
        # size as soon as the LCD has caught up, never by dropping a frame (caller holds o.cond)
        if not o.backpressure and self.pending is None and o.cap > LIVE_CAP and len(o.q) < LIVE_CAP: o.cap = LIVE_CAP
        return buf, o.seg.id, idx

    def _switch(self, target, kind):
        old = self.out; new = self.pending
        with new.cond:
            while new.q and new.q[0][1] < target: new.q.popleft()
            missing = (new.q[0][1] - target) if new.q else 0
            backlog = len(new.q)
            if not new.backpressure: new.cap = max(LIVE_CAP, backlog + 1)
        self.out = new; self.pending = None; self.min_idx = target; self.last_idx = None
        self.switches.append({"t": time.perf_counter(), "kind": kind, "from": old.seg.id, "to": new.seg.id, "target": target, "backlog": backlog, "missing": missing,
                              "since_spawn_s": round(time.perf_counter() - new.seg.t_spawn, 3), "succ_first_frame_s": round(new.t_first - new.seg.t_spawn, 3) if new.t_first else None})
        self.chain._switched(self, old, new, kind)

    def next_frame(self, timeout=2.0):
        """(bgr bytearray, segment id, produced index) or None."""
        self.chain._ensure_started()
        deadline = time.monotonic() + timeout
        while not self.closed:
            o = self.out; p = self.pending
            if o is None: return None
            with o.cond:
                while o.q and o.q[0][1] < self.min_idx: o.q.popleft()
                corr = o.corr if p is not None and o.corr is not None and o.corr[2] is p else None
                if corr is not None:
                    c, j = corr[0], corr[1]
                    if o.q and o.q[0][1] < c: return self._take(o.q.popleft())
                    target = j + (self.last_idx - c + 1 if self.last_idx is not None and self.last_idx >= c else 0)
                    action = ("switch", target, "wrap")
                elif o.q: return self._take(o.q.popleft())
                elif o.eof and p is not None: action = ("eof", 0, "eof")
                elif o.eof and self.temp_next is not None: action = ("temp", 0, "temp")
                else:
                    if time.monotonic() >= deadline: return None
                    # waiting on a running shared output while a successor is pending: re-check often for the match
                    o.cond.wait(0.004 if p is not None else min(0.05, max(0.0, deadline - time.monotonic())))
                    self.waits += 1; continue
            if action[0] == "switch": self._switch(action[1], action[2]); continue
            if action[0] == "eof":
                ok = self.chain._joiner_may_merge(self, p)
                if ok: self._switch(0, "merge"); continue
                self.pending = None
                if self.temp_next is None: self.chain._prefetch(self, "merge_failed")
                if self.temp_next is not None: action = ("temp", 0, "temp")
                else: continue
            if action[0] == "temp": self.chain._advance_temp(self); continue
        return None

    def close(self):
        if not self.closed: self.closed = True; self.chain._release(self)


class Chain:
    """All LCDs playing one file."""
    def __init__(self, ffmpeg, path, duration, merge_max_wait_s=None, log=None):
        self.ffmpeg = ffmpeg; self.path = str(path); self.D = float(duration); self.lock = threading.RLock()
        self.cur = None; self.members = {}; self.joiners = []; self.gather = []; self.succ = None; self.succ_outs = {}; self.old = None; self.old_members = set()
        self.succ_lead = SUCC_LEAD_S; self.seek_lead = SEEK_LEAD_S; self.merge_max_wait_s = merge_max_wait_s
        self.events = collections.deque(maxlen=400); self.log = log or (lambda *a: None); self.stop_flag = False; self.monitor = None; self.segments = []; self.segments_done = 0
        self.succ_meta = None; self.seek_startups = collections.deque(maxlen=8); self.no_handover = False; self.ambiguous_aborts = 0; self.on_stopped = None; self.gather_until = 0.0

    # ---- timeline ----
    def _ref_out(self):
        if self.cur is None: return None
        best = None
        for o in self.cur.outs:
            if o.last[0] is not None and (best is None or o.fps > best.fps): best = o
        return best

    def position(self):
        """(content position of the shared process' newest frame, predicted seconds to its wrap, loop index)."""
        o = self._ref_out()
        if o is None: return None
        idx, t = o.last; content = idx / o.fps; loop = int(content // self.D); pos = content - loop * self.D
        now = time.perf_counter(); pos_now = pos + (now - t)
        return pos_now, self.D - pos_now, loop

    # ---- open / start ----
    def open(self, spec):
        with self.lock:
            if self.stop_flag: return None   # this chain has just ended: the registry starts a new one
            src = Src(self, spec)
            if self.cur is None:
                if not self.gather: self.gather_until = time.perf_counter() + GATHER_S
                self.gather.append(src); return src
            self._start_joiner(src); return src

    def _ensure_started(self):
        if self.cur is not None or not self.gather: return
        # LCDs started together (startup restore, "play all") open one after another, each already pulling: wait a
        # moment after the FIRST open so they all start in one process instead of the later ones joining
        wait = self.gather_until - time.perf_counter()
        if wait > 0: time.sleep(wait)
        with self.lock:
            if self.cur is not None or not self.gather: return
            srcs = [s for s in self.gather if not s.closed]; self.gather = []
            seg = Segment(self.ffmpeg, self.path, [s.spec for s in srcs], loop=True, cap=LIVE_CAP)   # running: small slots
            # the first start tells how long a looped segment takes to its first frame: initial successor lead
            seg.on_first = lambda sg, dt: (setattr(self, "succ_lead", max(0.03, dt)), setattr(self, "seek_lead", max(0.03, dt)), self.events.append({"t": time.perf_counter(), "event": "first_start", "startup_s": round(dt, 3)}))
            if not seg.spawn(): self.events.append({"t": time.perf_counter(), "event": "start_failed"}); return
            self.segments.append(seg); self.cur = seg
            for s, o in zip(srcs, seg.outs): s.out = o; s.role = "member"; self.members[s] = o
            self.events.append({"t": time.perf_counter(), "event": "start", "seg": seg.id, "outputs": len(srcs)})
            if self.monitor is None: self.monitor = threading.Thread(target=self._monitor, daemon=True, name="chain-monitor"); self.monitor.start()

    def _start_joiner(self, src):
        src.role = "joiner"; pos = self.position(); start = 0.0; loop = 0
        if pos is not None:
            pos_now, ttw, loop = pos
            # its end of file must come AFTER the shared wrap (an early joiner cannot merge without a pause): use the
            # fastest recent start-up and 6 frames of margin (Windows: start-up varies 0.05-0.27 s); a late joiner only keeps a few frames buffered
            start = pos_now + min(self.seek_startups or [self.seek_lead]) - 6.0 / src.fps
            if start >= self.D - 0.05: start -= self.D; loop += 1
            start = max(0.0, start)
        seg = Segment(self.ffmpeg, self.path, [src.spec], start=start, loop=False, realtime=False, cap=TEMP_CAP, backpressure=True)
        t0 = time.perf_counter()
        if not seg.spawn(): src.out = None; return
        self.segments.append(seg); src.temp = seg; src.out = seg.outs[0]; src.temp_loop = loop
        # long video: the merge waits for the end of the file; above the limit the LCD keeps its own decoder (temp chain)
        src.merge_ok = self.merge_max_wait_s is None or (self.D - start) <= self.merge_max_wait_s
        seg.outs[0].on_frame = lambda o, s=src, t0=t0: self._temp_first_frame(s, o, t0)
        self.joiners.append(src)
        self.events.append({"t": t0, "event": "join", "seg": seg.id, "start": round(start, 3), "loop": loop, "pos": round(pos[0], 3) if pos else None})

    def _temp_first_frame(self, src, o, t0):
        if o.produced == 1 and o.t_first is not None and o.seg.start > 0:
            dt = o.t_first - t0; self.seek_lead = 0.7 * self.seek_lead + 0.3 * dt; self.seek_startups.append(dt)   # start-up of a seeking segment
            self.events.append({"t": o.t_first, "event": "temp_first_frame", "seg": o.seg.id, "startup_s": round(dt, 3)})
            o.on_frame = None

    def _temp_remaining(self, j):
        if not j.temp.outs: return float("inf")   # stopped
        o = j.temp.outs[0]; seen = j.last_idx if (j.out is o and j.last_idx is not None) else -1
        return self.D - j.temp.start - (seen + 1) / o.fps

    def _prefetch(self, j, why):
        with self.lock:
            if j.temp_next is not None or j.closed: return
            seg = Segment(self.ffmpeg, self.path, [j.spec], start=0.0, loop=False, realtime=False, cap=TEMP_CAP, backpressure=True)
            if seg.spawn(): self.segments.append(seg); j.temp_next = seg; self.events.append({"t": time.perf_counter(), "event": "temp_prefetch", "seg": seg.id, "why": why})

    def _advance_temp(self, src):
        """The joiner's temp segment ended without a merge: continue on the pre-fetched next segment (file start)."""
        with self.lock:
            nxt = src.temp_next; src.temp_next = None
            if nxt is None: return
            old = src.temp; src.temp = nxt; src.out = nxt.outs[0]; src.min_idx = 0; src.last_idx = None; src.temp_loop = (src.temp_loop or 0) + 1
            src.switches.append({"t": time.perf_counter(), "kind": "temp", "from": old.id, "to": nxt.id, "target": 0, "backlog": len(nxt.outs[0].q), "missing": 0})
            self.events.append({"t": time.perf_counter(), "event": "temp_continue", "seg": nxt.id})
        old.stop()

    # ---- monitor: successor start, matching, clean-up ----
    def _monitor(self):
        while not self.stop_flag:
            try: self._tick()
            except Exception as exc: self.events.append({"t": time.perf_counter(), "event": "monitor_error", "error": repr(exc)})
            time.sleep(0.005 if self.succ is not None else 0.01)

    def _tick(self):
        with self.lock:
            # forget stopped segments (their process handle, pipes and buffers go with them); count them instead
            done = [g for g in self.segments if g.stopped]
            if done: self.segments = [g for g in self.segments if g not in done]; self.segments_done += len(done)
            if self.cur is None: return
            pos = self.position()
            if pos is None: return
            pos_now, ttw, loop = pos
            members = [s for s in self.members if not s.closed]
            # a joiner can merge at this wrap when its temp segment ends together with it (same loop, within a margin)
            mergeable = [j for j in self.joiners if not j.closed and j.merge_ok and j.temp is not None and j.pending is None
                         and abs(self._temp_remaining(j) - ttw) < min(1.0, self.D / 2)]
            dead = any(o.dead for o in self.cur.outs)
            # 1) successor for this wrap
            if self.succ is None and not self.no_handover and ttw <= self.succ_lead and (mergeable or dead) and (members or mergeable):
                specs_srcs = members + mergeable
                seg = Segment(self.ffmpeg, self.path, [s.spec for s in specs_srcs], loop=True)
                if seg.spawn():
                    self.segments.append(seg); self.succ = seg; self.succ_outs = dict(zip(specs_srcs, seg.outs))
                    self.succ_meta = {"t_spawn": seg.t_spawn, "wrap_loop": loop, "ttw_at_spawn": ttw, "members": len(members), "joiners": len(mergeable)}
                    for o in self.cur.outs: o.cap = max(o.cap, HANDOVER_CAP) if not o.dead else o.cap
                    for m in members:
                        so = self.succ_outs[m]; m.pending = so; co = self.members[m]
                        co.on_frame = lambda o, m=m: self._match(m); so.on_frame = lambda o, m=m: self._match(m)
                    for j in mergeable: j.pending = self.succ_outs[j]
                    self.old_members = set(members)
                    self.events.append({"t": seg.t_spawn, "event": "succ_spawn", "seg": seg.id, "ttw": round(ttw, 3), "lead": round(self.succ_lead, 3), "members": len(members), "joiners": len(mergeable)})
                else:
                    self.events.append({"t": time.perf_counter(), "event": "succ_spawn_failed"})
            # 2) successor health: no frames / no match -> abort, the running process keeps looping
            if self.succ is not None:
                age = time.perf_counter() - self.succ.t_spawn
                pending_members = [m for m in self.old_members if not m.closed and m.pending is not None]
                ambiguous = any(self.members.get(m) is not None and self.members[m].ambiguous for m in pending_members)
                if not self.succ.outs: self._abort_succ("stopped")
                elif (not self.succ.alive() and self.succ.outs[0].produced == 0) or (age > 3.0 and pending_members) or ambiguous:
                    self._abort_succ("no frames" if self.succ.outs[0].produced == 0 else ("ambiguous match" if ambiguous else "no content match"))
                elif not pending_members and all(j.pending is None or j.closed for j in self.joiners if j in self.succ_outs) and all(o.produced > 0 for o in self.succ.outs):
                    self._promote()
            # 3) joiners: pre-fetch the next temp segment when no merge is lined up
            for j in self.joiners:
                if j.closed or j.temp is None or j.temp_next is not None or not j.temp.outs: continue
                o = j.temp.outs[0]
                if o.last[0] is None: continue
                remaining = self.D - j.temp.start - (o.last[0] + 1) / o.fps
                # no merge lined up: start the next segment early (seamless continuation). A lined-up merge (successor
                # running with frames) needs none - at most 3 ffmpeg at once (running + successor + this temp); if the
                # merge then fails after all, the next segment is started at that moment
                expected = j in mergeable and not self.no_handover   # the successor for this loop point will include it
                lined_up = j.pending is not None and j.pending.seg.alive()
                if remaining < 0.6 and not lined_up and not expected: self._prefetch(j, "no_merge_lined_up")
            # 4) no LCD left
            if not members and not [j for j in self.joiners if not j.closed]:
                self._stop_all()

    def _match(self, m):
        """Find the running output's frame that equals one of the successor's first frames, CONFIRMED by the frame
        count (position predicted from the produced index, i.e. the PTS on ffmpeg's constant-rate output). Identical
        frames around the loop point (black / still intro and outro) give several candidates: only a candidate within
        half a frame of the predicted position is accepted then; otherwise the hand-over is not forced (the running
        process keeps looping) - ambiguity never causes a guess."""
        co = self.members.get(m); so = m.pending
        if co is None or so is None or co.corr is not None or co.ambiguous or not so.first_sigs: return
        with co.cond: ring = list(co.sigs)
        with so.cond: succ_times = [x[2] for x in so.sigs if x[0] < 3]
        fps = co.fps; times = {i: t for i, _, t in ring}
        if not ring: return
        # position relative to THIS loop point (absolute content time, so frames of an earlier loop of a short
        # video - identical content - are never candidates)
        latest = ring[-1][0] / fps; boundary = round(latest / self.D) * self.D
        def signed(idx): return idx / fps - boundary
        # decide only once the running process is 2 frames past the predicted loop point: all candidates are in
        if signed(ring[-1][0]) < 2.0 / fps or abs(signed(ring[-1][0])) > 0.4: return
        cands = []
        for j, sj in enumerate(so.first_sigs):
            for idx, cs, _t in ring:
                if cs == sj:
                    err = abs(signed(idx) - j / fps)
                    if err <= 2.0 / fps: cands.append((idx, j, err))
        if not cands: return
        offsets = {idx - j for idx, j, _ in cands}
        if len(offsets) == 1: best = min(cands, key=lambda c: c[2]); how = "unique"
        else:
            exact = [c for c in cands if c[2] < 0.5 / fps]
            if len({idx - j for idx, j, _ in exact}) == 1: best = min(exact, key=lambda c: c[2]); how = "resolved_by_frame_count"
            else:
                co.ambiguous = True
                self.events.append({"t": time.perf_counter(), "event": "ambiguous", "out": f"{co.w}x{co.h}", "candidates": len(cands), "offsets": len(offsets)})
                return
        with co.cond: co.corr = (best[0], best[1], so); co.cond.notify_all()
        # how early the successor is: its frame j vs the moment the running process would have produced the
        # matching frame without its own wrap pause (previous frame + one frame interval)
        c, j = best[0], best[1]; early = None
        if c - 1 in times and j < len(succ_times):
            early = times[c - 1] + 1 / fps - succ_times[j]
            if fps == max(o.fps for o in self.cur.outs):   # learn from the fastest output: aim at +0.3 frame early
                self.succ_lead = min(1.5, max(0.03, self.succ_lead - 0.7 * (early - 0.3 / fps)))
        self.events.append({"t": time.perf_counter(), "event": "match", "how": how, "candidates": len(cands), "out": f"{co.w}x{co.h}", "old_idx": c, "succ_idx": j, "err_frames": round(best[2] * fps, 2),
                            "succ_early_ms": round(early * 1000, 1) if early is not None else None, "lead_next": round(self.succ_lead, 3)})

    def _joiner_may_merge(self, j, p):
        t_eof = time.perf_counter(); why = None; ok = False
        with self.lock:
            if self.succ is None or j not in self.succ_outs or self.succ_outs[j] is not p: why = "successor gone"
        deadline = t_eof + 1.5 / j.fps   # frame 0 of the successor may be a moment away
        while why is None and time.perf_counter() < deadline:
            with p.cond:
                if p.q and p.q[0][1] == 0: ok = True; break
                if p.q and p.q[0][1] > 0: why = "frame 0 already dropped"; break   # do not skip content
            time.sleep(0.002)
        if not ok and why is None: why = "successor frame 0 not ready"
        f0 = p.sigs[0][2] if p.sigs and p.sigs[0][0] == 0 else None
        self.events.append({"t": t_eof, "event": "merge_try", "ok": ok, "why": why, "joiner_eof_minus_succ_frame0_ms": round((t_eof - f0) * 1000, 1) if f0 else None})
        return ok

    def _switched(self, src, old, new, kind):
        with self.lock:
            self.events.append({"t": time.perf_counter(), "event": "switch", "kind": kind, "lcd": f"{src.w}x{src.h}", "from": old.seg.id, "to": new.seg.id, **{k: src.switches[-1][k] for k in ("target", "backlog", "missing", "since_spawn_s", "succ_first_frame_s")}})
            if kind == "merge":
                if src in self.joiners: self.joiners.remove(src)
                temp = src.temp; src.temp = None; src.role = "member"
                if temp is not None: _janitor(temp.stop)
                if src.temp_next is not None: tn = src.temp_next; src.temp_next = None; _janitor(tn.stop)

    def _promote(self):
        old = self.cur; self.cur = self.succ; self.members = {s: o for s, o in self.succ_outs.items() if not s.closed and s.out is o}
        for s, o in self.succ_outs.items():
            if s not in self.members: o.dead = True; o.cap = 1   # left, or a joiner that continued on its temp chain
        for o in self.cur.outs: o.on_frame = None
        self.succ = None; self.succ_outs = {}; self.old_members = set()
        self.events.append({"t": time.perf_counter(), "event": "promote", "seg": self.cur.id, "outputs": len(self.members)})
        _janitor(old.stop)

    def _abort_succ(self, why):
        seg = self.succ; self.succ = None
        for s in list(self.succ_outs):
            if s.pending is not None and s.pending.seg is seg: s.pending = None
        for o in self.cur.outs:
            o.on_frame = None
            with o.cond:
                o.corr = None; o.ambiguous = False
                if not o.dead: o.cap = LIVE_CAP
        self.succ_outs = {}; self.old_members = set()
        self.events.append({"t": time.perf_counter(), "event": "succ_abort", "seg": seg.id, "why": why})
        if why == "ambiguous match":
            self.ambiguous_aborts += 1
            if self.ambiguous_aborts >= 2:   # this video's loop point cannot be matched reliably: stop trying
                self.no_handover = True; self.events.append({"t": time.perf_counter(), "event": "handover_disabled"})
        _janitor(seg.stop)

    def _release(self, src):
        with self.lock:
            if src in self.gather: self.gather.remove(src)
            if src in self.members:
                o = self.members.pop(src); o.dead = True; o.cap = 1
                if src.pending is not None: src.pending.dead = True; src.pending.cap = 1; src.pending = None
            if src in self.joiners:
                self.joiners.remove(src)
                for seg in (src.temp, src.temp_next):
                    if seg is not None: _janitor(seg.stop)
                if src.pending is not None: src.pending.dead = True; src.pending.cap = 1; src.pending = None
            self.events.append({"t": time.perf_counter(), "event": "leave", "lcd": f"{src.w}x{src.h}"})

    def _stop_all(self):
        for seg in (self.cur, self.succ):
            if seg is not None: _janitor(seg.stop)
        self.cur = None; self.succ = None; self.members = {}; self.succ_outs = {}; self.old_members = set()
        self.events.append({"t": time.perf_counter(), "event": "stopped"})
        self.stop_flag = True   # the monitor ends; the registry drops this chain
        # told from another thread: the registry lock is never taken while this chain's lock is held (lock order)
        if self.on_stopped is not None: _janitor(self.on_stopped, self)

    def shutdown(self):
        self.stop_flag = True
        with self.lock:
            segs = [s for s in self.segments]
        for s in segs: s.stop()
        with self.lock: self.segments_done += len(segs); self.segments = [g for g in self.segments if g not in segs]

    def live_processes(self): return [s for s in self.segments if s.alive()]

    def stats(self) -> dict:
        with self.lock:
            ev = list(self.events)
            return {"processes": len(self.live_processes()), "members": len(self.members), "joiners": len(self.joiners), "segments_started": self.segments_done + len(self.segments),
                    "handovers": sum(1 for e in ev if e["event"] == "promote"), "merges": sum(1 for e in ev if e["event"] == "switch" and e.get("kind") == "merge"),
                    "aborts": [e.get("why") for e in ev if e["event"] == "succ_abort"][-5:], "handover_disabled": self.no_handover, "successor_lead_s": round(self.succ_lead, 3)}


# ---- what an LCD card sees ---------------------------------------------------------------------------------------------
class LoopSyncVideoSource:
    """A FrameSource (like FfmpegScaledVideoSource) on a Chain."""
    sequential_stream = True

    def __init__(self, registry, chain, src, duration, loop, path):
        self.registry = registry; self.chain = chain; self.src = src; self.closed = False; self.duration = duration
        self.width, self.height = src.w, src.h; self.frame_bytes = src.w * src.h * 3; self.fps = src.fps; self.source_fps = src.fps
        self.index = 0; self.loop = loop; self.path = Path(path); self.backend = "Shared FFmpeg (one decoder, loop-boundary hand-over)"; self._content_pts = 0.0

    @property
    def presentation_pts(self) -> float: return self.index / self.fps   # monotonic across loops

    @property
    def source_pts(self) -> float: return self._content_pts   # position in the file of the last delivered frame

    @property
    def loop_index(self) -> int: return int(self.presentation_pts // self.duration) if self.duration > 0 else 0

    def next_frame(self):
        import numpy as np
        from .playback import MediaFrame
        if self.closed: return None
        r = self.src.next_frame()
        if r is None: return None
        buf, _seg, idx = r; o = self.src.out
        start = o.seg.start if o is not None and o.seg is not None else 0.0
        position = start + idx / self.fps; self._content_pts = position % self.duration if self.duration > 0 else position
        bgr = np.frombuffer(buf, dtype=np.uint8).reshape((self.height, self.width, 3))   # a fresh bytearray per frame: writable, no copy
        frame = MediaFrame(None, 1 / self.fps, self.index, self.index / self.fps, bgr); self.index += 1; return frame

    def skip(self, count):
        skipped = 0
        for _ in range(max(0, count)):
            if self.next_frame() is None: break
            skipped += 1
        return skipped

    def close(self):
        if self.closed: return
        self.closed = True; self.src.close()


class LoopSyncRegistry:
    """One Chain per video file."""
    def __init__(self, ffmpeg: str | None = None):
        self.ffmpeg = ffmpeg or shutil.which("ffmpeg"); self.lock = threading.RLock(); self.chains: dict[str, Chain] = {}; self.durations: dict[str, float] = {}

    def open(self, path, decode_size, output_fps, cover: bool, loop: bool):
        if not self.ffmpeg or not decode_size or not output_fps or float(output_fps) < 5 or not loop: return None
        from .shared_ffmpeg import probe_duration
        key = str(Path(path).resolve()).casefold()
        with self.lock:
            if key not in self.durations: self.durations[key] = probe_duration(path)
            duration = self.durations[key]
            if duration <= 0: return None   # unknown length: no loop point to hand over at -> per-LCD path
            spec = (int(decode_size[0]), int(decode_size[1]), float(output_fps), bool(cover)); src = None
            for _ in range(2):
                chain = self.chains.get(key)
                if chain is None or chain.stop_flag:
                    chain = Chain(self.ffmpeg, path, duration); chain.on_stopped = lambda c, k=key: self._drop(k, c); self.chains[key] = chain
                src = chain.open(spec)
                if src is not None: break
            if src is None: return None
            if src.role == "joiner" and src.out is None: src.close(); return None   # its decoder could not start
            return LoopSyncVideoSource(self, chain, src, duration, loop, path)

    def _drop(self, key, chain):
        with self.lock:
            if self.chains.get(key) is chain: self.chains.pop(key, None)

    def shutdown(self):
        with self.lock: chains = list(self.chains.values()); self.chains.clear()
        for c in chains: c.shutdown()

    def stats(self) -> dict:
        with self.lock: return {key: c.stats() for key, c in self.chains.items()}


_REGISTRY: LoopSyncRegistry | None = None


def enabled() -> bool:
    return os.environ.get(FLAG, "0") == "1"


def open_source(path, decode_size, output_fps, cover: bool, loop: bool):
    global _REGISTRY
    if _REGISTRY is None: _REGISTRY = LoopSyncRegistry()
    try: return _REGISTRY.open(path, decode_size, output_fps, cover, loop)
    except Exception: return None


def shutdown():
    if _REGISTRY is not None: _REGISTRY.shutdown()
