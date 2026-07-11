# GTX2 Hardware Teardown & Graduated Recovery Guide

**Author:** Nebula · **Date:** 2026-07-11 · **Mode:** built from PUBLIC sources only — no device opened. Intended for use on the **spare** GTX2.
**Legend:** `[S]` SOURCED (FCC exhibit I inspected / SDK source / datasheet) · `[I]` INFERRED · confidence H/M/L
**Companion docs:** `firmware-dfu.md`, `firmware-ota-byte-map.md`, `scratch/recovery-research/nebula.md` (recovery verdict + boot chain).

> **Safety framing.** This is a *reference*, not an authorization to flash. Opening the watch **voids water resistance** (gasket + adhesive) and risks the LiPo. The custom-FW flash (L5) and any device-accept write test stay **gated on an explicit JP go/no-go** and on a proven recovery path (L4). Work on the **spare** only.

---

## 0. TL;DR
- Confirmed silicon (FCC + datasheets): **ATS3085(S4)** main SoC, **XT25F128F-W** 16 MB SPI-NOR, **WTM2101** RISC-V AI co-processor (2nd firmware!), **UC6228CI** charger PMIC, **RYX 432429** 3.8 V/390 mAh LiPo, 466×466 MIPI-DSI panel + I²C touch on 2 FPCs. Board silk **`CB05-MTL MB V1.2`** (= the `cb05` in the OTA name).
- **No external USB data** (2-pin magnetic charger = power only) → all host-recovery transports live on **internal PCB pads**.
- The **guaranteed unbrick** is the on-chip **BROM ADFU** mode, and critically it runs **over UART too** (`adfu_txrx=1`), not only USB — so a UART0 pad + the Actions tool is a viable recovery route even though USB D± may not be broken out.
- Graduated plan **L1→L5** below: teardown → pad-probe → NOR dump → recovery proof → custom-FW. Each stage lists tooling, what it unlocks, and risk to the spare.

---

## 1. Confirmed hardware inventory
All chip IDs below are read from the **FCC 2ASAU-GTX2 Internal Photos** (Figs 11–13, which I inspected) unless noted.

| Component | Marking (as seen) | Identity | Package | Source |
|---|---|---|---|---|
| **Main SoC** | eagle logo · `S4` · `ATS3085` · `ZR62AM0W 37K` | Actions **ATS3085** "Leopard", Cortex-**M33** (Armv8-M). `S4` sub-mark ⇒ likely **ATS3085S4** (matches SDK `ats3085s4_dev_watch_ext_nor` + `soc_boot.h` `is_apm/3085s4`) | QFN, ~ center of PCB | FCC Fig 12/13 `[S,H]`; SKU `[I,M]` |
| **NOR flash** | `XT25F128F-W` · `2336ASC` | **XTX XT25F128F**, 128 Mbit = **16 MB** SPI-NOR, QuadSPI, W25Q128-pin-compatible | **SOP-8 / SOIC-8 208-mil**, upper-left of SoC | FCC Fig 12 `[S,H]`; datasheet `[S]` |
| **AI co-proc** | *(not clearly labelled in photos)* | **WTM2101** (Witmem/WITINMEM) computing-in-memory AI SoC: 32-bit **RISC-V** + CIM-NPU + Fbank + 320 KB SRAM; always-on voice/health. **Has its own firmware** (`wtm2101_ota` partition). Min pkg 2.6×3.2 mm | small QFN/LGA near SoC | firmware partition `[S]`; part ID `[I,M]` — not visually confirmed |
| **Charger/PMIC** | `UC6228CI`, `BP2A579000`, `3304J`×3, `12CA` | Li-ion charger + load switches (`3304J`) | Figs 11 | FCC `[S,H]` |
| **Battery** | `RYX 432429` `+3.8V 390mAh` `202410 1.482Wh` | LiPo pouch, ~43×24×29, made 2024-10 | Figs 5–7 | FCC `[S,H]` |
| **Display + Touch** | 2× black FPC connectors | 466×466 round MIPI-DSI panel + I²C cap-touch | bottom edge, Fig 12/13 | FCC `[S,H]` + SDK `[S]` |
| **Board** | `CB05-MTL MB V1.2`, `102108A 0.7`, `ZBX 2420` | main PCB rev; `CB05` ⇒ the `cb05` in `cb05_yhzn01_v1.0.3…ota` | — | FCC `[S,H]` |
| **Other** | `MIC`, red side crown/button, `B+/B-`, `A+/A-` pads | mic; physical key; battery pads (`B±`); `A±` = 2nd feed (antenna/speaker) `[I]` | edges | FCC `[S]` |

