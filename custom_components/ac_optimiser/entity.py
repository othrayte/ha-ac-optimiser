"""Shared entity base."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, VERSION
from .coordinator import AcOptimiserCoordinator
from .report import REPORT_LINK


class AcOptimiserEntity(CoordinatorEntity[AcOptimiserCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: AcOptimiserCoordinator, key: str, zone_id: str | None = None, zone_name: str | None = None) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self.zone_id = zone_id
        self._attr_unique_id = f"{entry.entry_id}_{zone_id + '_' if zone_id else ''}{key}"
        if zone_id:
            # One device per AC head, hanging off the optimiser device.
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, f"{entry.entry_id}_{zone_id}")},
                name=f"{entry.title} {zone_name or zone_id}",
                manufacturer="AC Optimiser",
                model="Zone",
                sw_version=VERSION,
                configuration_url=REPORT_LINK,
                via_device_id=coordinator.hub_device_id,
            )
        else:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, entry.entry_id)},
                name=entry.title,
                manufacturer="AC Optimiser",
                model="Optimiser",
                sw_version=VERSION,
                configuration_url=REPORT_LINK,
            )
