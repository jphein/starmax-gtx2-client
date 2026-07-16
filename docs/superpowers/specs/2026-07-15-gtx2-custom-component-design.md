# GTX2 HA custom component — full-migration design

**Date:** 2026-07-15 · **Approved by:** JP (scope: full migration · deploy live tonight · aggregator+router hub)
**Lane split (team-lead, rune:1):** this lane owns `ha-bridge/custom_components/gtx2/*`, the dashboards,
package migration/retirement, and the deploy. luna-gridha owns render/faces.py and the on-watch
install path. The component *triggers* face-push through a coordinated interface; **no render code,
no pillow/lz4 requirement in this lane.**

## Goal

Replace the transitional `/homeassistant/packages/gtx2_*.yaml` layer (~2k lines across 8 deployed +
3 staged packages) with a first-class `gtx2` integration (config flow, device/entity registry,
`gtx2.*` services), keeping the dashboard contract stable where entities are concerned and updating
dashboards + card in lockstep where the service surface changes.

Survey of record (per-package inventory, contract, risks):
`~/.claude/projects/-home-jp/scratch/gtx2-ha-migration/somnia-survey.md` (somnia-hasurvey, 2026-07-15).
Key contract tables are copied below so this spec is self-contained.

## Architecture

Single **hub config entry**. ESPHome remains the BLE transport; the integration is an
**aggregation + routing layer** over the per-node ESPHome entities/services, plus MQTT for the
katana host-bridge fallback and status.

```
per-node ESPHome entities ──► coordinator (state-tracking, hold-last-on-handoff)
        │                            │
        │                            ├─► per-watch entities (contract names, §Entities)
        │                            └─► holder resolution (ONE resolver)
        ▼
gtx2.* services ──► holder online? ──► esphome.<holder>_<watch>_<action>
                          └─ else ──► MQTT gtx2/cmd (host-bridge fallback) or graceful no-op
```

### Config entry (options flow)

- **Watches**: list of `{slug, name, mac}` — `daily`, `spare`, `watch3`. MACs live only in the
  config entry on the VM (out of YAML, repo, and dashboard).
- **Nodes**: holder-scan list, default `[bedroom, office, kitchen, luna, shed]` (prefix `gtx2_<node>`).
- **Gridwatts**: source entity (default `sensor.total_grid_power`), `max_w` (12000), target watch.
- **Media**: media_player target, find-phone notify service, speaker, TTS engine.

### Entities (exact IDs — the dashboard binds these)

Per watch `<w>` ∈ daily|spare|watch3, one HA device per watch:

- `binary_sensor.gtx2_<w>_connected` and `_present` (both required — different dashboard semantics,
  per nebula's #33 ruling: permanent, not a cleanup item)
- `sensor.gtx2_<w>_room | _heart_rate | _spo2 | _steps | _distance | _calories | _link_rssi |
  _firmware | _active_face`
- **new** `sensor.gtx2_<w>_holder` — first-class holder sensor; the single resolver shared by all
  services (unifies the duplicate implementations in `gtx2_cmd_route` and `gtx2_gridwatts_face`)

Fleet/hub device: `binary_sensor.gtx2_any_present`, `binary_sensor.gtx2_bridge_online` (MQTT
availability), `sensor.gtx2_detected_watches` (MQTT registry), `sensor.gtx2_last_result` (MQTT +
integration-local command results).

Switches: `switch.gtx2_<w>_screen_break` (×3), `switch.gtx2_gridwatts_face`,
`switch.gtx2_weatherface_live`.

Text: `text.gtx2_notify_title`, `text.gtx2_notify_body` (replace the input_text composer helpers).

Aggregation semantics: coordinator subscribes to `*.gtx2_<room>_<w>_*` state changes; per-watch
value = the holding node's value, held through handoff gaps (today's template behavior).

### Services (domain `gtx2`, all take `watch:`)

`buzz, stop_buzz, sync_time, read_health, read_state, release_link, push_weather, activate,
set_alarm(index,hour,minute,enabled), switch_dial(dial_id), push_face(watts,dial_id,max_w),
push_text(text), push_text_label(text), push_notification(title,body,footer)`

