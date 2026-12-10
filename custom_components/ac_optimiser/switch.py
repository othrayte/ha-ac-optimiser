"""Master switch for active control.

Off (the default): the optimiser only observes and proposes.
On: it sends its plan to the heads. Turning it off stops commands straight away and
leaves the heads exactly as they are. The state is stored with the optimiser's other
state, so it survives restarts and reloads.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AcOptimiserConfigEntry
from .coordinator import AcOptimiserCoordinator
from .entity import AcOptimiserEntity


async def async_setup_entry(hass: HomeAssistant, entry: AcOptimiserConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([ControlSwitch(entry.runtime_data)])


class ControlSwitch(AcOptimiserEntity, SwitchEntity):
    _attr_translation_key = "control"
    _attr_icon = "mdi:robot-outline"

    def __init__(self, coord: AcOptimiserCoordinator) -> None:
        super().__init__(coord, "control")

    @property
    def is_on(self) -> bool:
        return self.coordinator.controller.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control(False)
