> 🔒 **PRIVATE RESEARCH ONLY — DO NOT INCLUDE IN, ATTACH TO, OR CITE FROM THE GADGETBRIDGE PR.**
> This document is derived **verbatim from the proprietary Runmefit iOS SDK headers**. Under
> Gadgetbridge's clean-room policy (`docs/gadgetbridge-pr-checklist.md` §0.1), anything derived
> from proprietary / decompiled / leaked sources is **rejected**. Keep this file out of the
> upstream lineage entirely: its symbol names must never appear in committed code, comments,
> commit messages, the device-request issue, or any attached capture/notes. The coordinator must
> be justifiable from our own BLE captures (`docs/decode-notes.md`, `docs/protocol-spec.md`
> capture examples) alone. Use this file only as a private, offline sanity-check.

# Runmefit / Starmax GTX2 BLE Protocol Reference

**The Rosetta stone for the Starmax GTX2 (Runmefit) BLE protocol.**

Source of truth: the cleartext Objective-C headers shipped inside the Runmefit iOS SDK
demo app at `RunmefitSDKDemo/RunmefitSDK.framework/Headers/` plus the demo's own
`STBleManager` (which holds the GATT UUIDs). Every numeric value below is quoted
**verbatim** from a header. Anything not present in the headers is explicitly marked
`(not in headers — resolve from pcap)`.

> Convention note: the SDK's `.m` implementation for `STBlueToothSender` /
> `STBlueToothData` is compiled into the framework binary and is **not** in cleartext,
> so the exact byte-level frame layout (start byte, length-field position, CRC
> algorithm/position) is **inferred**, not quoted. The opcode *values*, enum integers,
> and struct field lists **are** quoted directly. Where a Sender method's opcode is not
> literally enumerated in a header it is flagged.

---

## (a) Transport / Framing Summary

### GATT profile — Nordic UART Service (NUS)

> ⚠️ **SDK header vs. actual firmware:** these are the UUIDs the *SDK/APK* declares. The GTX2
> firmware does **not** expose Nordic UART — on-device GATT discovery shows a **custom `0x0FF0`
> command service** (char `0x0001`/`0x0002` at ATT handles `0x0026`/`0x0028`; see
> [`decode-notes.md`](decode-notes.md) / [`protocol-spec.md`](protocol-spec.md)). This table
> documents the SDK's declaration, not the wire truth.

Defined in `RunmefitSDK.framework/Headers/RunmefitSDK.h`:

| Role | UUID | Notes |
|---|---|---|
| Service | `6E400001-B5A3-F393-E0A9-E50E24DCCA9D` | Standard Nordic UART Service (NUS) |
| Write characteristic (app → watch) | `6E400002-B5A3-F393-E0A9-E50E24DCCA9D` | `#define UUID_Write_Char` — NUS RX |
| Notify characteristic (watch → app) | `6E400003-B5A3-F393-E0A9-E50E24DCCA9D` | `#define UUID_Notify_Char` — NUS TX; app enables notify on it |

The demo (`STBleManager.m`) discovers all services, matches `UUID_Service`, then within it
grabs `UUID_Write_Char` (stored as `writeCharacter`) and enables notifications on
`UUID_Notify_Char`. Connected-device rediscovery uses
`retrieveConnectedPeripheralsWithServices:[UUID_Service]`.

**Advertised name:** `GTX2-****` (per project brief). Pairing is driven through the app /
this write channel — a vendor bind step, not iOS system pairing (see `writeDeviceBind` /
`writeDevicePair`).

### Write mode & MTU / chunking

- Normal commands are written **with response**:
  `writeValue:forCharacteristic:type:CBCharacteristicWriteWithResponse`
  (`STBleManager.m` `writeCommand:`).
- Bulk transfers (event reminders, bin/OTA/dial/UI/language files) are split into
  MTU-sized packets and written **without response**
  (`CBCharacteristicWriteWithoutResponse`), sized from
  `maximumWriteValueLengthForType:`. See `STBlueToothData writeBinFileInfo:...` and
  `writeAlarmEvens:...` which both take a `BlockReadInterval:` (a.k.a. `deviceMtu` /
  block size).
- The watch reports its **receive-buffer size** in the version response under key
  `ST_GetDeviceMtuKey` ("设备接收buf大小(字节)" = device RX buffer size in bytes). The demo
  stores this as `blockReadInterval`; an example value seen in demo code is **4104**.
  You must fetch the version/MTU (`readDeviceVersion`) before large transfers.

### Frame structure (inferred — confirm against pcap)

Confirmed present from the headers:

- **1-byte opcode** per command/response. The full opcode space is the `REV_TYPE` enum
  (0x02…0xF2) plus `STHistoryCmd` (0x61…0x6E) and `STlPhotoContrl` (0x01…0x03). Opcodes
  fit in a single byte.
