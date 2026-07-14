# GB coordinator → standalone Python client parity audit (#28)

Audit date: 2026-07-14 · Client lane: `starmax-client/` · GB source: `Gadgetbridge`
(`feat/starmax-gtx2`).

Goal (issue #28): ensure every fix/behaviour in the Gadgetbridge (Kotlin) coordinator is reflected
in the standalone Python client. Each row records the GB behaviour, the client's status
(**PORTED** / **MISSING→PORTED** / **N-A**), and where each side lives + is tested.

Provenance note: the client lane is the STANDALONE (Track B) implementation and MAY draw on the APK
schema; the GB coordinator is clean-room. This audit reads GB only to *check parity of behaviour* —
it does not copy clean-room code into the schema-derived lane.

---

## 1. Previously-landed items (verified this audit — not re-done)

| GB behaviour | GB source | Client | Status |
|---|---|---|---|
| Transport service UUID `0x0FF0` (not Nordic UART) | `StarmaxSupport` / device consts | `transport.py:25` `CMD_SERVICE = 00000ff0-…` | **PORTED** (verified) |
| Full activation/bind-setup handshake (0x22/0x05/0x16 → set-time → 0x0e → 0x04 → 0x03) | `StarmaxSupport.initializeDevice` + `StarmaxMessages` bind-setup builders | `cli.py:98-130` `_ACTIVATE_QUERIES` / `_ACTIVATE_FINALIZE` / `cmd_activate` | **PORTED** (verified) |
| `0xC2` middle-fragment reassembly (watch→app) | `StarmaxFrame` continuation handling | `framing.py:36` `MIDDLE = 0xC2`, reassembler joins C2/C3 | **PORTED** (verified) |
| Corrected media control mapping (f2=1 play/pause, 2=prev, 3=next; bare = play/pause) | `StarmaxSupport` media action decode | `notify.py:133-180` `MediaAction` / `parse_control_push` | **PORTED** (verified) |
| ATT-MTU negotiation (`requestMtu(247)`, payload = MTU−3) | `StarmaxSupport` `onMtuChanged` / requestMtu | `transport.py:141-165` `_acquire_mtu`, `_mtu_payload` | **PORTED** (verified) |

> Scope fence (per #28): the **ATT-MTU *acquire in the flasher*** is owned by #30, and the
> **camera command / command-audit doc** by #6/#9 — not touched here. The MTU row above is the
> transport-layer negotiation, which is already shared client-wide and independent of the flasher's
> acquire path.

---

## 2. Explicit TODO parity items (issue #28)

| # | GB behaviour | GB source | Client | Status |
|---|---|---|---|---|
| a | **health-switch enable** — write per-category detection switches (cats 0,1,2,3,4,5,7) with the "on" value **1** before a history pull (`SWITCH_ON = 1`) | `StarmaxMessages.buildHealthSwitchWrite` (default `SWITCH_ON=1`); test `healthSwitchWrite_enablesSevenCategoriesFlag0` | `health.py:77` `build_health_switch_write(value=…)`; enable path in `cli.py` `_ACTIVATE_FINALIZE` | **PORTED** — see note (a) |
| b | **SpO2 nsamp sub-header** — samples follow a `02 00 <u32 nsamp>` sub-header; read exactly nsamp bytes so the count byte isn't emitted as a phantom reading | `StarmaxHealthRecord.extractSpo2` | `records.py:extract_spo2` | **PORTED** (tests `test_spo2_*` mirror GB) |
| c | **HR ff-run** — intraday HR lives in the record tail anchored by a *run* of `0xff` markers; a lone `0xff` counter byte must not false-anchor | `StarmaxHealthRecord.extractHeartRates` | `records.py:extract_heart_rates` | **PORTED** (tests `test_hr_*` mirror GB) |
| d | **set-time f9 tz** — f9 = total UTC offset (incl. DST) in minutes, wrapped `((x%1440)+1440)%1440` non-negative (replaced the old hardcoded `1140`) | `StarmaxMessages.buildSetTime` | `base.py:_tz_field` + `build_set_time` (G5) | **PORTED** (tests `test_set_time_tz_*`) |
| e1 | **0x0e flag=0 read parser** — category-keyed switch state (`f1=1`; bits at f2-f7,f9; write-ack `f1=2` → empty) | `StarmaxMessages.parseHealthSwitchState` | `health.py:parse_health_switch_state` (G9) | **PORTED** (tests `test_parse_health_switch_state_*`) |
| e2 | **0x16 parser** — dial/resource list: repeated f10 `{3:size,4:name}`, f11 flash total, f12 used, f14 active dial | `StarmaxMessages.parseDialList` | `files.py:parse_dial_list_reply` | **PORTED** (tests in `test_files.py`) |
| e3 | **0x05 parser** — device-state reply: `f3 = MAC(6) + six u16LE` build stamp; empty end-marker → null | `StarmaxMessages.parseDeviceState` | `base.py:parse_state_reply` (+ `build_state_query`) | **MISSING → PORTED** (this PR) — note (e3) |

### Note (a) — health-switch enable

GB's `buildHealthSwitchWrite` defaults its per-category "on" value to `SWITCH_ON = 1` (enable), with
a comment that the *single captured write* showed `0`. The client encodes both intents:

* the standalone builder `build_health_switch_write(value=…)` defaults to `value=0` for
  **byte-exact capture reproduction** (asserted by `test_switch_write_byte_exact`), and
* the **enable** behaviour is present in the activation handshake, which hardcodes the switch write
  with value **1** for all seven categories (`cli.py` `_ACTIVATE_FINALIZE`).

New regression `test_switch_write_enable_matches_gb_and_activation_handshake` proves
`build_health_switch_write(value=1)` is **byte-identical** to both GB's enable write and the
activation-handshake payload, so the two lanes agree on the enable frame. No behavioural change was
needed; the divergent *builder default* is intentional and documented.

### Note (e3) — 0x05 device-state reply parser (newly ported)

The activation handshake already *sends* the 0x05 query, but the client had **no parser** for the
reply (the existing `settings.parse_device_state` is the unrelated SDK `Notify.State` message on
opcode 0x82, not the 0x05 MAC+build-stamp frame). Added `base.parse_state_reply` — a byte-faithful
port of GB `parseDeviceState` — plus `base.build_state_query` (byte-exact to GB `buildStateQuery`
and the handshake's hardcoded query). Tests: `test_state_query_byte_exact`,
`test_parse_state_reply_mac_and_build_stamp`, `test_parse_state_reply_empty_end_marker_is_null`.

---

## 3. Additional unported GB fixes found by the broader audit (also ported this PR)

The audit surfaced GB record-decoder fixes newer than the explicit TODO list. They are genuine
"unported fixes" (issue #28 asks to catch any), pure functions with GB test vectors, so they were
ported with mirrored tests.

| GB behaviour | GB source | Client | Status |
|---|---|---|---|
| **cat-0 DETAIL `-1` mis-tag fix** — the intraday-HR DETAIL record is flag `0x03` with a `20` head marker (no `10 <cat>`); it must be recognised as **category 0**, not the −1 that made it "Unhandled" | `StarmaxHealthRecord.parse` (`MARKER_ACTIVITY_HEAD`) | `records.py:parse_health_record_header` (`_MARKER_ACTIVITY_HEAD`, flag 0x03 recognised as present) | **MISSING → PORTED** (test `test_cat0_detail_flag03_marker20_is_category0`) |
| **sparse daily-HR curve** — after `02 00 <nsamp>`, a fixed array of 2-byte `[marker][bpm]` slots (`ff 00` = empty); bpm is the *second* byte; sparse output with slot indices | `StarmaxHealthRecord.extractDailyHeartRates` (`DailyHrCurve`) | `records.py:extract_daily_heart_rates` (`DailyHrCurve`/`DailyHrSample`) | **MISSING → PORTED** (test `test_cat0_detail_extracts_sparse_hr_from_second_byte`) |
| **stress (cat 1) / HRV (cat 7) dated values** — several per-day sub-records; value is a u32 at date-marker + 8; range-filtered so a false marker can't inject garbage | `StarmaxHealthRecord.extractDatedValues` (`DatedValue`) | `records.py:extract_dated_values` (`DatedValue`) | **MISSING → PORTED** (tests `test_stress_cat1_*`, `test_hrv_cat7_*`, `test_dated_values_range_*`) |

---

## 4. Reviewed and found NOT a gap (N-A / already-equivalent)

| GB behaviour | Why N-A for the client |
|---|---|
| `StarmaxHealthRecord.extractDailyActivityTotals` (cat-5 steps/dist/cal) | Client has `records.extract_activity` — a **live-confirmed (2026-07-12)** cat-5 decoder with an independently-verified field map (steps=162 matched the watch face). Functionally equivalent; the client's map is the more-verified one. |
| `StarmaxMessages.parseDeviceInfo` (0x01 bind descriptor) | Client surfaces the same fields (module id f18, fw build f11.1, screen f19, MAC f9) via `cli.py:_describe_bind`. |
| `StarmaxWorkoutSummary` (cat-4 KLV head + HR curve) | Client has `workout.parse_workout_klv` (`test_workout.py`); already at parity for the summary/head + head-matched HR curve. |
| GB `StarmaxFetcher` persistence / DB sample tables | GB-specific Android layer (SQLite sample providers). The client's parity target is the **decode** functions; persistence is out of scope for a CLI tool. |
| Date-marker location strategy | GB uses scan-primary (`findDateMarker`); the client uses fixed-offset-primary + scan-fallback. **Behaviourally equivalent** on all shared test vectors and on the real records (workout @16, activity @13, cat-0 detail @11 all resolve via the fallback). Not changed to avoid churn; noted for future alignment. |

---

## 5. Follow-ups (not blocking #28)

* Optional DRY: point `cli.py` `_ACTIVATE_QUERIES` at `base.build_state_query()` instead of the
  hardcoded `080110001800` hex (now proven byte-identical by test).
* Optional: wire `extract_daily_heart_rates` / `extract_dated_values` into `cli.py cmd_sync_health`
  output (they are standalone decoders today, matching how `extract_spo2`/`extract_heart_rates` are
  exposed).
* f9 tz units remain UNRESOLVED (protocol-spec §10.7) on **both** lanes — low impact (the watch
  drives its clock from f8 epoch + f4-6 local).
