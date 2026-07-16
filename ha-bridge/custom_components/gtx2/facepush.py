"""Face push: vendored render -> stage to /config/www -> node url-based push_face (PROVEN path).

Superseded design (blobd fetch + chunked D-plane stream) is gone — the chunked dial-list install is
the unsolved barrier (project memory: don't chase). The proven path is the node's url-based
push_face fetching a < 8 KB face from HA /local/ over TLS (bigger faces OOM the ESP32-C3 room node).
"""
from __future__ import annotations

import logging
from functools import partial

from homeassistant.core import HomeAssistant

from . import router
from .render import build_grid_static_blob

_LOGGER = logging.getLogger(__name__)
STAGE_PATH = "/config/www/gtx2_gridwatts.bin"
LOCAL_URL_PATH = "/local/gtx2_gridwatts.bin"
SIZE_CEILING = 8192               # node-safe ceiling — bigger OOMs the C3 on the TLS fetch


async def push_face(hass: HomeAssistant, hub, watch: str, watts: int, dial_id: int,
                    max_w: int, www_url_base: str) -> None:
    blob = await hass.async_add_executor_job(
        partial(build_grid_static_blob, float(watts), max_w=int(max_w)))
    if len(blob) > SIZE_CEILING:
        _LOGGER.warning("push_face %s: blob %dB exceeds the %dB node-safe ceiling — not pushed",
                        watch, len(blob), SIZE_CEILING)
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
