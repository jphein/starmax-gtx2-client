# Starmax GTX2 → Gadgetbridge

Reverse-engineering the **Starmax GTX2** smartwatch (vendor app "Runmefit", sold rebranded e.g. "Wesocfit") and building a **Gadgetbridge** device coordinator so it works without the vendor app. Greenfield — Gadgetbridge had no Starmax/Runmefit support.

**Hardware:** Actions Technology ATS3085 (Cortex-M4F, BT 5.3), 16MB QSPI flash, 1.43" AMOLED. Advertises as `GTX2-****`. Runs **Zephyr + LVGL**.

## Status

| Phase | State |
|---|---|
| BLE capture (pairing, notifications, HR/SpO2, weather/alarm, health sync, GPS workout, firmware OTA) | ✅ done |
| Protocol decode — transport, framing, CRC, MVP opcodes | ✅ done |
| Protocol decode — full opcode/message map | 🔟 in progress |
| Firmware image recovered + DFU transfer decoded | ✅ done |
| Gadgetbridge `starmax` coordinator | ✅ hardware-verified on-phone — steps/distance/SpO2/stress/HRV/daily-HR/workouts display (branch `feat/starmax-gtx2`, held local) |
| Health-data sync (all categories {0,1,2,3,4,5,7}) + weather | ✅ done — decoded + live-confirmed; see [`docs/health-metrics.md`](docs/health-metrics.md) |
| Upstream (Codeberg issue + PR) | ⬜ pending (needs capture sanitization) |

## Protocol at a glance

- **Transport:** a **custom GATT command service `0x0FF0`** (`00000ff0-…`), **not** Nordic UART. Write (app→watch) char `0x0001` at ATT handle `0x0026`; notify (watch→app) char `0x0002` at `0x0028`. (The Runmefit SDK declares NUS-style UUIDs, but the firmware exposes `0x0FF0` instead.)
- **Framing:** `0xC1 | seq | dir | 0x01 | flag | opcode | len | 00000000 | protobuf | CRC16-LE`. `0xC3` = continuation fragment; `0xD2` = separate bulk channel (firmware + watch-face blobs).
- **CRC:** CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF), whole frame, little-endian.
- **Payload:** protobuf. Not encrypted. Key opcodes: `0x01` device-info/bind, `0x02` set-time, `0x11`/`0x13` notification (with text), `0x16` watch-face list.
- **Firmware/DFU:** raw image streamed on the `0xD2` channel in 234-byte chunks. Retail image is a Zephyr build; OTA served (no auth) from `runmefitserver.com` / `runmefit.cn`.

## Repo layout

- `gtx2-gadgetbridge-brief.md` — original task briefing.
- `docs/`
  - `runmefit-sdk-opcodes.md` — Runmefit iOS SDK header opcode map (the "Rosetta stone").
  - `gadgetbridge-architecture.md` — Gadgetbridge device-support architecture + template (GloryFit) + file checklist.
  - `decode-notes.md` — decoded protocol (framing, CRC, envelope, opcodes, DFU). **Source of truth.**
  - `protocol-spec.md` — full opcode/message reference *(being generated)*.
  - `capture-guide.md` — how the BLE capture was done.
  - `related-work-d6flasher.md` — atc1441 tooling relevance *(being generated)*.
- `scripts/pull-btsnoop.sh` — non-root btsnoop retrieval via `adb bugreport`.
- `captures/` *(gitignored)* — raw btsnoop logs + bugreport zips. **Local only — contain personal data.**
- `firmware/` *(gitignored)* — recovered OTA image.
- `Gadgetbridge/`, `RunmefitSDKDemo/` *(gitignored)* — cloned reference repos. The coordinator is developed in the Gadgetbridge clone on branch `feat/starmax-gtx2`.

## ⚠️ Privacy

The `captures/` contain real personal data (notification text, account info, watch MAC). **Sanitize before** attaching anything to a public Codeberg issue/PR.
