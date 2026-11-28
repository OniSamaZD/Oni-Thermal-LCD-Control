from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import time
import unittest

from thermalright_lcd.premium_theme_factory import (
    FactoryCompiler, FactoryValidator, FitStatus, ManifestError, PremiumThemeManifest,
    Region, TypographyEngine, TypographyToken,
)
from thermalright_lcd.premium_theme_factory.fixtures import msi_m2_manifest
from thermalright_lcd.premium_theme_factory.layout import Box, Column, Row, Stack, resolve_region
from thermalright_lcd.sensor_theme import SensorTheme
from thermalright_lcd.sensor_theme_presets import BUILTIN_SENSOR_THEMES


ROOT = Path(__file__).resolve().parents[1]


class PremiumThemeFactoryManifestTests(unittest.TestCase):
    def test_manifest_v2_round_trip_is_data_only_and_deterministic(self):
        manifest = msi_m2_manifest()
        raw = manifest.to_dict()
        reparsed = PremiumThemeManifest.from_dict(json.loads(json.dumps(raw)))
        self.assertEqual(reparsed.to_dict(), raw)
        self.assertEqual(reparsed.schema_version, 2)
        self.assertEqual({target.id for target in reparsed.targets}, {"0416:5408", "0416:5302"})

    def test_manifest_rejects_unknown_fields_and_executable_values(self):
        raw = msi_m2_manifest().to_dict(); raw["callback"] = "os.system"
        with self.assertRaises(ManifestError): PremiumThemeManifest.from_dict(raw)
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5408"]["components"][0]["options"] = {"callback": object()}
        with self.assertRaises(ManifestError): PremiumThemeManifest.from_dict(raw)

    def test_manifest_rejects_bad_dimensions_types_and_paths(self):
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5408"]["width"] = 100_000
        with self.assertRaises(ManifestError): PremiumThemeManifest.from_dict(raw)
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5408"]["artwork"] = "../secret.png"
        with self.assertRaises(ManifestError): PremiumThemeManifest.from_dict(raw)
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5408"]["components"][0]["type"] = "PYTHON_CALLBACK"
        with self.assertRaises(ManifestError): PremiumThemeManifest.from_dict(raw)
        raw = msi_m2_manifest().to_dict(); raw["typography"]["label"]["font_file"] = "../font.ttf"
        with self.assertRaises(ManifestError): PremiumThemeManifest.from_dict(raw)
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5408"]["safe_zones"]["telemetry"]["mask"] = "../../mask.png"
        with self.assertRaises(ManifestError): PremiumThemeManifest.from_dict(raw)

    def test_targets_resolve_independent_native_compositions(self):
        manifest = msi_m2_manifest()
        wide, compact = manifest.target("0416:5408"), manifest.target("0416:5302")
        self.assertEqual((wide.width, wide.height), (1920, 462))
        self.assertEqual((compact.width, compact.height), (1280, 480))
        self.assertNotEqual([(r.id, r.x, r.y, r.width, r.height) for r in wide.regions],
                            [(r.id, r.x, r.y, r.width, r.height) for r in compact.regions])


class PremiumThemeFactoryLayoutTests(unittest.TestCase):
    def test_pixel_and_normalized_regions_resolve(self):
        self.assertEqual(resolve_region(Region("pixel", 10, 20, 100, 50), (1000, 500)), Box(10, 20, 100, 50))
        self.assertEqual(resolve_region(Region("normal", .1, .2, .5, .4, "normalized"), (1000, 500)), Box(100, 100, 500, 200))

    def test_row_column_and_stack_are_bounded(self):
        parent = Box(10, 20, 300, 180)
        row, column, stack = Row(parent, 3, gap=10, padding=10), Column(parent, 3, gap=10, padding=10), Stack(parent, 2, padding=10)
        self.assertTrue(all(parent.contains(item) for item in (*row, *column, *stack)))
        self.assertFalse(row[0].intersects(row[1])); self.assertFalse(column[0].intersects(column[1]))
        self.assertEqual(stack[0], stack[1])

    def test_invalid_layout_is_rejected(self):
        with self.assertRaises(ManifestError): Row(Box(0, 0, 10, 10), 3, gap=8)
        with self.assertRaises(ManifestError): resolve_region(Region("bad", .9, 0, .2, 1, "normalized"), (100, 100))


