"""Config flow: pick the shared entities, then one zone (config subentry) per AC head.

Each zone is its own subentry so it shows up as its own device and can be added,
reconfigured or removed later without touching the rest of the setup.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryData,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util import slugify

from .const import (
    CONF_AC_POWER,
    CONF_ADD_ANOTHER,
    CONF_ARRIVING,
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
    CONF_OUTDOOR_TEMP,
    CONF_PRESENCE,
    CONF_PV_POWER,
    CONF_ROOM_HUMIDITY,
    CONF_ROOM_TEMP,
    CONF_SCHEDULE,
    CONF_WEATHER,
    CONF_WEIGHT,
    CONF_ZONE_ID,
    CONF_ZONE_NAME,
    DEFAULT_OPTIONS,
    DOMAIN,
    OPT_AC_STANDBY_W,
    OPT_AWAY_WIDEN,
    OPT_DEFAULT_HIGH,
    OPT_DEFAULT_LOW,
    OPT_DRY_OFF,
    OPT_DRY_ON,
    OPT_HOME_TOLERANCE,
    OPT_IDEAL,
    OPT_MANUAL_PAUSE_H,
    OPT_NUDGE_HOURS,
    OPT_PRICE_SHIFT,
    OPT_RECOVER,
    OPT_SOAK_SHIFT,
    SUBENTRY_ZONE,
)
from .suggest import async_energy_preferences, suggestions_from_energy, zone_suggestions


def _entity(domain: str | list[str], device_class: str | None = None, multiple: bool = False) -> selector.EntitySelector:
    cfg: dict[str, Any] = {"domain": domain, "multiple": multiple}
    if device_class:
        cfg["device_class"] = device_class
    return selector.EntitySelector(selector.EntitySelectorConfig(**cfg))


GLOBAL_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME, default="AC Optimiser"): str,
        vol.Required(CONF_WEATHER): _entity("weather"),
        vol.Optional(CONF_OUTDOOR_TEMP): _entity("sensor", "temperature"),
        vol.Required(CONF_PRESENCE): _entity(["person", "zone", "binary_sensor", "device_tracker", "input_boolean"], multiple=True),
        vol.Optional(CONF_ARRIVING): _entity(["timer", "binary_sensor", "input_boolean"]),
        vol.Optional(CONF_GRID_POWER): _entity("sensor", "power"),
        vol.Optional(CONF_GRID_INVERT, default=False): bool,
        vol.Optional(CONF_PV_POWER): _entity("sensor", "power"),
        vol.Optional(CONF_BATTERY_SOC): _entity("sensor", "battery"),
        vol.Optional(CONF_BATTERY_CHARGE): _entity("sensor", "power"),
        vol.Optional(CONF_BATTERY_DISCHARGE): _entity("sensor", "power"),
        vol.Optional(CONF_AC_POWER): _entity("sensor", "power"),
        vol.Optional(CONF_IMPORT_PRICE): _entity("sensor"),
        vol.Optional(CONF_IMPORT_FORECAST): _entity("sensor"),
        vol.Optional(CONF_FEED_IN_PRICE): _entity("sensor"),
        vol.Optional(CONF_FEED_IN_FORECAST): _entity("sensor"),
    }
)

ZONE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_ZONE_NAME): str,
        vol.Required(CONF_CLIMATE): _entity("climate"),
        vol.Required(CONF_ROOM_TEMP): _entity("sensor", "temperature"),
        vol.Optional(CONF_ROOM_HUMIDITY): _entity("sensor", "humidity"),
        vol.Optional(CONF_SCHEDULE): _entity("schedule"),
        vol.Optional(CONF_WEIGHT, default=1.0): selector.NumberSelector(
            selector.NumberSelectorConfig(min=0.1, max=5, step=0.1, mode=selector.NumberSelectorMode.BOX)
        ),
    }
)
FIRST_ZONE_SCHEMA = ZONE_SCHEMA.extend({vol.Optional(CONF_ADD_ANOTHER, default=False): bool})


def _zone_error(zone: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, str]:
    """Zone names (their ids) and AC heads must be unique across the entry."""
    if any(z[CONF_ZONE_ID] == zone[CONF_ZONE_ID] for z in others):
        return {CONF_ZONE_NAME: "duplicate_zone"}
    if any(z[CONF_CLIMATE] == zone[CONF_CLIMATE] for z in others):
        return {CONF_CLIMATE: "duplicate_climate"}
    return {}


def _zones_of(entry: ConfigEntry, skip: str | None = None) -> list[dict[str, Any]]:
    return [dict(s.data) for sid, s in entry.subentries.items() if s.subentry_type == SUBENTRY_ZONE and sid != skip]


class AcOptimiserConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1
    MINOR_VERSION = 2  # 1.2: zones moved from entry.data["zones"] into subentries

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._zones: list[dict[str, Any]] = []

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._data = dict(user_input)
            return await self.async_step_zone()
        # Pre-fill what we can from the Energy dashboard; the user can change or clear any of it.
        suggested = suggestions_from_energy(self.hass, await async_energy_preferences(self.hass))
        return self.async_show_form(step_id="user", data_schema=self.add_suggested_values_to_schema(GLOBAL_SCHEMA, suggested))

    async def async_step_zone(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            zone = dict(user_input)
            add_another = zone.pop(CONF_ADD_ANOTHER, False)
            zone[CONF_ZONE_ID] = slugify(zone[CONF_ZONE_NAME])
            errors = _zone_error(zone, self._zones)
            if not errors:
                self._zones.append(zone)
                if add_another:
                    return await self.async_step_zone()
                await self.async_set_unique_id(slugify(self._data[CONF_NAME]))
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=self._data[CONF_NAME],
                    data=self._data,
                    options=dict(DEFAULT_OPTIONS),
                    subentries=[
                        ConfigSubentryData(data=z, subentry_type=SUBENTRY_ZONE, title=z[CONF_ZONE_NAME], unique_id=z[CONF_ZONE_ID])
                        for z in self._zones
                    ],
                )
        # Suggest the next unused head and the sensors/schedule in its area; on an error, keep what was entered.
        suggested = user_input or zone_suggestions(self.hass, [z[CONF_CLIMATE] for z in self._zones])
        return self.async_show_form(
            step_id="zone",
            data_schema=self.add_suggested_values_to_schema(FIRST_ZONE_SCHEMA, suggested),
            errors=errors,
            description_placeholders={"count": str(len(self._zones) + 1)},
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the shared inputs in place (zones have their own reconfigure)."""
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            return self.async_update_and_abort(entry, title=user_input[CONF_NAME], data=user_input)
        current = {**entry.data, CONF_NAME: entry.title}  # the title wins if it was renamed in the UI
        return self.async_show_form(step_id="reconfigure", data_schema=self.add_suggested_values_to_schema(GLOBAL_SCHEMA, current))

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_ZONE: ZoneSubentryFlow}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowHandler:
        return OptionsFlowHandler()


