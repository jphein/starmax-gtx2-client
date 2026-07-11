# starmax-client

A **standalone** Python BLE client for the **Starmax GTX2** (Runmefit) smartwatch, runnable
from this Linux desktop. It speaks the watch's custom BLE command protocol directly (GATT service
`0x0FF0`, **not** Nordic UART) — no vendor app, no cloud account (see [Bind / auth](#bind--auth-dependency)).

> This is JP's personal tool. It is **separate** from the Gadgetbridge coordinator work under
> `../Gadgetbridge/` and is **not** part of that PR. The protocol it implements is decoded in
> [`../docs/protocol-spec.md`](../docs/protocol-spec.md) (authoritative) and
> [`../docs/decode-notes.md`](../docs/decode-notes.md).

> **📖 Full command reference:** [`docs/command-reference.md`](docs/command-reference.md) — all
> **35 module commands** + the 6 core verbs, with `[CAP]`/`[SCHEMA]` confidence tags, wire opcodes,
> and usage examples.

## What it does

| CLI command | Wire opcode | Purpose |
|---|---|---|
| `scan` | — | Find advertising `GTX2-*` watches |
| `pair` | `0x01` | Connect + run the bind handshake, print the device descriptor |
| `activate` | multi | **Full setup handshake** — take a fresh watch off its "pair with the app" screen |
| `set-time` | `0x02` | Set the watch clock to now (local timezone) |
| `notify` | `0x11` / `0x13` | Push a notification (detailed with title+body, or summary line) |
| `find` | `0x18` | Ring/buzz the watch |
| `sync-health` | `0x0e` flag=1 | Pull health/history records (steps/HR, SpO2, sleep, …) |

Also included as core library builders: **weather push** (`0x12`) and **alarms** (`0x07`
get/set) — see `starmax_client/commands/base.py`.

## Command modules (full command set)

Beyond the core verbs above, the client exposes a much larger command surface split into
**auto-discovered modules** under `starmax_client/commands/`. Each module (`health`, `settings`,
`notify`, `files`) contributes a group of subcommands that the CLI wires in automatically — drop
a new `commands/<group>.py` and it appears with no change to the CLI.

List everything registered, grouped by module:

```bash
./venv/bin/python -m starmax_client commands --list
```

Every module subcommand supports **`--dry-run`** — it builds the frame and prints it as hex
**without connecting to any watch**, so the full surface is safe to explore offline:

```bash
./venv/bin/python -m starmax_client health-switch-read --dry-run
./venv/bin/python -m starmax_client history-sync 2 --dry-run          # SpO2 history request
```

Groups (run `commands --list` for the live, authoritative set):

| Group | Examples | Confidence |
|---|---|---|
| `health` | `health-switch-read/write`, `history-sync`, `hr/spo2/sleep-history`, `realtime-open/measure` | HR/SpO2/sleep `[CAP]`; realtime + extra metrics `[SCHEMA]` |
| `settings` | `user-profile`, `alarm-get/set`, `dnd`, `sedentary`, `drink-water`, `world-clock`, `aod`, `date-format` | profile/alarms `[CAP]`; reminders/world-clock `[SCHEMA]` |
| `notify` | `notify-detailed/summary`, `call`, `music`, `camera` | notifications `[CAP]`; call/music/camera `[SCHEMA]` |
| `files` | `dial-list`, `dial-switch`, `nfc-list`, `sport-control`, `ota-preview`, `send-file` | dial-list `[CAP]`; transfers are preview/plan builders |

> **Confidence tags** in each builder's docstring: `[CAP]` = byte-shape confirmed against a real
> capture; `[SCHEMA]` = built from the APK protobuf schema with the wire opcode **unresolved**
> (never seen on the wire) — experimental, prefer `--dry-run` until validated on hardware.

### Adding a command group (module contract)

A `commands/<group>.py` module is auto-discovered when it defines:

- **`COMMANDS: dict[str, builder]`** — command name → a builder returning a complete app→watch
  frame (`bytes`) or a list of frames. This is the catalog `commands --list` prints and the
  dry-run smoke test exercises as its coverage gate.
- **`register(subparsers, client=None)`** — add the group's argparse subcommands; each must
  support `--dry-run`. Handlers read the live client from `args._client` (the CLI injects a
  connected+bound client for non-dry-run runs).
- optional **`GROUP`** (display name), **`PARSERS`** (reply decoders), and **`SMOKE_ARGS`**
  (`{command: kwargs}` sample args for builders whose required args aren't trivially sampled).

Import the shared core **absolutely** (`from starmax_client import framing`), never by relative
path. The discovery/registry API lives in `starmax_client/commands/__init__.py`;
`commands/health.py` is the reference implementation.

## Install

Python 3.10+ and [`bleak`](https://github.com/hbldh/bleak) (the standard cross-platform BLE
library). A virtualenv is already set up in `venv/`:

```bash
cd starmax-client
python3 -m venv venv
./venv/bin/pip install bleak pytest
```

Everything except the BLE transport is pure stdlib.

## Linux / BlueZ: force the adapter LE-only (required for live use)

The GTX2 is **dual-mode** (BR/EDR + LE). Its command service (`0x0FF0`) lives on the **LE**
transport, but BlueZ left to itself often connects the **classic (BR/EDR)** transport first — so
`bleak` connects yet the GATT command service is absent and every live command times out. Android
and Gadgetbridge force an LE connection automatically; on Linux you must do it by hand:

```bash
sudo btmgmt power off && sudo btmgmt bredr off && sudo btmgmt power on
```

This disables BR/EDR on the adapter so BlueZ can only connect over LE. Verify with `btmgmt info`
(BR/EDR should be gone from `current settings`). Restore dual-mode later with `sudo btmgmt bredr on`
(or reboot). Do this **before** `pair` / `activate` / any live command — it is the single most
common reason a live connection "succeeds" but no command gets through.

## Usage

```bash
# Scan for the watch (8s by default)
./venv/bin/python -m starmax_client scan

# Connect + bind, print firmware / chipset / screen / MAC
./venv/bin/python -m starmax_client pair --address AA:BB:CC:DD:EE:FF

# Full setup handshake — takes a fresh/factory-reset watch off its "pair with the app" screen:
./venv/bin/python -m starmax_client activate

# If you omit --address, the tool scans and uses the first GTX2-* it finds:
./venv/bin/python -m starmax_client set-time
./venv/bin/python -m starmax_client notify "Build finished" --body "All tests green"
./venv/bin/python -m starmax_client notify "3 new messages" --summary
./venv/bin/python -m starmax_client find --duration 5      # buzz for 5s
./venv/bin/python -m starmax_client find --stop            # stop buzzing
./venv/bin/python -m starmax_client sync-health            # all categories
./venv/bin/python -m starmax_client sync-health --category 2   # SpO2 only

# -v adds debug logging (frame-level recv traces)
./venv/bin/python -m starmax_client -v pair
```

`sync-health` prints one line per category (date, byte size, present flag) and **does not**
dump biometric sample bytes unless you pass `--raw`.

## Architecture

Transport-independent codec (pure stdlib, fully unit-tested) + a thin bleak transport:

```
starmax_client/
  crc.py          CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF; check 0x29B1)
  protobuf.py     minimal protobuf writer/reader (varint, len-delim, i32/i64)
  framing.py      0xC1 frame codec + 0xC3 fragment reassembly (direction-aware LEN/CRC)
  commands/       command groups (auto-discovered; see "Command modules" above):
    __init__.py   discovery + registry (COMMANDS/register contract) + legacy re-export
    base.py       core builders (bind, set-time, notify, weather, health-sync, find, alarms)
    health.py     health switches/history/realtime + parsers (HR, SpO2, sleep, …)
    settings.py   profile, alarms, DND, reminders, world-clock, display toggles
    notify.py     app notifications, incoming call, music, camera
    files.py      dial list/switch, file/OTA transfer plans, sport, NFC
  records.py      0x0e flag=1 binary health-record header decode (date/category)
  transport.py    bleak BLE transport (custom 0x0FF0 service; scan, connect, reassembly, fragmented writes)
  cli.py          argparse CLI + runtime auto-discovery/wiring of command modules
```

### Frame envelope (from `docs/protocol-spec.md` §1)

```
off 0     0xC1 SOF (0xC3 = continuation fragment)
off 1     seq   (watch->app frames OR-in 0x80)
off 2     dir   0x01 app->watch, 0x00 watch->app
off 3     0x01  protocol version
off 4     flag  per-opcode sub-type
off 5     opcode
off 6-7   LEN   16-bit little-endian
off 8-10  00 00 00 reserved
off 11..  payload (protobuf; or binary record for 0x0e flag=1)
[tail]    CRC-16/CCITT-FALSE, little-endian — watch->app protobuf frames ONLY
```

Key rule the codec enforces: **outgoing (app→watch) frames carry NO CRC** and `LEN = total`;
**incoming protobuf frames carry a 2-byte CRC** and `LEN = total − 2`; the `0x0e` flag=1
binary health records carry no CRC in either direction.

## Offline tests

The whole suite is offline — no BLE, no `bleak` import. It validates the codec against **real
frames captured from the watch** (`../captures/*.log`), plus the canonical CRC check value.

```bash
cd starmax-client
./venv/bin/python -m pytest        # full offline suite (grows as command modules are added)
```

Coverage:
- **CRC** — canonical `crc16("123456789") == 0x29B1`, the spec §1.2 reference frame, and
  little-endian storage; verified against a real watch→app reply trailer.
- **protobuf** — varint round-trips (incl. a real set-time epoch), field-order preservation,
  nested messages, UTF-8, truncation errors.
- **framing** — header layout, 16-bit LE length, CRC verify/reject on a **real** `0x22` reply,
  binary-record (no-CRC) handling, and 0xC3 reassembly of the **real fragmented `0x16`
  dial-list reply** (C1 240 B + C3 → 255 B, CRC OK) plus a synthetic split/reassemble.
- **commands** — every builder reproduces its **real captured frame byte-for-byte**
  (bind, set-time, find on/off, alarm get/set, health-sync cat 0/5), plus structural checks
  for notifications and weather.
- **integration** — a dry-run smoke gate (`tests/test_integration_smoke.py`) discovers every
  command-group module and asserts each registered builder produces a structurally valid
  app→watch frame with no BLE; it grows automatically as `commands/<group>.py` modules land.

Test vectors live in `tests/fixtures.py` with per-frame provenance; all are PII-free by
construction (control frames, a setting value, and published watch-face filenames only).

## Bluetooth adapter (this machine)

Verified present and working via bleak on **katana**:

```
hci0  Intel Corp.  BD 94:E6:F7:28:31:28  Bluetooth 5.2  UP RUNNING
```

A 3-second `scan` through the client's own code path saw 12 advertisers, confirming the
adapter + bleak path is functional. Good to go for the live test once the watch is present.

## LIVE test procedure (hardware-gated — TODO)

Not yet run: requires the GTX2 physically near this machine and advertising. Build + offline
tests are complete; the live pass is pending hardware.

> **Prerequisite (Linux/BlueZ):** apply the [LE-only workaround](#linux--bluez-force-the-adapter-le-only-required-for-live-use)
> first, or BlueZ connects the classic transport and the `0x0FF0` command service is missing.
> For a fresh watch, `activate` (not just `pair`) is what clears the "pair with the app" screen.

1. **Power the watch and bring it near katana.** If it was previously bonded to the phone,
   forget it there first (or it may not accept a new central).
2. **(If the watch demands OS-level BLE bonding)** pair once via BlueZ:
   ```bash
   bluetoothctl        # then: scan on; pair <MAC>; trust <MAC>; quit
   ```
   The custom vendor bind (wire `0x01`) is separate from OS bonding; most GTX2 flows do not
   require bonding, but do this if `connect` fails with an auth/insufficient-encryption error.
3. **Discover it:** `./venv/bin/python -m starmax_client scan` → note the `GTX2-xxxx` address.
4. **Bind:** `./venv/bin/python -m starmax_client pair --address <MAC>` → expect firmware
   build, chipset `UC6228CI`, screen `466 x 466`, and the device MAC.
5. **Exercise commands** and confirm on the watch face:
   - `set-time` → watch clock updates.
   - `find --duration 5` → watch buzzes ~5s.
   - `notify "hello from katana" --body "live test"` → notification shows.
   - `sync-health` → dated records per category (0 activity/HR, 2 SpO2, 5 sleep).
6. **Capture while testing** (optional, to confirm bytes match the decode):
   run `hcidump`/`btmon` or Wireshark on `hci0` and compare against `../captures/`.

Report anomalies against `docs/protocol-spec.md` — the builders are byte-verified against the
phone-app captures, so a divergence means either a firmware difference or a spec gap.

## Bind / auth dependency

**Question: does the watch bind without the vendor (Runmefit) cloud account?**

**Capture-based answer: yes, the BLE bind appears accountless and authless.** In the pairing
capture the watch was *"never paired, no account"* (`docs/capture-guide.md`), yet the full
bind handshake completed: wire `0x01` with an **empty payload** → device descriptor, then
`0x22`/`0x05`/`0x16`/`0x02`/`0x0e` (`protocol-spec.md` §4). There is **no token, challenge, or
account credential on the C1 channel**, and the command channel is plaintext protobuf (no comms
encryption — `decode-notes.md`). Account creation in the app is *"network only; not
BLE-relevant."* So a standalone client should be able to bind and drive the watch with no
vendor account.

**Caveats:** the RunmeFit SDK names its bind step `writeDeviceBind` (result key
`ST_DeviceBindKey`) and a *separate* `writeDevicePair` for OS BT pairing
(`docs/runmefit-sdk-opcodes.md`) — so a bind *key* may be exchanged at a layer we did not see
carry data on the wire, and OS-level bonding may still be required by some firmware. This is
**pending confirmation from the APK reverse-engineering** (a sibling agent's
`docs/apk-protocol-analysis.md`, not present at build time). If that analysis shows an
app-layer token gate on bind, this section and the `pair` flow must be revisited.

## Privacy

No PII or secrets are committed. Captured personal data (watch MAC, notification text,
biometrics, caller ID) is never baked into code or tests; runtime output that shows your own
device's MAC/health data stays local. `sync-health` withholds biometric bytes unless `--raw`.
