# Gadgetbridge patterns for the Starmax GTX2 coordinator (wave-2)

**Source of truth:** in-tree teardown of Gadgetbridge's **MoYoung** coordinator (the closest structural precedent for a cheap protobuf-ish watch), read-only, on branch `feat/starmax-gtx2`. Secondary: `fbiego/dt78`.
**Audience:** whoever writes `StarmaxDeviceSupport` + `StarmaxActivitySampleProvider` + the DAO/settings wiring for wave-2 (health sync, settings).
**All refs are `path:line` into `/home/jp/Projects/smartwatch/Gadgetbridge/`.** Paths are abbreviated:
- `dev/…` = `app/src/main/java/nodomain/freeyourgadget/gadgetbridge/devices/moyoung/…`
- `svc/…` = `app/src/main/java/nodomain/freeyourgadget/gadgetbridge/service/devices/moyoung/…`
- `daogen` = `GBDaoGenerator/src/nodomain/freeyourgadget/gadgetbridge/daogen/GBDaoGenerator.java`

> ⚠️ Do **not** edit the Gadgetbridge tree from this doc — a morpheus is actively writing `starmax` there. This is a reference only.

---

## 0. The skeleton to mirror (orientation)

MoYoung splits cleanly into **coordinator (metadata/capabilities/DAO/settings-screens)** and **service (transport + parse + persist)**, exactly the split our `starmax` package should use:

```
devices/starmax/                         (metadata, capabilities, DB wiring, settings)
  ├─ AbstractStarmaxDeviceCoordinator     ← capabilities, getAllDeviceDao, sample-provider getters, settings screens
  ├─ StarmaxGTX2Coordinator               ← concrete: name regex GTX2-*, extends the abstract
  ├─ StarmaxConstants                     ← opcodes/UUIDs (you already have these in decode-notes.md)
  ├─ samples/StarmaxActivitySampleProvider ← HAND-WRITTEN (steps + read-time overlay of HR/sleep)
  └─ settings/StarmaxSetting<T> + subclasses
service/devices/starmax/                 (the live protocol)
  ├─ StarmaxDeviceSupport                 ← the 2000-line workhorse: handlePacket, handle*History, persist
  ├─ StarmaxPacket / PacketIn / PacketOut ← framing (0xC1 envelope + CRC-16, 0xC3 reassembly)
  └─ FetchDataOperation, FetchWorkoutsV2Operation … ← AbstractBTLEOperation subclasses
```

**The single most important labor-saving insight:** in Gadgetbridge, per-metric **time-sample providers are auto-generated**, not hand-written (see §1.3). You only hand-write the *composite activity* provider. MoYoung has six sample tables but only **one** hand-written provider file.

---

## 1. SampleProvider + DAO wiring (focus area 1)

### 1.1 MoYoung uses SIX separate greenDAO tables, not one wide row

`daogen:194-199` registers them; each has its own `addMoyoung*Sample` factory:

| Table | Base type (`daogen`) | Extra columns | Ref |
|---|---|---|---|
| `MoyoungActivitySample` | `AbstractActivitySample` | `steps, rawKind, dataSource, caloriesBurnt, distanceMeters` + HR | `daogen:1288-1299` |
| `MoyoungHeartRateSample` | `AbstractHeartRateSample` | `heartRate` | `daogen:1301-1307` |
| `MoyoungSpo2Sample` | `AbstractSpo2Sample` | `spo2` | `daogen:1309-1314` |
| `MoyoungBloodPressureSample` | `AbstractBloodPressureSample` | systolic/diastolic | `daogen:1316-1321` |
| `MoyoungSleepStageSample` | `AbstractTimeSample` | `stage` | `daogen:1323-1328` |
| `MoyoungStressSample` | `AbstractStressSample` | `stress` | `daogen:1330-1335` |

