"""Constants for the GTX2 watch integration.

Scaffold (task #11) — the official HA home for the GTX2 watch surface that currently lives as
`/homeassistant/packages/gtx2_*.yaml` + the ha-bridge scripts. This first cut ships the
`gtx2.push_face` service (the chunked API-direct gauge push); helpers/automations migrate in later.
"""
from __future__ import annotations

DOMAIN = "gtx2"

# Watches the integration can target (mirrors input_select.gtx2_gridwatts_target for now).
WATCHES = ("daily", "spare", "watch3")

# Grid-watts gauge face (morpheus-gridbuild's arc-gauge, dial 25041) + JP's 0-12 kW arc scale.
DEFAULT_DIAL_ID = 25041
DEFAULT_MAX_W = 12000

# Raw bytes per chunk before base64. ~6 KB → ~8 KB base64, safely under the 32 KB ESPHome
# single-API-message cap (the reason we chunk rather than push the ~35 KB face in one arg).
RAW_CHUNK_BYTES = 6144

# The per-watch holder sensor exposed by the gtx2_gridwatts_face package (mirrors the cmd_route
# engine). Its state is the holding node prefix (e.g. "gtx2_office") or "none".
HOLDER_SENSOR = "sensor.gtx2_{watch}_holder"

# Node ESPHome service that reassembles + streams the chunked face: esphome.<holder>_<watch>_push_dial_chunk
CHUNK_SERVICE_DOMAIN = "esphome"
CHUNK_SERVICE_FMT = "{holder}_{watch}_push_dial_chunk"

_UNSET = ("none", "unknown", "unavailable", "", None)
