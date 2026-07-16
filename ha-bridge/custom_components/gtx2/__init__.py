"""GTX2 Watch integration — scaffold (task #11).

First cut ships the `gtx2.push_face` service: the chunked API-direct grid-watts gauge push. The
YAML-package helpers/automations (gtx2_gridwatts_face.yaml, command routing, presence) migrate into
this integration as entities/services over subsequent cuts.
"""
from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv

from .const import DEFAULT_DIAL_ID, DEFAULT_MAX_W, DOMAIN, WATCHES, _UNSET
from .gridface import push_grid_face, resolve_holder

_LOGGER = logging.getLogger(__name__)

SERVICE_PUSH_FACE = "push_face"
PUSH_FACE_SCHEMA = vol.Schema(
    {
        vol.Required("watch"): vol.In(WATCHES),
        vol.Required("watts"): vol.Coerce(int),
        vol.Optional("dial_id", default=DEFAULT_DIAL_ID): vol.Coerce(int),
        vol.Optional("max_w", default=DEFAULT_MAX_W): vol.Coerce(int),
    }
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up GTX2 from a config entry — register the push_face service once."""

    async def _handle_push_face(call: ServiceCall) -> None:
        watch = call.data["watch"]
        holder = resolve_holder(hass, watch)
        if holder in _UNSET:
            _LOGGER.warning(
                "gtx2.push_face: no online node holds '%s' (sensor.gtx2_%s_holder) — skipping",
                watch, watch,
            )
            return
        await push_grid_face(
            hass,
            watch=watch,
            watts=call.data["watts"],
            dial_id=call.data["dial_id"],
            holder=holder,
            max_w=call.data["max_w"],
        )

    if not hass.services.has_service(DOMAIN, SERVICE_PUSH_FACE):
        hass.services.async_register(
            DOMAIN, SERVICE_PUSH_FACE, _handle_push_face, schema=PUSH_FACE_SCHEMA
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload — drop the service (single-instance integration: config_flow enforces one entry)."""
    hass.services.async_remove(DOMAIN, SERVICE_PUSH_FACE)
    return True
