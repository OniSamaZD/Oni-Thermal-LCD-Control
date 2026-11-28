# ASUS ROG Ryuo IV — research notes

**Status in ONI: recognised, not supported. Output is disabled.**

ONI detects the cooler and lists it in Supported Displays. It never sends anything to it. These notes explain why, and what a driver would need.

## What the screen is

The Ryuo IV pump has a 6.67″ curved AMOLED panel at 2240 × 1080, 60 Hz.

It is not a frame-streamed USB LCD like the Thermalright panels ONI drives. The screen is an embedded Android device with its own players:

- **Control.** A USB HID interface (product `1C76`, interface `MI_00`) carries HTTP-like text commands. The vendor ID depends on the firmware: `0B05` on 1.0.3 and 1.0.10, `1C75` on 1.0.7.
- **Frames.** They cannot be pushed over HID. The `transport` upload resource is a stub.
- **Media.** Files are copied onto the device with ADB (`/sdcard/pcMedia/`) and played there.
  - Videos must be HEVC at 2240 × 1080, or H.264 no wider than 1920 px.
  - Still images are shown for 7 s each.
- **Sensor widgets.** They are drawn by the device from telemetry the host sends as JSON (`POST all`) about once per second. Without host traffic for about 10 s the screen returns to standby.
- **Exclusive handle.** ASUS Armoury Crate / Info Hub holds the HID handle exclusively and must be closed first.

## Protocol summary

These are interoperability facts gathered from public research. No code from those projects is included in ONI.

- **Reports.** HID reports are 1024 bytes. One frame must fit in one report.
- **Framing.** `5A | stuffed(LEN BODY CKSUM) | 5A`.
  - `LEN` is big-endian and equals `len(BODY) + 5`.
  - `CKSUM` is an additive sum: `sum & 0xFF`.
  - Stuffing: `5A → 5B 01` and `5B → 5B 02`.
- **Body.** A start line `<METHOD> <resource> 1` (methods `GET`, `POST`, `DELETE`, `STATE`), then `Key=Value` headers (`SeqNumber`, `ContentLength`, `ContentType`, …), then a blank line, then JSON.
- **Pacing.** The device handles roughly 8 requests per second. Match replies on `AckNumber`.
- **Resources used by a basic driver:**
  - `conn`: capabilities and versions.
  - `config` and `preset`: screen layout, media and widgets.
  - `all`: telemetry heartbeat.
  - `brightness`: 0–102.
  - `disconn`: back to standby.
- **Risks:**
  - A malformed request (fewer than three start-line parts, or fewer than two headers) can crash the on-device service and drop the USB gadget.
  - `upgrade` and the firmware transport path must never be sent.
  - Firmware downgrades can leave the cooler on a recovery screen.

## What ONI support could look like

1. **Sensor mode.** ONI already reads sensors, so it can send the `all` telemetry and pick the device's own widget layouts. This needs HID only and is the most realistic first step.
2. **Media mode.** ONI copies the user's photo or video onto the cooler with ADB and selects it with `config`. This needs the Android platform tools (Apache-2.0) and an HEVC transcode.
3. **Live ONI themes.** ONI themes are rendered frame by frame, so they would have to be streamed as video through an on-device receiver. That is far more work and has its own licensing questions.

None of this can be validated without the hardware. Any implementation would ship as **Experimental**: opt-in, never sending `upgrade`, and pacing requests below the device limit. It stays that way until an owner confirms it on a real cooler.

## References

- FoxPodZ/ryuo-iv-screen: protocol documentation (GPL-3.0-or-later; the protocol itself is not covered by the licence).
- shorti1996/ryuo-display (GPL-3.0): Linux control panel and second-monitor streaming.
- dragocz95/asus-ryuo-iv-linux: Linux sensor sender.
- Jacksongio/asus_ryuo_iv_linux: ADB-based control notes.
- liquidctl issue #913: device support request (`0b05:1c76`).

ASUS, ROG and Ryuo are trademarks of ASUSTeK Computer Inc. ONI is not affiliated with ASUS.
