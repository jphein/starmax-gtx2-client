"""Gauge face push: vendored render -> roam-safe CHUNKED delivery -> confirm-install gate + re-push.

At the HW-safe LZ4 cap=512 the gauge is ~9-10 KB — OVER the /local/ TLS OOM ceiling — so it ships as
sequenced `esphome.<holder>_<watch>_push_dial_chunk` calls to the ONE holding node (rune ruling
2026-07-15: /local/ is dead for the gauge).

ROAM SAFETY: all N chunks must reach the SAME node — pin the holder at seq 0, re-check before each
chunk, restart from seq 0 on a mid-burst roam (a node rejects an orphan it never saw seq 0 for, so a
bad roam drops a push, never corrupts).

CONFIRM-INSTALL GATE (morpheus-transport contract): after delivery, the holding node re-reads (0x16)
and emits sensor.gtx2_<node>_<watch>_last_install = "<dial_id>:<status>:<crc16hex>" (status ok|fail).
We wait ~CONFIRM_TIMEOUT_S for "<dial>:ok" (crc ignored); on fail/timeout we RE-PUSH from seq 0 —
retry ownership is OURS (the node verifies + emits, it does NOT retry). If the sensor entity does not
exist (pre-reflash — it ships with the node reflash) we log once and treat the push as delivered-but-
unconfirmed WITHOUT retrying (a sensor that can't appear never will).

Screen-break keeps its /local/ url path (pre-rendered <8 KB blobs) in screen_break.py — this module
is the GAUGE path only. gridwatts stays OFF; the switch flip / re-enable is owned elsewhere.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from functools import partial

from homeassistant.core import HomeAssistant

from . import logic
from .const import DIAL_CUSTOM_CAP_DEFAULT
from .render import build_grid_static_blob

_LOGGER = logging.getLogger(__name__)

CHUNK_SANITY_MAX = 64 * 1024        # generous sanity cap (chunking is how >8 KB ships)
INSTALL_SENSOR_FMT = "sensor.gtx2_{node}_{watch}_last_install"
CONFIRM_TIMEOUT_S = 10.0
CONFIRM_POLL_S = 0.5
MAX_PUSH_ATTEMPTS = 3               # total delivery+confirm attempts before giving up (we own retry)
DELETE_CONFIRM_TIMEOUT_S = 10.0     # #56: wait for the node's refreshed inventory after a delete
DELETE_CONFIRM_POLL_S = 0.5
INVENTORY_REFRESH_TIMEOUT_S = 6.0  # #56: wait for the node's fresh 0x16 after read_state
ROAM_LOCK_TIMEOUT_S = 30.0          # #56: a roam restart waits this long for the new node's lock


class _Roamed(Exception):
    def __init__(self, frm: str, to: str | None) -> None:
        self.frm, self.to = frm, to


async def _deliver_chunks(hass: HomeAssistant, hub, watch: str, dial_id: int, chunks: list,
                          max_restarts: int, gate=None, held: str | None = None) -> str | None:
    """Roam-safe sequenced delivery. Returns the node prefix all chunks reached, or None on failure
    (no holder / gave up roaming / node service error) — last_result is set on failure."""
    for attempt in range(max_restarts + 1):
        pinned = hub.data[watch]["holder"]
        if not pinned:
            hub.set_last_result("push_face: no online holder")
            return None
        # #56: the capacity gate runs against the node that will ACTUALLY receive the chunks, on
        # every attempt and every roam restart, under THAT node's radio lock (the caller holds
        # `held`'s; a roam to another node takes the new node's, bounded so two crossing roams
        # cannot deadlock).
        extra = None
        if pinned != held:
            extra = hub.node_lock(pinned)
            try:
                await asyncio.wait_for(extra.acquire(), ROAM_LOCK_TIMEOUT_S)
            except asyncio.TimeoutError:
                hub.set_last_result(f"push_face: {pinned} busy after roam — not pushed")
                return None
        try:
            if gate is not None and not await gate(pinned):
                return None                                # reason already in last_result
            return await _stream(hass, hub, watch, dial_id, chunks, pinned, attempt, max_restarts)
        except _Roamed as r:
            _LOGGER.warning("push_face %s roamed %s->%s mid-push (attempt %d/%d) — restarting",
                            watch, r.frm, r.to, attempt + 1, max_restarts + 1)
            continue
        finally:
            if extra is not None:
                extra.release()
    hub.set_last_result("push_face: gave up (roaming)")
    return None


async def _stream(hass: HomeAssistant, hub, watch: str, dial_id: int, chunks: list, pinned: str,
                  attempt: int, max_restarts: int) -> str | None:
    """Stream every chunk to `pinned`. Returns `pinned`, or None on a delivery error (reported in
    last_result). Raises _Roamed if the holder moves mid-stream (the caller restarts)."""
    service = f"{pinned}_{watch}_push_dial_chunk"
    try:
        for c in chunks:
            if hub.data[watch]["holder"] != pinned:
                raise _Roamed(pinned, hub.data[watch]["holder"])
            await hass.services.async_call(
                "esphome", service, {"dial_id": int(dial_id), **c}, blocking=True)
    except _Roamed:
        raise
    except Exception as err:  # noqa: BLE001 — e.g. push_dial_chunk not on this node yet
        _LOGGER.warning("push_face %s: chunk stream to %s failed: %s", watch, pinned, err)
        hub.set_last_result(f"push_face: delivery failed via {pinned} ({err})")
        return None
    return pinned


async def confirm_install_gate(hass: HomeAssistant, node: str, watch: str, dial_id: int) -> str:
    """Wait ~CONFIRM_TIMEOUT_S for the node's last_install sensor to confirm `dial_id`.

    Returns 'ok' | 'fail' | 'timeout' | 'absent'. 'absent' = the sensor entity does not exist
    (pre-reflash) — the caller must NOT retry. 'timeout' = the entity exists but never confirmed in
    time — the caller re-pushes. crc is ignored (contract); we match dial_id + status only.

    NOTE: for a same-dial re-push the sensor may briefly still read the PREVIOUS push's "<dial>:ok"
    until the node re-verifies; the settle poll below narrows that window. If morpheus-transport does
    not clear/pend the sensor at push-receipt, a fast same-dial re-push could confirm on a stale ok —
    flagged to team-lead (a node-side property, not resolvable here without a freshness token).
    """
    eid = INSTALL_SENSOR_FMT.format(node=node, watch=watch)
    if hass.states.get(eid) is None:
        return "absent"                                   # entity unregistered -> pre-reflash
    polls = max(1, int(CONFIRM_TIMEOUT_S / CONFIRM_POLL_S))
    for _ in range(polls):
        await asyncio.sleep(CONFIRM_POLL_S)               # settle first: let the node emit the result
        st = hass.states.get(eid)
        cls = logic.classify_install(st.state if st is not None else None, dial_id)
        if cls == logic.INSTALL_OK:
            return "ok"
        if cls == logic.INSTALL_FAIL:
            return "fail"
        if cls == logic.INSTALL_ABSENT:
            return "absent"                               # entity vanished mid-wait
    return "timeout"


def _reported_since(st, t) -> bool:
    """Did the node publish this entity at or after `t`? last_reported (HA >= 2024.3) moves on
    every write, even an unchanged value; last_updated only on a change — the fallback."""
    if st is None:
        return False
    when = getattr(st, "last_reported", None) or getattr(st, "last_updated", None)
    return when is not None and when >= t


async def capacity_gate(hass: HomeAssistant, hub, watch: str, node: str, dial_id: int,
                        custom_cap: int = DIAL_CUSTOM_CAP_DEFAULT) -> bool:
    """Run the #56 capacity pre-check on `node`. True = go ahead and push; False = do not (the
    reason is already in last_result). Caller holds the node's radio lock."""
    state_of = lambda eid: (lambda st: st.state if st is not None else None)(hass.states.get(eid))  # noqa: E731
    ids_eid = f"sensor.{node}_{watch}_dial_custom_ids"
    # The capacity sensors are CACHED state: after a roam A->B->A, A's last inventory can be
    # stale either way (#56 review r3). Ask THIS node for a fresh 0x16 (read_state ends in one)
    # and use capacity only if the node reports again after the ask; otherwise capacity is
    # unknown and we push as before.
    asked_at = datetime.now(timezone.utc)
    cap = None
    try:
        await hass.services.async_call("esphome", f"{node}_{watch}_read_state", {}, blocking=True)
    except Exception as err:  # noqa: BLE001 — a node without read_state: capacity stays unknown
        _LOGGER.debug("push_face %s: read_state on %s failed (%s); capacity unknown", watch, node,
                      err)
    else:
        for _ in range(max(1, int(INVENTORY_REFRESH_TIMEOUT_S / DELETE_CONFIRM_POLL_S))):
            if _reported_since(hass.states.get(ids_eid), asked_at):
                cap = logic.read_dial_capacity(node, watch, state_of)
                break
            await asyncio.sleep(DELETE_CONFIRM_POLL_S)
    decision, reason = logic.plan_face_push(cap, dial_id, custom_cap)
    if decision == logic.SKIP_FULL:
        _LOGGER.warning("push_face %s: %s — not pushed", watch, reason)
        hub.set_last_result(f"push_face: not pushed — {reason}")
        return False
    if decision == logic.DELETE_THEN_PUSH:
        sent_at = datetime.now(timezone.utc)
        try:
            await hass.services.async_call("esphome", f"{node}_{watch}_delete_dial",
                                           {"dial_id": int(dial_id)}, blocking=True)
        except Exception as err:  # noqa: BLE001 — e.g. delete_dial not on this node yet
            # Pushing into a full category would be silently discarded: stop instead.
            _LOGGER.warning("push_face %s: %s, but delete_dial on %s failed: %s", watch, reason,
                            node, err)
            hub.set_last_result(f"push_face: not pushed — full and delete_dial failed ({err})")
            return False
        # A dispatched delete is not a freed slot (#56 review). The node re-reads the list after a
        # delete; push only on POSITIVE evidence from an inventory published AFTER the delete:
        # the id list changed since `sent_at`, no longer holds our dial, and the count has room.
        for _ in range(max(1, int(DELETE_CONFIRM_TIMEOUT_S / DELETE_CONFIRM_POLL_S))):
            await asyncio.sleep(DELETE_CONFIRM_POLL_S)
            fresh = _reported_since(hass.states.get(ids_eid), sent_at)
            if fresh and logic.confirms_room(logic.read_dial_capacity(node, watch, state_of),
                                             dial_id, custom_cap):
                _LOGGER.info("push_face %s: %s — slot freed", watch, reason)
                return True
        _LOGGER.warning("push_face %s: deleted %s on %s but no fresh inventory showed room", watch,
                        dial_id, node)
        hub.set_last_result(f"push_face: not pushed — delete of dial {dial_id} not confirmed")
        return False
    elif decision == logic.PUSH_UNKNOWN:
        _LOGGER.debug("push_face %s: %s — pushing as before", watch, reason)
    return True


