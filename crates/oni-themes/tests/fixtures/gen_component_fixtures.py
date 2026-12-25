"""Reference output of studio/components.py (component templates and anchored positions) for the Rust tests."""
import json
from pathlib import Path
from thermalright_lcd.studio.components import COMPONENTS, MEDIA_PROJECT_LAYOUT, anchored_position, component_template

out = {}
for h, w in ((480, 1280), (462, 1920), (200, 400)):
    for key in COMPONENTS:
        t = component_template(key, h)
        out[f"{key}@{h}"] = {"template": t, "positions": [anchored_position(t, (w, h), fx, fy) for _, fx, fy in MEDIA_PROJECT_LAYOUT]}
Path(__file__).with_name("components.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
print(len(out))
