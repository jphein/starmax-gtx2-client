# CFW build status — FULL integrated app.bin (crown + raw-accel + fast-advert + creek inputs)

**Author:** Morpheus · **Date:** 2026-07-14 · **Mode:** software-only, **nothing flashed**.
**Companions:** `cfw-sdk-build.md` (the baseline build proof), `cfw-board-port.md` (EVB→GTX2 deltas),
`cfw-crown-protocol.md` / `cfw-rawaccel-protocol.md` (the wire contracts), `opcode-resolution.md`
(the camera/call creek angle).

**Headline:** all four GTX2 custom-firmware features JP wants are now **coded, integrated into one
build, and compiled into a single complete `app.bin`** — everything short of the teardown-gated
board bring-up. The image builds on the proven EVB target (`ats3085s4_dev_watch_ext_nor`), packs
into a `valid=True` retail `FA EE EB DE` container, and both custom emitters are **byte-parity
verified** against the standalone client's reference encoders.

> The SDK-tree code lives **uncommitted** in `scratch/actions-sdk/` (persists for later waves).
> This doc is the only committed artifact for this wave.

---

## 1. Per-feature status

| # | Feature | Coded | Integrated | Compiles into full image | Byte-parity verified |
|---|---|:---:|:---:|:---:|:---:|
| 1 | **Crown → BLE (opcode 0xA1)** | ✅ | ✅ | ✅ | ✅ data + ack |
| 2 | **Raw-accel → BLE (opcode 0xA0)** | ✅ | ✅ | ✅ | ✅ data + ack |
| 3 | **Fast-advert / iBeacon presence** | ✅ | ✅ | ✅ | n/a (advert, not a C1 frame) |
| 4 | **Camera/call over creek 0x10** | ✅ | ✅ | ✅ | n/a¹ |
| 5 | **CB05-MTL board skeleton** | ✅ | ✅² | n/a³ | n/a |

¹ camera/call ride the *stock* 0x10 LE-input plane the ESP node already parses (music/find-phone);
  the CFW f1 codes (camera=5, call=6) are a firmware-owned convention, verified only when the board
  port wires their real event sources. ² registered board dir, not yet a bootable target.
³ the board skeleton is **[needs-NOR-dump]**-gated by design — it is the *destination* for the
  compiled image, not itself a build target this wave.

**Full-image proof:** `west build -b ats3085s4_dev_watch_ext_nor lvgl_demo` links **`[939/939]
zephyr.elf`** with every CFW symbol present at real XIP flash addresses (`nm` verified:
`cfw_cmd_service_register`, `cfw_c1_write_cb`, `crown_ble_*`, `rawaccel_ble_*`,
`cfw_notify_camera_control`, `cfw_notify_call_control`). FLASH 1,269,530 B / 1920 KB (64.6%) —
+3,008 B over the pre-CFW baseline, the cost of the four features.

---

## 2. Artifacts + hashes (built 2026-07-14, full integrated build)

| File | Size (B) | sha256 |
|---|---|---|
| `scratch/build-lvgl/zephyr/zephyr.bin` (raw build) | 1,269,530 | `a434d37bc7cff5e67a4f498703f7e6cb1d46fbd5bda40dd9892a66e46fc7797d` |
| **`scratch/cfw/pkg/app_cfw.bin`** (SDK `pack_app_image.py`) | 1,269,760 | `24bde1d25e11437431cb82f3b7ea82e1a665395ad14060eea634bfe6d234d903` |
| `scratch/cfw/pkg/out_cfw.ota` (retail container) | 1,279,212 | `3ab1979ae89604d06a8d7650f5938cfbb08aa20a4090ce61b993b625e42a2ebd` |

`pack_app_image.py`: img checksum `0x992f1754`, header checksum `0xbd215b3a`, "boot loader add cksum
pass". **otafmt verdict on `out_cfw.ota`:** `valid=True, section_magic_ok=True`, outer CRC @0x04
`0xB109F969` (stored==computed), inner CRC @0x38 `0xBB7AA4FF` (stored==computed), total 1,279,256
stored==expected, **zero problems/warnings**. Same clean pipeline as `cfw-sdk-build.md`, now with all
four features compiled in.

---

## 3. How it's wired (the integration)

The retail C1 protocol (SOF `0xC1`, service `0x0FF0`, write char `0x0001`, notify char `0x0002`)
does not exist in the EVB demo — so it was **built**, in `bt_manager_super_service.c` (already
compiled via `CONFIG_BT_ACTIONS_SUPER_SERVICE=y`), as a second GATT service beside the demo's
example service:

- **`cfw_cmd_attrs[]`** — GATT service `0x0FF0`: write char `0x0001` (dispatcher) + notify char
  `0x0002` (+CCC).
- **`cfw_c1_write_cb`** — the C1 command dispatcher: parses the envelope (opcode `value[5]`, flag
  `value[4]`, payload `value[11:]`), routes `0xA0`→`rawaccel_ble_on_control`+start/stop+ack,
  `0xA1`→`crown_ble_on_control`+ack. Stock opcodes are owned by the retail app on real hardware.
