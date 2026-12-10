"""Master switch for active control.

v0.1 is shadow-only: the switch exists so dashboards and automations can refer to
a stable entity, but it refuses to turn on until the control path ships.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AcOptimiserConfigEntry
from .coordinator import AcOptimiserCoordinator
from .entity import AcOptimiserEntity


async def async_setup_entry(hass: HomeAssistant, entry: AcOptimiserConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([ControlSwitch(entry.runtime_data)])


class ControlSwitch(AcOptimiserEntity, SwitchEntity):
    _attr_translation_key = "control"
    _attr_icon = "mdi:robot-outline"
    _attr_is_on = False

    def __init__(self, coord: AcOptimiserCoordinator) -> None:
        super().__init__(coord, "control")

    async def async_turn_on(self, **kwargs: Any) -> None:
        raise HomeAssistantError(
            "Active control is not available in v0.1 — the optimiser is running in shadow mode (observe and propose only)."
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._attr_is_on = False
        self.async_write_ha_state()
