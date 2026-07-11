# Task: Add Gadgetbridge support for the Starmax GTX2 smartwatch

## Goal
Reverse-engineer the BLE protocol of the **Starmax GTX2** (sold under many Amazon brands,
e.g. "Wesocfit") and implement a new device coordinator so it works in Gadgetbridge without
the vendor "Runmefit" app. End state: notifications, calls, time sync, weather, and
health-data sync (HR / SpO2 / sleep / steps / GPS) into Gadgetbridge's local DB.

## Hardware facts (verified)
- Vendor/ODM: Shenzhen Starmax Technology. Consumer brand = Runmefit. FCC ID: 2ASAU-GTX2.
- SoC: Actions Technology **ATS3085** (ARM Cortex-M4F ~240MHz + CEVA DSP, dual-mode BT 5.3).
- External flash: XTX **XT25F128F** (128Mbit / 16MB QSPI NOR) — holds firmware + resources.
- Display: 1.43" AMOLED. Sensors: optical HR/SpO2, accel, magnetometer, barometer, + GPS receiver.
- BT name advertises as `GTX2-****`. App = `com.starmax.runmefit`.
- Pairing MUST go through the Runmefit app, not system BT (typical Starmax protobuf-over-BLE).

## Current state of the world (verified)
- Gadgetbridge has **NO** Starmax/Runmefit coordinator. Confirmed absent from the device
  vendor folders in source. So manual "pair as similar device" cannot work — this is greenfield.
- The ATS3085S community has reversed the *resource* formats (watch faces, offline maps) but
  **NOT** the live BLE protocol. That work does not help transport/notifications/sensors.
- An official Zephyr+LVGL firmware SDK exists for this SoC family (dev-board scope, not a
  retail reflash path) — useful background, not required for the Gadgetbridge task.

## Primary strategy
1. Capture BLE traffic between the Runmefit app and the watch (see "Data capture" below).
2. Decode framing + commands. Cross-reference against the leaked-in-the-open **Runmefit iOS
   SDK headers** (see links) which name commands/structs — this is the Rosetta stone.
3. Follow the Gadgetbridge "New Device Tutorial" to implement a coordinator + support class.
4. File a device-request issue on Codeberg with the pcap + protocol notes; submit a PR.

## KEY LINKS

### Gadgetbridge project (now on Codeberg, mirror on GitHub)
- Repo (Codeberg, canonical): https://codeberg.org/Freeyourgadget/Gadgetbridge
- GitHub mirror: https://github.com/Freeyourgadget/Gadgetbridge
- New Device Tutorial: https://codeberg.org/Freeyourgadget/Gadgetbridge/wiki/New-Device-Tutorial
- "Support for a new Device" overview: https://gadgetbridge.org/internals/topics/support/
- FAQ (incl. data-collection guidance): https://gadgetbridge.org/faq/
- Wireshark data-collection guide (no-root path): linked from the FAQ above
- Supported gadgets list (to find a structurally similar device to model on):
  https://gadgetbridge.org/gadgets/
- Device vendor source folder (where the new coordinator goes):
  https://codeberg.org/Freeyourgadget/Gadgetbridge/src/branch/master/app/src/main/java/nodomain/freeyourgadget/gadgetbridge/devices
- Nightly F-Droid repo (test builds): https://gadgetbridge.org/  (see "Nightly" instructions)

### Starmax / Runmefit protocol source material (THE most useful)
- Runmefit official iOS SDK demo with EXPOSED HEADERS (command/struct names):
  https://github.com/developersth/RunmefitSDKDemo
  - Headers of interest under `RunmefitSDKDemo/RunmefitSDK.framework/Headers/`:
    STBlueToothSender.h, STBlueToothData.h, STBlueToothString.h, STDeviceState.h,
    STHealthSwitch.h, STRealTimeSwitchs.h, STConfigMeasureHR.h, STMessageNotice.h,
    STSportConfig.h, STWeather.h, STAlarmClock.h, STContacts.h, STlUserInfo.h
- Runmefit Android app (for static analysis / smali): package `com.starmax.runmefit`
  https://play.google.com/store/apps/details?id=com.starmax.runmefit

### SoC / firmware background (context, not required for BLE work)
- Actions ATS3085/3089 datasheet-ish (PSA Certified): https://products.psacertified.org/products/ats3085-ats3089-series
- Official Zephyr+LVGL SDK for this SoC family: https://github.com/lvgl/lv_port_actions_technology
- ATS3085S firmware unpacker (community): https://github.com/Viper7000/ATS3085S_firmware_unpacker
- Watch-face .res format doc (shows Starmax/DT resource conventions):
  https://github.com/dipcore/unpack_clock_res/blob/main/docs/FORMAT.md
- ATS3085S community hub (XDA): https://xdaforums.com/t/watchfaces-for-smartwatches-with-ats3085s-cpu.4770245/

### FCC filing (internal photos / RF report for chip confirmation)
- https://fccid.io/2ASAU-GTX2   (also: https://fcc.report/FCC-ID/2ASAU-GTX2 )

## Data capture (do this first, on the phone with Runmefit installed)
1. Android Developer options -> enable "Bluetooth HCI snoop log".
2. Reboot BT / re-open Runmefit, then exercise features: pair, time sync, get a notification,
   trigger an HR reading, start+stop a GPS workout, push weather, set an alarm.
3. Pull the log: `adb pull /sdcard/Android/data/btsnoop_hci.log` (path varies by OEM; some use
   Developer options -> "Bluetooth HCI snoop log" -> stored under /data/misc/bluetooth/logs/,
   grab via a bug report: `adb bugreport` then extract the btsnoop file).
4. Open in Wireshark. Filter on `btatt`. Note the service UUID, the write characteristic
   (app->watch commands) and the notify characteristic (watch->app). Export the ATT payloads.
5. Line the payloads up against STBlueToothSender.h opcodes to name each command.

## What to hand Claude Code first
- The pcap/btsnoop from step 3-4 above (put it in this repo).
- A clone of Gadgetbridge (Codeberg) and RunmefitSDKDemo (GitHub).
- Ask it to: (a) enumerate GATT UUIDs + framing from the pcap, (b) map opcodes to the SDK
  headers, (c) scaffold a `starmax` coordinator + device support class following the tutorial,
  (d) implement pairing + time sync first as the minimal viable connect, then notifications,
  then health sync.

## Suggested build order (minimal viable first)
1. Coordinator + name-regex match on `GTX2-*` so the device shows as supported.
2. Connect + auth/pairing handshake + time sync (proves the framing is correct).
3. Notifications (calls/SMS/app) — usually the simplest write path.
4. Live sensors (HR/SpO2) via the real-time switches.
5. Stored activity sync (steps/sleep/workouts/GPS) + DB sample providers.
6. Weather push, alarms, music control.
7. Open device-request issue on Codeberg with pcap + notes; submit PR.

## Notes / gotchas
- Same-vendor Starmax GTS-series watches likely share ~90% of this protocol; if any GTS
  protocol notes surface later they'll accelerate this.
- Keep the vendor app fully offline-capable as a reference oracle while developing.
- Don't attempt firmware reflash of the retail watch as part of this task — out of scope and
  brick-risky. This task is BLE-only.
