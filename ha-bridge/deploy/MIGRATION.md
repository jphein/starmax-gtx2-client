# GTX2 custom-component migration — DEPLOY runbook

Live cutover from the transitional `/homeassistant/packages/gtx2_*.yaml` layer to the first-class
`gtx2` custom component (hub config entry, per-watch entities, `gtx2.*` routed services).

> **House rule — the orchestrator runs this WITH JP, never a worker agent** (agents don't deploy to
> HA). This file is the checklist; each step is a copy-of-what-to-run, not something CI executes.

> **Real watch MACs never live in this repo.** They exist only in the gitignored
> `scratch/cfw/deploy/` artifacts and in the current VM helpers (`input_text.gtx2_daily_mac`,
> `gtx2_spare_mac`, `gtx2_watch3_mac`). Read them live at the config-entry step (§Step 3) — do NOT
> paste a MAC into any tracked file.

## Environment (read-only VM recon · 2026-07-15 · HA core 2026.7.2)

| Thing | Value |
|---|---|
| VM ssh | `jp@10.0.6.108` (passwordless sudo on the HAOS box) |
| HA API | `https://ha.jphe.in:8123` — **HTTPS-only** (plain `http://…:8123` is closed; valid cert, no `-k`) |
| HA core / integrations | **2026.7.2**; `mqtt` ✓ `esphome` ✓ `lovelace` ✓ `frontend` ✓ all loaded |
| config_dir | `/config` (ssh path `/homeassistant/`) |
| Packages dir | `/homeassistant/packages/` |
| Component dir | `/config/custom_components/gtx2/` — **CLEAN**, no `gtx2/` collision (HACS present) |
| Dashboard | **YAML-mode**: `configuration.yaml` → `lovelace: mode: storage` + `dashboards: gtx2-watch: {mode: yaml, filename: gtx2-dashboard.yaml}`. The **primary** live build is `gtx2-dashboard.yaml` (mushroom + custom card), NOT `-core`. Update = edit file + reload, **no restart** |
| Card resource | **STORAGE** resource in `.storage/lovelace_resources` (currently `/local/gtx2-watch-card.js?v=bb84bada7c`, type `module`) — there is **no** `resources:` YAML block; cannot be re-pointed by editing YAML (see Step 5) |
| Token | `TOKEN=$(bw get password ha-llat)` |
| Repo component | `ha-bridge/custom_components/gtx2/` |
| Repo dashboards | `ha-bridge/dashboard/` (`gtx2-dashboard.yaml` primary, `gtx2-dashboard-core.yaml` alt) |
| Repo lights pkg | `ha-bridge/ha-packages/gtx2_lights.yaml` |
| Repo baseline | `ha-bridge/deploy/pre-migration-baseline.txt` (188 live *gtx2* ids, snapshot 2026-07-15) |

Set the token once for the session:

```bash
TOKEN=$(bw get password ha-llat)   # unlock bw first if locked
```

---

## Deploy sequence (spec §Deploy plan, tonight)

### Step 1 — Backup (packages + dashboards)

```bash
ssh jp@10.0.6.108 "sudo tar czf /root/packages-backup-$(date +%F).tgz /homeassistant/packages"
# dashboard: fetch-live copy (luna's proven method) before any edit — YAML-mode file at config root
ssh jp@10.0.6.108 "sudo cp -a /homeassistant/gtx2-dashboard.yaml /root/gtx2-dashboard.$(date +%F).bak" 2>/dev/null || true
# also snapshot the storage resources (so the /local/ card entry can be restored on rollback)
ssh jp@10.0.6.108 "sudo cp -a /homeassistant/.storage/lovelace_resources /root/lovelace_resources.$(date +%F).bak" 2>/dev/null || true
```

Confirm the tarball exists and is non-empty before proceeding:

```bash
ssh jp@10.0.6.108 "ls -lh /root/packages-backup-$(date +%F).tgz"
```

### Step 2 — Copy the component + restart HA

```bash
# from repo root
rsync -a --delete ha-bridge/custom_components/gtx2/ jp@10.0.6.108:/tmp/gtx2-cc/
ssh jp@10.0.6.108 "sudo rm -rf /config/custom_components/gtx2 && sudo mv /tmp/gtx2-cc /config/custom_components/gtx2 && sudo find /config/custom_components/gtx2 -name __pycache__ -type d -prune -exec rm -rf {} +"
curl -fsS -X POST https://ha.jphe.in:8123/api/config/core/check_config -H "Authorization: Bearer $TOKEN"
curl -fsS -X POST https://ha.jphe.in:8123/api/services/homeassistant/restart -H "Authorization: Bearer $TOKEN"
```

Wait for HA to come back (`curl -fsS https://ha.jphe.in:8123/api/ -H "Authorization: Bearer $TOKEN"` returns `API running`).

