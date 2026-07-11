# Starmax GTX2 (Runmefit) BLE Protocol — Implementation Spec

Complete, capture-verified spec for the GTX2 command protocol. Framing basics are in
`docs/decode-notes.md`; this document supersedes/refines it where the raw packets disagree
(see **§11 Corrections to decode-notes**). Every schema below is decoded from real frames in
`captures/` (tshark 4.2.2 + a raw-protobuf parser; scripts in `scratch/protocol-decode/`).
All CRCs and lengths were re-derived from the bytes, not taken on faith.

Transport (unchanged, confirmed): Nordic UART Service. **app→watch = ATT handle `0x0026`
(Write Command)**, **watch→app = ATT handle `0x0028` (Handle Value Notification)**.

---

## 1. Frame envelope (CORRECTED)

```
off  0    : 0xC1   start-of-frame  (0xC3 = continuation fragment of a multi-PDU frame)
off  1    : seq    sequence counter; watch→app frames OR-in 0x80
off  2    : dir    0x01 = app→watch (command), 0x00 = watch→app (reply/push)
off  3    : 0x01   constant (protocol version)
off  4    : flag   sub-type/bank byte (0x00 or 0x01) — meaning is per-opcode
off  5    : OPCODE
off  6-7  : LEN    **16-bit LITTLE-ENDIAN** length  ← (decode-notes had this as 1 byte)
off  8-10 : 00 00 00   three reserved bytes (always zero observed)
off  11.. : PAYLOAD  (protobuf; or a binary record for opcode 0x0e flag=1)
[tail]    : CRC-16   2 bytes, little-endian — **watch→app protobuf frames only**
```

### 1.1 LEN + CRC rules are DIRECTION- and CLASS-dependent (the important correction)

| Frame class | LEN means | Trailing CRC? | payload slice |
|---|---|---|---|
| **watch→app, protobuf** (all opcodes incl. 0x0e flag=0, 0x13 flag=1) | `total − 2` | **yes**, CRC over bytes `[0 .. LEN)` | `buf[11:LEN]` |
| **app→watch, command** | `total` (whole frame) | **no** | `buf[11:LEN]` |
| **0x0e flag=1 binary health records** (both directions) | `total` | **no** | `buf[11:LEN]` |
| bind `0x01` command (app→watch) | `11` (header only) | 2 trailing `00` bytes | empty |

Verified: 100% of watch→app protobuf frames across all five command captures pass CRC; the
348 `0x0e`-flag1 records carry no CRC (frame length == LEN, no room for a trailer). The
2-byte-LE LEN is proven by the 377-byte weather command (`LEN = 79 01 = 0x0179 = 377`), which
reassembles byte-exact.

### 1.2 CRC-16/CCITT-FALSE (reference, verified)

poly `0x1021`, init `0xFFFF`, no reflect, xorout `0x0000`, stored **little-endian**, computed
over `frame[0 : LEN]` (from the `0xC1` SOF up to but not including the 2 CRC bytes).

```python
def crc16(data: bytes) -> int:          # returns value; store as struct.pack("<H", crc16(...))
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc
```
Check: `c182000100221000000000080110f401` → CRC `0x7c5e` (stored `5e 7c`). ✓

### 1.3 Fragmentation (0xC3)

Frames longer than the ATT MTU are split at the **C1 layer** (not L2CAP): the first PDU is a
normal `0xC1` frame; each continuation is `0xC3 | seq | <raw bytes>` with the **same seq**.
Reassemble by appending `pdu[2:]` of each `0xC3` until the accumulated length reaches the
declared total (LEN for writes / LEN+2 for reads), then decode. Example: the 0x16 dial-list
reply (`YHZN_1021@LC.bin`) spans one C1 + one C3.

### 1.4 Wire opcode namespace ≠ SDK REV_TYPE

The SDK enum (`0x81` bind, `0x88` set-time, `0xE1` sport-history, …) is a **higher-level
abstraction and does NOT appear on the wire**. The wire uses a small opcode set (`0x01`–`0x22`)
and multiplexes features inside protobuf and via the `flag` byte / the `0x0e` category index.
The table below maps wire opcode → SDK function by decoded behaviour, not by numeric value.

---

## 2. Master opcode table (wire opcodes actually observed)