**Board topology (component/top side, Fig 12/13):** ATS3085 center → **XT25F128F immediately upper-left of it** → two display/touch FPCs along the bottom → PMIC/charge cluster + coil on one edge (Fig 11) → `MIC` top → crown/button right → `B+/B-` bottom-left, `A+/A-` left. **A red FCC reviewer arrow on Fig 13 points to an upper-left component/pad cluster** (candidate antenna feed or test points — worth close inspection first). Health/PPG optical sensor sits on the **skin-side (opposite) face**, not shown in these top-side shots. `[S]`

---

## 2. Test-pad access (the recovery gate)
Actions does **not** publish ATS3085 ball/pin maps (NDA), so physical pads must be found by **continuity from known chip pins**, not from a pinout. General method, then per-signal.

**Baseline setup:** multimeter (continuity/diode), USB **3.3 V** logic analyzer (≥24 MHz; the debug UART is 2 Mbaud so sample ≥8×), 3.3 V USB-UART adapter, fine tip probes, microscope/loupe, and a bench supply or the battery for power. **Never feed 5 V to any pad** — this is a 3.3 V/1.8 V board.

### 2.1 UART0 — primary console + a recovery transport `[S for existence]`
- SDK: `UART_0` @ **2,000,000 baud, 8N1**, `uart_mfp=1` (`bootloader.ini [serial config]`, `board_cfg.h`). This is the boot/console UART **and** the ROM UART-download transport. `[S,H]`
- **Find it:** at power-on, **TX idles high (3.3 V) and bursts** as the bootloader prints. Scope/logic-probe candidate gold pads/vias near the SoC while booting; the one showing 2 Mbaud 8N1 framing is **TX**. **RX** is the adjacent input pad (high-Z / weak pull-up, no activity). Confirm by connecting a 3.3 V USB-UART (TX↔RX crossed) at 2 000 000 baud and watching for the Actions/Zephyr banner (`*** Booting Zephyr OS build …`).
- Value: read-only console = crash logs, boot state, `os_ota` messages — and the door to **ADFU-over-UART** (§4).

### 2.2 SWD / SWO — debug + potential flash access `[S present; I exposure]`
- M33 has SWD+SWO (`HAS_SWO`). `bootloader.ini [jtag config] jtag_groud=0xff` most likely = **JTAG/SWD pin-group not muxed out by the bootloader** (i.e. off by default) — unconfirmed. `[I,M]`
- **Find it:** SWDIO carries a pull-up, SWCLK is a clock input. Either (a) use a J-Link/ST-Link "**connect under reset**" while touching candidate pad pairs, or (b) a **JTAGulator / SWD-scan** (e.g. `pyswd`/`openocd` swd scan) across the small pad cluster (the Fig-13 red-arrow area is the first candidate). If SWD responds you can read `IDCODE` (should show an Arm M33 DP). If it's fused off, no response.

