# moyoung-client

Standalone BLE client for **MoYoung-v2 / Da Fit** smartwatches (e.g. the **MOY-ERJ3**) — the
Realtek RTL8762-class rectangle watches whose manufacturer characteristic reads `MOYOUNG-V2`.

It does the one "DaFlasher-like" thing that's actually possible on this chip: **flash a custom
watch-face or background over Bluetooth**, no phone and no Da Fit app. (Firmware stays stock —
the MoYoung OTA path is Realtek's closed, signed channel; see the repo's watch notes.)

Sibling of `starmax-client/` (which targets the Actions/Zephyr GTX2 — a completely different
platform). Verified on-glass against a MOY-ERJ3-2.0.7 on 2026-07-16.

## Install

```
python3 -m venv venv && ./venv/bin/pip install -e ".[test]"
```

## Commands

```
moyoung scan                              # find MoYoung watches (advertise service 0xFEEA)
moyoung info                              # connect, print device info + GATT services
moyoung list-fields                       # every embeddable face field (offline)
moyoung inspect face.bin                  # parse a face .bin and list its fields (offline)
moyoung --address <MAC> upload-face f.bin # flash a face   (activates slot 6 by default)
moyoung --address <MAC> upload-bg   b.bin # flash a background (slot 1)
```

Global options (`--address`, `--scan-timeout`, `-v`) go **before** the subcommand.
Without `--address`, on-watch commands scan and pick the strongest MoYoung device.

## How face upload works (service `0xFEEA`)

| Characteristic | Role |
|---|---|
| `0xFEE2` | control — announce size, finish, activate slot (write-without-response) |
| `0xFEE6` | data — image bytes in MTU-sized chunks (write-without-response) |
| `0xFEE3` | notify — device acks (e.g. `feea200974ff` = transfer complete) |
| `0x2A29` | manufacturer — must read `MOYOUNG-V2` |

Announce `feea200974` + u32 big-endian length → stream the image → wait for the completion
ack → send finish/set-transfer → `feea200619`+slot to switch faces. The watch reassembles by
the announced total length, so BLE chunk size is free — important on Linux/BlueZ, which often
leaves the ATT MTU at 23 and rejects large writes (we chunk to ~244 bytes).

Face `.bin` files are the MoYoung/Da Fit format — build/dump them with
[`david47k/dawft`](https://github.com/david47k/dawft); `moyoung inspect` reads the header back.

## Tests

```
./venv/bin/python -m pytest
```

The suite is fully offline (no BLE): it asserts the exact protocol byte sequences and the face
header parser.

## Credits

Face-upload protocol reimplemented from the byte sequences proven by
[VicGuy/DaFup](https://github.com/VicGuy/DaFup) (GPLv3); face binary format from
[david47k/dawft](https://github.com/david47k/dawft). Opcodes/offsets are interoperability
facts; no upstream code is copied. Control/sync for these watches also exists upstream in
[Gadgetbridge](https://gadgetbridge.org/gadgets/wearables/moyoung/).
