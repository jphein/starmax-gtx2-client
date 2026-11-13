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

### Step 2 — Copy the component + restart HA (⚠️ do NOT add the integration yet)

```bash
# from repo root
rsync -a --delete ha-bridge/custom_components/gtx2/ jp@10.0.6.108:/tmp/gtx2-cc/
ssh jp@10.0.6.108 "sudo rm -rf /config/custom_components/gtx2 && sudo mv /tmp/gtx2-cc /config/custom_components/gtx2 && sudo find /config/custom_components/gtx2 -name __pycache__ -type d -prune -exec rm -rf {} +"
curl -fsS -X POST https://ha.jphe.in:8123/api/config/core/check_config -H "Authorization: Bearer $TOKEN"
curl -fsS -X POST https://ha.jphe.in:8123/api/services/homeassistant/restart -H "Authorization: Bearer $TOKEN"
```

Wait for HA to come back (`curl -fsS https://ha.jphe.in:8123/api/ -H "Authorization: Bearer $TOKEN"` returns `API running`).

> **CRITICAL ORDER — do NOT create the config entry here.** The component is now installed but has no
> config entry, so `async_setup_entry` never runs and it registers **zero** entities. This is
> deliberate. The retired packages still own the canonical `gtx2_*` entity_ids; if the entry were
> created now, HA would append `_2` to ours (`sensor.gtx2_daily_heart_rate_2`) — and retiring the
> packages later does **not** free the canonical ids (the orphaned registry entries keep the
> reservation). So we retire the packages (Step 3) and delete the orphaned registry entries (Step 4)
> **first**, then create the entry (Step 5) so it claims the freed canonical ids cleanly.
>
> **Expect a brief outage window (minutes):** from Step 3's restart until Step 5's entry creation,
> the `gtx2_*` entities don't exist, so the dashboard reads *unavailable*. This is acceptable per
> JP's deploy-live decision; rollback (below) is unchanged.

### Step 3 — Retire the 8 packages + deploy `gtx2_lights.yaml` + restart

Move the 8 retiring packages aside (do NOT delete — `.bak-migration-<date>` in a `retired/` dir), drop
in the slim lights package, and restart so the template/MQTT entities stop being provided (they become
orphaned registry entries — deleted in Step 4):

```bash
D=$(date +%F)
ssh jp@10.0.6.108 "sudo mkdir -p /homeassistant/packages/retired && for p in \
  gtx2_bridge_control gtx2_command_routing gtx2_media gtx2_notify gtx2_periodic_sync \
  gtx2_presence gtx2_push_controls gtx2_screen_break; do \
    if [ -f /homeassistant/packages/\$p.yaml ]; then \
      sudo mv /homeassistant/packages/\$p.yaml /homeassistant/packages/retired/\$p.yaml.bak-migration-$D; \
    fi; done"
# sweep any stale VM .bak files into retired/ (survey §4 #11 housekeeping)
ssh jp@10.0.6.108 "sudo find /homeassistant/packages -maxdepth 1 -name 'gtx2_*.bak*' -exec mv {} /homeassistant/packages/retired/ \;"
# deploy the lights-union package AND the compat shim (BREAK-1 — see note below)
cat ha-bridge/ha-packages/gtx2_lights.yaml  | ssh jp@10.0.6.108 "sudo tee /homeassistant/packages/gtx2_lights.yaml  > /dev/null"
cat ha-bridge/ha-packages/gtx2_compat.yaml  | ssh jp@10.0.6.108 "sudo tee /homeassistant/packages/gtx2_compat.yaml  > /dev/null"
curl -fsS -X POST https://ha.jphe.in:8123/api/config/core/check_config -H "Authorization: Bearer $TOKEN"
curl -fsS -X POST https://ha.jphe.in:8123/api/services/homeassistant/restart -H "Authorization: Bearer $TOKEN"
```

> **BREAK-1 — why `gtx2_compat.yaml` ships here (somnia consumer sweep):** the OUT-OF-SCOPE CFW
> package `gtx2_spare_flash.yaml` (deployed 18:39, survives retirement) calls
> `script.gtx2_spare_release_link` (its line 47) — a wrapper that `gtx2_command_routing.yaml`
> provided and that we just retired. Dropping it would break the CFW flash burst-release. We don't
> edit their file (lane discipline); instead `gtx2_compat.yaml` re-provides that exact `entity_id` as
> a one-line shim routed to `gtx2.release_link {watch: spare}`. Step 6's contract gate verifies the
> shim is live (`✗ SHIM MISSING` if you forget this line). Retire the shim when the CFW lane moves to
> `gtx2.release_link` directly (tracked w/ rune:1).

