#!/usr/bin/env python3
"""GTX2 integration contract-diff — deploy gate #4.

Compares the `gtx2` integration's expected entity/service contract against a LIVE Home Assistant
instance (`/api/states` + `/api/services`). Prints every MISSING entity/service and exits non-zero
if any required one is absent. Run it AFTER creating the config entry and BEFORE swapping the
dashboards (migration plan / spec §Deploy plan step 4) — the dashboards bind to these ids, so a
gap here means a broken dashboard.

Contract source of truth: the integration's own const tables, imported when present
(`WATCHES`, `METRICS`, `ALL_SERVICES`). Until `custom_components/gtx2/const.py` exports them, the
approved 2026-07-15 migration plan (Tasks 4/5/6/11) is used as a verbatim fallback so this gate
runs standalone — including from a workstation (katana) with no `homeassistant` installed. const.py
is loaded by FILE PATH (not `import custom_components.gtx2.const`) precisely so the package
`__init__`, which imports homeassistant, is never executed here.

Usage:
  HA_TOKEN=$(bw get password ha-llat) python contract_diff.py            # live gate
                                      python contract_diff.py --offline-selftest
  HA_TOKEN=... python contract_diff.py --base https://ha.jphe.in:8123 --require-watch3

TLS is always verified (the homelab HA has a valid cert — mirrors the DEPLOY.md curl calls, which
carry no `-k`). If you ever hit a cert error, fix the trust store / cert, don't bypass it.

Exit codes: 0 = every required entity + service present · 1 = something required is missing ·
2 = usage / network / auth error.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
HA_BRIDGE = os.path.dirname(HERE)
CONST_PATH = os.path.join(HA_BRIDGE, "custom_components", "gtx2", "const.py")

DEFAULT_BASE = "https://ha.jphe.in:8123"
DOMAIN = "gtx2"

# --- Plan fallback (approved 2026-07-15 migration plan, Tasks 4/5/6/11) --------------------------
# Used verbatim ONLY until const.py exports the real tables, then this script imports THOSE. Keep
# in lockstep with the plan if the contract ever changes.
FALLBACK_WATCHES = ("daily", "spare", "watch3")
FALLBACK_METRICS = ("heart_rate", "spo2", "steps", "distance", "calories",
                    "link_rssi", "firmware", "active_face")
FALLBACK_SERVICES = (
    # routed services (plan Task 6 + #56 delete_dial) — 15
    "buzz", "stop_buzz", "sync_time", "read_health", "read_state", "release_link",
    "activate", "set_alarm", "switch_dial", "delete_dial", "push_weather", "push_text_label",
    "push_text", "push_notification", "push_face",
    # media / find-phone dispatch services (plan Task 9 + 11) — 4
    "media_play_pause", "media_next", "media_prev", "find_my_phone",
)
# Per-node online entities (options-driven, OPEN set) — the 5 defaults. NEW in the migration (no
# pre-migration equivalent). Optional at the gate: only configured/live nodes appear (recon: 2 live).
FALLBACK_NODE_ENTITY_IDS = (
    "binary_sensor.gtx2_node_bedroom_online",
    "binary_sensor.gtx2_node_kitchen_online",
    "binary_sensor.gtx2_node_office_online",
    "binary_sensor.gtx2_node_luna_online",
    "binary_sensor.gtx2_node_shed_online",
)

# daily + spare are always configured. watch3 is optional: an empty MAC disables it, so its
# entities are intentionally absent and the dashboard section auto-hides. Missing watch3 entities
# are therefore reported as INFO and do NOT fail the gate — unless --require-watch3 is passed.
ALWAYS_ON_WATCHES = ("daily", "spare")

# Live gtx2-prefixed helpers that belong to the CFW/flash effort, NOT the HA package surface. They
# must NOT be retired and must NEVER appear in the expected contract (survey deploy-prereqs §3).
OUT_OF_SCOPE_HELPERS = (
    "input_boolean.gtx2_spare_flash_window",
    "input_number.gtx2_spare_flash_interval",
    "input_number.gtx2_spare_flash_window_secs",
    "button.gtx2_bedroom_safe_mode",
    "button.gtx2_office_safe_mode",
)

# Retired command_routing wrapper scripts we deliberately KEEP alive via a compat shim
# (ha-packages/gtx2_compat.yaml) because an OUT-OF-SCOPE package still calls them. These are NOT
# leftovers — the post-deploy gate EXPECTS them alive. Retire the shim when the caller migrates to
# the gtx2.* service directly. BREAK-1: gtx2_spare_flash.yaml (CFW lane) → script.gtx2_spare_release_link.
SHIMMED_REFS = (
    "script.gtx2_spare_release_link",
)

# Pre-migration entity snapshot (188 live *gtx2* ids) committed beside this tool so the "what
# retires" diff is reproducible from the repo. Override with --baseline PATH.
DEFAULT_BASELINE = os.path.join(HERE, "pre-migration-baseline.txt")

# NOTE ON COUNT: this is the 56-entity contract (53 + one #56 dial_slots sensor per watch) the *integration provides* and the dashboards
# *bind to* (per-watch aggregates + hub controls). It deliberately does NOT include the per-node
# ESPHome source entities the coordinator consumes (binary_sensor.gtx2_<node>_<watch>_connected,
# sensor.gtx2_<node>_<watch>_<metric>) — those are inputs, not the contract the dashboard reads.
# It also EXCLUDES the OUT_OF_SCOPE_HELPERS above by construction (they are not in any platform table).


def load_const():
    """Load const.py by file path, bypassing the homeassistant-importing package __init__."""
    if not os.path.exists(CONST_PATH):
        return None
    try:
        spec = importlib.util.spec_from_file_location("_gtx2_const", CONST_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        return mod
    except Exception as err:  # noqa: BLE001 — the gate must never crash on an import hiccup
        print(f"[warn] could not load const.py ({err}); using plan-fallback contract",
              file=sys.stderr)
        return None


def resolve_contract():
    """Return (watches, metrics, services, node_entities, source) — real const tables if available."""
    const = load_const()
    if const is not None:
        watches = tuple(getattr(const, "WATCHES", None) or FALLBACK_WATCHES)
        metrics = tuple(getattr(const, "METRICS", None) or FALLBACK_METRICS)
        services = tuple(getattr(const, "ALL_SERVICES", None) or FALLBACK_SERVICES)
        nodes = tuple(getattr(const, "NODE_ENTITY_IDS", None) or FALLBACK_NODE_ENTITY_IDS)
        used_real = any(getattr(const, n, None) for n in ("METRICS", "ALL_SERVICES", "NODE_ENTITY_IDS"))
        return watches, metrics, services, nodes, ("const.py" if used_real else "const.py (partial→plan)")
    return FALLBACK_WATCHES, FALLBACK_METRICS, FALLBACK_SERVICES, FALLBACK_NODE_ENTITY_IDS, "plan-fallback"


def hub_entities() -> set[str]:
    return {
        "sensor.gtx2_detected_watches",
        "sensor.gtx2_last_result",
        "binary_sensor.gtx2_any_present",
        "binary_sensor.gtx2_bridge_online",
        "switch.gtx2_gridwatts_face",
        "switch.gtx2_weatherface_live",
        "switch.gtx2_alarm_enabled",
        "text.gtx2_notify_title",
        "text.gtx2_notify_body",
        "text.gtx2_push_text",
        "select.gtx2_push_target",
        "select.gtx2_dial",
        "number.gtx2_alarm_index",
        "time.gtx2_alarm_time",
    }


def watch_entities(watch: str, metrics) -> set[str]:
    ents = {
        f"sensor.gtx2_{watch}_room",
        f"sensor.gtx2_{watch}_holder",
        f"binary_sensor.gtx2_{watch}_connected",
        f"binary_sensor.gtx2_{watch}_present",
        f"switch.gtx2_{watch}_screen_break",
        f"sensor.gtx2_{watch}_dial_slots",         # #56 free custom-face slots (holder view)
    }
    ents |= {f"sensor.gtx2_{watch}_{m}" for m in metrics}
    return ents


def build_entities(watches, metrics, require_watch3: bool):
    """Return (required, optional) entity sets. watch3 is optional unless require_watch3."""
    required = hub_entities()
    optional: set[str] = set()
    for w in watches:
        ents = watch_entities(w, metrics)
        if w in ALWAYS_ON_WATCHES or require_watch3:
            required |= ents
        else:
            optional |= ents
    return required, optional


# --- Live HA queries -----------------------------------------------------------------------------

def _get_json(base: str, path: str, token: str):
    url = base.rstrip("/") + path
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=20) as resp:  # TLS always verified
        return json.loads(resp.read().decode("utf-8"))


def live_entities(base, token) -> set[str]:
    return {e["entity_id"] for e in _get_json(base, "/api/states", token)}


def live_services(base, token) -> set[str]:
    for block in _get_json(base, "/api/services", token):
        if block.get("domain") == DOMAIN:
            return set(block.get("services", {}))
    return set()


# --- Reporting -----------------------------------------------------------------------------------

def print_contract(watches, metrics, services, node_entities, source):
    print(f"GTX2 contract (source: {source})\n")
    hub = sorted(hub_entities())
    print(f"Hub entities ({len(hub)}):")
    for e in hub:
        print(f"  {e}")
    total = len(hub)
    for w in watches:
        ents = sorted(watch_entities(w, metrics))
        tag = "" if w in ALWAYS_ON_WATCHES else "  [optional: empty MAC disables]"
        print(f"\nWatch '{w}' entities ({len(ents)}){tag}:")
        for e in ents:
            print(f"  {e}")
        total += len(ents)
    nodes = sorted(node_entities)
    print(f"\nNode entities ({len(nodes)})  [NEW · options-driven open set · present-if-configured]:")
    for e in nodes:
        print(f"  {e}")
    print(f"\nServices ({len(services)}):")
    for s in sorted(services):
        print(f"  {DOMAIN}.{s}")
    print(f"\nTOTAL: {total} watch+hub entities + {len(nodes)} node entities, {len(services)} services "
          f"({len(watches)} watches × {len(metrics)} metrics + hub controls + per-node online)")


def parse_baseline(path: str) -> set[str]:
    """Entity ids from a snapshot: non-comment, non-blank lines shaped like `domain.object_id`."""
    ids: set[str] = set()
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if "." in s and " " not in s:
                ids.add(s)
    return ids


# Domains provided by the 8 retiring packages — these entities genuinely disappear at retirement.
# sensor/binary_sensor in the remainder are ESPHome node-source (or bridge-package) inputs the
# coordinator now READS; they persist, so they are reported separately, never as "retires".
RETIRING_DOMAINS = {"script", "input_text", "input_boolean", "input_number",
                    "input_select", "input_datetime", "automation"}


def run_baseline_diff(path, watches, metrics, node_entities, require_watch3) -> int:
    """Offline: classify a live snapshot into carried / new / retires / persists / protected."""
    baseline = parse_baseline(path)
    required, optional = build_entities(watches, metrics, require_watch3)
    contract = required | optional | set(node_entities)  # node entities are NEW (not in baseline)
    oos = set(OUT_OF_SCOPE_HELPERS)
    shim = set(SHIMMED_REFS)

    carried = sorted(baseline & contract)
    added = sorted(contract - baseline)
    protected = sorted(baseline & oos)
    shimmed = sorted(baseline & shim)
    remainder = baseline - contract - oos - shim
    retires = sorted(e for e in remainder if e.split(".", 1)[0] in RETIRING_DOMAINS)
    persists = sorted(remainder - set(retires))

    print(f"Baseline diff: {os.path.basename(path)} ({len(baseline)} live *gtx2* ids) "
          f"vs contract ({len(contract)} entities)\n")
    print(f"CARRIED OVER — {len(carried)} baseline id(s) the integration re-provides:")
    for e in carried:
        print(f"  = {e}")
    print(f"\nNEW — {len(added)} contract id(s) absent pre-migration (integration adds these):")
    for e in added:
        print(f"  + {e}")
    print(f"\nRETIRES — {len(retires)} package-surface id(s) removed with the 8 packages "
          f"(scripts / input_* helpers / automations):")
    for e in retires:
        print(f"  - {e}")
    print(f"\nPERSISTS — {len(persists)} sensor/binary_sensor id(s) that STAY (ESPHome node-source "
          f"or bridge-package inputs the coordinator reads — NOT retired):")
    for e in persists:
        print(f"  ~ {e}")
    print(f"\nPROTECTED — {len(protected)} out-of-scope CFW/flash helper(s) (MUST stay live):")
    for e in protected:
        print(f"  ! {e}")
    print(f"\nSHIMMED — {len(shimmed)} retired wrapper(s) KEPT alive via ha-packages/gtx2_compat.yaml "
          f"(an out-of-scope package still calls them — NOT a leftover):")
    for e in shimmed:
        print(f"  ~ {e}")

    leaked = sorted(contract & oos)
    if leaked:
        print(f"\n✗ ERROR — {len(leaked)} out-of-scope helper(s) leaked into the contract:")
        for e in leaked:
            print(f"  ✗ {e}")
        return 1

    total = len(carried) + len(protected) + len(shimmed) + len(retires) + len(persists)
    print(f"\nSummary: {len(carried)} carried · {len(added)} new (not counted in baseline) · "
          f"{len(retires)} retire · {len(persists)} persist · {len(protected)} protected · "
          f"{len(shimmed)} shimmed")
    print(f"Reconcile: {len(carried)} + {len(protected)} + {len(shimmed)} + {len(retires)} + "
          f"{len(persists)} = {total} vs {len(baseline)} baseline "
          f"{'✓' if total == len(baseline) else '✗ MISMATCH'}")
    return 0


CONTRACT_DOMAINS = ("sensor", "binary_sensor", "switch", "text", "select", "number", "time")


def find_collisions(have_entities, contract) -> list[str]:
    """Live gtx2_* entities HA registered with a `_N` suffix because a retired template/MQTT registry
    entry still holds the canonical id (config entry created before the orphans were deleted —
    MIGRATION.md Step 4). Signature: a `_N`-suffixed entity whose de-suffixed base is a contract id
    while the entity itself is not. This is the deploy-order failure Step 4 exists to prevent."""
    prefixes = tuple(f"{d}.gtx2_" for d in CONTRACT_DOMAINS)
    out = []
    for e in have_entities:
        if e.startswith(prefixes) and re.search(r"_\d+$", e):
            if re.sub(r"_\d+$", "", e) in contract and e not in contract:
                out.append(e)
    return sorted(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="GTX2 integration contract-diff (deploy gate #4)")
    ap.add_argument("--base", default=DEFAULT_BASE, help=f"HA base URL (default {DEFAULT_BASE})")
    ap.add_argument("--token", default=os.environ.get("HA_TOKEN"),
                    help="HA long-lived token (default: $HA_TOKEN)")
    ap.add_argument("--require-watch3", action="store_true",
                    help="treat watch3 entities as required (fail if missing)")
    ap.add_argument("--offline-selftest", action="store_true",
                    help="print the contract set and exit (no network)")
    ap.add_argument("--baseline", nargs="?", const=DEFAULT_BASELINE, default=None, metavar="PATH",
                    help="offline: diff the contract against a pre-migration snapshot to show what "
                         f"retires (default: {os.path.basename(DEFAULT_BASELINE)} beside this tool)")
    args = ap.parse_args(argv)

    watches, metrics, services, node_entities, source = resolve_contract()
    required, optional = build_entities(watches, metrics, args.require_watch3)

    if args.offline_selftest:
        print_contract(watches, metrics, services, node_entities, source)
        return 0

    if args.baseline is not None:
        return run_baseline_diff(args.baseline, watches, metrics, node_entities, args.require_watch3)

    if not args.token:
        print("error: no token — set $HA_TOKEN or pass --token "
              "(e.g. HA_TOKEN=$(bw get password ha-llat))", file=sys.stderr)
        return 2

    try:
        have_entities = live_entities(args.base, args.token)
        have_services = live_services(args.base, args.token)
    except urllib.error.HTTPError as err:
        print(f"error: HTTP {err.code} from {args.base} "
              f"({'auth?' if err.code in (401, 403) else 'server'})", file=sys.stderr)
        return 2
    except (urllib.error.URLError, ssl.SSLError, TimeoutError) as err:
        print(f"error: cannot reach {args.base}: {err} "
              f"(check the URL, network, and that the HA cert is valid)", file=sys.stderr)
        return 2

    missing_required = sorted(required - have_entities)
    missing_optional = sorted(optional - have_entities)
    missing_services = sorted(f"{DOMAIN}.{s}" for s in services if s not in have_services)
    collisions = find_collisions(have_entities, required | optional)
    missing_shims = sorted(s for s in SHIMMED_REFS if s not in have_entities)
    # node entities are options-driven (open set): only configured/live nodes appear. Missing ones
    # are INFO, never a gate failure — but surface which of the defaults are absent.
    missing_nodes = sorted(n for n in node_entities if n not in have_entities)
    live_nodes = sorted(n for n in have_entities
                        if n.startswith("binary_sensor.gtx2_node_") and n.endswith("_online"))

    print(f"GTX2 contract-diff against {args.base} (source: {source})")
    print(f"  required entities: {len(required)}  optional: {len(optional)}  "
          f"services: {len(services)}")

    if missing_optional:
        print(f"\nINFO — {len(missing_optional)} optional entity(ies) absent "
              f"(watch3 likely disabled — OK):")
        for e in missing_optional:
            print(f"  · {e}")

    print(f"\nINFO — nodes: {len(live_nodes)} live · {len(missing_nodes)} of the "
          f"{len(node_entities)} defaults absent (options-driven; only configured nodes appear — "
          f"never a gate failure):")
    for n in live_nodes:
        print(f"  ✓ {n}")
    for n in missing_nodes:
        print(f"  · {n} (absent)")

    ok = True
    if collisions:
        ok = False
        print(f"\n✗ COLLISION — {len(collisions)} gtx2_* entity(ies) registered with a `_N` suffix. "
              f"A retired template/MQTT registry entry still holds the canonical id — the config "
              f"entry was created BEFORE the orphans were deleted. Fix: delete the config entry, do "
              f"MIGRATION.md Step 4 (remove the orphans AND these `_N` dupes), recreate the entry:")
        for e in collisions:
            print(f"  ✗ {e}  (wanted {re.sub(r'_[0-9]+$', '', e)})")
    if missing_required:
        ok = False
        print(f"\nMISSING — {len(missing_required)} required entity(ies):")
        for e in missing_required:
            print(f"  ✗ {e}")
    if missing_services:
        ok = False
        print(f"\nMISSING — {len(missing_services)} service(s):")
        for s in missing_services:
            print(f"  ✗ {s}")
    if missing_shims:
        ok = False
        print(f"\n✗ SHIM MISSING — {len(missing_shims)} compat shim(s) not live (an out-of-scope "
              f"package still calls these; deploy ha-packages/gtx2_compat.yaml — MIGRATION.md Step 3):")
        for s in missing_shims:
            print(f"  ✗ {s}")

    if ok:
        print("\n✓ contract satisfied — every required entity and service is live, no collisions. "
              "Safe to swap dashboards.")
        return 0
    print("\n✗ contract NOT satisfied — do NOT swap dashboards until the above are resolved.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
