# GTX2 Custom Component Full Migration — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the transitional `gtx2_*.yaml` HA package layer with a first-class `gtx2` integration (hub config entry, per-watch devices/entities, `gtx2.*` routed services), per the approved spec `docs/superpowers/specs/2026-07-15-gtx2-custom-component-design.md`.

**Architecture:** Aggregator + router hub. ESPHome stays the BLE transport; the integration state-tracks per-node entities into per-watch contract entities, routes `gtx2.*` services to the holding node with an MQTT host-bridge fallback, and runs one scheduler. Face-push triggers luna's render lane via HTTP (seam, option A default). Dashboards + card update in lockstep to `gtx2.*` services with `watch:` slugs.

**Tech Stack:** HA custom component (Python 3.12, no external requirements), plain pytest for pure logic (repo convention — tests must NOT import `homeassistant`), Lovelace YAML + vanilla-JS custom card.

**Branch:** `feat/gtx2-integration-migration` off `main`. Conventional commits, **no AI co-author trailer** (repo rule). Real MACs must NEVER appear in any tracked file.

**Authoritative sources being ported** (read them before porting — they are the spec of record for behavior):

| Behavior | Source of truth |
|---|---|
| Routing engine + action/fallback table | `scratch/cfw/deploy/gtx2_command_routing.yaml` (identical to deployed) |
| MQTT fallback payloads | `scratch/cfw/deploy/gtx2_bridge_control.yaml` + VM `gtx2_notify.yaml` |
| Presence/room/hold-last aggregation | `scratch/cfw/deploy/gtx2_presence.yaml` |
| Periodic sync + °F→°C + skip-if-unavailable | VM `/homeassistant/packages/gtx2_periodic_sync.yaml` |
| Gridwatts deadband/heartbeat + holder sensors | `scratch/cfw/deploy/gtx2_gridwatts_face.yaml` |
| Weatherface cadence + yield rule | `scratch/cfw/deploy/gtx2_weatherface_live.yaml` |
| Screen break sequences | `scratch/cfw/deploy/gtx2_screen_break.yaml` |
| Media/find-phone events | `scratch/cfw/deploy/gtx2_media.yaml` |
| Push-controls helpers (max:32 staged) | `scratch/cfw/deploy/gtx2_push_controls.yaml` |
| Chunked push glue (roam-safe) | existing `ha-bridge/custom_components/gtx2/gridface.py` |
| Dashboard/card binding contract | `~/.claude/projects/-home-jp/scratch/gtx2-ha-migration/somnia-survey.md` §2 |

**Unified constants that fix known defects (use EVERYWHERE — never re-derive):**

