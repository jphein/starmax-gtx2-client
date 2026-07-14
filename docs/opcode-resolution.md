# GTX2 → HA: ready-to-bind inputs + 🟠 opcode resolution

> **Provenance / clean-room:** the *wire facts* in the HA-input table (opcodes, payloads,
> transport) come from **our own BLE captures** (`docs/protocol-spec.md` §7–§9, black-box) and
> are PR-safe. The *decompile corroboration* (which code path, why the current client opcodes are
> wrong-family) is APK-derived and, like `docs/apk-protocol-analysis.md` /
> `docs/runmefit-sdk-opcodes.md`, is **standalone-only — keep it out of the Gadgetbridge PR
> lineage.** This doc lives in the standalone-client repo.

This resolves the 🟠 (UNVERIFIED) commands from `docs/command-audit.md`. The headline is the
**HA input list**: every stock-firmware watch→BLE event, framed so an ESP `ble_client` node can
bind it with zero guesswork. Settings (app→watch) are a separate section — they are not inputs.

---

## 1. GTX2 → HA: ready-to-bind inputs  ← the product

**Bind point for every LE input:** service `0x0FF0`, **NOTIFY on char `0x0002`** =
`00000002-0000-1000-8000-00805f9b34fb`, ATT value handle **`0x0028`** (CCCD `0x0029`).
Subscribe to notifications there; the watch pushes one C1 frame per event.

**C1 frame the ESP sees** (watch→app):
```
off 0 : C1                      start-of-frame          (0xC3 = fragment; these inputs never fragment)
off 1 : seq | 0x80              varies  ── wildcard
off 2 : 00                      dir = watch→app
off 3 : 01                      const
off 4 : 00                      flag
off 5 : OPCODE                  ── MATCH
off 6-7: LEN (u16 LE)           varies  ── wildcard
off 8-10: 00 00 00              reserved
off 11+: protobuf payload       ── MATCH the discriminator bytes
tail  : crc16 LE (2 B)          varies  ── wildcard
```
So the match rule is just **`value[5] == OPCODE`** plus the **payload discriminator** starting at
`value[11]`. seq / LEN / CRC are wildcards.

### The table

