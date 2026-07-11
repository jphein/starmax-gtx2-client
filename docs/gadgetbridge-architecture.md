# Gadgetbridge Device-Support Architecture (map for a new **Starmax GTX2 / Runmefit** coordinator)

**Repo:** `/home/jp/Projects/smartwatch/Gadgetbridge` (shallow clone, HEAD `c4bfa02` — "Huawei: Fix deadlock on activity listing").
All paths below are **repo-relative** to that checkout. Package root is
`app/src/main/java/nodomain/freeyourgadget/gadgetbridge/` (abbreviated **`gb/`** in this doc).

> Context recap: transport is not yet known. We have RFCOMM/SPP activity on custom UUID
> `5e8945b0-9525-11e3-a5e2-0800200c9a66`, but the vendor claims "protobuf-over-BLE", and the SoC is
> dual-mode BT 5.3. So the watch could be **classic SPP**, **BLE GATT**, or **both**. This doc gives
> templates for all three so we can pick once the pcap is decoded.

---

## 1. Directory layout & conventions

Every device is split across **two** parallel trees, keyed by a per-vendor package name:

| Concern | Location | Contents |
|---|---|---|
| **Coordinator + metadata** | `gb/devices/<vendor>/` | `*Coordinator` (capability declaration + registration hook), `*SampleProvider`, `*SettingsCustomizer`, constants, enums |
| **Runtime protocol / transport** | `gb/service/devices/<vendor>/` | `*Support` (the `DeviceSupport` impl that talks BLE/SPP), packet parsers, fetchers, notification mappers |
| **Per-model coordinators** | `gb/devices/<vendor>/watches/` (or `/ring/`, `/bike/` …) | Thin subclasses of an **abstract** vendor coordinator — one per hardware model, each just a name-regex + display string. Used by GloryFit, Xiaomi, Moyoung, Garmin, Yawell. |
| **Protobuf schemas** | `app/src/main/proto/*.proto` | Only for protobuf devices (xiaomi, huami, aawireless, smaq2oss, garmin/). Compiled by the `protobuf-lite` Gradle plugin. |
| **DAO schema generator** | `GBDaoGenerator/src/nodomain/freeyourgadget/gadgetbridge/daogen/GBDaoGenerator.java` | Defines every DB sample table. Runs at build time. |
| **Strings / settings XML** | `app/src/main/res/values/strings.xml`, `app/src/main/res/xml/devicesettings_*.xml` | `devicetype_*` display names; reusable settings fragments. |

The modern convention (2024-2025 devices) is **abstract vendor coordinator + one thin per-model subclass
that supplies only the name regex**. Copy this pattern for Starmax.

---

## 2. Registration path — the minimal set to make a `GTX2-*` device "recognized"

### How discovery works (verified, not from a tutorial)
1. During scan, `gb/util/DeviceHelper.java` → `resolveDeviceType(candidate)` (line 145) iterates
   `getOrderedDeviceTypes()` and calls **`type.getDeviceCoordinator().supports(candidate)`** (line 164);
   first match wins, result cached by MAC.
2. `gb/model/DeviceType.java` is an **enum**; each constant wraps a coordinator `Class` and lazily
   reflect-instantiates it via `coordinatorClass.newInstance()` (`getDeviceCoordinator()`, line 1033).
   The enum **name is persisted in the DB and must never change** (documented at line 517).
3. `supports()` default lives in `gb/devices/AbstractDeviceCoordinator.java` (line 135): it compiles
   `getSupportedDeviceName()` (a `java.util.regex.Pattern`) and matches it against
   **`candidate.getName()`** (line 144). So **name-regex pairing = override `getSupportedDeviceName()`**.
   Override `supports(GBDeviceCandidate)` directly only if you need MAC/service-UUID logic.
4. `createBLEScanFilters()` (base returns empty) can add a service-UUID scan filter — optional.

### Minimal files to make `GTX2-*` recognized (pair + appear in the app)
1. **New coordinator** extending the right transport base (see §3), overriding at minimum:
   `getSupportedDeviceName()` (regex e.g. `^GTX2-[0-9A-Z]+$`), `getManufacturer()`,
   `getDeviceNameResource()`, `getDeviceSupportClass()`, `getDeviceKind()`.
2. **One line + one import** in `gb/model/DeviceType.java` (add `STARMAX_GTX2(StarmaxGtx2Coordinator.class)`
   before the trailing `TEST(...)` entry).
