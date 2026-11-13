# Capability diff — Runmefit app vs. the GTX2 protocol surface (superset audit)

**Question (issue #26):** what can an open coordinator (Gadgetbridge / this standalone client)
expose on the Starmax GTX2 that the vendor **Runmefit** app does not — and are there hidden
watch capabilities the app conceals?

**Answer up front:** the real wins are **platform-level** (any-app notification routing, data
ownership, offline/accountless operation), not secret sensors. The GTX2's health surface is
**exactly the 7 categories it enumerates** — the SDK's longer metric list (BP, temp, glucose,
METs, MAI) is a **device-generic superset**; those extra metrics are **firmware stubs on this
watch**, so the app hides them because the *hardware* lacks them, not to lock users out. The one
genuinely under-exploited capability is the **realtime streaming channel** (live HR/SpO2/accel),
whose wire opcode is still undiscovered → the top NEEDS-PROBE.

---

## Method & provenance legend

Diffed three sources against each other: the Runmefit iOS **SDK opcode surface**
([`runmefit-sdk-opcodes.md`](runmefit-sdk-opcodes.md) — quarantined, schema-only), **our own BLE
captures** ([`protocol-spec.md`](protocol-spec.md), [`decode-notes.md`](decode-notes.md)), and the
**live-decoded semantics** ([`health-metrics.md`](health-metrics.md), 2026-07-12 on-watch). Every
claim is tagged by provenance:

| tag | meaning | portable to the Gadgetbridge PR? |
|---|---|---|
| **[LIVE]** | live-confirmed against real data on the watch (2026-07-12) | ✅ yes |
| **[CAP]** | capture-derived (behaviour observed on the wire) | ✅ yes |
| **[INFER]** | architectural inference from [CAP]+[LIVE] facts | ✅ (reasoning, not a symbol) |
| **[SCHEMA]** | SDK-header-derived only, **never seen on our wire** | 🔒 **NO — standalone-only, clean-room quarantined** |

> 🔒 **Clean-room note:** [SCHEMA] rows below are derived from the proprietary Runmefit SDK and
> exist here only as a *capability inventory for probing*. They must never seed a Gadgetbridge
> commit/comment (see [`clean-room-audit.md`](clean-room-audit.md)). Anything portable to GB is
> [LIVE]/[CAP]/[INFER].

---

## The core architectural insight (why the app's list is short)

The Runmefit **SDK** is written once for **every Runmefit/Starmax device**. Its history API exposes
a per-metric opcode for each metric *any* device might have — HR, BP, SpO2, stress, METs, temp,
MAI, glucose. **[SCHEMA]**

On the **GTX2 wire**, none of those per-metric opcodes exist. All health history is carried by a
single wire opcode **`0x0e` flag=1 + a category index**, and the watch enumerates its supported
categories in its own health-switch list. That set is **fixed and complete**: **[LIVE]**

```
{0, 1, 2, 3, 4, 5, 7}   — no cat 6, nothing ≥ 8
 0=HR  1=stress  2=SpO2  3=sleep  4=workout  5=activity/steps  7=HRV
```

So the SDK metrics with **no matching category** (BP, temp, glucose, METs, MAI) collapse to
nothing on this device. The app greys them out because the **watch's own capability set** says
they aren't there — verifiable from the bind descriptor's capability bitmap (`0x01` reply f17) and
the version reply's per-feature flags. **The app is not hiding real sensors; it is reflecting the
hardware.** **[INFER from LIVE+CAP]**

Hardware corroboration: the GTX2 carries optical HR/SpO2, accel, magnetometer, barometer, and a
GNSS receiver — **no cuffless-BP transducer, no skin-temp sensor, no glucose sensor**. There is no
physical source for the stubbed metrics. **[CAP — teardown/brief]**

---

## Group A — Platform advantages (by design, ~guaranteed)

These are the durable wins. Each notes whether it accrues to **GB** (Android coordinator), the
**standalone CLI** (LE-only Linux), or **both**.

### A1. Any-app notification routing — **GB: real win. Standalone CLI: NOT available (LE gate).**

- The watch has **no per-app whitelist on the wire.** The `0x11` (detailed: title→f6, body→f7) and
  `0x13` (summary: text→f5) frames carry **full UTF-8 title+body**; the only on-wire filter is the
  `0x03` per-category toggles gated by the `0x04` enable bitmap. The Runmefit app's curated
  app-picker is an **app-side UI choice**, not a device constraint. **[CAP]**
