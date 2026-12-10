"""AC Optimiser: one brain for a multi-head split system.

v0.1 runs in shadow mode: it learns and proposes, it never commands the AC.
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_DELTA,
    ATTR_HOURS,
    ATTR_ZONE,
    CONF_ZONE_ID,
    DEFAULT_OPTIONS,
    DOMAIN,
    OPT_NUDGE_HOURS,
    SERVICE_CLEAR_NUDGES,
    SERVICE_NUDGE,
)
from .coordinator import AcOptimiserCoordinator

PLATFORMS = [Platform.SENSOR, Platform.SWITCH, Platform.BUTTON]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type AcOptimiserConfigEntry = ConfigEntry[AcOptimiserCoordinator]

NUDGE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DELTA): vol.All(vol.Coerce(float), vol.Range(min=-3, max=3)),
        vol.Optional(ATTR_HOURS): vol.All(vol.Coerce(float), vol.Range(min=0.25, max=24)),
        vol.Optional(ATTR_ZONE): cv.string,
    }
)
CLEAR_SCHEMA = vol.Schema({vol.Optional(ATTR_ZONE): cv.string})


def _coordinators(hass: HomeAssistant) -> list[AcOptimiserCoordinator]:
    return [e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN)]


def _check_zone(coord: AcOptimiserCoordinator, zone: str | None) -> None:
    if zone is not None and zone not in [z[CONF_ZONE_ID] for z in coord.zone_cfgs]:
        raise ServiceValidationError(f"Unknown zone '{zone}'. Known zones: {', '.join(coord.engine.zone_ids)}")


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async def nudge(call: ServiceCall) -> None:
        zone = call.data.get(ATTR_ZONE)
        for coord in _coordinators(hass):
            _check_zone(coord, zone)
            hours = call.data.get(ATTR_HOURS) or coord.config_entry.options.get(OPT_NUDGE_HOURS, DEFAULT_OPTIONS[OPT_NUDGE_HOURS])
            coord.add_nudge(call.data[ATTR_DELTA], float(hours), zone)
            await coord.async_refresh()

    async def clear(call: ServiceCall) -> None:
        zone = call.data.get(ATTR_ZONE)
        for coord in _coordinators(hass):
            _check_zone(coord, zone)
            coord.clear_nudges(zone)
            await coord.async_refresh()

    async def get_dashboard(call: ServiceCall) -> ServiceResponse:
        from homeassistant.util.yaml import dump  # noqa: PLC0415

        from .dashboard import build_dashboard  # noqa: PLC0415

        coords = _coordinators(hass)
        wanted = call.data.get("config_entry_id")
        coord = next((c for c in coords if wanted in (None, c.config_entry.entry_id)), None)
        if coord is None:
            raise ServiceValidationError("No loaded AC Optimiser entry found")
        config = build_dashboard(hass, coord)
        return {"yaml": dump(config), "dashboard": config}

    hass.services.async_register(DOMAIN, SERVICE_NUDGE, nudge, schema=NUDGE_SCHEMA)
    hass.services.async_register(
        DOMAIN,
        "get_dashboard",
        get_dashboard,
        schema=vol.Schema({vol.Optional("config_entry_id"): cv.string}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(DOMAIN, SERVICE_CLEAR_NUDGES, clear, schema=CLEAR_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: AcOptimiserConfigEntry) -> bool:
    coordinator = AcOptimiserCoordinator(hass, entry)
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AcOptimiserConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