| op | flag | dir | SDK function (by behaviour) | purpose | one real example |
|----|----|-----|------|---------|-------------------|
| `0x01` | 0 | W+N | `writeDeviceBind` / `readDeviceVersion` | bind + full device descriptor | W:`(empty)` → N: `08 d91f … 18"UC6228CI" …` |
| `0x02` | 0 | W+N | `writeDeviceDateTime` (0x88) | set date/time (+epoch, tz) | W:`0802121808ea0f1007180b2000281730…` |
| `0x03` | 0 | W+N | `writeUserInfo`+`SportGoal`+`MessageNotice` bundle | profile, goals, notif toggles | see §3.9 |
| `0x04` | 0 | W+N | `readMessageNotice` (0x0C) / feature bitmap | boolean toggle bitmap | W:`080110 02` → N:`0801 1002 1801…` |
| `0x05` | 0 | W+N | `readDeviceState` (0x02) | MAC + fw/version struct | N:`080110021a12000000000000e80707001800130031002700` |
| `0x07` | 0 | W+N | `readAlarmClocks`/`writeAlarmClocks` (0x35/0xB5) | **alarm clock get/set** | see §9.3 |
| `0x0e` | 0 | W+N | `HealthSwitch`/`RealTimeSwitch` config | health-detection master switches | see §5 |
| `0x0e` | 1 | W+N | **history/health data sync** (0x6x→0xEx family) | binary health records by category | see §6 |
| `0x10` | 0 | N | (watch→app push/control) | status ping **and** watch-originated controls: **media** (`f1=1`) & **find-phone** (`f1=2`); status `f1=3`/`f1=4` | N:`0803 1009`; media `08 01 10 01`; see §9.4–9.5 |
| `0x11` | 0 | W+N | notification — **detailed** (title/body) | push rich notification | W:`08011002180620642800 32 1a "How to use ExampleOrg.org"` |
| `0x12` | 0 | W+N | `writeWeather` (0xB9) | push weather (current+hourly+daily) | see §3.7 |
| `0x13` | 1 | W+N | notification — **summary/count** | push summary line | W:`08021000180220222a0e "4 new messages"` |
| `0x16` | 0 | W+N | `readDeviceDialInfo` (0xEC) | installed watch-face/resource list | see §3.10 |
| `0x18` | 0 | W+N | `writeFindDevice` (0x03) | **find-device / ring watch** | W:`08 02 10 01 18 01`=buzz on / `18 00`=off |
| `0x22` | 0 | W+N | generic setting/feature-flag query | read a setting value | W:`0801` → N:`080110 f401` (`f2=244`) |

Still not observed on the C1 channel (see §10): **workout GPS track**, per-app
**notification-switch write**, contacts, DND, sedentary/drink reminders. Now resolved and folded
in: **find-device** (0x18), **alarm** (0x07), **media control / find-phone** (0x10), **dial
install** (bulk plane) — see §9. Handled OFF the NUS channel by classic-BT profiles (Android
does them for free): **incoming call** = HFP (§8), **camera shutter** = HID (§9.6). The
`0xD1/0xD2/0xD4` bulk plane (dials, AGPS, firmware) is decoded in §9.1.

---

## 3. Per-feature request/response (decoded)

Notation: `fN` = protobuf field N. Values are straight from the capture.

### 3.1 Bind / device descriptor — `0x01`
- **Request** (app→watch): empty payload. Frame `c1 01 01 01 00 01 0b 00 00 00 00 00 00`
  (LEN=11 header-only + two `00` pad bytes — the one command frame that carries a trailer).
- **Response** (watch→app), 130 B protobuf, CRC ok. Decoded from
  `08d91f1001200130034a06000000000000…`:

