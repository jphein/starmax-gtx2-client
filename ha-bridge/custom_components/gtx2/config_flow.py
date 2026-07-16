"""Config flow for GTX2 — single-instance, no user config (services-only integration for now)."""
from __future__ import annotations

from homeassistant.config_entries import ConfigFlow

from .const import DOMAIN


class Gtx2ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Single-instance setup: one click adds the integration + its services."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="GTX2 Watch", data={})
        return self.async_show_form(step_id="user")