class ZoneSubentryFlow(ConfigSubentryFlow):
    """Add or change one AC head. The zone id is fixed once created so entity ids and history stay put."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        entry = self._get_entry()
        others = _zones_of(entry)
        errors: dict[str, str] = {}
        if user_input is not None:
            zone = {**user_input, CONF_ZONE_ID: slugify(user_input[CONF_ZONE_NAME])}
            errors = _zone_error(zone, others)
            if not errors:
                return self.async_create_entry(title=zone[CONF_ZONE_NAME], data=zone, unique_id=zone[CONF_ZONE_ID])
        suggested = user_input or zone_suggestions(self.hass, [z[CONF_CLIMATE] for z in others])
        return self.async_show_form(step_id="user", data_schema=self.add_suggested_values_to_schema(ZONE_SCHEMA, suggested), errors=errors)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        entry = self._get_entry()
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            zone = {**user_input, CONF_ZONE_ID: subentry.data[CONF_ZONE_ID]}
            others = _zones_of(entry, skip=subentry.subentry_id)
            # The id stays the same, but the new name must not collide with another zone's.
            errors = _zone_error({**zone, CONF_ZONE_ID: slugify(zone[CONF_ZONE_NAME])}, others)
            if not errors:
                return self.async_update_and_abort(entry, subentry, title=zone[CONF_ZONE_NAME], data=zone)
        suggested = user_input or dict(subentry.data)
        return self.async_show_form(
            step_id="reconfigure", data_schema=self.add_suggested_values_to_schema(ZONE_SCHEMA, suggested), errors=errors
        )


def _num(minimum: float, maximum: float, step: float, unit: str | None = None) -> selector.NumberSelector:
    cfg: dict[str, Any] = {"min": minimum, "max": maximum, "step": step, "mode": selector.NumberSelectorMode.BOX}
    if unit:
        cfg["unit_of_measurement"] = unit
    return selector.NumberSelector(selector.NumberSelectorConfig(**cfg))


class OptionsFlowHandler(OptionsFlow):
    """Tuning knobs. Saving reloads the entry via the update listener in __init__."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = {**DEFAULT_OPTIONS, **self.config_entry.options}
        schema = vol.Schema(
            {
                vol.Required(OPT_IDEAL, default=current[OPT_IDEAL]): _num(16, 28, 0.5, "°C"),
                vol.Required(OPT_DEFAULT_LOW, default=current[OPT_DEFAULT_LOW]): _num(10, 26, 0.5, "°C"),
                vol.Required(OPT_DEFAULT_HIGH, default=current[OPT_DEFAULT_HIGH]): _num(18, 32, 0.5, "°C"),
                vol.Required(OPT_AWAY_WIDEN, default=current[OPT_AWAY_WIDEN]): _num(0, 10, 0.5, "°C"),
                vol.Required(OPT_HOME_TOLERANCE, default=current[OPT_HOME_TOLERANCE]): _num(0, 5, 0.5, "°C"),
                vol.Required(OPT_RECOVER, default=current[OPT_RECOVER]): _num(0.3, 3, 0.1, "°C"),
                vol.Required(OPT_DRY_ON, default=current[OPT_DRY_ON]): _num(40, 90, 1, "%"),
                vol.Required(OPT_DRY_OFF, default=current[OPT_DRY_OFF]): _num(30, 85, 1, "%"),
                vol.Required(OPT_SOAK_SHIFT, default=current[OPT_SOAK_SHIFT]): _num(0, 4, 0.5, "°C"),
                vol.Required(OPT_PRICE_SHIFT, default=current[OPT_PRICE_SHIFT]): bool,
                vol.Required(OPT_NUDGE_HOURS, default=current[OPT_NUDGE_HOURS]): _num(0.5, 12, 0.5, "h"),
                # Empty: measured from the AC's power while every head is off.
                vol.Optional(OPT_AC_STANDBY_W, description={"suggested_value": current.get(OPT_AC_STANDBY_W)}): _num(0, 500, 1, "W"),
                vol.Required(OPT_MANUAL_PAUSE_H, default=current[OPT_MANUAL_PAUSE_H]): _num(0.25, 24, 0.25, "h"),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