| field | value | meaning |
|---|---|---|
| f1 | 4057 | protocol / build code |
| f2,f4,f5 | 1 | capability flags |
| f6 | 3 | (device class?) |
| f9 | `000000000000` | **MAC** (also f10, identical) |
| f11 | `{f1=3880, f3=56, f10=1}` | **firmware/version block** (fw 3880) |
| f13 | 1 | |
| f15 | 108 | |
| f16 | 1 | |
| f17 | `{f1..f11 = 1}` | **capability bitmap** (10 features enabled) |
| f18 | `"UC6228CI"` | **chipset/module id** (decode-notes' "UC62228CI" was a typo) |
| f19 | `{f1=466, f2=466, f3=233}` | **screen: width 466 × height 466**, f3=233 (radius/DPI) → round AMOLED |
| f21 | 67 | |
| f22 | 2 | |
| f23 | `{f1=0, f2=65, f3=0, f4=0, …}` | serial / build fingerprint |

Note f11.f1 = 3880 in `pairing`, 3829 in `workout` (build/uptime counter that increments).

### 3.2 Set time — `0x02`  (app→watch; watch acks empty)
Payload `f1=2, f2 = { time }` where the time message is:

| field | example | meaning |
|---|---|---|
| f1 | 2026 | **year** (plain int, not BCD) |
| f2 | 7 | month |
| f3 | 11 | day |
| f4 | 0 | hour (**local**) |
| f5 | 23 | minute |
| f6 | 42 | second |
| f7 | 5 | **weekday, Monday=0** (5 = Saturday; verified 2026-07-11 = Saturday) |
| f8 | 1783754622 | **Unix epoch seconds (UTC)** — decodes to 2026-07-11 07:23:42 UTC = 00:23 local |
| f9 | 1140 | timezone/DST descriptor — *UNRESOLVED units* (Pacific −7h was in effect) |

Real: `0802121808ea0f1007180b2000281730380540fedec7d20648f408`.

### 3.3 Device state — `0x05` (W+N)
- Request `f1=1, f2=0, f3=0`.
- Response `f1=1, f2=2, f3 = 18 raw bytes` = `000000000000` (MAC) + `e8 07 07 00 18 00 13 00
  31 00 27 00` (six 16-bit LE words: 2024,7,24,19,49,39 — a firmware build stamp; exact field
  split *UNRESOLVED*). A second empty `0x05` frame (seq+3) follows as an end/ack marker.

### 3.4 Notification — detailed — `0x11` (flag=0, app→watch)
`08 01 10 02 18 06 20 64 28 00 32 1a "How to use ExampleOrg.org" 3a 00`

| field | value | meaning |
|---|---|---|
| f1 | 1 | (present flag) |
| f2 | 2 | app/channel id (likely maps to `STMessageNotice` app enum) |
| f3 | 6 | notification category/icon |
| f4 | 100 | id/count |
| f5 | 0 | |
| f6 | `"How to use ExampleOrg.org"` | **UTF-8 title/text** |
| f7 | (empty) | **body** (empty in sample) |

Confirmed: the protocol carries full UTF-8 content, so a coordinator can push real
title+body. (The watch's own UI may collapse system notifications to a count.)

### 3.5 Notification — summary/count — `0x13` (flag=1, app→watch)
`08 02 10 00 18 02 20 22 2a 0e "4 new messages" 32 00`
→ `f1=2, f2=0, f3=2, f4=34, f5="4 new messages" (UTF-8 text), f6=(empty)`.
Note the text field differs from 0x11: **0x13 puts text in f5, 0x11 in f6**. Other samples in
`notif-real`: "5 new messages", "Syncing new mail".

### 3.6 (reserved)

### 3.7 Weather push — `0x12` (app→watch; no read counterpart) — `writeWeather`/0xB9
366-byte protobuf, fragmented (C1+C3). Top level `f1=2, f2=1, f3 = { forecast }`:

| f3 field | example | meaning |
|---|---|---|
| f1 | 7 | month |
| f2 | 11 | day |
| f3 | 0 | hour |
| f4 | 23 | minute (== capture minute; tracks "now") |
| f5 | 6 | **current condition code** (SDK codes 1–24; 6 = sunny) |
| f6 | 31 | **current temp** (°C) |
| f7 | 22 | (min-ish) |
| f8 | 31 | temp max |
| f9 | 22 | temp min |
| f10 | `"Anytown ABC"` | **location name** |
| f11 ×24 | `{f1=temp/hi, f2=temp}` | **24-hour hourly forecast** (e.g. 31/21, 31/20, 32/20 …) |
| f14 | 44 | |
| f16/f17/f18 | 5/0/5 | |
| f19 ×3 | `{f1=hi, f2=lo, f3=cond}` | **3-day daily forecast** (33/31/22, 32/33/21, 32/35/23) |
| f20 | `{5,47,20,33}` | |
| f22 | 101500 | **air pressure ×100 → 1015.00 hPa** |
| f23 | 24 zero bytes | reserved/hourly-AQI placeholder |
| f24 ×N | `{day, hi, lo, ?, 7}` | extended daily rows |
| f25 ×N | `{5, minute, 20, 33}` | |

Unit/AQI/UV subfields present but not individually pinned → treat unlabeled subfields as
*UNRESOLVED*. City, current temp, condition code, hourly[24], daily[3], and pressure are solid.

### 3.8 Setting query — `0x22`
Request `f1=1`. Response `f1=1, f2=244` (later also `f4=1, f5=1`). A generic key/value settings
read; f2=244 is the returned value. Exact setting identity *UNRESOLVED*.

### 3.9 User profile + goals + notif-toggles bundle — `0x03` (W+N)
Set example (`features2`): `f1=2, f2={profile}, f3={notif toggles}, f4={goals}`.

- **profile** f2: `f1=175` height cm · `f2=7000` weight (raw; ≈70.0 kg, ~0.01 kg units — value
  changed to 7500≈75 kg between captures) · `f3=0` · `f4=1998` **birth year** (→1930 after edit)
  · `f5=1` **sex (1=male)** · `f6=1`.
- **goals** f4: `f1=30, f2=12, f3=500, f4=8000` **step goal** (→10000 after edit) · `f5=5000`
  **distance goal (m)** · `f6=7, f7=1, f8=0`.
- **notif toggles** f3: ~12 booleans (per-app notification switches, all 1).

This bundle is where the SDK's `writeUserInfo`/`writeSportGoal`/`writeMessageNotice` land.

### 3.10 Watch-face / resource list — `0x16` (W+N) — `readDeviceDialInfo`/0xEC
Request `f1=0`. Response (fragmented) `f3=6, f4=12, f5=7, f6=1, f8=1`, then **repeated f10 file
entries** `{f1, f2, f3=size-bytes, f4=filename}`:

```
YHZN_1021@LC.bin  262144    CW06G_187_03.bin 229376   CW06G_187_04.bin 262144
CW07_6208_01.bin  196608    CW07_12607_01.bin 425984  CW07_M12603.bin   98304
num061109_10.bin  983040
```
Trailer: `f11=3145728` (total flash), `f12=2457600` (used), `f14="YHZN_1021@LC.bin"` (**active
dial**), `f15=4, f17=3, f18=12`.

---

## 4. Connect / bind handshake sequence (from `pairing-*`, in order)

The coordinator must replicate this exchange right after GATT connect (enable notifications on
`0x0028` first). Each line = one C1 frame; W=app→watch, N=watch→app.

| # | dir | op/flag | payload (req) → reply | purpose |
|---|-----|---------|------|---------|
| 1 | W | 0x01 | *(empty)* | **bind / hello** |
| 2 | N | 0x01 | device descriptor (MAC, fw 3880, `UC6228CI`, 466×466, caps) | bind reply |
| 3 | W | 0x22 | `f1=1` | read setting |
| 4 | N | 0x22 | `f1=1, f2=244` | setting reply |
| 5 | W | 0x05 | `f1=1,f2=0,f3=0` | read device state |
| 6 | N | 0x05 | MAC + build stamp | + empty 0x05 (seq 0x83) end-marker |
| 7 | W | 0x01 | *(empty)* | **re-read device info** (app does it twice) |
| 8 | W | 0x22 | `f1=1` | (pipelined) |
| 9 | N | 0x01 / 0x22 | descriptor / setting | replies |
|10 | W | 0x16 | `f1=0` | **read dial/resource list** |
|11 | N | 0x16 | file list (C1+C3) | reply |
|12 | W | 0x02 | year/…/epoch/tz | **SET TIME** |
|13 | N | 0x02 | *(empty)* | time ack |
|14 | W | 0x0e f0 | `f1=1` | read health switches |
|15 | N | 0x0e f0 | `f1=1,f2=1,…` 7 booleans | switch state |
|16 | W | 0x0e f0 | `f1=2, {08 cat 10 0}×7` (cats 0,1,2,3,4,5,7) | **write health switches** |
|17 | N | 0x0e f0 | `f1=2, f2=273` | ack |
|18 | W/N | 0x0e f1 | per-category data sync — see §6 | **history/health pull** |
|19 | N | 0x10 | `f1=3, f2=9` | watch ready/status push (interleaved) |

After bind the app loops §18 for categories `0,1,2,3,4,5,7`, each as a `read-data` then a
`read-status` request. Weather (0x12), notifications (0x11/0x13), and profile (0x03) are pushed
later as the user exercises them.

---

## 5. Health switches — `0x0e` flag=0 (protobuf)
- **Read**: W `f1=1` → N `f1=1, f2=1,f3=1,f4=1,f5=1,f6=1,f7=1,f9=1` (per-category enabled bits).
- **Write**: W `f1=2, f2=[ {f1=cat, f2=on} … ]` for categories `0,1,2,3,4,5,7`
  (`0802 1204080010 00 …`) → N `f1=2, f2=273`.
Categories align with `STHealthSwitch` (HR/BP/SpO2/stress/temp/glucose) + activity; exact
cat→metric numbering is pinned only partially (see §6).

---

## 6. History / health-data sync — `0x0e` flag=1 (BINARY, no CRC)

The workhorse. **Request is protobuf; response is a fixed binary record** (my protobuf parser
deliberately rejects it — field-0 garbage is the tell).

### 6.1 Request (app→watch), protobuf
`f1 = sub-op` (**0 = read data record, 1 = read config/status**) · `f2 = category index` ·
`f3 = offset/page` (0 in captures). e.g. `08 00 10 05 18 00` = read-data, category 5, offset 0.

### 6.2 Response (watch→app), binary record
Two header shapes seen; both embed a date and a data region:

```
Shape A (category 0):   02 00 | 20 <lenLo lenHi 00> | <u32 countB> | <yr:u16LE><mo:u8><dy:u8> | data…
Shape B (categories 1,2,5,7): 04 00 | 10 <cat> | 20 <u24 valА> | <u32 valB> | <yr:u16LE><mo><dy> | data…
```
- `yr:u16LE` = `ea 07` = **2026**, then month, day — the date marker is rock-solid and appears
  at off 10 (shape A) / off 12 (shape B). It anchors every record.
- Leading `02`/`04` = record-present flag; `10 <cat>` echoes the requested category.
- `read-status` requests (`f1=1`) return a short record `04 00 08 01 10 <cat>` (or `02 00 08 01`).

### 6.3 Category map (correlated; measured metric where confident)

| cat | plausible metric | evidence |
|-----|------------------|----------|
| 0 | **daily activity** (steps/cal/dist, +intraday HR) | biggest record; grew after workout: bytes `1c000000 44000000` (28/68) `2e000000 47000000` (46/71) intervals; tail `ff00…` HR-invalid markers + values in HR range (see below) |
| 1 | health metric A (HR-interval or BP) | 41 B record, mostly empty in captures |
| 2 | health metric B | 41–43 B record |
| 3 | (empty in captures) | `02 00 10 03` only |
| 4 | (empty in captures) | `02 00 10 04` only |
| 5 | **sleep** (largest/most transitions) | 89–98 B record; values `0900 0600 0300` = stage/duration runs |
| 7 | health metric C | 39 B record |

Concrete data-bearing example (cat 0, `features1` f3291): after HR was exercised the tail read
`… ff 00 ff 00 ff 00 ff 00 | 2e 57 07 4e 0c 4b 05 4e 0f 55` — the `ff` bytes are
"no-sample" markers and the trailing bytes include values `0x57=87, 0x4e=78, 0x4b=75, 0x55=85`
which sit squarely in the **plausible HR-bpm range**. The exact per-sample stride
(interleaved `<minute,value>` vs. packed values) is **UNRESOLVED** — captures are too sparse to
prove the layout. A controlled test with a known fixed HR/SpO2 reading is required to finish
cat→metric assignment and the sample encoding.

SpO2: not isolated to its own populated record in these captures (SpO2 sits in the ~90–100
range; no such run appears distinctly) → **UNRESOLVED**, likely one of cat 1/2/7.

---

## 7. Live push / watch-originated control — `0x10` (watch→app only)
Multiplexed watch→app channel keyed by `f1`:
- `f1=3` (`f2`=9 at connect, 15 mid-workout), `f1=4`: **status/ready ping** (records-available).
- `f1=1`: **media transport control** (§9.4). `f1=2`: **find-phone** (§9.5).

So `0x10` is both the periodic status ping AND the transport for watch-initiated phone controls
(media, find-phone). See §9.4–9.5 for the control payloads.

---

## 8. Incoming call / telephony — HFP (classic Bluetooth), NOT the NUS channel

The incoming-call signal does **not** use the C1/NUS protocol at all — there is **no call
opcode** on `0x0026`/`0x0028`. Calls are delivered over **classic-Bluetooth Hands-Free Profile
(HFP) via RFCOMM**, with the watch as HF/headset (HS) and the phone as Audio Gateway (AG).
Verified in `call-012300-*`: across the entire ring window (frames 23840–24160, 18:19:30–48
PDT) there are **zero** NUS frames — the watch rings purely from HFP. No caller number/text
ever appears in the NUS stream. (The "Anytown ABC" strings are all `0x12` weather; weather area
530 = the CA locale, unrelated to the caller.)

**SLC setup** (once, on link): standard HFP — `AT+BRSF`, `AT+BAC`, `AT+CIND=?`/`AT+CIND?`,
`AT+CMER=3,0,0,1`, `AT+CHLD=?`, **`AT+CLIP=1`** (enable caller-ID), **`AT+CCWA=1`**
(call-waiting), `AT+COPS`, `AT+CGMI`→`vendorX`, `AT+CGMM`→`SM-XXXXX0`. Indicator order from
`+CIND=?`: **1=call, 2=callsetup, 3=service, 4=signal, 5=roam, 6=battchg, 7=callheld**.

**Incoming-call sequence** (AG→HF, unsolicited):
```
+CIEV: 2,1     callsetup=1 (incoming)                 → watch starts ringing
RING                                                   ┐ repeats ~every 5 s
+CLIP: "+15550000000",145,,,"John Q Doe"             ┘ (4 RING/+CLIP pairs captured)
+CIEV: 1,1     call=1 (answered / active)
+CIEV: 2,0     callsetup=0
+CIEV: 1,0     call=0 (ended)
```
The watch issues `AT+CLCC` (list current calls) as HS during the ring.

**Caller-ID IS fully recoverable** from the `+CLIP` unsolicited result:
- **number** = `+15550000000` (type **145** = international, `+` prefix)
- **name/alpha** = `"John Q Doe"` (present → a *saved* contact, not an unknown number)

(The number was missed in an earlier byte-grep only because tshark dissects HFP text into
`bthfp.*` fields, so the ASCII digits never appear in the `btatt`/`btspp`/`data.data` fields —
an extraction artifact, not real absence. It is plainly present as `"+15550000000"`.)

**Answer / reject** (HF→AG, standard HFP): `ATA` = answer, `AT+CHUP` = hang up / reject,
`AT+CHLD=<n>` = hold/swap (watch advertised `+CHLD: (0,1,1x,2,2x,3)`). `AT+CHUP` observed at
end-of-call.

**Implication for the coordinator (Gadgetbridge):** incoming-call ring, caller number+name, and
answer/reject are **standard HFP driven by Android's Bluetooth HFP-AG stack automatically** —
NOT a custom feature to build on the NUS channel. Message notifications, by contrast, DO ride
NUS as `0x11`/`0x13`.

---

## 9. Phone-batch features — dial, find-device, alarm, media, find-phone, camera

**Mechanism matrix** — what the coordinator must implement on NUS vs. what Android's Bluetooth
stack provides for free:

| feature | direction | channel | who implements |
|---|---|---|---|
| Dial install | phone→watch | **NUS bulk plane** (D1→D2→D4) | coordinator |
| Dial apply/switch | phone→watch | auto-applied by install (standalone 0xED not captured) | coordinator |
| Find-device (ring watch) | phone→watch | **NUS C1 `0x18`** | coordinator |
| Alarm get/set | phone→watch | **NUS C1 `0x07`** | coordinator |
| Media transport (play/pause/next/prev) | watch→phone | **NUS C1 `0x10`** (NOT AVRCP) | coordinator |
| Find-phone (ring phone) | watch→phone | **NUS C1 `0x10`** push | coordinator |
| Camera shutter | watch→phone | **classic-BT HID** (mouse click) | Android |
| Incoming call | phone→watch | **classic-BT HFP** (§8) | Android |

Verified in `final-20260711-014454-*` (batch in the tail, ~18:35–18:44 PDT). Zero **AVRCP/AVCTP**
frames in the whole capture → media is not AVRCP. Two NEW C1 opcodes appeared: **`0x07`** and
**`0x18`**.

### 9.1 Dial install — NUS bulk plane (D1 announce → D2 chunks → D4 complete)
Watch faces, AGPS almanacs, and firmware all use a **separate bulk plane on the same NUS
handles** (first byte ≠ `0xC1`/`0xC3`). Verified installing custom dial `custom_id_25022.bin`
(231,293-byte ZIP; manifest `dial.json` seen in-stream: `{name:"CWR05G_23687", dial_version:4,
dial_type:6, resolution_ratio:"466x466", platform:"ats3085s", describe_name:"Vibrant Metal",
preview:"preview_0565.bmp"}`; the ZIP contains `dial.json`, `file.json`, `BG_0565.bmp`,
`kcal_*_8888.png`, …).

- **`D1` file-info announce** (app→watch): `D1 | status(00) | size:u32LE | size2:u32LE |
  type(0x0f) | filename<null-terminated>`. Real: `d1 00 7d870300 7d870300 0f
  "custom_id_25022.bin"\0` → size `0x0003877d` = 231293. Watch acks `d1 0000` on `0x0028`.
- **`D2` data chunks** (app→watch): `D2 | counter | <≤234 payload bytes>` — thousands of frames,
  reassembled in counter order. (Identical channel to the firmware DFU in decode-notes.)
- **`D4` transfer-complete** (app→watch): `D4 00 00 | u32`. Real: `d4 0000 35b70000`
  (`0x0000b735`). The u32 is a **checksum/CRC**, not the size (it ≠ 231293, and the AGPS D4
  `d4 0000 9bb80000` likewise ≠ its file size). Watch acks `d4 0000`.
- **Apply = automatic**: the install auto-activates the face. The post-install `0x16` dial-list
  read shows the active dial (field 14) = `custom_id_25022.bin` (was `YHZN_1021@LC.bin`). No
  separate C1 switch command was transmitted.
- The AGPS almanac (`ephemeris.gnss`, `offEphemeris.agnss`) uses the **same** D1/D2/D4 plane on
  connect — this is decode-notes' "0xD2 bulk", now with its D1/D4 control frames decoded.

*UNRESOLVED:* switching to an ALREADY-installed dial by Id (SDK `SET_Dial_Current`/0xED) was not
exercised (we only installed + auto-applied). Likely a small C1 command carrying the dial Id.

### 9.2 Find-device (ring/buzz the watch) — NUS C1 `0x18` (phone→watch)
`f1=2, f2=1, f3 = 1 (start buzz) / 0 (stop)`. Real: `08 02 10 01 18 01` → watch buzzes, acks
empty; `08 02 10 01 18 00` stops. (SDK `writeFindDevice`/`writeEndFindDevice`, same opcode,
distinguished by `f3` — this resolves decode-notes open item #5.)

### 9.3 Alarm — NUS C1 `0x07` (phone→watch) — RESOLVES the earlier UNRESOLVED
`f1 = 1 (get) / 2 (set)` · `f2 = alarm count` · `f3 = repeated alarm entry`. Alarm entry
(protobuf):
```
f1 = index      f2 = enabled(1)     f4 = hour     f5 = minute
f7 = 7-byte weekday-repeat (one byte per day; all-zero = one-shot)
f9,f10 = type / snooze (≈4, 10)     f3,f6,f8 = UNRESOLVED
```
Add (1 alarm): `08 02 10 01  1a1b 08 00 10 01 18 00 20 00 28 18 30 01 3a07 00000000000000 40 01
48 04 50 0a` → alarm[0], hour 0, minute 24. The **update** op edited minute 24→26 (`28 18`→`28
1a`) and wrote **two** alarms (`08 02 10 02 …`) with alarm[1] hour 1, minute 36. hour=f4 /
minute=f5 is confirmed by which bytes the add→update pair moved.

### 9.4 Media transport control (from the watch) — NUS C1 `0x10` push, NOT AVRCP
The capture has **zero AVRCP/AVCTP frames**. Media control is delivered as watch→app `0x10`
notifications: `f1=1, f2 = action`. Observed `f2 ∈ {1,2,3}` clustered in the media-test window
(18:37–18:40) = play/pause · next · previous (exact code↔action mapping inferred, not
label-verified). The coordinator must consume these on NUS and drive Android's media session
itself — there is no AVRCP for Android to bridge.

### 9.5 Find-phone (ring the phone, from the watch) — NUS C1 `0x10` push
Same watch→app `0x10` control channel, distinguished by `f1` (observed `08 02 10 02` and `08 04`
outside the media window, at 18:41/18:44). The app rings the phone on receipt. Mechanism (NUS
`0x10`) is certain; the **exact `f1`/`f2` code is tentative** — `0x10` multiplexes several
watch-originated events (routine status `f1=3 f2=9/15`, media `f1=1`, these). Needs a clean
single-action capture to pin the code.

### 9.6 Camera shutter (from the watch) — classic-BT HID, NOT NUS
The shutter is a **classic-Bluetooth HID input report — a mouse right-button click** (Report
Type Input, Protocol Code Mouse `0x02`, Button Right = 1), 3 press/release pairs at
18:42:34–40. Not NUS, not AVRCP, not a consumer/volume key. Android's HID stack delivers the
event; only 6 `bthid` frames exist. The coordinator does not implement this.

---

## 10. UNRESOLVED (needs a targeted capture)

1. **Dial switch-to-existing** (SDK `SET_Dial_Current`/0xED by Id) — only install+auto-apply was
   captured (§9.1); switching between already-installed faces was not exercised. Also
   **find-phone / media exact action codes** on `0x10` are tentative (§9.4–9.5) — need
   single-action captures. *(Alarm and find-device: now RESOLVED — §9.3 / §9.2.)*
2. **Workout GPS track** — no scaled lat/lon (Anytown ABC ≈ 39.26, −121.02) exists anywhere in
   the C1 channel (scanned 1e5/1e6/1e7 scales, LE/BE, signed/unsigned). GPS track and live
   sport metrics go via the **0xD2 bulk channel** or are phone-side; only the daily-activity
   (cat 0) and sleep (cat 5) records update post-workout. No `0xE1`-style sport record on C1.
3. **Health-record sample stride** and full **cat→metric map** (§6.3): HR range confirmed in
   cat 0; SpO2/BP/stress/temp categories not individually proven.
4. **Time f9=1140** timezone/DST units.
5. **0x22** setting identity; **0x04** exact bitmap meaning (fields 1–11,22,23,25 = booleans —
   probably `STMessageNotice` app switches, unconfirmed). (`0x10` push is now understood as the
   watch→phone control channel — §9.4–9.5.)
6. **contacts**, **DND**, **sedentary/drink reminders**, per-app **notification-switch write** —
   not exercised in any capture.

---

## 11. Corrections to `docs/decode-notes.md`
(decode-notes must not be edited — recording deltas here instead)

1. **LEN is 16-bit little-endian at off6–7**, not a 1-byte field at off6 with 4 reserved bytes.
   Reserved is off8–10 (3 bytes). Proven by the 377-byte weather frame (`LEN=79 01`).
2. **CRC is present only on watch→app protobuf frames** (LEN = total−2). app→watch commands
   carry **no CRC** (LEN = total); `0x0e` flag=1 binary records carry no CRC in either
   direction. decode-notes' "CRC over the whole frame, LEN excludes CRC" is true only for the
   watch→app protobuf class.
3. Module id is **`UC6228CI`** (8 chars), not `UC62228CI`.
4. Opcode meanings refined: `0x11` = detailed notification (text in f6), `0x13` = summary
   notification (text in f5, flag=1), **`0x12` = weather** (new), `0x03` = profile/goals bundle
   (new), `0x04` = boolean bitmap (new), `0x10` = watch push (new). The `0x0e` block is split
   into flag=0 (protobuf switches) and flag=1 (binary history sync).
5. Wire opcodes are a small namespace (`0x01`–`0x22`) and do **not** equal the SDK `REV_TYPE`
   values; SDK history opcodes `0x6x/0xEx` map onto `0x0e` flag=1 + a category index.
6. Two more wire opcodes decoded from the phone-batch capture: **`0x07` = alarm**, **`0x18` =
   find-device** (§9). The `0xD1/0xD4` frames are the **bulk-plane control** (file-info announce
   / transfer-complete) that brackets the `0xD2` chunk stream (§9.1) — not "TBD" as
   decode-notes had them. Incoming call = HFP (§8), camera shutter = HID (§9.6): both are
   classic-BT, off the NUS channel entirely.

---

## Appendix — reproduce

```
scratch/protocol-decode/decode.py     <capture.log> [ophex,...]   # full frame decode
scratch/protocol-decode/inventory.py                              # opcode census + CRC audit
scratch/protocol-decode/buckets.py    <ophex> [capname]           # sub-command buckets
scratch/protocol-decode/health.py     <capture.log>               # 0x0e flag1 req/resp pairing
```
tshark filter: `btatt.handle == 0x0026 || btatt.handle == 0x0028`; opcode = value byte index 5.
