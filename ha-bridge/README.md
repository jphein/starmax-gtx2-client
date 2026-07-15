# gtx2-ha-bridge — Home Assistant ⇄ Starmax GTX2 gateway

A stock-firmware bridge that lets Home Assistant drive a GTX2 watch over BLE, built entirely on
the verified [`starmax_client`](../starmax-client) library. **No custom firmware, no teardown** —
every watch action uses an already-`[CAP]` (capture-verified) or schema push.

> ## ⚠️ Reduced role — the ESP nodes are now the production path
>
> The per-room **ESPHome-C3 `gtx2_client` nodes** (`esphome/`) are the always-on, room-aware
> production gateway and **supersede** this range-limited host bridge for everything a node can do.
> This bridge is **demoted** to its minimal permanent surface — the two things a C3 physically
> cannot do:
>
> 1. **Off-node image render** for the notification/dial push — a C3 has no image codec, so the
>    bridge renders the RGB565/LZ4 face blob and the *node* streams the D-plane push (a render
>    helper, not a live bridge).
> 2. **Classic-BT (HFP) text-notify** — real `0x11`/`0x13` notifications need a classic BR/EDR
>    companion, **impossible on an LE-only C3** (reserved; see the doc).
>
> The full command surface below stays callable but is **labeled last-resort** (manifest `role` /
> `fallback_only`) — used only for a watch **no node currently holds**. Node-capable commands
> (`find · activate · set-time · weather · sync-health · dial-list · dial-switch · alarm-set`)
> route to the holding node.
>
> **See [`docs/gtx2-bridge-reduced-role.md`](../docs/gtx2-bridge-reduced-role.md)** for the full
> reduced surface, per-command ownership map, and the migration plan. The behavioural cutover
> (dropping the fallback) is gated on the node paths going live; the `role` label + this doc land
> the *contract* those wrappers bind to, not the switch.

## Architecture — the WORKING PROOF (now the last-resort path)

```
        Home Assistant (HAOS VM)                 BLE host (this bridge)              Watch
   ┌───────────────────────────────┐      ┌────────────────────────────────┐   ┌─────────┐
   │ scripts → mqtt.publish gtx2/cmd│ MQTT │ MqttBridge → Dispatcher →       │BLE│  GTX2   │
   │ sensors ← gtx2/registry,       │◄────►│  catalog → starmax_client       │◄─►│ (stock  │
   │           gtx2/<slug>/health…  │      │  (transport + builders + dials) │   │  fw)    │
   └───────────────────────────────┘      └────────────────────────────────┘   └─────────┘
```

This host-side Python bridge is **range-limited** to wherever the BLE adapter is. It is the
proof that HA can drive the watch. **Productionization = per-room ESPHome-C3 BLE nodes** (matching
JP's iTag system), so any room can reach the watch. That node design is owned by **morpheus-crown**
— this bridge is the reference behaviour + the command/entity contract those nodes implement.
Do not build the ESPHome node here.

## The four headline features (JP's ask)

| Feature | Command | Wire | Notes |
|---|---|---|---|
| **Buzz / find** | `find` | `0x18` `[CAP]` | ring the watch to locate it |
| **Notifications** | `notify` | dial-push (D-plane, live-validated) | renders text→a minimal watch-face→pushes it; **sidesteps the classic-BT notification wall** |
| **Time sync** | `set-time` | `0x02` `[CAP]` | keep the clock synced |
| **Weather** | `weather` | `0x12` (+`0x04` enable) `[CAP]` | pushed from an HA weather entity |

### The notification system (how it works)

`gtx2_bridge/faces.py` bakes arbitrary title/body/footer/icon into a **solid-background 466×466
image**, encodes it as **RGB565 + LZ4** (reusing the byte-exact `dialtranscode.encode_image`),
and assembles the native container with `dialfmt.build_blob`. Because a dial-push streams every
byte write-with-response, **blob size = push time** — so the face is deliberately minimal: a
typical notification is **~12–15 KB vs a ~231 KB stock dial (≈17× smaller / faster)**. Each new
notification re-renders + re-pushes; the install auto-activates on the D4 finalize.

## Full gateway surface (Gadgetbridge parity)

Beyond the four, the bridge exposes the whole safe command surface + GB-parity health sensors.

### Safety tiers (the accidental-brick guard)

Tiers are cross-checked against the library's own audit (`CAP_OPCODES` / `GATED_COMMANDS`) by
`tests/test_catalog.py`, so they cannot silently drift.

- **🟢 green** — `[CAP]` opcode+payload verified. Tappable, no confirm, no force.
  `find · notify · set-time · weather · activate · sync-health · dial-list · dial-push ·
   feature-bitmap · user-profile · alarm-set · alarm-get · setting-query`
- **🟡 yellow** — schema/inferred but **non-destructive** (display / reminder / dial settings).
  Tappable; sent with the library's `force` intent. A wrong guess just no-ops.
  `dial-switch · aod · world-clock · date-format · sport-goals · device-state · wrist-raise ·
   sedentary · drink-water · event-reminders`
- **🔴 red — DANGER** — destructive or wrong-layer/unverified-with-side-effects. **Never a
  one-tap button.** Requires `confirm:true` (and an armed HA input_boolean).
  `flash-firmware · dnd · music · camera · call`

The dispatcher **refuses a live red send without `confirm=true`**; the HA package only reaches red
via `script.gtx2_danger_send`, which requires `input_boolean.gtx2_arm_danger` to be ON.

### Multi-watch registry

A periodic BLE scan publishes every detected `GTX2*` watch to `gtx2/registry` (retained JSON:
`{mac, name, rssi, last_seen, seen}`). Watches that drop out of a sweep are kept and marked
`seen:false` (greyed out). Per-watch state/health lands on `gtx2/<slug>/state` and
`gtx2/<slug>/health` when the watch is reached (e.g. by `sync-health`).

### Health sensors (reuse the GB-parity decoders)

`gtx2_bridge/metrics.py` reads via the library's already-ported decoders (see
`docs/parity-audit.md`): **heart_rate, spo2, sleep, steps, distance, calories, stress, hrv,
last-workout**, plus device **firmware / active-face / flash-used** and link **rssi / last-seen**.
`battery` is exposed but marked `unsupported` — **no battery opcode exists** on this firmware or
in the library.

