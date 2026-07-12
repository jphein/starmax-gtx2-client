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

### 3.1 Workout record framing — KLV (nebula §12.4) — block framing CRACKED
The cat-4 record is a **fixed head preamble then a KLV block stream** (`starmax_client.workout`):

```
data[0 : 0x64]                 fixed head preamble (100 B) — summary; NOT a keyed block
then repeated:  [key:u8] [length:u32 LE] [value]      (5-byte block header)
```

Block framing is **CONFIRMED from the real record** — proven exactly by the HR block
`01 1a000000` → key=1(hr), len=26, value = the 26 bpm bytes. Keys (SyncSportKey): 0=head, 1=hr,
2=kmSpeed, 3=step, 4=kmPace, 5=stepStride, 6=trailData, 7=imSpeed, 8=imPace, 9=elevation,
10=speedPace. `workout.parse_workout_klv()` splits the preamble + keyed blocks (stopping cleanly at
the first zero-padding/anomaly, returning `remainder`+`clean`) and hands `key=6` to
`gpstrack.decode_gps_track`. The real record has blocks **hr(26) + step(513) only, no key=6** —
confirming the empty trail.

**TWO open items — NOT guessed (need ONE fresh GPS-locked workout):**
- **(a) head-field byte offsets.** `data[0:0x64]` is NOT clean int32-LE from offset 0; nebula's
  "all int32-LE" is partly wrong — avg/max/min HR read as consecutive *bytes* (95/105/84) at
  `data[12:15]`. Pin by value-correlation once JP reads the exact workout stats off the watch.
- **(b) post-step tail framing.** After the `step` block the tail (3678 B, ~194 non-zero) does not
  tile as clean `[u8][u32]` blocks. Resolve with a second record.

**A single fresh GPS-locked workout resolves everything:** head offsets by value-correlation, the
tail framing by a second record, and the trail-point decode (§3) by real coordinates.

## 4. Live-confirm plan (team-lead's on-watch pull)
1. Do a GPS workout that actually locks (outdoors, wait for fix), then `build_workout_history()`
   (`--force` if gated) and CAPTURE the cat-4 record.
2. Feed the record's trail region to `decode_gps_track` → confirm the scale (E7 vs E6) against the
   known route → `to_gpx` → open it. Report the confirmed scale + the summary byte offsets.
3. I then drop the UNVERIFIED tags, pin the summary layout, and add a byte-exact regression.

## Clean-room / PII
Standalone lane; no APK bytes shipped. **Location + biometrics are PII** — synthetic coords in
tests, activity/GPS readouts stay local, nothing personal committed.
