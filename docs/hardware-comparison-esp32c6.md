# Hardware comparison — GTX2 vs. Waveshare ESP32-C6-Touch-AMOLED-2.06

Side-by-side BOM/spec comparison of the two watch platforms in the fleet: the **Starmax GTX2**
(this repo's subject — vendor Zephyr firmware, RE'd protocol, CFW board port) and the
**Waveshare ESP32-C6-Touch-AMOLED-2.06** (the [`esp32c6-watch`](https://github.com/jphein/esp32c6-watch)
project — 100% Rust `no_std` firmware).

**Take-away up front:** the two are almost perfect inverses. The GTX2 wins the *sensor* BOM
(PPG, mag, baro, GNSS, haptics, crown, an AI co-processor), while the Waveshare wins everything
about *hackability* (USB-C debug, open Rust firmware, WiFi 6 + Thread). That asymmetry is exactly
why the GTX2 needed a year of RE while the C6 shipped OTA pipelines by v0.8.x. Both share the same
display architecture — a QSPI smart-panel AMOLED controller with on-chip GRAM (SH8601Z0 vs CO5300,
same driver family) — and near-identical ~400 mAh batteries; the runtime gap comes from the SoCs
(purpose-built wearable silicon at ~16 µA/MHz vs a general IoT chip).

## Spec table

| | **GTX2 (CB05-MTL MB V1.2)** | **Waveshare ESP32-C6-Touch-AMOLED-2.06** |
|---|---|---|
| **Main SoC** | Actions **ATS3085S4** "Leopard" — Cortex-M33 @ 202 MHz | Espressif **ESP32-C6** — single-core RISC-V @ 160 MHz (+20 MHz LP core) |
| **Aux compute** | CEVA TL420 audio DSP @ 202 MHz · 2D GPU (VGLite) + JPEG decoder · **WTM2101** RISC-V AI co-processor (runs its own firmware) | none — Slint UI is software-rendered on the one core |
| **RAM** | 1168 KB SRAM (911 KB usable) + **4 MB OSPI PSRAM** | **512 KB SRAM, no PSRAM** (RGB332 app framebuffer lives in SRAM) |
| **Flash** | XTX **XT25F128F-W** 16 MB QSPI NOR, external WSON-8 @ 3.3 V | 16 MB QSPI NOR (A/B OTA layout) |
| **Display** | 2.1″-class round **466×466 AMOLED**, **SH8601Z0** controller, QSPI | 2.06″ **410×502 AMOLED**, **CO5300** controller, QSPI + DMA |
| **Touch** | **CHSC6x** capacitive, I²C | **FT3168** capacitive, I²C @ 0x38 |
| **IMU** | ST **LIS2DH12** 3-axis accel (SPI, 32-level FIFO) — no gyro | **QMI8658** 6-axis accel+gyro with hardware pedometer engine (INT not wired → wrist-raise is accel-poll) |
| **HR / SpO₂** | **HX3918** PPG (HX3690-compatible driver + closed algo lib) | — |
| **Mag / Baro** | **QMC6308** magnetometer · **SPL07-003** barometer | — |
| **GNSS** | **UC6228CI** Unicore GPS L1 (the chip the BLE bind string mislabels as "chipset") | — |
| **RTC** | on-SoC RTC | **PCF85063** external RTC, I²C @ 0x51, battery-backed |
| **PMU / charging** | **BP2A579000** charger + 3304J load-switch FETs; SoC coulometer for gauge | **AXP2101** PMU (charge profile 4.1 V / 400 mA, ADC fuel gauge) |
| **Battery** | RYX 432429 LiPo, **3.8 V 390 mAh** (1.482 Wh) | 3.7 V ~**400 mAh** (6×25×25 mm, MX1.25 connector) |
| **Audio** | mic + SoC audio DAC (speaker feed unconfirmed — `A±` pads are the candidate) | **ES8311** speaker codec + **ES7210** 4-ch mic ADC, 2 MEMS mics, one shared I²S bus |
| **Haptics** | vibration motor, PWM (GPIO57) | — |
| **Physical input** | rotary **crown** (knob encoder) + side button | power button (AXP2101 PWRON) + BOOT; otherwise touch-only |
| **Radios** | **BLE only** (Actions "creek" stack) | **WiFi 6** (2.4 GHz) + **BLE 5** + **802.15.4** (Zigbee/Thread) |
| **Port** | 2-pin magnetic charger, **power only — no USB data** | **USB-C** — flash, serial debug, and charge |
| **Debug access** | UART @ 2 Mbaud on internal pads (teardown required); SWD dead on front pads; ADFU-over-UART | USB-C serial/JTAG out of the box, probe-rs/defmt-rtt |
| **Firmware** | vendor Zephyr + LVGL (closed); CFW = the `ats3085s4_gtx2_cb05` Zephyr port | JP's Rust `no_std` firmware (esp-hal + Embassy + Slint), fully open |

## Sourcing

- **GTX2 column:** FCC teardown photos + istarmax vendor BOM + retail-binary RE —
  [`hardware-teardown-guide.md`](hardware-teardown-guide.md), `scratch/cfw-fw2/board-port-checklist.md`.
  The WTM2101 is inferred from its firmware partition (`wtm2101_ota`), not visually confirmed;
  the GTX2 speaker is unverified (the `A+/A-` pads are the candidate second feed).
- **Waveshare column:** the `esp32c6-watch` README hardware table (verified against the V1.0
  schematic, the Waveshare `xiaozhi` vendor sources, and the vendor firmware image), except the
  battery figure, which is from the
  [Waveshare wiki](https://www.waveshare.com/wiki/ESP32-C6-Touch-AMOLED-2.06)
  (recommended 6×25×25 mm 400 mAh; the watch edition ships with one).

*Compiled 2026-07-26.*
