# GTX2 Control Center — Home Assistant dashboard

A **Gadgetbridge-equivalent** Starmax GTX2 surface for Home Assistant: a
multi-watch fleet, the full health read-out, every safe command grouped like
the [project website](../../site/index.html)'s control panel, and a firewalled
Advanced view for the destructive bits. Built to feel like *this* project —
the round-watch identity, palette, and typography from `site/index.html`
carried over into live Lovelace.

> **Status:** authored against a **canonical entity/service contract** (below).
> Exact IDs are reconciled with the `morpheus-ha` bridge manifest at merge.
> Not yet validated on the live HA VM — deploy is the orchestrator's/JP's call.

## Files

| File | What it is | Needs |
|------|-----------|-------|
| **`gtx2-dashboard.yaml`** | Full-fidelity control center (4 views) | mushroom + apexcharts + `gtx2-watch-card.js` |
| **`gtx2-dashboard-core.yaml`** | Same IA & coverage, **zero HACS / zero custom JS** | core HA only |
| **`gtx2-watch-card.js`** | Custom card — live canvas GTX2 render + safe controls, single **or** fleet | Lovelace resource |
| **`preview.html`** | Static, self-contained visual mock of all 4 views (open in a browser) | nothing |

Pick **one** of the two YAMLs. Start with `-core.yaml` if you don't want to add
resources; move to the full build once mushroom/apexcharts and the card
resource are in place.

## The four views

1. **Watches** — the fleet. One card per watch the bridge can see, each a live
   round-watch canvas render (tri-ring activity face echoing the site) + status
   (battery, room, SpO₂, link) + safe controls (**Activate**, Buzz, Sync).
   Auto-enumerated from the bridge registry — multi-watch, not single.
2. **Health** — the complete GB health surface for the selected watch: activity
   rings + goals, HR sparkline, SpO₂/Stress/HRV gauges, sleep stages, workouts
   (recorded activities), 24 h history.
3. **Control** — every **safe** command as a button, grouped like the website:
   Connect & control · Personalization · Notifications & calls · Alarms · Music
   · Sync. A target picker selects which watch commands act on.
4. **Advanced** — destructive/unverified actions, **off the default views**,
   behind an unlock toggle **and** per-action confirmation. Read-only OTA probe
   + guarded camera only; **flashing is deliberately not armable here** (see
   Safety).

## Design rationale

- **This-project identity, not generic HA.** Palette lifted straight from
  `site/index.html` — accent `#7aa2f7`, ok `#43d17a`, warn `#f5a623`, heart
  `#f77c9a`, spo2 `#6fd3e0`, stress `#c8a2ff`. Mono labels + tabular numerals,
  the round-watch activity-ring motif as the hero. The custom card literally
  re-runs the site's canvas ring render, now driven by live entities.
- **Hierarchy, state encoded in form.** Fleet → drill-in; summary up top,
  detail below. State shows as a pill / ring / gauge / colored chip, not just a
  number (battery colour, connection dot, SpO₂ severity, stress band).