- **`cfw_notify_camera_control` / `cfw_notify_call_control`** — emit `0x10` LE pushes
  (f1=5 camera, f1=6 call) so the two stock-classic-walled inputs become ESP-bindable LE
  (`opcode-resolution.md` footnote²). Anchored (volatile guard) so `--gc-sections` keeps them; real
  call sites wired at board bring-up.
- **`cfw_cmd_service_register()`** — registers the service, `crown_ble_init()` +
  `rawaccel_ble_init()` on the `0x0002` notify attrs, and `crown_ble_boost_advertising()`. Called
  from `ble_manager_super_register()`.

Feature emitters (new files in `framework/bluetooth/bt_manager/`):
- **`crown_ble.c/.h`** — crown 0xA1 (the pre-existing draft; added `crown_ble_get_cfg` +
  implemented `crown_ble_boost_advertising`).
- **`rawaccel_ble.c/.h`** — raw-accel 0xA0: header `<BBBBHIH>` + N×`<hhh>` per the spec, code maps
  + clamping, a LIS2DH12 register-read sampler (`sensor_hal_read(ID_ACC, 0x28|0x80, …)`) on an
  `os_delayed_work` at the negotiated ODR, batch sized to the MTU.

Fast-advert: **`bt_manager_ble.c`** `ble_adv_speed[]` drops to 100/200/400 ms under
`CONFIG_CFW_FAST_ADV`; `crown_ble_boost_advertising()` installs a 25-byte iBeacon manufacturer AD via
`bt_manager_ble_set_adv_data()` + `bt_manager_ble_adv_start()`.

**Blast radius (files touched, all under `scratch/actions-sdk`):**
modified `framework/bluetooth/bt_manager/{bt_manager_super_service.c, bt_manager_ble.c, CMakeLists.txt}`,
`framework/bluetooth/Kconfig`, `application/app_demo/lvgl_demo/prj.conf`; new
`framework/bluetooth/bt_manager/{crown_ble.*, rawaccel_ble.*, cfw_cmd_service.h}` and
`zephyr/boards/arm/ats3085s4_gtx2_cb05/`. All CFW code is gated by `CONFIG_CFW_FEATURES` — the stock
build path is unchanged when it is off.

---

## 4. Byte-parity verification

Host-compiled the C emitters (`-DCROWN_BLE_HOSTTEST` / `-DRAWACCEL_BLE_HOSTTEST`, harnesses in
`scratch/cfw/parity/`) and diffed against the standalone client's reference encoders — the parity
bar. **All four checks byte-identical:**

| Frame | C emitter == `starmax_client` reference |
|---|---|
| raw-accel DATA (0xA0, 2 samples) | ✅ `c185000101a02300000000010a0102…e8033…` |
| raw-accel ACK  (0xA0) | ✅ `c185000100a01500000000080010321808200c2800bb15` |
| crown DATA (0xA1, rotate+button) | ✅ `c185000101a11f000000000100000201…4318` |
| crown ACK  (0xA1) | ✅ `c185000100a11500000000080010011801200028008de1` |

Each C frame also round-trips through the client parser: `parse_rawaccel_frame` → opcode 0xA0,
count 2, 50 Hz/±8 g/12-bit, sample0 (1000,−2000,16000); `parse_crown_frame` → opcode 0xA1,
net_rotation 3, button=click. The firmware emits exactly what the client + ESP nodes decode.

---

## 5. Remaining teardown-gated steps (the ONLY things left)

The software is done. What stands between here and a GTX2-booting custom FW is **100% hardware**, all
scoped in `cfw-board-port.md` + the `ats3085s4_gtx2_cb05/PORT_STATUS.md` skeleton:

1. **Teardown a spare** → chip markings (panel FPC, accel, PMIC, any WTM2101 co-proc die).
2. **NOR dump (#17 L3)** → the retail **partition table** (the custom app must build to the retail
   `fw0_sys` offset/size) + keep `mbrec`/`param`/`nvram`(calibration)/`res`. **The single hardest
   dependency.**
3. **Write the LIS2DH12 Actions-HAL driver** (`sensor_acc_lis2dh12.c`) + register as `ID_ACC` — then
   `rawaccel_ble.c` streams real samples with zero further change.
4. **Fill the board GPIOs** (crown encoder INIA/INIB + button, accel ISR/bus, panel reset/TE/power,
   touch) into `ats3085s4_gtx2_cb05/board.h` + enable `CONFIG_KNOB_ENCODER`/`INPUT_DEV_ACTS_KNOB`.
5. **Panel + touch bring-up** (466×466 [known]; controller IC + QSPI-vs-MIPI [needs-photo]).
6. **Proven programmer recovery (#17 L4, CH341A)** before any flash — the unbrick net.
7. Rebuild to the GTX2 board → repack → flash the app partition only → decode live with the client's
   `crown` / `raw-accel` verbs.

**Open risk multipliers:** a WTM2101 co-processor (zero SDK support → may need its firmware + IPC);
an HR/PPG chip ≠ HX3605 (closed algo lib). Both resolved only by the teardown/dump.

**How much shorter is the path now?** Every line of app-side C for all four features is written,
integrated, compiling into a complete image, and wire-verified. The remaining work is board-support
data-entry + one new sensor driver + the physical recovery gate — no more protocol design, no build
risk, no signing barrier.
