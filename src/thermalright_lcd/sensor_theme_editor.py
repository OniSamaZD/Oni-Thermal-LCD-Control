"""ONI Sensor Studio (visual editor for the data-driven sensor-theme engine).

The implementation lives in the ``studio`` package, split by responsibility:
  studio.common       shared constants and helpers
  studio.document     editable theme document (history, elements, resources, media, autosave)
  studio.canvas       WYSIWYG canvas items, scene and view
  studio.inspector    palette, colour field and property inspector
  studio.media_panel  media-background playback, relink and recovery behaviour of the page
  studio.components   ready-made sensor components and new-project-from-media
  studio.page         the embedded Sensor Studio page
This module keeps the historical import path stable for the application and tests.
"""

from __future__ import annotations

from .studio.common import (
    DISPLAY_LABELS, FRIENDLY_ELEMENT_NAMES, FRIENDLY_SENSOR_NAMES, SAMPLE_HISTORY, SAMPLE_SENSOR_VALUES,
    _active_theme_tokens, _image_to_pixmap, _is_animated, _same_file, _theme_signature,
)
from .studio.document import SensorThemeDocument
from .studio.canvas import SensorThemeCanvasView, SensorThemeElementItem, SensorThemeScene
from .studio.inspector import ElementPalette, SensorThemeProperties, ThemeColorField
from .studio.page import SensorThemeEditorPage

__all__ = [
    "DISPLAY_LABELS", "FRIENDLY_ELEMENT_NAMES", "FRIENDLY_SENSOR_NAMES", "SAMPLE_HISTORY", "SAMPLE_SENSOR_VALUES",
    "SensorThemeDocument", "SensorThemeCanvasView", "SensorThemeElementItem", "SensorThemeScene",
    "ElementPalette", "SensorThemeProperties", "ThemeColorField", "SensorThemeEditorPage", "_image_to_pixmap",
]