- **GB feature parity as the completeness bar.** Every capability our
  `StarmaxCoordinator` (branch `feat/starmax-gtx2`) declares has a card:
  `supportsActivityTracking / RecordedActivities / DataFetching /
  HeartRateMeasurement / Spo2 / StressMeasurement / HrvMeasurement / RemSleep /
  AwakeSleep`, `getAlarmSlotCount = 3`, `supportsWeather`, `supportsFindDevice`;
  plus `StarmaxSupport`'s `onSetTime / onNotification / onFindDevice /
  onSetAlarms / onSendWeather / onSetCallState` and music-key routing.
- **Two custom-card tiers of graceful degradation.** Full build → mushroom +
  apexcharts + the JS card. If any is missing, `-core.yaml` reproduces the same
  IA with only built-in cards (tile/gauge/glance/entities/history-graph/button).
- **Dark + light** via the site's `prefers-color-scheme` tokens (preview) and
  HA theme variables (custom card); accessible focus rings, `aria-label`s on
  canvases, confirmation text on every risky action.

## Safety (Advanced view)

Consistent with the repo's flash posture (probe-safety basis, verified-safe
allowlist, D4-ack version-reject):

- **The dashboard cannot arm a firmware flash.** There is no verified un-brick
  path for a bad image, so flashing only ever runs from `starmax
  flash-firmware` against a pre-teardown, allowlisted spare. The Advanced view
  surfaces the **read-only OTA probe** (`gtx2.ota_probe`, writes nothing) and
  version/allowlist visibility — nothing that mutates the image.
- Advanced tools are hidden behind `input_boolean.gtx2_advanced_unlock` **and**
  each action carries a `confirmation:` dialog.
- Camera shutter is **guarded** (confirmation-gated) and lives only in Advanced.

## Entity / service contract (reconcile with morpheus-ha)

Naming convention:

- **un-slugged** `gtx2_<x>` = the **selected / target** watch (a proxy the
  bridge mirrors from `input_select.gtx2_target_watch`).
- **slugged** `gtx2_<slug>_<x>` = a **specific** watch from the registry.
- **services** `gtx2.<action>` act on the target — so static Lovelace actions
  need no templating (Lovelace `data:`/`target:` are not Jinja-rendered).

### Fleet / registry
| Entity | Meaning |
|--------|---------|
| `sensor.gtx2_bridge` | state = # watches; `attributes.watches[]` = `[{slug,name,mac,rssi,connected,battery,firmware,activated}]` |
| `binary_sensor.gtx2_bridge_healthy` | bridge process healthy |
| `button.gtx2_scan` | rescan for watches |
| `input_select.gtx2_target_watch` | which watch Control/Health/Advanced act on |

### Target (selected watch) — sensors
`sensor.gtx2_heart_rate` · `_steps` · `_distance` · `_calories` · `_battery` ·
`_spo2` · `_stress` · `_hrv` · `_sleep` · `_last_workout` · `_rssi` ·
`_firmware` · `_room` · `_last_sync` · `_last_time_sync` · `_last_weather_push`
· `binary_sensor.gtx2_connected`
- `sensor.gtx2_sleep` attrs: `deep|light|rem|awake` (hours)
- `sensor.gtx2_last_workout` attrs: `type|duration|avg_hr|max_hr|distance|calories|when`

### Target — controls
| Entity / service | Use |
|------------------|-----|
| `number.gtx2_goal_steps` / `_goal_calories` / `_goal_distance` | activity goals (feed the rings) |
| `select.gtx2_watchface` | dial-list → dial-switch |
| `select.gtx2_date_format` | date format |
| `switch.gtx2_aod` / `_world_clock` / `_weather` / `_hr_monitor` / `_call_alerts` | feature toggles |
| `input_text.gtx2_notify_text` | notification composer |
| `switch.gtx2_alarm_1..3` (attrs `time,days`) + `input_datetime.gtx2_alarm_time` + `input_text.gtx2_alarm_label` | alarms (3 slots) |
| `media_player.gtx2_music_target` | player the watch's media keys drive |
| **services** `gtx2.activate · buzz · sync_health · sync_time · push_weather · notify · push_watchface · sync_profile · set_alarm` | act on target |

### Per-watch (fleet card)
`sensor.gtx2_{slug}_heart_rate|_steps|_distance|_calories|_battery|_spo2|_room`
· `binary_sensor.gtx2_{slug}_connected|_activated`
· `button.gtx2_{slug}_activate|_buzz|_sync_health|_sync_time|_push_weather`

### Advanced (gated)
`input_boolean.gtx2_advanced_unlock` · `sensor.gtx2_ota_status` ·
`sensor.gtx2_fw_allowlist` · **services** `gtx2.ota_probe` (read-only) ·
`gtx2.camera_shutter` (guarded).

> **Reconciliation for morpheus-ha:** if the bridge emits different IDs, either
> (a) alias to these names, or (b) send me the manifest and I'll remap — the
> contract above is the single source of truth the YAML + card reference.
> **Bridge-side requirement:** `gtx2.*` services and the `gtx2_*` proxy entities
> resolve their target from `input_select.gtx2_target_watch`.

## Install

1. **Custom card** (full build only): copy `gtx2-watch-card.js` →
   `/config/www/`, then register a Lovelace resource
   `/local/gtx2-watch-card.js` (type: *JavaScript Module*).
2. **HACS** (full build): `mushroom`, `apexcharts-card` (+ `bar-card` for the
   sleep-stage bar). Skip all of this for `-core.yaml`.
3. **Dashboard**: copy the chosen YAML to `/config/dashboards/` and register:
   ```yaml
   lovelace:
     dashboards:
       gtx2-dashboard:
         mode: yaml
         title: GTX2
         icon: mdi:watch-variant
         filename: dashboards/gtx2-dashboard.yaml   # or -core.yaml
         show_in_sidebar: true
   ```
4. **Validate before reload** (per `ha` conventions):
   `POST /api/config/core/check_config`, then reload the dashboard.

## Helper entities the bridge (or a package) must provide

Beyond the sensor/button entities morpheus-ha publishes, these input helpers
back the composer/goals/alarms/target picker (define in a package):
`input_select.gtx2_target_watch`, `input_text.gtx2_notify_text`,
`input_text.gtx2_alarm_label`, `input_datetime.gtx2_alarm_time`,
`input_boolean.gtx2_advanced_unlock`, `number.gtx2_goal_steps|_calories|_distance`.

## Preview

`preview.html` is a self-contained mock of all four views (mock data). Open it
directly in a browser — no server, no HA. It follows your system dark/light.
