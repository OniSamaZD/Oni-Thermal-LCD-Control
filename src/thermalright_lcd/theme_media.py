"""Media backgrounds for sensor themes: a photo, GIF or video played underneath live sensor layers.

One scene model, three consumers:
  * SensorThemeRenderer draws a still "poster" frame of the media when it must produce a complete image on
    its own (thumbnails, gallery, hardware-monitor output).
  * The editor composites the live media frame (MediaBackgroundPlayer) under the theme rendered with a
    transparent background, so the sensor layers and the video run at independent rates.
  * LCD output uses the existing media pipeline (decoder -> overlay compositor -> session) with the same
    transparent sensor overlay, so the proven transport path is unchanged.

All three use fit_media_frame(), so a frame is placed identically everywhere.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
import threading

from PIL import Image, ImageOps

from .sensor_theme import SensorTheme, media_background_kind

# theme.background_fit -> the media pipeline's FitMode value (media.FitMode) used for LCD output.
OUTPUT_FIT_MODES = {"cover": "Fill", "contain": "Fit", "stretch": "Stretch", "center": "Center", "native": "Center"}


def media_path(theme: SensorTheme, asset_root: Path | None) -> Path | None:
    if not theme.background_media or asset_root is None:
        return None
    return Path(asset_root).joinpath(*theme.background_media.split("/"))


def missing_media(theme: SensorTheme, asset_root: Path | None) -> str:
    """The theme's media reference when the file is not present ("" when there is no media or it exists)."""
    path = media_path(theme, asset_root)
    if theme.background_media and (path is None or not path.is_file()):
        return theme.background_media
    return ""


