"""Media backgrounds (photo / GIF / video) under live sensor layers: model, packaging, rendering, playback,
editor and LCD-output routing."""
import json
import os
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from thermalright_lcd.sensor_theme import SensorTheme, ThemeCanvas, ThemeElement, ThemeValidationError, validate_theme
from thermalright_lcd.sensor_theme_package import export_theme_package, read_theme_package, import_theme_package
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer
from thermalright_lcd.sensor_theme_store import SensorThemeStore
from thermalright_lcd.theme_media import MediaBackgroundPlayer, fit_media_frame, missing_media, poster_frame
from thermalright_lcd.media import FitMode, render_image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication
    from thermalright_lcd.sensor_theme_editor import SensorThemeEditorPage
    HAS_QT = True
except ImportError:
    HAS_QT = False


def write_gif(path: Path, frames=6, size=(160, 60)) -> Path:
    images = [Image.new("RGB", size, (40 * index % 255, 90, 200 - 20 * index)) for index in range(frames)]
    images[0].save(path, save_all=True, append_images=images[1:], duration=40, loop=0)
    return path


def write_video(path: Path, frames=48, size=(320, 120), fps=24) -> Path:
    import cv2
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    for index in range(frames):
        frame = np.zeros((size[1], size[0], 3), np.uint8)
        frame[:, :, 1] = (index * 5) % 255
        frame[:, (index * 6) % size[0]:(index * 6) % size[0] + 20, 2] = 255   # a moving red bar
        writer.write(frame)
    writer.release()
    return path


def media_theme(media="media/clip.mp4", **extra) -> SensorTheme:
    return SensorTheme(
        "media-test", "Media Test", ThemeCanvas(640, 240, "custom"),
        [ThemeElement("cpu", "CPU", "sensor_value", 20, 20, 200, 60, sensor_binding="cpu.temperature", unit="°C", text_color="#FFFFFF")],
        background_media=media,
        metadata={"oni_engine": {"minimum_version": 3, "capabilities": ["media-background"]}}, **extra)


class MediaModelTests(unittest.TestCase):
    def test_round_trip_and_old_themes_serialize_without_new_keys(self):
        theme = media_theme(background_media_loop=False)
        raw = theme.to_dict()
        self.assertEqual(raw["background_media"], "media/clip.mp4")
        self.assertFalse(SensorTheme.from_dict(raw).background_media_loop)
        plain = SensorTheme("plain", "Plain", ThemeCanvas(320, 120))
        self.assertNotIn("background_media", plain.to_dict())   # old readers keep loading media-free themes

    def test_unsafe_or_unsupported_media_is_rejected(self):
        for bad in ("../clip.mp4", "assets/clip.mp4", "media/notes.txt", "media\\clip.mp4"):
            with self.assertRaises(ThemeValidationError, msg=bad):
                media_theme(bad)

    def test_missing_media_is_reported_but_does_not_hide_the_theme(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SensorThemeStore(Path(folder), Path(folder) / "builtin")
            store.save(media_theme())
            listed = store.list_user()
            self.assertEqual([item.theme.id for item in listed], ["media-test"])
            self.assertEqual(missing_media(listed[0].theme, listed[0].root), "media/clip.mp4")
            with self.assertRaises(ThemeValidationError):
                validate_theme(listed[0].theme, set())  # strict check still enforced for packaging


class MediaPackageTests(unittest.TestCase):
    def test_gif_and_video_media_survive_export_and_import(self):
        for name, writer in (("loop.gif", write_gif), ("clip.mp4", write_video)):
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder) / "theme"; (root / "media").mkdir(parents=True)
                writer(root / "media" / name)
                package = export_theme_package(media_theme(f"media/{name}"), Path(folder) / "out.oni-theme", asset_root=root)
                with zipfile.ZipFile(package) as archive:
                    self.assertEqual(archive.getinfo(f"media/{name}").compress_type, zipfile.ZIP_STORED)
                theme, destination = import_theme_package(package, Path(folder) / "user")
                self.assertTrue((destination / "media" / name).is_file())
                self.assertEqual(theme.background_media, f"media/{name}")

    def test_fake_or_unreferenced_media_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            theme_json = json.dumps(media_theme().to_dict()).encode()
            fake = Path(folder) / "fake.oni-theme"
            with zipfile.ZipFile(fake, "w") as archive:
                archive.writestr("theme.json", theme_json); archive.writestr("media/clip.mp4", b"not a video at all")
            with self.assertRaises(ThemeValidationError):
                read_theme_package(fake)
            extra = Path(folder) / "extra.oni-theme"; clip = write_video(Path(folder) / "clip.mp4")
            with zipfile.ZipFile(extra, "w") as archive:
                archive.writestr("theme.json", theme_json); archive.writestr("media/clip.mp4", clip.read_bytes()); archive.writestr("media/other.mp4", clip.read_bytes())
            with self.assertRaises(ThemeValidationError):
                read_theme_package(extra)