### Step 3 — Create the config entry + enter options

The integration is single-instance. Add it via **Settings → Devices & Services → Add Integration →
GTX2**, then fill the options flow:

- **watches**: `daily`, `spare`, `watch3` — enter each `name` + `mac`. **Read the MACs live** from
  the current helpers (never from this repo):
  ```bash
  for w in daily spare watch3; do
    curl -fsS "https://ha.jphe.in:8123/api/states/input_text.gtx2_${w}_mac" \
      -H "Authorization: Bearer $TOKEN" | python3 -c "import sys,json;print(json.load(sys.stdin)['state'])"
  done
  ```
  Leave `watch3` MAC **empty** if it isn't in use — its entities won't be created and the dashboard
  section auto-hides.
- **nodes**: defaults from `NODE_ROOMS` (bedroom→Bedroom, kitchen→Kitchen, office→Office / Laundry,
  luna→Luna's Room, shed→Shed) — accept unless the fleet changed.
- **gridwatts**: `source_entity` `sensor.total_grid_power`, `max_w` `12000`,
  `target` (the watch that shows the gauge), `blobd_base` `http://10.0.6.129:8088`.
- **media**: `media_player`, `findphone_notify`, `findphone_speaker`, `tts_engine` — copy the values
  from the retiring `input_text.gtx2_media_*` helpers (read them live like the MACs above).

### Step 4 — Contract diff (GATE — zero missing before proceeding)

```bash
HA_TOKEN=$TOKEN python ha-bridge/deploy/contract_diff.py
# watch3 disabled? that's fine — its entities report as INFO/optional, gate still passes.
# to hard-require watch3: add --require-watch3
```

**Do not continue to Step 5 until this exits 0** ("contract satisfied"). Any `✗ MISSING` line means
the integration didn't claim an id the dashboard binds to — fix the config entry / restart and re-run.

Optionally, before deploy, eyeball what the migration changes vs the captured snapshot (offline, no
token needed):

```bash
python ha-bridge/deploy/contract_diff.py --baseline
# classifies the 188 baseline ids: CARRIED (re-provided) · NEW (integration adds) ·
# RETIRES (scripts/input_* helpers/automations gone with the 8 packages) ·
# PERSISTS (ESPHome node-source sensors the coordinator reads — stay) ·
# PROTECTED (the 5 out-of-scope CFW/flash helpers — must stay). Reconciles to 188.
```

### Step 5 — Deploy dashboards + re-point the card resource

**5a — Dashboard file (YAML-mode; edit + reload, NO restart).** The live dashboard is
`gtx2-dashboard.yaml` at config-dir root (`configuration.yaml` → `dashboards: gtx2-watch: {filename:
gtx2-dashboard.yaml}`). Fetch-live → diff → tee (luna's method):

```bash
ssh jp@10.0.6.108 "sudo cat /homeassistant/gtx2-dashboard.yaml" > /tmp/live-dash.yaml
diff -u /tmp/live-dash.yaml ha-bridge/dashboard/gtx2-dashboard.yaml || true    # eyeball the rebinding
cat ha-bridge/dashboard/gtx2-dashboard.yaml | ssh jp@10.0.6.108 "sudo tee /homeassistant/gtx2-dashboard.yaml > /dev/null"
# if the alt build is also registered, deploy it in lockstep (kept identical in-repo):
# cat ha-bridge/dashboard/gtx2-dashboard-core.yaml | ssh jp@10.0.6.108 "sudo tee /homeassistant/gtx2-dashboard-core.yaml > /dev/null"
curl -fsS -X POST https://ha.jphe.in:8123/api/config/core/check_config -H "Authorization: Bearer $TOKEN"
```

A YAML-mode dashboard is re-read on page load — a **browser hard-refresh** picks up the edit. No HA
restart, no config reload for dashboard *content*.

**5b — Card resource (STORAGE, not YAML).** lovelace is `mode: storage`, so the card is a storage
resource (`.storage/lovelace_resources`), NOT a `resources:` YAML line the integration can rewrite.
The integration serves the canonical card at `/gtx2-static/gtx2-watch-card.js` (via
`async_register_static_paths` + `frontend.add_extra_js_url`, so it auto-loads with no resource
entry). The one manual step is **deleting the stale `/local/` storage resource** so the card isn't
double-loaded:

- **UI (fallback):** Settings → Dashboards → ⋮ → Resources → delete `/local/gtx2-watch-card.js?v=…`.
- **Scripted (preferred), via the WebSocket API:** list then delete the stale resource id —
  ```bash
  # list resources (find the /local/gtx2-watch-card.js item's id)
  wscat -c wss://ha.jphe.in:8123/api/websocket   # auth with {"type":"auth","access_token":"'$TOKEN'"}
  #   {"id":1,"type":"lovelace/resources"}
  #   {"id":2,"type":"lovelace/resources/delete","resource_id":"<id-from-list>"}
  ```
  If the integration does NOT auto-inject (add_extra_js_url absent), instead ADD the new URL with a
  fresh cache-buster: `{"id":2,"type":"lovelace/resources/create","res_type":"module","url":"/gtx2-static/gtx2-watch-card.js?v=<new>"}`
  then delete the `/local/` one. **Always bump the `?v=` cache-buster on any swap** or the browser
  serves the old card.

After 5a+5b, hard-refresh. Confirm every view renders and the hero-card action buttons resolve to
`gtx2.*` services (not the retired `script.gtx2_*`).

### Step 6 — Retire superseded packages + deploy `gtx2_lights.yaml`

Move the 8 retiring packages aside (do NOT delete — `.bak-migration-<date>` in a `retired/` dir), then
drop in the slim lights package:

```bash
D=$(date +%F)
ssh jp@10.0.6.108 "sudo mkdir -p /homeassistant/packages/retired && for p in \
  gtx2_bridge_control gtx2_command_routing gtx2_media gtx2_notify gtx2_periodic_sync \
  gtx2_presence gtx2_push_controls gtx2_screen_break; do \
    if [ -f /homeassistant/packages/\$p.yaml ]; then \
      sudo mv /homeassistant/packages/\$p.yaml /homeassistant/packages/retired/\$p.yaml.bak-migration-$D; \
    fi; done"
# also sweep any stale VM .bak files into retired/ (survey §4 #11 housekeeping)
ssh jp@10.0.6.108 "sudo find /homeassistant/packages -maxdepth 1 -name 'gtx2_*.bak*' -exec mv {} /homeassistant/packages/retired/ \;"
# deploy the lights-union package
cat ha-bridge/ha-packages/gtx2_lights.yaml | ssh jp@10.0.6.108 "sudo tee /homeassistant/packages/gtx2_lights.yaml > /dev/null"
curl -fsS -X POST https://ha.jphe.in:8123/api/config/core/check_config -H "Authorization: Bearer $TOKEN"
curl -fsS -X POST https://ha.jphe.in:8123/api/services/homeassistant/restart -H "Authorization: Bearer $TOKEN"
```

> Retiring the template packages BEFORE this restart is what frees the `gtx2_*` entity_ids so the
> integration owns them (spec §Risks — entity-ID handoff). The Step-4 contract diff already proved
> the integration claimed them; this restart removes the old template duplicates.

**Staged packages** (`gtx2_gridwatts_face`, `gtx2_weatherface_live`) never deployed → nothing to move.
`gtx2_media_state` stays staged/disabled (blocked opcode) — leave it.

The `gtx2_lights` **label** must already be applied to the follow-me light/switch entities (Settings →
Labels). Labels can't be set from YAML; if the label is new, create it and tag the entities per
`scratch/cfw/deploy/DEPLOY.md` §3.

### Step 7 — Live smoke

Run each and eyeball the watch + dashboard:

1. **buzz** — `gtx2.buzz {watch: daily}` → the held watch vibrates (node route).
2. **weather push** — `gtx2.push_weather {watch: daily}` → icon parity on BOTH the node route and,
   with the watch away, the host-bridge fallback (same cond-map now).
3. **presence walk** — carry a watch room→room; `sensor.gtx2_<watch>_room` follows; labeled lights union.
4. **gridwatts one-shot** — toggle `switch.gtx2_gridwatts_face` on → gauge face pushes to the target.
5. **notify** — set `text.gtx2_notify_title` / `_body`, fire `gtx2.push_notification {watch: daily}`.
6. **screen-break** — toggle `switch.gtx2_daily_screen_break` on → break sequence; off → restore.

**Live-system notes (recon 2026-07-15) — read before you panic at a walk test:**

- **Contract size**: the integration provides **53 entities + 18 services** (Step-4 gate proves them
  live). That is the canonical count — 12 per watch ×3 (2 binary + room/holder + 8 metrics) + hub
  (any_present, bridge_online, detected_watches, last_result, 6 switches, 3 text, 2 select, 1 number,
  1 time).
- **Only 2 of 5 roaming nodes are LIVE**: `gtx2_bedroom` and `gtx2_office`. The kitchen / luna / shed
  per-node **source** entities (`sensor.gtx2_{kitchen,luna,shed}_<watch>_*`,
  `binary_sensor.gtx2_{…}_<watch>_connected`) are **expected-absent** — the coordinator tolerates the
  short node list. Room detection only resolves Bedroom and Office / Laundry until more nodes deploy.
  (`--baseline`'s PERSISTS bucket shows which node-source ids exist today.)
- **Screen-break blobs are already in `/config/www`** (referenced as-is by `screen_break.py`):
  `gtx2_break_25030.bin`…`gtx2_break_25035.bin` (6 break dials) + `gtx2_weather.bin` (restore dial
  25023). Also present: `gtx2_watts.bin` (gauge), `gtx2_face.bin`, `minclock_25042.bin`. These ride
  the HTTPS `/local/` blobd path; no action needed this migration.
- **Holder sensors are NEW**: `sensor.gtx2_<watch>_holder` did not exist pre-migration (the staged
  gridwatts package never deployed). The integration adds them — a fresh `unknown`→node value on
  first resolve is normal.

### Step 8 — Rollback (if any smoke step fails hard)

See §Rollback below.

### Step 9 — Commit the repo

Conventional commits, **no AI co-author trailer** (repo rule). Component + dashboards + spec + docs
should already be committed on `feat/gtx2-integration-migration`; commit any deploy-time doc tweaks.

---

## Package retirement map (8 deployed → retired/)

| Package | Fate | Replaced by |
|---|---|---|
| `gtx2_bridge_control` | retire | MQTT fallback + MACs → config entry / `router.py` |
| `gtx2_command_routing` | retire | engine + wrappers → `gtx2.*` services (`router.py`) |
| `gtx2_media` | retire | event listeners + config options (`media.py`) |
| `gtx2_notify` | retire | status sensors + `push_notification` service + text entities |
| `gtx2_periodic_sync` | retire | scheduler (`scheduler.py`) |
| `gtx2_presence` | retire | sensor/binary_sensor platforms + coordinator; lights → `gtx2_lights.yaml` |
| `gtx2_push_controls` | retire | helpers → entities/options; `_send` scripts → services |
| `gtx2_screen_break` | retire | switches + `screen_break.py` |

Superseded staged (never deployed, no VM action): `gtx2_gridwatts_face`, `gtx2_weatherface_live`.
Stays staged/disabled: `gtx2_media_state` (blocked opcode).

**Retirement scope is EXACTLY these 8 package files — nothing else.** Several live `gtx2`-prefixed
entities belong to the CFW/flash effort, NOT the HA package surface. **Do NOT retire, rename, or list
them in the expected contract:**

- `input_boolean.gtx2_spare_flash_window`
- `input_number.gtx2_spare_flash_interval`
- `input_number.gtx2_spare_flash_window_secs`
- `button.gtx2_bedroom_safe_mode`
- `button.gtx2_office_safe_mode`

`contract_diff.py` protects these by construction (they are not in any platform table, and
`--baseline` reports them as PROTECTED). The Step-6 `mv` loop names files explicitly, so it never
touches an entity/helper.

---

## Rollback

Fast path — restore the packages tarball, restore the old dashboards, remove the config entry, restart:

```bash
D=$(date +%F)   # or the date the backup was taken
# 1. restore packages (this also brings back the retired originals; remove the new lights pkg first
#    so it doesn't collide with gtx2_presence's own lights automation)
ssh jp@10.0.6.108 "sudo rm -f /homeassistant/packages/gtx2_lights.yaml"
ssh jp@10.0.6.108 "sudo tar xzf /root/packages-backup-$D.tgz -C /"
# 2. restore the old dashboard + the storage card resource (/local/ entry)
ssh jp@10.0.6.108 "sudo cp -a /root/gtx2-dashboard.$D.bak /homeassistant/gtx2-dashboard.yaml" 2>/dev/null || true
ssh jp@10.0.6.108 "sudo cp -a /root/lovelace_resources.$D.bak /homeassistant/.storage/lovelace_resources" 2>/dev/null || true
# 3. remove the config entry: Settings → Devices & Services → GTX2 → ⋮ → Delete
#    (or delete the entry via the WS/REST config_entries API), then:
ssh jp@10.0.6.108 "sudo rm -rf /config/custom_components/gtx2"
# 4. check + restart (restart needed: packages came back + component removed)
curl -fsS -X POST https://ha.jphe.in:8123/api/config/core/check_config -H "Authorization: Bearer $TOKEN"
curl -fsS -X POST https://ha.jphe.in:8123/api/services/homeassistant/restart -H "Authorization: Bearer $TOKEN"
```

After rollback: verify the old `sensor.gtx2_daily_room` etc. reappear and the previous dashboard
renders. The retired originals are also preserved in `/homeassistant/packages/retired/` if the tar
restore is ever incomplete.

---

## Deploy gates (all must pass in order)

1. Backup tarball exists + non-empty (Step 1).
2. `check_config` returns OK after the component copy (Step 2).
3. Config entry created; watches have MACs (Step 3).
4. **`contract_diff.py` exits 0** — all **53 entities + 18 services** live (Step 4).
5. Stale `/local/` card storage resource deleted; new card auto-loads (Step 5b).
6. `check_config` OK after the dashboard edit (Step 5) and after retirement (Step 6).
7. All Step-7 smoke checks pass on the physical watch.
