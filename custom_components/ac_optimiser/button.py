"""Nudge buttons: warmer / cooler for a while, and clear."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AcOptimiserConfigEntry
from .const import CONF_ZONE_ID, CONF_ZONE_NAME, DEFAULT_OPTIONS, OPT_NUDGE_HOURS
from .coordinator import AcOptimiserCoordinator
from .entity import AcOptimiserEntity


async def async_setup_entry(hass: HomeAssistant, entry: AcOptimiserConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coord = entry.runtime_data
    async_add_entities([ClearNudgesButton(coord, None, None), ResumeControlButton(coord)])
    for z in coord.zone_cfgs:
        zid, name = z[CONF_ZONE_ID], z[CONF_ZONE_NAME]
        entities: list[ButtonEntity] = [
            NudgeButton(coord, zid, name, +1.0),
            NudgeButton(coord, zid, name, -1.0),
            ClearNudgesButton(coord, zid, name),
        ]
        async_add_entities(entities, config_subentry_id=coord.zone_subentry[zid])


class NudgeButton(AcOptimiserEntity, ButtonEntity):
    def __init__(self, coord: AcOptimiserCoordinator, zone_id: str, name: str, delta: float) -> None:
        key = "nudge_warmer" if delta > 0 else "nudge_cooler"
        super().__init__(coord, key, zone_id, name)
        self._attr_translation_key = key
        self._attr_icon = "mdi:thermometer-plus" if delta > 0 else "mdi:thermometer-minus"
        self._delta = delta

    async def async_press(self) -> None:
        opts = self.coordinator.config_entry.options
        hours = float(opts.get(OPT_NUDGE_HOURS, DEFAULT_OPTIONS[OPT_NUDGE_HOURS]))
        self.coordinator.add_nudge(self._delta, hours, self.zone_id)
        await self.coordinator.async_refresh()


class ResumeControlButton(AcOptimiserEntity, ButtonEntity):
    """End a pause after a manual change and let the optimiser take over again now."""

    _attr_translation_key = "resume_control"
    _attr_icon = "mdi:play-circle-outline"

    def __init__(self, coord: AcOptimiserCoordinator) -> None:
        super().__init__(coord, "resume_control")

    async def async_press(self) -> None:
        await self.coordinator.async_resume_control()


class ClearNudgesButton(AcOptimiserEntity, ButtonEntity):
    _attr_icon = "mdi:thermometer-off"

    def __init__(self, coord: AcOptimiserCoordinator, zone_id: str | None, name: str | None) -> None:
        super().__init__(coord, "clear_nudges", zone_id, name)
        self._attr_translation_key = "clear_zone_nudges" if zone_id else "clear_nudges"

    async def async_press(self) -> None:
        self.coordinator.clear_nudges(self.zone_id)
        await self.coordinator.async_refresh()
