"""Opt-in shared FFmpeg decoding (ONI_LCD_SHARED_FFMPEG=1): off by default, falls back cleanly, one process per file,
outputs join / leave without stopping the other LCD, no process left behind."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

WINDOWS = sys.platform == "win32"; FFMPEG = shutil.which("ffmpeg")


def make_clip(folder, name="clip.mp4", seconds=2, fps=30):
    import cv2, numpy as np
    path = Path(folder) / name; writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (640, 360))
    for i in range(seconds * fps): writer.write(np.full((360, 640, 3), (i * 7) % 255, np.uint8))
    writer.release(); return path


class FlagTests(unittest.TestCase):
    def test_off_by_default_and_not_applicable_requests_fall_back(self):
        from thermalright_lcd import shared_ffmpeg
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(shared_ffmpeg.FLAG, None)
            self.assertFalse(shared_ffmpeg.enabled()); self.assertIsNone(shared_ffmpeg.open_shared_source("x.mp4", (320, 120), 30, False, True))
        registry = shared_ffmpeg.SharedFfmpegRegistry(ffmpeg="ffmpeg")
        self.assertIsNone(registry.open("x.mp4", (320, 120), 1, False, True), "preview requests (1 FPS) stay on the per-LCD path")
        self.assertIsNone(registry.open("x.mp4", (320, 120), 30, False, False), "non-looped playback stays on the per-LCD path")

    def test_playback_uses_the_shared_source_only_when_it_is_available(self):
        from thermalright_lcd import playback
        sentinel = object()
        with patch("thermalright_lcd.shared_ffmpeg.open_shared_source", return_value=sentinel), patch.object(playback.shutil, "which", return_value="ffmpeg"), patch.dict(os.environ, {"ONI_LCD_DECODER": "external"}):
            os.environ.pop("ONI_LCD_HW_DECODE", None)
            self.assertIs(playback.open_frame_source(Path("a.mp4"), decode_size=(320, 120), output_fps=30), sentinel)
        with patch("thermalright_lcd.shared_ffmpeg.open_shared_source", return_value=sentinel), patch.object(playback.shutil, "which", return_value="ffmpeg"), \
             patch.dict(os.environ, {"ONI_LCD_HW_DECODE": "d3d11va", "ONI_LCD_DECODER": "external"}), patch.object(playback, "FfmpegScaledVideoSource", side_effect=ValueError("x")), \
             patch.object(playback, "OpenCvVideoSource") as opencv:
            playback.open_frame_source(Path("a.mp4"), decode_size=(320, 120), output_fps=30)   # the user's hardware-decode choice is respected
            self.assertTrue(opencv.called)


@unittest.skipUnless(WINDOWS and FFMPEG, "Windows + ffmpeg required")
class SharedProcessTests(unittest.TestCase):
    def setUp(self):
        import psutil
        from thermalright_lcd.shared_ffmpeg import SharedFfmpegRegistry
        self.psutil = psutil; self.folder = tempfile.TemporaryDirectory(); self.clip = make_clip(self.folder.name); self.registry = SharedFfmpegRegistry()

    def tearDown(self):
        self.registry.shutdown(); self.folder.cleanup()

    def ffmpeg_children(self):
        return [p for p in self.psutil.Process().children(recursive=True) if p.name().lower() == "ffmpeg.exe"]

    def pull(self, source, n):
        frames = [source.next_frame() for _ in range(n)]; self.assertTrue(all(f is not None for f in frames)); return frames

    def test_two_lcds_share_one_process_and_keep_their_own_size_and_rate(self):
        big = self.registry.open(self.clip, (480, 116), 45, False, True); small = self.registry.open(self.clip, (320, 120), 30, True, True)
        self.assertIsNotNone(big); self.assertIsNotNone(small); self.assertEqual(len(self.ffmpeg_children()), 1)
        b = self.pull(big, 20); s = self.pull(small, 15)
        self.assertEqual(b[-1].native_bgr.shape, (116, 480, 3)); self.assertEqual(s[-1].native_bgr.shape, (120, 320, 3))
        self.assertTrue(b[-1].native_bgr.flags.writeable)
        self.assertEqual([f.index for f in b], sorted(f.index for f in b)); self.assertGreater(b[-1].pts_seconds, b[0].pts_seconds)

    def test_one_lcd_leaving_does_not_stop_the_other_and_the_last_one_stops_ffmpeg(self):
        big = self.registry.open(self.clip, (480, 116), 45, False, True); small = self.registry.open(self.clip, (320, 120), 30, False, True)
        self.pull(big, 5); last_index = self.pull(small, 5)[-1].index
        big.close(); after = self.pull(small, 20)
        self.assertGreater(after[0].index, last_index, "frame numbering continues across the restart")
        self.assertEqual(len(self.ffmpeg_children()), 1)
        small.close(); time.sleep(.3); self.assertEqual(self.ffmpeg_children(), [])

    def test_a_joining_lcd_does_not_interrupt_the_running_one(self):
        import threading
        big = self.registry.open(self.clip, (480, 116), 30, False, True); arrivals = []; stop = threading.Event()
        def consume():
            nxt = time.perf_counter()
            while not stop.is_set():
                nxt += 1 / 30; d = nxt - time.perf_counter()
                if d > 0: time.sleep(d)
                frame = big.next_frame()
                if frame is not None: arrivals.append((time.perf_counter(), frame.index))
        thread = threading.Thread(target=consume); thread.start(); time.sleep(1.0)
        joined_at = time.perf_counter(); small = self.registry.open(self.clip, (320, 120), 30, False, True); joined_s = time.perf_counter() - joined_at
        time.sleep(1.0); stop.set(); thread.join(3)
        self.assertIsNotNone(small); self.pull(small, 5)
        window = [t for t, _ in arrivals if joined_at - .2 <= t <= joined_at + joined_s + .5]
        gaps = [b - a for a, b in zip(window, window[1:])]
        self.assertTrue(gaps and max(gaps) < 0.1, f"longest gap around the hand-over {max(gaps) if gaps else None:.3f} s (frame interval 0.033 s)")
        indexes = [i for _, i in arrivals]; self.assertEqual(indexes, sorted(indexes))
        self.assertEqual(self.registry.handovers, 2); self.assertEqual(len(self.ffmpeg_children()), 1)   # old process stopped after the switch
        self.assertGreaterEqual(small.index, 1); self.assertGreater(small.presentation_pts, 0.5, "the new LCD starts at the shared position")

    def test_pipes_admit_only_this_user(self):
        from thermalright_lcd.shared_ffmpeg import _win
        win = _win(); self.assertTrue(win["user_sid"] and win["user_sid"].startswith("S-1-")); self.assertIsNotNone(win["attributes"])
        source = self.registry.open(self.clip, (320, 120), 30, False, True); self.pull(source, 2)
        self.assertEqual(self.registry.stats()["handovers"], 1); source.close()

    def test_source_timeline_keeps_file_position_and_loop_count_apart(self):
        source = self.registry.open(self.clip, (320, 120), 30, False, True); self.pull(source, 75)   # 2.5 s of a 2 s clip
        self.assertAlmostEqual(source.presentation_pts, 2.5, delta=.05); self.assertEqual(source.loop_index, 1)
        # source_pts is the file position of the delivered frame: counts every frame ffmpeg produced (also ones replaced
        # in the 2-frame slot), so it is never behind the delivered count, and always inside the file
        self.assertTrue(0 <= source.source_pts < 2.0); self.assertGreaterEqual(source.source_pts + .05, source.presentation_pts % 2.0)
        source.close()

    def test_loop_keeps_frames_coming_past_the_end_of_the_file(self):
        source = self.registry.open(self.clip, (320, 120), 30, False, True); frames = self.pull(source, 90)   # 3 s of a 2 s clip
        self.assertEqual(len(frames), 90); source.close()

    def test_different_files_get_different_processes(self):
        other = make_clip(self.folder.name, "other.mp4")
        a = self.registry.open(self.clip, (320, 120), 30, False, True); b = self.registry.open(other, (320, 120), 30, False, True)
        self.pull(a, 3); self.pull(b, 3); self.assertEqual(len(self.ffmpeg_children()), 2); a.close(); b.close()

    def test_a_start_failure_returns_none_and_a_crash_ends_the_stream(self):
        from thermalright_lcd.shared_ffmpeg import SharedFfmpegRegistry
        broken = SharedFfmpegRegistry(ffmpeg=str(Path(self.folder.name) / "no-ffmpeg.exe"))
        self.assertIsNone(broken.open(self.clip, (320, 120), 30, False, True))
        source = self.registry.open(self.clip, (320, 120), 30, False, True); self.pull(source, 3)
        self.ffmpeg_children()[0].kill(); t = time.monotonic(); ended = False
        while time.monotonic() - t < 5:
            if source.next_frame() is None: ended = True; break
        self.assertTrue(ended); source.close(); time.sleep(.2); self.assertEqual(self.ffmpeg_children(), [])


if __name__ == "__main__":
    unittest.main()
