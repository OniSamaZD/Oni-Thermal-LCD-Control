"""Opt-in loop-boundary hand-over for Shared FFmpeg (ONI_LCD_SHARED_FFMPEG=1 + ONI_LCD_SHARED_LOOPSYNC=1): off by
default, never -ss together with -stream_loop, LCDs starting together share one process, a joining LCD merges at
the loop point without disturbing the running LCD, leaving and closing clean up every process."""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

FFMPEG = shutil.which("ffmpeg")
sys.path.insert(0, str(Path(__file__).parent))
FPS = 30.0; FRAMES = 60; BITS = 6; SW, SH = 640, 360


def make_clip(folder, name="coded.mp4"):
    """2 s, 30 fps; every frame is different (seeded noise) and carries its number as 6 black/white bars across the
    middle, so a delivered frame is identified exactly whatever the output size."""
    import cv2, numpy as np
    path = Path(folder) / name; writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (SW, SH))
    for i in range(FRAMES):
        img = np.random.default_rng(i).integers(40, 200, (SH, SW, 3), dtype=np.uint8)
        for bit in range(BITS):
            on = (i >> (BITS - 1 - bit)) & 1; x0 = bit * SW // BITS
            img[SH // 2 - 40:SH // 2 + 40, x0:x0 + SW // BITS] = 255 if on else 0
        writer.write(img)
    writer.release(); return path


def frame_number(frame, cover):
    img = frame.native_bgr; h, w = img.shape[:2]; s = (max if cover else min)(w / SW, h / SH); x0 = (w - SW * s) / 2; y = h // 2; v = 0
    for bit in range(BITS):
        x = int(x0 + s * (bit + .5) * SW / BITS); v = v * 2 + int(img[y - 1:y + 2, x - 1:x + 2].mean() > 128)
    return v


class Puller:
    """Pulls frames at the LCD rate in a thread and records (time, frame number)."""
    def __init__(self, source, fps=FPS):
        self.source = source; self.rows = []; self.stop = threading.Event(); self.fps = fps
        self.thread = threading.Thread(target=self.run, daemon=True); self.thread.start()

    def run(self):
        nxt = time.perf_counter()
        while not self.stop.is_set():
            nxt += 1 / self.fps; d = nxt - time.perf_counter()
            if d > 0: time.sleep(d)
            f = self.source.next_frame()
            if f is None:
                if self.source.closed: break
                continue
            self.rows.append((time.perf_counter(), frame_number(f, self.source.src.spec[3])))

    def close(self):
        self.stop.set(); self.source.close(); self.thread.join(3)

    def steps(self, a=0.0, b=1e18):
        r = [x for x in self.rows if a <= x[0] <= b]
        return [(y[1] - x[1]) % FRAMES for x, y in zip(r, r[1:])]


class FlagTests(unittest.TestCase):
    def test_off_by_default_and_routed_only_with_both_flags(self):
        from thermalright_lcd import shared_ffmpeg, shared_loopsync
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(shared_loopsync.FLAG, None); self.assertFalse(shared_loopsync.enabled())
        sentinel = object()
        with patch.object(shared_ffmpeg, "enabled", return_value=True), patch.dict(os.environ, {shared_loopsync.FLAG: "1"}), \
             patch.object(shared_loopsync, "open_source", return_value=sentinel) as routed:
            self.assertIs(shared_ffmpeg.open_shared_source("a.mp4", (320, 120), 30, False, True), sentinel); self.assertTrue(routed.called)
        with patch.object(shared_ffmpeg, "enabled", return_value=False), patch.dict(os.environ, {shared_loopsync.FLAG: "1"}), \
             patch.object(shared_loopsync, "open_source", return_value=sentinel) as routed:
            self.assertIsNone(shared_ffmpeg.open_shared_source("a.mp4", (320, 120), 30, False, True)); self.assertFalse(routed.called)

    def test_not_applicable_requests_fall_back_and_seek_never_meets_loop(self):
        from thermalright_lcd.shared_loopsync import LoopSyncRegistry, Segment
        registry = LoopSyncRegistry(ffmpeg="ffmpeg")
        self.assertIsNone(registry.open("x.mp4", (320, 120), 1, False, True), "preview requests stay on the per-LCD path")
        self.assertIsNone(registry.open("x.mp4", (320, 120), 30, False, False), "non-looped playback stays on the per-LCD path")
        with self.assertRaises(AssertionError): Segment("ffmpeg", "x.mp4", [(320, 120, 30.0, False)], start=1.0, loop=True)


@unittest.skipUnless(FFMPEG, "ffmpeg required")
class ChainTests(unittest.TestCase):
    def setUp(self):
        import psutil
        from thermalright_lcd.shared_loopsync import LoopSyncRegistry
        self.psutil = psutil; self.folder = tempfile.TemporaryDirectory(); self.clip = make_clip(self.folder.name); self.registry = LoopSyncRegistry(); self.pullers = []

    def tearDown(self):
        for p in self.pullers: p.close()
        self.registry.shutdown(); time.sleep(0.3); self.folder.cleanup()

    def ffmpeg_children(self):
        out = []
        for p in self.psutil.Process().children(recursive=True):
            try:
                if p.name().lower().startswith("ffmpeg"): out.append(p)
            except self.psutil.Error: pass   # ended between listing and naming
        return out

    def wait_for(self, cond, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if cond(): return True
            time.sleep(0.02)
        return cond()

    def pull(self, source):
        p = Puller(source); self.pullers.append(p); return p

    def test_two_lcds_opened_together_share_one_process(self):
        a = self.registry.open(self.clip, (480, 116), 30, False, True); b = self.registry.open(self.clip, (320, 120), 30, True, True)
        pa, pb = self.pull(a), self.pull(b); time.sleep(1.0)
        self.assertEqual(len(self.ffmpeg_children()), 1); self.assertGreater(len(pa.rows), 15); self.assertGreater(len(pb.rows), 15)
        self.assertEqual(a.backend, "Shared FFmpeg (one decoder, loop-boundary hand-over)")
        self.assertTrue(set(pa.steps()) <= {1}, pa.steps())

    def test_second_lcd_opened_just_after_the_first_starts_pulling_still_shares_at_once(self):
        a = self.registry.open(self.clip, (480, 116), 30, False, True); pa = self.pull(a); time.sleep(0.1)   # startup restore: one card after the other
        b = self.registry.open(self.clip, (320, 120), 30, True, True); pb = self.pull(b); time.sleep(0.8)
        self.assertEqual(b.src.role, "member", "started together, not as a joiner"); self.assertEqual(len(self.ffmpeg_children()), 1)
        self.assertGreater(len(pa.rows), 10); self.assertGreater(len(pb.rows), 10)

    def test_joining_lcd_merges_at_the_loop_point_and_the_running_one_is_undisturbed(self):
        a = self.registry.open(self.clip, (480, 116), 30, False, True); pa = self.pull(a); time.sleep(0.7)
        b = self.registry.open(self.clip, (320, 120), 30, True, True); self.assertIsNotNone(b); pb = self.pull(b)
        self.assertTrue(self.wait_for(lambda: b.src.role == "member", 6.0), "the joining LCD merged at a loop point")
        self.assertTrue(self.wait_for(lambda: len(self.ffmpeg_children()) == 1, 2.0), "one ffmpeg after the merge")
        time.sleep(0.5)
        self.assertTrue(set(pa.steps()) <= {1}, f"running LCD: every step is one frame {pa.steps()}")
        # (its very first frame may be shown twice: ffmpeg's fps filter right after a seek - before the LCD had any picture)
        self.assertTrue(set(pb.steps()[1:]) <= {1}, f"joining LCD: every step is one frame {pb.steps()}")
        gaps = [y[0] - x[0] for x, y in zip(pa.rows, pa.rows[1:])]
        self.assertLess(max(gaps), 0.2, "no stall on the running LCD")
        self.assertGreaterEqual(self.registry.stats()[next(iter(self.registry.chains))]["handovers"], 1)

    def test_leaving_lcd_is_dropped_at_the_next_loop_point_and_the_last_one_stops_ffmpeg(self):
        a = self.registry.open(self.clip, (480, 116), 30, False, True); b = self.registry.open(self.clip, (320, 120), 30, True, True)
        pa = self.pull(a); pb = self.pull(b); time.sleep(0.6)
        pb.close(); self.pullers.remove(pb)
        chain = next(iter(self.registry.chains.values()))
        self.assertTrue(self.wait_for(lambda: chain.cur is not None and len(chain.cur.outs) == 1, 4.0), "single-output process after the loop point")
        self.assertTrue(self.wait_for(lambda: len(self.ffmpeg_children()) == 1, 2.0))
        self.assertTrue(set(pa.steps()) <= {1}, pa.steps())
        pa.close(); self.pullers.remove(pa)
        self.assertTrue(self.wait_for(lambda: self.ffmpeg_children() == [], 3.0), "no ffmpeg left")
        self.assertTrue(self.wait_for(lambda: self.registry.chains == {}, 2.0), "the finished chain is dropped")

    def test_rapid_open_close_cycles_leave_no_thread_process_or_handle_behind(self):
        me = self.psutil.Process(); handles = (lambda: me.num_handles()) if os.name == "nt" else (lambda: me.num_fds())
        import gc
        def threads(): return len([t for t in threading.enumerate() if not t.name.startswith("oni-loopsync-janitor")])   # the fixed 2-thread stop pool stays
        def settle():
            gc.collect(); self.wait_for(lambda: self.ffmpeg_children() == [] and threads() <= base_threads, 5.0); gc.collect()
        base_threads = threads(); settle(); h0 = None
        for k in range(60):   # open, maybe pull a few frames, close - also before ffmpeg has opened its pipes
            if k == 20: settle(); h0 = handles()   # after warm-up: Python / the OS keep a few pooled sync objects (measured: plateau)
            a = self.registry.open(self.clip, (480, 116), 30, False, True)
            b = self.registry.open(self.clip, (320, 120), 30, True, True) if k % 3 else None
            for _ in range(k % 4): a.next_frame()
            if b is not None and k % 2: b.next_frame()
            a.close()
            if b is not None: b.close()
        settle()
        self.assertEqual(self.ffmpeg_children(), []); self.assertLessEqual(threads(), base_threads)
        self.assertLessEqual(len([t for t in threading.enumerate() if t.name.startswith("oni-loopsync-janitor")]), 2, "stops run on a fixed pool")
        self.assertLessEqual(handles() - h0, 6, "no handle growth over 40 more open/close cycles")

    def test_a_start_failure_ends_the_stream_without_processes(self):
        from thermalright_lcd.shared_loopsync import LoopSyncRegistry
        broken = LoopSyncRegistry(ffmpeg=str(Path(self.folder.name) / "no-ffmpeg.exe"))
        source = broken.open(self.clip, (320, 120), 30, False, True)
        self.assertIsNone(source.next_frame()); source.close(); broken.shutdown(); self.assertEqual(self.ffmpeg_children(), [])


if __name__ == "__main__":
    unittest.main()
