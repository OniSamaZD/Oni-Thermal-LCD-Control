from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import threading
import unittest

from PIL import Image, ImageChops

from thermalright_lcd.premium_theme_factory import FactoryValidator, ManifestError, PremiumThemeManifest
from thermalright_lcd.premium_theme_factory.fixtures import msi_m2_manifest
from thermalright_lcd.premium_theme_factory.qa import default_msi_asset_roots, main, run_qa
from thermalright_lcd.premium_theme_factory.visual import compare_images, debug_overlay, thumbnail_simulation, update_golden


ROOT = Path(__file__).resolve().parents[1]


class FactoryQaRunnerTests(unittest.TestCase):
    def test_runner_validates_each_targets_asset_root(self):
        with tempfile.TemporaryDirectory() as folder:
            roots = default_msi_asset_roots(ROOT)
            roots["0416:5302"] = Path(folder)
            report = run_qa(msi_m2_manifest(), Path(folder) / "qa", asset_roots=roots)
            failures = [
                finding
                for target in report["targets"]
                for finding in target["findings"]
                if finding["reason"] == "MISSING_ASSET"
            ]
            self.assertTrue(failures)
            self.assertTrue(all(item["target"] == "0416:5302" for item in failures))

    def test_runner_writes_deterministic_png_json_markdown_and_comparisons(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "qa"
            report = run_qa(msi_m2_manifest(), output, asset_roots=default_msi_asset_roots(ROOT), compare_production=True)
            self.assertEqual(report["summary"]["total_fail"], 0)
            self.assertTrue((output / "qa-report.json").is_file())
            self.assertTrue((output / "qa-report.md").is_file())
            loaded = json.loads((output / "qa-report.json").read_text(encoding="utf-8"))
            self.assertEqual(loaded["theme_id"], "factory-msi-m2-conformance")
            self.assertEqual(len(loaded["targets"]), 8)
            for suffix, size in (("1920x462", (1920, 462)), ("1280x480", (1280, 480))):
                directory = output / f"factory-msi-m2-conformance-{suffix}"
                for dataset in ("normal", "worst_case", "missing", "long"):
                    path = directory / f"{dataset}.png"; self.assertTrue(path.is_file())
                    with Image.open(path) as image: self.assertEqual(image.size, size)
                for name in ("debug.png", "thumbnail-360x120.png", "thumbnail-210x54.png", "comparison-factory.png", "comparison-production.png", "comparison-difference.png"):
                    self.assertTrue((directory / name).is_file(), name)
            self.assertEqual(report["runtime_safety"], {"threads_created": 0, "timers_created": 0, "history_created": 0})

    def test_cli_returns_nonzero_on_required_layout_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); raw = msi_m2_manifest().to_dict()
            raw["targets"]["0416:5408"]["regions"]["cpu"]["width"] = 40
            manifest_path = root / "broken.json"; manifest_path.write_text(json.dumps(raw), encoding="utf-8")
            code = main(["--manifest", str(manifest_path), "--output", str(root / "out")])
            self.assertEqual(code, 1)
            report = json.loads((root / "out" / "qa-report.json").read_text(encoding="utf-8"))
            self.assertGreater(report["summary"]["total_fail"], 0)

    def test_report_contains_required_typography_geometry_and_timings(self):
        with tempfile.TemporaryDirectory() as folder:
            report = run_qa(msi_m2_manifest(), Path(folder), asset_roots=default_msi_asset_roots(ROOT))
            record = report["targets"][0]; row = record["typography"][0]
            self.assertTrue({"component", "widget", "typography_result", "resolved_font_size", "bounding_rectangle", "safe_zone_result", "collision_result"}.issubset(row))
            self.assertTrue({"manifest_parse_ms", "compile_ms", "validation_ms", "native_render_total_ms", "full_run_ms"}.issubset(report["timings"]))
            self.assertGreater(report["memory"]["peak_bytes"], 0)