Note the two families of base type:
- **`AbstractActivitySample`** → the timeline table (steps/kind/intensity/HR), served by an `AbstractSampleProvider`. FK via `sample.setUser()/setDevice()/setProvider()`.
- **`AbstractTimeSample`** (and its `AbstractHeartRateSample`/`AbstractSpo2Sample`/… specializations) → point-in-time metrics, served by an `AbstractTimeSampleProvider`. FK via `sample.setUserId(Long)/setDeviceId(Long)`. **Different setter API — don't mix them up.**

> **For Starmax:** at minimum add `StarmaxActivitySample` (steps/kind), `StarmaxHeartRateSample`, `StarmaxSleepStageSample`, and `StarmaxSpo2Sample` to `daogen`. Copy the column sets above. Steps live on the *activity* sample; HR/SpO2/sleep get their own time-sample tables.

### 1.2 The hand-written composite provider

`dev/samples/MoyoungActivitySampleProvider.java:52` — `extends AbstractSampleProvider<MoyoungActivitySample>`. Mandatory overrides (copy this exact shape):

- `getSampleDao()` → `getSession().getMoyoungActivitySampleDao()` — `:76`
- `getTimestampSampleProperty()` `:82`, `getRawKindSampleProperty()` `:88`, `getDeviceIdentifierSampleProperty()` `:94`
- `createActivitySample()` `:99`
- `normalizeType(int)` / `toRawActivityKind(ActivityKind)` — map device codes ↔ `ActivityKind` — `:104, :129`
- `normalizeIntensity(int)` `:160`

### 1.3 Auto-generated providers (the shortcut)

The five point-metric providers (`MoyoungHeartRateSampleProvider`, `…Spo2…`, `…SleepStage…`, `…Stress…`, `…BloodPressure…`) **have no source files** — verified: 0 hand-written. They're emitted at build time:
- Entity added to the `sampleProvidersToGenerate` list — `daogen:84, 195-199`
- `generateSampleProvider(entity)` writes `${ClassName}Provider.java` into `…/devices/` (root package) from `SAMPLE_PROVIDER_TEMPLATE` — `daogen:2448-2463`

That's why the coordinator imports them from `…devices.MoyoungHeartRateSampleProvider` (root), while the hand-written activity provider is in `…devices.moyoung.samples`.

> **For Starmax:** add each time-sample entity to `sampleProvidersToGenerate` and you get its provider for free. Only hand-write `StarmaxActivitySampleProvider` (it needs the overlay logic in §2.4).

### 1.4 Coordinator DB + provider wiring

`dev/AbstractMoyoungDeviceCoordinator.java`:
- `getAllDeviceDao(session)` `:76-85` — returns **every** sample DAO keyed by its `DeviceId` property, so device deletion cascades. **Register all four+ Starmax tables here or orphaned rows leak.**
- `getSampleProvider(device, session)` `:122` → `new MoyoungActivitySampleProvider(...)`
- `getSpo2SampleProvider` `:127`, `getBloodPressureSampleProvider` `:132`, `getStressSampleProvider` `:137` — one getter per metric GB knows about generically.
- Capability flags (all just `return true`): `supportsActivityTracking` `:112`, `supportsHeartRateMeasurement` `:147`, `supportsSpo2` `:117`, `supportsRealtimeData` `:157`, `supportsRecordedActivities` `:172`, `supportsWeather` `:162`, `supportsMusicInfo` `:183`, `getAlarmSlotCount`=3 `:142`.
- `createBLEScanFilters()` `:89` — filters by service UUID. **For Starmax use the command service UUID `0x0FF0` (`00000ff0-0000-1000-8000-00805f9b34fb`) and/or a `GTX2-*` name filter.**
- `getMtu()` `:282` = 20 (MoYoung). **GTX2 negotiates a larger MTU — set accordingly.**

---

## 2. Activity/HR/sleep parsing & DB persistence (focus area 2)

### 2.1 The canonical persist block (memorize this)

Every persist path in `svc/MoyoungDeviceSupport.java` uses the same try-with-resources shape. Realtime HR at `:281-296`:

