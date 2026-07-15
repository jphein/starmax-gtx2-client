# GTX2 Control Center — Home Assistant dashboard

A Gadgetbridge-equivalent Starmax GTX2 surface for Home Assistant: a multi-watch
fleet (up to 3 watches), live activity rings + health, every SAFE command, and a
Media & Find card — carrying the round-watch identity, palette, and typography
from the [project site](../../site/index.html) into live Lovelace.

> **Reconciled + live-verified (2026-07-14).** These dashboards bind the **real
> deployed entities** — the roaming-node routing wrappers `script.gtx2_<watch>_*`,
> the presence/health aggregates `sensor.gtx2_<watch>_*`, and the host bridge's
> notify/media scripts. They **replace** the earlier draft that bound an assumed
> `gtx2.*` service namespace which was never shipped (that draft's action rows
> errored against live HA — the defect fixed here).

## Files

| File | What | Needs |
|------|------|-------|
| **`gtx2-dashboard.yaml`** | **Recommended** — 3 views, two-watch heroes + gated 3rd, Media & Find | mushroom + `gtx2-watch-card.js` (1 Lovelace resource) |
| **`gtx2-dashboard-core.yaml`** | Zero custom-JS / zero-HACS fallback, same IA & bindings | core HA only |
| **`gtx2-watch-card.js`** | Custom card — live round-watch render + per-watch SAFE controls | Lovelace resource (`/local/`) |

`apexcharts` is intentionally **not** used (native `history-graph` instead), so the
recommended build needs only mushroom (already common on this install) + the one
custom-card resource. Pick **one** YAML.

> The old `preview.html` static mock was **retired** — it depicted the dead
> assumed-contract layout. The live HA dashboard is the reference; the full deploy
> guide + verify checklist ships as `DEPLOY.md` in the deploy artifact.

## The real entity / command contract

Per-watch **slug**: `daily`, `spare` (live today), `watch3` (generic 3rd, gated —
see Scaling). Every entity/service follows the `<slug>` pattern.

### Presence + health (aggregates; nebula builds them from the holding node)
- `sensor.gtx2_<slug>_room` · `binary_sensor.gtx2_<slug>_present` · `binary_sensor.gtx2_any_present`
- `binary_sensor.gtx2_<slug>_connected` (GATT link on the node holding the watch)
- `sensor.gtx2_<slug>_heart_rate | _spo2 | _steps | _distance | _calories`
- `sensor.gtx2_<slug>_firmware` (a build **stamp**, not a version) · `_active_face` · `_link_rssi`

Bind the aggregate `<slug>` names — **never** the per-node `gtx2_<room>_*` entities
(the holder changes as the watch roams).

### Commands — node-first (roaming routing wrappers, per #40 roles)
Everyday actions route to whichever node holds the watch, auto-falling back to the
host bridge if none does (strict upgrade):
- `script.gtx2_<slug>_{buzz, stop_buzz, sync_time, read_health, read_state, push_weather, release_link, activate}`
- `script.gtx2_<slug>_{set_alarm, switch_dial}` take parameters → run from **Developer
  Tools → Actions**, not one-tap buttons.

### Notify — host-bridge only (render-only role, #20)
A watch-face push needs off-node render, so it stays on the katana bridge:
- `script.gtx2_push_notification` (title/body/footer + mac) · `script.gtx2_notify_from_inputs`
- compose helpers `input_text.gtx2_notify_title | _body`

### Media & Find (watch → HA; the watch's buttons are the remote)
- `script.gtx2_media_play_pause | _next | _prev` · `script.gtx2_find_my_phone`
- config `input_text.gtx2_media_player | gtx2_findphone_notify | gtx2_findphone_speaker | gtx2_tts_engine`

### Fleet + targeting helpers
- `binary_sensor.gtx2_bridge_online` · `sensor.gtx2_detected_watches` · `sensor.gtx2_last_result`
- `input_text.gtx2_<slug>_mac` — the per-watch MAC (kept **out** of this YAML; the
  custom card resolves it at click time, so the dashboard stays PII-free).

**Not available anywhere** (no card references them): battery (no GTX2 opcode),
stress/HRV/sleep/workouts, and every danger-tier command. Flashing is CLI-only.

## The three views

1. **Watches** — the fleet. One live round-watch hero per watch (tri-ring
   steps/calories/distance + center clock/steps/HR, status header, per-watch SAFE
   action row) + a notify composer + the Media & Find card. Count-agnostic header.
2. **Health** — per-watch activity gauges, cardio (HR tile + SpO₂ gauge), device
   read-out (link/firmware-build/active-face/RSSI/room), and a both-watch 24 h trend.
3. **Status** — bridge/registry health, presence + follow-me-lights summary, and the
   safety posture (safe surface only; flashing CLI-only).

## Scaling to 3 watches

The layout does **not** assume exactly 2. The fleet header counts every
`binary_sensor.gtx2_*_connected` that's `on`. **Watch 3** is pre-staged (slug
`watch3`) as a **visibility-gated** hero + Health section — hidden until
`input_text.gtx2_watch3_mac` is provisioned, then it auto-appears with full rings +
`script.gtx2_watch3_*` actions. To add a 4th, copy a hero + Health section, swap the
slug in `entities:`/`actions:`/`mac_entity`, and gate it:

```yaml
visibility:
  - condition: state
    entity: input_text.gtx2_<slug>_mac
    state_not: unavailable
```

(daily + spare stay ungated so they never vanish on a flaky-node drop; extra watches
gate on their MAC helper so an unprovisioned slot stays hidden — no broken card.)

## Install / deploy

1. **Custom card** (recommended build): copy `gtx2-watch-card.js` → `/config/www/`,
   register a Lovelace resource `/local/gtx2-watch-card.js` (JavaScript Module) via
   the UI or WS `lovelace/resources/create` (storage-mode — don't hand-edit
   `.storage`). `-core` needs none of this.
2. **Mushroom** (recommended build): install `lovelace-mushroom` via HACS.
3. **Dashboard**: copy the chosen YAML to `/config/`, register a yaml-mode dashboard
   under `lovelace: → dashboards:` in `configuration.yaml`, then `check_config` +
   restart once (content edits thereafter need only a dashboard reload). Full
   step-by-step + verify checklist: `DEPLOY.md` (deploy artifact). Deploy is
   JP/orchestrator's via the `ha`-skill ssh workflow.

## Safety

Every command on the card is SAFE/`[CAP]`-verified. The danger tier
(flash · dnd · music · camera · call) is **not** exposed. Firmware flashing is
CLI-only (no verified un-brick path). Dark + light follow the active HA theme.
