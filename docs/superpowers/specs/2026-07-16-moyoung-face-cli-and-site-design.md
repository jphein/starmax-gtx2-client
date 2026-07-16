# MoYoung-v2 face CLI + field-reference site — design

**Date:** 2026-07-16 · **Watch:** MOY-ERJ3-2.0.7 (MOYOUNG-V2, Realtek RTL8762-class, adv name `TG38`)
**Goal:** a `starmax-client`-style CLI to *verify custom watch-face flashing* over BT, plus a
`gtx2-face-builder`-style website documenting which fields can be embedded in a face.

Scope is deliberately narrow (YAGNI): **verify flashing works** + **document the fields**.
No face-authoring GUI, no firmware OTA (that stays the separate Tier-2 recon).

## Background (established this session)

- Watch exposes the **MoYoung protocol on GATT service `0xFEEA`**. Verified live on-glass.
- Manufacturer characteristic `0x2A29` reads `MOYOUNG-V2`; software rev `0x2A28` = `MOY-ERJ3-2.0.7`.
- Face-upload protocol is proven by VicGuy/DaFup (Python/bleak, GPLv3) and david47k/dawft
  (face binary format). We reimplement from the documented byte sequences (opcodes are facts);
  DaFup/dawft credited.
- Screen is **240×280** (matches dawft example faces → the sample will render correctly).

## Deliverable 1 — `moyoung-client/` Python package

Sibling of `starmax-client/`, own bleak venv, same shape.

| Module | Responsibility |
|---|---|
| `transport.py` | scan (filter on `MOYOUNG-V2` manufacturer, not adv name), connect, verify manufacturer, expose `0xFEEA` chars: `fee2` control (write-no-resp), `fee6` data (write-no-resp), `fee3` notify |
| `faceupload.py` | transfer engine: 512-B chunking → start `feea200974`+len(4B BE) → stream on `fee6` → await `feea200974ff` ack → finish `feea20097400000000` → `feea200ab41130040000` → activate `feea200619`+slot. Background variant uses opcode `6e`. |
| `facefmt.py` | parse a face `.bin` header (fileID 0x04/0x81/0x84, dataCount, blobCount) + list embedded field types via the dawft type table; used by `inspect` and to feed the site |
| `cli.py` | subcommands: `scan`, `info` (DIS + GATT dump), `inspect FILE`, `list-fields`, `upload-face FILE [--slot N]`, `upload-bg FILE` |
| `tests/` | byte-exact unit tests for every command-frame builder + the chunker (no hardware); mirrors `starmax-client` framing tests |

**Protocol frame** (observed): `fe ea 20 <len> <opcode> [payload]`. Constants captured verbatim
from DaFup so our builders are testable against known-good bytes.

**Verify step:** compile dawft (`make`), pack `example1/` → `.bin`, `upload-face` it to the watch,
confirm the transfer completes (ack) and the face appears on-glass.

## Deliverable 2 — `site/moyoung-face-builder.html`

Mirror `site/gtx2-face-builder.html`: same CSS custom-property theme (dark/light via
`prefers-color-scheme`), inline-SVG favicon, hero + rectangular watch preview canvas, field-matrix
table, callouts, numbered step-list. Linked from `site/index.html`.

Content:
- Hero: **rectangular** 240×280 watch preview (GTX2 was round) with a few toggleable fields.
- **Field reference matrix** — full dawft type table grouped: time (digital + analog hands), date,
  activity (steps/HR/kcal/distance w/ alignments + progress-bars + logos), battery, weather temp,
  connectivity (BT link), animations, backgrounds.
- Upload-flow section: the `0xFEEA` handshake as numbered steps.
- "How this differs from GTX2" callout: different SoC (Realtek vs Actions), MoYoung face format
  (Type A/B/C), firmware is control-only.

## Out of scope / future

- Firmware OTA / custom firmware (Tier-2): gated on whether the stock OTA image is signed.
- Face authoring/design GUI.
- Gadgetbridge coordinator (already exists upstream for control/sync).
