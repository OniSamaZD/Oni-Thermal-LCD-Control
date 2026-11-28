# Thermalright LCD protocol families — research report and integration status

Date: 2026-11-22 · Scope: LCD panels only (the LED protocol is documented separately and is **not** part of the LCD driver).

## 1. Sources and licensing

| Source | License | Used for |
|---|---|---|
| thermalright-trcc-linux (Lexonight1) — `doc/PROTOCOL_USBLCDNEW.md`, `doc/REFERENCE_TECHNICAL.md`, device registry | GPL-3.0 | Protocol facts decompiled from the vendor's `TRCC.exe`, `USBLCD.exe` (SCSI) and `USBLCDNEW.dll` (bulk/HID/LY) workers; community hardware reports |
| InfoPanel `ThermalrightPanel` (habibrehmansg) | GPL-3.0 | Model names, Windows HID/WinUSB observations (ONI's previous reference) |
| trvision (0iroN) | MIT | Independent Windows/WinUSB confirmation of the 87AD:70DB handshake, SUB offset 36 and 16 KiB transfer chunking |
| Open-Trofeo-LCD (Abigor-DIY) | GPL-3.0 | Independent USB capture of the 0416:5408 LY protocol (init, chunk layout, ACK) |
| Sandjab/Trofeo | MIT | Independent 0416:5302 HID Type 2 handshake/frame validation (macOS) |

ONI's implementation is independent: only protocol facts (byte offsets, sizes, constants) were used; no third-party source was copied. Thermalright TRCC itself was **not** downloaded, installed or reverse-engineered for this work.

## 2. Architecture

```
devices/thermalright/
  profiles.py      PM/SUB/FBL -> geometry + pixel format (pure data, fail-closed)
  common.py        PanelIdentity, FramePlan, FamilyAdapter, PanelSession, errors, SupportStatus
  registry.py      VID/PID -> family, Windows transport, endpoints, status (shared registry)
  scsi.py          SCSI LCD adapter
  hid_type2.py     HID Type 2 (DA DB DC DD) adapter
  hid_type3_f5.py  HID Type 3 / F5 adapter
  bulk.py          Standard bulk (ChiZhu 0x12345678) adapter
  ly.py            LY / LY1 chunked bulk adapter
devices/thermalright_reference.py   model catalogue + compatibility facade (MODELS, detect_model, frame_packets, ReferencePanelConnection)
windows_scsi.py                     SCSI pass-through transport (now 16-byte CDB, boot detection, close-on-failure)
```

Adapters are stateless and never touch USB. Existing ONI transports (WinUSB, HID, SCSI pass-through) remain the only hardware code. The two physically verified panels keep their reviewed encoders/senders (`encode_5408`, `encode_5302`, `GeneratedHardwareSender5408`); the new LY and HID Type 2 adapters produce byte-identical framing and are covered by regression tests against those contracts.

Status definitions: **VERIFIED** = validated on ONI hardware · **EXPERIMENTAL** = protocol fully specified, simulation-tested, community hardware reports exist or the vendor worker is documented; ONI hardware validation pending · **UNSUPPORTED** = identity known, but Windows transport or protocol evidence incomplete/contradictory; output disabled. A known VID/PID never makes a model VERIFIED.

## 3. Protocol families

### 3.1 SCSI LCD — 87CD:70DB, 0402:3922 (and 0416:5406 when it enumerates as a USBLCD disk)
- Transport: USB mass storage, Windows `IOCTL_SCSI_PASS_THROUGH_DIRECT` on the `USBLCD` disk.
- CDB: 16 bytes `<cmd:u32> 00×8 <len:u32>`, **no CRC** (the previous ONI reference appended a CRC32 → a 20-byte CDB, which exceeds the 16-byte pass-through limit; corrected).
- Init: poll `F5 00 00 00` READ 0xE100 → `poll[0]` = FBL (`$`/0x24 240×240, `2`/`3` 320×240, `d`/`e`/`f` 320×320); `A1 A2 A3 A4` at 4..7 = booting (retry after ~3 s). Then `F5 01 00 00` WRITE 0xE100 zeros once.
- Frames: `F5 01 01 <chunk>` WRITE, raw RGB565; 64 KiB chunks, or 0xE100 chunks for ≤76 800-pixel panels. Clear: `F5 01 04 00`.
- Pixel order: little-endian for FBL 36/37/50/52/53/58; big-endian for 320×320 (FBL 100–102) and SCSI FBL 51.
- No hardware brightness/rotation command: both are image-side.
- Not implemented on purpose: compressed boot-animation upload and NOR flash commands (firmware-writing).

### 3.2 HID Type 2 — 0416:5302
- Windows HID, OUT 0x02 / IN 0x83, 512-byte reports (report ID 0 stripped → 36 protocol bytes read).
- Handshake: `DA DB DC DD` + 8×00 + `01` at 12, 512 bytes. Reply: magic echo, `01` at 12, SUB = [4], PM = [5], `0x10` at 16 → serial [20:36]. Short 8-byte streaming-firmware replies are accepted on magic alone; PM 0 never identifies a panel.
- PM → FBL: PM equals FBL unless overridden (5→50, 7/14→64, 9–20→224, 32→100, 63/64→114, 65/66/68/69→192); FBL 224/192 disambiguated by PM.
- Frame: 20-byte header `DA DB DC DD 02 00 <fmt> 00 <w> <h> 02 00 00 00 <len>`, fmt 0 = JPEG / 1 = RGB565 (vendor writes 240×320 for every RGB565 frame), padded to 512 and sent as 512-byte reports, no ACK.
- **Corrections** vs the previous ONI table (vendor ladder): PM 0x32/0x35 are 320×240 RGB565-LE (were 320×320 JPEG), PM 0x31 is RGB565-BE, PM 0x64/0x65 are 320×320 RGB565-BE (were JPEG); RGB565 frame header now follows the vendor constant; reply status byte 12 is now validated.

### 3.3 HID Type 3 / F5 — 0416:5406 (WinUSB on Windows), 0418:5303, 0418:5304
- 0416:5406: WinUSB OUT 0x02 / IN 0x81 (vendor `ThreadSendDeviceDataALi`).
- Handshake 1040 bytes: `F5 00 01 00 BC FF B6 C8 00 00 00 00 00 04 00 00` + 1024×00; reply 1024 bytes; identity `reply[0]` ∈ {0x36 → 320×240 (153 600 B), 0x65/0x66 → 320×320 (204 800 B)}; serial `reply[10:14]`.
- Frame: `F5 01 01 00 BC FF B6 C8 00 00 00 00 <len>` + RGB565 in one write, then a 16-byte ACK.
- 0418:5303/5304 (TARAN ARMS): only the Linux project assumes F5; no Windows report contract and no hardware report → **UNSUPPORTED**, output disabled.
- Correction: 320×320 F5 panels are RGB565 big-endian (previously little-endian); a third identity 0x66 is now recognised.

### 3.4 Standard USB Bulk ("ChiZhu") — 87AD:70DB
- WinUSB vendor interface, one bulk OUT + one bulk IN (pipes discovered and bound by ONI, 512-byte max packet enforced).
- Handshake 64 bytes: `12 34 56 78`, `u32 1` at 56; reply ≤1024 bytes: PM = [24] (0 = no panel), **SUB = [36]**, firmware id ASCII [4:20] (`SSCRM-V1/V3/V4`, `SPISCRM-V2`), `A1 A2 A3 A4` = booting.
- Correction: SUB was read from offset 28 (InfoPanel). The vendor worker forwards [36]; the real Frozen Warframe Ultra capture ([36]=1 → PM 6 / SUB 1 = Ultra) and trvision both confirm 36.
- Frame: 64-byte header (magic, cmd 2 JPEG / 3 RGB565, w, h, `u32 2` at 56, len at 60) + payload, written in 16 KiB pieces, ZLP when the total is a multiple of 512. RGB565 only for PM 32 and 50 (big-endian). The panel blanks when frames stop.
- Unknown PMs are fail-closed (the vendor app would default to 480×480).

### 3.5 LY / LY1 chunked bulk — 0416:5408 (LY), 0416:5409 (LY1)
- LY: WinUSB OUT 0x09 / IN 0x81; LY1: OUT 0x02 / IN 0x81.
- Handshake `02 FF 00 00 00 00 00 00 01` + zeros: 2048 B (LY) / 512 B (LY1); reply 512 / 511 B, valid when `03 FF` … `01` at 8; id [16:20].
- PM: LY `64 + reply[20]` (≤3 → 1), SUB `reply[22]+1`; LY1 `49 + reply[20]`, SUB `reply[22]`; then the bulk ladder.
- Frame: 496-byte slices behind 16-byte headers `01 FF <total:u32> <slice:u16> <kind> <count:u16> <index:u16> 00 00 00`, kind 1 (LY) / 2 (LY1), `count = len // 496 + 1`; LY pads to a multiple of 4 blocks and writes 4096-byte bursts, then a 512-byte ACK starting `03 FF`; LY1 streams unpadded blocks and reads a 511-byte ACK.
- Corrections: chunk count now matches the verified encoder (`len//496+1`; the reference used a ceiling); LY1 geometry is derived from its PM instead of being hard-coded; unobserved LY `reply[20]=0` is fail-closed.
- **Known conflict, kept explicit:** for LY `reply[20]=5` the vendor ladder gives PM 69 = 1920×440, whereas InfoPanel and the manufacturer specification describe the Trofeo Vision 11.3" as 1920×400. ONI keeps the 11.3" at 1920×400 (EXPERIMENTAL) and flags it for hardware validation.

### 3.6 LED protocol (separate, not integrated)
0416:8001 "Digital" coolers use 64-byte HID reports: `DA DB DC DD` handshake → PM selects the LED style; command 2 carries `[R,G,B] × LED count` (each channel ×0.4). It is registered only so discovery recognises and ignores it; it is not an LCD and is never routed to an LCD adapter.

## 4. Supported resolutions and hardware revisions

Resolutions on the published ladder: 240×240, 320×176, 320×240, 320×320, 360×360, 480×480, 640×172, 640×480, 800×480, 854×480, 960×320, 960×540, 1280×480, 1600×720, 1920×440, 1920×462; plus 1920×400 (Trofeo Vision 11.3", see conflict). 6.67" Wonder/Rainbow/Levita panels (2400×1080 native) are driven at 1600×720.

Hardware revisions sharing one VID/PID are told apart only by the handshake: 0416:5302 by PM/SUB (FW SE vs LM26 at PM 0x3A), 87AD:70DB by PM/SUB and firmware id, 0416:5408 by `reply[20]` (9.16" v1/v2, 1280×480, 11.3"), SCSI by poll code, F5 by identity byte. Rotated RGB565 panels (320×240 class) are transmitted as a 240×320 raster; the exact rotation direction is not yet hardware-validated.

## 5. Implementation status

| Family | Adapter | Windows transport | Handshake ID | Frames | ACK | Status |
|---|---|---|---|---|---|---|
| SCSI | `scsi.py` | SCSI pass-through (`windows_scsi.py`) | poll code + boot retry | 64 KiB / 0xE100 chunks | none | EXPERIMENTAL |
| HID Type 2 | `hid_type2.py` | HID (`windows_hid.py`) | PM/SUB, serial | 512-byte reports | none | VERIFIED (PM 128 Trofeo 6.86"), others EXPERIMENTAL |
| HID Type 3 / F5 | `hid_type3_f5.py` | WinUSB (0416:5406) | identity byte, serial | single write | 16 B | EXPERIMENTAL (0416:5406); UNSUPPORTED (0418:5303/5304) |
| Standard bulk | `bulk.py` | WinUSB | PM/SUB/firmware id, boot | 16 KiB + ZLP | none | EXPERIMENTAL |
| LY | `ly.py` | WinUSB | reply[20]/[22] → PM/SUB | 4096 B bursts | 512 B `03 FF` | VERIFIED (9.16" v1), others EXPERIMENTAL |
| LY1 | `ly.py` | WinUSB | 49+reply[20] | 512 B blocks | 511 B `03 FF` | EXPERIMENTAL |
| LED | — | — | — | — | — | out of scope (recognised, ignored) |

Catalogue: 135 runtime models (2 VERIFIED, 127 EXPERIMENTAL, 6 UNSUPPORTED); the user-facing catalogue grows from 119 to 127 rows (unnamed ladder entries are grouped into one family row per VID/PID instead of inflating the list).

## 6. Automated validation (simulation only)

`tests/test_thermalright_protocols.py` (68 tests): packet construction and parsing per family, handshake simulation, PM/SUB/identity → model, profile mapping, chunking and ACK validation, invalid replies, boot signatures, disconnect mid-frame and during ACK (sessions close and reopen cleanly), SCSI boot retry and close-on-failure, and regression against the verified 5408/5302 framing and registry contracts. Existing reference tests were corrected where they encoded contradicted facts (SCSI 20-byte CDB, ChiZhu SUB offset 28, LY1 hard-coded geometry, HID replies without status byte, catalogue row count).

Windows regression (PC, Qt offscreen, one process per module): before the change 88 modules passed, 10 failed and 1 timed out; after it 90 passed, 9 failed and 1 timed out, with 967 tests run against 899 before. The failing modules are the same pre-existing ones, and each is missing private captures or `config/device-allowlist.json`. The timeout was `test_celestial`: the Celestial Studio target switch, added on 2026-11-17, opens a modal "scale layout?" question that blocked off-screen runs. The test now answers that question and also asserts that the canvas switches to 0416:5302. All 17 Celestial tests pass, and the UI lock passes. Candidate build `dist-candidate/20261122-032153` (SHA-256 `139edb4455da18226fa01f0bee392f4c8297de9a050cabe4f97b80d1b16bd782`) passed its isolated packaged smoke test.

**No physical validation was performed in this change.** The ONI final check on the two real LCDs was skipped because the user's daily ONI instance was running, and ONI is never closed without asking. No physical USB disconnect test was performed.

## 7. Models requiring physical hardware validation

Everything except the Trofeo Vision 9.16" (0416:5408, reply[20]=1) and 6.86" (0416:5302, PM 128). Highest value first:
1. 87AD:70DB ChiZhu bulk — Grand/Hyper/Peerless/Mjolnir Vision 360, Phantom Spirit 120 Vision EVO, Wonder/Rainbow/Levita 6.67", Frozen Warframe Ultra/Pro, TL-M10, LM/LF/LD/LC/PC families (community reports exist; ONI never ran them).
2. 0416:5302 other PMs — Frozen Warframe SE / LM26 (PM 0x3A), Assassin Spirit 120 Vision (0x24), BA120 (0x34), LC5 (0x36), Elite Vision 9.16" (0x41), 320×320 RGB565 panels (0x20, 0x64, 0x65): pixel order and 240×320 RGB header.
3. SCSI 87CD:70DB / 0402:3922 — 16-byte CDB path on Windows, byte order per poll code, rotation direction of 320×240 panels.
4. 0416:5406 F5 — 0x36/0x65/0x66 panels, BE byte order, ACK behaviour.
5. 0416:5408 variants — 9.16" v2 (reply[20]=2/3; one public capture shows a 9.16" answering 2), 1280×480 (4), 11.3" (5, geometry conflict).
6. 0416:5409 LY1 — no public hardware report at all.
7. 0418:5303 / 0418:5304 — need a Windows HID report capture before any output can be enabled.

## Appendix A — VID/PID → model compatibility matrix

| VID:PID | Family | Model | Selector | Native | Wire raster | Pixels | Status |
|---|---|---|---|---|---|---|---|
| 0402:3922 | scsi | Frozen Warframe / Elite Vision 360 2.73" 240x240 | code 0x24 | 240x240 | 240x240 | rgb565-le | EXPERIMENTAL |
| 0402:3922 | scsi | Frozen Warframe / Elite Vision 360 2.73" 240x240 | code 0x25 | 240x240 | 240x240 | rgb565-le | EXPERIMENTAL |
| 0402:3922 | scsi | Frozen Warframe / Elite Vision 360 2.73" 320x240 | code 0x32 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0402:3922 | scsi | Frozen Warframe / Elite Vision 360 2.73" 320x240 | code 0x33 | 320x240 | 240x320 | rgb565-be | EXPERIMENTAL |
| 0402:3922 | scsi | Frozen Warframe / Elite Vision 360 2.73" 320x240 | code 0x34 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0402:3922 | scsi | Frozen Warframe / Elite Vision 360 2.73" 320x240 | code 0x35 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0402:3922 | scsi | Frozen Warframe / Elite Vision 360 2.73" 320x240 | code 0x3a | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0402:3922 | scsi | Frozen Warframe / Elite Vision 360 2.73" | code 0x64 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 0402:3922 | scsi | Frozen Warframe / Elite Vision 360 2.73" 320x320 | code 0x65 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 0402:3922 | scsi | Frozen Warframe / Elite Vision 360 2.73" 320x320 | code 0x66 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 320x240 (PM 5) | PM 5 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 640x480 (PM 7) | PM 7 | 640x480 | 640x480 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 854x480 (PM 9) | PM 9 | 854x480 | 854x480 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Trofeo Vision 960x540 | PM 10 | 960x540 | 960x540 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 854x480 (PM 11) | PM 11 | 854x480 | 854x480 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Trofeo Vision 800x480 | PM 12 | 800x480 | 800x480 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 960x320 (PM 13) | PM 13 | 960x320 | 960x320 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 640x480 (PM 14) | PM 14 | 640x480 | 640x480 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 640x172 (PM 15) | PM 15 | 640x172 | 640x172 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 960x540 (PM 16) | PM 16 | 960x540 | 960x540 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 960x320 (PM 17) | PM 17 | 960x320 | 960x320 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 960x320 (PM 18) | PM 18 | 960x320 | 960x320 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 854x480 (PM 20) | PM 20 | 854x480 | 854x480 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Trofeo Vision 320x320 | PM 32 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Assassin Spirit 120 Vision 1.54" | PM 36 | 240x240 | 240x240 | rgb565-le | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 240x240 (PM 37) | PM 37 | 240x240 | 240x240 | rgb565-le | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Frozen Warframe (FBL 49) | PM 49 | 320x240 | 240x320 | rgb565-be | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Frozen Warframe (FBL 50) | PM 50 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Frozen Warframe (FBL 51) | PM 51 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0416:5302 | hid-type2 | BA120 Vision 2.4" | PM 52 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0416:5302 | hid-type2 | LF20 | PM 53 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0416:5302 | hid-type2 | LC5 | PM 54 | 360x360 | 360x360 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Frozen Warframe SE | PM 58 SUB 0 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0416:5302 | hid-type2 | LM26 | PM 58 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 320x176 (PM 60) | PM 60 | 320x176 | 176x320 | rgb565-le | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 1600x720 (PM 63) | PM 63 | 1600x720 | 1600x720 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Trofeo Vision 1600x720 | PM 64 | 1600x720 | 1600x720 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Elite Vision 9.16" | PM 65 | 1920x462 | 1920x462 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 1920x462 (PM 66) | PM 66 | 1920x462 | 1920x462 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 1280x480 (PM 68) | PM 68 | 1280x480 | 1280x480 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 1920x440 (PM 69) | PM 69 | 1920x440 | 1920x440 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 480x480 (PM 72) | PM 72 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Frozen Warframe Pro (HID) | PM 100 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Elite Vision (HID) | PM 101 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 320x320 (PM 102) | PM 102 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 1600x720 (PM 114) | PM 114 | 1600x720 | 1600x720 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Trofeo Vision 6.86" | PM 128 id BP21940 | 1280x480 | 1280x480 | jpeg | VERIFIED |
| 0416:5302 | hid-type2 | Thermalright HID panel 480x480 (PM 129) | PM 129 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 1920x462 (PM 192) | PM 192 | 1920x462 | 1920x462 | jpeg | EXPERIMENTAL |
| 0416:5302 | hid-type2 | Thermalright HID panel 854x480 (PM 224) | PM 224 | 854x480 | 854x480 | jpeg | EXPERIMENTAL |
| 0416:5406 | hid-type3-f5 | ALi Vision 320x240 (F5) | code 0x36 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0416:5406 | hid-type3-f5 | ALi Vision 320x320 (F5) | code 0x65 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 0416:5406 | hid-type3-f5 | ALi Vision 320x320 (F5, 0x66) | code 0x66 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 0416:5406 | scsi | Thermalright AIO LCD (SCSI) 240x240 | code 0x24 | 240x240 | 240x240 | rgb565-le | EXPERIMENTAL |
| 0416:5406 | scsi | Thermalright AIO LCD (SCSI) 240x240 | code 0x25 | 240x240 | 240x240 | rgb565-le | EXPERIMENTAL |
| 0416:5406 | scsi | Thermalright AIO LCD (SCSI) 320x240 | code 0x32 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0416:5406 | scsi | Thermalright AIO LCD (SCSI) 320x240 | code 0x33 | 320x240 | 240x320 | rgb565-be | EXPERIMENTAL |
| 0416:5406 | scsi | Thermalright AIO LCD (SCSI) 320x240 | code 0x34 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0416:5406 | scsi | Thermalright AIO LCD (SCSI) 320x240 | code 0x35 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0416:5406 | scsi | Thermalright AIO LCD (SCSI) 320x240 | code 0x3a | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 0416:5406 | scsi | Thermalright AIO LCD (SCSI) | code 0x64 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 0416:5406 | scsi | Thermalright AIO LCD (SCSI) 320x320 | code 0x65 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 0416:5406 | scsi | Thermalright AIO LCD (SCSI) 320x320 | code 0x66 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 0416:5408 | ly-bulk | Trofeo Vision 9.16" | PM 65 raw20=1 | 1920x480 | 1920x462 | jpeg | VERIFIED |
| 0416:5408 | ly-bulk | Trofeo Vision 9.16" v2 | PM 65 raw20=2 | 1920x480 | 1920x462 | jpeg | EXPERIMENTAL |
| 0416:5408 | ly-bulk | Trofeo LY panel 1280x480 (PM 68) | PM 68 raw20=4 | 1280x480 | 1280x480 | jpeg | EXPERIMENTAL |
| 0416:5408 | ly-bulk | Trofeo Vision 11.3" | PM 69 raw20=5 | 1920x400 | 1920x400 | jpeg | EXPERIMENTAL |
| 0416:5409 | ly1-bulk | Trofeo LY1 panel 1600x720 (PM 63) | PM 63 | 1600x720 | 1600x720 | jpeg | EXPERIMENTAL |
| 0416:5409 | ly1-bulk | Trofeo LY1 panel 1600x720 (PM 64) | PM 64 | 1600x720 | 1600x720 | jpeg | EXPERIMENTAL |
| 0416:5409 | ly1-bulk | Trofeo Vision 9.16" LY1 | PM 65 | 1920x462 | 1920x462 | jpeg | EXPERIMENTAL |
| 0416:5409 | ly1-bulk | Trofeo LY1 panel 1920x462 (PM 66) | PM 66 | 1920x462 | 1920x462 | jpeg | EXPERIMENTAL |
| 0416:5409 | ly1-bulk | Trofeo LY1 panel 1280x480 (PM 68) | PM 68 | 1280x480 | 1280x480 | jpeg | EXPERIMENTAL |
| 0416:5409 | ly1-bulk | Trofeo LY1 panel 1920x440 (PM 69) | PM 69 | 1920x440 | 1920x440 | jpeg | EXPERIMENTAL |
| 0418:5303 | hid-type3-f5 | TARAN ARMS 0418:5303 320x240 | code 0x36 | 320x240 | 240x320 | rgb565-le | UNSUPPORTED |
| 0418:5303 | hid-type3-f5 | TARAN ARMS 0418:5303 320x320 | code 0x65 | 320x320 | 320x320 | rgb565-be | UNSUPPORTED |
| 0418:5303 | hid-type3-f5 | TARAN ARMS 0418:5303 320x320 | code 0x66 | 320x320 | 320x320 | rgb565-be | UNSUPPORTED |
| 0418:5304 | hid-type3-f5 | TARAN ARMS 0418:5304 320x240 | code 0x36 | 320x240 | 240x320 | rgb565-le | UNSUPPORTED |
| 0418:5304 | hid-type3-f5 | TARAN ARMS 0418:5304 320x320 | code 0x65 | 320x320 | 320x320 | rgb565-be | UNSUPPORTED |
| 0418:5304 | hid-type3-f5 | TARAN ARMS 0418:5304 320x320 | code 0x66 | 320x320 | 320x320 | rgb565-be | UNSUPPORTED |
| 87ad:70db | bulk-chizhu | Grand / Hydro / Hyper / Peerless Vision 240/360 | id SSCRM-V1 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | TL-M10 Vision | id SSCRM-V4 | 1920x462 | 1920x462 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Wonder Vision 360 6.67" | SUB 1 id SSCRM-V3 | 2400x1080 | 1600x720 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Rainbow Vision 360 6.67" | SUB 2 id SSCRM-V3 | 2400x1080 | 1600x720 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Levita Vision 360 6.67" | SUB 3 id SSCRM-V3 | 2400x1080 | 1600x720 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Thermalright 320x320 (SPISCRM-V2) | SUB 32 id SPISCRM-V2 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Wonder Vision 360 6.67" | SUB 32 id SSCRM-V3 | 2400x1080 | 1600x720 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Core Vision | PM 3 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Hyper Vision | PM 4 SUB 1 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | RP130 Vision | PM 4 SUB 2 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LM16 SE | PM 4 SUB 3 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LF10V | PM 4 SUB 4 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LM19 SE | PM 4 SUB 5 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Phantom Spirit 120 Vision EVO | PM 4 SUB 46 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Mjolnir Vision | PM 5 | 320x240 | 320x240 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Frozen Vision V2 | PM 6 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Frozen Warframe Ultra | PM 6 SUB 1 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Stream Vision | PM 7 SUB 1 | 640x480 | 640x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Mjolnir Vision Pro | PM 7 SUB 2 | 640x480 | 640x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LC2JD | PM 9 | 854x480 | 854x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LC3 | PM 10 | 960x540 | 960x540 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LF16 | PM 10 SUB 5 | 960x540 | 960x540 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LF18 | PM 10 SUB 6 | 960x540 | 960x540 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LD6 | PM 10 SUB 7 | 960x540 | 960x540 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LF19 | PM 11 | 854x480 | 854x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LD8 | PM 11 SUB 6 | 854x480 | 854x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LF17 | PM 12 | 800x480 | 800x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | PC1 | PM 13 | 960x320 | 960x320 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LC8 | PM 15 | 640x172 | 640x172 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LC7 | PM 15 SUB 1 | 640x172 | 640x172 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | CZ2 | PM 16 | 960x540 | 960x540 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LC9 | PM 17 SUB 2 | 960x320 | 960x320 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | ChiZhu panel 960x320 (PM 18) | PM 18 | 960x320 | 960x320 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | ChiZhu panel 854x480 (PM 20) | PM 20 | 854x480 | 854x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | ChiZhu Vision 320x320 | PM 32 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | ChiZhu panel 320x240 (PM 50) | PM 50 | 320x240 | 240x320 | rgb565-be | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LM22 | PM 63 SUB 1 | 1600x720 | 1600x720 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LM27 | PM 63 SUB 2 | 1600x720 | 1600x720 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LM30 | PM 63 SUB 3 | 1600x720 | 1600x720 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LF14 | PM 65 SUB 1 | 1920x462 | 1920x462 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LD7 | PM 65 SUB 3 | 1920x462 | 1920x462 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LD10 | PM 65 SUB 4 | 1920x462 | 1920x462 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LM24 | PM 68 | 1280x480 | 1280x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LD9 | PM 69 SUB 2 | 1920x440 | 1920x440 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | LM24 | PM 128 | 1280x480 | 1280x480 | jpeg | EXPERIMENTAL |
| 87ad:70db | bulk-chizhu | Grand Vision | PM 129 | 480x480 | 480x480 | jpeg | EXPERIMENTAL |
| 87cd:70db | scsi | Thermalright LCD (SCSI) 240x240 | code 0x24 | 240x240 | 240x240 | rgb565-le | EXPERIMENTAL |
| 87cd:70db | scsi | Thermalright LCD (SCSI) 240x240 | code 0x25 | 240x240 | 240x240 | rgb565-le | EXPERIMENTAL |
| 87cd:70db | scsi | Thermalright LCD (SCSI) 320x240 | code 0x32 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 87cd:70db | scsi | Thermalright LCD (SCSI) 320x240 | code 0x33 | 320x240 | 240x320 | rgb565-be | EXPERIMENTAL |
| 87cd:70db | scsi | Thermalright LCD (SCSI) 320x240 | code 0x34 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 87cd:70db | scsi | Thermalright LCD (SCSI) 320x240 | code 0x35 | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 87cd:70db | scsi | Thermalright LCD (SCSI) 320x240 | code 0x3a | 320x240 | 240x320 | rgb565-le | EXPERIMENTAL |
| 87cd:70db | scsi | Thermalright LCD (SCSI) | code 0x64 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 87cd:70db | scsi | Thermalright LCD (SCSI) 320x320 | code 0x65 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |
| 87cd:70db | scsi | Thermalright LCD (SCSI) 320x320 | code 0x66 | 320x320 | 320x320 | rgb565-be | EXPERIMENTAL |