class FactoryAdversarialTests(unittest.TestCase):
    def finding_reasons(self, raw):
        return {item.reason for item in FactoryValidator().validate(PremiumThemeManifest.from_dict(raw)).findings}

    def test_too_narrow_cpu_panel_and_worst_values_never_silently_pass(self):
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5302"]["regions"]["cpu"]["width"] = 38
        report = FactoryValidator().validate(PremiumThemeManifest.from_dict(raw))
        self.assertTrue(any(item.dataset == "WORST_CASE" and item.reason in {"TOO_SMALL", "CLIPPED"} for item in report.findings))
        self.assertFalse(report.passed)

    def test_overlapping_exclusive_cpu_gpu_regions_fail(self):
        raw = msi_m2_manifest().to_dict(); target = raw["targets"]["0416:5408"]
        target["regions"]["gpu"] = deepcopy(target["regions"]["cpu"])
        target["components"][0]["options"]["exclusive"] = True; target["components"][1]["options"]["exclusive"] = True
        self.assertIn("COMPONENT_COLLISION", self.finding_reasons(raw))

    def test_outside_canvas_duplicate_invalid_binding_path_canvas_and_count_are_rejected(self):
        cases = []
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5408"]["regions"]["cpu"]["x"] = 1900; cases.append((raw, ManifestError))
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5408"]["components"].append(deepcopy(raw["targets"]["0416:5408"]["components"][0])); cases.append((raw, ManifestError))
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5408"]["artwork"] = "../../escape.png"; cases.append((raw, ManifestError))
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5408"]["width"] = 9000; cases.append((raw, ManifestError))
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5408"]["components"] = [dict(deepcopy(raw["targets"]["0416:5408"]["components"][0]), id=f"cpu-{i}") for i in range(257)]; cases.append((raw, ManifestError))
        for raw, error in cases:
            with self.subTest(case=len(cases)):
                with self.assertRaises(error): PremiumThemeManifest.from_dict(raw)
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5408"]["components"][0]["bindings"]["clock"] = "invalid.binding"
        self.assertIn("INVALID_BINDING", self.finding_reasons(raw))

    def test_good_worst_missing_and_long_policies_are_explicit(self):
        manifest = msi_m2_manifest(); report = FactoryValidator().validate(manifest)
        self.assertTrue(report.passed)
        self.assertEqual(manifest.metadata["hardware_name_policy"], "disabled")
        for target in ("0416:5408", "0416:5302"):
            for dataset in ("WORST_CASE", "MISSING", "LONG"):
                self.assertTrue(any(item.target == target and item.dataset == dataset and item.severity.value == "PASS" for item in report.findings))

    def test_forbidden_and_protected_regions_fail(self):
        raw = msi_m2_manifest().to_dict(); zones = raw["targets"]["0416:5408"]["safe_zones"]
        zones["forbidden"] = {"kind": "forbidden_text", "x": 140, "y": 52, "width": 475, "height": 69}
        zones["protected"] = {"kind": "protected_border", "x": 130, "y": 42, "width": 10, "height": 90, "spacing": 12}
        reasons = self.finding_reasons(raw)
        self.assertIn("FORBIDDEN_INTERSECTION", reasons); self.assertIn("PROTECTED_BORDER_VIOLATION", reasons)


class FactoryMaskTests(unittest.TestCase):
    def test_mask_intersection_warns_and_fails_by_ratio(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); (root / "assets").mkdir()
            Image.new("RGB", (1920, 462), "black").save(root / "assets" / "background.webp")
            Image.new("RGB", (1280, 480), "black").save(root / "assets" / "background-686.webp")
            mask = Image.new("L", (1920, 462), 0)
            for x in range(140, 380):
                for y in range(52, 121): mask.putpixel((x, y), 255)
            mask.save(root / "assets" / "mask.png")
            raw = msi_m2_manifest().to_dict(); target = raw["targets"]["0416:5408"]
            target["safe_zones"]["mask-zone"] = {"kind": "subject_protection", "x": 0, "y": 0, "width": 1920, "height": 462, "mask": "assets/mask.png", "warn_threshold": 0.1, "fail_threshold": 0.4}
            manifest = PremiumThemeManifest.from_dict(raw)
            report = FactoryValidator().validate(manifest, asset_root=root)
            matches = [item for item in report.findings if item.reason == "MASK_INTERSECTION"]
            self.assertTrue(matches)
            self.assertTrue(any(item.severity.value == "FAIL" and item.details["protected_intersection"] > .4 for item in matches))


