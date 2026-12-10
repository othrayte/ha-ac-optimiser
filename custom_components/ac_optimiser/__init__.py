"""AC Optimiser: one brain for a multi-head split system.

Off by default it only learns and proposes; with "Active control" on it runs the heads.
"""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_DELTA,
    ATTR_HOURS,
    ATTR_ZONE,
    CONF_ZONE_ID,
    CONF_ZONE_NAME,
    CONF_ZONES,
    DEFAULT_OPTIONS,
    DOMAIN,
    OPT_NUDGE_HOURS,
    SERVICE_CLEAR_NUDGES,
    SERVICE_NUDGE,
    SUBENTRY_ZONE,
    VERSION,
)
from .coordinator import AcOptimiserCoordinator

_LOGGER = logging.getLogger(__name__)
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
    # The hub device first, so each zone's device can name it as its parent.
    hub = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="AC Optimiser",
        model="Optimiser",
        sw_version=VERSION,
    )
    coordinator.hub_device_id = hub.id
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Reconfigure, options and zone add/change/remove all land here: rebuild with the new settings.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: AcOptimiserConfigEntry) -> None:
    hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """1.1 -> 1.2: move the zone list out of entry.data into one subentry per AC head.

    Zone ids are kept, so entity unique ids (and with them entity ids, history and
    learned models) carry over; the entities just move onto a device per zone.
    """
    if entry.version > 1:
        return False
    if entry.minor_version < 2:
        data = dict(entry.data)
        for zone in data.pop(CONF_ZONES, []):
            hass.config_entries.async_add_subentry(
                entry,
                ConfigSubentry(data=zone, subentry_type=SUBENTRY_ZONE, title=zone[CONF_ZONE_NAME], unique_id=zone[CONF_ZONE_ID]),
            )
        hass.config_entries.async_update_entry(entry, data=data, minor_version=2)
        _LOGGER.info("Migrated %s to one subentry per zone", entry.title)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AcOptimiserConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