**Staged packages** (`gtx2_gridwatts_face`, `gtx2_weatherface_live`) never deployed → nothing to move.
`gtx2_media_state` stays staged/disabled (blocked opcode) — leave it.

The `gtx2_lights` **label** must already be applied to the follow-me light/switch entities (Settings →
Labels). Labels can't be set from YAML; if the label is new, create it and tag the entities per
`scratch/cfw/deploy/DEPLOY.md` §3.

### Step 4 — Delete the orphaned `gtx2_*` registry entries (frees the canonical ids)

After Step 3 the retired entities are gone from the running config but **still hold their entity_id
reservations** in `.storage/core.entity_registry` (state *restored / not provided*). Delete exactly
the ids the integration will re-claim — the `--baseline` **CARRIED** bucket (the 37 per-watch
aggregates + hub status sensors that existed as template/MQTT and are re-provided by the integration).
Enumerate them offline from the committed snapshot:

```bash
python ha-bridge/deploy/contract_diff.py --baseline | sed -n '/^CARRIED/,/^NEW/p' | grep '^  = ' | awk '{print $2}'
```

Delete each — scripted (preferred) or UI fallback:

- **Scripted, WebSocket API** — one `config/entity_registry/remove` per id:
  ```
  wscat -c wss://ha.jphe.in:8123/api/websocket   # auth: {"type":"auth","access_token":"'$TOKEN'"}
  #   {"id":1,"type":"config/entity_registry/remove","entity_id":"sensor.gtx2_daily_heart_rate"}
  #   … repeat for every CARRIED id …
  ```
- **UI (fallback):** Settings → Devices & Services → Entities → filter `gtx2` → for each CARRIED id
  shown as **"Restored / not provided"**, open → Delete.

> Delete ONLY the CARRIED ids. Do **not** delete the PERSISTS ids (ESPHome node-source — still live)
> or the 5 PROTECTED CFW/flash helpers. `--baseline` labels all three buckets; when in doubt, don't.

### Step 5 — Create the config entry + enter options (claims the freed canonical ids)

The integration is single-instance. Add it via **Settings → Devices & Services → Add Integration →
GTX2**, then fill the options flow:

- **watches**: `daily`, `spare`, `watch3` — enter each `name` + `mac`. **Read the MACs live** from
  the retiring helpers *before* Step 3 removed them, or from `bw`/the `.bak-migration` copies (never
  from this repo). If you didn't capture them earlier, read them from the retired package file:
  ```bash
  ssh jp@10.0.6.108 "sudo grep -hoE 'gtx2_(daily|spare|watch3)_mac' /homeassistant/packages/retired/*bridge_control* 2>/dev/null" || true
  # the MAC values live beside those helper defs in the retired bridge/push_controls packages
  ```
  Leave `watch3` MAC **empty** if it isn't in use — its entities won't be created and the dashboard
  section auto-hides.
