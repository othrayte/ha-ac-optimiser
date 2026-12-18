"""Sensors: the decision and its reasons, per-zone proposals, learned models."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfPower, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import AcOptimiserConfigEntry
from .const import CONF_AC_POWER, CONF_ZONE_ID, CONF_ZONE_NAME, VERSION
from .coordinator import AcOptimiserCoordinator
from .core.heads import TAUS_MIN
from .entity import AcOptimiserEntity


async def async_setup_entry(hass: HomeAssistant, entry: AcOptimiserConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coord = entry.runtime_data
    currency = hass.config.currency
    entities: list[SensorEntity] = [
        DecisionSensor(coord),
        ModeSensor(coord),
        ControlStatusSensor(coord),
        EnergyPriceSensor(coord),
        PotentialSavingsSensor(coord, "potential_energy_savings", UnitOfEnergy.KILO_WATT_HOUR, SensorDeviceClass.ENERGY),
        PotentialSavingsSensor(coord, "potential_cost_savings", currency, SensorDeviceClass.MONETARY),
        _twin_power_sensor(hass, coord),
    ]
    async_add_entities(entities)
    for z in coord.zone_cfgs:
        zid, name = z[CONF_ZONE_ID], z[CONF_ZONE_NAME]
        async_add_entities(
            [
                ProposedSetpointSensor(coord, zid, name),
                ComfortTargetSensor(coord, zid, name),
                DriftSensor(coord, zid, name),
                HeadModelSensor(coord, zid, name),
                *_zone_value_sensors(coord, zid, name),
            ],
            config_subentry_id=coord.zone_subentry[zid],
        )


def _twin_power_sensor(hass: HomeAssistant, coord: AcOptimiserCoordinator) -> SensorEntity:
    """Twin AC power in the same unit as the configured AC meter, so the two overlay on one graph."""
    meter = hass.states.get(coord.cfg.get(CONF_AC_POWER) or "")
    unit = meter.attributes.get("unit_of_measurement") if meter else None
    unit = unit if unit in (UnitOfPower.WATT, UnitOfPower.KILO_WATT) else UnitOfPower.KILO_WATT
    scale = 1000.0 if unit == UnitOfPower.WATT else 1.0

    def get(c: AcOptimiserCoordinator) -> float | None:
        if not c.engine.twin.temps:
            return None
        return round(sum(c.engine.twin.kw.values()) * scale, 3)

    return _ValueSensor(
        coord, "twin_ac_power", get, unit=unit, device_class=SensorDeviceClass.POWER, precision=0 if scale > 1 else 2, icon="mdi:flash-outline"
    )


def _theta(c: AcOptimiserCoordinator, zid: str, i: int) -> float | None:
    model = c.engine.models[zid].thermal.model
    return model.theta[i] if model.samples > 0 else None


def _zone_value_sensors(coord: AcOptimiserCoordinator, zid: str, name: str) -> list[SensorEntity]:
    temp = {"unit": UnitOfTemperature.CELSIUS, "device_class": SensorDeviceClass.TEMPERATURE, "precision": 1}
    diag = {"entity_category": EntityCategory.DIAGNOSTIC}

    def band(i: int) -> Callable[[AcOptimiserCoordinator], float]:
        return lambda c: round(c.data.bands[zid][0].low if i == 0 else c.data.bands[zid][0].high, 2)

    def k(i: int, scale: float = 1.0) -> Callable[[AcOptimiserCoordinator], float | None]:
        def get(c: AcOptimiserCoordinator) -> float | None:
            v = _theta(c, zid, i)
            return None if v is None else round(v * scale, 3)

        return get

    def steady(heat: bool) -> Callable[[AcOptimiserCoordinator], float | None]:
        """°C/h the head moves the room while it keeps running (cooling as a positive number)."""

        def get(c: AcOptimiserCoordinator) -> float | None:
            model = c.engine.models[zid].thermal.model
            if model.samples == 0:
                return None
            return round(model.steady_heat if heat else -model.steady_cool, 3)

        return get

    def time_constant(c: AcOptimiserCoordinator) -> float | None:
        v = _theta(c, zid, 0)
        return None if not v else round(1 / v, 1)

    def pred(c: AcOptimiserCoordinator) -> float | None:
        mae = c.engine.predictions[zid].mae
        return None if mae is None else round(mae, 3)

    rate = "°C/h"
    return [
        _ValueSensor(coord, "band_low", band(0), zid, name, **temp, icon="mdi:thermometer-chevron-down"),
        _ValueSensor(coord, "band_high", band(1), zid, name, **temp, icon="mdi:thermometer-chevron-up"),
        _ValueSensor(
            coord, "twin_temperature", lambda c: round(c.engine.twin.temps[zid], 2) if zid in c.engine.twin.temps else None,
            zid, name, **temp, icon="mdi:home-thermometer-outline",
        ),
        _ValueSensor(coord, "heat_loss_time_constant", time_constant, zid, name, unit="h", precision=1, icon="mdi:home-clock", **diag),
        _ValueSensor(coord, "sun_gain", k(1), zid, name, unit=rate, precision=2, icon="mdi:weather-sunny", **diag),
        _ValueSensor(coord, "heating_effect", steady(True), zid, name, unit=rate, precision=2, icon="mdi:fire", **diag),
        _ValueSensor(coord, "cooling_effect", steady(False), zid, name, unit=rate, precision=2, icon="mdi:snowflake", **diag),
        _ValueSensor(
            coord, "model_error", lambda c: round(c.engine.models[zid].thermal.model.rmse, 3), zid, name,
            unit=rate, precision=2, icon="mdi:chart-bell-curve", **diag,
        ),
        _ValueSensor(
            coord, "prediction_error_1h", pred, zid, name, unit=UnitOfTemperature.CELSIUS, precision=2, icon="mdi:target",
            attrs=lambda c: _prediction_attrs(c, zid), **diag,
        ),
        _ValueSensor(
            coord, "heat_setpoint_bias", lambda c: round(c.engine.models[zid].setpoint.bias["heat"], 2), zid, name,
            unit=UnitOfTemperature.CELSIUS, precision=1, icon="mdi:thermostat", **diag,
        ),
        _ValueSensor(
            coord, "cool_setpoint_bias", lambda c: round(c.engine.models[zid].setpoint.bias["cool"], 2), zid, name,
            unit=UnitOfTemperature.CELSIUS, precision=1, icon="mdi:thermostat", **diag,
        ),
    ]


def _prediction_attrs(c: AcOptimiserCoordinator, zid: str) -> dict[str, Any]:
    p = c.engine.predictions[zid]

    def r(v: float | None) -> float | None:
        return None if v is None else round(v, 3)

    return {
        "recent_window": len(p.errors),
        "no_change_baseline_mae": r(p.baseline_mae),
        "bias": r(p.bias),
        "all_time_count": p.count,
        "all_time_mae": r(p.abs_sum / p.count) if p.count else None,
        "all_time_no_change_mae": r(p.baseline_abs_sum / p.count) if p.count else None,
        "pending": len(p.pending),
    }


class _ValueSensor(AcOptimiserEntity, SensorEntity):
    """A measurement read from the coordinator/engine; recorded so it can be graphed over time."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coord: AcOptimiserCoordinator,
        key: str,
        getter: Callable[[AcOptimiserCoordinator], float | None],
        zone_id: str | None = None,
        zone_name: str | None = None,
        *,
        unit: str | None = None,
        device_class: SensorDeviceClass | None = None,
        precision: int | None = None,
        icon: str | None = None,
        entity_category: EntityCategory | None = None,
        attrs: Callable[[AcOptimiserCoordinator], dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(coord, key, zone_id, zone_name)
        self._attr_translation_key = key
        self._getter = getter
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_suggested_display_precision = precision
        self._attr_icon = icon
        self._attr_entity_category = entity_category
        self._attrs = attrs

    @property
    def native_value(self) -> float | None:
        return self._getter(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self._attrs(self.coordinator) if self._attrs else None


class PotentialSavingsSensor(AcOptimiserEntity, SensorEntity):
    """What would change if the optimiser were in control (shadow mode only).

    Actual AC use is compared with a digital twin of each room driven by the optimiser's
    own decisions; see core/savings.py. Not called "saved" because nothing was controlled.
    """

    _attr_state_class = SensorStateClass.TOTAL

    def __init__(self, coord: AcOptimiserCoordinator, key: str, unit: str, device_class: SensorDeviceClass) -> None:
        super().__init__(coord, key)
        self._attr_translation_key = key
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_suggested_display_precision = 2
        self._attr_icon = "mdi:piggy-bank-outline" if device_class == SensorDeviceClass.MONETARY else "mdi:lightning-bolt-outline"
        self._energy = device_class == SensorDeviceClass.ENERGY

    def _value(self, t) -> float:
        return round(t.energy_saved if self._energy else t.money_saved, 3)

    @property
    def native_value(self) -> float:
        return self._value(self.coordinator.engine.savings.total)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sv = self.coordinator.engine.savings
        now = self.coordinator.data.decision.time

        def summary(t) -> dict[str, float]:
            return {
                "potential_savings": self._value(t),
                "actual_kwh": round(t.actual_kwh, 2),
                "optimiser_kwh": round(t.proposed_kwh, 2),
                "actual_cost": round(t.actual_cost, 2),
                "optimiser_cost": round(t.proposed_cost, 2),
                "actual_outside_band_deg_h": round(t.actual_discomfort, 1),
                "optimiser_outside_band_deg_h": round(t.proposed_discomfort, 1),
                "hours_covered": round(t.hours, 1),
            }

        return {
            "basis": "shadow estimate: actual AC use vs a simulated twin of each room under the optimiser's control",
            "since": sv.since.isoformat() if sv.since else None,
            "estimating_now": bool(self.coordinator.engine.twin.temps),
            "today": summary(sv.period(now, 1)),
            "last_7_days": summary(sv.period(now, 7)),
            "last_30_days": summary(sv.period(now, 30)),
            "total": summary(sv.total),
        }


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
        attrs["shadow_mode"] = not self.coordinator.controller.enabled
        attrs["version"] = VERSION
        attrs["actual"] = {z: self.coordinator.actual(z) for z in self.coordinator.engine.zone_ids}
        attrs["agrees_with_actual"] = {
            z: _agrees(p.hvac_mode, p.setpoint, attrs["actual"].get(z, {})) for z, p in d.zones.items()
        }
        attrs["next_schedule_change"] = {
            z: t.isoformat() if t else None for z, t in self.coordinator.data.next_change.items()
        }
        if self.coordinator.card_point:
            attrs["card_point"] = self.coordinator.card_point  # the status cards' history comes from the recorder
        return attrs


def _agrees(mode: str, setpoint: float | None, actual: dict[str, Any]) -> bool | None:
    if not actual:
        return None
    if mode == "off":
        return actual.get("hvac_mode") == "off"
    return actual.get("hvac_mode") == mode and (setpoint is None or actual.get("setpoint") == setpoint)


class ControlStatusSensor(AcOptimiserEntity, SensorEntity):
    """Whether the optimiser is running the AC, paused after a manual change, or off."""

    _attr_translation_key = "control_status"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_icon = "mdi:robot-outline"

    def __init__(self, coord: AcOptimiserCoordinator) -> None:
        super().__init__(coord, "control_status")
        self._attr_options = ["off", "active", "paused"]

    @property
    def native_value(self) -> str:
        return self.coordinator.controller.status(dt_util.now())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator.controller
        return {
            "paused_until": c.paused_until.isoformat() if c.paused_until and self.native_value == "paused" else None,
            "pause_reason": c.pause_reason if self.native_value == "paused" else None,
            "not_sent": c.notes,
            "recent": list(reversed(c.log[-10:])),
        }


class ModeSensor(AcOptimiserEntity, SensorEntity):
    _attr_translation_key = "mode"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_icon = "mdi:hvac"

    def __init__(self, coord: AcOptimiserCoordinator) -> None:
        super().__init__(coord, "mode")
        self._attr_options = ["off", "heat", "cool", "dry"]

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
        outlook = self.coordinator.engine.prices
        return {
            "category": e.category,
            "free": e.free,
            "explanation": e.explanation,
            "stored_value": e.stored_value,
            **e.details,
            "outlook_error": round(outlook.error, 4),
            "outlook_checks": outlook.checks,
        }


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
        """Room minus head setpoint once settled, for the family the system is in or last ran in
        (heat until it has run), so the value doesn't flip to the other family's whenever it stops."""
        engine = self.coordinator.engine
        models = engine.models[self.zone_id]
        fam = self.coordinator.data.decision.mode.family
        if fam == "off":
            fam = engine.state.last_active_family
        fam = "cool" if fam == "cool" else "heat"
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