- **A CRC/checksum exists.** `STMath` exposes `+ (NSData *)getCrcData:(NSData *)data;`
  and the response status enum `ERROR_TYPE` includes `RES_CrcError = 0x02` and
  `RES_LenError = 0x03`, proving the frame carries both a **length** field and a **CRC**
  that the watch validates. CRC width/polynomial/position: `(not in headers — resolve from pcap)`.
- **Endianness:** multi-byte scalars are packed via `STMath shortToBytes:` (2B) and
  `intToBytes:` (4B). The concrete byte order is `(not in headers — resolve from pcap)`;
  verify with a known value (e.g. the 4-byte file length in the bin-file-info block, below).
- **Response status byte:** parsed responses surface an `ERROR_TYPE` (0x00 = OK). Its exact
  offset in the frame is `(not in headers — resolve from pcap)`.

Start/sync byte, exact `[opcode | len | payload | crc]` ordering, and per-frame
header length: **`(not in headers — resolve from pcap)`**. Line the pcap up against the
opcode table below; the 1-byte opcode is the anchor.

### Opcode ↔ direction convention (inferred pattern)

The opcode's **high bit (0x80) encodes read vs. write**, not direction:

- **Read/query** command → opcode with **bit7 clear** (`0x0X`, `0x3X`, `0x70`, and the
  `0x6X` history block). Prefix `REV_` in the enum.
- **Write/set** command → same base opcode with **bit7 set** (`0x8X`, `0xBX`, `0xF1`).
  Prefix `SET_` in the enum. Generally `set_opcode = read_opcode | 0x80`.
- **History/big-data:** the read *command* uses `STHistoryCmd` (`0x61`–`0x6E`); the watch's
  data *notification* uses the same value `| 0x80` → `REV_History_*` (`0xE1`–`0xEE`).
  (e.g. `ST_History_Sport 0x61` → `REV_History_Sport 0xE1`.)

**Direction is determined by the characteristic** (writes on `6E400002`, notifications on
`6E400003`), *not* by the opcode. The same opcode value appears on the command and on the
watch's reply/ack. The parser callback signature confirms this:
`notifyRunmefit:… Complete:^(NSError*, REV_TYPE revType, ERROR_TYPE errorType, id responseObject)`
— it dispatches parsed notifications on `revType` (the opcode) + `errorType` (status).

`RunmefitSDK.h` also defines dictionary keys used to hand parsed results up:
`Nof_Revice_Data_Key`, `ST_RevType_Key` (CMD), `ST_ErrorType_Key` (ERROR).

---

## (b) Command Table

Direction column: **W** = app→watch write (on `6E400002`); **N** = watch→app
notification/response (on `6E400003`); **W+N** = write that also produces a reply/ack.

Opcode column quotes the matching `REV_TYPE`/`STHistoryCmd` value. The method↔opcode
mapping is inferred by name (Sender `.m` is compiled); it is high-confidence except where
flagged. "Payload" lists the model/params carried; field-level layouts are in appendix (d).

### Simple settings (`STBlueToothSender`)

| Command (method) | Opcode | Dir | Payload / params | Notes |
|---|---|---|---|---|
| `writeDeviceBind` | `0x81` REV_Device_Bind | W+N | — | Vendor bind/handshake. Result key `ST_DeviceBindKey`. |
| `readDeviceState` | `0x02` REV_Device_State | W+N | — | Reply carries device-state fields (see keys). |
| `writeDeviceState:` | `0x82` SET_Device_State | W+N | `STDeviceState` | time format, unit, temp unit, language, backlight, brightness, raise-wrist |
| `writeFindDevice` | `0x03` REV_Device_Lost | W | — | Start "find my watch" (buzz). |
| `writeEndFindDevice` | `0x03` REV_Device_Lost | W | — | Stop find. Same opcode as start; distinguished by payload `(resolve from pcap)`. |
| `writePhotoContrl:` | `0x04` REV_Device_Camera | W+N | `STlPhotoContrl` (1B: 0x01/0x02/0x03) | Camera remote. Key `ST_PhotoGraphModeKey`. |
| `readDeviceBattery` | `0x86` REV_Device_Battery | W+N | — | Reply: `ST_GetElectricityKey` (%), `ST_GetElectricityStateKey` (1=charging) |
| `readDeviceVersion` | `0x87` REV_Device_Version | W+N | — | Reply: firmware/UI version, **MTU (`ST_GetDeviceMtuKey`)**, W/H, screen shape (0 round/1 square), model, capability flags — see keys |
| `readDeviceDateTime` | `0x08` REV_Update_Time | W+N | — | Reply: Y/M/D/H/M/S/zone |
| `writeDeviceDateTime` | `0x88` SET_Update_Time | W+N | current time (no model arg; SDK reads system clock) | Y/M/D/H/M/S + timezone |
| `readUserInfo` | `0x09` REV_User_Info | W+N | — | |
| `writeUserInfo:` | `0x89` SET_User_Info | W+N | `STlUserInfo` | sex, age, height(cm), weight(0.1kg) |
| `readSportGoal` | `0x0A` REV_Goal_Sport | W+N | — | |
| `writeSportGoal:` | `0x8A` SET_Goal_Sport | W+N | `STlSportGoal` | step / calories(kcal) / distance(km) |
| `writeDevicePair` | `0x8B` REV_Device_Pair | W+N | — | Bluetooth system pairing trigger |
| `readMessageNotice` | `0x0C` REV_State_Notification | W+N | — | app-notification switches |
| `writeMessageNotice:` | `0x8C` SET_State_Notification | W+N | `STMessageNotice` | per-app notify toggles (see keys) |
| `readCurrentHealth` | `0x8D` REV_Health_Current | W+N | — | Live snapshot: steps/cal/dist/sleep/HR/BP/SpO2/stress/MET/MAI/temp/glucose (see `ST_GetCurrentValue*Key`) |
| `readHealthSwitch` | `0x0E` REV_Health_Switch | W+N | — | |
| `writeHealthSwitch:` | `0x8E` SET_Health_Switch | W+N | `STHealthSwitch` | HR/BP/SpO2/stress/temp/glucose master switches |
| `writeFactorySetting` | `0x8F` SET_Factory_Setting | W+N | — | Factory reset |