def fit_media_frame(frame: Image.Image, size: tuple[int, int], fit: str, kind: str = "video") -> Image.Image:
    """Place one media frame on an opaque black canvas the same way the LCD media pipeline does (media.py).

    cover = Fill (scale up/down and crop), contain = Fit (letterbox), stretch = Stretch. center/native = Center:
    never upscaled; a larger video frame is shrunk to fit (prepare_bgr) while a larger GIF/photo frame is
    cropped (render_image), matching what the panel shows for each kind."""
    width, height = map(int, size)
    source = frame if frame.mode == "RGB" else frame.convert("RGB")
    if source.size == (width, height) and fit in {"cover", "contain", "stretch"}:
        # Already decoded at the canvas size (the scaled decoder does this for Fill/Fit): every fit is the identity,
        # so the frame itself is returned (callers must not close the input when it is the result).
        return source
    if fit == "stretch":
        return source.resize((width, height), Image.Resampling.BILINEAR)
    if fit == "cover":
        return ImageOps.fit(source, (width, height), Image.Resampling.BILINEAR)
    canvas = Image.new("RGB", (width, height), (0, 0, 0))
    if fit == "contain":
        ratio = min(width / source.width, height / source.height)
    elif kind == "video":
        ratio = min(1.0, width / source.width, height / source.height)
    else:
        ratio = 1.0
        if source.width > width or source.height > height:
            return ImageOps.fit(source, (width, height), Image.Resampling.BILINEAR)
    if ratio != 1.0:
        source = source.resize((max(1, round(source.width * ratio)), max(1, round(source.height * ratio))), Image.Resampling.BILINEAR)
    canvas.paste(source, ((width - source.width) // 2, (height - source.height) // 2))
    return canvas


_POSTERS: OrderedDict[tuple[str, int, int], Image.Image] = OrderedDict()
_POSTER_LOCK = threading.Lock()


def poster_frame(path: Path) -> Image.Image | None:
    """First frame of a photo, GIF or video (cached by path, mtime and size); None when it cannot be read."""
    path = Path(path)
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    with _POSTER_LOCK:
        cached = _POSTERS.get(key)
        if cached is not None:
            _POSTERS.move_to_end(key)
            return cached.copy()
    kind = media_background_kind(path.name)
    image: Image.Image | None = None
    try:
        if kind in {"photo", "gif"}:
            with Image.open(path) as opened:
                opened.seek(0)
                image = ImageOps.exif_transpose(opened).convert("RGB")
        elif kind == "video":
            import cv2
            capture = cv2.VideoCapture(str(path))
            try:
                ok, frame = capture.read()
            finally:
                capture.release()
            if ok and frame is not None:
                image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    except Exception:
        image = None
    if image is None:
        return None
    with _POSTER_LOCK:
        _POSTERS[key] = image.copy()
        while len(_POSTERS) > 8:
            _POSTERS.popitem(last=False)[1].close()
    return image


def media_duration(path: Path) -> float:
    """Length of one loop in seconds (GIF frame durations or video frames / fps); 0 when unknown."""
    kind = media_background_kind(Path(path).name)
    try:
        if kind == "gif":
            with Image.open(path) as image:
                total = 0
                for index in range(getattr(image, "n_frames", 1)):
                    image.seek(index); total += max(10, int(image.info.get("duration", 100)))
                return total / 1000
        if kind == "video":
            import cv2
            capture = cv2.VideoCapture(str(path))
            try:
                frames, fps = capture.get(cv2.CAP_PROP_FRAME_COUNT), capture.get(cv2.CAP_PROP_FPS)
            finally:
                capture.release()
            return float(frames / fps) if fps > 0 and frames > 0 else 0.0
    except Exception:
        return 0.0
    return 0.0


def frame_to_image(frame) -> Image.Image | None:
    """MediaFrame -> RGB PIL image (decoders deliver either a PIL image or a native BGR array)."""
    if frame is None:
        return None
    if frame.image is not None:
        return frame.image.convert("RGB")
    if frame.native_bgr is not None:
        import cv2
        return Image.fromarray(cv2.cvtColor(frame.native_bgr, cv2.COLOR_BGR2RGB))
    return None


@dataclass
class PlayerStats:
    frames: int = 0
    errors: int = 0
    last_error: str = ""


class MediaBackgroundPlayer:
    """Plays a theme's media background for the editor preview.

    Decoding runs on the shared FrameScheduler worker (single-slot, never builds a backlog). Only the newest
    frame, already fitted to the canvas, is kept; the GUI thread polls latest() at its own preview rate.
    A photo is decoded once and never schedules a worker.
    """

    def __init__(self, path: Path, canvas_size: tuple[int, int], fit: str, *, fps: float = 24.0, loop: bool = True) -> None:
        self.path = Path(path)
        self.canvas_size = (int(canvas_size[0]), int(canvas_size[1]))
        self.fit = fit
        self.fps = max(1.0, min(60.0, float(fps)))
        self.loop = loop
        self.kind = media_background_kind(self.path.name)
        self.stats = PlayerStats()
        self._lock = threading.Lock()
        self._latest: Image.Image | None = None
        self._serial = 0
        self.position_seconds = 0.0
        self.duration_seconds = 0.0
        self._scheduler = None
        self._closed = False

    @property
    def animated(self) -> bool:
        return self._scheduler is not None

    def start(self) -> None:
        if self._closed:
            raise RuntimeError("player is closed")
        poster = poster_frame(self.path)
        if poster is not None:
            self._store(poster)
        if self.kind == "photo":
            return
        self.duration_seconds = media_duration(self.path)
        from .playback import FrameScheduler, open_frame_source
        try:
            # Same decoder request as the LCD card for Fill/Fit (cover/contain): early scaling to the canvas, so the
            # editor shows exactly the frames the panel gets. Other fits decode at source size; fit_media_frame() places them.
            scaled = self.fit in {"cover", "contain"}
            source = open_frame_source(self.path, loop=self.loop, decode_size=self.canvas_size if scaled else None,
                                       prefer_scaled_ffmpeg=scaled, output_fps=self.fps, decode_cover=self.fit == "cover")
        except ValueError:
            return  # a single-frame GIF/WebP: the poster is the whole animation
        self._scheduler = FrameScheduler(source, self._deliver, target_fps=self.fps)
        self._scheduler.start()

    def _deliver(self, frame) -> None:
        self.position_seconds = float(getattr(frame, "pts_seconds", 0.0) or 0.0)
        try:
            image = frame_to_image(frame)
            if image is not None:
                self._store(image)
        except Exception as exc:  # never let a bad frame kill the decoder thread
            self.stats.errors += 1
            self.stats.last_error = f"{type(exc).__name__}: {exc}"
        finally:
            try:
                if frame.image is not None:
                    frame.image.close()
            except Exception:
                pass

    def _store(self, image: Image.Image) -> None:
        fitted = fit_media_frame(image, self.canvas_size, self.fit, self.kind)
        if fitted is not image: image.close()
        with self._lock:
            old, self._latest = self._latest, fitted
            self._serial += 1
            self.stats.frames += 1
        if old is not None:
            old.close()

    def latest_rgb(self, after_serial: int = -1) -> tuple[int, int, int, bytes | None]:
        """(serial, width, height, RGB bytes) of the newest frame, or None bytes when nothing newer than after_serial.
        One copy (tobytes) under the lock instead of image.copy() + tobytes(): the editor polls this at its preview rate."""
        with self._lock:
            if self._latest is None or self._serial == after_serial: return self._serial, 0, 0, None
            return self._serial, self._latest.width, self._latest.height, self._latest.tobytes("raw", "RGB")

    def latest(self) -> tuple[int, Image.Image | None]:
        """(serial, copy of the newest fitted frame). The serial only changes when a new frame arrived."""
        with self._lock:
            return self._serial, (self._latest.copy() if self._latest is not None else None)

    @property
    def serial(self) -> int:
        with self._lock:
            return self._serial

    def pause(self) -> None:
        if self._scheduler is not None:
            self._scheduler.pause()

    def resume(self) -> None:
        if self._scheduler is not None:
            self._scheduler.resume()

    def close(self) -> None:
        self._closed = True
        scheduler, self._scheduler = self._scheduler, None
        if scheduler is not None:
            scheduler.stop()
        with self._lock:
            latest, self._latest = self._latest, None
        if latest is not None:
            latest.close()

    @property
    def active_workers(self) -> int:
        return 0 if self._scheduler is None else self._scheduler.active_workers