### 2.3 USB D+/D- — likely NOT broken out `[S,H]`
- The charger is a **2-pin magnetic pogo (VBUS+GND only)** — confirmed in External Photos Fig 9 and `board_cfg.h` defines **no USB pins**. So USB device mode, if used at all, would be on **internal-only pads**. `[S,H]`
- **Find it (if present):** a **90 Ω differential pair** from the SoC to unpopulated pads; on a FS device **D+ has a 1.5 kΩ pull-up to 3.3 V** when connected. Look for a closely-routed pad pair; verify with continuity to the SoC and the pull-up on one line. **Expect this to be absent/unpopulated** — which is exactly why **UART ADFU (§4) is the realistic recovery transport.**

### 2.4 SPI-NOR pads — for the dump (§3)
Easiest signals to find: probe directly from the **XT25F128F** pins (§3 pinout). CLK/CS/IO0-3 often have nearby test vias.

---

## 3. NOR dump — read the XT25F128F (16 MB) `[S]`
Goal: obtain the **complete** on-flash image → resolve `word@0x2C` (byte-map §4), recover `mbrec`/`param`/`nvram`, inspect for a burned **secure-boot/eFuse** state, and get a golden backup before any write.

**XT25F128F SOP-8 / SOIC-8 pinout (standard 25-series, W25Q128-compatible):** `[S — XT25F128F datasheet]`
```
        ┌─────┐
 CS#  1 │•    │ 8  VCC (2.7–3.6 V)
 SO/IO1 2 │     │ 7  HOLD#/RESET# / IO3
 WP#/IO2 3 │     │ 6  SCLK
 GND   4 │     │ 5  SI/IO0
        └─────┘
```

### 3.1 In-circuit (preferred first attempt) — SOIC-8 clip
- **Tooling:** Pomona 5250 SOIC-8 test clip → CH341A (cheap) or a proper 3.3 V programmer (better: FT2232H/`flashrom`, or a Raspberry Pi SPI). Use **3.3 V only**.
- **Procedure:** clip on with the watch **powered off**; `flashrom -p ch341a_spi -r gtx2_nor_backup.bin` (chip auto-detected as XT25F128F/`W25Q128`-class). Verify size = **16 MiB (0x1000000)** and re-read twice to confirm a stable dump.
- **Gotcha — bus contention:** the ATS3085 shares the SPI bus and will fight the clip. Mitigate by **holding the SoC in reset** (find RESET/short a known reset pad) or cutting SoC power while back-powering only the NOR via pin 8. If reads are inconsistent, fall back to chip-off.

### 3.2 Chip-off (fallback) — hot-air reball/read
- **Tooling:** hot-air rework (~300 °C, low airflow, flux, Kapton to shield the LiPo/FPCs), tweezers, then read in a SOIC-8 socket adapter on the same programmer.
- **Risk:** lifting pads / heat damage to neighbours; must re-solder to restore the watch. Only if in-circuit fails.

**What the dump unlocks:** full `FA EE EB DE`… no — the *on-flash* layout is the **`firmware.xml` partition image** (mbrec@0x0, param, recovery, app, sdfs, nvram) — compare against the OTA container and the SDK map. Diffing on-flash `app` vs the OTA payload can also classify `word@0x2C` and reveal the factory **nvram/calibration** and any eFuse-shadow. `[I,H]`

---

## 4. BROM / ADFU recovery — the guaranteed fallback `[S,H mechanism]`
The on-chip **mask-ROM (BROM)** always runs first and exposes ROM download launchers (`brom_interface.h`: `p_adfu_launcher` USB, `p_brom_uart_launcher` UART) — these work **even if NOR is blank/corrupt**. This is the silicon-level unbrick guarantee.