- **nodes**: defaults from `NODE_ROOMS` (bedroom→Bedroom, kitchen→Kitchen, office→Office / Laundry,
  luna→Luna's Room, shed→Shed) — accept unless the fleet changed.
- **gridwatts**: `source_entity` `sensor.total_grid_power`, `max_w` `12000`,
  `target` (the watch that shows the gauge), `blobd_base` `http://10.0.6.129:8088`.
- **media**: `media_player`, `findphone_notify`, `findphone_speaker`, `tts_engine` — the values from
  the retired `gtx2_media` package (capture before Step 3, or read from the `.bak-migration` copy).

### Step 6 — Contract diff (GATE — zero missing, zero `_2` collisions)

```bash
HA_TOKEN=$TOKEN python ha-bridge/deploy/contract_diff.py
# watch3 disabled? that's fine — its entities report as INFO/optional, gate still passes.
# to hard-require watch3: add --require-watch3
```

The gate also **fails loud on any `*_2`-suffixed `gtx2_*` entity** in `/api/states` — the signature of
the collision Step 4 prevents (entry created before the orphans were freed). If you see a `✗ COLLISION`
line: you created the entry too early — delete the config entry, redo Step 4 (delete the orphans **and**
the `_2` dupes), then recreate the entry (Step 5) and re-run.

**Do not continue to Step 7 until this exits 0** ("contract satisfied"). Any `✗ MISSING` line means the
integration didn't claim an id the dashboard binds to — check the entry/options and restart, then re-run.

### Step 7 — Deploy dashboards + re-point the card resource

**7a — Dashboard file (YAML-mode; edit + reload, NO restart).** The live dashboard is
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

**7b — Card resource (STORAGE, not YAML).** lovelace is `mode: storage`, so the card is a storage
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

After 7a+7b, hard-refresh. Confirm every view renders and the hero-card action buttons resolve to
`gtx2.*` services (not the retired `script.gtx2_*`).

### Step 8 — Live smoke

Run each and eyeball the watch + dashboard:

1. **buzz** — `gtx2.buzz {watch: daily}` → the held watch vibrates (node route).
2. **weather push** — `gtx2.push_weather {watch: daily}` → icon parity on BOTH the node route and,
   with the watch away, the host-bridge fallback (same cond-map now). **Expected VISIBLE change vs the
   old deployed behavior:** the temperature on the frame now reads correct **°C**, not raw °F (e.g.
   76 → 24) — this is the documented unit-split fix (spec: `weather.home` is °F, the wire wants °C),
   NOT a regression. Sanity: the number should look like a plausible °C, not a °F value.
3. **presence walk** — carry a watch room→room; `sensor.gtx2_<watch>_room` follows; labeled lights union.
4. **gridwatts one-shot** — toggle `switch.gtx2_gridwatts_face` on → gauge face pushes to the target.
   **If the face doesn't appear, suspect the watch's custom-face cap, not the push path:** the
   custom-face *category* holds ~5 slots, and when it's full new face pushes are **silently
   discarded** (no error). Delete an installed custom face and retry (lucid's PR #54 dial-delete is
   the durable fix). The `push_face` service/route can be working fine while the frame never lands.
   **After the #56 reflash** the holder publishes its dial capacity and `push_face` checks it first:
   full with the gauge (25041) installed → it deletes and replaces the gauge; full without it → it
   does NOT push and `sensor.gtx2_last_result` says why (free a slot with `gtx2.delete_dial`).
   `sensor.gtx2_<watch>_dial_slots` shows the free custom-face slots (`unknown` = node not reflashed).
5. **notify** — set `text.gtx2_notify_title` / `_body`, fire `gtx2.push_notification {watch: daily}`.
6. **screen-break** — toggle `switch.gtx2_daily_screen_break` on → break sequence; off → restore.

**Live-system notes (recon 2026-07-15) — read before you panic at a walk test:**

- **Contract size**: the integration provides **61 entities (56 watch+hub + 5 node) + 20 services** (Step-6 gate proves them
  live). That is the canonical count — 13 per watch ×3 (2 binary + room/holder + 8 metrics + dial_slots, #56) + hub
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

### Step 9 — Rollback (if any smoke step fails hard)

See §Rollback below.

### Step 10 — Commit the repo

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
`--baseline` reports them as PROTECTED). The Step-3 `mv` loop names files explicitly, so it never
touches an entity/helper.

---

## Rollback

Fast path — restore the packages tarball, restore the old dashboards, remove the config entry, restart:

```bash
D=$(date +%F)   # or the date the backup was taken
# 1. restore packages (this also brings back the retired originals; remove the new lights pkg first
#    so it doesn't collide with gtx2_presence's own lights automation, and the compat shim since its
#    gtx2.release_link target disappears with the config entry — the restored command_routing wrapper
#    takes over)
ssh jp@10.0.6.108 "sudo rm -f /homeassistant/packages/gtx2_lights.yaml /homeassistant/packages/gtx2_compat.yaml"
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

> **Why rollback needs no orphan-deletion step (the reverse of Step 4):** deleting the config entry
> (step 3 above) **removes** the integration's entities from the registry — config-entry-owned
> entities are cleaned up on entry removal, freeing the canonical `gtx2_*` ids. Do this **before** the
> step-4 restart so the restored template/MQTT packages reclaim those ids cleanly (no `_2`). The
> asymmetry is exactly why the forward path (Step 4) must delete orphans by hand but rollback doesn't:
> YAML-provided entities persist as "restored" and hold their ids; config-entry entities don't.

---

## Deploy gates (all must pass in order)

1. Backup tarball exists + non-empty (Step 1).
2. `check_config` OK after the component copy; **NO config entry created yet** (Step 2).
3. 8 packages retired + `gtx2_lights.yaml` **and `gtx2_compat.yaml`** deployed; `check_config` OK (Step 3).
4. Orphaned CARRIED registry ids deleted — no `gtx2_*` aggregate shows "restored / not provided" (Step 4).
5. Config entry created; watches have MACs (Step 5).
6. **`contract_diff.py` exits 0** — all **61 entities (56 watch+hub + 5 node) + 20 services** live, **zero `_2` collisions**, **compat shim present** (Step 6).
7. Stale `/local/` card storage resource deleted; new card auto-loads (Step 7b).
8. All Step-8 smoke checks pass on the physical watch.
