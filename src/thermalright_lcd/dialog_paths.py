from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QStandardPaths


def safe_dialog_directory(preferred: str | Path = "") -> str:
    """Return a readable user folder and never inherit a system working directory."""
    windows = Path(os.environ.get("SystemRoot", "C:/Windows")).resolve(strict=False)
    candidates = [Path(preferred)] if str(preferred).strip() else []
    candidates.extend(Path(QStandardPaths.writableLocation(location)) for location in
                      (QStandardPaths.DownloadLocation, QStandardPaths.DocumentsLocation, QStandardPaths.PicturesLocation))
    candidates.append(Path.home())
    for candidate in candidates:
        try:
            resolved = candidate.expanduser().resolve(strict=False)
            if resolved.is_dir() and os.access(resolved, os.R_OK) and resolved != windows and windows not in resolved.parents:
                return str(resolved)
        except OSError:
            continue
    return str(Path.home())
