"""Optimiser and room status cards (www/status-cards.js).

The script is loaded on every dashboard, like the schedule card. ``ac_optimiser/timeline`` gives a
card what it draws for the optimiser an entity belongs to: the timeline (core/timeline.py), the
prediction and the natural change. With a zone's entity it returns that zone only.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN, VERSION
from .report import STATIC_URL

_LOGGER = logging.getLogger(__name__)
CARDS_URL = f"{STATIC_URL}/status-cards.js?v={VERSION}"
_DATA_KEY = f"{DOMAIN}_status_cards_registered"


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/timeline", vol.Required("entity_id"): str})
@callback
def _ws_timeline(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    reg = er.async_get(hass)
    ent = reg.async_get(msg["entity_id"])
    entry = next((e for e in hass.config_entries.async_loaded_entries(DOMAIN) if ent and e.entry_id == ent.config_entry_id), None)
    if ent is None or entry is None:
        connection.send_error(msg["id"], "not_found", f"{msg['entity_id']} is not an AC Optimiser entity")
        return
    coord = entry.runtime_data
    zone = next((z for z, sub in coord.zone_subentry.items() if sub == ent.config_subentry_id), None) if ent.config_subentry_id else None
    data = coord.card_data(zone)
    data["zone"] = zone
    # The cards refetch when this entity updates (once per cycle).
    data["decision_entity"] = reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_decision")
    connection.send_result(msg["id"], data)


async def async_setup(hass: HomeAssistant) -> None:
    """Register the command and load the cards on every dashboard. Once per HA run."""
    if hass.data.get(_DATA_KEY):
        return
    hass.data[_DATA_KEY] = True
    websocket_api.async_register_command(hass, _ws_timeline)
    if getattr(hass, "http", None) is None or "frontend" not in hass.config.components:
        return
    try:
        from homeassistant.components.frontend import add_extra_js_url

        add_extra_js_url(hass, CARDS_URL)
    except Exception:  # the cards must never break the optimiser
        _LOGGER.warning("Could not load the status cards", exc_info=True)
