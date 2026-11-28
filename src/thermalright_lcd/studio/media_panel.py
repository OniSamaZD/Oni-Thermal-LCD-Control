"""Sensor Studio page behaviour for media backgrounds (photo/GIF/video playback under live sensors,
missing-media relink) and autosave/crash recovery. Mixed into SensorThemeEditorPage."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ..dialog_paths import safe_dialog_directory
from ..sensor_theme import media_background_kind
from ..theme_media import MediaBackgroundPlayer, media_path
from .common import _MEDIA_FILTER


class StudioMediaMixin:
    """Expects: self.document, self.scene, self.store, self.media_* widgets, self.media_timer, self.prompt_handler."""

    # ---- media background playback ----------------------------------------------------------------
    def sync_media(self) -> None:
        """(Re)start the media player only when the media file, canvas size, fit, loop or preview rate changed."""
        theme = self.document.theme
        path = media_path(theme, self.document.asset_root) if theme is not None else None
        # the canvas can also be shown outside this page (ONI Celestial's Display Studio borrows it)
        playable = path is not None and path.is_file() and (self.isVisible() or self.canvas.isVisible())
        fps = float(getattr(self, "media_preview_fps", 24.0))
        key = (str(path), path.stat().st_mtime_ns, theme.canvas.width, theme.canvas.height, theme.background_fit, theme.background_media_loop, fps) if playable else None
        if key != self._media_key:
            self.stop_media()
            self._media_key = key
            if key is not None:
                self._media_player = MediaBackgroundPlayer(path, (theme.canvas.width, theme.canvas.height), theme.background_fit, fps=fps, loop=theme.background_media_loop)
                try:
                    self._media_player.start()
                except Exception as exc:
                    self._media_player.close(); self._media_player = None
                    self.media_status.setText(f"Media error · {exc}")
                else:
                    if self.media_play.isChecked(): self._media_player.pause()
                    self.media_timer.start(); self.poll_media_frame()
        self._update_media_controls()

    def poll_media_frame(self) -> None:
        player = self._media_player
        if player is None: return
        serial, width, height, data = player.latest_rgb(self._media_serial)
        if data is None: return
        self._media_serial = serial
        image = QImage(data, width, height, width * 3, QImage.Format_RGB888).copy()
        self.scene.set_media_frame(image)

    def stop_media(self) -> None:
        self.media_timer.stop()
        player, self._media_player = self._media_player, None
        if player is not None: player.close()
        self._media_key = None; self._media_serial = -1
        self.scene.set_media_frame(None)

    def toggle_media_playback(self, paused: bool) -> None:
        self.media_play.setText("Play" if paused else "Pause")
        if self._media_player is not None: (self._media_player.pause if paused else self._media_player.resume)()

    def _update_media_controls(self) -> None:
        theme = self.document.theme
        media = theme.background_media if theme is not None else ""
        missing = self.document.missing_media
        kind = media_background_kind(media) if media else ""
        animated = self._media_player is not None and self._media_player.animated
        if not media: text = "No media · choose a photo, GIF or video to play under the sensors"
        elif missing: text = f"⚠ Missing · {media}"
        else: text = f"{kind.upper()} · {media.split('/')[-1]}" + (" · playing" if animated and not self.media_play.isChecked() else "")
        self.media_status.setText(text)
        self.media_relink.setVisible(bool(missing)); self.media_remove.setEnabled(bool(media)); self.media_play.setEnabled(animated)

    def relink_media(self) -> bool:
        path,_ = QFileDialog.getOpenFileName(self, "Relink media background", safe_dialog_directory(self.store.user_directory), _MEDIA_FILTER)
        if not path: return False
        try: self.document.relink_media(Path(path)); return True
        except Exception as exc: QMessageBox.warning(self, "Could not relink media", str(exc)); return False

    def remove_media_background(self) -> bool:
        return self.document.clear_media_background()

    # ---- autosave / recovery ----------------------------------------------------------------------
    def autosave(self) -> None:
        try: self.document.autosave()
        except Exception: pass  # autosave must never interrupt editing

    def offer_recovery(self) -> bool:
        record = self.document.recovery_available()
        if record is None: return False
        if self.prompt_handler: choice = self.prompt_handler("recover unsaved changes")
        else:
            box = QMessageBox(QMessageBox.Question, "Recover unsaved changes", f"Unsaved changes to '{self.document.theme.name}' from {record.get('saved_at', 'an earlier session')} were recovered. Restore them?", parent=self)
            restore = box.addButton("Restore", QMessageBox.AcceptRole); box.addButton("Discard", QMessageBox.DestructiveRole); box.exec()
            choice = "save" if box.clickedButton() is restore else "discard"
        if choice in {"save", "restore"}: return self.document.restore_recovery()
        self.document.discard_recovery(); return False