class PremiumThemeFactoryTypographyTests(unittest.TestCase):
    def setUp(self): self.engine = TypographyEngine()

    def test_fit_readable_too_small_and_clipped_states(self):
        token = TypographyToken("value", preferred_size=30, minimum_size=14, maximum_size=32)
        self.assertIn(self.engine.fit("64.2°C", Box(0, 0, 180, 50), token).status, {FitStatus.FITS, FitStatus.READABLE})
        too_small = self.engine.fit("99,999 MHz", Box(0, 0, 65, 22), token)
        self.assertEqual(too_small.status, FitStatus.TOO_SMALL)
        clipped = self.engine.fit("NVIDIA GeForce RTX 5090 Professional Graphics Adapter", Box(0, 0, 8, 8), token)
        self.assertEqual(clipped.status, FitStatus.CLIPPED)

    def test_minimum_readable_size_is_never_reported_as_fit(self):
        token = TypographyToken("strict", preferred_size=32, minimum_size=18, maximum_size=40)
        result = self.engine.fit("999.9°C", Box(0, 0, 50, 20), token)
        self.assertNotIn(result.status, {FitStatus.FITS, FitStatus.READABLE})


class PremiumThemeFactoryCompilerTests(unittest.TestCase):
    def test_semantic_components_expand_with_children_inside_parent(self):
        manifest = msi_m2_manifest(); compiler = FactoryCompiler()
        for target in manifest.targets:
            theme = compiler.compile(manifest, target.id)
            regions = {region.id: resolve_region(region, (target.width, target.height)) for region in target.regions}
            provenance = theme.metadata["factory"]["provenance"]
            self.assertEqual((theme.canvas.width, theme.canvas.height), (target.width, target.height))
            for element in theme.elements:
                self.assertTrue(regions[provenance[element.id]["region"]].contains(Box(element.x, element.y, element.width, element.height)), element.id)
            ids = {item.id for item in theme.elements}
            for required in {"cpu.temperature", "cpu.usage", "cpu.clock", "gpu.temperature", "gpu.usage", "gpu.clock", "ram.usage", "ram.capacity", "vram.usage", "vram.capacity", "fps.value", "clock.value", "date.value", "history.cpu", "history.gpu"}:
                self.assertIn(required, ids)

    def test_compilation_is_deterministic(self):
        manifest = msi_m2_manifest(); compiler = FactoryCompiler()
        for target in manifest.targets:
            first = compiler.compile(manifest, target.id).to_dict()
            second = compiler.compile(PremiumThemeManifest.from_dict(manifest.to_dict()), target.id).to_dict()
            self.assertEqual(first, second)

    def test_missing_region_token_and_binding_fail_closed(self):
        for mutation in ("region", "token", "binding"):
            raw = msi_m2_manifest().to_dict(); component = raw["targets"]["0416:5408"]["components"][0]
            if mutation == "region": component["region"] = "absent"
            elif mutation == "token": component["typography"]["label"] = "absent"
            else:
                component["type"] = "SENSOR_VALUE"; component["bindings"] = {}; component["typography"] = {"default": "value"}
            manifest = PremiumThemeManifest.from_dict(raw)
            with self.assertRaises(ManifestError): FactoryCompiler().compile(manifest, "0416:5408")