### Complex settings (`STBlueToothSender`)

| Command (method) | Opcode | Dir | Payload | Notes |
|---|---|---|---|---|
| `readConfigMeasureHR` | `0x31` REV_Interval_HR | W+N | — | |
| `writeConfigMeasureHR:` | `0xB1` SET_Interval_HR | W+N | `STConfigMeasureHR` | HR measurement window + interval(min) + high-HR threshold |
| `readCommonContacts` | `0x32` REV_Contact_Common | W+N | — | |
| `writeCommonContacts:` | `0xB2` SET_Contact_Common | W+N | `NSArray<STContacts*>` | name + phone list |
| `readSosContacts` | `0x33` REV_Contact_SOS | W+N | — | |
| `writeSosContacts:` | `0xB3` SET_Contact_SOS | W+N | `NSArray<STContacts*>` | SOS contacts (`isSOS = YES`) |
| `readNoDisturb` | `0x34` REV_Remind_NoDisturb | W+N | — | |
| `writeNoDisturb:` | `0xB4` SET_Remind_NoDisturb | W+N | `STNoDisturb` | DND on/all-day + time window |
| `readAlarmClocks` | `0x35` REV_Remind_AlarmClock | W+N | — | |
| `writeAlarmClocks:` | `0xB5` SET_Remind_AlarmClock | W+N | `NSArray<STAlarmClock*>` | alarm: on/hour/min/type/7-day cycle |
| `readSedentaryAlarmInterval` | `0x36` REV_Remind_Sedentary | W+N | — | |
| `writeSedentaryAlarmInterval:` | `0xB6` SET_Remind_Sedentary | W+N | `STAlarmInterval` | on + window + interval(min) |
| `readDrinkWaterAlarmInterval` | `0x37` REV_Remind_DrinkWater | W+N | — | |
| `writeDrinkWaterAlarmInterval:` | `0xB7` SET_Remind_DrinkWater | W+N | `STAlarmInterval` | on + window + interval(min) |
| `writeWeather:` | `0xB9` SET_Info_Weather | W | `NSArray<STWeather*>` | push weather forecast (no read counterpart) |
| `readAlarmEvens` | `0x3B` REV_Alarm_Even | W+N | — | event reminders |
| `writeAlarmEvens:...` (on `STBlueToothData`) | `0xBB` SET_Alarm_Even | W (chunked) | `NSArray<STAlarmEvent*>` | multi-packet; needs `BlockReadInterval` (MTU). Content is Unicode, ≤254 bytes / 127 chars |
| `readSportConfig` | `0x3C` REV_Sport_Config | W+N | — | which sport modes are enabled on watch |
| `writeSportConfig:` | `0xBC` SET_Sport_Config | W+N | `STSportConfig` | enable/disable sport modes (see string keys) |

### Data sync — history (`STBlueToothSender`)

Command opcode is `STHistoryCmd` (`0x6X`); the watch streams back under the paired
`REV_History_*` opcode (`0xEX = 0x6X | 0x80`). History reads take a date `yyyyMMdd`
(except sport, which takes a `resend` BOOL).