- Condition map (#25 table; CONFIRMED 4=fog, 6=rain; default **8**=clear, never 6):
  `{sunny:8, clear-night:8, partlycloudy:3, cloudy:3, overcast:5, fog:4, rainy:6, pouring:6, snowy:7, snowy-rainy:7, lightning:6, lightning-rainy:6, windy:9, hail:6, exceptional:8}`
- Weather temps: `weather.home` is **°F**; the wire wants **°C** → convert (fixes the wrapper/scheduler split).
- Weather unavailable → **skip push entirely** (never 0/0/0/0 — it clobbers the frame).
- Nodes: `bedroom→Bedroom, kitchen→Kitchen, office→Office / Laundry, luna→Luna's Room, shed→Shed`
  (entity prefix `gtx2_<node>`); holder = **last** matching node in list order.
- Node-only actions no-op with a warning + `last_result` update when no holder.

---

### Task 1: Branch + baseline commit of the scaffold

**Files:** none created — commits existing untracked work.

- [ ] **Step 1:** `git checkout -b feat/gtx2-integration-migration`
- [ ] **Step 2:** Remove `__pycache__` from the component dir, then commit luna-gridha's scaffold as the baseline:
```bash
cd /home/jp/Projects/smartwatch
rm -rf ha-bridge/custom_components/gtx2/__pycache__
git add ha-bridge/custom_components/gtx2
git commit -m "feat(ha): gtx2 custom-component scaffold (push_face + chunked ESPHome push glue)"
```
- [ ] **Step 3:** Run the existing suite to fix the green baseline: `cd ha-bridge && python -m pytest -q` — expect **66 passed**. Commit nothing else.

---

### Task 2: `logic.py` — pure functions + tests (TDD)

**Files:**
- Create: `ha-bridge/custom_components/gtx2/logic.py` (NO homeassistant imports — plain-pytest importable)
- Test: `ha-bridge/tests/test_gtx2cc_logic.py`
- Modify: `ha-bridge/custom_components/gtx2/const.py` (add tables; keep existing chunk consts)

- [ ] **Step 1: Write the failing tests** (`ha-bridge/tests/test_gtx2cc_logic.py`). Import via the same path trick the existing suite uses (check `tests/conftest.py`; add `custom_components` to `sys.path` there if needed so `from custom_components.gtx2 import logic` works **without** homeassistant installed):

```python
import time
from custom_components.gtx2 import logic
from custom_components.gtx2.const import COND_MAP, NODE_ROOMS

def _is_on(on_set):
    return lambda eid: eid in on_set

def test_holder_last_match_wins():
    on = {"binary_sensor.gtx2_bedroom_daily_connected",
          "binary_sensor.gtx2_shed_daily_connected"}
    assert logic.resolve_holder("daily", _is_on(on), list(NODE_ROOMS)) == "gtx2_shed"

def test_holder_none():
    assert logic.resolve_holder("daily", _is_on(set()), list(NODE_ROOMS)) is None

def test_room_for_matches_presence_yaml():
    on = {"binary_sensor.gtx2_office_spare_connected"}
    assert logic.room_for("spare", _is_on(on), NODE_ROOMS) == "Office / Laundry"
    assert logic.room_for("spare", _is_on(set()), NODE_ROOMS) == "Away"

def test_metric_source_holds_when_away():
    # room known -> holder's metric entity id; room Away -> None (caller keeps last value)
    assert (logic.metric_source("daily", "Bedroom", "heart_rate", NODE_ROOMS)
            == "sensor.gtx2_bedroom_daily_heart_rate")
    assert logic.metric_source("daily", "Away", "heart_rate", NODE_ROOMS) is None

def test_weather_frame_converts_f_to_c_and_maps_condition():
    f = logic.weather_frame(state="rainy", temp_f=76.0, hi_f=93.0, lo_f=73.0)
    assert f == {"temp_current": 24, "temp_max": 34, "temp_min": 23,
                 "condition": 6, "city": "Home"}

def test_weather_frame_default_condition_is_clear_not_rain():
    assert logic.weather_frame("some-new-state", 50, 50, 50)["condition"] == 8

def test_weather_frame_unavailable_returns_none():
    for s in ("unknown", "unavailable", "none", None):
        assert logic.weather_frame(s, 76, 93, 73) is None

def test_chunk_blob_roundtrip():
    import base64
    blob = bytes(range(256)) * 100          # 25600 bytes
    chunks = logic.chunk_blob(blob, raw_chunk=6144)
    assert [c["seq"] for c in chunks] == [0, 1, 2, 3, 4]
    assert all(c["total_len"] == len(blob) for c in chunks)
    assert b"".join(base64.b64decode(c["b64"]) for c in chunks) == blob

def test_gridwatts_deadband():
    # pushes when |Δ| >= 100 W AND >= 90 s since last push, or 120 s heartbeat elapsed
    assert logic.gridwatts_should_push(last_w=1000, new_w=1150, last_push_ts=0, now_ts=95)
    assert not logic.gridwatts_should_push(1000, 1050, 0, 95)          # inside deadband
    assert not logic.gridwatts_should_push(1000, 1300, 0, 60)          # too soon
    assert logic.gridwatts_should_push(1000, 1000, 0, 121)             # heartbeat

def test_fallback_payloads_match_bridge_contract():
    assert logic.fallback_payload("buzz", "AA:BB", {}) == \
        {"command": "find", "mac": "AA:BB", "params": {"duration": 5}}
    assert logic.fallback_payload("sync_time", "AA:BB", {}) == \
        {"command": "set-time", "mac": "AA:BB"}
    assert logic.fallback_payload("read_health", "AA:BB", {}) == \
        {"command": "sync-health", "mac": "AA:BB"}
    assert logic.fallback_payload("activate", "AA:BB", {}) == \
        {"command": "activate", "mac": "AA:BB"}
    wf = {"temp_current": 24, "temp_max": 34, "temp_min": 23, "condition": 6, "city": "Home"}
    assert logic.fallback_payload("push_weather", "AA:BB", wf) == \
        {"command": "weather", "mac": "AA:BB",
         "params": {"city": "Home", "temp": 24, "hi": 34, "lo": 23, "condition": 6}}
    assert logic.fallback_payload("stop_buzz", "AA:BB", {}) is None    # node-only
```

- [ ] **Step 2:** `cd ha-bridge && python -m pytest tests/test_gtx2cc_logic.py -q` → FAIL (no module `logic`).
- [ ] **Step 3:** Add to `const.py` (keep DOMAIN/WATCHES/RAW_CHUNK_BYTES/etc.; DELETE `HOLDER_SENSOR` — the resolver replaces it):

```python
# Node slug -> friendly room (order matters: LAST match wins, matching the deployed engine).
NODE_ROOMS: dict[str, str] = {
    "gtx2_bedroom": "Bedroom",
    "gtx2_kitchen": "Kitchen",
    "gtx2_office": "Office / Laundry",
    "gtx2_luna": "Luna's Room",
    "gtx2_shed": "Shed",
}
METRICS = ("heart_rate", "spo2", "steps", "distance", "calories",
           "link_rssi", "firmware", "active_face")
# #25 source-derived table (CONFIRMED 4=fog, 6=rain). Default COND_DEFAULT=8 (clear) — NEVER 6.
COND_MAP = {"sunny": 8, "clear-night": 8, "partlycloudy": 3, "cloudy": 3, "overcast": 5,
            "fog": 4, "rainy": 6, "pouring": 6, "snowy": 7, "snowy-rainy": 7, "lightning": 6,
            "lightning-rainy": 6, "windy": 9, "hail": 6, "exceptional": 8}
COND_DEFAULT = 8
UNAVAILABLE_STATES = ("unknown", "unavailable", "none", "", None)
MQTT_CMD_TOPIC = "gtx2/cmd"
GRIDWATTS_DEADBAND_W = 100
GRIDWATTS_MIN_INTERVAL_S = 90
GRIDWATTS_HEARTBEAT_S = 120
```

- [ ] **Step 4:** Implement `logic.py` (complete):

```python
"""Pure decision logic for the gtx2 integration — NO homeassistant imports (plain-pytest tested)."""
from __future__ import annotations

import base64
from typing import Callable, List, Optional

from .const import (COND_DEFAULT, COND_MAP, GRIDWATTS_DEADBAND_W, GRIDWATTS_HEARTBEAT_S,
                    GRIDWATTS_MIN_INTERVAL_S, NODE_ROOMS, RAW_CHUNK_BYTES, UNAVAILABLE_STATES)

IsOn = Callable[[str], bool]


def resolve_holder(watch: str, is_on: IsOn, nodes: List[str]) -> Optional[str]:
    """Node prefix currently holding `watch` (LAST match wins, per the deployed engine)."""
    holder = None
    for node in nodes:
        if is_on(f"binary_sensor.{node}_{watch}_connected"):
            holder = node
    return holder


def room_for(watch: str, is_on: IsOn, node_rooms: dict[str, str]) -> str:
    holder = resolve_holder(watch, is_on, list(node_rooms))
    return node_rooms[holder] if holder else "Away"


def metric_source(watch: str, room: str, metric: str, node_rooms: dict[str, str]) -> Optional[str]:
    """Entity id supplying `metric` for `watch`, or None when Away (caller holds last value)."""
    for node, friendly in node_rooms.items():
        if friendly == room:
            return f"sensor.{node}_{watch}_{metric}"
    return None


def weather_frame(state, temp_f, hi_f, lo_f, city: str = "Home", f_to_c: bool = True) -> Optional[dict]:
    """One frame for BOTH routes. None when the weather entity is unavailable (NEVER push 0/0/0/0)."""
    if state in UNAVAILABLE_STATES:
        return None
    conv = (lambda f: round((float(f) - 32.0) * 5.0 / 9.0)) if f_to_c else (lambda f: round(float(f)))
    return {"temp_current": conv(temp_f), "temp_max": conv(hi_f), "temp_min": conv(lo_f),
            "condition": COND_MAP.get(state, COND_DEFAULT), "city": city}


# Host-bridge fallback contract (katana bridge, MQTT gtx2/cmd). None => node-only action.
def fallback_payload(action: str, mac: str, data: dict) -> Optional[dict]:
    if action == "buzz":
        return {"command": "find", "mac": mac, "params": {"duration": int(data.get("duration", 5))}}
    if action == "sync_time":
        return {"command": "set-time", "mac": mac}
    if action == "read_health":
        return {"command": "sync-health", "mac": mac}
    if action == "activate":
        return {"command": "activate", "mac": mac}
    if action == "push_weather":
        return {"command": "weather", "mac": mac,
                "params": {"city": data["city"], "temp": data["temp_current"],
                           "hi": data["temp_max"], "lo": data["temp_min"],
                           "condition": data["condition"]}}
    if action == "push_notification":
        return {"command": "notify", "mac": mac,
                "params": {"title": data.get("title", "Notification"),
                           "body": data.get("body", ""), "footer": data.get("footer", "")}}
    return None  # stop_buzz / read_state / release_link / set_alarm / switch_dial / push_face


def chunk_blob(blob: bytes, *, raw_chunk: int = RAW_CHUNK_BYTES) -> List[dict]:
    total = len(blob)
    return [{"seq": seq, "total_len": total,
             "b64": base64.b64encode(blob[off:off + raw_chunk]).decode("ascii")}
            for seq, off in enumerate(range(0, total, raw_chunk))]


def gridwatts_should_push(last_w: float, new_w: float, last_push_ts: float, now_ts: float) -> bool:
    elapsed = now_ts - last_push_ts
    if elapsed >= GRIDWATTS_HEARTBEAT_S:
        return True
    return abs(new_w - last_w) >= GRIDWATTS_DEADBAND_W and elapsed >= GRIDWATTS_MIN_INTERVAL_S
```

- [ ] **Step 5:** Run: `python -m pytest tests/test_gtx2cc_logic.py -q` → all PASS. Then the full suite (`python -m pytest -q`) → 66 + new, 0 failures.
- [ ] **Step 6:** Commit: `git add … && git commit -m "feat(gtx2-cc): pure decision logic (holder/room/weather/fallback/deadband) + tests"`

---

### Task 3: coordinator — per-watch aggregation with hold-last

**Files:**
- Create: `ha-bridge/custom_components/gtx2/coordinator.py`
- Test: extend `ha-bridge/tests/test_gtx2cc_logic.py` only if you extract more pure helpers; the coordinator itself is thin HA glue (not unit-tested — verified live at deploy).

The coordinator (name it `Gtx2Hub`) is a plain class (not DataUpdateCoordinator — it's push-driven):

```python
"""Gtx2Hub — state-tracking aggregator. Holds per-watch derived state; notifies entity listeners."""
from __future__ import annotations

import logging
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event

from . import logic
from .const import METRICS, NODE_ROOMS

_LOGGER = logging.getLogger(__name__)


class Gtx2Hub:
    def __init__(self, hass: HomeAssistant, watches: dict[str, dict], nodes: dict[str, str]) -> None:
        self.hass = hass
        self.watches = watches            # slug -> {"name":…, "mac":…}
        self.node_rooms = nodes           # node prefix -> friendly room
        # derived state: {watch: {"room":…, "present":bool, "holder":str|None, metrics:{m:val}}}
        self.data: dict[str, dict] = {
            w: {"room": "Away", "present": False, "holder": None,
                "metrics": {m: None for m in METRICS}} for w in watches}
        self.last_result: str = "idle"
        self._listeners: list = []

    def _is_on(self, entity_id: str) -> bool:
        st = self.hass.states.get(entity_id)
        return st is not None and st.state == "on"

    async def async_start(self) -> None:
        tracked = [f"binary_sensor.{n}_{w}_connected"
                   for n in self.node_rooms for w in self.watches]
        tracked += [f"sensor.{n}_{w}_{m}"
                    for n in self.node_rooms for w in self.watches for m in METRICS]
        async_track_state_change_event(self.hass, tracked, self._on_change)
        self._recompute_all()

    @callback
    def _on_change(self, _event) -> None:
        self._recompute_all()
        for cb in self._listeners:
            cb()

    def _recompute_all(self) -> None:
        for w in self.watches:
            d = self.data[w]
            d["holder"] = logic.resolve_holder(w, self._is_on, list(self.node_rooms))
            d["room"] = logic.room_for(w, self._is_on, self.node_rooms)
            d["present"] = d["holder"] is not None
            for m in METRICS:
                src = logic.metric_source(w, d["room"], m, self.node_rooms)
                if src:
                    st = self.hass.states.get(src)
                    if st and st.state not in ("unknown", "unavailable"):
                        d["metrics"][m] = st.state
                # else: HOLD last value (do not overwrite) — the presence-package contract

    def set_last_result(self, text: str) -> None:
        self.last_result = text
        for cb in self._listeners:
            cb()

    @callback
    def add_listener(self, cb) -> None:
        self._listeners.append(cb)
```

- [ ] **Step 1:** Implement as above; `python -m py_compile custom_components/gtx2/coordinator.py`.
- [ ] **Step 2:** Full suite still green; commit `feat(gtx2-cc): Gtx2Hub aggregation coordinator (hold-last, single holder resolver)`.

---

### Task 4: entity platforms — binary_sensor, sensor (contract names)

**Files:**
- Create: `ha-bridge/custom_components/gtx2/entity.py`, `binary_sensor.py`, `sensor.py`

`entity.py` — shared base pinning EXACT entity ids (the dashboard contract). Key detail: set `self.entity_id` explicitly (e.g. `"sensor.gtx2_daily_heart_rate"`) so the registry cannot area-prefix or dedupe-suffix them, and `_attr_unique_id = f"gtx2_{watch}_{key}"` (matches the old template unique_ids, so registry customizations carry over):

```python
from homeassistant.helpers.entity import DeviceInfo, Entity
from .const import DOMAIN


class Gtx2Entity(Entity):
    _attr_should_poll = False

    def __init__(self, hub, watch: str | None, key: str, name: str, platform: str) -> None:
        self._hub = hub
        self._watch = watch
        self._key = key
        slug = f"gtx2_{watch}_{key}" if watch else f"gtx2_{key}"
        self._attr_unique_id = slug
        self.entity_id = f"{platform}.{slug}"
        self._attr_name = name
        ident = f"watch_{watch}" if watch else "hub"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, ident)},
            name=f"GTX2 {hub.watches[watch]['name']}" if watch else "GTX2 Hub",
            manufacturer="Starmax", model="GTX2")

    async def async_added_to_hass(self) -> None:
        self._hub.add_listener(self.async_write_ha_state)
```

`sensor.py`: per watch — `room` + the 8 METRICS (units/icons copied from `gtx2_presence.yaml`: heart_rate bpm/mdi:heart-pulse, spo2 %/mdi:lungs, steps mdi:shoe-print, distance mdi:map-marker-distance, calories kcal/mdi:fire, link_rssi dBm/mdi:wifi, firmware mdi:chip — name it "… Firmware build", active_face mdi:watch-variant) + `holder` (mdi:access-point); hub — `detected_watches`, `last_result` (MQTT-fed, see Task 6). Value = `hub.data[watch]["metrics"][key]` (or room/holder).

`binary_sensor.py`: per watch — `connected` (device_class connectivity) and `present` (device_class presence), both = `hub.data[watch]["present"]` (both names REQUIRED — permanent aliases); hub — `any_present` (OR over watches), `bridge_online` (MQTT, Task 6).

- [ ] **Step 1:** Implement both platforms table-driven off `METRICS` — no per-metric copy-paste.
- [ ] **Step 2:** `py_compile` all; suite green; commit `feat(gtx2-cc): binary_sensor + sensor platforms (stable contract ids)`.

---

### Task 5: switch / text / select / number / time platforms (Push-view + feature toggles)

**Files:** Create `switch.py`, `text.py`, `select.py`, `number.py`, `time.py` (all use `Gtx2Entity`).

| Entity | Replaces | Notes |
|---|---|---|
| `switch.gtx2_<w>_screen_break` ×3 | `input_boolean.gtx2_<w>_screen_break` | turn_on → screen_break.run(watch); turn_off → cancel+restore |
| `switch.gtx2_gridwatts_face` | `input_boolean.gtx2_gridwatts_face` | gates gridwatts pushes |
| `switch.gtx2_weatherface_live` | `input_boolean.gtx2_weatherface_live` | gates /30 weather face |
| `text.gtx2_notify_title` (max 40), `text.gtx2_notify_body` (max 120) | `input_text.gtx2_notify_*` | card notify source |
| `text.gtx2_push_text` (max **32**) | `input_text.gtx2_push_text` | the staged calibration |
| `select.gtx2_push_target` (daily/spare/watch3) | `input_select.gtx2_push_target` | |
| `select.gtx2_dial` ("Test (25022)"/"Weather (25023)") | `input_select.gtx2_dial` | |
| `number.gtx2_alarm_index` (0–2) | `input_number.gtx2_alarm_index` | |
| `switch.gtx2_alarm_enabled` | `input_boolean.gtx2_alarm_enabled` | |
| `time.gtx2_alarm_time` | `input_datetime.gtx2_alarm_time` | |

State persists via `RestoreEntity` (all of these are user-set values — restore on restart).

- [ ] **Step 1:** Implement; entity ids pinned exactly as the table (same `entity_id`-pinning as Task 4).
- [ ] **Step 2:** `py_compile`; suite green; commit `feat(gtx2-cc): switch/text/select/number/time platforms (push-view + feature gates)`.

---### Task 6: router + services + MQTT status + `__init__` wiring

**Files:**
- Create: `ha-bridge/custom_components/gtx2/router.py`
- Modify: `__init__.py` (rewrite), `services.yaml` (rewrite), `strings.json`, `manifest.json`

`router.py` core (complete — the engine port):

```python
"""Route gtx2.* service calls: holding node first, MQTT host-bridge fallback second."""
from __future__ import annotations

import logging
import json
from homeassistant.components import mqtt
from homeassistant.core import HomeAssistant

from . import logic
from .const import MQTT_CMD_TOPIC

_LOGGER = logging.getLogger(__name__)

# action -> node ESPHome service suffix (engine parity: sync_time -> set_time on the node)
NODE_SUFFIX = {"buzz": "buzz", "stop_buzz": "stop_buzz", "sync_time": "set_time",
               "read_health": "read_health", "read_state": "read_state",
               "release_link": "release_link", "push_weather": "push_weather",
               "activate": "activate", "set_alarm": "set_alarm",
               "switch_dial": "switch_dial", "push_face": "push_face"}


async def route(hass: HomeAssistant, hub, watch: str, action: str, node_data: dict | None = None,
                fb_data: dict | None = None) -> bool:
    holder = hub.data[watch]["holder"]
    if holder:
        service = f"{holder}_{watch}_{NODE_SUFFIX[action]}"
        await hass.services.async_call("esphome", service, node_data or {}, blocking=True)
        hub.set_last_result(f"{action}: ok via {holder}")
        return True
    mac = hub.watches[watch].get("mac", "")
    payload = logic.fallback_payload(action, mac, fb_data if fb_data is not None else (node_data or {}))
    if payload and mac:
        await mqtt.async_publish(hass, MQTT_CMD_TOPIC, json.dumps(payload))
        hub.set_last_result(f"{action}: sent via host-bridge")
        return True
    _LOGGER.warning("gtx2 no route for %s %s: no online node holds the watch and no fallback", watch, action)
    hub.set_last_result(f"{action}: no route")
    return False
```

`__init__.py` (rewrite): build `Gtx2Hub` from the entry options, `await hub.async_start()`, forward platforms `[binary_sensor, sensor, switch, text, select, number, time]`, register services, MQTT-subscribe status topics, start the scheduler (Task 8), init frontend (Task 10):

- Services registered with `vol.Schema` (all require `watch: vol.In(hub.watches)`): the 14 from the spec. Handlers:
  - simple routed: `buzz(duration=5)`, `stop_buzz`, `sync_time`, `read_health`, `read_state`, `release_link`, `activate`, `set_alarm(index,hour,minute,enabled)`, `switch_dial(dial_id)` → `router.route(...)` with the node_data shapes from `gtx2_command_routing.yaml` (e.g. set_alarm `{index,hour,minute,enabled}`).
  - `push_weather` → fetch `weather.home` state + `weather.get_forecasts` (daily) exactly like `gtx2_periodic_sync.yaml`, `frame = logic.weather_frame(...)`; if None → warn + skip (no push); else route with node_data=frame, fb_data=frame.
  - `push_text_label(text)` → push_weather node_data with `city=text[:32]`, `condition=8`, temps = current (parity with the wrapper).
  - `push_text(text)` → route push_face with `{dial_id:25040, url: f"{blobd_base}/face.bin?title={quote(text)}"}` (GATED — keep behavior).
  - `push_notification(title,body,footer)` → **host-bridge only** (render on katana): publish `logic.fallback_payload("push_notification", mac, data)` (footer default = now HH:MM).
  - `push_face(watts, dial_id=25041, max_w=12000)` → Task 7 seam.
- MQTT status subscriptions (port of `gtx2_notify.yaml`): `gtx2/bridge/availability` (online/offline → bridge_online), `gtx2/registry` (json `count` → detected_watches), `gtx2/result` (json → `f"{command}: ok"` / `f"{command}: ERR {error}"` → last_result).
- `manifest.json`: `"dependencies": ["esphome", "mqtt"]`, `"requirements": ["pillow>=10", "lz4>=4"]`
  (REVISED per rune:1 — the render is vendored in-component, see Task 7), bump `"version": "0.2.0"`.
- `services.yaml`/`strings.json`: entry per service, `watch` selector `[daily, spare, watch3]`; keep [INFERRED] wording on set_alarm/switch_dial.

- [ ] **Step 1:** Implement router.py; extend `test_gtx2cc_logic.py` with a NODE_SUFFIX parity test (`sync_time→set_time` etc. — table copied above) → run → green.
- [ ] **Step 2:** Rewrite `__init__.py` + services.yaml + strings.json + manifest.json. `py_compile` everything.
- [ ] **Step 3:** Suite green; commit `feat(gtx2-cc): gtx2.* routed services + MQTT fallback/status (engine parity)`.

---

### Task 7: face-push — vendored render + /local/ stage + node url-push (REVISED per rune:1, 2026-07-15 evening)

**Superseded:** the blobd-fetch + chunked-stream design. The chunked D-plane install is the unsolved
barrier (project memory: don't chase). PROVEN path = node's url-based `push_face` fetching a
**<8 KB** face from HA `/local/` (bigger faces OOM the C3 on the TLS fetch).

**Files:**
- Create: `ha-bridge/custom_components/gtx2/render.py` — VENDOR of luna's static renderer.
  Canonical source (READ-ONLY, do not edit): `ha-bridge/gtx2_bridge/faces.py` in the MAIN working
  tree `/home/jp/Projects/smartwatch/ha-bridge/gtx2_bridge/faces.py` (her addition is uncommitted
  there — vendor from that file's current content). Locked signature:
  `build_grid_static_blob(watts: float, *, max_w: int = 12000, name: str = "GRIDWATTS",
  preview_size: int = 48) -> bytes`. Vendor the STATIC subset only: `render_grid_static`,
  `_hard_text`, `_fmt_watts`, the `_GRID_*` consts it uses, and the `image_to_blob` container-pack
  path with its dialface/dialtranscode/dialfmt dependencies (trace the actual imports — the static
  face needs NO clock/pointer/arc/array/widget branches). Self-contained: pillow + lz4 + stdlib only.
- Create: `ha-bridge/custom_components/gtx2/facepush.py`:

```python
"""Face push: vendored render -> stage to /config/www -> node url-based push_face (PROVEN path)."""
from __future__ import annotations

import logging
from functools import partial
from homeassistant.core import HomeAssistant

from . import router
from .render import build_grid_static_blob

_LOGGER = logging.getLogger(__name__)
STAGE_PATH = "/config/www/gtx2_gridwatts.bin"
LOCAL_URL_PATH = "/local/gtx2_gridwatts.bin"


async def push_face(hass: HomeAssistant, hub, watch: str, watts: int, dial_id: int,
                    max_w: int, www_url_base: str) -> None:
    blob = await hass.async_add_executor_job(
        partial(build_grid_static_blob, float(watts), max_w=int(max_w)))
    if len(blob) > 8192:
        hub.set_last_result(f"push_face: blob {len(blob)}B exceeds the 8KB node-safe ceiling — not pushed")
        return
    def _stage() -> None:
        with open(STAGE_PATH, "wb") as fh:
            fh.write(blob)
    await hass.async_add_executor_job(_stage)
    ok = await router.route(hass, hub, watch, "push_face",
                            {"dial_id": int(dial_id), "url": f"{www_url_base}{LOCAL_URL_PATH}"})
    if ok:
        hub.set_last_result(f"push_face: {len(blob)}B staged + pushed to {watch}")
```

- Delete: `ha-bridge/custom_components/gtx2/gridface.py` (chunk glue superseded; `logic.chunk_blob`
  + its tests STAY as a reserved utility for the D-plane lane — add a docstring note there).
- Test: extend `test_gtx2cc_logic.py` with a byte-parity test
  `render.build_grid_static_blob(w) == gtx2_bridge.faces.build_grid_static_blob(w)` over
  `w ∈ {0, 14, 900, 1158, 11999, 12800}` — decorated
  `@pytest.mark.skipif(not hasattr(faces, "build_grid_static_blob"), ...)` (activates once luna's
  faces.py commit merges; no frozen-clock control needed — the static face bakes no datetime).
  Plus a size test: every rendered blob `<= 8192` bytes (skipif guarded the same way — it needs the
  canonical renderer's fonts to be meaningful, and the vendored copy renders standalone: assert on
  the VENDORED output unconditionally).
- Config option `www_url_base` (default `https://10.0.8.111:8123` — the VLAN8 leg the nodes reach)
  replaces `blobd_base`; manifest gets `"requirements": ["pillow>=10", "lz4>=4"]` back (update the
  Task 6 manifest step accordingly when you get there — deps stay `["esphome", "mqtt"]`).

- [ ] **Step 1:** Vendor render.py; write the parity/size tests; run → green (parity may skip).
- [ ] **Step 2:** Implement facepush.py; delete gridface.py; grep for `gridface`/`blobd_base` stragglers.
- [ ] **Step 3:** Suite green; commit `feat(gtx2-cc): vendored static render + /local/ stage + node url push (proven path)`.

---

### Task 8: scheduler — periodic sync + weatherface + gridwatts (one coordinator)

**Files:** Create `ha-bridge/custom_components/gtx2/scheduler.py`; wire in `__init__.py`.

Port rules (sources: `gtx2_periodic_sync.yaml`, `gtx2_weatherface_live.yaml`, `gtx2_gridwatts_face.yaml`):
- `async_track_time_interval(hass, _tick, timedelta(minutes=30))`: call sync_time for **every configured watch incl. watch3**; build ONE `logic.weather_frame` and push_weather to every watch whose `present` is True. Skip entirely when frame is None. Weather-face refresh is the same push — gate on `switch.gtx2_weatherface_live` being on, and **yield** (skip weather push) when `switch.gtx2_gridwatts_face` is on (gridwatts owns the screen).
- Gridwatts: `async_track_state_change_event` on the configured grid sensor + 2-min `async_track_time_interval` heartbeat; when `switch.gtx2_gridwatts_face` on and `logic.gridwatts_should_push(...)` → `facepush.push_face(...)` at the configured target watch; store last_w/last_push_ts on the hub.
- NO homeassistant-start trigger (deliberately removed upstream — reload spam clobbered calibration; keep it removed).

- [ ] **Step 1:** Implement; `py_compile`; suite green.
- [ ] **Step 2:** Commit `feat(gtx2-cc): unified scheduler (30m sync, weatherface yield rule, gridwatts deadband)`.

---

### Task 9: media events + screen break

**Files:** Create `ha-bridge/custom_components/gtx2/media.py`, `screen_break.py`; wire in `__init__.py`.

`media.py` — port of `gtx2_media.yaml`: `hass.bus.async_listen("esphome.gtx2_input", handler)`;
`data.input` ∈ `music.play_pause|music.next|music.prev` → `media_player.media_play_pause|media_next_track|media_previous_track` on the configured player (skip when option empty/unavailable); `input == "find_phone"` → (a) notify service call (title "Find my phone", message "GTX2 watch: find-phone tapped", data `{ttl:0, priority:high, channel:alarm_stream}`), (b) `tts.speak` ("Find my phone. Find my phone.") on configured engine+speaker. All four targets come from the config entry options (Task 10).

`screen_break.py` — port of `scratch/cfw/deploy/gtx2_screen_break.yaml` (READ IT — it is the behavior spec): the run sequence (break-face push via the node's url-based `push_face` ESPHome service serving the pre-rendered `/config/www` dials 25030–25035, buzz cues, the 5-minute cadence) and the restore sequence (weather face 25023 + weather re-push). Preserve the manual-cancel semantics: turning the switch off mid-break cancels the pending timer (`asyncio.Task.cancel()` replaces the parent_id guard) and runs restore.

- [ ] **Step 1:** Implement both; `py_compile`; suite green.
- [ ] **Step 2:** Commit `feat(gtx2-cc): media/find-phone event listeners + screen-break port`.

---

### Task 10: config flow + options + frontend resource

**Files:** Rewrite `config_flow.py`; create `frontend.py`; update `strings.json`.

- Config flow: keep single-instance guard. Step `user` → create entry with defaults. `OptionsFlow` with menu steps:
  - `watches`: for each of daily/spare/watch3 — `name` (str), `mac` (str, may be empty = watch disabled). watch3 with empty MAC → its entities aren't created (dashboard section auto-hides on the missing entity).
  - `nodes`: multi-line list (defaults from `NODE_ROOMS`).
  - `gridwatts`: `source_entity` (selector entity, default `sensor.total_grid_power`), `max_w` (default 12000), `target` (watch select), `blobd_base` (str, default `http://10.0.6.129:8088`).
  - `media`: `media_player`, `findphone_notify`, `findphone_speaker`, `tts_engine` (entity/text selectors, all optional).
- On options update: reload the entry (`entry.async_on_unload(entry.add_update_listener(...))`).
- `frontend.py`: register `/gtx2-static/gtx2-watch-card.js` via `hass.http.register_static_path` pointing at the integration dir's bundled copy of the card, and add the Lovelace resource programmatically if absent (guard: only when lovelace is in storage mode; log-and-skip otherwise). Bundle: copy `ha-bridge/dashboard/gtx2-watch-card.js` into the component dir at build time is WRONG (two sources of truth) — instead serve the file from a new canonical location `ha-bridge/custom_components/gtx2/www/gtx2-watch-card.js` and make `ha-bridge/dashboard/` reference it in DEPLOY notes; the dashboard repo copy becomes a symlink-free pointer (README note), deleting the old copy in Task 11.

- [ ] **Step 1:** Implement; `py_compile`; suite green.
- [ ] **Step 2:** Commit `feat(gtx2-cc): hub config/options flow + served watch-card resource`.

---

### Task 11: dashboards + card lockstep swap

**Files:**
- Modify: `ha-bridge/dashboard/gtx2-dashboard.yaml`, `gtx2-dashboard-core.yaml`
- Move+modify: `ha-bridge/dashboard/gtx2-watch-card.js` → `ha-bridge/custom_components/gtx2/www/gtx2-watch-card.js`
- Test: `ha-bridge/tests/test_gtx2cc_contract.py`

Card changes (`gtx2-watch-card.js`):
- Config: replace `mac_entity` with `watch: daily` (string). Delete `_invoke`'s mac resolution; new body:

```javascript
_invoke(action) {
  if (!this._hass || !action || !action.service) return;
  const [domain, service] = action.service.split(".");
  const data = { ...(action.data || {}) };
  if (domain === "gtx2") data.watch = this._config.watch;     // the integration owns MAC lookup
  if (action.kind === "notify") {
    if (this._live(this._config.notify_title_entity)) data.title = this._s(this._config.notify_title_entity);
    if (this._live(this._config.notify_body_entity)) data.body = this._s(this._config.notify_body_entity);
  }
  if (domain === "button") this._hass.callService("button", "press", { entity_id: action.service });
  else this._hass.callService(domain, service, data);
}
```

- Defaults: `notify_title_entity: "text.gtx2_notify_title"`, `notify_body_entity: "text.gtx2_notify_body"`.
- Action availability: `this._has(a.service)` guards on an entity existing — `gtx2.buzz` is a service, not an entity. Replace the disabled-check for `gtx2.*` with `!!(this._hass.services.gtx2 && this._hass.services.gtx2[service])`.
- `getStubConfig`: `watch: "spare"`, actions `[{label:"Find", service:"gtx2.buzz"}, {label:"Sync", service:"gtx2.read_health"}]`.
- Version log line: bump to `three-watch gtx2.*`.

Dashboard YAML changes (BOTH files, all three watch sections):
- Hero card: drop `mac_entity`, add `watch: daily|spare|watch3`; actions →
  `[{Activate → gtx2.activate}, {Find → gtx2.buzz}, {Notify → gtx2.push_notification, kind: notify}, {Set time → gtx2.sync_time}, {Weather → gtx2.push_weather}, {Read health → gtx2.read_health}]`.
- Notification composer entities → `text.gtx2_notify_title` / `text.gtx2_notify_body`.
- Media & Find tap_actions → keep working: they called `script.gtx2_media_*` — those scripts retire; repoint to `media_player.media_play_pause` etc? NO — the configured player is an option the YAML can't read. Add tiny services `gtx2.media_play_pause / media_next / media_prev / find_my_phone` (no args, call into `media.py` handlers) in Task 9 and bind the buttons to them. (Add these 4 to Task 9's registration + services.yaml.)
- Media/find/media-target `input_text` rows → replace with a markdown note "configured in the GTX2 integration options" (helpers retire).
- Push view rows → `select.gtx2_push_target`, `text.gtx2_push_text`, `time.gtx2_alarm_time`, `number.gtx2_alarm_index`, `switch.gtx2_alarm_enabled`, `select.gtx2_dial`; the `_send` buttons → `gtx2.push_text` / `gtx2.push_text_label` / `gtx2.set_alarm` / `gtx2.switch_dial` with `watch: {{ … }}`— Lovelace can't template: bind `_send` buttons to 4 tiny dispatch services `gtx2.push_text_send` etc.? NO — simpler: those buttons call `gtx2.push_text` (etc.) with **no watch field**, and the service schema defaults `watch` to the current `select.gtx2_push_target` state (add `vol.Optional("watch")` + resolve-from-select in the handlers of push_text/push_text_label/set_alarm/switch_dial). Document in services.yaml.
- watch3 section visibility: `entity: binary_sensor.gtx2_watch3_connected`, `state_not: unavailable` (replaces the MAC-helper gate).
- Update BOTH header comment blocks to the new contract (entity/service lists).

`test_gtx2cc_contract.py` (failing first): parse both dashboard YAMLs; collect every `gtx2`-prefixed entity_id + every `gtx2.*`/`script.gtx2*` service reference; assert (a) NO `script.gtx2_*` or `input_text.gtx2_*` references remain, (b) every referenced `gtx2_*` entity id is in the integration's generated contract set (build it from const tables: watches × metrics + the platform tables above), (c) every `gtx2.*` service referenced is in the registered-services list (export a `ALL_SERVICES` tuple from const.py; test imports it).

- [ ] **Step 1:** Write `test_gtx2cc_contract.py` → run → FAIL (dashboards still reference scripts).
- [ ] **Step 2:** Apply card + dashboard edits; move the card file; add the 4 media services + watch-default-from-select to the handlers.
- [ ] **Step 3:** `python -m pytest -q` → all green.
- [ ] **Step 4:** Commit `feat(ha-dashboard): dashboards+card on gtx2.* services (watch slugs, no MAC helpers)`.

---

### Task 12: lights package, contract-diff tool, migration runbook

**Files:**
- Create: `ha-bridge/ha-packages/gtx2_lights.yaml` — ONLY the `gtx2_presence_lights_union` automation, verbatim from `gtx2_presence.yaml` lines 374-428 (triggers on the same `sensor.gtx2_*_room` ids the integration now provides — zero changes needed).
- Create: `ha-bridge/deploy/contract_diff.py` — stdlib+requests script: reads the contract set (imports the same const tables via `sys.path`), hits `https://ha.jphe.in:8123/api/states` + `/api/services` with `HA_TOKEN` env var, prints MISSING entities/services and exits non-zero if any. This is deploy gate #4.
- Create: `ha-bridge/deploy/MIGRATION.md` — the spec's deploy sequence §Deploy plan verbatim as a checklist, with the exact ssh/curl commands (pattern from `scratch/cfw/deploy/DEPLOY.md` §2), the retirement list (8 packages → `.bak-migration-<date>` suffix moved to `/homeassistant/packages/retired/`), and the rollback recipe.

- [ ] **Step 1:** Write all three; run `python ha-bridge/deploy/contract_diff.py --offline-selftest` (add a flag that just prints the contract set — sanity: ~90 entities, 18 services).
- [ ] **Step 2:** Suite green; commit `feat(ha): lights-union package, contract-diff deploy gate, migration runbook`.

---

### Task 13: final review pass + PR

- [ ] **Step 1:** `python -m pytest -q` (full ha-bridge suite) — everything green.
- [ ] **Step 2:** `grep -rn "input_text.gtx2\|script.gtx2_" ha-bridge/custom_components ha-bridge/dashboard` → zero hits (except MIGRATION.md's retirement notes).
- [ ] **Step 3:** Secrets/PII scan: `grep -rniE '([0-9a-f]{2}:){5}[0-9a-f]{2}' ha-bridge/ docs/` → zero real MACs.
- [ ] **Step 4:** Push branch, open PR titled `feat(ha): gtx2 custom component — full YAML-package migration (#33/#35 successor)`, body links the spec + survey summary.

**Deploy (after PR review) is executed by the orchestrator with JP, per `ha-bridge/deploy/MIGRATION.md` — NOT by a worker agent** (house rule: agents don't deploy to HA).

---

## Self-review notes (already applied)

- Spec coverage: every spec section maps to a task (entities→3-5, services/router→6, seam→7, coordinator→8, media/screen-break→9, config/frontend→10, dashboards→11, lights/tooling/runbook→12, deploy→post-PR).
- The `push_weather` on-demand path and scheduler share `logic.weather_frame` — the °F/°C and cond-map defects can't re-diverge.
- Type consistency: `hub.data[watch]["holder"]` is the single holder source consumed by router.py, facepush.py, sensor.py.
- Placeholders: screen_break/gridwatts port by reading their YAML source (paths pinned in the table) — deliberate for verbatim-port fidelity, with behavior invariants stated inline.