class PremiumThemeFactoryValidatorTests(unittest.TestCase):
    def test_msi_fixture_all_datasets_and_targets_pass(self):
        report = FactoryValidator().validate(msi_m2_manifest())
        failures = [item for item in report.findings if item.severity.value == "FAIL"]
        self.assertEqual(failures, [], failures)
        for target in ("0416:5408", "0416:5302"):
            for dataset in ("NORMAL", "WORST_CASE", "MISSING", "LONG"):
                self.assertTrue(any(item.target == target and item.dataset == dataset and item.severity.value == "PASS" for item in report.findings))

    def test_validator_reports_collision(self):
        raw = msi_m2_manifest().to_dict()
        raw["targets"]["0416:5408"]["regions"]["vram"] = deepcopy(raw["targets"]["0416:5408"]["regions"]["ram"])
        report = FactoryValidator().validate(PremiumThemeManifest.from_dict(raw))
        self.assertTrue(any(item.reason == "COLLISION" for item in report.findings))

    def test_validator_reports_forbidden_zone_and_protected_border(self):
        raw = msi_m2_manifest().to_dict(); target = raw["targets"]["0416:5408"]
        target["safe_zones"]["forbidden"] = {"kind": "forbidden_text", "x": 140, "y": 52, "width": 475, "height": 69}
        target["safe_zones"]["border-cpu"] = {"kind": "protected_border", "x": 140, "y": 52, "width": 20, "height": 69}
        report = FactoryValidator().validate(PremiumThemeManifest.from_dict(raw))
        reasons = {item.reason for item in report.findings}
        self.assertIn("FORBIDDEN_INTERSECTION", reasons); self.assertIn("PROTECTED_BORDER_VIOLATION", reasons)

    def test_validator_reports_too_small_or_clipped_worst_case(self):
        raw = msi_m2_manifest().to_dict(); raw["targets"]["0416:5408"]["regions"]["fps"]["width"] = 40
        manifest = PremiumThemeManifest.from_dict(raw); report = FactoryValidator().validate(manifest)
        self.assertTrue(any(item.dataset == "WORST_CASE" and item.reason in {"TOO_SMALL", "CLIPPED"} for item in report.findings))

    def test_validator_reports_missing_asset_invalid_binding_and_exclusive_collision(self):
        raw = msi_m2_manifest().to_dict(); target = raw["targets"]["0416:5408"]
        target["components"][0]["bindings"]["temperature"] = "not.a.real.binding"
        target["components"][3]["region"] = "history"
        target["components"][2]["options"]["exclusive"] = True
        target["components"][3]["options"]["exclusive"] = True
        report = FactoryValidator().validate(PremiumThemeManifest.from_dict(raw), asset_root=ROOT / "does-not-exist")
        reasons = {item.reason for item in report.findings}
        self.assertTrue({"MISSING_ASSET", "INVALID_BINDING", "COMPONENT_COLLISION"}.issubset(reasons))


class PremiumThemeFactoryMsiConformanceTests(unittest.TestCase):
    def test_fixture_expresses_production_semantics_without_replacing_it(self):
        production = {item.id: item for item in BUILTIN_SENSOR_THEMES}
        manifest = msi_m2_manifest(); compiler = FactoryCompiler()
        expected = {"0416:5408": "premium-meg-mechanical-deck-916", "0416:5302": "premium-meg-mechanical-deck-686"}
        required_bindings = {"cpu.temperature", "cpu.usage", "cpu.clock", "gpu.temperature", "gpu.usage", "gpu.clock", "memory.usage", "gpu.memory_usage", "game.fps"}
        for target, production_id in expected.items():
            compiled = compiler.compile(manifest, target)
            current = production[production_id]
            self.assertEqual((compiled.canvas.width, compiled.canvas.height), (current.canvas.width, current.canvas.height))
            self.assertEqual(compiled.background_asset, current.background_asset)
            self.assertTrue(required_bindings.issubset({item.sensor_binding for item in compiled.elements}))
            self.assertNotEqual(compiled.id, current.id)
            self.assertEqual(current.to_dict(), production[production_id].to_dict())

    def test_compile_and_validation_timing_is_bounded_for_fixture(self):
        manifest = msi_m2_manifest(); compiler = FactoryCompiler(); validator = FactoryValidator(compiler)
        started = time.perf_counter()
        for target in manifest.targets: compiler.compile(manifest, target.id)
        compile_ms = (time.perf_counter() - started) * 1000
        started = time.perf_counter(); report = validator.validate(manifest); validation_ms = (time.perf_counter() - started) * 1000
        self.assertTrue(report.passed)
        self.assertLess(compile_ms, 1000); self.assertLess(validation_ms, 5000)


if __name__ == "__main__":
    unittest.main()