3. **One string** `devicetype_starmax_gtx2` in `app/src/main/res/values/strings.xml`
   (mark `translatable="false"`, like the other `devicetype_*` entries).
4. **A `DeviceSupport` class** in `gb/service/devices/starmax/` — can start as a near-stub extending the
   transport base; needed because `getDeviceSupportClass()` must return a real class.

### Current reality vs. old tutorials
- **No per-device `AndroidManifest.xml` entry is required.** A single `.service.DeviceCommunicationService`
  (manifest line 644) drives *all* devices. You only add a `<service>`/`<activity>` if the device ships a
  **custom pairing/settings/control Activity** (e.g. `.devices.miband.MiBandPairingActivity`,
  `.devices.gree.GreeAcPairingActivity`). Standard companion-device pairing uses the shared
  `.service.GBCompanionDeviceService` (line 658). Older wiki tutorials that say "register a service per
  device" are outdated.
- The old **numeric** device-type IDs are gone (PR #3347, noted at DeviceType.java line 520) — it is a
  plain enum now; the constant *name* is the stable key.

---

## 3. Transport base classes

### 3a. BLE (GATT) — `gb/service/btle/`
- **`AbstractBTLEDeviceSupport`** (multi-device capable) and the convenience subclass
  **`AbstractBTLESingleDeviceSupport`** (line 64, single physical device — use this).
- Coordinator base: **`gb/devices/AbstractBLEDeviceCoordinator`** → `ConnectionType.BLE`.
- Request/notification model: a **`BtLEQueue`** serializes GATT ops; you build ops with
  **`TransactionBuilder`** (`createTransactionBuilder(name)`), then `builder.notify(uuid, enable)`,
  `builder.write(uuid, bytes)`, `builder.read(uuid)`, and queue it.
- **Connect handshake:** override `initializeDevice(TransactionBuilder builder)`
  (`AbstractBTLESingleDeviceSupport` line 142). Register services in the ctor with
  `addSupportedService(uuid)`. Inbound data arrives via `onCharacteristicChanged(gatt, characteristic, value)`.
- **Clean modern example:** `gb/service/devices/gloryfit/GloryFitSupport.kt` — ctor registers two services
  (`UUID_SERVICE_GLORYFIT_CMD`, `_DATA`), `initializeDevice` enables notify on the two read chars and writes
  init packets, `onCharacteristicChanged` dispatches by characteristic UUID. This is the cleanest small
  reference in the tree.

### 3b. Classic SPP / RFCOMM — two options

**Preferred (modern): `gb/service/btbr/AbstractBTBRDeviceSupport`** (BR/EDR = RFCOMM).
- Coordinator base: **`gb/devices/AbstractBLClassicDeviceCoordinator`** → `ConnectionType.BT_CLASSIC`.
- Mirrors the BLE API: **`BtBRQueue`** + **`TransactionBuilder`** + a `SocketCallback`. You supply the
  RFCOMM service UUID via `getSupportedService()` (this is exactly where our captured
  `5e8945b0-9525-11e3-a5e2-0800200c9a66` would go). Ctor takes `(Logger, bufferSize)`.
- Subclasses today: `service/devices/aawireless/AAWirelessSupport.java`,
  `service/devices/huawei/HuaweiBRSupport.java`, `service/devices/huami/zeppos/ZeppOsBtbrSupport.java`,
  and the Xiaomi SPP path (below). `AAWirelessSupport` / `ZeppOsBtbrSupport` are the leanest examples.

**Legacy (deprecated): `gb/service/serial/AbstractSerialDeviceSupport`** — explicitly
`@Deprecated`, "Use `AbstractBTBRDeviceSupport`". Splits into a `GBDeviceIoThread` (socket) +
`GBDeviceProtocol` (encode/decode). Used by Pebble, Liveview, Pixoo (`divoom`). Only worth reading for
historical context; **do not build Starmax on it.**

### 3c. Dual-mode — `ConnectionType.BOTH`
`ConnectionType` supports `BLE`, `BT_CLASSIC`, and **`BOTH`**. Xiaomi/Redmi watches declare
`BT_CLASSIC` (or `BOTH`) per-model and run one transport-agnostic feature core over either socket
(see §4b). If the GTX2 turns out to speak both, this is the pattern to copy.

---

## 4. Recommended template devices

### 4a. PRIMARY (simple, custom-binary BLE) — **GloryFit** ✅ default pick
Files:
- `gb/devices/gloryfit/GloryFitCoordinator.kt` — **abstract** vendor coordinator; declares every capability
  (see §6) and builds the settings screens. ~250 lines, all in one place.
- `gb/devices/gloryfit/watches/R1Coordinator.kt` — the **thin per-model** template (reproduced concept):
  ```kotlin
  class R1Coordinator : GloryFitCoordinator() {
      override fun getManufacturer() = "GloryFit"
      override fun getSupportedDeviceName(): Pattern = Pattern.compile("^R1\\(ID-[0-9A-F]{4}\\)$")
      override fun getDeviceNameResource() = R.string.devicetype_r1
  }
  ```
  (11 more siblings in `watches/`: `Y6`, `Y66`, `S52`, `D3`, `HaylouWatch2Pro`, `OukitelBT103`, …)
- `gb/service/devices/gloryfit/GloryFitSupport.kt` (extends `AbstractBTLESingleDeviceSupport`),
  plus `GloryFitFetcher.kt`, `GloryFitNotificationType.kt`, `GloryFitLanguage.kt`,
  `GloryFitFetchType.kt`.
- Sample providers: `gb/devices/gloryfit/GloryFitActivitySampleProvider.kt` + reused generic providers.

**Why GloryFit is the best default template:**
- Newest cleanly-structured cheap **calling smartwatch** stack (2025, José Rebelo), written in Kotlin.
- Exactly the target feature set: **name-regex pairing, time sync, notifications (per-app + calls +
  canned replies), HR + SpO2 + sleep + steps sync, alarms, contacts, music control, find-device, camera.**
- Demonstrates the **abstract-coordinator + per-model-regex-subclass** pattern verbatim — the Starmax
  GTX2 coordinator should be a structural clone.
- **Custom binary framing over a 2-service GATT layout (cmd + data, each with read/write chars)** — a very
  common cheap-watch topology; if the GTX2's `5e8945b0…` service is a single R/W-notify GATT service, this
  maps directly.
- **DB reuse:** GloryFit persists HR/SpO2/sleep into the shared **generic** tables and adds only ONE
  device-specific table (`GloryFitStepsSample`) — the minimal-DAO-change pattern (see §5).

### 4b. ALTERNATE (protobuf + dual-transport) — **Xiaomi** ⚠️ use if pcap shows protobuf and/or SPP
Files:
- `app/src/main/proto/xiaomi.proto` (**proto2**; generated pkg `…proto.xiaomi.XiaomiProto`). Protobuf is
  already wired: `app/build.gradle` line 9 (`libs.plugins.protobuf`), line 315 (`protobuf.lite`),
  line 359 (`protobuf { protoc … }`).
- `gb/devices/xiaomi/XiaomiCoordinator.java` — abstract (extends `AbstractBLEDeviceCoordinator`); per-model
  `gb/devices/xiaomi/watches/*Coordinator.java` (e.g. `RedmiWatch5Coordinator`) override
  `getConnectionType()` → `BT_CLASSIC` / `BLE` / `BOTH` **and** the name regex.
- Transport-agnostic core: `gb/service/devices/xiaomi/XiaomiSupport.java`, feeding an abstraction
  **`XiaomiConnectionSupport`** with two implementations:
  - `XiaomiBleSupport.java` (BLE), and
  - `XiaomiSppSupport.java` (classic, over the `btbr` stack) — both `extends XiaomiConnectionSupport`.
  - Protocol variants split V1/V2 for each transport (`XiaomiBleProtocolV1/V2`, `XiaomiSppProtocolV1/V2`,
    `XiaomiSppPacketV1/V2`) + `XiaomiAuthService` (encrypted handshake).

**Why (and why not):** This is the only in-tree example that runs **the same protobuf feature core over
either BLE or SPP**, chosen by the coordinator's `getConnectionType()`. That is the exact shape of
"protobuf-over-BLE, dual-mode, maybe SPP." **Downside:** heavy — encrypted auth handshake and V1/V2
protocol duplication — far more than a cheap watch needs. Borrow its *structure* (proto file +
`ConnectionSupport` split), not its complexity.

### 4c. Decision rule once the pcap is decoded
- **Simple custom-binary over BLE GATT** → clone **GloryFit** (fastest path, single transport).
- **Framing is protobuf** and/or **both transports present** → adopt the **Xiaomi** shape: add
  `app/src/main/proto/starmax.proto`, a transport-agnostic `StarmaxSupport`, and a
  `StarmaxConnectionSupport` split into BLE + SPP impls; coordinator returns `ConnectionType.BOTH`.
- **SPP only** → coordinator extends `AbstractBLClassicDeviceCoordinator`; support extends
  `AbstractBTBRDeviceSupport` with `getSupportedService()` = `5e8945b0-9525-11e3-a5e2-0800200c9a66`.
  Leanest reference: `service/devices/huami/zeppos/ZeppOsBtbrSupport.java` or `aawireless/AAWirelessSupport.java`.

---

## 5. Sample persistence — SampleProvider / DAO / GBDaoGenerator

### Interfaces (all under `gb/devices/`)
- `SampleProvider.java` (129 lines) — interface `SampleProvider<T extends AbstractActivitySample>`
  (activity/steps/HR-per-minute).
- `AbstractSampleProvider.java` (531 lines) — base impl; a per-device `*ActivitySampleProvider` extends this.
- `TimeSampleProvider<T>` / `AbstractTimeSampleProvider` — for point-in-time series (SpO2, sleep stages, HR).
- Ready-made **generic** providers you can reuse without writing your own:
  `GenericSpo2SampleProvider`, `GenericHeartRateSample*`, `GenericSleepStageSample*` (GloryFit reuses all three).

A coordinator wires these up via `getSampleProvider(...)`, `getSpo2SampleProvider(...)`,
`getHeartRateSampleProvider(...)`, plus `getAllDeviceDao(session)` returning the DAO⇄DeviceId map used for
per-device deletion (see `GloryFitCoordinator.getAllDeviceDao`, lines 61-70).

### DB tables are **code-generated** — this is the key gotcha
- All entity/DAO classes (`DaoSession`, `GloryFitStepsSampleDao`, `GenericHeartRateSampleDao`, …) are
  **generated at build time** by `GBDaoGenerator` into **`app/build/generated/sources/gbdao/…/entities/`**
  (OUTPUT_DIR, generator line 42) — they are **not checked in**. Only the hand-written abstract bases
  (`entities/AbstractActivitySample.java`, etc.) live in `src`. Wired via
  `app/build.gradle` line 340: `preBuild.dependsOn(":GBDaoGenerator:genSources")`.
- To add a **new** sample table you must edit
  **`GBDaoGenerator/src/nodomain/freeyourgadget/gadgetbridge/daogen/GBDaoGenerator.java`**:
  add an `addStarmaxActivitySample(...)` method (model it on `addGloryFitStepsSample`, line 1337, which does
  `addEntity(schema,"GloryFitStepsSample")` + `addCommonTimeSampleProperties(...)` + int columns) and call
  it from the registration block (~lines 99-260), often via `sampleProvidersToGenerate.add(...)` so a
  matching `*Provider` is auto-generated too.
- **Bump the schema version**: `new Schema(133, …)` at generator line 82 → `134`. A version bump triggers
  greenDAO's `onUpgrade` (DB migration handled under `gb/database/`), which will create the new table.
- **Best practice / minimal churn:** reuse the generic tables (`GenericHeartRateSample`,
  `GenericSpo2Sample`, `GenericSleepStageSample`) for HR/SpO2/sleep and add a device-specific table **only**
  for steps/activity if the generic `*ActivitySample` shape doesn't fit — exactly what GloryFit does. If you
  can reuse everything, you touch **zero** generator code.

---

## 6. Capability / feature declaration

A coordinator declares what the device can do by overriding boolean/int hooks on
`DeviceCoordinator` (interface, `gb/devices/DeviceCoordinator.java`, 1053 lines) with sane defaults in
`AbstractDeviceCoordinator` (1232 lines). Representative hooks (all seen overridden in
`GloryFitCoordinator.kt`):

| Area | Method(s) |
|---|---|
| Data sync | `supportsActivityTracking`, `supportsDataFetching`, `supportsRecordedActivities` |
| Heart rate | `supportsHeartRateMeasurement`, `supportsManualHeartRateMeasurement`, `getHeartRateMeasurementIntervals` |
| Other biometrics | `supportsSpo2`, `supportsStressMeasurement`, `supportsBodyEnergy`, `supportsHrvMeasurement`, `supportsBloodPressureMeasurement`, `supportsVO2Max` |
| Sleep | `supportsRemSleep`, `supportsAwakeSleep` |
| Notifications | `supportsNotificationVibrationPatterns`, `getCannedRepliesSlotCount`, `getContactsSlotCount`, `supportsUnicodeEmojis` |
| Alarms | `getAlarmSlotCount`, `supportsSmartWakeup` |
| Weather | `supportsWeather` |
| Music | `supportsMusicInfo` |
| Misc | `supportsFindDevice`, `supportsRealtimeData`, `getWorldClocksSlotCount`, `getCustomActions` (e.g. camera) |
| Settings UI | `getDeviceSpecificSettings(...)` builds screens from reusable
  `app/src/main/res/xml/devicesettings_*.xml` fragments; `getDeviceSpecificSettingsCustomizer(...)` for dynamic tweaks |

Icon/kind/name plumbing: `getDefaultIconResource`, `getDeviceKind` (→ `DeviceKind.WATCH`),
`getManufacturer`, `getDeviceNameResource`, `getDeviceSupportClass`.

---

## 7. Concrete checklist — files to create/edit for a `starmax` device

**Create** (BLE / GloryFit-modelled path shown; swap bases for SPP per §3b/§4c):
- `gb/devices/starmax/StarmaxCoordinator.kt` — abstract vendor coordinator (extends
  `AbstractBLEDeviceCoordinator`; for SPP extend `AbstractBLClassicDeviceCoordinator`). Declares §6 caps +
  settings screens + `getAllDeviceDao` + `getSampleProvider`.
- `gb/devices/starmax/watches/Gtx2Coordinator.kt` — thin per-model: `getSupportedDeviceName()` =
  `Pattern.compile("^GTX2-…$")`, `getManufacturer()="Starmax"`, `getDeviceNameResource()`.
- `gb/service/devices/starmax/StarmaxSupport.kt` — extends `AbstractBTLESingleDeviceSupport`
  (BLE) **or** `AbstractBTBRDeviceSupport` (SPP) **or** a `StarmaxConnectionSupport` split (BOTH, Xiaomi-style).
- `gb/devices/starmax/StarmaxActivitySampleProvider.kt` (+ reuse generic HR/SpO2/sleep providers).
- If protobuf: `app/src/main/proto/starmax.proto` (proto2; the build plugin picks it up automatically).
- Protocol helpers as needed: `StarmaxPacket`, `StarmaxFetcher`, `StarmaxNotificationType` under
  `gb/service/devices/starmax/`.

**Edit:**
- `gb/model/DeviceType.java` — add import + enum constant `STARMAX_GTX2(Gtx2Coordinator.class)`
  (place before `TEST(...)`).
- `app/src/main/res/values/strings.xml` — add `<string name="devicetype_starmax_gtx2" translatable="false">Starmax GTX2</string>`.
- **Only if** adding a new DB table: `GBDaoGenerator/src/…/daogen/GBDaoGenerator.java`
  (add `addStarmax…Sample`, register it, **bump `new Schema(133 → 134)`**), and a matching DB migration
  under `gb/database/`.

**Not needed** (contra old tutorials): no `AndroidManifest.xml` change unless you add a custom pairing/
settings/control Activity; no per-device service registration.

---

## 8. One-line summary for the orchestrator
- **Default BLE template = GloryFit** (`gb/devices/gloryfit/` + `gb/service/devices/gloryfit/`): newest,
  cleanest cheap calling-smartwatch, custom-binary GATT, abstract-coordinator + per-model-regex subclass,
  reuses generic HR/SpO2/sleep tables.
- **Protobuf / dual-transport template = Xiaomi** (`gb/devices/xiaomi/` + `gb/service/devices/xiaomi/` +
  `app/src/main/proto/xiaomi.proto`): transport-agnostic core over BLE **or** SPP via
  `XiaomiConnectionSupport` → `{Ble,Spp}Support`; adopt its shape if the pcap shows protobuf and/or both radios.
- **Transport bases:** BLE `service/btle/AbstractBTLESingleDeviceSupport` (coordinator
  `AbstractBLEDeviceCoordinator`); modern classic-SPP `service/btbr/AbstractBTBRDeviceSupport`
  (coordinator `AbstractBLClassicDeviceCoordinator`, feed our `5e8945b0…` UUID to `getSupportedService()`);
  legacy `service/serial/AbstractSerialDeviceSupport` is `@Deprecated` — avoid.
- **Recognition is 4 edits:** new coordinator (regex in `getSupportedDeviceName()`), one enum line in
  `model/DeviceType.java`, one `devicetype_*` string, one `DeviceSupport` class. No manifest change.
