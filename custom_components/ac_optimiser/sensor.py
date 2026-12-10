"""Sensors: the decision and its reasons, per-zone proposals, learned models."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AcOptimiserConfigEntry
from .const import CONF_ZONE_ID, CONF_ZONE_NAME, VERSION
from .coordinator import AcOptimiserCoordinator
from .core.heads import TAUS_MIN
from .entity import AcOptimiserEntity


async def async_setup_entry(hass: HomeAssistant, entry: AcOptimiserConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coord = entry.runtime_data
    entities: list[SensorEntity] = [DecisionSensor(coord), ModeSensor(coord), EnergyPriceSensor(coord)]
    for z in coord.zone_cfgs:
        zid, name = z[CONF_ZONE_ID], z[CONF_ZONE_NAME]
        entities += [
            ProposedSetpointSensor(coord, zid, name),
            ComfortTargetSensor(coord, zid, name),
            DriftSensor(coord, zid, name),
            HeadModelSensor(coord, zid, name),
        ]
    async_add_entities(entities)


class DecisionSensor(AcOptimiserEntity, SensorEntity):
    """Headline of what the optimiser would do, with the full reasoning as attributes."""

    _attr_translation_key = "decision"
    _attr_icon = "mdi:head-cog-outline"

    def __init__(self, coord: AcOptimiserCoordinator) -> None:
        super().__init__(coord, "decision")

    @property
    def native_value(self) -> str:
        return self.coordinator.data.decision.headline[:255]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.coordinator.data.decision
        attrs = d.as_dict()
        attrs["shadow_mode"] = True
        attrs["version"] = VERSION
        attrs["actual"] = {z: self.coordinator.actual(z) for z in self.coordinator.engine.zone_ids}
        attrs["agrees_with_actual"] = {
            z: _agrees(p.hvac_mode, p.setpoint, attrs["actual"].get(z, {})) for z, p in d.zones.items()
        }
        attrs["next_schedule_change"] = {
            z: t.isoformat() if t else None for z, t in self.coordinator.data.next_change.items()
        }
        return attrs


def _agrees(mode: str, setpoint: float | None, actual: dict[str, Any]) -> bool | None:
    if not actual:
        return None
    if mode == "off":
        return actual.get("hvac_mode") == "off"
    return actual.get("hvac_mode") == mode and (setpoint is None or actual.get("setpoint") == setpoint)


class ModeSensor(AcOptimiserEntity, SensorEntity):
    _attr_translation_key = "mode"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["off", "heat", "cool", "dry"]
    _attr_icon = "mdi:hvac"

    def __init__(self, coord: AcOptimiserCoordinator) -> None:
        super().__init__(coord, "mode")

    @property
    def native_value(self) -> str:
        return self.coordinator.data.decision.mode.value


class EnergyPriceSensor(AcOptimiserEntity, SensorEntity):
    _attr_translation_key = "marginal_price"
    _attr_native_unit_of_measurement = "$/kWh"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 3
    _attr_icon = "mdi:cash-clock"

    def __init__(self, coord: AcOptimiserCoordinator) -> None:
        super().__init__(coord, "marginal_price")

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.decision.energy.marginal_price

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        e = self.coordinator.data.decision.energy
        return {"category": e.category, "free": e.free, "explanation": e.explanation, "stored_value": e.stored_value, **e.details}


class _ZoneSensor(AcOptimiserEntity, SensorEntity):
    def __init__(self, coord: AcOptimiserCoordinator, zone_id: str, name: str, key: str) -> None:
        super().__init__(coord, key, zone_id, name)

    @property
    def plan(self):
        return self.coordinator.data.decision.zones[self.zone_id]


class ProposedSetpointSensor(_ZoneSensor):
    _attr_translation_key = "proposed_setpoint"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_icon = "mdi:thermostat-auto"

    def __init__(self, coord: AcOptimiserCoordinator, zone_id: str, name: str) -> None:
        super().__init__(coord, zone_id, name, "proposed_setpoint")

    @property
    def native_value(self) -> float | None:
        return self.plan.setpoint

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs = self.plan.as_dict()
        attrs["actual"] = self.coordinator.actual(self.zone_id)
        return attrs


class ComfortTargetSensor(_ZoneSensor):
    _attr_translation_key = "comfort_target"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1

    def __init__(self, coord: AcOptimiserCoordinator, zone_id: str, name: str) -> None:
        super().__init__(coord, zone_id, name, "comfort_target")

    @property
    def native_value(self) -> float:
        """Preferred temperature (ideal or schedule target, clamped into the band, nudges applied)."""
        return round(self.coordinator.data.bands[self.zone_id][0].target, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        band, economy = self.coordinator.data.bands[self.zone_id]
        now = self.coordinator.data.decision.time
        nudges = self.coordinator.engine.zone_nudges(self.zone_id, now)
        nxt = self.coordinator.data.next_change.get(self.zone_id)
        return {
            "low": band.low,
            "high": band.high,
            "aiming_for": round(self.plan.target, 2) if self.plan.call else None,
            "economy": economy,
            "sources": band.notes,
            "nudges": [{"delta": n.delta, "until": n.expires.isoformat(), "zone": n.zone_id or "all"} for n in nudges],
            "next_schedule_change": nxt.isoformat() if nxt else None,
        }


class DriftSensor(_ZoneSensor):
    """Where the room is heading in 3 h with the AC off, from the learned thermal model."""

    _attr_translation_key = "drift_3h"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:home-thermometer-outline"

    def __init__(self, coord: AcOptimiserCoordinator, zone_id: str, name: str) -> None:
        super().__init__(coord, zone_id, name, "drift_3h")

    @property
    def native_value(self) -> float | None:
        traj = self.coordinator.data.drift.get(self.zone_id) or []
        return round(traj[-1][1], 2) if traj else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        model = self.coordinator.engine.models[self.zone_id].thermal.model
        traj = self.coordinator.data.drift.get(self.zone_id) or []
        return {
            "confident": model.confident,
            "training_samples": model.samples,
            "rate_rmse_c_per_h": round(model.rmse, 3),
            "parameters": model.describe(),
            "trajectory": [{"time": t.isoformat(), "temp": round(v, 2)} for t, v in traj[::3]],
        }


class HeadModelSensor(_ZoneSensor):
    """How the head's own sensor and setpoint relate to the room (learned)."""

    _attr_translation_key = "head_bias"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coord: AcOptimiserCoordinator, zone_id: str, name: str) -> None:
        super().__init__(coord, zone_id, name, "head_bias")

    @property
    def native_value(self) -> float | None:
        """Room minus head setpoint once settled, in the current system family (heat default)."""
        models = self.coordinator.engine.models[self.zone_id]
        fam = "cool" if self.coordinator.data.decision.mode.family == "cool" else "heat"
        return round(models.setpoint.bias[fam], 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        models = self.coordinator.engine.models[self.zone_id]
        lag = {}
        for state in ("idle", "heat", "cool"):
            best = models.lag.best(state)
            lag[state] = (
                {
                    "lag_minutes": best[0],
                    "room_minus_head": round(best[1], 2),
                    "residual": round(best[2], 2),
                    "better_than_ignoring_head": models.lag.informative(state),
                    "usable_as_fallback": models.lag.estimate_room(state) is not None,
                    "samples": models.lag.count.get(state, 0),
                }
                if best
                else {"samples": models.lag.count.get(state, 0)}
            )
        return {
            "setpoint_bias": {k: round(v, 2) for k, v in models.setpoint.bias.items()},
            "setpoint_samples": models.setpoint.count,
            "head_sensor": lag,
            "candidate_lags_min": list(TAUS_MIN),
        }