- `build_notification_detailed()` is **byte-identical to a captured notification that displayed**
  on the watch. **[CAP/LIVE]**
- **⇒ A coordinator can forward ANY app's notification**, not just the vendor's curated list —
  the headline "GB does what Runmefit won't." **[INFER]**
- **⚠️ Hard caveat — display requires a classic-BT (HFP) companion.** Live test: full LE handshake
  **+ enable + `0x11` on a held LE link still showed "app not connected" and no notification.** The
  vendor app runs **entirely over classic BR/EDR** (ATT-over-BR/EDR + an HFP SLC on RFCOMM); "app
  connected" *is* that classic companion link. **[LIVE — `notifications.md`]**
  - **Gadgetbridge on Android:** Android's Bluetooth stack maintains the classic HFP companion for
    free → **notification routing works, and it is a genuine advantage over Runmefit's whitelist.**
  - **Standalone CLI (bleak, LE-only):** cannot be a classic HFP companion → notifications
    **do not display**; the LE-side enable is committed as forward-compatible but is
    **necessary-but-not-sufficient**. Notifications are **out of scope** for the CLI. Do not
    claim this advantage for the standalone client.

### A2. Data ownership / open local data — **both beat Runmefit; GB is the stronger form.**

- **Runmefit** = cloud + account; health data lives in the vendor cloud. **[INFER]**
- **GB** = local **SQLite** DB, user-exportable. Full data ownership. **[GB by design]**
- **Standalone CLI** = decodes on-device and prints parsed values to stdout; workouts export as
  **GPX** (`gpstrack.py`), and since #46 `sync-health --json` emits **one JSON document per
  sync** (schema `starmax.sync-health/1`, every category decoded; `dial-list`/`alarm-get`/
  `setting-query` take `--json` too). No CSV/SQLite exporter yet. **[CAP — code-audited]**
- **⇒ Advantage (both): the data never leaves your hardware.** Note honestly: the CLI's export
  ergonomics are now stdout + GPX + `--json`; a CSV/SQLite exporter remains an open opportunity.

### A3. Offline / no-account / no-telemetry — **both; strongest on the standalone client.**

- Bind is **accountless on the BLE channel** (`cli.py:6`). **[CAP]**
- The standalone client's **only runtime dependency is `bleak`** (+ optional `pillow`/`lz4` for
  dial transcode). A full-tree grep finds **no `requests`/`urllib`/`http`/`socket`/telemetry/
  analytics/login** code path — the sole `http://` string is a GPX XML namespace. **Fully offline,
  zero phone-home.** **[CAP — dependency+code audit, this session]**
- GB is likewise offline/accountless by design.
- **⇒ Advantage (both): no account, no cloud, no telemetry — provable, not just claimed.**

---

## Group B — Hidden watch-capability candidates

Does the protocol expose sensors the app hides? Summary matrix, then detail. "SDK declares" =
appears in the SDK schema; "watch enumerates" = appears in the GTX2's own `{0,1,2,3,4,5,7}`
category set / capability flags.

| Candidate | SDK declares | Watch enumerates | Wire-seen? | Verdict |
|---|---|---|---|---|
| **SpO2** (realtime + history) | ✅ | ✅ cat 2 | ✅ history | **CONFIRMED-POSITIVE** — already exposed (not hidden) |
| **HR / stress / HRV / steps / workout** | ✅ | ✅ cat 0/1/7/5/4 | ✅ history | **CONFIRMED-POSITIVE** — already exposed |
| **Sleep** | ✅ | ✅ cat 3 | ⚠️ empty stub | **NEEDS-PROBE** — real category, no populated capture yet |
| **Raw accelerometer realtime** (`realtime-open f2`) | ✅ | ➖ realtime not enumerated | ❌ never | **NEEDS-PROBE / strong CONFIRMED-NEGATIVE** |
| **Realtime HR/SpO2/steps stream** | ✅ | (metrics exist) | ❌ never | **NEEDS-PROBE** — opcode undiscovered (top candidate) |
| **Blood pressure** | ✅ | ❌ no category | ❌ never | **CONFIRMED-NEGATIVE** (needs 1 BP-reading capture to be 100%) |
| **Body temperature** | ✅ | ❌ no category | ❌ never | **CONFIRMED-NEGATIVE** (no temp sensor in HW) |
| **Blood glucose / sugar** | ✅ (`ST_SupportBloodSugarKey`) | ❌ no category | ❌ never | **CONFIRMED-NEGATIVE** (support-flag almost certainly off) |
| **METs / MAI ("vitality")** | ✅ | ❌ no cat 6 / ≥8 | ❌ never | **CONFIRMED-NEGATIVE** (no category on this build) |
| **VO2max** | (SDK: workout field) | ➖ not a category | ❓ | **NEEDS-PROBE** — possible field in the cat-4 workout head |
| **Body energy** | — | ❌ | ❌ | **CONFIRMED-NEGATIVE** (no such category) |

