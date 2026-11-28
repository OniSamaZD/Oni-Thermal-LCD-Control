"""ONI Sensor Studio 2 (second LCD theme engine): model, renderer, package, store, runtime and editor."""
import json
import os
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from thermalright_lcd.sensor_theme import ResolvedSensor
from thermalright_lcd.sensor_theme_runtime import SensorThemeOutputRuntime
from thermalright_lcd.studio2 import demo, model
from thermalright_lcd.studio2.package import PackageError, export_package, import_package, read_package
from thermalright_lcd.studio2.render import Studio2Renderer
from thermalright_lcd.studio2.store import Studio2Store

APP = QApplication.instance() or QApplication([])
VALUES = {b: ResolvedSensor(b, v, "", b, True) for b, v in {"cpu.usage": 37.0, "gpu.usage": 81.0, "cpu.temperature": 58.0,
                                                          "gpu.temperature": 66.0, "memory.usage": 49.0}.items()}


def demo_in_store(store, display="0416:5408"):
    doc = demo.demo_document(display); folder = store.folder(doc["id"]); (folder / "assets").mkdir(parents=True, exist_ok=True)
    demo.demo_art(display).save(str(folder / "assets" / "oni-chan-night.png"))
    return store.save(doc)


class ModelTests(unittest.TestCase):
    def test_normalize_drops_unknown_and_clamps(self):
        doc = model.normalize_document({"display": "nope", "rotation": 45, "layers": [
            {"type": "evil"}, {"type": "text", "x": 1e12, "opacity": 7, "color": "red", "font": 5, "animation": "explode", "extra": 1},
            {"type": "image", "asset": "../../windows/system32/x.png"}, {"type": "sensor", "binding": "not.a.sensor"}]})
        self.assertEqual(doc["display"], "0416:5408"); self.assertEqual(doc["rotation"], 0); self.assertEqual(len(doc["layers"]), 3)
        text, image, sensor = doc["layers"]
        self.assertEqual(text["x"], 2 * 1920); self.assertEqual(text["opacity"], 1.0); self.assertEqual(text["color"], "#ffffff")
        self.assertEqual(text["animation"], "none"); self.assertNotIn("extra", text); self.assertEqual(image["asset"], "")
        self.assertEqual(sensor["binding"], "cpu.temperature")

    def test_every_layer_type_has_defaults_and_unique_ids(self):
        layers = [model.new_layer(kind, (1920, 462)) for kind in model.LAYER_TYPES] * 2
        doc = model.normalize_document({"layers": layers})
        self.assertEqual(len({layer["id"] for layer in doc["layers"]}), len(doc["layers"]))

    def test_theme_protocol(self):
        theme = model.Studio2Theme(demo.demo_document())
        self.assertTrue(theme.id.startswith("studio2:")); self.assertIn("cpu.usage", theme.bindings())
        self.assertTrue(theme.has_time()); self.assertTrue(theme.has_animation()); self.assertEqual(theme.history_durations(), {"cpu.usage": 60.0})


class RenderTests(unittest.TestCase):
    def test_both_panels_all_rotations(self):
        with tempfile.TemporaryDirectory() as d:
            store = Studio2Store(Path(d))
            for display, size in model.CANVAS.items():
                doc = demo_in_store(store, display)
                for rotation in model.ROTATIONS:
                    doc["rotation"] = rotation; theme = model.Studio2Theme(doc); renderer = Studio2Renderer()
                    image = renderer.render(theme, VALUES, history={"cpu.usage": [(0, 10.0), (30, 90.0), (60, 40.0)]},
                                            asset_root=store.folder(doc["id"]), output_size=size, now=datetime(2026, 11, 16, 12, 0))
                    self.assertEqual(image.size, size); self.assertEqual(image.mode, "RGB")
                    self.assertGreater(len(set(image.resize((64, 16)).tobytes()[i:i + 3] for i in range(0, 64 * 16 * 3, 3))), 50)

    def test_missing_sensor_and_missing_asset_do_not_fail(self):
        doc = model.new_document(); doc["layers"] = [model.new_layer("sensor", (1920, 462)), model.new_layer("image", (1920, 462), asset="assets/missing.png")]
        doc["background"].update(kind="image", asset="assets/missing.png")
        image = Studio2Renderer().render(model.Studio2Theme(doc), {}, asset_root=Path(tempfile.gettempdir()))
        self.assertEqual(image.size, (1920, 462))

    def test_transparent_overlay_and_cache(self):
        doc = demo.demo_document(); renderer = Studio2Renderer(); theme = model.Studio2Theme(doc)
        first = renderer.render(theme, VALUES, transparent_background=True, now=datetime(2026, 1, 1, 10, 0, 0))
        self.assertEqual(first.mode, "RGBA"); self.assertEqual(first.getpixel((1919, 0))[3], 0)
        misses = renderer.layer_misses; renderer.render(theme, VALUES, transparent_background=True, now=datetime(2026, 1, 1, 10, 0, 0))
        self.assertLessEqual(renderer.layer_misses - misses, 1)   # only the graph (never cached) is redrawn

    def test_frame_time_budget(self):
        import time
        with tempfile.TemporaryDirectory() as d:
            store = Studio2Store(Path(d)); doc = demo_in_store(store); theme = model.Studio2Theme(doc); renderer = Studio2Renderer()
            renderer.render(theme, VALUES, asset_root=store.folder(doc["id"]))
            start = time.perf_counter()
            for i in range(20):
                renderer.render(theme, VALUES, asset_root=store.folder(doc["id"]), now=datetime(2026, 1, 1, 10, 0, i))
            self.assertLess((time.perf_counter() - start) / 20, 0.060)   # well inside a 10 FPS frame on any recent CPU


