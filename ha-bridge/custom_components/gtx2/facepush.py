"""Gauge face push: vendored render -> roam-safe CHUNKED ESPHome-API delivery.

At the HW-safe LZ4 cap=512 the gauge is ~9-10 KB — OVER the /local/ TLS OOM ceiling — so it CANNOT
ship via the node's url-based push_face (rune ruling 2026-07-15: /local/ is dead for the gauge). It
ships as sequenced `esphome.<holder>_<watch>_push_dial_chunk` calls to the ONE holding node.

ROAM SAFETY (restored from the pre-47b0373 gridface.push_grid_face): all N chunks must reach the
SAME node — pin the holder at seq 0, re-check before each chunk, and on a mid-burst roam abort +
restart from seq 0 on the new holder (up to `max_restarts`). The node rejects an orphan chunk it
never saw seq 0 for, so a mishandled roam can only DROP a push (next heartbeat re-sends), never
corrupt one.

Screen-break keeps the /local/ url path (its pre-rendered <8 KB blobs, proven) in screen_break.py —
this module is the GAUGE path only.

NOTE: `push_dial_chunk` currently exists only on the gtx2_office node (bedroom reflash pending — its
lane). Absence surfaces as a failed service call -> last_result; the holder dispatch handles it
naturally. gridwatts stays OFF; re-enable is gated separately (see confirm_install_gate).
"""
from __future__ import annotations

import logging
from functools import partial

from homeassistant.core import HomeAssistant

from . import logic
from .render import build_grid_static_blob

_LOGGER = logging.getLogger(__name__)

# Chunking is exactly how a >8 KB face ships, so there is no small ceiling here — only a generous
# sanity cap so a pathological render can't stream forever.
CHUNK_SANITY_MAX = 64 * 1024


class _Roamed(Exception):
    def __init__(self, frm: str, to: str | None) -> None:
        self.frm, self.to = frm, to


async def confirm_install_gate(hass: HomeAssistant, hub, watch: str, dial_id: int) -> bool:
    """SEAM (confirm-install activate gate) — condition (c) of the gridwatts re-enable.

    When morpheus-transport defines the node's confirm-install signal shape, poll/await it here and
    return whether the pushed face actually installed on-watch, so the re-enable flow can gate
    auto-refresh on a *confirmed* install rather than mere delivery. Blocked on that signal today —
    returns True (no-op) and is intentionally NOT yet wired into the push path (gridwatts is OFF).
    """
    return True


async def push_face(hass: HomeAssistant, hub, watch: str, watts: int, dial_id: int,
                    max_w: int, max_restarts: int = 1) -> None:
    """Render the gauge at `watts`, chunk it, and stream it roam-safe to the holding node.

    Reports delivery, not on-watch display/install (see confirm_install_gate for the install gate).
    """
    blob = await hass.async_add_executor_job(
        partial(build_grid_static_blob, float(watts), max_w=int(max_w)))
    if len(blob) > CHUNK_SANITY_MAX:
        _LOGGER.warning("push_face %s: blob %dB exceeds the %dB chunk sanity cap — not pushed",
                        watch, len(blob), CHUNK_SANITY_MAX)
        hub.set_last_result(f"push_face: blob {len(blob)}B exceeds sanity cap — not pushed")
        return
    chunks = logic.chunk_blob(blob)
    for attempt in range(max_restarts + 1):
        pinned = hub.data[watch]["holder"]
        if not pinned:
            hub.set_last_result("push_face: no online holder")
            return
        service = f"{pinned}_{watch}_push_dial_chunk"
        try:
            for c in chunks:
                if hub.data[watch]["holder"] != pinned:
                    raise _Roamed(pinned, hub.data[watch]["holder"])
                await hass.services.async_call(
                    "esphome", service, {"dial_id": int(dial_id), **c}, blocking=True)
        except _Roamed as r:
            _LOGGER.warning("push_face %s roamed %s->%s mid-push (attempt %d/%d) — restarting",
                            watch, r.frm, r.to, attempt + 1, max_restarts + 1)
            continue
        except Exception as err:  # noqa: BLE001 — e.g. push_dial_chunk not on this node yet
            _LOGGER.warning("push_face %s: chunk stream to %s failed: %s", watch, pinned, err)
            hub.set_last_result(f"push_face: delivery failed via {pinned} ({err})")
            return
        else:
            hub.set_last_result(f"push_face: {len(blob)}B in {len(chunks)} chunks via {pinned}")
            return
    hub.set_last_result("push_face: gave up (roaming)")
