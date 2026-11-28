"""`.oni2` package: a zip with manifest.json (the normalised document) and the assets it references.

Import is defensive: bounded entry count and sizes, no absolute or parent paths, only referenced assets with known
media extensions are extracted, and the document is normalised (unknown keys / types / values are dropped).
"""
from __future__ import annotations

import io
import json
from pathlib import Path, PurePosixPath
import zipfile

from .model import FORMAT, SCHEMA_VERSION, asset_references, new_id, normalize_document

EXTENSION = ".oni2"
MAX_ENTRIES = 300
MAX_ASSET_BYTES = 256 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MEDIA_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".mp4", ".mkv", ".mov", ".webm", ".avi"}


class PackageError(ValueError):
    pass


def export_package(doc: dict, asset_root: Path | None, target: Path) -> Path:
    doc = normalize_document(doc); target = Path(target)
    if target.suffix.lower() != EXTENSION:
        target = target.with_suffix(EXTENSION)
    missing = []
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps({"format": FORMAT, "schema": SCHEMA_VERSION, "document": doc}, indent=1, ensure_ascii=False))
        for ref in sorted(asset_references(doc)):
            src = Path(asset_root).joinpath(*ref.split("/")) if asset_root else None
            if src is None or not src.is_file():
                missing.append(ref); continue
            compress = zipfile.ZIP_STORED if src.suffix.lower() in {".mp4", ".mkv", ".mov", ".webm", ".jpg", ".jpeg", ".png", ".gif", ".webp"} else zipfile.ZIP_DEFLATED
            zf.write(src, ref, compress_type=compress)
    if missing:
        target.unlink(missing_ok=True)
        raise PackageError("missing assets: " + ", ".join(missing))
    return target


def read_package(source: Path) -> tuple[dict, dict[str, bytes]]:
    """Validated (document, {asset name: bytes}) from a package file; nothing is written."""
    try:
        zf = zipfile.ZipFile(source)
    except (OSError, zipfile.BadZipFile) as exc:
        raise PackageError(f"not a Studio 2 package: {exc}") from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise PackageError("too many entries")
        by_name = {}
        for info in infos:
            name = info.filename
            pure = PurePosixPath(name)
            if name.startswith(("/", "\\")) or ".." in pure.parts or ":" in name or "\\" in name:
                raise PackageError(f"unsafe path in package: {name}")
            by_name[name] = info
        manifest = by_name.get("manifest.json")
        if manifest is None or manifest.file_size > MAX_MANIFEST_BYTES:
            raise PackageError("manifest.json missing or too large")
        try:
            data = json.loads(zf.read(manifest).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise PackageError(f"manifest.json is not valid JSON: {exc}") from exc
        if not isinstance(data, dict) or data.get("format") != FORMAT:
            raise PackageError("not a Studio 2 package (format)")
        if int(data.get("schema", 0)) > SCHEMA_VERSION:
            raise PackageError("package was made by a newer ONI version")
        doc = normalize_document(data.get("document"))
        assets: dict[str, bytes] = {}; total = 0
        for ref in sorted(asset_references(doc)):
            info = by_name.get(ref)
            if info is None:
                raise PackageError(f"package is missing asset {ref}")
            if PurePosixPath(ref).suffix.lower() not in MEDIA_EXT:
                raise PackageError(f"unsupported asset type: {ref}")
            if info.file_size > MAX_ASSET_BYTES:
                raise PackageError(f"asset too large: {ref}")
            total += info.file_size
            if total > MAX_TOTAL_BYTES:
                raise PackageError("package assets too large")
            blob = zf.read(info)
            if len(blob) != info.file_size:
                raise PackageError(f"corrupt asset: {ref}")
            assets[ref] = blob
        return doc, assets


def import_package(source: Path, store) -> dict:
    """Read, validate and add a package to the store under a fresh id (never overwrites an existing theme)."""
    doc, assets = read_package(Path(source))
    doc["id"] = new_id()
    return store.save(doc, assets=assets)
