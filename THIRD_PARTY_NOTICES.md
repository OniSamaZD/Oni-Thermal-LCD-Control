# Third-party notices

The packaged application uses the following third-party Python wheels. Exact
license files from the reviewed build environment are collected beside release
artifacts by `packaging/collect_licenses.py`.

| Component | License |
|---|---|
| PySide6, PySide6 Essentials, PySide6 Addons, shiboken6 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only |
| Pillow | MIT-CMU |
| psutil | BSD-3-Clause |
| OpenCV Python | Apache-2.0 |
| NumPy and its bundled libraries | BSD-3-Clause and compatible bundled-library terms |
| PyAV (`av`) and its bundled FFmpeg libraries | PyAV: BSD-3-Clause; bundled FFmpeg build: LGPL-2.1-or-later (verify the exact wheel's FFmpeg configuration before release) |
| pyserial | BSD-3-Clause |
| pycryptodome | BSD-2-Clause and Public Domain parts |
| PyInstaller bootloader | GPL-2.0-or-later with the PyInstaller bootloader exception |

Qt/PySide is used under the LGPL option. Redistributors must include the
applicable license text and satisfy its source, relinking, and replacement
requirements. The same applies to the FFmpeg libraries bundled by PyAV: ship their license
text and keep them as separately replaceable shared libraries.
See `docs/packaging.md` for the release checklist.

## Protocol research references

The Thermalright protocol adapters in `src/thermalright_lcd/devices/thermalright/`
are an independent implementation of protocol facts (byte offsets, sizes and
constants). No source code from the following projects is included; they are
credited as interoperability research references:
thermalright-trcc-linux (GPL-3.0), InfoPanel (GPL-3.0), Open-Trofeo-LCD
(GPL-3.0), trvision (MIT) and Sandjab/Trofeo (MIT). See
`docs/thermalright-protocol-families.md`.

## Artwork and theme assets

Application artwork, the Celestial theme images and the bundled sensor themes must
only ship when their redistribution rights are confirmed. Product and brand names
that appear in sensor-theme names (for example MSI, NZXT, ROG, AORUS, Lian Li) are
trademarks of their owners; ONI is not affiliated with or endorsed by them.

## Thermal Engine 0.8.2-pre

Behavioral and architectural reference. No implementation function was copied.

MIT License

Copyright (c) 2024

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