async def push_face(hass: HomeAssistant, hub, watch: str, watts: int, dial_id: int,
                    max_w: int, max_restarts: int = 1) -> None:
    """Render the gauge -> chunk -> deliver roam-safe -> confirm install (re-push on fail/timeout).

    Reports delivery + confirmation via hub.last_result. On a pre-reflash node (no install sensor) it
    delivers once and reports unconfirmed (no retry-loop)."""
    blob = await hass.async_add_executor_job(
        partial(build_grid_static_blob, float(watts), max_w=int(max_w)))
    if len(blob) > CHUNK_SANITY_MAX:
        _LOGGER.warning("push_face %s: blob %dB exceeds the %dB chunk sanity cap — not pushed",
                        watch, len(blob), CHUNK_SANITY_MAX)
        hub.set_last_result(f"push_face: blob {len(blob)}B exceeds sanity cap — not pushed")
        return
    chunks = logic.chunk_blob(blob)
    holder0 = hub.data[watch]["holder"]
    if holder0 is None:
        hub.set_last_result("push_face: no online holder")
        return
    # Hold the holder's radio lock for the WHOLE push (stream + confirm + retries) so no second
    # dial-push and no routed read/weather contends on this node while the install is in flight.
    # (Keyed by the holder at start; a mid-push roam is rare and streams to the new node under the
    # retry loop — the common same-node contention is what this serializes.)
    async with hub.node_lock(holder0):
        gate = partial(capacity_gate, hass, hub, watch, dial_id=dial_id)
        outcome = "timeout"
        for attempt in range(MAX_PUSH_ATTEMPTS):
            node = await _deliver_chunks(hass, hub, watch, dial_id, chunks, max_restarts,
                                         gate=lambda n: gate(node=n), held=holder0)
            if node is None:
                return                                    # delivery failure already reported
            outcome = await confirm_install_gate(hass, node, watch, dial_id)
            if outcome == "ok":
                hub.set_last_result(
                    f"push_face: {len(blob)}B installed on {watch} via {node} (confirmed)")
                return
            if outcome == "absent":
                _LOGGER.info("push_face %s: no install sensor (%s) — delivered but unconfirmed "
                             "(pre-reflash); not retrying", watch,
                             INSTALL_SENSOR_FMT.format(node=node, watch=watch))
                hub.set_last_result(
                    f"push_face: {len(blob)}B pushed to {watch} via {node} (unconfirmed — no install sensor)")
                return
            _LOGGER.warning("push_face %s: install %s via %s (attempt %d/%d)%s", watch, outcome, node,
                            attempt + 1, MAX_PUSH_ATTEMPTS,
                            " — re-pushing" if attempt + 1 < MAX_PUSH_ATTEMPTS else "")
        hub.set_last_result(
            f"push_face: install unconfirmed after {MAX_PUSH_ATTEMPTS} attempts (last: {outcome})")
