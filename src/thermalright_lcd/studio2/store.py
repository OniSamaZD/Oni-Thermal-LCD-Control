"""Local Studio 2 library: one folder per document (document.json + assets/) under the ONI app data folder."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from .model import Studio2Theme, asset_references, normalize_document


def default_root() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "OniThermalLcd" / "studio2"


class Studio2Store:
    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root else default_root(); self.root.mkdir(parents=True, exist_ok=True)

    def folder(self, doc_id: str) -> Path:
        if not re.fullmatch(r"[a-z0-9]{6,32}", doc_id or ""):
            raise ValueError(f"invalid Studio 2 id: {doc_id!r}")
        return self.root / doc_id

    def list(self) -> list[dict]:
        out = []
        for path in sorted(self.root.iterdir()) if self.root.is_dir() else []:
            try:
                out.append(self.load(path.name))
            except (OSError, ValueError):
                continue
        return sorted(out, key=lambda d: d["name"].casefold())

    def load(self, doc_id: str) -> dict:
        data = json.loads((self.folder(doc_id) / "document.json").read_text(encoding="utf-8"))
        doc = normalize_document(data); doc["id"] = doc_id
        return doc

    def theme(self, doc_id: str) -> tuple[Studio2Theme, Path]:
        doc_id = doc_id.removeprefix("studio2:")
        return Studio2Theme(self.load(doc_id)), self.folder(doc_id)

    def save(self, doc: dict, *, assets: dict[str, bytes] | None = None, asset_sources: dict[str, Path] | None = None) -> dict:
        """Atomically write the document (and new assets); assets no longer referenced are removed."""
        doc = normalize_document(doc); folder = self.folder(doc["id"]); folder.mkdir(parents=True, exist_ok=True)
        (folder / "assets").mkdir(exist_ok=True)
        for name, blob in (assets or {}).items():
            self._write_bytes(folder.joinpath(*name.split("/")), blob)
        for name, src in (asset_sources or {}).items():
            dst = folder.joinpath(*name.split("/"))
            if Path(src).resolve() != dst.resolve():
                shutil.copyfile(src, dst)
        self._write_bytes(folder / "document.json", json.dumps(doc, indent=1, ensure_ascii=False).encode("utf-8"))
        keep = {name.split("/", 1)[1] for name in asset_references(doc)}
        for item in (folder / "assets").iterdir():
            if item.is_file() and item.name not in keep:
                item.unlink(missing_ok=True)
        return doc

    def delete(self, doc_id: str) -> None:
        shutil.rmtree(self.folder(doc_id), ignore_errors=True)

    def duplicate(self, doc_id: str, new_id: str, name: str) -> dict:
        src = self.folder(doc_id); dst = self.folder(new_id)
        shutil.copytree(src, dst)
        doc = self.load(new_id); doc["name"] = name
        return self.save(doc)

    @staticmethod
    def _write_bytes(path: Path, blob: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(blob)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True); raise