| Input (human name) | BLE signature to match (`value[5]` opcode · `value[11:]` payload) | Context (watch state to fire) | Transport | Suggested HA mapping | Tier |
|---|---|---|---|---|---|
| **music: play/pause** | op `0x10` · `08 01` (f1=1, no f2) **or** `08 01 10 01` | media-control screen (any now-playing) | **LE** | `esphome.gtx2_input {input: "music.play_pause", node: <n>}` | ✅ ready-now |
| **music: previous** | op `0x10` · `08 01 10 02` (f1=1 f2=2) | media-control screen | **LE** | `esphome.gtx2_input {input: "music.prev", node: <n>}` | ✅ ready-now |
| **music: next** | op `0x10` · `08 01 10 03` (f1=1 f2=3) | media-control screen | **LE** | `esphome.gtx2_input {input: "music.next", node: <n>}` | ✅ ready-now |
| **find-phone (ring phone)** | op `0x10` · `08 02` (f1=2) or `08 04` (f1=4) | "Find phone" tile tapped | **LE** | `esphome.gtx2_input {input: "find_phone", node: <n>}` | ✅ ready-now¹ |
| **records-available ping** | op `0x10` · `08 03 10 <count>` (f1=3) | new health records stored | **LE** | `esphome.gtx2_input {input: "records_ready", node: <n>}` | ✅ ready-now |
| **find-device (ring watch)** | op `0x18` · `08 02 10 01 18 01`=start / `…18 00`=stop | this is **app→watch** (phone rings watch) — not an input; listed for completeness | LE | n/a (drive, don't listen) | — |
| **camera: shutter** | *no C1 frame* — classic-BT **HID** input report (mouse right-click: Report Type Input, Protocol Mouse `0x02`, Button Right=1) | on-watch camera-remote screen, shutter tap | **classic 🔒** (#5 wall) | Android HID stack; not ESP-bindable on stock fw | 🔒 walled² |
| **call: incoming / answer / reject** | *no C1 frame* — classic-BT **HFP** (`RING`, `+CLIP:"+1…","…name"`, `+CIEV: 1,1`; HF→AG `ATA` / `AT+CHUP`) | during a phone call | **classic 🔒** (#5 wall) | Android HFP-AG stack; not ESP-bindable | 🔒 walled² |
| **workout: start / stop** | UNRESOLVED — tentatively op `0x10` f1=3 "routine status" (`08 03 10 09` / `…10 0f` seen), but that overlaps records-ping; no clean single-action capture | during/after a workout | LE? | `esphome.gtx2_input {input: "workout.*", node: <n>}` (do not wire yet) | 🔧 needs-capture³ |

¹ find-phone: opcode `0x10` is certain; the exact `f1` code (2 vs 4) is tentative per
`protocol-spec.md` §9.5 — match **both** `08 02` and `08 04` to be safe (media is always `08 01`,
so no clash).
² **CFW upgrade path:** the vendor's creek Dart layer *has* `notifyCameraControl` /
`notifyCallControl` BLE handlers — stock GTX2 firmware just routes those two over HID/HFP instead.
A custom firmware could emit them as creek `0x10`-style BLE pushes, moving both from 🔒 → ✅. That
is a firmware task, not a client one.
³ workout start/stop from the watch was never cleanly captured; `0x10 f1=3` currently reads as
"records available". Queue a single-action capture (start a workout, stop it) to disambiguate.

**Ready-now HA inputs (stock firmware, LE, zero teardown):** `music.play_pause`, `music.prev`,
`music.next`, `find_phone`, `records_ready`. These drop straight into JP's room→action pattern
alongside `esphome.gtx2_crown` (morpheus-crown) and the itag_lights convention.

### ESPHome sketch (one input, for the node dev)
```yaml
# ble_client subscribed to 0x0FF0 / char 0x0002 (handle 0x0028)
on_notify:
  then:
    - lambda: |-
        auto &v = x;                      // std::vector<uint8_t>, the notification value
        if (v.size() < 13) return;
        if (v[0] != 0xC1 || v[5] != 0x10) return;         // C1 + control-push opcode
        // discriminator at v[11..]
        if (v[11]==0x08 && v[12]==0x01) {                 // f1=1 -> media
          uint8_t act = (v.size()>=15 && v[13]==0x10) ? v[14] : 1;   // f2, default play/pause
          const char* name = act==2 ? "music.prev" : act==3 ? "music.next" : "music.play_pause";
          // fire esphome.gtx2_input {input: name, node: ...}
        } else if (v[11]==0x08 && (v[12]==0x02 || v[12]==0x04)) {     // f1=2/4 -> find phone
          // fire esphome.gtx2_input {input: "find_phone", ...}
        }
```

---

## 2. Per-command opcode resolution (the 🟠 list)

Confidence: **[CAP]** wire-verified from captures · **[DART]** confirmed present in the creek
Dart layer but opcode-integer not extractable without blutter · **[WRONG-FAMILY]** the value
currently in the client is proven to belong to a *different* Starmax watch protocol.

| cmd | direction | current client opcode | resolved? | real transport | INPUT vs SETTING | confidence |
|---|---|---|---|---|---|---|
| `music` | watch→app (control) **and** app→watch (state) | 0x15 (guess) | **INPUT = op 0x10 f1=1** [CAP]; app→watch state push [DART, opcode Dart-only] | LE | **INPUT** (control) / SETTING (state push) | INPUT [CAP] |
| `camera` | watch→app (shutter) / app→watch (mode) | 0x1d (placeholder) | shutter = **classic HID** [CAP §9.6]; app→watch camera-mode = creek [DART], uncaptured | classic (shutter) | **INPUT** (shutter, walled) | [CAP] mechanism |
| `call` | watch→app + app→watch | 0x14 (guess) | **classic HFP** [CAP §8] — *no C1 call opcode exists on GTX2* | classic | **INPUT** (walled) | [CAP] |
| `sport-control` | both | 0x1a (`OP_SPORT`, inferred) | **UNRESOLVED** — never captured (§9.7/§E); creek `sport.pb.dart` exists [DART] | LE? | INPUT+SETTING | ✖ needs capture |
| `device-state` | app→watch | 0x82 | UNRESOLVED — 0x82 is [WRONG-FAMILY] (`SET_Device_State`, `0xDA` SDK) | LE (creek) | **SETTING** | ✖ Dart-only |
| `wrist-raise` | app→watch | 0x82 | UNRESOLVED — a field of device-state (State.wristUp), same wrong-family opcode | LE (creek) | **SETTING** | ✖ Dart-only |
| `sport-goals` | app→watch | 0x8A | UNRESOLVED — [WRONG-FAMILY] `SET_Goal_Sport` | LE (creek) | **SETTING** | ✖ Dart-only |
| `dnd` | app→watch | 0xB4 | UNRESOLVED — [WRONG-FAMILY]; **not observed on C1** (§10) | LE (creek) | **SETTING** | ✖ capture/blutter |
| `sedentary` | app→watch | 0xB6 | UNRESOLVED — [WRONG-FAMILY]; not observed on C1 | LE (creek) | **SETTING** | ✖ capture/blutter |
| `drink-water` | app→watch | 0xB7 | UNRESOLVED — [WRONG-FAMILY]; not observed on C1 | LE (creek) | **SETTING** | ✖ capture/blutter |
| `event-reminders`| app→watch | 0xBB | UNRESOLVED — [WRONG-FAMILY] `SET_Alarm_Even` | LE (creek) | **SETTING** | ✖ Dart-only |
| `nfc-list` | app→watch | 0x1c | UNRESOLVED (out of task scope) | — | SETTING | ✖ |

**Net for the 🟠 list:** the *INPUT* side is resolved (music/find-phone = LE `0x10`; camera/call =
classic). The *SETTING* side (device-state…event-reminders) is **not** resolvable from this
decompile — the GTX2 opcodes are Dart-AOT-only and, for DND/sedentary/drink, were never captured.
The current client values are proven **wrong-family**, so they must stay gated, not trusted.

---

## 3. Evidence & feasibility (why this is where it is)

### Feasibility verdict
GTX2 command-framing is **Dart-AOT-only** (`libapp.so`, plugin `creek_blue_manage`). It is NOT in
a tractable native `.so` (native `libcreek_protocol.so` only does CRC-CCITT + frame reassembly)
and NOT in the Java dex (see below). **blutter is the only route to the app→watch opcode
integers, and it balloons** (must match the exact Dart snapshot version, build the toolchain,
process a 29 MB AOT) — so per the honest-feasibility gate it was **not** pursued for the
low-priority settings. It was **not needed for the inputs**: captures already resolved those.

### Why the current client opcodes are wrong (decisive)
The client's 🟠 opcodes were seeded from the Java `com.starmax.bluetoothsdk` SDK (and the iOS
`REV_TYPE` header). **That SDK is a different Starmax watch family, not the GTX2:**

- `StarmaxSendRequest` frames start with **`0xDA`** (`header = 218`), not the GTX2 `0xC1`.
- Its `CrcCode` is **CRC-16/ARC** (table `[0, 0xC0C1, …]`, poly `0xA001`), not the GTX2's
  **CRC-16/CCITT-FALSE** (poly `0x1021`, proven in native `libcreek_protocol.so` `crc16`).
- Its send opcodes (`StarmaxSend.<cmd>()` → `a.x(op, …)`) collide with captured GTX2 meanings:
  `setTime`→8 (GTX2 set-time = **2**), `setState`→2 (GTX2 2 = **set-time**), `camera`→4 (GTX2 4 =
  **feature-bitmap**), `phone`→5 (GTX2 5 = **read-device-state**). Five byte-level conflicts.

This corrects the plan in `apk-protocol-analysis.md` (§9) to extract GTX2 opcodes from
`com.starmax.bluetoothsdk` — those opcodes are the wrong family. The GTX2 protocol lives in the
Dart `creek_blue_manage` plugin (`creek_command_protocol.dart`, `proto/*.pb.dart`), talking to
native `com.creek.creekprotocol.NativeBridge` (CRC-CCITT only).

### What IS shared and trustworthy
The **protobuf message schemas** are the same across both families (generated from one `.proto`):
`Notify.CameraControl{status,type}`, `Notify.MusicControl{status,type}`,
`Notify.PhoneControl{status,type,value}`, `Notify.NotDisturb/LongSit/DrinkWater{status,onOff,
window…}` — see `apk-protobuf-schema.md`. pbenum value names mined from the Dart AOT confirm the
control vocab: music = Play/Pause/Next/Previous, call = Incoming/Answer/HangUp/reject, camera =
TakePhoto. So the *payloads* the client builds are schema-correct; only the enclosing *opcode* is
unresolved for the settings.

### Tooling
jadx 1.5.6 (dex → `scratch/jadx-out/`), radare2 (native `.so` disasm), `strings` (Dart AOT).
