# Gadgetbridge on-phone test plan — Starmax GTX2

Run this once the debug APK is built from `feat/starmax-gtx2`. Goal: validate the coordinator end-to-end on the real watch **before** any PR.

**Prereqs:** `app-debug.apk` (from `:app:assembleDebug`); phone via `adb`; the GTX2 watch charged & nearby.

## 1. Install
- `adb install -r -g <app-debug.apk>` (`-g` grants runtime perms). If it clashes with an existing Gadgetbridge, check the debug `applicationId` (may be `nodomain.freeyourgadget.gadgetbridge` or a `.debug` variant).
- Grant Gadgetbridge: **Location** (BLE scan), **Notification access** (forwarding), **Bluetooth**, and disable battery optimization.

## 2. Free the watch from Runmefit first
- `adb shell am force-stop com.starmax.runmefit` so it isn't holding the BLE link or re-binding.
- Optionally remove the watch inside Runmefit — but that's where the bind-auth unknown lives (§5).

## 3. Pair to Gadgetbridge
- GB → add device → let it scan. **Expect:** "Starmax GTX2" appears (the `GTX2-*` name regex matched by the coordinator).
- Tap to pair. **Expect:** connect → the `0x01` bind handshake → set-time (`0x02`) → state reaches INITIALIZED.

## 4. Feature checklist (what we implemented)
| feature | how | expect |
|---|---|---|
| recognize | scan | shows "Starmax GTX2" |
| connect/bind | pair | connects + initialized |
| time sync | after connect | watch time correct |
| notification | send a phone notification | count/content on watch |
| HR / SpO2 sync | GB fetch/sync | samples in GB charts |
| weather | configure GB weather | watch shows forecast |
| alarms | set alarm in GB | syncs to watch |
| find-device | GB "find device" | watch buzzes |
| media | play audio, control from watch | phone media responds |

## 5. THE key unknown — pairing / bind
The watch was bound to Runmefit (protobuf bind). GB replays the `0x01` bind we decoded. Two outcomes:
- ✅ **Pairs + works** → coordinator validated end-to-end; proceed to PR.
- ❌ **Won't pair / bind rejected** → the bind likely has a **server/account component** (Runmefit login) we didn't capture. Fallback: re-pair to Runmefit to confirm the watch is fine, then document the bind-auth gap for the PR (may need a dedicated capture of the bind-auth exchange, or an account token).

## 6. Debugging when a feature misbehaves
- Gadgetbridge app log: Settings → enable file logging → export & read.
- `adb logcat` filtered to the GB package — StarmaxSupport logs the frame exchange.
- If needed, re-enable HCI snoop (scripts + `capture-guide.md`) and diff GB's frames against the vendor app's for the failing command.

## 7. Known rough edges (debug build — expected, not bugs)
- **Steps + sleep**: parsed but NOT persisted (sample stride unresolved) → won't appear yet.
- **dial-install / camera / calls**: stubbed (calls = Android HFP, camera = Android HID — handled by the OS regardless).
- **HR/SpO2 intraday timing**: provisional — values are real, timestamps are spread evenly across the day, so charts may show even spacing until the stride is decoded.
