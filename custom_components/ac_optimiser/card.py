"""Comfort schedule card: the dashboard card and its editor dialog (www/schedule-card.js).

The script is loaded on every dashboard (no resource to add by hand). It reads and writes the
schedule helper itself, over the viewer's own websocket connection; these commands fill in what
only the optimiser knows:

- ``ac_optimiser/schedule_info``: the band used where a schedule has no block (the editor shows
  those gaps as their own blocks so saving doesn't change what the optimiser does).
- ``ac_optimiser/schedule_changed``: called after a save so the optimiser picks the new schedule
  up immediately, rather than at its next schedule refresh (editing a later block may change no state).
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import CONF_SCHEDULE, CONF_ZONE_NAME, DEFAULT_OPTIONS, DOMAIN, OPT_DEFAULT_HIGH, OPT_DEFAULT_LOW, VERSION
from .report import STATIC_URL

_LOGGER = logging.getLogger(__name__)
CARD_URL = f"{STATIC_URL}/schedule-card.js?v={VERSION}"
_DATA_KEY = f"{DOMAIN}_card_registered"


def _users(hass: HomeAssistant, entity_id: str) -> list[tuple[Any, dict[str, Any]]]:
    """(coordinator, zone config) for every loaded zone that takes its band from this schedule."""
    return [
        (e.runtime_data, z)
        for e in hass.config_entries.async_loaded_entries(DOMAIN)
        for z in e.runtime_data.zone_cfgs
        if z.get(CONF_SCHEDULE) == entity_id
    ]


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/schedule_info", vol.Required("entity_id"): str})
@callback
def _ws_schedule_info(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    users = _users(hass, msg["entity_id"])
    opts = {**DEFAULT_OPTIONS, **(users[0][0].config_entry.options if users else {})}
    connection.send_result(
        msg["id"],
        {
            "default_low": float(opts[OPT_DEFAULT_LOW]),
            "default_high": float(opts[OPT_DEFAULT_HIGH]),
            "zones": [z[CONF_ZONE_NAME] for _, z in users],
        },
    )


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/schedule_changed", vol.Required("entity_id"): str})
@websocket_api.async_response
async def _ws_schedule_changed(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    coords = {id(c): c for c, _ in _users(hass, msg["entity_id"])}.values()
    for coord in coords:
        coord.invalidate_schedules()
        await coord.async_request_refresh()
    connection.send_result(msg["id"], {"refreshed": len(coords)})


async def async_setup(hass: HomeAssistant) -> None:
    """Register the commands and load the card on every dashboard. Once per HA run."""
    if hass.data.get(_DATA_KEY):
        return
    hass.data[_DATA_KEY] = True
    websocket_api.async_register_command(hass, _ws_schedule_info)
    websocket_api.async_register_command(hass, _ws_schedule_changed)
    if getattr(hass, "http", None) is None or "frontend" not in hass.config.components:
        return
    try:
        from homeassistant.components.frontend import add_extra_js_url

        add_extra_js_url(hass, CARD_URL)  # served from the same static path as the model report
    except Exception:  # the card must never break the optimiser
        _LOGGER.warning("Could not load the schedule card", exc_info=True)