class PackageTests(unittest.TestCase):
    def test_export_import_roundtrip_is_identical(self):
        with tempfile.TemporaryDirectory() as d:
            store = Studio2Store(Path(d) / "lib"); doc = demo_in_store(store)
            package = export_package(doc, store.folder(doc["id"]), Path(d) / "theme")
            self.assertEqual(package.suffix, ".oni2")
            imported = import_package(package, store)
            self.assertNotEqual(imported["id"], doc["id"])
            a, b = dict(doc), dict(imported); a.pop("id"); b.pop("id"); self.assertEqual(a, b)
            self.assertEqual((store.folder(doc["id"]) / "assets/oni-chan-night.png").read_bytes(), (store.folder(imported["id"]) / "assets/oni-chan-night.png").read_bytes())
            r1 = Studio2Renderer().render(model.Studio2Theme(doc), VALUES, asset_root=store.folder(doc["id"]), now=datetime(2026, 1, 1))
            r2 = Studio2Renderer().render(model.Studio2Theme(imported), VALUES, asset_root=store.folder(imported["id"]), now=datetime(2026, 1, 1))
            self.assertEqual(r1.tobytes(), r2.tobytes())

    def _zip(self, d, entries):
        path = Path(d) / "x.oni2"
        with zipfile.ZipFile(path, "w") as zf:
            for name, data in entries.items():
                zf.writestr(name, data)
        return path

    def test_rejects_unsafe_and_broken_packages(self):
        good_doc = model.new_document(); good_doc["background"].update(kind="image", asset="assets/a.png")
        manifest = json.dumps({"format": model.FORMAT, "schema": 1, "document": good_doc})
        with tempfile.TemporaryDirectory() as d:
            for entries in ({"../evil.txt": "x", "manifest.json": manifest}, {"manifest.json": "{not json"},
                            {"manifest.json": json.dumps({"format": "other"})}, {"manifest.json": manifest},
                            {"manifest.json": json.dumps({"format": model.FORMAT, "schema": 99, "document": good_doc})}):
                with self.assertRaises(PackageError):
                    read_package(self._zip(d, entries))
            with self.assertRaises(PackageError):
                read_package(Path(d) / "missing.oni2")
            Path(d, "plain.oni2").write_text("hello")
            with self.assertRaises(PackageError):
                read_package(Path(d) / "plain.oni2")

    def test_export_refuses_missing_assets(self):
        doc = model.new_document(); doc["background"].update(kind="image", asset="assets/gone.png")
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(PackageError):
                export_package(doc, Path(d), Path(d) / "x.oni2")
            self.assertFalse((Path(d) / "x.oni2").exists())


