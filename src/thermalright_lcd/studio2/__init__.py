"""ONI Sensor Studio 2: a second, independent LCD theme engine (layer document, renderer, package format, editor).

Studio 2 has its own document model (`model`), QPainter renderer (`render`), portable `.oni2` package format
(`package`) and local library (`store`). Its documents plug into the existing per-display sensor theme runtime through
the small engine protocol in `model.Studio2Theme`, so the proven LCD output path is reused unchanged.
"""