- Router: holder online → `esphome.gtx2_<node>_<w>_<action>`; else MQTT `gtx2/cmd` fallback for the
  actions the host-bridge supports (`find/buzz, set_time, read_health, push_weather, activate`,
  notification push); else log + `sensor.gtx2_last_result = "no route"`. Node-only actions
  (`stop_buzz, read_state, release_link, switch_dial, set_alarm, push_*`) warn+no-op without a holder.
- Weather condition map: **unify on the #25 table** (the node path's). The host-bridge fallback
  currently uses a stale 0–7 map → same weather, different icon by route (survey risk 5). The
  integration computes the code once and passes it down both paths.
- `set_alarm`/`switch_dial` remain labeled [INFERRED] (uncaptured opcodes) in `services.yaml`
  descriptions, as today.

### Coordinator (one scheduler)

Replaces `gtx2_periodic_sync` (deployed) + `gtx2_weatherface_live` (staged): /30-min time+weather
push to every **linked** watch **including watch3** (fixes survey risks 2 double-push and 7
watch3 gap), yielding to gridwatts when its switch is on. Gridwatts listener: 100 W deadband,
≥90 s min interval, /2-min heartbeat (semantics from the staged `gtx2_gridwatts_face.yaml`).

### Face-push seam (RESOLVED 2026-07-15 evening — rune:1 coordination)