```java
try (DBHandler dbHandler = GBApplication.acquireDB()) {
    MoyoungHeartRateSampleProvider p = new MoyoungHeartRateSampleProvider(getDevice(), dbHandler.getDaoSession());
    Long userId   = DBHelper.getUser(dbHandler.getDaoSession()).getId();
    Long deviceId = DBHelper.getDevice(getDevice(), dbHandler.getDaoSession()).getId();
    MoyoungHeartRateSample s = new MoyoungHeartRateSample();
    s.setTimestamp(System.currentTimeMillis());   // TIME samples: milliseconds
    s.setHeartRate(hr);
    s.setDeviceId(deviceId); s.setUserId(userId);  // TIME samples: setUserId/setDeviceId
    p.addSample(s);
    broadcastSample(s);                            // live UI
}
```

Same block repeats for SpO2 `:303-325` and blood pressure `:326-349`. **Two APIs to keep straight:**
- **Time samples** (HR/SpO2/BP/sleep-stage): timestamp in **ms**, `setUserId/setDeviceId(Long)`, `provider.addSample()` / `addSamples(list)`.
- **Activity samples** (steps): timestamp in **seconds**, `setUser/setDevice(entity)` + `setProvider(p)`, `provider.addGBActivitySample()`.

### 2.2 Steps — the cumulative-delta trick

`handleStepsHistory(daysAgo, data, isRealtime)` `svc:1206-1291`. The watch reports **cumulative daily totals**; GB stores per-sample **deltas**. So it sums all of today's existing samples and stores only the difference `:1246-1275`:
```
newSteps = reportedTotal − Σ(existing samples this day)   // guard against negatives :1262
```
- Parsing: 9-byte payload = three uint24s (steps/distance/calories) via `BLETypeConversions.toUint24` `:1212-1218`.
- Provenance tag: `SOURCE_STEPS_REALTIME` vs `SOURCE_STEPS_SUMMARY` `:1272`.
- Realtime path also schedules the idle-heartbeat and broadcasts `:1278-1281`.

> **For Starmax:** if the GTX2 reports cumulative daily step totals (typical), replicate this delta logic verbatim or your daily charts double-count. If it reports per-interval buckets, store them directly instead.

### 2.3 Sleep stages — one row per transition

`handleSleepHistory(daysAgo, data)` `svc:1293-1341`. Payload is N × 3 bytes = `{stage, start_h, start_m}` `:1306-1311`. Each transition becomes a `MoyoungSleepStageSample` with a **ms** timestamp; note the "evening sleep counts as previous day" fix-up `:1319-1322`. Persisted in bulk via `provider.addSamples()` `:1335`.

### 2.4 HR/sleep are OVERLAID at read time, not co-stored

This is MoYoung's cleverest structural choice — `dev/samples/MoyoungActivitySampleProvider.java:168-277`:
- `getGBActivitySamples()` `:168` calls `super`, then `fillGaps()`, then `overlayHeartRate()` `:200` and `overlaySleep()` `:219`.
- `overlayHeartRate` `:200-217` pulls from the **separate** `MoyoungHeartRateSampleProvider`, rounds to the minute, and stamps `heartRate` onto the matching activity row (creating a synthetic row if none exists).
- `overlaySleep` `:219-277` walks sleep-stage transitions and paints `rawKind` across the minute ranges between them.

So the raw per-metric tables stay pristine; the merged activity timeline is composed on demand. `updateActivityInRange` `:286-329` shows the raw-SQL bulk-update escape hatch greenDAO forces (no PK on the table).

> **For Starmax:** keep HR/sleep in their own tables and overlay in `StarmaxActivitySampleProvider.getGBActivitySamples()`. Don't try to jam everything into one wide row.

### 2.5 Realtime broadcast

`broadcastSample()` `svc:522` (activity) and `:529-535` (HR). The `:529` overload is a nice trick: it wraps a `MoyoungHeartRateSample` into a throwaway `MoyoungActivitySample` because the realtime UI listens for `ACTION_REALTIME_SAMPLES` carrying an `ActivitySample`. Mirror this for GTX2 live HR.

