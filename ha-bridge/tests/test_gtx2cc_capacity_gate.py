"""#56: facepush.capacity_gate — the HA glue between the holder's capacity sensors and a push.

facepush imports homeassistant.core at module top; the repo runs without homeassistant, so a stub
module stands in for that one import (restored afterwards). Everything else is the real code.
"""
import asyncio
import datetime as dt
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
        fp = importlib.import_module("custom_components.gtx2.facepush")
        fp.DELETE_CONFIRM_POLL_S, fp.DELETE_CONFIRM_TIMEOUT_S = 0.001, 0.05   # fast, still polled
        fp.ROAM_LOCK_TIMEOUT_S = 0.05
        fp.INVENTORY_REFRESH_TIMEOUT_S = 0.05
        yield fp
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


_LONG_AGO = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)


class _St:
    def __init__(self, state, last_updated=_LONG_AGO, last_reported=None):
        self.state = state
        self.last_updated = last_updated
        self.last_reported = last_reported or last_updated


class FakeHass:
    def __init__(self, states, fail_delete=False, after_delete=None, answers_read=True,
                 on_read=None):
        self._states = states
        self.calls = []
        self._fail = fail_delete
        self._after_delete = after_delete     # the node's refreshed inventory, if it ever comes
        self._answers_read = answers_read     # does read_state produce a fresh 0x16 publish?
        self._on_read = on_read               # ...and if so, a DIFFERENT inventory than cached
        self._updated, self._reported = {}, {}
        self.states = types.SimpleNamespace(get=lambda eid: (
            _St(self._states[eid], self._updated.get(eid, _LONG_AGO), self._reported.get(eid))
            if eid in self._states else None))
        self.services = types.SimpleNamespace(async_call=self._call)

    def _publish(self, values):
        now = dt.datetime.now(dt.timezone.utc)
        for eid, v in values.items():
            if self._states.get(eid) != v:        # HA bumps last_updated on a CHANGE only...
                self._updated[eid] = now
            self._reported[eid] = now             # ...and last_reported on every write
            self._states[eid] = v

    async def async_add_executor_job(self, fn, *args):
        return fn(*args)

    async def _call(self, domain, service, data, blocking=False):
        self.calls.append((domain, service, dict(data)))
        if service.endswith("_delete_dial"):
            if self._fail:
                raise RuntimeError("service not found")
            if self._after_delete is not None:
                self._publish(self._after_delete)
        if service.endswith("_read_state") and self._answers_read:
            node = service[:-len("_daily_read_state")]
            mine = {k: v for k, v in self._states.items() if k.startswith(f"sensor.{node}_daily_dial")}
            self._publish(self._on_read if self._on_read is not None else mine)


class _Roaming(dict):
    """hub.data[watch] whose "holder" reads `first` once, then `then` forever (a roam)."""

    def __init__(self, first, then):
        super().__init__()
        self._seq = [first]
        self._then = then

    def __getitem__(self, key):
        if key == "holder":
            return self._seq.pop(0) if self._seq else self._then
        return super().__getitem__(key)


class FakeHub:
    def __init__(self, holder=None, roam_to=None):
        self.data = {"daily": (_Roaming(holder, roam_to) if roam_to else {"holder": holder})}
        self.last_result = None

    def node_lock(self, node):
        if not hasattr(self, "_locks"):
            self._locks = {}
        return self._locks.setdefault(node, asyncio.Lock())

    def set_last_result(self, text):
        self.last_result = text


def _caps(custom, free, ids, node="gtx2_shed"):
    p = f"sensor.{node}_daily_"
    return {p + "dial_custom_count": str(custom), p + "dial_slots_free": str(free),
            p + "dial_custom_ids": ids}


def _gate(fp, hass, hub):
    return asyncio.run(fp.capacity_gate(hass, hub, "daily", "gtx2_shed", 25041, custom_cap=5))


def test_full_with_our_dial_waits_for_the_refreshed_inventory(facepush):
    hass = FakeHass(_caps(5, 4, "1,2,25041,3,4"), after_delete=_caps(4, 5, "1,2,3,4"))
    hub = FakeHub()
    assert _gate(facepush, hass, hub) is True
    assert _non_read(hass.calls) == [("esphome", "gtx2_shed_daily_delete_dial", {"dial_id": 25041})]


def test_a_delete_the_node_never_confirms_does_not_push(facepush):
    # review r1-5: the service call returned, but no fresh inventory ever showed room
    hass, hub = FakeHass(_caps(5, 4, "1,2,25041,3,4")), FakeHub()
    assert _gate(facepush, hass, hub) is False
    assert "not confirmed" in hub.last_result


def _non_read(calls):
    return [c for c in calls if not c[1].endswith("_read_state")]