Superseded A/B: luna-gridha delivered the render and team-lead assigned the component ownership of
**render → stage → push**. The chunked D-plane dial-list install is the UNSOLVED barrier (project
memory: **don't chase**); the PROVEN display path is the node's url-based `push_face` fetching from
HA's `/local/` (faces MUST stay <8 KB or the C3 OOMs on the TLS fetch).

- **Locked render signature (vendored into the component as `render.py`):**
  `build_grid_static_blob(watts: float, *, max_w: int = 12000, name: str = "GRIDWATTS",
  preview_size: int = 48) -> bytes` — luna's flat static face (watts + bar gauge, NO clock),
  measured 4.5–7.6 KB. Canonical source: `gtx2_bridge.faces.build_grid_static_blob` (luna's lane).
- **Flow (`gtx2.push_face(watts, dial_id=25041, max_w)`):** render in an executor (PIL must not
  block the loop) → write `/config/www/gtx2_gridwatts.bin` → route the `push_face` action to the
  holding node with `{dial_id, url: f"{www_url_base}/local/gtx2_gridwatts.bin"}`. Same delivery
  mechanism as screen-break (one path, converged).
- Manifest: `requirements: ["pillow>=10", "lz4>=4"]` return (render is in-component now);
  `dependencies` stay `["esphome", "mqtt"]`.
- New options: `www_url_base` (default `https://10.0.8.111:8123` — the VLAN8 leg the nodes reach),
  staging filename fixed.
- Parity: byte-parity test vs `gtx2_bridge.faces.build_grid_static_blob`, skip-if-absent (her
  faces.py addition is uncommitted on main until her lane commits; test activates on merge). No
  frozen-clock caveat — the static face bakes no datetime.
- `logic.chunk_blob` + node `push_dial_chunk` glue stay as tested utilities (reserved for the
  D-plane lane if the install barrier ever falls) but are NOT in the push path.

### Dashboards + card (lockstep, this lane)

- Action rows / `_send` dispatch → `gtx2.*` services with `watch:` slug. Click-time MAC injection
  and `mac_entity` leave the card (`gtx2-watch-card.js` version bump); `input_text.gtx2_*_mac`
  retire. watch3 visibility gate moves from the MAC helper to `binary_sensor.gtx2_watch3_connected`
  availability (entity exists once watch3 is configured in the entry).
- Notify composer binds `text.gtx2_notify_title/_body`.
- The integration registers `gtx2-watch-card.js` as a static path + Lovelace resource (no manual
  `/local/` copy; survives updates).
- Push-controls text `max: 32` calibration ships with this (survey risk 8).

### Stays YAML

- `gtx2_presence.yaml`'s follow-me **lights union** automation → new slim `gtx2_lights.yaml`
  (area/label taste automation).
- `gtx2_media_state.yaml` — blocked (uncaptured opcode, broken legacy dep). Stays staged/disabled.

### Package retirement map

| Package (deployed) | Fate |
|---|---|
| gtx2_bridge_control | retire — MQTT fallback + MACs move into integration/config entry |
| gtx2_command_routing | retire — engine + wrappers become `gtx2.*` services |
| gtx2_media | retire — event listeners + config options in integration |
| gtx2_notify | retire — status sensors + `push_notification` service + text entities |
| gtx2_periodic_sync | retire — coordinator |
| gtx2_presence | retire (lights union → `gtx2_lights.yaml`) |
| gtx2_push_controls | retire — helpers → entities/options; `_send` scripts → services |
| gtx2_screen_break | retire — switches + integration logic (keeps blobd/HTTPS delivery path for
  its pre-rendered dials for now; convergence to chunked is luna's install-path lane) |
| gtx2_gridwatts_face (staged) | superseded — never deploys; logic lands in integration |
| gtx2_weatherface_live (staged) | superseded — coordinator |
| gtx2_media_state (staged) | stays staged/disabled (blocked) |

## Defect fixes riding along (from survey §4)

1. Weather cond_map unified (#25 table) — risk 5
2. One holder resolver — risk 9 (also unblocks `push_face`, risk 3)
3. watch3 joins the periodic sync — risk 7
4. Double /30 weather push impossible by construction — risk 2
5. push-text max 20→32 — risk 8
6. Stale VM `.bak` housekeeping at deploy — risk 11

## Testing

Pure-logic modules under plain pytest (repo convention; ha-bridge suite currently 66 green):
holder resolution, router dispatch tables, cond-map, chunking (already covered), aggregation
reducers (hold-last semantics), coordinator scheduling decisions (pure functions over injected
state). HA-glue kept thin and exercised by the live deploy verify below. No new test framework.

## Deploy plan (tonight)

1. Backup: `ssh jp@10.0.6.108 "tar czf /root/packages-backup-$(date +%F).tgz /homeassistant/packages"`
   (+ dashboard yaml fetch-diff, per luna's proven method).
2. Copy `custom_components/gtx2/` → VM `/config/custom_components/gtx2/`; restart HA.
3. Create the config entry (REST/WS flow), enter watches (MACs from the current helpers) + options.
4. **Contract diff**: script compares every dashboard-bound entity/service (survey §2 list) against
   `/api/states` + `/api/services` — zero missing before proceeding.
5. Deploy updated dashboards + card JS (fetch-live → diff → tee → check_config → verify).
6. Retire superseded packages (move aside with `.bak-migration` suffix), deploy `gtx2_lights.yaml`,
   check_config, restart.
7. Live smoke: buzz (node route), weather push (icon parity both routes), presence walk-value,
   gridwatts one-shot, notify render, screen-break toggle.
8. Rollback path: restore packages tar + old dashboard, remove config entry, restart.
9. Commit repo (component + dashboards + spec + docs), conventional commits, **no AI co-author
   trailer** (repo rule).

## Out of scope

Render/faces.py, on-watch install reliability (max-faces), morpheus-wattstatic's static-face lane,
node firmware changes, `media_state` opcode capture, per-room node rollout (#34).

## Risks

- **Entity-ID handoff**: package template entities must be gone (packages retired + restart) before
  the integration claims the same IDs; deploy order above guarantees it. Contract-diff gates.
- **HA restart windows** (×2): brief automation outage; acceptable per JP (deploy-live decision).
- **Face-push interface** pending rune:1 A/B — seam isolated to one function; default to A if no
  answer by build time (it matches the already-locked blobd spec).
- **Live HA registry quirks** (entity_id claiming vs restored registry entries): mitigated by
  `suggested_object_id` + verifying via contract diff before dashboard swap.