### B1. Raw accelerometer realtime — **strong CONFIRMED-NEGATIVE, technically NEEDS-PROBE**

- The SDK declares a realtime `gsensor` stream; the client's `build_realtime_open(gsensor=…)`
  faithfully builds the `f2` schema message. **[SCHEMA]**
- **But:** the realtime channel (SDK `0x70`/`0xf1` switch, `0x71` push) **never appeared in any
  capture** — so its **wire opcode is UNRESOLVED**; the builder wraps a *best-guess* `OP_HEALTH`
  opcode and is flagged experimental. **[CAP]**
- Project's live position: **the LIS2DH12 XYZ stream is chip-internal**; stock firmware never puts
  raw accel on the wire; all health data is **polled** (`0x0e`), and the only watch-originated
  pushes are the `0x10` control channel (media/find-phone), never sensor data. **[LIVE]**
- **Verdict:** effectively CONFIRMED-NEGATIVE for stock BLE by architecture + capture-absence.
  It is *technically* NEEDS-PROBE only because the realtime opcode is unknown (we cannot send a
  correct request to falsify it). Reading true raw accel would require **custom firmware**
  ([`firmware-dfu.md`](firmware-dfu.md) §F) — not a stock capability. **Do not sell this as a
  hidden win.**

### B2. Realtime streaming of the real metrics (HR/SpO2/steps) — **NEEDS-PROBE (top candidate)**

- Distinct from B1: even though *raw accel* is chip-internal, the watch may still **stream the
  metrics it already computes** (live HR, live SpO2) during a measurement/workout screen. The SDK
  models this (`STRealTimeSwitchs` hr/bq/sdc; `RealTimeData` push). **[SCHEMA]**
- We never captured it because **the vendor app ran over classic BT** and the ~30 s test workout
  produced only live-*screen* metrics with no captured realtime pushes on our LE traces. **[CAP]**
- The standalone client already ships the **probe apparatus**: `starmax monitor` sends the
  best-guess RealTimeOpen and prints every inbound frame + an "opcodes seen" census — designed to
  *discover* the opcode empirically. **[CAP — code-audited]**
- **Verdict: NEEDS-PROBE.** If the opcode is found, live HR/SpO2 streaming is a real capability
  GB/CLI could expose. It would **not** reveal new sensors — only realtime access to existing ones.

### B3. Temp / BP / glucose / METs / MAI — **CONFIRMED-NEGATIVE (firmware stubs)**

- All are SDK-declared **[SCHEMA]** but **absent from the watch's `{0,1,2,3,4,5,7}` category set**
  and have **no matching hardware sensor**. On the GTX2 wire there is no per-metric history opcode
  (everything folds into `0x0e`+category), so a read for any of these returns nothing/empty.
  **[LIVE+CAP+INFER]**
- **Blood pressure** and **body temperature**: no category, no transducer → NEGATIVE. To reach
  100% certainty on BP, capture one manual BP reading in the app and confirm no `~120/80` pair or
  new category appears (currently NEEDS-PROBE only in the pedantic sense). **[LIVE — closed
  negative in `health-metrics.md`]**
- **Blood glucose:** the version reply carries an explicit `ST_SupportBloodSugarKey` capability
  flag — read it to settle the matter definitively; the strong prior (no category) says it is
  **off** on this device. **[SCHEMA→probe]**
- **METs / MAI:** SDK opcodes `0x67/0xE7` and `0x6E/0xEE` have **no wire counterpart** here
  (no cat 6, nothing ≥8) → not exposed. **[CAP]**