## MQTT topic layout (the contract luna-dashboard binds)

Root default `gtx2` (`GTX2_TOPIC_ROOT`).

| Topic | Dir | Payload |
|---|---|---|
| `gtx2/cmd` | HA→bridge | `{"command","mac","params",{}, "confirm":false, "dry_run":false}` (or a bare command string) |
| `gtx2/result` | bridge→HA | retained JSON result of the last command |
| `gtx2/registry` | bridge→HA | retained JSON `{scanned_at,count,watches:[…]}` |
| `gtx2/bridge/availability` | bridge→HA | `online`/`offline` (LWT) |
| `gtx2/<slug>/state` | bridge→HA | retained `{connected,firmware,active_dial,flash_used_kb}` |
| `gtx2/<slug>/health` | bridge→HA | retained `{heart_rate,spo2,steps,…}` |

**The machine-readable manifest** (commands + tiers + sensors + topics) is emitted by:

```bash
gtx2-bridge manifest        # JSON — luna-dashboard binds entities/services against this
gtx2-bridge commands        # human-readable, grouped by tier
```

## How HA triggers it (`ha-packages/gtx2_watch.yaml`)

MQTT transport (HA-native; no custom integration). The package ships:

- **Safe scripts** (tappable): `gtx2_find`, `gtx2_notify`, `gtx2_set_time`, `gtx2_sync_health`,
  `gtx2_activate`, `gtx2_dial_list`, and a generic `gtx2_send` (any safe catalog command).
- **Danger script**: `gtx2_danger_send` — arm-gated (`input_boolean.gtx2_arm_danger`) + `confirm:true`,
  auto-disarms after one use. Not wired to any button/automation.
- **Sensors**: registry (all detected watches), last-result, and a primary-watch health/state set.
- **Automation** `gtx2_time_weather_sync`: every 30 min + on HA start, publishes `set-time` and a
  `weather` push built from a weather entity (`weather.get_forecasts` for today's hi/lo; edit
  `weather_entity`).

Configure `input_text.gtx2_target_mac` (the watch to command) and replace `PRIMARY_SLUG` in the
sensor topics with your watch's MAC slug (lowercase, no colons). Deploy is **not** automated — per
`~/Projects/ha/CLAUDE.md`, JP/orchestrator deploys via the ha-skill ssh workflow + `check_config`.

## Running / live-testing

Reuses the starmax-client venv (has pillow/lz4/bleak); only `serve` also needs `paho-mqtt`.

```bash
# offline — no BLE, safe to run anywhere
gtx2-bridge send notify --param title="Front Door" --param body="Motion" --dry-run
gtx2-bridge render "Alarm" --body "Garage open" --png /tmp/face.png --blob /tmp/face.blob

# live — connects to the watch (orchestrator + JP only; single-owner BLE)
export GTX2_MAC=<your watch MAC>
gtx2-bridge send find --param duration=5
gtx2-bridge send notify --param title="Hi" --param body="from HA"
gtx2-bridge scan                        # discover watches
gtx2-bridge serve                       # run the MQTT daemon (needs GTX2_MQTT_HOST etc.)
```

Env: `GTX2_MAC`, `GTX2_MQTT_HOST/PORT/USER/PASS/TLS`, `GTX2_TOPIC_ROOT`, `GTX2_DIAL_ID`,
`GTX2_SCAN_INTERVAL`. Secrets come from the environment (systemd unit / vault), never the repo.

## Testing (offline only)

```bash
cd ha-bridge && python -m pytest        # reuses ../starmax-client on the path (pyproject pythonpath)
```

Covers the face renderer (valid minimal blob out), the tiered catalog (locked to the library
audit; danger excluded from the tappable set), the dispatcher (dry-run planning + safety gate +
live drivers via a fake client), the registry, config, MQTT decode, and metrics. The HA-yaml
structural test needs PyYAML (skips without it; the package is also `check_config`-validated on
deploy). **No test holds the BLE link** — every push is `--dry-run` / a fake client.

## Layout

```
ha-bridge/
  gtx2_bridge/   catalog · dispatch · actions · faces · metrics · registry · config · mqtt_bridge · cli
  ha-packages/   gtx2_watch.yaml        (HA package — deploy target, not auto-deployed)
  tests/         offline suite
```