---

## 3. Fetch-recorded-data flow (focus area 3)

### 3.1 Entry point — dispatch on a bitmask

`onFetchRecordedData(int dataTypes)` `svc:1070-1094`:
```java
if ((dataTypes & RecordedDataTypes.TYPE_ACTIVITY) != 0)  new FetchDataOperation(this).perform();
if ((dataTypes & RecordedDataTypes.TYPE_GPS_TRACKS) != 0) new FetchWorkoutsV2Operation(this).perform();
// + an inline stress-sync request
```

### 3.2 The operation lifecycle (`AbstractBTLEOperation`)

`svc/FetchDataOperation.java` is the template to copy:
- `prePerform()` `:53` — `setBusyTask(...)`.
- `doPerform()` `:59-72` — build ONE `TransactionBuilder`, `sendPacket()` all the query commands (today/yesterday/2-days sleep+steps, movement HR, past HR), `builder.queue()`.
- Responses arrive in `onCharacteristicChanged()` `:92` — reassemble with `MoyoungPacketIn.putFragment()`, then `parsePacket()` → `(type, payload)` → `handlePacket()` `:115` dispatches to `decodeSteps/decodeSleep/decodeTrainingData`, which call back into the support's `handle*History`.
- **Completion matrix** `:179-197` — boolean arrays `receivedSteps[3]/receivedSleep[3]` + `GB.updateTransferNotification()` for the progress bar; when all arrive, `operationFinished()` `:200` → `GB.signalActivityDataFinish()`.

### 3.3 Self-continuing pagination

`handleHeartRateHistory()` `svc:1150-1204` shows the "watch streams one packet, app requests the next index" idiom: parse packet `index`, persist, then if `index < 7` send `CMD_QUERY_PAST_HEART_RATE_1, [index+1]` `:1197-1203`. Two days of HR = 8 packets × 6 h. **If GTX2 history reads are paginated, use this self-continuation instead of pre-queuing all pages.**

### 3.4 Workouts / GPS (wave-2+ pointer, not read in depth)

`svc/FetchWorkoutsV2Operation.java` (242 LOC) + `svc/TrainingFinishedDataOperation.java` (215) fetch workout summaries/tracks; `dev/MoyoungWorkoutSummaryParser.java` (106) parses a summary into a `BaseActivitySummary`, wired via coordinator `getActivitySummaryParser()` `dev:178`. Model GPS-workout support on these when you get there — out of scope for the first health-sync pass.

---

## 4. Settings screens (focus area 4)

### 4.1 Declarative setting table

`dev/settings/MoyoungSetting.java:19-33` — abstract `MoyoungSetting<T>` holds `{name, cmdQuery, cmdSet}` + `encode(T)→byte[]` / `decode(byte[])→T`. Subclasses: `MoyoungSettingBool/Byte/Int/Enum/TimeRange/UserInfo/Language/RemindersToMove`.
The coordinator declares one static array `MOYOUNG_SETTINGS[]` `dev:187-215` mapping each preference key to its query+set opcodes. This is the whole settings model — clean and table-driven.

### 4.2 Screens are assembled from XML resources

`getDeviceSpecificSettings(device)` `dev:218-241` builds two root screens via `DeviceSpecificSettingsScreen.GENERIC` and `.HEALTH`, each `.add(R.xml.devicesettings_*)`:
- Reused stock XML (`devicesettings_timeformat`, `devicesettings_heartrate_interval`, `devicesettings_liftwrist_display`, …) + two MoYoung-specific ones (`devicesettings_moyoung_device_version`, `devicesettings_moyoung_watchface`).
- A device-specific XML is just a `PreferenceScreen` with a `ListPreference` whose `key` matches the setting name — e.g. `res/xml/devicesettings_moyoung_watchface.xml` (`key="moyoung_watch_face"`, entries from a `pref_moyoung_watch_face` array).

### 4.3 Query / set / apply plumbing