### B4. VO2max — **NEEDS-PROBE (low priority)**

- Not a category, but possibly a **field inside the cat-4 workout head** (the workout record is a
  KLV stream, decoded byte-exact for duration/HR/steps/cal/distance, but several head bytes are
  unmapped). Needs a capture with a known watch-face VO2max value to locate. **[LIVE — unconfirmed]**

---

## Reconciliation with this project's live-confirmed findings

Issue #26's group-B framing ("empty health categories 1/3/4/7 — probe to see if a metric
materialises") reflects an **earlier, now-superseded** understanding. The 2026-07-12 live decode
resolved most of it — **this table wins over the issue text**:

| issue #26 assumption | live-confirmed reality (2026-07-12) | status |
|---|---|---|
| cat 1 "empty/unresolved" | **stress** — value decoded (scaling assumed) | ✅ RESOLVED |
| cat 3 "empty" | **sleep** — path ready, every capture an empty stub | ⚠️ still NEEDS a populated capture |
| cat 4 "empty" | **workout** — full summary **+ inline HR trail, byte-exact** | ✅ RESOLVED (a *big* win) |
| cat 7 "BP/temp candidate" | **HRV** — value decoded (scaling assumed) | ✅ RESOLVED — **not BP/temp** |
| "cat 5 = sleep" (old label) | **cat 5 = activity/steps** — steps **live-matched the watch face** | ✅ CORRECTED |
| raw accel over BLE | chip-internal; **not on stock wire** | ✅ CONFIRMED-NEGATIVE |
| GPS route/polyline | distance & pace only; **no route retained** (capture-proven) | ✅ CONFIRMED-NEGATIVE |
| blood pressure / body energy | **no category exists** on this watch | ✅ CONFIRMED-NEGATIVE |

**Net:** categories 1/4/7 are *no longer* empty — they are stress/workout/HRV, live-decoded. Only
**sleep (cat 3)** remains an empty stub awaiting a populated capture. So the "probe the empty
categories for hidden metrics" hunt is **largely answered: no hidden metric materialised** — the
categories decode to exactly what the watch enumerates.

---

## NEEDS-PROBE queue (prioritised)

1. **Realtime streaming opcode** (B2) — run `starmax monitor` against a free watch; watch the
   "opcodes seen" census while triggering a live-measurement screen. Highest value: unlocks live
   HR/SpO2 for GB/CLI. Also settles B1 (accel) as a side effect.
2. **Populated sleep capture** (cat 3) — sync after a night's sleep; finish the layout parser.
3. **Blood-glucose support flag** — read `ST_SupportBloodSugarKey` from the version reply
   (single read; settles glucose definitively).
4. **BP-reading capture** — one manual BP attempt in the app → confirm no category materialises
   (closes the last pedantic gap on BP).
5. **Activity distance/calories** (cat 5) — a higher-activity capture to validate the PROVISIONAL
   adjacent-u32 fields (steps already live-confirmed).
6. **VO2max** (B4) — capture with a known watch-face VO2max to locate the workout-head field.
7. **Workout GPS track** — CONFIRMED-NEGATIVE for retention, but a run→open-History-screen capture
   would close the "sport-history sync never triggered" hedge with certainty.

---

## Verified vs inferred (this audit)

- **Verified this session:** the `{0,1,2,3,4,5,7}` category set and its metric map (`base.py`
  `CAT_*`/`SYNC_CATEGORIES`); the realtime opcode is UNRESOLVED and `build_realtime_open`/`monitor`
  are SCHEMA-flagged experimental (`health.py:166-192`, `cli.py cmd_monitor`); the client's only
  runtime dep is `bleak` with **no** network/telemetry code path (full-tree grep); no
  SQLite/CSV export flag exists (workouts→GPX; health/dials→`--json` since #46); the notification classic-BT display
  gate is LIVE-confirmed (`notifications.md`).
- **Inferred:** that the Runmefit app greys-out the stub metrics *because* of the watch capability
  bitmap (strong, but the app-side logic wasn't decompiled here); that realtime streaming of real
  metrics is feasible if the opcode is found (SDK models it; unproven on our wire).
- **[SCHEMA] rows are clean-room quarantined** — capability inventory for probing only, never for
  the Gadgetbridge PR.