- **Entry trigger:** `board.h` `{KEY_ADFU, 0x05}` (ADFU in the key matrix); `bootloader.ini [adfu config] adfu_txrx=1, adfu_gpio=0`. ⇒ ADFU is entered by a **key/GPIO held at power-on** (`adfu_gpio=0` = GPIO0 is the ADFU trigger `[I]`), and can transport over **both USB and UART** (`adfu_txrx=1`). A live UART shell can also force it (`dbg reboot adfu`). `[S,H]`
- **Transports:**
  - **UART ADFU** (realistic here): UART0 pads (§2.1) @2 Mbaud + the Actions tool speaking the ADFU-UART protocol. Preferred because **USB D± is likely not exposed.**
  - **USB ADFU** (only if D± pads exist, §2.3): device enumerates as Actions VID:PID **`10d6:10d6`**.
- **Host tools:** Windows **Actions "USB Production Tool" / config-tool** (the LVGL port README flashes an EVB via "hold KEY ADFU → select ADFU0"). Open reference: **`96boards-bubblegum/linaro-adfu-tool`** (sibling Actions SoC; confirms ADFU works with blank/corrupt storage; would need adaptation for ATS3085). `[S]`
- **What it flashes:** everything (`enable_dfu=true` on all partitions incl. `mbrec`) — i.e. the factory-grade path that can rewrite the whole image, unlike BLE OTA which only touches `app`+resources. **This is what makes L5 safe *iff* L4 is proven first.**
- **Caveat — secure boot:** `p_mbrc_brec_data_check(buf, digital_sign)` shows the BROM *can* require a **signed mbrec** if the secure-boot **eFuse** is burned. Whether the shipping GTX2 burns it is **unknown** (§7) — the NOR dump (§3) + a test read of eFuse state via ADFU would settle it. If fused, ADFU only accepts vendor-signed boot images (app-only reflash still fine; see byte-map — app path is CRC-only). `[S mechanism; I enforcement, M]`

---

## 5. SWD debug attach `[S present; I exposure]`
If §2.2 finds SWDIO/SWCLK:
- **Tooling:** J-Link (best M33 support) or ST-Link v2/v3 + OpenOCD; 3.3 V ref, GND, SWDIO, SWCLK, and ideally nRESET + SWO (for `printf`/ITM trace).
- **Uses:** halt/step the M33, read RAM/flash, set breakpoints in the OTA/verify path, dump the running image, and — if not locked — **write flash directly** (an alternative recovery/flash route to ADFU). `openocd -f interface/jlink.cfg -c "transport select swd" -f target/<m33>.cfg`.
- **If locked:** SWD may be disabled by eFuse/option — then only ADFU remains.

---

## 6. Graduated plan (L1 → L5)
Each level is a decision gate; do not proceed until the prior level's "unlocks" are in hand. Risk is to the **spare**.

| Lvl | Action | Tooling | Unlocks | Risk to spare |
|---|---|---|---|---|
| **L1** | **Teardown + photograph + confirm chip IDs.** Pop back cover, lift PCB, high-res macro of both sides; locate ATS3085, XT25F128F, WTM2101 candidate, PMIC, FPCs, crown, pads. | spudger/plastic picks, heat pad (~50 °C) to soften adhesive, tweezers, loupe/USB microscope, camera | Ground-truth board map; find candidate pads (start at the Fig-13 red-arrow cluster) | **LOW** — loses water resistance (reseal gasket); take care near LiPo/FPCs |
| **L2** | **Test-pad probing.** Trace/confirm UART0 TX/RX (2 Mbaud console), hunt SWDIO/SWCLK, check for USB D± pair, map NOR pins. | multimeter, 3.3 V logic analyzer, 3.3 V USB-UART, fine probes | Live console + crash logs; SWD presence yes/no; confirms USB-data absence | **LOW–MED** — shorting adjacent pads; ESD |
| **L3** | **NOR dump.** In-circuit SOIC-8 clip (chip-off fallback); read 16 MB ×2, verify. | Pomona 5250 clip + CH341A/`flashrom` (3.3 V); hot-air for chip-off | **Golden backup**; partition map; classify `word@0x2C`; read eFuse/secure-boot state; factory nvram/calibration | **MED** — bus contention, pad lift (chip-off), LiPo heat |
| **L4** | **Recovery proof.** Enter **ADFU** (key/GPIO0 at power-on) over **UART** (or USB if D± exists); confirm the host tool can re-flash the golden image and the watch boots. *(Prove you can restore BEFORE you break anything.)* | UART0 pads @2 Mbaud + Actions USB Production/config tool (or adapted `linaro-adfu-tool`); optionally SWD | **A proven unbrick path** — the prerequisite for any risky write | **MED–HIGH** — writes flash; but this *is* the safety net. Keep the L3 backup |
| **L5** | **Custom-FW flash.** Only after L4 proven + `word@0x2C` resolved + **explicit JP go/no-go**. Flash a repacked `FA EE EB DE` app image via BLE OTA, or a full image via ADFU. | repack tooling (byte-map §6) + BLE OTA path, or ADFU | Running custom firmware with a known way back | **HIGH** — brick risk mitigated only by L4; deferred/gated |

