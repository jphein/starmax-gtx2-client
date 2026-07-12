# Health categories, activity readout, and workout GPS track

Authoritative decode of the watch's per-category history sync. Standalone lane (nebula creek
decompile + live poll 2026-07-12); never GB.

## 1. The syncType / category enum — AUTHORITATIVE (corrects earlier labels)
Fetched on the `0x0e` history-sync channel (flag 1), one record per category:

| cat | meaning | status |
|---|---|---|
| 0 | HR + daily activity (intraday HR) | [CAP] |
| 1 | stress | authoritative |
| 2 | SpO2 | [CAP] |
| **3** | **sleep** | **CORRECTED — was mislabeled cat 5** |
| **4** | **workout** (summary + GPS trail) | authoritative |
| **5** | **activity: steps / distance / calories** | **live-confirmed** |
| 7 | HRV | authoritative (was mislabeled BP/temp) |

Single source of truth: `commands.base` (health.py + records.py import from it — the old triple
definition is what let the labels drift). The earlier "near-empty cat-5 *sleep* stub" was in fact
the *activity* record (cat 5) read under the wrong label — real sleep is cat 3.

## 2. Activity (cat 5) — LIVE-CONFIRMED
`records.extract_activity(record)` decodes the ActivityDataModel. After the date marker
(`ea 07 <mm> <dd>`) comes a u16, then a little-endian `u32[]` =
`[totalStep, ?, active?, calories, distance_m, ?]`.

Live check (2026-07-12): **steps=162** (matched the watch face), **distance_m=115** (~0.71 m/step),
**calories≈397** (ticked up over the poll). Exposed in `sync-health` (the cat-5 row prints
steps/distance/calories). Polling ~1.5 s gives an effectively-live step readout. Fetch:
`health.build_activity_history()` (0x0e history-sync, cat 5 — [CAP] layer).

## 3. Workout + GPS (cat 4) — UNVERIFIED, guarded
Fetch: **`health.build_workout_history()`** = `0x0e` history-sync at **category 4** — the RIGHT
creek layer. (NOT the Java-SDK `0x61`/`0xE1`, which is the legacy 0xDA protocol — the same
wrong-layer trap as `0x70/0x0d` realtime.)

The cat-4 SportDataModel record carries a **summary** (sportType, startTime, totalStep, duration)
plus the **GPS trail inline**. Trail layout (nebula §12.3): consecutive **8-byte points**, each
`int32 LE latitude` + `int32 LE longitude` (signed two's-complement); degrees = `raw / 1e7`.

⚠️ **HONESTY GATE — the trail decode is UNVERIFIED on real data.** The only real workout record
(2026-07-11) has an **EMPTY** trail (GPS never locked on that short test); an exhaustive scan
across encodings (int32 LE/BE E7/E6, float32/64) found **zero** coherent coordinates. So
`gpstrack.decode_gps_track` implements the §12.3 layout but is **unit-tested with SYNTHETIC coords
only** and marked UNVERIFIED-pending-real-GPS-lock. The `1e7` divisor is a convention — nebula
found **no literal `1e7` in creek** — so confirm the scale by magnitude against a real track.
The **summary** field offsets are not yet pinned (need nebula §12.3 byte offsets); only the trail
layout is implemented here.

`gpstrack`: `decode_gps_track(trail) -> [TrackPoint(lat, lng)]` (signed-E7, drops (0,0) padding) +
`to_gpx(points)` (GPX 1.1, dependency-free).

## 4. Live-confirm plan (team-lead's on-watch pull)
1. Do a GPS workout that actually locks (outdoors, wait for fix), then `build_workout_history()`
   (`--force` if gated) and CAPTURE the cat-4 record.
2. Feed the record's trail region to `decode_gps_track` → confirm the scale (E7 vs E6) against the
   known route → `to_gpx` → open it. Report the confirmed scale + the summary byte offsets.
3. I then drop the UNVERIFIED tags, pin the summary layout, and add a byte-exact regression.

## Clean-room / PII
Standalone lane; no APK bytes shipped. **Location + biometrics are PII** — synthetic coords in
tests, activity/GPS readouts stay local, nothing personal committed.
