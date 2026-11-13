"""#56: facepush.capacity_gate — the HA glue between the holder's capacity sensors and a push.

facepush imports homeassistant.core at module top; the repo runs without homeassistant, so a stub
module stands in for that one import (restored afterwards). Everything else is the real code.
"""
import asyncio
import importlib
import sys
import types

import pytest


@pytest.fixture
def facepush():
    saved = {k: sys.modules.get(k) for k in ("homeassistant", "homeassistant.core",
                                             "custom_components.gtx2.facepush")}
    if "homeassistant.core" not in sys.modules:
        ha = types.ModuleType("homeassistant")
        core = types.ModuleType("homeassistant.core")
        core.HomeAssistant = object
        ha.core = core
        sys.modules["homeassistant"] = ha
        sys.modules["homeassistant.core"] = core
    sys.modules.pop("custom_components.gtx2.facepush", None)
    try:
        yield importlib.import_module("custom_components.gtx2.facepush")
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


class _St:
    def __init__(self, state):
        self.state = state


class FakeHass:
    def __init__(self, states, fail_delete=False):
        self._states = states
        self.calls = []
        self._fail = fail_delete
        self.states = types.SimpleNamespace(get=lambda eid: (_St(self._states[eid])
                                                             if eid in self._states else None))
        self.services = types.SimpleNamespace(async_call=self._call)

    async def async_add_executor_job(self, fn, *args):
        return fn(*args)

    async def _call(self, domain, service, data, blocking=False):
        self.calls.append((domain, service, dict(data)))
        if self._fail and service.endswith("_delete_dial"):
            raise RuntimeError("service not found")


class FakeHub:
    def __init__(self, holder=None):
        self.data = {"daily": {"holder": holder}}
        self.last_result = None

    def node_lock(self, node):
        return asyncio.Lock()

    def set_last_result(self, text):
        self.last_result = text


def _caps(custom, free, ids):
    p = "sensor.gtx2_shed_daily_"
    return {p + "dial_custom_count": str(custom), p + "dial_slots_free": str(free),
            p + "dial_custom_ids": ids}


def _gate(fp, hass, hub):
    return asyncio.run(fp.capacity_gate(hass, hub, "daily", "gtx2_shed", 25041, custom_cap=5))


def test_room_pushes_without_deleting(facepush):
    hass, hub = FakeHass(_caps(2, 6, "25041,25001")), FakeHub()
    assert _gate(facepush, hass, hub) is True and hass.calls == []


def test_unknown_capacity_pushes_as_before(facepush):
    hass, hub = FakeHass({}), FakeHub()                     # pre-reflash: no capacity sensors
    assert _gate(facepush, hass, hub) is True and hass.calls == []


def test_full_with_our_dial_deletes_it_on_the_holder_then_pushes(facepush):
    hass, hub = FakeHass(_caps(5, 4, "1,2,25041,3,4")), FakeHub()
    assert _gate(facepush, hass, hub) is True
    assert hass.calls == [("esphome", "gtx2_shed_daily_delete_dial", {"dial_id": 25041})]


def test_full_without_our_dial_does_not_push_and_says_why(facepush):
    hass, hub = FakeHass(_caps(5, 4, "1,2,3,4,5")), FakeHub()
    assert _gate(facepush, hass, hub) is False
    assert hass.calls == []                                 # nothing of the user's is deleted
    assert hub.last_result.startswith("push_face: not pushed") and "delete_dial" in hub.last_result


def test_full_and_delete_fails_does_not_push_into_a_silent_discard(facepush):
    hass, hub = FakeHass(_caps(5, 4, "25041,1,2,3,4"), fail_delete=True), FakeHub()
    assert _gate(facepush, hass, hub) is False
    assert "delete_dial failed" in hub.last_result


def test_push_face_runs_the_gate_before_sending_any_chunk(facepush):
    # end to end: a full category with nothing of ours means NO push_dial_chunk call at all
    hass, hub = FakeHass(_caps(5, 4, "1,2,3,4,5")), FakeHub(holder="gtx2_shed")
    asyncio.run(facepush.push_face(hass, hub, "daily", 1158, 25041, 12000))
    assert not [c for c in hass.calls if c[1].endswith("push_dial_chunk")], hass.calls
    assert hub.last_result.startswith("push_face: not pushed")
