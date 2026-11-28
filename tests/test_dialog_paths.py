import os
from unittest.mock import patch

from PySide6.QtCore import QStandardPaths

from thermalright_lcd.dialog_paths import safe_dialog_directory


def test_safe_dialog_directory_prefers_valid_explicit_folder(tmp_path):
    assert safe_dialog_directory(tmp_path) == str(tmp_path.resolve())


def test_safe_dialog_directory_rejects_system32(tmp_path):
    downloads=tmp_path/"Downloads";downloads.mkdir()
    with patch.dict(os.environ,{"SystemRoot":"C:/Windows"}),patch.object(QStandardPaths,"writableLocation",side_effect=lambda value:str(downloads) if value==QStandardPaths.DownloadLocation else ""):
        assert safe_dialog_directory("C:/Windows/System32")==str(downloads.resolve())
