"""Shared entity base."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, VERSION
from .coordinator import AcOptimiserCoordinator


class AcOptimiserEntity(CoordinatorEntity[AcOptimiserCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: AcOptimiserCoordinator, key: str, zone_id: str | None = None, zone_name: str | None = None) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self.zone_id = zone_id
        self._attr_unique_id = f"{entry.entry_id}_{zone_id + '_' if zone_id else ''}{key}"
        if zone_name:
            self._attr_translation_placeholders = {"zone": zone_name}
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="AC Optimiser",
            model="Shadow mode",
            sw_version=VERSION,
        )
