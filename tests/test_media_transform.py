"""Free positioning: pan moves the picture at any zoom, zoom below 100% shrinks it, untouched media is unchanged."""
import unittest

import numpy as np
from PIL import Image

from thermalright_lcd.media import FitMode, MediaPipeline, media_placement, render_image, transform_active


def red_share(image):
    a = np.asarray(image); return float((a[:, :, 0] > 128).mean())


class PlacementTests(unittest.TestCase):
    def test_untouched_is_not_a_transform(self):
        self.assertFalse(transform_active(1.0, 0, 0)); self.assertTrue(transform_active(0.5, 0, 0)); self.assertTrue(transform_active(1.0, 3, 0))

    def test_fit_and_fill_sizes(self):
        self.assertEqual(media_placement(400, 200, (200, 200), FitMode.FIT), (0.0, 50.0, 200.0, 100.0))
        self.assertEqual(media_placement(400, 200, (200, 200), FitMode.FILL), (-100.0, 0.0, 400.0, 200.0))

    def test_pan_moves_without_zoom(self):
        source = Image.new("RGB", (400, 200), "red")
        moved = render_image(source, (200, 100), FitMode.FILL, pan_x=100).canvas
        self.assertAlmostEqual(red_share(moved), 0.5, places=2)
        self.assertTrue((np.asarray(moved)[:, :95, 0] < 10).all())   # the left side is uncovered

    def test_zoom_out_shrinks(self):
        source = Image.new("RGB", (400, 200), "red")
        self.assertAlmostEqual(red_share(render_image(source, (200, 100), FitMode.FILL, zoom=0.5).canvas), 0.25, places=2)

    def test_untouched_output_identical_to_before(self):
        source = Image.effect_noise((300, 180), 60).convert("RGB")
        for mode in FitMode:
            a = render_image(source, (160, 90), mode).jpeg; b = render_image(source, (160, 90), mode, pan_x=0, pan_y=0, zoom=1.0).jpeg
            self.assertEqual(a, b)

    def test_video_path_matches_photo_path(self):
        rgb = np.zeros((200, 400, 3), np.uint8); rgb[:, :200] = (255, 0, 0); rgb[:, 200:] = (0, 0, 255)
        pipeline = MediaPipeline(); size = pipeline._target("0416:5408")
        prepared, _ = pipeline.prepare_bgr(np.ascontiguousarray(rgb[:, :, ::-1]), "0416:5408", FitMode.FIT, pan_x=300, zoom=0.75)
        photo = render_image(Image.fromarray(rgb), size, FitMode.FIT, pan_x=300, zoom=0.75).canvas
        video = np.asarray(prepared.canvas.resize(photo.size)).astype(int); diff = np.abs(video - np.asarray(photo).astype(int)).mean()
        self.assertLess(diff, 12)

    def test_cached_source_follows_rotation(self):
        import tempfile, pathlib
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "wide.png"; Image.new("RGB", (400, 100), "red").save(path)
            pipeline = MediaPipeline()   # 0416:5408 is a wide 1920x462 panel: the 4:1 picture fills it, turned upright it does not
            flat, _ = pipeline.prepare_static(path, "0416:5408", FitMode.FIT, 0); turned, _ = pipeline.prepare_static(path, "0416:5408", FitMode.FIT, 90)
            self.assertGreater(red_share(flat.canvas), red_share(turned.canvas) * 3); pipeline.release_source()


if __name__ == "__main__":
    unittest.main()