class StoreAndRuntimeTests(unittest.TestCase):
    def test_store_save_load_unused_assets_removed(self):
        with tempfile.TemporaryDirectory() as d:
            store = Studio2Store(Path(d)); doc = demo_in_store(store); (store.folder(doc["id"]) / "assets" / "stale.png").write_bytes(b"x")
            store.save(doc); self.assertFalse((store.folder(doc["id"]) / "assets" / "stale.png").exists())
            self.assertEqual(store.load(doc["id"]), doc); self.assertEqual([x["id"] for x in store.list()], [doc["id"]])
            theme, root = store.theme("studio2:" + doc["id"]); self.assertEqual(root, store.folder(doc["id"]))
            store.delete(doc["id"]); self.assertEqual(store.list(), [])
            with self.assertRaises(ValueError):
                store.folder("../x")

    def test_runtime_drives_studio2_document(self):
        with tempfile.TemporaryDirectory() as d:
            store = Studio2Store(Path(d)); doc = demo_in_store(store, "0416:5302"); runtime = SensorThemeOutputRuntime(clock=lambda: 100.0)
            state = runtime.apply("0416:5302", model.Studio2Theme(doc), asset_root=store.folder(doc["id"]), fps=10)
            self.assertTrue(runtime.needs_updates("0416:5302")); self.assertEqual(set(state.history), set(model.Studio2Theme(doc).history_durations()))
            image = runtime.render_due("0416:5302", VALUES, monotonic_now=100.0)
            self.assertIsNotNone(image); self.assertEqual(image.size, (1280, 480)); self.assertEqual(state.render_count, 1)
            self.assertIsNone(runtime.render_due("0416:5302", VALUES, monotonic_now=100.01))   # not due yet
            self.assertIsNotNone(runtime.render_due("0416:5302", VALUES, monotonic_now=100.2))
            diag = runtime.diagnostics()["0416:5302"]; self.assertEqual(diag["element_count"], len(doc["layers"])); self.assertEqual(diag["renderer"]["engine"], "studio2")
            overlay = runtime.apply("0416:5302", model.Studio2Theme(doc), asset_root=store.folder(doc["id"]), fps=10, output_mode="media_with_sensor_overlay", overlay_opacity=0.5)
            image = runtime.render_due("0416:5302", VALUES, monotonic_now=200.0); self.assertEqual(image.mode, "RGBA")


class EditorTests(unittest.TestCase):
    def test_add_palette_shows_every_widget_visually(self):
        from thermalright_lcd.studio2.editor import PALETTE, palette_preview
        kinds = {kind for _label, kind, _o in PALETTE}
        self.assertTrue({"ring", "gauge", "graph", "bar", "sensor", "duo"} <= kinds)
        for label, kind, overrides in PALETTE:
            tile = palette_preview(kind, overrides)
            colours = {tile.pixel(x, y) for x in range(0, tile.width(), 7) for y in range(0, tile.height(), 7)}
            self.assertGreater(len(colours), 2, label)   # a real miniature, not an empty tile

    def test_edit_undo_export_import_cycle(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from thermalright_lcd.studio2.editor import Studio2EditorPage
        with tempfile.TemporaryDirectory() as d:
            editor = Studio2EditorPage(None, Studio2Store(Path(d) / "lib"), live_value_provider=lambda: VALUES); editor.resize(1600, 800); editor.show(); APP.processEvents()
            editor.create_demo(); editor._render_now(); self.assertEqual(len(editor.doc["layers"]), 10)
            self.assertIn("gauge", {layer["type"] for layer in editor.doc["layers"]}); self.assertFalse(editor.dirty)
            ring = editor.doc["layers"][3]; editor.select_layer(ring["id"]); canvas = editor.canvas; canvas._layout()
            start = canvas.view_rect(canvas.layer_rect(ring)).center().toPoint(); delta = QPoint(int(100 * canvas.scale), 0)
            QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, start); QTest.mouseMove(canvas, start + delta); QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, start + delta)
            self.assertTrue(editor.dirty); moved = editor.selected_layer()["x"]; self.assertNotEqual(moved, 396)
            editor.undo(); self.assertEqual(editor.selected_layer()["x"], 396); editor.redo(); self.assertEqual(editor.selected_layer()["x"], moved)
            for kind in model.LAYER_TYPES:
                if kind != "image":
                    editor.add_layer(kind)
            editor.duplicate_layer(); editor.move_layer(-1); editor.delete_layer()
            editor.save(); self.assertFalse(editor.dirty)
            out = editor.export_file(Path(d) / "mine.oni2"); self.assertTrue(out.is_file())
            saved = dict(editor.doc); self.assertTrue(editor.import_file(out)); editor._render_now()
            a, b = dict(saved), dict(editor.doc); a.pop("id"); b.pop("id"); self.assertEqual(a, b)
            self.assertNotIn("error", editor.status.text().lower())
            editor.close()


if __name__ == "__main__":
    unittest.main()