In `svc/MoyoungDeviceSupport.java`:
- `getSetting(id)` `:1540` — looks the `MoyoungSetting` up by name from `coordinator.getSupportedSettings()`.
- `sendSetting(setting, value)` `:1562-1574` — `sendPacket(buildPacket(mtu, setting.cmdSet, setting.encode(value)))`.
- `querySetting(setting)` `:1578-1590` — sends `cmdQuery`, dedups via a `queriedSettings` set.
- `onSendConfiguration(config)` `:1592+` — big `switch` mapping GB preference keys → the right `sendSetting(getSetting("…"), value)`. This is the callback GB fires when the user changes a preference.
- Read-backs land in `handlePacket` and call `onReadConfigurationDone(getSetting("…"), payload, …)` `:479-500`.

> **For Starmax:** the model transfers directly, but our settings are multiplexed under a couple of protobuf opcodes (`0x22` setting get/set, `0x0e` health block) rather than one opcode per setting. So `StarmaxSetting<T>` should key on `(opcode, protobuf-field)` and `encode/decode` protobuf messages, not raw bytes. Keep the declarative-table + `getSetting/sendSetting/onSendConfiguration` structure.

---

## 5. Framing (`MoyoungPacket*`) → mapping to our 0xC1 envelope

MoYoung's framing is simpler than ours but the **class shape is exactly what to mirror**:
- `svc/MoyoungPacketOut.java` — `buildPacket(mtu, type, payload)` `:61-74`: header `FE EA | lenHi | lenLo | type | payload…` (no CRC, no seq/dir). `getFragment()` `:45-52` chunks to MTU.
- `svc/MoyoungPacketIn.java` — `putFragment()` `:58-74` reassembles using the length parsed from the header; `parsePacketLength()` `:88-105`; `parsePacket()` `:113-125` → `(type, payload)`.
- `svc/MoyoungPacket.java` (base, 22 LOC) — just the `packet`/`position` fields.

**Adaptation for Starmax (`StarmaxPacketOut/In`)** — from `docs/decode-notes.md`, our envelope is richer:
```
C1 | seq | dir | 01(ver) | flag | opcode | len | 00 00 00 00 | <protobuf> | CRC16-LE
```
So our `buildPacket` must additionally: assign a **seq** counter, set **dir**=0x01 (app→watch), append **CRC-16/CCITT-FALSE** (poly 0x1021, init 0xFFFF, no reflect, LE) over the whole frame, and **protobuf-encode** the payload. `putFragment` must handle **0xC3 continuation** frames for >MTU payloads (MoYoung just splits raw bytes; we have an explicit continuation channel). Transport is the **custom `0x0FF0` GATT service** (`00000ff0-0000-1000-8000-00805f9b34fb`): write char `0x0001` at handle `0x0026`, notify char `0x0002` at `0x0028` — not MoYoung's custom characteristics.

---

## 6. What `StarmaxDeviceSupport` should mirror — checklist

| Concern | MoYoung reference | Starmax adaptation |
|---|---|---|
| Package split | `devices/moyoung` + `service/devices/moyoung` | same under `starmax` |
| Sample tables | 6 in `daogen:194-199` | add ≥4: Activity/HR/SleepStage/SpO2 |
| Time-sample providers | auto-gen via `sampleProvidersToGenerate` `daogen:195-199,2448` | add entities to the same list — free providers |
| Composite provider | hand-written `MoyoungActivitySampleProvider` | hand-write `StarmaxActivitySampleProvider` + overlay |
| DAO cleanup | `getAllDeviceDao` `dev:76-85` | register all Starmax tables |
| Persist pattern | `acquireDB` block `svc:281-296` | identical; mind ms vs s + FK-setter API |
| Steps | cumulative-delta `svc:1246-1275` | replicate if GTX2 reports daily totals |
| HR/sleep merge | read-time overlay `dev/samples:168-277` | replicate |
| Fetch op | `FetchDataOperation` + `onFetchRecordedData` `svc:1070` | new `StarmaxFetchOperation`, send our history opcodes |
| Pagination | self-continue `svc:1191-1203` | replicate if history is paged |
| Framing | `MoyoungPacketOut/In` | `StarmaxPacketOut/In` + seq/dir/CRC-16/protobuf/0xC3 |
| Settings | `MoyoungSetting[]` + `onSendConfiguration` `svc:1592` | `StarmaxSetting` keyed on `(opcode, pb-field)`, protobuf encode |
| Framing payloads | raw byte structs (`toUint24`) | **protobuf** — decode against our capture-derived schemas (`docs/protocol-spec.md`) |

