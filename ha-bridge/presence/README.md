# GTX2 presence → room → lights

Passive room-presence for the Starmax GTX2 watch on JP's **existing** BLE-proxy
network. Stock firmware, no teardown, no new hardware — it adds one passive RSSI
sensor to each proxy node the iTags already use, then picks the room the watch is
heard loudest in and drives that room's lights.

This is **presence only** (where is the watch). It is orthogonal to, and does not
touch, the command path (`ha-bridge/gtx2_bridge` MQTT gateway) or the
connect-and-command ESPHome nodes owned elsewhere. It reuses the proxies purely as
passive listeners.

## Why not just copy the iTag mechanism?

`itag_lights.yaml` computes `sensor.tag_A_room` as a plain if/elif over each node's
`..._itag_A_connected` binary_sensor: the iTags are **GATT-connected**, and the node
that won the connection *is* the room (winner-take-all "claim", strongest node
connects first).

The GTX2 **cannot be connected that way** — it speaks a custom protocol, so a
`ble_client` connect gives you nothing usable for location. So there is no
"connected" flag to key off. Instead we read the **RSSI of its advertisement**
passively on every node and take the **argmax** (loudest node = the room). Same
principle (node = room), different signal:

| | iTags (`tag_X_room`) | GTX2 (`gtx2_room`) |
|---|---|---|
| Signal | GATT connection + link RSSI | passive advert RSSI |
| Node→room | node that holds the connection | node with max RSSI |
| Absence | disconnect | RSSI `timeout` → NaN → drops out |
| Advert cadence | connected (continuous) | ~4 s (stock fw) → coarse |

Room **names** and the room→`area_id` map are copied verbatim from
`itag_lights.yaml`, so the two systems agree on rooms.

## Files

| File | What |
|---|---|
| `esphome/gtx2-rssi.snippet.yaml` | The `ble_rssi` sensor block to merge into each proxy node |
| `ha-packages/gtx2_presence.yaml` | `sensor.gtx2_room`, `binary_sensor.gtx2_present`, follow-me lights automation + script |

## The 5 nodes → rooms

Targets the same nodes the iTags use (device entity-prefix from
`itag_lights.yaml`, which is authoritative for the deployed naming):

| ESPHome file | device entity-prefix | room | area_id | new RSSI entity |
|---|---|---|---|---|
| `bedroom-ble-proxy.yaml` | `bedroom_bedroom_ble_proxy` | Bedroom | `bedroom` | `sensor.bedroom_bedroom_ble_proxy_gtx2_rssi` |
| `kitchen-ble-proxy.yaml` | `kitchen_kitchen_ble_proxy` | Kitchen | `kitchen` | `sensor.kitchen_kitchen_ble_proxy_gtx2_rssi` |
| `laundry-ble-proxy.yaml` | `laundry_laundry_ble_proxy` | Office / Laundry | `laundry` | `sensor.laundry_laundry_ble_proxy_gtx2_rssi` |
| `lunas-room-ble-proxy.yaml` | `bathroom_lunas_room_ble_proxy` | Luna's Room | `luna_s_room` | `sensor.bathroom_lunas_room_ble_proxy_gtx2_rssi` |
| `shed-tag-node.yaml` | `pumphouse_shed_tag_node` | Shed | `shed` | `sensor.pumphouse_shed_tag_node_gtx2_rssi` |

> Use `shed-tag-node.yaml` (the node with `esp32_ble_tracker`), **not**
> `shed-ble-proxy.yaml`. The new sensor inherits its node's device prefix, so its
> entity_id matches the table — **verify in Developer Tools → States after deploy**
> and fix the list in `gtx2_presence.yaml` if any prefix differs on your install.

## Deploy (config only — do NOT deploy from an agent; JP/orchestrator does)