def test_room_pushes_without_deleting(facepush):
    hass, hub = FakeHass(_caps(2, 6, "25041,25001")), FakeHub()
    assert _gate(facepush, hass, hub) is True and _non_read(hass.calls) == []
    assert ("esphome", "gtx2_shed_daily_read_state", {}) in hass.calls   # asked for a fresh 0x16


def test_unknown_capacity_pushes_as_before(facepush):
    hass, hub = FakeHass({}), FakeHub()                     # pre-reflash: no capacity sensors
    assert _gate(facepush, hass, hub) is True and _non_read(hass.calls) == []


def test_full_without_our_dial_does_not_push_and_says_why(facepush):
    hass, hub = FakeHass(_caps(5, 4, "1,2,3,4,5")), FakeHub()
    assert _gate(facepush, hass, hub) is False
    assert _non_read(hass.calls) == []                      # nothing of the user's is deleted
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


def test_the_gate_judges_the_node_that_receives_the_chunks(facepush):
    # review r1-6: the push STARTS on gtx2_shed (room) and the watch roams to gtx2_office (full,
    # nothing of ours) before the chunks are pinned. The decision must be made for gtx2_office.
    st = {**_caps(2, 6, "25041", node="gtx2_shed"), **_caps(5, 3, "1,2,3,4,5", node="gtx2_office")}
    hass, hub = FakeHass(st), FakeHub(holder="gtx2_shed", roam_to="gtx2_office")
    asyncio.run(facepush.push_face(hass, hub, "daily", 1158, 25041, 12000))
    assert not [c for c in hass.calls if c[1].endswith("push_dial_chunk")], hass.calls
    assert hub.last_result.startswith("push_face: not pushed")


def test_room_on_the_holder_streams_the_chunks_to_it(facepush):
    hass, hub = FakeHass(_caps(2, 6, "25023", node="gtx2_office")), FakeHub(holder="gtx2_office")
    asyncio.run(facepush.push_face(hass, hub, "daily", 1158, 25041, 12000))
    chunks = [c for c in hass.calls if c[1].endswith("push_dial_chunk")]
    assert chunks and all(c[1] == "gtx2_office_daily_push_dial_chunk" for c in chunks)


def test_unknown_after_a_delete_is_not_room(facepush):
    # review r2-1: the delete returned, the numbers went unavailable, the id list did not change
    p = "sensor.gtx2_shed_daily_"
    hass = FakeHass(_caps(5, 4, "25041,1,2,3,4"),
                    after_delete={p + "dial_custom_count": "unavailable",
                                  p + "dial_slots_free": "unavailable"})
    hub = FakeHub()
    assert _gate(facepush, hass, hub) is False and "not confirmed" in hub.last_result


def test_a_fresh_list_still_holding_our_dial_is_not_room(facepush):
    hass = FakeHass(_caps(5, 4, "25041,1,2,3,4"), after_delete=_caps(5, 4, "1,2,3,4,25041"))
    assert _gate(facepush, hass, FakeHub()) is False


def test_a_roam_waits_for_the_receiving_nodes_lock(facepush):
    # review r2-2: B's radio is busy (another push holds its lock); a push that roams A->B must
    # not stream into B concurrently. With B's lock held past the timeout: no chunk, "busy".
    st = {**_caps(2, 6, "", node="gtx2_shed"), **_caps(2, 6, "", node="gtx2_office")}
    hass, hub = FakeHass(st), FakeHub(holder="gtx2_shed", roam_to="gtx2_office")

    async def run():
        b = hub.node_lock("gtx2_office")
        await b.acquire()
        try:
            await facepush.push_face(hass, hub, "daily", 1158, 25041, 12000)
        finally:
            b.release()
    asyncio.run(run())
    assert not [c for c in hass.calls if c[1].endswith("push_dial_chunk")], hass.calls
    assert "busy after roam" in hub.last_result


def test_a_stale_cached_inventory_is_refreshed_before_deciding(facepush):
    # review r3: A's cache says 4 faces (room); since then a 5th was installed elsewhere. The fresh
    # 0x16 that read_state triggers says FULL without our dial -> do not push.
    hass = FakeHass(_caps(4, 6, "1,2,3,4"), on_read=_caps(5, 5, "1,2,3,4,5"))
    hub = FakeHub()
    assert _gate(facepush, hass, hub) is False and "not pushed" in hub.last_result


def test_a_stale_full_cache_does_not_refuse_once_refreshed(facepush):
    hass = FakeHass(_caps(5, 5, "1,2,3,4,5"), on_read=_caps(3, 7, "1,2,3"))
    assert _gate(facepush, hass, FakeHub()) is True


def test_no_fresh_inventory_means_unknown_and_pushes_as_before(facepush):
    # the node never answers read_state: the cached FULL inventory must not be trusted either way
    hass = FakeHass(_caps(5, 5, "1,2,3,4,5"), answers_read=False)
    assert _gate(facepush, hass, FakeHub()) is True and _non_read(hass.calls) == []