class MediaRenderingTests(unittest.TestCase):
    def test_poster_frame_for_complete_images_and_transparent_overlay_for_live_media(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); (root / "media").mkdir(); write_video(root / "media" / "clip.mp4")
            theme = media_theme(background_color="#FF00FF")
            renderer = SensorThemeRenderer()
            full = renderer.render(theme, {"cpu.temperature": 55}, asset_root=root)
            self.assertNotEqual(full.getpixel((600, 200)), (255, 0, 255))   # media poster covers the background color
            overlay = renderer.render(theme, {"cpu.temperature": 55}, asset_root=root, transparent_background=True)
            self.assertEqual(overlay.getpixel((600, 200))[3], 0)            # media shows through the overlay
            self.assertGreater(overlay.crop((20, 20, 220, 80)).getchannel("A").getextrema()[1], 0)  # sensor text is drawn

    def test_editor_fit_matches_lcd_pipeline_fit(self):
        frame = Image.new("RGB", (400, 300)); frame.paste((255, 0, 0), (0, 0, 200, 300)); frame.paste((0, 0, 255), (200, 0, 400, 300))
        size = (1920, 462)
        for theme_fit, output_fit in (("cover", FitMode.FILL), ("contain", FitMode.FIT), ("stretch", FitMode.STRETCH)):
            editor = np.asarray(fit_media_frame(frame, size, theme_fit, "gif"), np.int16)
            lcd = np.asarray(render_image(frame, size, output_fit).canvas, np.int16)
            self.assertLess(float(np.abs(editor - lcd).mean()), 4.0, theme_fit)

    def test_static_layer_cache_is_exact_and_invalidated_by_edits(self):
        theme = SensorTheme("cache", "Cache", ThemeCanvas(320, 120), [
            ThemeElement("bg-text", "Label", "text", 0, 0, 200, 40, text="ONI", z_index=0),
            ThemeElement("value", "Value", "sensor_value", 10, 10, 200, 40, sensor_binding="cpu.usage", z_index=1),
            ThemeElement("top-text", "Top", "text", 0, 60, 200, 40, text="TOP", z_index=2),
        ])
        cached = SensorThemeRenderer()
        first = cached.render(theme, {"cpu.usage": 10}); second = cached.render(theme, {"cpu.usage": 90})
        fresh = SensorThemeRenderer().render(theme, {"cpu.usage": 90})
        self.assertEqual(second.tobytes(), fresh.tobytes())
        self.assertNotEqual(first.tobytes(), second.tobytes())
        self.assertGreaterEqual(cached.diagnostics()["static_layer_hits"], 2)
        theme.elements[2].text = "CHANGED"
        self.assertEqual(cached.render(theme, {"cpu.usage": 90}).tobytes(), SensorThemeRenderer().render(theme, {"cpu.usage": 90}).tobytes())


