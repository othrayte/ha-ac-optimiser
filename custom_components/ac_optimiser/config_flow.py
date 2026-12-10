"""Config flow: pick the entities once, add one zone per AC head."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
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
    CONF_ZONES,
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
    OPT_NUDGE_HOURS,
    OPT_RECOVER,
    OPT_SOAK_SHIFT,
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
        vol.Optional(CONF_ADD_ANOTHER, default=False): bool,
    }
)


class AcOptimiserConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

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
            if any(z[CONF_ZONE_ID] == zone[CONF_ZONE_ID] for z in self._zones):
                errors[CONF_ZONE_NAME] = "duplicate_zone"
            elif any(z[CONF_CLIMATE] == zone[CONF_CLIMATE] for z in self._zones):
                errors[CONF_CLIMATE] = "duplicate_climate"
            else:
                self._zones.append(zone)
                if add_another:
                    return await self.async_step_zone()
                data = {**self._data, CONF_ZONES: self._zones}
                await self.async_set_unique_id(slugify(data[CONF_NAME]))
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=data[CONF_NAME], data=data, options=dict(DEFAULT_OPTIONS))
        # Suggest the next unused head and the sensors/schedule in its area; on an error, keep what was entered.
        suggested = user_input or zone_suggestions(self.hass, [z[CONF_CLIMATE] for z in self._zones])
        return self.async_show_form(
            step_id="zone",
            data_schema=self.add_suggested_values_to_schema(ZONE_SCHEMA, suggested),
            errors=errors,
            description_placeholders={"count": str(len(self._zones) + 1)},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowHandler:
        return OptionsFlowHandler()


def _num(minimum: float, maximum: float, step: float, unit: str | None = None) -> selector.NumberSelector:
    cfg: dict[str, Any] = {"min": minimum, "max": maximum, "step": step, "mode": selector.NumberSelectorMode.BOX}
    if unit:
        cfg["unit_of_measurement"] = unit
    return selector.NumberSelector(selector.NumberSelectorConfig(**cfg))


class OptionsFlowHandler(OptionsFlowWithReload):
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
                vol.Required(OPT_NUDGE_HOURS, default=current[OPT_NUDGE_HOURS]): _num(0.5, 12, 0.5, "h"),
                vol.Required(OPT_AC_STANDBY_W, default=current[OPT_AC_STANDBY_W]): _num(0, 500, 5, "W"),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
