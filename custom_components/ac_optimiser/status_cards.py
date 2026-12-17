"""Optimiser and room status cards (www/status-cards.js).

The script is loaded on every dashboard, like the schedule card. ``ac_optimiser/timeline`` gives a
card what it draws for the optimiser an entity belongs to: the timeline (core/timeline.py), the
prediction and the natural change. With a zone's entity it returns that zone only.

``ac_optimiser/history`` gives the dialog older times as it scrolls back: the points recorded with
the Decision sensor, as far back as the recorder keeps them. Before that, a room's dialog gets its
hourly statistics (``long_term``) and the optimiser's dialog the sample log (as does a room's without
the recorder).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from . import long_term
from .const import DOMAIN, VERSION
from .core.timeline import decision_points
from .report import STATIC_URL

_LOGGER = logging.getLogger(__name__)
CARDS_URL = f"{STATIC_URL}/status-cards.js?v={VERSION}"
_DATA_KEY = f"{DOMAIN}_status_cards_registered"
MAX_BACK_DAYS = 31  # how far back the dialog scrolls (MAX_BACK in the cards)


def _resolve(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> tuple[Any, str | None, str | None, str | None] | None:
    """The coordinator, zone, Decision sensor and Control status sensor for the entity in msg, or None after sending an error."""
    reg = er.async_get(hass)
    ent = reg.async_get(msg["entity_id"])
    entry = next((e for e in hass.config_entries.async_loaded_entries(DOMAIN) if ent and e.entry_id == ent.config_entry_id), None)
    if ent is None or entry is None:
        connection.send_error(msg["id"], "not_found", f"{msg['entity_id']} is not an AC Optimiser entity")
        return None
    coord = entry.runtime_data
    zone = next((z for z, sub in coord.zone_subentry.items() if sub == ent.config_subentry_id), None) if ent.config_subentry_id else None
    return coord, zone, reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_decision"), reg.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_control_status"
    )


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/timeline", vol.Required("entity_id"): str})
@callback
def _ws_timeline(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    found = _resolve(hass, connection, msg)
    if found is None:
        return
    coord, zone, decision, _ = found
    data = coord.card_data(zone)
    data["zone"] = zone
    data["decision_entity"] = decision  # the cards refetch when this entity updates (once per cycle)
    connection.send_result(msg["id"], data)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/history",
        vol.Required("entity_id"): str,
        vol.Required("start"): vol.Coerce(int),
        vol.Required("end"): vol.Coerce(int),
    }
)
@websocket_api.async_response
async def _ws_history(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Timeline points from start to end (unix seconds), and when the oldest data starts."""
    found = _resolve(hass, connection, msg)
    if found is None:
        return
    coord, zone, decision, control = found
    start, end = dt_util.as_local(dt_util.utc_from_timestamp(msg["start"])), dt_util.as_local(dt_util.utc_from_timestamp(msg["end"]))
    system, zones = [], {}
    try:
        system, zones = await recorded_points(hass, coord, decision, control, zone, start, end)
    except Exception:  # the dialog falls back to the sample log
        _LOGGER.debug("Could not read the Decision sensor's history", exc_info=True)
    first = system[0]["t"] if system else int(end.timestamp())
    older = first > start.timestamp() + 900  # older than the recorder keeps
    hours: dict[str, list[dict[str, Any]]] = {}
    oldest = None
    if zone is not None and "recorder" in hass.config.components:
        # A room: its hourly statistics, which HA keeps for good.
        try:
            if older:
                hours = await long_term.async_read_hours(hass, [zone], start, dt_util.utc_from_timestamp(first))
            oldest = await long_term.async_first_hour(hass, [zone], dt_util.now() - timedelta(days=MAX_BACK_DAYS))
        except Exception:
            _LOGGER.debug("Could not read the hourly statistics", exc_info=True)
    if zone is None or oldest is None:
        # The optimiser, or a room without hourly statistics (no recorder, or not written yet): the sample log.
        if older:
            old_system, old_zones = await hass.async_add_executor_job(coord.sample_history, start, dt_util.as_local(dt_util.utc_from_timestamp(first)), zone)
            system = old_system + system
            for zid, pts in old_zones.items():
                zones[zid] = pts + zones.get(zid, [])
        oldest = await hass.async_add_executor_job(coord.first_sample_time)
    if system and (oldest is None or system[0]["t"] < oldest):
        oldest = system[0]["t"]
    connection.send_result(msg["id"], {"system": system, "zones": zones, "hours": hours, "oldest": oldest})


async def recorded_points(
    hass: HomeAssistant, coord: Any, decision: str | None, control: str | None, zone: str | None, start: datetime, end: datetime
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Points from the recorded states of the Decision sensor, oldest first, one per cycle. States
    recorded before it carried its points also need the Control status sensor's state at the time.
    Read and decoded in the recorder's executor."""
    if decision is None or "recorder" not in hass.config.components:
        return [], {}
    from homeassistant.components.recorder import get_instance

    return await get_instance(hass).async_add_executor_job(
        _points, hass, coord.engine.settings.comfort, decision, control, zone, start, end
    )


def _points(
    hass: HomeAssistant, comfort: Any, decision: str, control: str | None, zone: str | None, start: datetime, end: datetime
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    from homeassistant.components.recorder import history

    ids = [decision] + ([control] if control else [])
    states = history.get_significant_states(hass, start, end, ids, significant_changes_only=False)  # every cycle, not only new headlines
    changes = [(st.last_updated.timestamp(), st.state) for st in states.get(control, [])] if control else []
    system: list[dict[str, Any]] = []
    zones: dict[str, list[dict[str, Any]]] = {}
    a, b = int(start.timestamp()), int(end.timestamp())
    i, status = 0, None
    for st in states.get(decision, []):
        when = st.last_updated.timestamp()
        while i < len(changes) and changes[i][0] <= when + 5:  # written in the same cycle, just after the decision
            status = changes[i][1]
            i += 1
        pts = decision_points(dict(st.attributes), comfort, status)
        if pts is None or not a <= pts[0]["t"] < b or (system and pts[0]["t"] <= system[-1]["t"]):
            continue
        system.append(pts[0])
        for zid, p in pts[1].items():
            if zone is None or zid == zone:
                zones.setdefault(zid, []).append(p)
    return system, zones


async def async_setup(hass: HomeAssistant) -> None:
    """Register the commands and load the cards on every dashboard. Once per HA run."""
    if hass.data.get(_DATA_KEY):
        return
    hass.data[_DATA_KEY] = True
    websocket_api.async_register_command(hass, _ws_timeline)
    websocket_api.async_register_command(hass, _ws_history)
    if getattr(hass, "http", None) is None or "frontend" not in hass.config.components:
        return
    try:
        from homeassistant.components.frontend import add_extra_js_url

        add_extra_js_url(hass, CARDS_URL)
    except Exception:  # the cards must never break the optimiser
        _LOGGER.warning("Could not load the status cards", exc_info=True)
