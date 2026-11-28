"""Engine optimisations must be invisible: identical pixels/bytes, bounded caches, and media+sensor output that
really reaches the (null) LCD sender."""
import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from thermalright_lcd.media import FitMode, MediaPipeline, cache_overlay
from thermalright_lcd.sensor_theme import SensorTheme, ThemeCanvas, ThemeElement
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme_store import SensorThemeStore

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
    HAS_QT = True
except ImportError:
    HAS_QT = False

VALUES = {"cpu.temperature": 61, "gpu.temperature": 55, "cpu.usage": 30, "gpu.usage": 40, "cpu.clock": 4800, "gpu.clock": 2500,
          "memory.usage": 50, "gpu.memory_usage": 40, "game.fps": 120}


class PhotoOverlayCacheTests(unittest.TestCase):
    def test_cached_photo_base_gives_byte_identical_frames(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "photo.jpg"; Image.effect_mandelbrot((1600, 900), (-2, -1, 1, 1), 60).convert("RGB").save(path)
            layer = Image.new("RGBA", (1920, 462), (0, 0, 0, 0)); layer.paste((255, 0, 0, 170), (100, 100, 600, 300))
            overlay = cache_overlay(layer, (1920, 462)); pipeline = MediaPipeline()
            for mode in (FitMode.FILL, FitMode.FIT, FitMode.STRETCH):
                with Image.open(path) as source:
                    reference, reference_encoded = pipeline.prepare_image(source, "0416:5408", mode, 0, 90, 0, 0, 1.0, 80, overlay)
                for _ in range(2):
                    prepared, encoded = pipeline.prepare_static_overlay(path, "0416:5408", mode, 0, 90, 0, 0, 1.0, 80, overlay)
                    self.assertEqual(prepared.canvas.tobytes(), reference.canvas.tobytes())
                    self.assertEqual(encoded.writes, reference_encoded.writes)
            self.assertEqual(pipeline.cache_metrics["overlay_base_hits"], 3)
            self.assertLessEqual(len(pipeline._overlay_bases), 2)


class AnimationFrameCacheTests(unittest.TestCase):
    def test_repeated_gif_frames_reuse_identical_encoded_output_and_stay_bounded(self):
        pipeline = MediaPipeline(); frames = [Image.new("RGB", (160, 60), (index * 40, 80, 200 - index * 30)) for index in range(4)]
        first = [pipeline.prepare_animation_frame(("clip.gif", 1, 2), index, frame, "0416:5302")[1] for index, frame in enumerate(frames)]
        second = [pipeline.prepare_animation_frame(("clip.gif", 1, 2), index, frame, "0416:5302")[1] for index, frame in enumerate(frames)]
        reference = [pipeline.prepare_image(frame, "0416:5302")[1] for frame in frames]
        self.assertEqual([item.writes for item in first], [item.writes for item in reference])
        self.assertEqual([item.writes for item in second], [item.writes for item in reference])
        self.assertEqual(pipeline.cache_metrics["animation_hits"], 4)
        for index in range(600):   # entry bound
            pipeline.prepare_animation_frame(("other.gif", 1, 2), index, frames[0], "0416:5302")
        self.assertLessEqual(len(pipeline._animation_frames), 512)
        pipeline.clear(); self.assertEqual(pipeline._animation_bytes, 0)


class OverlayAndAnimationOverlayTests(unittest.TestCase):
    def test_cache_overlay_arrays_are_identical_to_the_numpy_reference(self):
        import cv2, numpy as np
        layer = Image.effect_mandelbrot((640, 240), (-2, -1, 1, 1), 40).convert("RGBA"); layer.putalpha(Image.linear_gradient("L").resize((640, 240)))
        for size in ((640, 240), (1920, 462)):
            rgba = np.asarray(layer)
            if (rgba.shape[1], rgba.shape[0]) != size: rgba = cv2.resize(rgba, size, interpolation=cv2.INTER_LINEAR)
            alpha = np.repeat(rgba[:, :, 3:4], 3, axis=2); bgr = np.ascontiguousarray(rgba[:, :, :3][:, :, ::-1])
            premultiplied = cv2.multiply(bgr, alpha, scale=1 / 255, dtype=cv2.CV_8U); inverse = np.ascontiguousarray(255 - alpha)
            cached = cache_overlay(layer, size)
            self.assertTrue(np.array_equal(cached.premultiplied_bgr, premultiplied)); self.assertTrue(np.array_equal(cached.inverse_alpha, inverse))
            self.assertEqual(cached.image.tobytes(), Image.fromarray(rgba, "RGBA").tobytes())

    def test_gif_frames_with_overlay_are_byte_identical_and_cached_within_budget(self):
        frames = [Image.new("RGB", (480, 180), (index * 30, 90, 160)).convert("P") for index in range(6)]
        layer = Image.new("RGBA", (1280, 480), (0, 0, 0, 0)); layer.paste((255, 255, 255, 150), (100, 100, 500, 300)); overlay = cache_overlay(layer, (1280, 480))
        pipeline = MediaPipeline()
        for loop in range(2):
            for index, frame in enumerate(frames):
                got, got_encoded = pipeline.prepare_animation_overlay(("g.gif", 1, 2), index, len(frames), frame, "0416:5302", FitMode.FILL, 0, 90, 0, 0, 1.0, 100, overlay)
                want, want_encoded = MediaPipeline().prepare_image(frame, "0416:5302", FitMode.FILL, 0, 90, 0, 0, 1.0, 100, overlay)
                self.assertEqual(got.canvas.tobytes(), want.canvas.tobytes()); self.assertEqual(got_encoded.writes, want_encoded.writes)
        self.assertEqual(pipeline.cache_metrics["animation_base_hits"], 6)
        self.assertLessEqual(pipeline._animation_base_bytes, pipeline.ANIMATION_BASE_BUDGET)
        # an animation larger than the budget is not cached at all (an LRU smaller than the loop would only thrash)
        pipeline.prepare_animation_overlay(("long.gif", 1, 2), 0, 10_000, frames[0], "0416:5302", FitMode.FILL, 0, 90, 0, 0, 1.0, 100, overlay)
        self.assertEqual(pipeline.cache_metrics["animation_overlay_uncached"], 1)
        pipeline.prepare_animation_overlay(("g.gif", 1, 2), 0, len(frames), frames[0], "0416:5302", FitMode.FILL, 0, 90, 0, 0, 1.0, 100, overlay)
        pipeline.drop_animation_bases(); self.assertEqual(pipeline._animation_base_bytes, 0)   # freed when the animation stops
        pipeline.clear(); self.assertEqual(pipeline._animation_base_bytes, 0); self.assertEqual(len(pipeline._animation_bases), 0)

    def test_editor_player_skips_identity_fits_and_hands_out_one_copy(self):
        from thermalright_lcd.theme_media import fit_media_frame, MediaBackgroundPlayer
        frame = Image.new("RGB", (320, 120), (10, 20, 30))
        for fit in ("cover", "contain", "stretch"): self.assertIs(fit_media_frame(frame, (320, 120), fit), frame)
        self.assertEqual(fit_media_frame(frame, (160, 60), "cover").size, (160, 60))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "p.png"; Image.new("RGB", (320, 120), (200, 10, 10)).save(path)
            player = MediaBackgroundPlayer(path, (320, 120), "cover"); player.start()
            serial, width, height, data = player.latest_rgb()
            self.assertEqual((width, height, len(data)), (320, 120, 320 * 120 * 3)); self.assertEqual(data[:3], bytes((200, 10, 10)))
            self.assertIsNone(player.latest_rgb(serial)[3]); player.close()


class StaticPrefixTests(unittest.TestCase):
    def test_static_prefix_cache_is_pixel_identical_for_built_in_themes(self):
        store = SensorThemeStore(); now = datetime(2026, 11, 5, 12, 0)
        themes = [item for item in store.list_builtin() if item.theme.id.startswith(("oni-apex", "oni-overdrive", "premium-meg", "oni-reactor"))]
        self.assertGreater(len(themes), 3)
        for stored in themes:
            for transparent in (False, True):
                cached = SensorThemeRenderer()
                first = cached.render(stored.theme, VALUES, asset_root=stored.root, now=now, transparent_background=transparent)
                second = cached.render(stored.theme, VALUES, asset_root=stored.root, now=now, transparent_background=transparent)
                fresh = SensorThemeRenderer().render(stored.theme, VALUES, asset_root=stored.root, now=now, transparent_background=transparent)
                self.assertEqual(first.tobytes(), fresh.tobytes(), stored.theme.id)
                self.assertEqual(second.tobytes(), fresh.tobytes(), stored.theme.id)

    def test_editing_a_prefix_element_invalidates_the_prefix(self):
        theme = SensorTheme("p", "P", ThemeCanvas(320, 120), [
            ThemeElement("frame", "Frame", "text", 0, 0, 320, 120, text="", background_color="#203040"),
            ThemeElement("value", "Value", "sensor_value", 10, 10, 200, 40, sensor_binding="cpu.usage"),
        ])
        renderer = SensorThemeRenderer(); renderer.render(theme, VALUES); renderer.render(theme, VALUES)
        self.assertGreaterEqual(renderer.diagnostics()["static_prefix_hits"], 1)
        theme.elements[0].background_color = "#FF0000"
        self.assertEqual(renderer.render(theme, VALUES).tobytes(), SensorThemeRenderer().render(theme, VALUES).tobytes())


class NullSender:
    enabled = True
    def __init__(self): self.frames = 0
    def __call__(self, frame): self.frames += 1; return frame.total_bytes
    def close(self): pass


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class MediaWithSensorOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_video_with_sensor_overlay_reaches_the_lcd_sender(self):
        import cv2, numpy as np
        from thermalright_lcd.gui import MainWindow
        senders = {}
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / "clip.mp4"; writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 24, (320, 120))
            for index in range(48): writer.write(np.full((120, 320, 3), (index * 5) % 255, np.uint8))
            writer.release()
            with patch.dict(os.environ, {"LOCALAPPDATA": folder}), patch("thermalright_lcd.gui.build_gui_sender", side_effect=lambda device: senders.setdefault(device, NullSender())):
                window = MainWindow(); window.show(); self.app.processEvents()
                try:
                    stored = window._sensor_theme_store().get("oni-apex-916")
                    card = window.card_by_id["0416:5408"]; card.load(video)
                    window.apply_sensor_theme_overlay(stored.theme, stored.root, ("0416:5408",), 5)
                    deadline = time.monotonic() + 4
                    while senders["0416:5408"].frames < 10 and time.monotonic() < deadline:
                        self.app.processEvents(); time.sleep(.02)
                    self.assertGreaterEqual(senders["0416:5408"].frames, 10)   # previously 0: the decoder never started
                    self.assertTrue(card.scheduler is not None and card.scheduler.is_active)
                finally:
                    window.shutdown(); window.deleteLater(); self.app.processEvents()

    def test_gif_with_live_sensor_overlay_keeps_animating_while_the_overlay_is_replaced(self):
        # The sensor overlay is replaced several times per second on the GUI thread while the GIF decoder thread
        # composites it. Closing the replaced overlay image used to kill the decoder ("Operation on closed image").
        from thermalright_lcd.gui import MainWindow
        senders = {}
        with tempfile.TemporaryDirectory() as folder:
            gif = Path(folder) / "clip.gif"
            frames = [Image.new("RGB", (160, 60), (index * 20, 60, 200 - index * 15)).convert("P") for index in range(10)]
            frames[0].save(gif, save_all=True, append_images=frames[1:], duration=50, loop=0)
            with patch.dict(os.environ, {"LOCALAPPDATA": folder}), patch("thermalright_lcd.gui.build_gui_sender", side_effect=lambda device: senders.setdefault(device, NullSender())):
                window = MainWindow(); window.show(); self.app.processEvents()
                try:
                    stored = window._sensor_theme_store().get("oni-apex-686")
                    card = window.card_by_id["0416:5302"]; card.load(gif)
                    window.apply_sensor_theme_overlay(stored.theme, stored.root, ("0416:5302",), 10)
                    deadline = time.monotonic() + 4
                    while time.monotonic() < deadline:
                        window.render_sensor_theme_outputs(); self.app.processEvents(); time.sleep(.02)
                    self.assertTrue(card.scheduler is not None and card.scheduler.is_active, card.scheduler and card.scheduler.metrics.last_error)
                    self.assertGreaterEqual(senders["0416:5302"].frames, 20)
                finally:
                    window.shutdown(); window.deleteLater(); self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