| Command (method) | Cmd opcode | Resp opcode | Dir | Notes |
|---|---|---|---|---|
| `readSportModeHistory:` (BOOL resend) | `0x61` ST_History_Sport | `0xE1` REV_History_Sport | W→N | resend: 1=re-send, 0=don't. Workout records (duration/type/step/dist/speed/cal/pace/stride + HR series) |
| `readStepAndSleepHistoryWithDate:` | `0x62` ST_History_Step | `0xE2` REV_History_Step | W→N | steps/cal/dist + sleep stages (1 onset,2 light,3 deep,4 awake) |
| `readHeartRateHistoryWithDate:` | `0x63` ST_History_HR | `0xE3` REV_History_HR | W→N | HR series + sample interval |
| `readBloodPressureHistoryWithDate:` | `0x64` ST_History_BP | `0xE4` REV_History_BP | W→N | |
| `readBloodOxygenHistoryWithDate:` | `0x65` ST_History_BQ | `0xE5` REV_History_BQ | W→N | SpO2 |
| `readPhysicalPressureHistoryWithDate:` | `0x66` ST_History_Pressure | `0xE6` REV_History_Pressure | W→N | stress |
| `readMetsHistoryWithDate:` | `0x67` ST_History_Met | `0xE7` REV_History_Met | W→N | METs |
| `readTemperatureHistoryWithDate:` | `0x68` ST_History_Temp | `0xE8` REV_History_Temp | W→N | body temp |
| `readMaiHistoryWithDate:` | `0x6E` ST_History_Mai | `0xEE` REV_History_Mai | W→N | "MAI" vitality index |
| `readSugarHistoryWithDate:` | `0x72` *(inferred = 0xF2 & 0x7F; **not in headers — resolve from pcap**)* | `0xF2` REV_History_Sugar | W→N | blood glucose |
| `readHistoryValidDate:` (`STHistoryCmd`) | `0x69` *(inferred = 0xE9 & 0x7F; **not in headers — resolve from pcap**)* | `0xE9` REV_History_ValidDate | W→N | payload byte = which `STHistoryCmd` type; returns list of dates that have data |

### Watch faces / files / real-time (`STBlueToothSender` + `STBlueToothData`)

| Command (method) | Opcode | Dir | Payload | Notes |
|---|---|---|---|---|
| `readDeviceDialInfo` | `0x6C` *(inferred = 0xEC & 0x7F; **not in headers — resolve from pcap**)* / resp `0xEC` REV_Dial_Info | W+N | — | list of installed dials + current (keys `ST_GetDial*`) |
| `writeCurrentDeviceDial:` (int Id) | `0xED` SET_Dial_Current | W+N | dial Id | switch active watch face. Id ranges: 1–5000 built-in, 5001–25000 custom, 25001–65535 market |
| `writeBinFileInfo:Data:...` (on `STBlueToothData`) | `0xEA` REV_Bin_File_Info | W (chunked) | file-info header (see appendix d) | announce a file transfer (dial/UI/language/firmware) |
| *(file data chunks)* | `0xEB` REV_Bin_File | W (chunked) → N progress | raw file bytes, MTU-split | progress via `PROGRESS_TYPE` (0x80 start / 0x81 4K-done / 0x82 final / 0x83 timeout) |
| `readRealTimeSwitchs` | `0xF1` REV_RealTime_Switch | W+N | — | which live streams are on |
| `writeRealTimeSwitchs:` | `0x70` SET_RealTime_Switch | W+N | `STRealTimeSwitchs` | toggle live gsensor/steps/HR/BP/SpO2/temp/glucose streaming |
| *(real-time data push)* | `0x71` REV_RealTime_DATA | N | — | spontaneous live-data notifications while switches are on (keys `ST_GetRealTime*` / `ST_GetCurrentValue*`) |

### Image helpers (`STBlueToothSender`, not BLE opcodes)

`+ getRGB656DataWith:(UIImage*)` and `+ getRGB656DataWithR:G:B:` convert images/colors to
**RGB565** (2 bytes/pixel, big-endian: `pByte[0]=(px>>8)&0xFF; pByte[1]=px&0xFF`) for
custom dial backgrounds. Used to build the bin-file payload, not a standalone command.

---

## (c) Enum / Constant Appendix (verbatim)

