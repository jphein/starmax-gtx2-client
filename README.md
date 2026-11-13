# Starmax GTX2 — clean-room BLE client & Gadgetbridge coordinator

![tests](https://img.shields.io/badge/tests-414%20passing-brightgreen)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![transport](https://img.shields.io/badge/BLE-custom%200x0FF0%20GATT-informational)
![vendor app](https://img.shields.io/badge/vendor%20app-not%20required-success)
![license](https://img.shields.io/badge/license-clean--room%20RE-lightgrey)

**Drive the Starmax GTX2 smartwatch with no vendor app and no cloud account.** This is a
clean-room reverse-engineering of the GTX2's Bluetooth-LE protocol (vendor app "Runmefit"; sold
rebranded as Wesocfit and others), turned into two things:

- a **standalone Python client** — `starmax` — that pairs, syncs health, pushes weather, and
  installs custom watch faces straight from Linux; and
- a **Gadgetbridge coordinator** (clean-room, Codeberg-bound) that makes the watch a first-class
  Gadgetbridge device — **hardware-verified on a phone**.

Gadgetbridge had zero Starmax/Runmefit support before this — it's greenfield.

<p align="center">
  <a href="site/index.html"><img src="docs/img/site-dashboard.png" alt="Starmax GTX2 control & status dashboard" width="720"></a>
  <br><em>The live status &amp; control dashboard (<code>site/index.html</code>) — see <a href="#live-pages">Live pages</a>.</em>
</p>

---

## Table of contents

- [Live pages](#live-pages)
- [What works](#what-works)
- [Investigated &amp; closed](#investigated--closed)
- [Quick start](#quick-start)
- [Two lanes](#two-lanes)
- [Protocol &amp; hardware](#protocol--hardware)
- [Docs](#docs)
- [Repo layout](#repo-layout)
- [Privacy &amp; clean-room rules](#privacy--clean-room-rules)

---

## Live pages

Two self-contained pages ship in the repo — open either straight from disk, no server needed.

### Status &amp; control dashboard — `site/index.html`

```bash
xdg-open site/index.html
```

A live-rendered GTX2 (a canvas watch cycling real faces + activity rings) wired to a **control
surface** that maps each button to a real `starmax` command (cycle face, sync health, push weather,
notify, find, set time). Below it: a "how complete is it?" delivery gauge, the full **capability
matrix** for both lanes, the **investigated-&-closed** findings, and compact protocol + hardware
panels — the visual companion to this README, everything here rendered. *(Shown at the top.)*

### Teardown walkthrough — `site/teardown.html`

```bash
xdg-open site/teardown.html
```

<p align="center">
  <a href="site/teardown.html"><img src="docs/img/site-teardown.png" alt="Guided GTX2 teardown walkthrough" width="720"></a>
</p>

A step-by-step guide to safely opening a **spare** GTX2 and finding a firmware-recovery path (feeds
the reopened [CFW track](#two-lanes), #17/#29): a safety **verdict** ("conditional GO — spare only"),
the non-negotiable **"no custom flash until backup + restore is proven"** gate, an **inspect-first**
open method (decide the seam from the *closed* unit, don't guess), a **tickable 12-shot photo list
with saved progress** (localStorage), the recovery-pad hunt (SWD / UART / external SPI-NOR), and the
**R1→R4 recovery sequence**. Chip references throughout.

---

## What works

Everything the watch exposes over BLE is decoded and driveable. The **CLI** column is the standalone
`starmax` client; **GB** is the Gadgetbridge coordinator, ✅-marked where it's been **verified live
on a phone (2026-07-12)**.

| Capability | CLI | GB (on phone) | Notes |
|---|:---:|:---:|---|
| Bind · activate · set-time | ✅ | ✅ | full vendor setup handshake replayed |
| Daily **steps / distance / calories** | ✅ | ✅ verified | category 5; step total live-matched the watch face |
| **Heart rate** (daily + workout curve) | ✅ | ✅ verified | cat 0 sparse resting + dense workout HR |
| **SpO₂** (blood oxygen) | ✅ | ✅ verified | category 2 |
| **Stress** | ✅ | ✅ verified | category 1 |
| **HRV** | ✅ | ✅ verified | category 7 |
| **Workouts** (summary + HR trail) | ✅ | ✅ verified | category 4, KLV record |
| **Health-history sync** | ✅ | ✅ | `0x0e` per-category poll |
| **Weather push** | ✅ live | — | `0x12`; the watch's weather widget shows the pushed hi/lo |
| **Custom watch faces** (build + install) | ✅ live | — | transcode a ZIP → native container → `dial-push`, auto-activate |
| Find / buzz the watch | ✅ | ✅ | `0x18` |
| Notifications (`0x11`/`0x13`) | ⚠️ | ⚠️ | frame is byte-correct, but **display needs a classic-BT companion** — see below |

**Category map** (the watch's `syncType` enum): `0`=HR · `1`=stress · `2`=SpO₂ · `3`=sleep ·
`4`=workout · `5`=activity · `7`=HRV. Full per-metric decode: [`docs/health-metrics.md`](docs/health-metrics.md).

### Four surfaces

The same watch, four ways to drive it: the vendor's **stock app** (Runmefit), the **CLI**
(`starmax` + `gtx2-bridge`), the **Gadgetbridge** fork, and **Home Assistant** with its ESP32-C3
room nodes. Every row is capture- (`CAP`) or live-backed (`LIVE`), never SDK-derived.
⏳ = in flight, not done.

| Capability | Stock app | CLI | Gadgetbridge | HA + nodes | Basis |
|---|:---:|:---:|:---:|:---:|:---:|
| Bind · activate · set time | ✅ | ✅ | ✅ | ✅ re-sync every 30 min | LIVE |
| Steps · HR · SpO₂ | ✅ | ✅ | ✅ | ✅ node sensors | LIVE |
| Stress · HRV · workouts | ✅ | ✅ | ✅ | ⚠️ host-bridge last resort | LIVE |
| Weather push | ✅ | ✅ | — | ✅ | LIVE |
| Custom watch faces | ✅ | ✅ | ⏳ #47 | ⏳ node dial-push #38 | CAP |
| Dial capacity · delete | — | ✅ | — | ⏳ #56, after node reflash | LIVE |
| Find / buzz | ✅ | ✅ | ✅ | ✅ | LIVE |
| Text notifications | ✅ | ❌ LE-only (#5) | ⚠️ expected, unverified | ❌ LE-only | LIVE |
| Rendered-face notification | — | ✅ | — | ✅ | CAP |
| Alarms | ✅ | ✅ | — | ✅ node only | CAP |
| Room presence | — | — | — | ✅ HA only | LIVE |

The asymmetries that matter: **text notifications need a classic-Bluetooth companion**, which only
the stock app and Android can be, so the LE-only CLI and nodes push a rendered notification *face*
instead; **room presence** exists only in Home Assistant. The full matrix, with notes, is on the
[dashboard page](site/index.html).

---

## Investigated &amp; closed

These were chased to a **definitive answer** — conclusions, not open gaps. The watch simply does not
expose them:

- **No GPS route / polyline.** Workouts store distance & pace only; two GPS-locked walks produced no
  track and the watch shows no map. The route is never retained.
- **No raw accelerometer over BLE.** The LIS2DH12's XYZ is chip-internal; stock firmware never puts
  it on the wire. (Reading it would need custom firmware — see the reopened CFW track.)
- **No live streaming.** Every live value is a *polled* request; there is no push/stream channel for
  sensor data. (The only watch-originated pushes are the `0x10` media/find-phone control channel.)
- **No blood pressure, no body energy.** Neither is in the watch's health-category set
  (`{0,1,2,3,4,5,7}`) — no sensor/source exists on this device.
- **Notifications need a classic-BT companion.** The `0x11`/`0x13` frames are byte-perfect, but on an
  LE-only link the watch shows *"enable in app"* — display is gated on a connected classic-Bluetooth
  companion (HFP), which an LE-only host can't be. Tracked; tabled.

---

## Quick start

```bash
cd starmax-client
pipx install .                 # installs the `starmax` command (+ '.[transcode]' for dial authoring)
```

> **Linux/BlueZ:** force the adapter **LE-only** first (`ControllerMode = le`, or
> `sudo btmgmt bredr off`) — the GTX2 is dual-mode and BlueZ otherwise grabs the classic transport
> and the `0x0FF0` command service goes missing. Details in
> [`starmax-client/README.md`](starmax-client/README.md).

```bash
starmax scan                                   # find the GTX2-**** watch
starmax pair --address <MAC>                   # bind + print the device descriptor
starmax activate                               # full setup handshake (enables features)
starmax sync-health                            # pull HR / SpO₂ / steps / sleep / workouts …
starmax sync-health --json > health.json       # the same, as one machine-readable JSON document
starmax weather --temp 22 --condition 6        # push weather (shows on the watch)
starmax dial-build myface.zip myface.bin       # transcode a dial ZIP → native container
starmax dial-push myface.bin                   # install a custom watch face + auto-activate
starmax commands --list                        # every command, grouped, with a sample frame
```

> **Coexistence:** the GTX2 is a **single-owner** peripheral — while a phone holds it, it stops
> advertising. Gadgetbridge (phone) and the CLI (Linux) **time-share** the watch; disconnect one
> before using the other.

---

## Two lanes

The findings feed two independent deliverables:

| Lane | Where | Status |
|---|---|---|
| **Standalone Python client** | this repo, [`starmax-client/`](starmax-client/) — `pipx install .` → `starmax` | shipped · **414 tests** · 40 module commands across 6 groups + 8 core verbs |
| **Gadgetbridge coordinator** | the `Gadgetbridge/` clone, branch `feat/starmax-gtx2` → **Codeberg** | clean-room · **hardware-verified on phone** · held local (upstream push JP-gated) |

The client may use any source; the **Gadgetbridge lane is strict clean-room** (captures + observed
behaviour only — no APK/decompile/schema). A **custom-firmware track** (raw-accel over BLE,
recovery-path) is a separate reopened investigation — issues
[#17](https://github.com/jphein/starmax-gtx2-client/issues/17) /
[#29](https://github.com/jphein/starmax-gtx2-client/issues/29).

---

## Protocol &amp; hardware

**Transport** — a **custom GATT command service `0x0FF0`** (`00000ff0-…`), **not** Nordic UART.
App→watch = write char `0x0001` (ATT handle `0x0026`); watch→app = notify char `0x0002` (`0x0028`).
The Runmefit SDK declares NUS-style UUIDs, but the firmware exposes `0x0FF0` instead.

**Framing** — `0xC1 | seq | dir | 0x01 | flag | opcode | LEN(16-bit LE) | 00 00 00 | protobuf`,
with a trailing **CRC-16/CCITT-FALSE** (LE) on watch→app protobuf frames. `0xC3` = continuation
fragment; `0xD2` = separate bulk plane (firmware + watch-face blobs).

| Opcode | Dir | Purpose |
|---|---|---|
| `0x01` | W+N | bind / device info |
| `0x02` | W | set time (tz-aware) |
| `0x03` | W | user profile + goals |
| `0x04` | W | feature / notification enable bitmap |
| `0x0e` | W+N | health switches (flag 0) · **history sync** (flag 1) |
| `0x11` / `0x13` | W | notification (detailed / summary) |
| `0x12` | W | weather push |
| `0x16` | W+N | watch-face / resource list |
| `0x18` | W | find / buzz |
| `0xD2` | bulk | firmware + watch-face transfer |

Full reference: [`docs/protocol-spec.md`](docs/protocol-spec.md) · health decode:
[`docs/health-metrics.md`](docs/health-metrics.md) · command reference:
[`starmax-client/docs/command-reference.md`](starmax-client/docs/command-reference.md).

**Hardware** — Actions **ATS3085(S4)** "Leopard" (Cortex-**M33**, BT 5.3), **XT25F128F** 16 MB
SPI-NOR, **WTM2101** RISC-V AI co-processor (its own firmware), **UC6228CI** GNSS receiver (the chip
the BLE bind reports as "chipset"), sensor stack **LIS2DH12** (accel) · **HX3918** (HR/SpO₂) ·
**QMC6308** (mag) · **SPL07-003** (baro), 466×466 MIPI-DSI AMOLED, ~390 mAh LiPo. Runs Zephyr + LVGL.
Teardown: [`docs/hardware-teardown-guide.md`](docs/hardware-teardown-guide.md).

---

## Docs

| Doc | What |
|---|---|
| [`docs/protocol-spec.md`](docs/protocol-spec.md) | Full opcode / message / framing reference (**source of truth**) |
| [`docs/health-metrics.md`](docs/health-metrics.md) | Category map, per-metric decode, availability verdicts |
| [`docs/decode-notes.md`](docs/decode-notes.md) | Transport, CRC, envelope, DFU decode notes |
| [`docs/watchface-install.md`](docs/watchface-install.md) · [`watchface-format.md`](docs/watchface-format.md) | Custom watch-face build + install |
| [`docs/firmware-dfu.md`](docs/firmware-dfu.md) | Firmware image + `0xD2` DFU transfer + CFW feasibility |
| [`docs/hardware-teardown-guide.md`](docs/hardware-teardown-guide.md) | Silicon, board, teardown shot-list |
| [`docs/hardware-comparison-esp32c6.md`](docs/hardware-comparison-esp32c6.md) | GTX2 vs. Waveshare ESP32-C6 watch — side-by-side BOM |
| [`docs/gadgetbridge-architecture.md`](docs/gadgetbridge-architecture.md) · [`gadgetbridge-patterns.md`](docs/gadgetbridge-patterns.md) | GB coordinator design + patterns |
| [`docs/runmefit-sdk-opcodes.md`](docs/runmefit-sdk-opcodes.md) | Runmefit SDK header opcode map (the "Rosetta stone") |
| [`docs/capture-guide.md`](docs/capture-guide.md) | How the BLE captures were taken |

---

## Repo layout

```
README.md                     this page
site/                         live local pages — index.html (status+control dashboard) + teardown.html (guided walkthrough)
docs/                         protocol / health / hardware / GB / firmware docs (+ img/)
starmax-client/               the standalone `starmax` Python client (pipx-installable)
  starmax_client/             transport-independent codec + auto-discovered command modules
  tests/                      414 offline tests (no BLE, real captured frames)
scripts/                      capture helpers (non-root btsnoop pull, dial/OTA (un)pack)
gtx2-gadgetbridge-brief.md    original task briefing
ha-bridge/                    HA-side gtx2 integration (custom_components/gtx2) + ESPHome proxy fleet
Gadgetbridge/  (gitignored)   the GB coordinator clone (branch feat/starmax-gtx2)
captures/, firmware/  (gitignored)  raw btsnoop + recovered OTA — LOCAL ONLY (personal data)
```

> **Moved out:** the MoYoung-v2 / Da Fit watch work (TG38 — client, HA integration, custom faces,
> face-builder site) now lives in its own project: [jphein/moyoung-watch](https://github.com/jphein/moyoung-watch)
> (`~/Projects/moyoung-watch`). History up to the split remains in this repo's log.

---

## Privacy &amp; clean-room rules

- **`captures/`, `firmware/`, and bugreport ZIPs are gitignored and local-only** — they contain
  real personal data (notification text, account info, watch MAC, biometrics). Sanitize before
  attaching anything to a public issue/PR.
- Committed tests use **synthetic / PII-free** vectors only.
- The **Gadgetbridge lane is strict clean-room**: captures + observed behaviour only, never the
  vendor APK/decompile/SDK schema.

## License

AGPL-3.0-or-later © 2026 Jeffrey Pine Hein. See [LICENSE](LICENSE).
