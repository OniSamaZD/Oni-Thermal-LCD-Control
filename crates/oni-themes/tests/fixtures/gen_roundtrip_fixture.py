"""SHA-256 of the Python app's re-serialisation (json.dumps(theme.to_dict(), indent=2)) of every bundled theme.json."""
import hashlib, json
from pathlib import Path
from thermalright_lcd.sensor_theme import SensorTheme

root = Path(__file__).resolve().parents[2] / "assets" / "sensor-themes"
out = {}
for path in sorted(root.glob("*/theme.json")):
    theme = SensorTheme.from_dict(json.loads(path.read_text(encoding="utf-8")))
    out[path.parent.name] = hashlib.sha256(json.dumps(theme.to_dict(), indent=2, ensure_ascii=False).encode("utf-8")).hexdigest()
Path(__file__).with_name("python-roundtrip.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
print(len(out))
