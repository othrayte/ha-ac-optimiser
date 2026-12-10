"""Pre-fill the setup form from the user's Energy dashboard configuration.

Everything here is a *suggestion*: the user sees it filled in and can change or
clear it. Nothing is guessed when the Energy dashboard is ambiguous (e.g. two
batteries).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_AC_POWER,
    CONF_BATTERY_CHARGE,
    CONF_BATTERY_DISCHARGE,
    CONF_BATTERY_SOC,
    CONF_FEED_IN_FORECAST,
    CONF_FEED_IN_PRICE,
    CONF_GRID_INVERT,
    CONF_GRID_POWER,
    CONF_IMPORT_PRICE,
    CONF_PV_POWER,
)

_LOGGER = logging.getLogger(__name__)
AC_NAME = re.compile(r"\b(air ?con\w*|a/?c|hvac|heat ?pumps?|split ?system|climate)\b", re.IGNORECASE)


async def async_energy_preferences(hass: HomeAssistant) -> dict[str, Any] | None:
    """The Energy dashboard preferences, or None if it isn't configured."""
    try:
        from homeassistant.components.energy.data import async_get_manager  # noqa: PLC0415
    except ImportError:
        return None
    try:
        manager = await async_get_manager(hass)
    except Exception as err:  # noqa: BLE001 - suggestions must never break setup
        _LOGGER.debug("Energy preferences unavailable: %s", err)
        return None
    return manager.data


def suggestions_from_energy(hass: HomeAssistant, prefs: dict[str, Any] | None) -> dict[str, Any]:
    """Map Energy dashboard sources onto our config fields."""
    if not prefs:
        return {}
    out: dict[str, Any] = {}
    sources = prefs.get("energy_sources") or []
    grids = [s for s in sources if s.get("type") == "grid"]
    batteries = [s for s in sources if s.get("type") == "battery"]
    solars = [s for s in sources if s.get("type") == "solar"]

    if len(grids) == 1:
        grid = grids[0]
        # Energy's grid stat_rate is positive when importing, like ours. It is either the
        # user's sensor or one HA generated to normalise an inverted / two-sensor setup.
        if _exists(hass, grid.get("stat_rate")):
            out[CONF_GRID_POWER] = grid["stat_rate"]
            out[CONF_GRID_INVERT] = False
        if _exists(hass, grid.get("entity_energy_price")):
            out[CONF_IMPORT_PRICE] = grid["entity_energy_price"]
        if _exists(hass, grid.get("entity_energy_price_export")):
            out[CONF_FEED_IN_PRICE] = grid["entity_energy_price_export"]
            forecast = _sibling_forecast(hass, grid["entity_energy_price_export"])
            if forecast:
                out[CONF_FEED_IN_FORECAST] = forecast

    if len(batteries) == 1:
        bat = batteries[0]
        if _exists(hass, bat.get("stat_soc")):
            out[CONF_BATTERY_SOC] = bat["stat_soc"]
        pc = bat.get("power_config") or {}
        if _exists(hass, pc.get("stat_rate_from")) and _exists(hass, pc.get("stat_rate_to")):
            out[CONF_BATTERY_DISCHARGE] = pc["stat_rate_from"]
            out[CONF_BATTERY_CHARGE] = pc["stat_rate_to"]
        elif _exists(hass, bat.get("stat_rate")):
            # One signed sensor, positive when discharging: charge - discharge then has the right sign.
            out[CONF_BATTERY_DISCHARGE] = bat["stat_rate"]

    solar_rates = [s["stat_rate"] for s in solars if _exists(hass, s.get("stat_rate"))]
    if len(solar_rates) == 1:
        out[CONF_PV_POWER] = solar_rates[0]

    ac = [
        d["stat_rate"]
        for d in prefs.get("device_consumption") or []
        if _exists(hass, d.get("stat_rate")) and AC_NAME.search(_name(hass, d))
    ]
    if len(ac) == 1:
        out[CONF_AC_POWER] = ac[0]
    return out


def _exists(hass: HomeAssistant, entity_id: str | None) -> bool:
    return bool(entity_id) and hass.states.get(entity_id) is not None


def _name(hass: HomeAssistant, device: dict[str, Any]) -> str:
    if device.get("name"):
        return str(device["name"])
    st = hass.states.get(device.get("stat_rate") or "") or hass.states.get(device.get("stat_consumption") or "")
    return str(st.attributes.get("friendly_name", st.entity_id)) if st else ""


def _sibling_forecast(hass: HomeAssistant, price_entity: str) -> str | None:
    """A price-forecast sensor on the same device as the feed-in price (e.g. Amber)."""
    reg = er.async_get(hass)
    entry = reg.async_get(price_entity)
    price_state = hass.states.get(price_entity)
    if entry is None or entry.device_id is None or price_state is None:
        return None
    channel = price_state.attributes.get("channel_type")
    for other in er.async_entries_for_device(reg, entry.device_id):
        if other.entity_id == price_entity:
            continue
        st = hass.states.get(other.entity_id)
        if st is None or not isinstance(st.attributes.get("forecasts"), list):
            continue
        if channel is not None and st.attributes.get("channel_type") != channel:
            continue
        return other.entity_id
    return None
