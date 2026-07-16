"""Dashboard ↔ integration contract test (Task 11).

The two Lovelace dashboards must bind ONLY to the `gtx2` integration's contract — no leftover
references to the retired `script.gtx2_*` / `input_*.gtx2_*` package helpers, every `gtx2_*` entity
id one the integration actually provides, and every `gtx2.*` service one it registers.

Strategy: `yaml.safe_load` proves each file still parses (an edit can't silently break structure),
then a raw-text regex scan enforces the three contract rules. Text-scanning (rather than walking the
parsed tree) is deliberate — the references that must NOT survive live inside Jinja template strings
(`states('input_text.gtx2_…')`) and inside the header doc-comments, both of which a structural walk
would miss. So the scan also forces the comment blocks to reflect the post-migration contract.

Pure-text + PyYAML only — no homeassistant. `const` is imported via the conftest package shim.
"""
from __future__ import annotations

import os
import re

import pytest

yaml = pytest.importorskip("yaml")

from custom_components.gtx2.const import ALL_SERVICES, METRICS, WATCHES

_DASH_DIR = os.path.join(os.path.dirname(__file__), "..", "dashboard")
DASHBOARDS = ["gtx2-dashboard.yaml", "gtx2-dashboard-core.yaml"]


# ---- contract sets, built from the integration's const tables (single source of truth) ----
def _hub_entities() -> set[str]:
    return {
        "sensor.gtx2_detected_watches", "sensor.gtx2_last_result",
        "binary_sensor.gtx2_any_present", "binary_sensor.gtx2_bridge_online",
        "switch.gtx2_gridwatts_face", "switch.gtx2_weatherface_live", "switch.gtx2_alarm_enabled",
        "text.gtx2_notify_title", "text.gtx2_notify_body", "text.gtx2_push_text",
        "select.gtx2_push_target", "select.gtx2_dial",
        "number.gtx2_alarm_index", "time.gtx2_alarm_time",
    }


def _watch_entities(w: str) -> set[str]:
    ents = {
        f"sensor.gtx2_{w}_room", f"sensor.gtx2_{w}_holder",
        f"binary_sensor.gtx2_{w}_connected", f"binary_sensor.gtx2_{w}_present",
        f"switch.gtx2_{w}_screen_break",
    }
    ents |= {f"sensor.gtx2_{w}_{m}" for m in METRICS}
    return ents


CONTRACT_ENTITIES = _hub_entities().union(*(_watch_entities(w) for w in WATCHES))
CONTRACT_SERVICES = set(ALL_SERVICES)

# Retired package surface — must not appear ANYWHERE (bindings, Jinja, or comments).
RETIRED_RE = re.compile(
    r"\b(?:script|input_text|input_boolean|input_number|input_select|input_datetime)\.gtx2_[a-z0-9_]+")
# gtx2_* entity ids (integration-provided domains only). The `[a-z0-9_]+` tail means a Jinja regex
# literal like `binary_sensor.gtx2_.*_connected` is NOT captured (the `.` breaks the token).
ENTITY_RE = re.compile(
    r"\b(?:sensor|binary_sensor|switch|text|select|number|time)\.gtx2_[a-z0-9_]+")
# gtx2.* service calls in tap_action / card-action bindings.
SERVICE_RE = re.compile(r"(?:service|perform_action):\s*[\"']?gtx2\.([a-z_]+)")


def _read(name: str) -> str:
    with open(os.path.join(_DASH_DIR, name), encoding="utf-8") as fh:
        return fh.read()


@pytest.mark.parametrize("name", DASHBOARDS)
def test_dashboard_parses(name):
    doc = yaml.safe_load(_read(name))
    assert isinstance(doc, dict) and "views" in doc


@pytest.mark.parametrize("name", DASHBOARDS)
def test_no_retired_helper_or_script_refs(name):
    hits = sorted(set(RETIRED_RE.findall(_read(name))))
    assert not hits, f"{name} still references retired scripts/helpers: {hits}"


@pytest.mark.parametrize("name", DASHBOARDS)
def test_entity_refs_are_in_contract(name):
    refs = sorted(set(ENTITY_RE.findall(_read(name))))
    unknown = [e for e in refs if e not in CONTRACT_ENTITIES]
    assert not unknown, f"{name} binds gtx2_* entities not in the integration contract: {unknown}"


@pytest.mark.parametrize("name", DASHBOARDS)
def test_service_refs_are_registered(name):
    refs = sorted(set(SERVICE_RE.findall(_read(name))))
    assert refs, f"{name} references no gtx2.* services — the rebinding is missing"
    unknown = [s for s in refs if s not in CONTRACT_SERVICES]
    assert not unknown, f"{name} calls gtx2.* services not in ALL_SERVICES: {unknown}"