**1. Set your watch MAC.** The GTX2 uses a fixed **public** address (one-time edit,
   unlike the iTags' rotating random-static MACs). Replace `AA:BB:CC:DD:EE:FF` in
   the ESPHome snippet with your MAC — the same value as `input_text.gtx2_target_mac`.
   Find it with `bluetoothctl` / the `gtx2-bridge scan` / an nRF-Connect scan.
   **Never commit the real MAC.**

**2. ESPHome — add the RSSI sensor to each of the 5 nodes.** These are esp-idf
   ESP32-C3 nodes. Edit each node's config on the HA VM and merge the snippet's
   list item under its existing `sensor:` key:

   ```bash
   ssh jp@10.0.6.108 "nano /config/esphome/bedroom-ble-proxy.yaml"   # ...and the other 4
   ```

   Then recompile + OTA each (ESPHome dashboard at `http://10.0.6.108:6052`, or
   local — 5× faster, per the `ha` skill):

   ```bash
   cd ~/Projects/ha/scratch
   esphome compile bedroom-ble-proxy.yaml
   esphome upload  bedroom-ble-proxy.yaml --device <node-ip>
   ```

**3. HA package.** Deploy per `~/Projects/ha/CLAUDE.md` (scp does not work on the
   SSH addon — `sudo tee`):

   ```bash
   cat ha-bridge/presence/ha-packages/gtx2_presence.yaml \
     | ssh jp@10.0.6.108 "sudo tee /homeassistant/packages/gtx2_presence.yaml > /dev/null"
   # validate, then reload
   curl -sX POST https://ha.jphe.in:8123/api/config/core/check_config \
     -H "Authorization: Bearer $(bw get password ha-llat)"
   curl -sX POST https://ha.jphe.in:8123/api/services/automation/reload \
     -H "Authorization: Bearer $(bw get password ha-llat)"
   ```

**4. Create the `gtx2_lights` label + label your lights.** In HA → Settings →
   Labels, add a label whose **id** is `gtx2_lights`. Then add that label to each
   light/switch the watch should control, in each room (same idea as the iTags'
   `button_lights` label). Unlabeled entities are never touched.

**5. Verify.** Watch `sensor.gtx2_room` in Developer Tools → States as you walk the
   watch between rooms; it should settle on the current room within ~15–30 s and
   read `Away` ~30 s after the watch leaves BLE range.

## The coarseness caveat (READ THIS)

Stock GTX2 firmware advertises only **~every 4 s**. That is the hard limiter on how
fast and how precisely this can track — everything below is a consequence.

- **Smoothing** (ESPHome): `sliding_window_moving_average` window 3 ≈ **12 s** of
  RSSI history per node, so one noisy sample can't yank the room.
- **Hysteresis** (HA): a new room must beat the current room by **8 dB** before
  `gtx2_room` switches — kills flapping between two near-equal rooms.
- **Absence**: ESPHome `timeout: 30s` publishes NaN if no advert arrives, so a node
  that stops hearing the watch drops out of the argmax; when all drop out →
  `gtx2_room = Away` → lights off.

**Expected responsiveness: ~15–30 s** for a room change to take effect (a few
adverts must accumulate before the new room clears the 8 dB margin), and ~30 s to
register as `Away`. This is fine for "lights follow me room-to-room"; it is **not**
snappy enough for step-across-the-threshold instant switching.

### Tuning knobs (all in the two files)

| Symptom | Change |
|---|---|
| Flaps between two rooms | ↑ `margin` (8→10 dB) or ↑ ESPHome `window_size` |
| Too slow to switch rooms | ↓ `window_size` (3→2) or ↓ `margin` |
| Picks a far room through a wall | ↑ `floor` (-92 → -85 dBm) |
| Goes Away too eagerly | ↑ ESPHome `timeout` (30s → 45s) |
| Don't want lights auto-off | delete the second `if` in `script.gtx2_follow_lights` (additive-only) |

### The real fix: custom-firmware fast advert

The coarseness is a **stock-firmware** property, not a limit of this design. The CFW
work (see `../../scratch/cfw/`, `../../README.md`) can drop the advertising interval
to ~**100–250 ms**. With fast adverts, the same two files (no changes) get:

- room changes in **~1–3 s** instead of 15–30 s,
- a much smaller `window_size` for equal steadiness,
- reliable threshold-crossing behaviour.

So this integration is the stock-fw baseline; the CFW advert-rate change upgrades its
responsiveness for free.

## Privacy

No real MAC or PII is committed. The watch MAC is a placeholder (`AA:BB:CC:DD:EE:FF`,
the repo-wide synthetic placeholder) you fill in at deploy time, in the ESPHome
configs only.