**Sequencing logic:** L1–L3 are **read-only/non-destructive to firmware** and independently valuable (map + backup + secure-boot answer). L4 is the hinge — it converts "brick = dead" into "brick = re-flash". L5 must never precede a proven L4.

---

## 7. Open uncertainties (resolved by the physical spare)
- **Secure-boot eFuse burned?** Decides whether ADFU accepts arbitrary `mbrec`. Resolve via NOR dump + ADFU eFuse read (L3/L4). `[I, L–M]`
- **Are UART0 / SWD / USB-D± actually on solderable pads?** Not determinable from FCC photos; L2 answers it. `[I]`
- **Which small IC is the WTM2101**, and its host interface (SPI/UART/I²C) + whether its `wtm2101_ota` is flashed through the ATS3085 or independently. L1/L2 + a dump answer it. `[I,M]`
- **Exact GTX2 (cb05) pin map** — the SDK GPIO numbers cited are from the **reference/leopard board**, not guaranteed identical to `CB05-MTL`; treat as indicative and verify by continuity. `[I]`
- **`A+/A-` pads** — antenna feed vs speaker vs 2nd sensor. `[I]`

---

## 8. Sources
- **FCC 2ASAU-GTX2** (I inspected the exhibits): index <https://fccid.io/2ASAU-GTX2>; Internal Photos (Figs 1–13, chip IDs) & External Photos (2-pin charger). Local copies: `scratch/recovery-research/fcc/{internal,external,manual}.pdf`.
- **SDK / boot chain** (Actions leopard): <https://github.com/lvgl/lv_port_actions_technology> — `boards/.../{board.h,board_cfg.h,bootloader.ini,firmware.xml}`, `zephyr/soc/arm/actions/leopard/{brom_interface.h,soc_boot.h,Kconfig.series}`, `application/bt_watch/src/ota_recovery/recovery_main.c`, `zephyr/tools/build_boot_image.py`. Local: `scratch/recovery-research/sdk/`.
- **XT25F128F datasheet** (pinout/commands): XTX via LCSC <https://datasheet.lcsc.com/lcsc/2207051802_XTX-XT25F128FWOIGT-W_C3202839.pdf>.
- **WTM2101**: Witmem/WITINMEM CIM AI SoC — <https://verimake.io/2022/03/14/nuclei-help-witinmem-to-release-the-worlds-first-integrated-storage-and-computing-chip-wtm2101/>, tooling <https://github.com/witmem/Algorithms-in-WTM2101>.
- **ADFU / recovery**: <https://github.com/96boards-bubblegum/linaro-adfu-tool> (mechanism, VID:PID 10d6:10d6); Actions USB Production/config tool (via SDK README).
- **PSA Certified ATS3085/ATS3089** (M33/TF-M): <https://products.psacertified.org/products/ats3085-ats3089-series>.
- Recovery verdict + partition map depth: `scratch/recovery-research/nebula.md` (nebula-recovery).
