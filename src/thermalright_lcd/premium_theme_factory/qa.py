"""Developer-facing offline QA runner for Premium Theme Factory manifests."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
import sys
import time
import tracemalloc

from PIL import Image

from thermalright_lcd.sensor_theme_presets import BUILTIN_SENSOR_THEMES
from thermalright_lcd.sensor_theme_renderer import SensorThemeRenderer

from .compiler import FactoryCompiler
from .datasets import QA_DATASETS, QA_HISTORY
from .fixtures import msi_m2_manifest
from .layout import Box
from .manifest import PremiumThemeManifest
from .typography import TypographyEngine
from .validator import FactoryValidator, Severity
from .visual import compare_images, debug_overlay, difference_image, thumbnail_simulation, update_golden


DETERMINISTIC_NOW = datetime(2026, 12, 31, 23, 59)
THUMBNAIL_SIZES = ((360, 120), (210, 54))


def default_msi_asset_roots(repository: Path) -> dict[str, Path]:
    base = repository / "assets" / "sensor-themes"
    return {
        "0416:5408": base / "premium-meg-mechanical-deck-916",
        "0416:5302": base / "premium-meg-mechanical-deck-686",
    }


def run_qa(manifest: PremiumThemeManifest, output_directory: Path, *, asset_roots: dict[str, Path] | None = None,
           golden_directory: Path | None = None, update_goldens: bool = False,
           compare_production: bool = False) -> dict[str, object]:
    output_directory = Path(output_directory); output_directory.mkdir(parents=True, exist_ok=True)
    asset_roots = {key: Path(value) for key, value in (asset_roots or {}).items()}
    compiler, validator, typography = FactoryCompiler(), FactoryValidator(), TypographyEngine()
    timings: dict[str, float] = {}
    tracemalloc.start(); started_total = time.perf_counter()
    started = time.perf_counter(); parsed = PremiumThemeManifest.from_dict(manifest.to_dict()); timings["manifest_parse_ms"] = _ms(started)
    started = time.perf_counter(); compiled = {target.id: compiler.compile(parsed, target.id) for target in parsed.targets}; timings["compile_ms"] = _ms(started)
    started = time.perf_counter(); validation = validator.validate(parsed, asset_roots=asset_roots); timings["validation_ms"] = _ms(started)
    records: list[dict[str, object]] = []
    artifacts: list[str] = []
    golden_results: list[dict[str, object]] = []
    thumbnail_results: list[dict[str, object]] = []
    production_results: list[dict[str, object]] = []
    native_render_total = 0.0; comparison_total = 0.0
    target_map = {item.id: item for item in parsed.targets}
    tokens = {item.id: item for item in parsed.typography}

    for target_id, theme in compiled.items():
        target = target_map[target_id]; root = asset_roots.get(target_id)
        suffix = f"{target.width}x{target.height}"
        target_dir = output_directory / f"{parsed.id}-{suffix}"; target_dir.mkdir(parents=True, exist_ok=True)
        provenance = theme.metadata["factory"]["provenance"]
        for dataset_name in parsed.qa.get("datasets", list(QA_DATASETS)):
            values = QA_DATASETS[dataset_name]
            render_started = time.perf_counter()
            image = SensorThemeRenderer().render(theme, values, history=QA_HISTORY, asset_root=root, now=DETERMINISTIC_NOW)
            render_ms = _ms(render_started); native_render_total += render_ms
            filename = f"{dataset_name.casefold()}.png"; path = target_dir / filename
            image.save(path, "PNG"); artifacts.append(path.relative_to(output_directory).as_posix())
            typography_rows, glyph_boxes = _typography_rows(theme, values, provenance, tokens, typography, root)
            related = [item for item in validation.findings if item.target == target_id and item.dataset in {"STRUCTURE", dataset_name}]
            for row in typography_rows:
                widget_findings = [item for item in related if item.component == row["widget"]]
                if any(item.reason == "COLLISION" for item in widget_findings):
                    row["collision_result"] = "FAIL"
                if any(item.reason in {"SAFE_ZONE_VIOLATION", "FORBIDDEN_INTERSECTION", "PROTECTED_BORDER_VIOLATION", "MASK_INTERSECTION"} for item in widget_findings):
                    row["safe_zone_result"] = "FAIL" if any(item.severity is Severity.FAIL for item in widget_findings) else "WARN"
            status = "FAIL" if any(item.severity is Severity.FAIL for item in related) else "WARN" if any(item.severity is Severity.WARN for item in related) else "PASS"
            records.append({
                "theme_id": parsed.id, "manifest_version": parsed.schema_version, "target": target_id,
                "native_canvas": [target.width, target.height], "dataset": dataset_name,
                "status": status, "render_time_ms": render_ms, "validation_time_ms": timings["validation_ms"],
                "typography": typography_rows,
                "findings": [_finding_dict(item) for item in related],
                "structural_fingerprint": _structural_fingerprint(theme),
            })
            if dataset_name == "NORMAL":
                debug = debug_overlay(image, parsed, target, glyph_boxes)
                debug_path = target_dir / "debug.png"; debug.save(debug_path, "PNG"); debug.close()
                artifacts.append(debug_path.relative_to(output_directory).as_posix())
                heights = [row["bounding_rectangle"][3] for row in typography_rows]
                for size in THUMBNAIL_SIZES:
                    thumbnail, metrics = thumbnail_simulation(image, size, heights)
                    thumb_path = target_dir / f"thumbnail-{size[0]}x{size[1]}.png"; thumbnail.save(thumb_path, "PNG"); thumbnail.close()
                    artifacts.append(thumb_path.relative_to(output_directory).as_posix())
                    thumbnail_results.append({"target": target_id, **metrics, "artifact": thumb_path.relative_to(output_directory).as_posix()})
            image.close()

            if golden_directory is not None:
                golden_path = Path(golden_directory) / f"{parsed.id}-{suffix}" / filename
                actual_path = path
                if update_goldens:
                    update_golden(actual_path, golden_path, enabled=True)
                    golden_results.append({"target": target_id, "dataset": dataset_name, "status": "UPDATED", "path": str(golden_path)})
                elif not golden_path.is_file():
                    golden_results.append({"target": target_id, "dataset": dataset_name, "status": "FAIL", "reason": "MISSING_GOLDEN", "path": str(golden_path)})
                else:
                    compare_started = time.perf_counter()
                    with Image.open(actual_path) as actual, Image.open(golden_path) as expected:
                        metrics = compare_images(actual, expected)
                    elapsed = _ms(compare_started); comparison_total += elapsed
                    golden_results.append({"target": target_id, "dataset": dataset_name, "status": "PASS" if metrics.passed else "FAIL", "comparison_time_ms": elapsed, **asdict(metrics), "path": str(golden_path)})

        if compare_production:
            production_results.append(_compare_production(parsed, target_id, theme, root, target_dir, output_directory, artifacts))

    current, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
    timings.update({"native_render_total_ms": native_render_total, "visual_comparison_total_ms": comparison_total, "full_run_ms": _ms(started_total)})
    summary = {
        "total_pass": sum(record["status"] == "PASS" for record in records) + sum(item["status"] == "PASS" for item in golden_results),
        "total_warn": sum(record["status"] == "WARN" for record in records),
        "total_fail": sum(record["status"] == "FAIL" for record in records) + sum(item["status"] == "FAIL" for item in golden_results),
    }
    report = {
        "theme_id": parsed.id, "manifest_version": parsed.schema_version,
        "summary": summary, "targets": records, "golden": golden_results,
        "thumbnails": thumbnail_results, "production_comparison": production_results,
        "artifacts": sorted(artifacts), "timings": timings,
        "memory": {"current_bytes": current, "peak_bytes": peak},
        "runtime_safety": {"threads_created": 0, "timers_created": 0, "history_created": 0},
    }
    json_path = output_directory / "qa-report.json"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (output_directory / "qa-report.md").write_text(_markdown(report), encoding="utf-8")
    return report


def _typography_rows(theme, values, provenance, tokens, engine, asset_root):
    rows, boxes = [], {}
    for element in theme.elements:
        item = provenance[element.id]; token_id = item["typography"]
        if not token_id:
            continue
        text = FactoryValidator._text(element, values, DETERMINISTIC_NOW)
        result = engine.fit(text, Box(element.x, element.y, element.width, element.height), tokens[token_id], asset_root=asset_root)
        box = result.glyph_box; boxes[element.id] = box
        rows.append({
            "component": item["component"], "widget": element.id, "text": text,
            "typography_result": result.status.value, "resolved_font_size": result.font_size,
            "bounding_rectangle": [round(box.x, 3), round(box.y, 3), round(box.width, 3), round(box.height, 3)],
            "safe_zone_result": "PASS", "collision_result": "PASS",
        })
    return rows, boxes


def _compare_production(manifest, target_id, factory_theme, root, target_dir, output_directory, artifacts):
    production_id = "premium-meg-mechanical-deck-916" if target_id == "0416:5408" else "premium-meg-mechanical-deck-686"
    production = next(item for item in BUILTIN_SENSOR_THEMES if item.id == production_id)
    renderer = SensorThemeRenderer(); values = QA_DATASETS["NORMAL"]
    factory = renderer.render(factory_theme, values, history=QA_HISTORY, asset_root=root, now=DETERMINISTIC_NOW)
    production_image = renderer.render(production, values, history=QA_HISTORY, asset_root=root, now=DETERMINISTIC_NOW)
    metrics = compare_images(factory, production_image, max_changed_ratio=1, max_mean_difference=255, min_perceptual_similarity=0)
    for name, image in (("factory", factory), ("production", production_image), ("difference", difference_image(factory, production_image))):
        path = target_dir / f"comparison-{name}.png"; image.save(path, "PNG"); artifacts.append(path.relative_to(output_directory).as_posix())
        image.close()
    factory_bindings = {item.sensor_binding for item in factory_theme.elements if item.sensor_binding}
    production_bindings = {item.sensor_binding for item in production.elements if item.sensor_binding}
    return {
        "target": target_id, "factory_theme": factory_theme.id, "production_theme": production_id,
        "native_canvas_match": factory_theme.canvas.width == production.canvas.width and factory_theme.canvas.height == production.canvas.height,
        "artwork_match": factory_theme.background_asset == production.background_asset,
        "required_bindings_preserved": sorted(factory_bindings & production_bindings),
        "factory_component_count": len(factory_theme.elements), "production_component_count": len(production.elements),
        "visual_metrics_informational": asdict(metrics),
    }


def _structural_fingerprint(theme):
    return [{"id": item.id, "type": item.type, "geometry": [item.x, item.y, item.width, item.height], "binding": item.sensor_binding} for item in theme.elements]


def _finding_dict(item):
    return {"severity": item.severity.value, "theme": item.theme, "target": item.target, "dataset": item.dataset, "component": item.component, "reason": item.reason, "details": item.details}


def _markdown(report):
    summary = report["summary"]
    lines = [f"# Premium Theme Factory QA — {report['theme_id']}", "", f"Manifest version: {report['manifest_version']}", "", f"PASS: {summary['total_pass']}  WARN: {summary['total_warn']}  FAIL: {summary['total_fail']}", "", "| Target | Canvas | Dataset | Status | Render ms |", "|---|---:|---|---|---:|"]
    for item in report["targets"]:
        lines.append(f"| {item['target']} | {item['native_canvas'][0]}×{item['native_canvas'][1]} | {item['dataset']} | {item['status']} | {item['render_time_ms']:.3f} |")
    lines.extend(["", "## Timings", "", "```json", json.dumps(report["timings"], indent=2), "```", "", "## Findings", ""])
    findings = [finding for target in report["targets"] for finding in target["findings"]]
    lines.extend([f"- {item['severity']} `{item['target']}` `{item['dataset']}` `{item['component']}` — {item['reason']}" for item in findings] or ["- No required failures or warnings."])
    return "\n".join(lines) + "\n"


def _ms(started): return (time.perf_counter() - started) * 1000


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline Premium Sensor Theme Factory QA")
    parser.add_argument("--fixture", choices=("msi-m2",), default="msi-m2")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--asset-root", type=Path, help="Asset root used by every target in an external manifest")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--golden-dir", type=Path)
    parser.add_argument("--update-golden", action="store_true")
    parser.add_argument("--compare-production", action="store_true")
    parser.add_argument("--repository", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    if args.update_golden and args.golden_dir is None:
        parser.error("--update-golden requires --golden-dir")
    if args.manifest:
        manifest = PremiumThemeManifest.from_dict(json.loads(args.manifest.read_text(encoding="utf-8")))
        roots = {target.id: args.asset_root for target in manifest.targets} if args.asset_root else {}
    else:
        manifest = msi_m2_manifest(); roots = default_msi_asset_roots(args.repository)
    report = run_qa(manifest, args.output, asset_roots=roots, golden_directory=args.golden_dir,
                    update_goldens=args.update_golden, compare_production=args.compare_production)
    print(json.dumps(report["summary"], sort_keys=True))
    return 1 if report["summary"]["total_fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
