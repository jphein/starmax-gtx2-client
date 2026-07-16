"""Grid-watts gauge push driver — render → chunk → sequenced API-direct push.

⚠️ SEAM: the RENDER + CHUNK core is morpheus-gridbuild's (task #11 split). `render_grid_blob` here
delegates to the canonical renderer `gtx2_bridge.faces.build_grid_face_blob` (what `GET /gauge.bin`
serves); `chunk_blob` is the trivial pure slicer. If gridbuild ships a consolidated
render+chunk module, swap those two functions for the import — the sequenced-push glue below
(holder pinning, roam-restart, `esphome.*_push_dial_chunk` calls) is HA-side and stays.

Why chunked: the live gauge face is ~35 KB, over the 32 KB single-ESPHome-API-message cap, so it's
pushed in ~6 KB base64 slices and reassembled on the node (gridbuild's push_dial_chunk). No blobd,
no HTTP, no VLAN8→VLAN6 firewall rule.
"""
from __future__ import annotations

import base64
import logging
from functools import partial
from typing import List

from homeassistant.core import HomeAssistant

from .const import (
    CHUNK_SERVICE_DOMAIN,
    CHUNK_SERVICE_FMT,
    DEFAULT_DIAL_ID,
    DEFAULT_MAX_W,
    HOLDER_SENSOR,
    RAW_CHUNK_BYTES,
    _UNSET,
)

_LOGGER = logging.getLogger(__name__)


def render_grid_blob(watts: int, *, max_w: int = DEFAULT_MAX_W, dial_id: int = DEFAULT_DIAL_ID) -> bytes:
    """Render the grid-watts gauge face to native dial-container bytes (BLOCKING — PIL/lz4).

    PRODUCTION = gridbuild's vendored, self-contained core `custom_components/gtx2/render.py`
    (deps: pillow + lz4 ONLY — the grid subset of dialfmt+dialtranscode+dialface, with a parity
    test vs starmax_client so it can't drift). VENDOR chosen over a package dep so HAOS installs
    cleanly (no private-repo pip at startup). DEV FALLBACK = gtx2_bridge.faces on the pythonpath
    (used until render.py lands). This wrapper is the single seam to that core.
    """
    try:
        from .render import render_grid_blob as _core  # gridbuild vendored core (pillow+lz4)
        return _core(int(watts), max_w=int(max_w), dial_id=int(dial_id))
    except ImportError:
        from gtx2_bridge.faces import build_grid_face_blob  # dev fallback (pythonpath)
        return build_grid_face_blob(int(watts), max_w=int(max_w))


def chunk_blob(blob: bytes, *, raw_chunk: int = RAW_CHUNK_BYTES) -> List[dict]:
    """Slice a blob into ordered push_dial_chunk payloads (pure, offline-testable).

    Each payload is one `push_dial_chunk` call: seq (0-based; seq 0 resets the node buffer),
    total_len (total RAW decoded length — how the node knows it's complete), and b64 of the slice.
    """
    total = len(blob)
    return [
        {
            "seq": seq,
            "total_len": total,
            "b64": base64.b64encode(blob[off:off + raw_chunk]).decode("ascii"),
        }
        for seq, off in enumerate(range(0, total, raw_chunk))
    ]


def resolve_holder(hass: HomeAssistant, watch: str) -> str | None:
    """The node currently holding `watch`'s BLE link, or None. Reads the package's holder sensor."""
    st = hass.states.get(HOLDER_SENSOR.format(watch=watch))
    if st is None or st.state in _UNSET:
        return None
    return st.state


async def push_grid_face(
    hass: HomeAssistant,
    *,
    watch: str,
    watts: int,
    dial_id: int,
    holder: str,
    max_w: int = DEFAULT_MAX_W,
    max_restarts: int = 1,
) -> None:
    """Render the gauge at `watts` and stream it to `holder`'s node in order.

    ROAM SAFETY: all N chunks must reach the SAME node (chunks split across nodes → neither
    reassembles). We pin the holder at seq 0 and re-check it before each chunk; if the watch has
    roamed to a different node mid-burst, we abort and restart from seq 0 on the new holder (up to
    `max_restarts`). The node side is already roam-safe — a node that never saw seq 0 rejects the
    orphan chunk — so a mishandled roam can only DROP a push (the next heartbeat re-sends), never
    corrupt one.
    """
    # Render off the event loop (PIL/lz4 is CPU-bound).
    blob = await hass.async_add_executor_job(partial(render_grid_blob, watts, max_w=max_w, dial_id=dial_id))
    chunks = chunk_blob(blob)
    _LOGGER.debug("push_grid_face %s: %d W → %d bytes in %d chunks via %s",
                  watch, watts, len(blob), len(chunks), holder)

    for attempt in range(max_restarts + 1):
        pinned = holder if attempt == 0 else resolve_holder(hass, watch)
        if pinned in _UNSET:
            _LOGGER.warning("push_grid_face %s: no online holder, aborting", watch)
            return
        service = CHUNK_SERVICE_FMT.format(holder=pinned, watch=watch)
        try:
            for c in chunks:
                current = resolve_holder(hass, watch)
                if current != pinned:
                    raise _Roamed(pinned, current)
                await hass.services.async_call(
                    CHUNK_SERVICE_DOMAIN, service,
                    {"dial_id": int(dial_id), **c},
                    blocking=True,
                )
            return  # all chunks delivered to the pinned node
        except _Roamed as r:
            _LOGGER.warning("push_grid_face %s: roamed %s→%s mid-push, restart %d/%d",
                            watch, r.frm, r.to, attempt + 1, max_restarts)
            continue
    _LOGGER.warning("push_grid_face %s: gave up after %d restarts (still roaming)", watch, max_restarts)


class _Roamed(Exception):
    def __init__(self, frm: str, to: str | None):
        self.frm, self.to = frm, to