class ScaledDecoderFillTests(unittest.TestCase):
    @unittest.skipUnless(__import__("shutil").which("ffmpeg"), "ffmpeg unavailable")
    def test_fill_decode_covers_the_panel_instead_of_letterboxing(self):
        import cv2
        from thermalright_lcd.playback import FfmpegScaledVideoSource
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "wide.mp4"; writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (320, 120))
            for _ in range(5): writer.write(np.full((120, 320, 3), (50, 100, 200), np.uint8))
            writer.release()
            for cover, expect_bars in ((True, False), (False, True)):
                source = FfmpegScaledVideoSource(path, (128, 128), loop=False, cover=cover)
                try: frame = source.next_frame().native_bgr
                finally: source.close()
                self.assertEqual(frame.shape[:2], (128, 128))
                self.assertEqual(int(frame[2].max()) < 10, expect_bars, f"cover={cover}")


class MediaPlayerTests(unittest.TestCase):
    def _play(self, path, kind):
        player = MediaBackgroundPlayer(path, (640, 240), "cover", fps=24)
        player.start()
        try:
            deadline = time.monotonic() + 4
            while player.serial < 6 and time.monotonic() < deadline:
                time.sleep(.05)
            serial, frame = player.latest()
            self.assertGreaterEqual(serial, 6, kind)
            self.assertEqual(frame.size, (640, 240))
            self.assertEqual(player.kind, kind)
        finally:
            player.close()
        self.assertEqual(player.active_workers, 0)

    def test_gif_and_video_play_and_release_their_workers(self):
        with tempfile.TemporaryDirectory() as folder:
            self._play(write_gif(Path(folder) / "loop.gif"), "gif")
            self._play(write_video(Path(folder) / "clip.mp4"), "video")

    def test_photo_is_decoded_once_without_a_worker(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "photo.jpg"; Image.new("RGB", (800, 600), "teal").save(path)
            player = MediaBackgroundPlayer(path, (640, 240), "cover"); player.start()
            self.assertFalse(player.animated); self.assertEqual(player.serial, 1); player.close()

    def test_poster_frame_cache_is_bounded(self):
        with tempfile.TemporaryDirectory() as folder:
            for index in range(12):
                path = Path(folder) / f"p{index}.png"; Image.new("RGB", (8, 8), (index, 0, 0)).save(path)
                self.assertIsNotNone(poster_frame(path))
            from thermalright_lcd import theme_media
            self.assertLessEqual(len(theme_media._POSTERS), 8)


class ComponentLibraryTests(unittest.TestCase):
    def test_every_component_is_valid_and_fits_both_lcds(self):
        from thermalright_lcd.studio.components import COMPONENTS, MEDIA_PROJECT_LAYOUT, anchored_position, component_template, template_size
        for width, height in ((1920, 462), (1280, 480)):
            for key in COMPONENTS:
                template = component_template(key, height)
                [ThemeElement.from_dict(item) for item in template["elements"]]
                w, h = template_size(template)
                self.assertLessEqual(w, width, key); self.assertLessEqual(h, height, key)
            boxes = []
            for key, fx, fy in MEDIA_PROJECT_LAYOUT:
                template = component_template(key, height); x, y = anchored_position(template, (width, height), fx, fy); w, h = template_size(template)
                self.assertTrue(0 <= x and x + w <= width and 0 <= y and y + h <= height, (key, width))
                for other in boxes:
                    self.assertFalse(x < other[2] and other[0] < x + w and y < other[3] and other[1] < y + h, (key, width))
                boxes.append((x, y, x + w, y + h))


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class MediaEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _page(self, folder):
        store = SensorThemeStore(Path(folder) / "user", Path(folder) / "builtin")
        page = SensorThemeEditorPage(store, live_value_provider=lambda: {"cpu.temperature": 61.0, "gpu.temperature": 55.0},
                                     prompt_handler=lambda action: "restore" if "recover" in action else "discard")
        page.document.new("Media Studio", "0416:5302"); page.resize(1600, 900); page.show(); self.app.processEvents()
        self.addCleanup(lambda: (page.stop_media(), page.close(), page.deleteLater()))
        return page

    def _wait(self, predicate, seconds=5):
        deadline = time.monotonic() + seconds
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents(); time.sleep(.02)
        return predicate()

    def test_video_and_gif_play_under_live_sensor_layers(self):
        for name, writer in (("clip.mp4", write_video), ("loop.gif", write_gif)):
            with tempfile.TemporaryDirectory() as folder:
                page = self._page(folder)
                page.document.import_background(writer(Path(folder) / name)); self.app.processEvents()
                self.assertTrue(page.document.theme.background_media.startswith("media/"))
                self.assertTrue(self._wait(lambda: page._media_player is not None and page._media_player.serial > 5), name)
                page.preview_mode.setCurrentText("Live Sensors"); self.app.processEvents()
                self.assertTrue(self._wait(lambda: page.scene.media_frame is not None))
                target = QImage(640, 240, QImage.Format_ARGB32); painter = QPainter(target); page.scene.render(painter); painter.end()
                self.assertGreater(page.scene.media_frames_drawn, 0)
                self.assertIn(name.split(".")[-1].upper().replace("MP4", "VIDEO"), page.media_status.text())
                page.media_play.setChecked(True); self.assertEqual(page.media_play.text(), "Play")
                page.stop_media()   # release the decoder (and its file handle) before the temporary folder is removed

    def test_still_photo_stays_a_classic_background_image(self):
        with tempfile.TemporaryDirectory() as folder:
            page = self._page(folder); photo = Path(folder) / "photo.png"; Image.new("RGB", (900, 400), "navy").save(photo)
            page.document.import_background(photo)
            self.assertTrue(page.document.theme.background_asset.startswith("assets/")); self.assertEqual(page.document.theme.background_media, "")

    def test_missing_media_can_be_relinked_and_saving_still_works(self):
        with tempfile.TemporaryDirectory() as folder:
            page = self._page(folder); clip = write_video(Path(folder) / "clip.mp4")
            page.document.import_background(clip); page.document.save()
            stored = Path(folder) / "user" / page.document.theme.id / page.document.theme.background_media
            page.stop_media(); stored.unlink(); page.document.load(page.store.get(page.document.theme.id)); self.app.processEvents()
            self.assertEqual(page.document.missing_media, page.document.theme.background_media)
            self.assertTrue(page.media_relink.isVisibleTo(page))
            page.document.save()                                     # a missing file never blocks saving other edits
            page.document.relink_media(write_video(Path(folder) / "other.mp4")); page.document.save()
            self.assertEqual(page.document.missing_media, "")

    def test_autosave_and_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            page = self._page(folder); page.document.save()
            page.document.mutate(lambda theme: setattr(theme, "background_color", "#123456"))
            self.assertIsNotNone(page.document.autosave())
            theme_id = page.document.theme.id
            page.document.discard_changes(); page.document.load(page.store.get(theme_id))
            self.assertTrue(page.offer_recovery())
            self.assertEqual(page.document.theme.background_color, "#123456")
            page.document.save(); self.assertFalse(page.document.recovery_path.exists())

    def test_dragging_layers_restacks_them_as_one_undo_step(self):
        with tempfile.TemporaryDirectory() as folder:
            page = self._page(folder)
            for kind in ("text", "sensor_value", "progress_bar"): page.document.add_element(kind)
            page.refresh_document(); self.app.processEvents()
            ids = [page.layers.item(index).data(0x0100) for index in range(page.layers.count())]   # Qt.UserRole
            item = page.layers.takeItem(page.layers.count() - 1); page.layers.insertItem(0, item)  # bottom layer -> front
            page.layers_reordered(); self.app.processEvents()
            front = max(page.document.theme.elements, key=lambda element: element.z_index)
            self.assertEqual(front.id, ids[-1])
            page.document.undo()
            self.assertEqual(max(page.document.theme.elements, key=lambda element: element.z_index).id, ids[0])

    def test_new_project_from_media_and_component_library(self):
        with tempfile.TemporaryDirectory() as folder:
            page = self._page(folder)
            self.assertTrue(page.new_project_from_media(write_video(Path(folder) / "night_drive.mp4"), "0416:5408"))
            theme = page.document.theme
            self.assertEqual(theme.name, "Night Drive"); self.assertEqual(theme.canvas.preset, "0416:5408")
            self.assertTrue(theme.background_media.startswith("media/"))
            bindings = {element.sensor_binding for element in theme.elements}
            self.assertTrue({"cpu.temperature", "gpu.temperature", "cpu.usage", "game.fps"} <= bindings)
            self.assertGreater(len({element.group_id for element in theme.elements}), 3)
            before = len(theme.elements)
            page.components.setCurrentRow(next(i for i in range(page.components.count()) if page.components.item(i).data(0x0100) == "cpu-ring"))
            created = page.add_selected_component()
            self.assertEqual(len(page.document.theme.elements), before + len(created)); self.assertTrue(created)
            page.document.undo(); self.assertEqual(len(page.document.theme.elements), before)
            page.document.save(); reopened = page.store.get(theme.id).theme
            self.assertEqual(reopened.background_media, theme.background_media); self.assertEqual(len(reopened.elements), before)

    def test_live_preview_graphs_use_real_samples_like_the_lcd_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            page = self._page(folder)
            page.document.mutate(lambda theme: theme.elements.append(ThemeElement("g", "Graph", "line_graph", 0, 0, 300, 100, sensor_binding="cpu.temperature", history_duration=60)))
            page.preview_mode.setCurrentText("Live Sensors")
            before = len(page.scene.history.get("cpu.temperature", ()))   # switching to Live already took one sample
            page.refresh_live_values(); page.refresh_live_values()
            samples = page.scene.history["cpu.temperature"]
            self.assertEqual(len(samples), before + 2)
            self.assertEqual({value for _time, value in samples}, {61.0})
            self.assertNotIn("cpu.usage", page.scene.history)            # no canned sample curves in live mode
            page.preview_mode.setCurrentText("Sample Data"); self.assertIn("cpu.usage", page.scene.history)

    def test_hidden_editor_stops_decoding(self):
        with tempfile.TemporaryDirectory() as folder:
            page = self._page(folder); page.document.import_background(write_video(Path(folder) / "clip.mp4"))
            self.assertTrue(self._wait(lambda: page._media_player is not None))
            player = page._media_player; page.hide(); self.app.processEvents()
            self.assertIsNone(page._media_player); self.assertEqual(player.active_workers, 0)


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class MediaOutputRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_applying_a_video_theme_plays_the_media_with_the_sensor_overlay(self):
        from thermalright_lcd.gui import MainWindow
        from thermalright_lcd.device_connection import DisabledHardwareSender
        from thermalright_lcd.output_mode import OutputMode
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "theme"; (root / "media").mkdir(parents=True); clip = write_video(root / "media" / "clip.mp4")
            theme = media_theme(); theme.canvas = ThemeCanvas(1280, 480, "0416:5302")
            with patch.dict(os.environ, {"LOCALAPPDATA": folder}), patch("thermalright_lcd.gui.build_gui_sender", side_effect=lambda _: DisabledHardwareSender()):
                window = MainWindow(); window.show(); self.app.processEvents()
                try:
                    card = window.card_by_id["0416:5302"]
                    card.zoom_box.setValue(2.0)
                    window.apply_sensor_theme(theme, root, ("0416:5302",), 5)
                    self.assertEqual(card.path, clip)
                    self.assertEqual(card.output_ownership.lease().mode, OutputMode.MEDIA_WITH_SENSOR_OVERLAY)
                    self.assertEqual(card.mode.currentText(), "Fill"); self.assertEqual(card.zoom_box.value(), 1.0)
                    self.assertIsNotNone(card._sensor_overlay)
                    self.assertEqual(card._sensor_overlay.image.getpixel((1200, 400))[3], 0)   # video visible through the overlay
                finally:
                    window.shutdown(); window.deleteLater(); self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