### `REV_TYPE` — opcode master list (`STBlueToothData.h`)
```
REV_Device_Bind         = 0x81   // 绑定设备 bind device
REV_Device_State        = 0x02   // 设备状态(获取) device state (get)
SET_Device_State        = 0x82   // 设备状态(设置) device state (set)
REV_Device_Lost         = 0x03   // 查找设备 find device
REV_Device_Camera       = 0x04   // 拍照控制 camera control
REV_Device_Battery      = 0x86   // 获取电池电量 battery
REV_Device_Version      = 0x87   // 获取设备版本信息 version info
REV_Update_Time         = 0x08   // 时间时区(获取) time/zone (get)
SET_Update_Time         = 0x88   // 时间时区(设置) time/zone (set)
REV_User_Info           = 0x09   // 用户信息(获取) user info (get)
SET_User_Info           = 0x89   // 用户信息(设置) user info (set)
REV_Goal_Sport          = 0x0A   // 一天运动目标(获取) daily goal (get)
SET_Goal_Sport          = 0x8A   // 一天运动目标(设置) daily goal (set)
REV_Device_Pair         = 0x8B   // 蓝牙系统配对 BT pairing
REV_State_Notification  = 0x0C   // 消息推送开关(获取) notification switches (get)
SET_State_Notification  = 0x8C   // 消息推送开关(设置) notification switches (set)
REV_Health_Current      = 0x8D   // 获取当前设备运动数据 current health snapshot
REV_Health_Switch       = 0x0E   // 健康数据检测开关(获取) health switches (get)
SET_Health_Switch       = 0x8E   // 健康数据检测开关(设置) health switches (set)
SET_Factory_Setting     = 0x8F   // 恢复出厂设置 factory reset

REV_Interval_HR         = 0x31   // 心率检测间隔(获取) HR interval (get)
SET_Interval_HR         = 0xB1   // 心率检测间隔(设置) HR interval (set)
REV_Contact_Common      = 0x32   // 常用联系人(获取) contacts (get)
SET_Contact_Common      = 0xB2   // 常用联系人(设置) contacts (set)
REV_Contact_SOS         = 0x33   // 紧急联系人(获取) SOS contacts (get)
SET_Contact_SOS         = 0xB3   // 紧急联系人(设置) SOS contacts (set)
REV_Remind_NoDisturb    = 0x34   // 勿扰(获取) DND (get)
SET_Remind_NoDisturb    = 0xB4   // 勿扰(设置) DND (set)
REV_Remind_AlarmClock   = 0x35   // 闹钟(获取) alarms (get)
SET_Remind_AlarmClock   = 0xB5   // 闹钟(设置) alarms (set)
REV_Remind_Sedentary    = 0x36   // 久坐提醒(获取) sedentary (get)
SET_Remind_Sedentary    = 0xB6   // 久坐提醒(设置) sedentary (set)
REV_Remind_DrinkWater   = 0x37   // 喝水提醒(获取) drink-water (get)
SET_Remind_DrinkWater   = 0xB7   // 喝水提醒(设置) drink-water (set)
SET_Info_Weather        = 0xB9   // 推送天气 push weather
REV_Alarm_Even          = 0x3B   // 事件提醒(获取) event reminder (get)
SET_Alarm_Even          = 0xBB   // 事件提醒(设置) event reminder (set)
REV_Sport_Config        = 0x3C   // 运动模式配置(获取) sport-mode config (get)
SET_Sport_Config        = 0xBC   // 运动模式配置(设置) sport-mode config (set)

REV_History_Sport       = 0xE1   // 同步运动 sync workouts
REV_History_Step        = 0xE2   // 同步记步/睡眠 sync steps/sleep
REV_History_HR          = 0xE3   // 同步心率 sync HR
REV_History_BP          = 0xE4   // 同步血压 sync BP
REV_History_BQ          = 0xE5   // 同步血氧 sync SpO2
REV_History_Pressure    = 0xE6   // 同步压力 sync stress
REV_History_Met         = 0xE7   // 同步梅脱 sync METs
REV_History_Temp        = 0xE8   // 同步温度 sync temperature
REV_History_ValidDate   = 0xE9   // 获取有效日期列表 valid-date list
REV_Bin_File_Info       = 0xEA   // 发送文件信息 file info (OTA/dial/UI/lang)
REV_Bin_File            = 0xEB   // 文件传输 file transfer
REV_Dial_Info           = 0xEC   // 获取表盘信息 dial info
SET_Dial_Current        = 0xED   // 切换当前显示表盘 switch active dial
REV_History_Mai         = 0xEE   // 同步Mai sync MAI

SET_RealTime_Switch     = 0x70   // 实时数据开关(设置) real-time switches (set)
REV_RealTime_Switch     = 0xF1   // 实时数据开关(获取) real-time switches (get)
REV_RealTime_DATA       = 0x71   // 实时数据上发(获取) real-time data push
REV_History_Sugar       = 0xF2   // 同步血糖 sync blood glucose
```

### `STHistoryCmd` — history read command opcodes (`STBlueToothSender.h`)
```
ST_History_Sport    = 0x61   // 同步运动   (resp 0xE1)
ST_History_Step     = 0x62   // 同步记步/睡眠 (resp 0xE2)
ST_History_HR       = 0x63   // 同步心率   (resp 0xE3)
ST_History_BP       = 0x64   // 同步血压   (resp 0xE4)
ST_History_BQ       = 0x65   // 同步血氧   (resp 0xE5)
ST_History_Pressure = 0x66   // 同步压力   (resp 0xE6)
ST_History_Met      = 0x67   // 同步梅脱   (resp 0xE7)
ST_History_Temp     = 0x68   // 同步温度   (resp 0xE8)
ST_History_Mai      = 0x6E   // 同步Mai    (resp 0xEE)
```
(Used as both the read-command opcode and the type selector passed to
`readHistoryValidDate:`.)

