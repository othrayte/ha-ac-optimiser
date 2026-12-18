"""Pre-fill the setup forms: energy fields from the Energy dashboard, zones from areas.

Everything here is a *suggestion*: the user sees it filled in and can change or
clear it. Nothing is guessed when the Energy dashboard is ambiguous (e.g. two
batteries).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_AC_POWER,
    CONF_BATTERY_CHARGE,
    CONF_BATTERY_DISCHARGE,
    CONF_BATTERY_SOC,
    CONF_CLIMATE,
    CONF_FEED_IN_FORECAST,
    CONF_FEED_IN_PRICE,
    CONF_GRID_INVERT,
    CONF_GRID_POWER,
    CONF_IMPORT_FORECAST,
    CONF_IMPORT_PRICE,
    CONF_PV_POWER,
    CONF_ROOM_HUMIDITY,
    CONF_ROOM_TEMP,
    CONF_SCHEDULE,
    CONF_ZONE_NAME,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)
AC_NAME = re.compile(r"\b(air ?con\w*|a/?c|hvac|heat ?pumps?|split ?system|climate)\b", re.IGNORECASE)


async def async_energy_preferences(hass: HomeAssistant) -> dict[str, Any] | None:
    """The Energy dashboard preferences, or None if it isn't configured."""
    try:
        from homeassistant.components.energy.data import async_get_manager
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
            forecast = _sibling_forecast(hass, grid["entity_energy_price"])
            if forecast:
                out[CONF_IMPORT_FORECAST] = forecast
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


def zone_suggestions(hass: HomeAssistant, used_climates: list[str]) -> dict[str, Any]:
    """Suggest the next unused AC head plus the room sensors and schedule that go with it."""
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    area_reg = ar.async_get(hass)

    def area_of(entity_id: str) -> str | None:
        entry = ent_reg.async_get(entity_id)
        if entry is None:
            return None
        if entry.area_id:
            return entry.area_id
        device = dev_reg.async_get(entry.device_id) if entry.device_id else None
        return device.area_id if device else None

    climates = sorted(
        (s for s in hass.states.async_all("climate") if s.entity_id not in used_climates),
        key=lambda s: (area_of(s.entity_id) is None, s.entity_id),
    )
    if not climates:
        return {}
    climate = climates[0]
    out: dict[str, Any] = {CONF_CLIMATE: climate.entity_id}
    area_id = area_of(climate.entity_id)
    area = area_reg.async_get_area(area_id) if area_id else None
    out[CONF_ZONE_NAME] = area.name if area else str(climate.attributes.get("friendly_name", climate.entity_id))
    if area is None:
        return out

    head = ent_reg.async_get(climate.entity_id)
    head_device = head.device_id if head else None
    candidates: dict[str, list[str]] = {"temperature": [], "humidity": []}
    for entry in ent_reg.entities.values():
        if entry.domain != "sensor" or entry.platform == DOMAIN or entry.disabled_by is not None:
            continue
        # Physical room sensors only: on a device, and not the AC head's own device.
        if entry.device_id is None or entry.device_id == head_device or area_of(entry.entity_id) != area_id:
            continue
        st = hass.states.get(entry.entity_id)
        device_class = (st.attributes.get("device_class") if st else None) or entry.device_class or entry.original_device_class
        if device_class in candidates:
            candidates[device_class].append(entry.entity_id)
    if len(candidates["temperature"]) == 1:
        out[CONF_ROOM_TEMP] = candidates["temperature"][0]
    if len(candidates["humidity"]) == 1:
        out[CONF_ROOM_HUMIDITY] = candidates["humidity"][0]

    names = {area.name.lower(), out[CONF_ZONE_NAME].lower()}
    schedules = [
        s.entity_id
        for s in hass.states.async_all("schedule")
        if area_of(s.entity_id) == area_id
        or any(n in str(s.attributes.get("friendly_name", s.entity_id)).lower() for n in names)
    ]
    if len(schedules) == 1:
        out[CONF_SCHEDULE] = schedules[0]
    return out