class FactoryGoldenTests(unittest.TestCase):
    def test_golden_never_updates_without_explicit_flag_and_detects_change(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); actual = root / "actual.png"; golden = root / "golden.png"
            Image.new("RGB", (100, 40), "black").save(actual)
            self.assertFalse(update_golden(actual, golden, enabled=False)); self.assertFalse(golden.exists())
            self.assertTrue(update_golden(actual, golden, enabled=True)); self.assertTrue(golden.exists())
            with Image.open(actual) as left, Image.open(golden) as right: self.assertTrue(compare_images(left, right).passed)
            Image.new("RGB", (100, 40), "white").save(actual)
            with Image.open(actual) as left, Image.open(golden) as right: self.assertFalse(compare_images(left, right).passed)

    def test_runner_missing_golden_fails_then_explicit_update_and_read_only_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); output = root / "out"; golden = root / "golden"
            first = run_qa(msi_m2_manifest(), output, asset_roots=default_msi_asset_roots(ROOT), golden_directory=golden)
            self.assertEqual(first["summary"]["total_fail"], 8); self.assertFalse(golden.exists())
            updated = run_qa(msi_m2_manifest(), output, asset_roots=default_msi_asset_roots(ROOT), golden_directory=golden, update_goldens=True)
            self.assertTrue(all(item["status"] == "UPDATED" for item in updated["golden"]))
            final = run_qa(msi_m2_manifest(), output, asset_roots=default_msi_asset_roots(ROOT), golden_directory=golden)
            self.assertEqual(final["summary"]["total_fail"], 0)
            self.assertTrue(all(item["status"] == "PASS" for item in final["golden"]))


class FactoryVisualToolTests(unittest.TestCase):
    def test_debug_overlay_is_explicit_and_thumbnail_reports_effective_text(self):
        manifest = msi_m2_manifest(); target = manifest.target("0416:5408")
        base = Image.new("RGB", (1920, 462), "black")
        debug = debug_overlay(base, manifest, target, {"cpu.temperature": __import__("thermalright_lcd.premium_theme_factory.layout", fromlist=["Box"]).Box(140, 70, 80, 30)})
        self.assertIsNotNone(ImageChops.difference(base.convert("RGBA"), debug).getbbox())
        thumb, metrics = thumbnail_simulation(base, (360, 120), [36, 24, 14])
        self.assertEqual(thumb.size, (360, 120)); self.assertLess(metrics["minimum_effective_text_height"], 4)
        debug.close(); thumb.close(); base.close()

    def test_factory_vs_production_comparison_is_informational_and_native(self):
        with tempfile.TemporaryDirectory() as folder:
            report = run_qa(msi_m2_manifest(), Path(folder), asset_roots=default_msi_asset_roots(ROOT), compare_production=True)
            self.assertEqual(len(report["production_comparison"]), 2)
            self.assertTrue(all(item["native_canvas_match"] and item["artwork_match"] for item in report["production_comparison"]))
            self.assertTrue(all(len(item["required_bindings_preserved"]) >= 9 for item in report["production_comparison"]))

    def test_repeated_validation_does_not_create_threads(self):
        before = {thread.ident for thread in threading.enumerate()}; validator = FactoryValidator(); manifest = msi_m2_manifest()
        for _ in range(50): self.assertTrue(validator.validate(manifest).passed)
        after = {thread.ident for thread in threading.enumerate()}
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