### `ERROR_TYPE` — response status byte (`STBlueToothData.h`)
```
RES_Correct  = 0x00   // command OK
RES_CmdError = 0x01   // bad command code
RES_CrcError = 0x02   // bad checksum   → confirms a CRC field exists
RES_LenError = 0x03   // bad data length → confirms a length field exists
RES_Invalid  = 0x04   // data invalid
RES_Time_Out = 0x05   // data timeout
```

### `PROGRESS_TYPE` — file-transfer progress (`STBlueToothData.h`)
```
RES_START   = 0x80   // start
RES_DONE    = 0x81   // 4K block done
RES_FINAL   = 0x82   // all done
RES_TIMEOUT = 0x83   // timeout
```

### `STlPhotoContrl` — camera control payload (`STBlueToothSender.h`)
```
STlPhotoContrlStart     = 0x01   // enter camera
STlPhotoContrlEnd       = 0x02   // exit camera
STlPhotoContrlTakePhoto = 0x03   // shutter
```

### `STAlarmClockType` — alarm category (`STAlarmClock.h`)
```
STAlarmClockTypeDefault      = 0x00  // default
STAlarmClockTypeDrink        = 0x01  // drink
STAlarmClockTypeTakeMedicine = 0x02  // medicine
STAlarmClockTypeEat          = 0x03  // eat
STAlarmClockTypeSport        = 0x04  // sport
STAlarmClockTypeSleep        = 0x05  // sleep
STAlarmClockTypeAwake        = 0x06  // wake
STAlarmClockTypeDate         = 0x07  // date
STAlarmClockTypeParty        = 0x08  // party
STAlarmClockTypeMeeting      = 0x09  // meeting
```

### `STAlarmEventType` — event reminder category (`STAlarmEvent.h`)
```
STEventTypeImportance = 1   // important
STEventTypeWork       = 2   // work
STEventTypeLive       = 3   // life
STEventTypeOther      = 4   // other
```
Also, event `cycleType` field (per header comment): 1 single / 2 daily / 3 weekly /
4 monthly / 5 yearly. Weekly `cycle` is a bitfield, bit0 = Monday.

### `STlTimeMode` (`STDeviceState.h`)
```
STlTimeModeHour24 = 0x00   // 24-hour (default)
STlTimeModeHour12 = 0x01   // 12-hour
```

### `STUnit` (`STDeviceState.h`)
```
STUnitMetric   = 0x00   // metric (default)
STUnitImperial = 0x01   // imperial
```

### `STlTemperatureUnit` (`STDeviceState.h`)
```
STlTemperatureUnitCelsius    = 0x00   // Celsius (default)
STlTemperatureUnitFahrenheit = 0x01   // Fahrenheit
```

### `STlLanguage` (`STDeviceState.h`) — active values
```
STlLanguageChinese     = 0x00   // Simplified Chinese
STlLanguageTd_chinese  = 0x01   // Traditional Chinese
STlLanguageEnglish     = 0x02   // English
STlLanguageRussian     = 0x03   // Russian
STlLanguageFrench      = 0x04   // French
STlLanguageSpanish     = 0x05   // Spanish
STlLanguageGerman      = 0x06   // German
STlLanguageJapan       = 0x07   // Japanese
STlLanguageItaly       = 0x08   // Italian
STlLanguageKorean      = 0x09   // Korean
STlLanguageNetherlands = 0x0A   // Dutch
STlLanguageThai        = 0x0B   // Thai
```
Commented-out (defined by convention but disabled in this build):
`Ukrainian 0x0C, Portuguese 0x0D, Polish 0x0E, Romanian 0x0F, Turkish 0x10, Arabic 0x11`.

### Weather condition codes (`STWeather.h conditionCode`, 1-based)
```
1 light rain    2 moderate rain   3 heavy rain    4 overcast     5 cloudy
6 sunny         7 haze            8 typhoon       9 thunderstorm 10 hail
11 light snow   12 moderate snow  13 heavy snow   14 sleet       15 sandstorm
16 snow+hail    17 gale           18 strong wind  19 light wind  20 tornado
21 tropical storm  22 thunder     23 severe thunder  24 unknown
```
`STWeather.unit`: 0 = Celsius, 1 = Fahrenheit. `AQI`: 1 good / 2 fair / 3 poor.

