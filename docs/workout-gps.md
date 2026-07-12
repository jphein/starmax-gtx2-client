# Workout GPS track — where it lives, how it's fetched, coordinate format (issue #12)

How to recover a completed workout's **route** (lat/lon track) from the GTX2. GPS is **not
realtime** — there is no GPS bit in the realtime plane; the watch logs a track during the workout
and the app pulls it afterwards. Sources: APK schema (`docs/apk-protobuf-schema.md`), SDK opcode
map (`docs/runmefit-sdk-opcodes.md`), and the capture census (`docs/protocol-spec.md §10.1`).

> **Confidence: [SCHEMA] — needs a live capture to confirm.** The workout GPS track + the
> sport-history sync were **never observed** in any capture (proven absent from C1, the bulk
> plane, and `0x0e` history — §10.1). So the **wire opcode** of the fetch and the **coordinate
> scale** are schema/convention below; a single live pull confirms both. This is exactly the same
> "decode-from-a-real-capture" unblock that solved dial-push.

## 1. Where the route lives (schema)
| message | fields | role |
|---|---|---|
| `Notify.SportHistory` (61 fields) | status, sportLength, currentSportId, y/m/d/h/m/s, type, steps, dist, speed, cal, pace, HR series… | one completed workout's summary (the index/metadata) |
| `Notify.GpsSyncTimes` | `1:status`, `2: repeated GpsSyncTime{startTime, dataLength}` | **index of available GPS tracks** (by start time + byte length) |
| `Notify.GpsSyncContent` | `1:status`, `2: repeated GpsSyncEle`, `3:hasNext`, `4:notValid` | **the track itself**, paginated via `hasNext` |
| `Notify.GpsSyncEle` | `1:interval(s)`, `2:height(m)`, `3:lng int32`, `4:lat int32` | one route point |
| `Notify.LocationData` | `dynamicInterval`, `double lat`, `double lng`, `height` | phone→watch *current* location (AGPS assist), unscaled degrees — NOT the stored track |

So the route = a sequence of `GpsSyncEle` inside (one or more, `hasNext`-paginated)
`GpsSyncContent` messages, enumerated by `GpsSyncTimes`, tied to a workout in `SportHistory`.

## 2. How the app fetches it
SDK model (`runmefit-sdk-opcodes.md`): `readSportModeHistory:` = **`ST_History_Sport 0x61`** (send)
/ **`REV_History_Sport 0xE1`** (reply). The app triggers it when you open the Records/History
screen after a workout. Likely sequence (to confirm on the live capture):
1. `0x61` sport-history request → watch streams `SportHistory` records (`0xE1`), each a workout.
2. For a workout with a track, request its GPS: `GpsSyncTimes` (enumerate tracks) → `GpsSyncContent`
   pages (the points), following `hasNext` until done. (`GpsSendPglRequest{ft}` may select a track.)

⚠️ **`0x61`/`0xE1` are the WRONG LAYER.** The Java SDK implements the **legacy 0xDA protocol**,
NOT the GTX2 **creek `0xC1` wire** (nebula proved this; it's the same trap that gave `0x70/0x0d`
for realtime). So `0x61` is almost certainly NOT the real creek fetch opcode — the correct one is
**TBD from nebula's blutter §9 table**. `gpstrack.build_sport_history_request()` carries `0x61`
only as a labeled, `--force`-gated **placeholder**; **do not fire it live** until the creek opcode
is swapped in. This does NOT affect the decoder — `GpsSyncContent` is decoded the same however
it's fetched.

## 3. Coordinate format
`GpsSyncEle.lng` / `.lat` are **scaled `int32`**. Degrees = `int32 / 1e7` (the standard **E7**
form). Two things the decoder must get right:
* **Signed** — western/southern-hemisphere coords are negative; protobuf sign-extends a negative
  `int32` to a 64-bit varint, so the raw value must be re-interpreted as signed (`gpstrack._signed32`).
  Without this any track in the Americas decodes to garbage.
* **Scale** — `1e7` by convention; **confirm on the live track** by magnitude: a lat raw
  ~`3.77e8` → `37.7°` (E7); ~`3.77e7` → E6. `decode_gps_track(scale=…)` is parameterized.

## 4. Implementation (this PR)
`starmax_client/gpstrack.py`:
* `decode_gps_track(payload) -> [TrackPoint]` — reuses `commands.files.parse_gps_sync` for the
  protobuf parse, applies signed-E7 scaling, accumulates `interval` into per-point time, drops
  `(0,0)` padding. Returns lat/lng degrees + elevation + seconds-from-start.
* `track_has_next(payload)` — follow pagination.
* `to_gpx(points, start_epoch=…)` — GPX 1.1 export (dependency-free), optional per-point `<time>`.
* `build_sport_history_request(resend)` — a `[SCHEMA/WRONG-LAYER]` placeholder (`0x61` = Java-SDK
  legacy 0xDA, not the creek wire); swap to the real creek opcode (nebula blutter §9) before live use.

Tests: `tests/test_gpstrack.py` (synthetic SF-ish coords incl. negative lng; E7/E6 scaling, time
accumulation, null-island drop, GPX well-formedness). No real location committed.

## 5. Live-capture plan (for team-lead's on-watch pull)
**Blocked on the creek fetch opcode** — do NOT fire the `0x61` placeholder (wrong layer). Waiting
on nebula's blutter §9 for the real creek sport-history/GPS-fetch opcode; then:
1. Ensure a GPS workout is stored (JP ran one). Connect + bind.
2. Swap `build_sport_history_request` to the creek opcode, fire it (`--force`), and CAPTURE.
   RECORD the actual reply wire opcode + whether `SportHistory` / `GpsSyncTimes` / `GpsSyncContent`
   frames follow.
3. Feed the captured `GpsSyncContent` payload(s) to `decode_gps_track` → confirm the scale (E7 vs
   E6) against JP's known workout location, then `to_gpx` → open the route in any GPX viewer.
4. Report the real wire opcode + confirmed scale; I'll wire a proper `gps-track`/`sport-history`
   CLI command with the CONFIRMED opcode (drop the `[SCHEMA]` tag) + a byte-exact regression test.

## Clean-room / PII
Schema-derived (standalone lane). **Location is PII** — the decoder handles it, but tests use
synthetic coordinates and no real track is ever committed; a pulled `.gpx` stays local.
