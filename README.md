# ONI Thermal LCD Control: Rust / GPUI

The Rust rewrite of ONI Thermal LCD Control. It is being built to full parity with the Python app on `main`.

| Crate | Purpose |
|---|---|
| `oni-protocol` | Byte-exact frame encoders for the Trofeo Vision 9.16" (0416:5408) and 6.86" (0416:5302). Checked against the Python encoder. |
| `oni-usb` | WinUSB and HID transports, plus the validated long-lived LCD session. |
| `oni-media` | Frame preparation: fit/fill/stretch/crop/center, pan and zoom, rotation, brightness, overlay, JPEG. Checked against Pillow. |

Build on Windows with Rust ≥ 1.98 (MSVC): `cargo build --release`