### Real-time / health switch semantics (from `STBlueToothString.h` comments)
Health master switches (`ST_Switch*Key`) and real-time streams (`ST_GetRealTime*OnKey`):
`HR (心率), BP (血压), BO/BQ (血氧 SpO2), PP (压力 stress), TP (温度 temp), BS (血糖 glucose)`
— each `1 = on, 0 = off`. Real-time adds `gsensor` and `sdc` (计步/卡路里/距离 =
steps/calories/distance).

### Sport-mode keys (`STBlueToothString.h`) — active list
```
walk, run, ride, indoorRun, freeTrain, football, basketball, badminton, ropeSkip,
climb, happyBike, yoga, onFoot, fastWalking, ellipticalMachine, strengthTraining
```
(`STSportConfig.h` header shows ~100 more sport types commented out — this build exposes
only the 16 above.)

### Parsed-response dictionary keys (`STBlueToothString.h`, `RunmefitSDK.h`)
String keys, not wire bytes — they name the fields the SDK extracts from each notification.
Groups: device version/caps (`ST_GetVersionNumberKey`, `ST_GetUIVersionNumberKey`,
`ST_GetDeviceMtuKey`, `ST_GetDeviceWidthKey`, `ST_GetDeviceHeightKey`,
`ST_GetDeviceShapeKey` [0 round/1 square], `ST_GetDeviceModelKey`, `ST_ForcedUpgradeUIKey`,
`ST_DifferentialUpgradeKey`, `ST_SupportBloodSugarKey`); battery
(`ST_GetElectricityKey`, `ST_GetElectricityStateKey` [1=charging]); live snapshot
(`ST_GetCurrentValue*Key`: Gsensor XYZ, Step, Calorie, Distance, Sleep/DeepSleep/LightSleep,
HR, HeightBP/LowBP, BO, HP[stress], MET, MAI, Temperature, Sugar); history
(`ST_GetRecordValidDateKey`, `ST_GetRecordDateTimeKey`, `ST_GetRecordIntervalKey`,
`ST_GetRecordValueDataKey`, sleep stage `ST_GetRecordValueSleepKey`: 1 onset/2 light/3 deep/4 awake,
`ST_GetRecordTypeStepOrSleepKey`: 1 step/2 sleep); workout records
(`ST_GetSportRecord*Key`: Duration[s], Type, Step, Distance[m], Speed[m/s], Calories,
Pace, Stride, HRLength, HRDetails); dials (`ST_GetDialInfoKey`, `ST_GetDialUsedKey`,
`ST_GetDialIdKey`, `ST_GetDialRGBKey`, `ST_GetDialModeKey`); language pack
(`ST_GetLangInfoKey`, `ST_GetLangUsedKey`, `ST_GetLangIdKey`, `ST_GetLangVersionKey`).

---

## (d) Struct / Data-Layout Appendix

Field lists are quoted from the model headers. Wire byte offsets/widths are **not** in the
headers unless noted (the packing lives in the compiled `.m`); treat these as the logical
field set to line up against the pcap. Where a header comment states a unit/width it is
quoted.

### File-transfer info block (`REV_Bin_File_Info` = 0xEA payload)
The **one place** the headers/demo reveal explicit byte widths — reconstructed from
commented demo code in `MainTableViewController.m`. Sent before the raw file bytes:
```
Offset  Size  Field
0       1B    file type: 1=dial(表盘), 2=UI, 3=language/firmware
1       4B    total data length (valid bytes) — via STMath intToBytes (byte order: resolve from pcap)
--- dial-only (type 1) extra fields: ---
5       2B    dial Id (STMath shortToBytes)
7       2B    color value, RGB565 (big-endian: hi byte first)
9       1B    position: 1=top, 2=middle, 3=bottom
--- language-only (type 3) extra fields: ---
5       1B    language id
6       4B    language bin version (ASCII, e.g. "1.0.1", zero-padded to 4)
```
File data then follows via opcode `0xEB`, MTU-chunked, WriteWithoutResponse; watch acks
blocks via `PROGRESS_TYPE`.

### `STDeviceState` (device settings — set via 0x82)
`timeMode:STlTimeMode` · `unit:STUnit` · `temperatureUnit:STlTemperatureUnit` ·
`language:STlLanguage` · `brightDuration:NSInteger` (backlight seconds) ·
`brightness:NSInteger` (percent) · `trunWrist:BOOL` (raise-to-wake).

### `STlUserInfo` (0x89)
`sex:NSInteger` (0 female / 1 male) · `age:NSInteger` (range 0x06–0x64, default 20) ·
`height:NSInteger` (cm, default 170) · `weight:NSInteger` (units of 0.1 kg, default 600 = 60.0 kg).

### `STlSportGoal` (0x8A)
`step:NSInteger` · `calories:NSInteger` (kcal) · `distance:NSInteger` (km).