**The biggest conceptual difference:** MoYoung `decode*` methods read fixed byte offsets; ours parse **protobuf messages**. The *persistence* half of every handler is reusable almost verbatim; the *parse* half is replaced by protobuf decoding driven by our decoded capture schemas (`docs/protocol-spec.md`); use any private research notes only as an offline sanity-check, never as the committed source of field names.

---

## 7. `fbiego/dt78` — secondary reference (honest scope)

Verified: dt78 is a **reverse-engineering documentation project** (not a phone app, not a GB coordinator) for the **DT78 watch on an HS6620D SoC**, with a **raw-byte** command protocol documented in `DT78_COMMANDS.md` / `CMD_TYPES.md`. Value to us: **methodology and opcode-semantics cross-reference only** (how a DaFit-family cheap watch lays out step/HR/sleep commands). It is **not** an architecture model and shares neither our SoC nor our protobuf transport. Use MoYoung for *how to build the coordinator*; glance at dt78 only if a Starmax opcode's semantics are ambiguous and you want a second cheap-watch's take. Low priority.

---

## 8. File:line cheat-sheet

**Coordinator** `dev/AbstractMoyoungDeviceCoordinator.java`: getAllDeviceDao `76`; scanFilters `89`; getDeviceSupportClass `97`; sample-provider getters `122/127/132/137`; capability flags `106-185`; `MOYOUNG_SETTINGS` `187`; getDeviceSpecificSettings `218`; getMtu `282`.
**Activity provider** `dev/samples/MoyoungActivitySampleProvider.java`: class `52`; SOURCE_* `55`; abstract overrides `76-165`; getGBActivitySamples `168`; overlayHeartRate `200`; overlaySleep `219`; bulk-update `286`.
**Support** `svc/MoyoungDeviceSupport.java`: initializeDevice `191`; handlePacket `267`; realtime HR/SpO2/BP `277/303/326`; broadcastSample `522/529`; onFetchRecordedData `1070`; handleHeartRateHistory `1150`; handleStepsHistory `1206`; handleSleepHistory `1293`; handleTrainingData `1343`; getSetting `1540`; sendSetting `1562`; querySetting `1578`; onSendConfiguration `1592`.
**Fetch op** `svc/FetchDataOperation.java`: doPerform `59`; onCharacteristicChanged `92`; handlePacket `115`; updateProgressAndCheckFinish `179`; operationFinished `200`.
**Framing** `svc/MoyoungPacketOut.java:61` (buildPacket), `svc/MoyoungPacketIn.java:58/88/113`.
**Settings base** `dev/settings/MoyoungSetting.java:19`.
**DAO** `daogen:194-199` (dispatch), `1288-1335` (tables), `84/2448` (provider auto-gen).

---

## Verified vs inferred
- **Verified** (read the source, this branch): all `path:line` refs; the six-table split; auto-generated time-sample providers (0 hand-written source; `generateSampleProvider` emits to `devices/`); the acquireDB persist pattern; steps-delta and read-time-overlay logic; the declarative settings table; MoYoung framing (`FE EA`, no CRC); dt78's nature (WebFetch of its README).
- **Inferred** (needs confirming against our captures): that GTX2 reports **cumulative** daily steps (→ use §2.2 delta logic) and that Starmax history reads are **paginated** (→ §3.3). Both are the common case but check `decode-notes.md`/captures before committing. The `StarmaxSetting` `(opcode, pb-field)` keying is a design proposal, not observed in MoYoung.