### `STHealthSwitch` (0x8E) — all `BOOL` 1=on/0=off
`isHR` · `isBP` · `isBO` (SpO2) · `isPP` (stress) · `isTP` (temp) · `isBS` (glucose).

### `STRealTimeSwitchs` (0x70) — all `BOOL`
`gsensor` · `sdc` (steps/cal/dist) · `hr` · `bp` · `bq` (SpO2) · `tp` (temp) · `bs` (glucose).

### `STMessageNotice` (0x8C) — all `BOOL`
`isAll` (master) · `isIncoming` · `isSms` · `isEmail` · `isTwitter` · `isFacebook` ·
`isWhatsapp` · `isLine` · `isSkype` · `isQq` · `isWechat` · `isInstagram` · `isLinkedin` ·
`isMessager` · `isVk` · `isViber` · `isTelegram` · `isKakaoTalk` · `isOther`.
(Bit ordering on the wire: resolve from pcap; the header field order above is the likely
bit order.)

### `STIntervalTime` (time window, embedded in several models)
`startHour` · `startMins` · `endHour` · `endMins` (all `NSInteger`).

### `STConfigMeasureHR` (0xB1)
`intervalTime:STIntervalTime` · `interval:NSInteger` (measure period, minutes) ·
`thresholdHR:NSInteger` (static high-HR alarm threshold).

### `STAlarmInterval` (sedentary 0xB6 / drink-water 0xB7)
`isOpen:BOOL` · `intervalTime:STIntervalTime` · `interval:NSInteger` (minutes).

### `STNoDisturb` (0xB4)
`isOpen:BOOL` (timed DND) · `isAllDay:BOOL` · `intervalTime:STIntervalTime`.

### `STAlarmClock` (0xB5, array)
`isOpen:BOOL` · `hour:NSInteger` · `minute:NSInteger` · `type:STAlarmClockType` ·
`cycle:NSArray<NSNumber*>` (7-day repeat; header note: default all false, order (6-0) =
Sun..Sat).

### `STAlarmEvent` (0xBB, array, chunked)
`year/month/day/hour/minute:NSInteger` · `type:STAlarmEventType` ·
`contentLen:NSInteger` · `content:NSString` (Unicode, ≤254 bytes / 127 chars) ·
`cycleType:NSInteger` (1 single/2 daily/3 weekly/4 monthly/5 yearly) ·
`cycle:NSArray<NSNumber*>` (weekly bitfield, bit0 = Monday).

### `STContacts` (0xB2 common / 0xB3 SOS, array)
`isSOS:BOOL` · `name:NSString` · `phone:NSString`.

### `STWeather` (0xB9, array — one entry per forecast day)
`temp` · `tempMin` · `tempMax` · `conditionCode` (see codes 1–24) · `unit:BOOL`
(0 C / 1 F) · `windSpeed` · `humidity` (% RH) · `vis` (km) · `uvIndex` · `AQI`
(1 good/2 fair/3 poor). All string-typed in the model.

### `STSportConfig` (0xBC) — all `BOOL`
16 active toggles: `walk, run, ride, indoorRun, freeTrain, football, basketball,
badminton, ropeSkip, climb, happyBike, yoga, onFoot, fastWalking, ellipticalMachine,
strengthTraining`.

### `STMath` (byte helpers used by the SDK — not a wire struct)
`bitsToByte:`/`byteToBits:` (8-bit ↔ byte) · `getHeight4:`/`getLow4:` (nibbles) ·
`floatToByte:`/`ByteToFloat:` · `shortToBytes:` (2B) / `bytesToShort:` ·
`intToBytes:` (4B) / `bytesToInt:` · `dataToByte:`/`byteToData:Len:` ·
**`getCrcData:`** (frame CRC — algorithm/width not in headers).

---

## Open items to resolve from the pcap

1. **Frame envelope:** start/sync byte(s), length-field position & width, opcode offset,
   CRC position & algorithm (a `getCrcData:` CRC and a length field are both confirmed to
   exist via `ERROR_TYPE`).
2. **Endianness** of `short`/`int` fields (test against the 4-byte file length in the
   0xEA info block).
3. **Response status offset** (`ERROR_TYPE` byte position within a notification frame).
4. **Read-vs-set command opcodes not enumerated:** blood-glucose history read (inferred
   0x72), valid-date read (inferred 0x69), dial-info read (inferred 0x6C). The response
   opcodes (0xF2 / 0xE9 / 0xEC) are confirmed; the command side is inferred `resp & 0x7F`.
5. **`writeFindDevice` vs `writeEndFindDevice`** — same opcode 0x03; find the payload byte
   that distinguishes start/stop.
6. **MessageNotice / switch bitfields** — confirm on-wire bit order matches header field
   order.
7. **Time/date encoding** (BCD vs binary; timezone units) for 0x88.
