"""The per-cycle pipeline shared by the HA coordinator and the offline replay tool.

observe (learn) -> comfort bands -> energy context -> decide -> sample row
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .comfort import ComfortSettings, Nudge, active_nudges, comfort_band, next_schedule_change, prune_nudges
from .decision import Decision, DecisionSettings, DecisionState, decide
from .energy import EnergySettings, classify
from .heads import LagModel, SetpointLearner
from .solar import solar_proxy
from .thermal import Observation, ThermalLearner, ThermalModel
from .types import ComfortBand, Snapshot, WeatherPoint, ZoneReading

ACTIVE_MODES = ("heat", "cool", "dry")
AMBIGUOUS_MODES = ("heat_cool", "auto", "fan_only")


@dataclass
class EngineSettings:
    latitude: float
    longitude: float
    standby_w: float = 60.0
    comfort: ComfortSettings = field(default_factory=ComfortSettings)
    energy: EnergySettings = field(default_factory=EnergySettings)
    decision: DecisionSettings = field(default_factory=DecisionSettings)


@dataclass
class ZoneModels:
    thermal: ThermalLearner = field(default_factory=ThermalLearner)
    setpoint: SetpointLearner = field(default_factory=SetpointLearner)
    lag: LagModel = field(default_factory=LagModel)
    typical_kw: float = 1.0  # electrical kW this head draws when running (EWMA)

    def as_dict(self) -> dict[str, Any]:
        return {
            "thermal": self.thermal.model.as_dict(),
            "setpoint": self.setpoint.as_dict(),
            "lag": self.lag.as_dict(),
            "typical_kw": self.typical_kw,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ZoneModels:
        data = data or {}
        return cls(
            thermal=ThermalLearner(model=ThermalModel.from_dict(data.get("thermal"))),
            setpoint=SetpointLearner.from_dict(data.get("setpoint")),
            lag=LagModel.from_dict(data.get("lag")),
            typical_kw=float(data.get("typical_kw", 1.0)),
        )


@dataclass
class CycleResult:
    decision: Decision
    bands: dict[str, tuple[ComfortBand, bool]]
    drift: dict[str, list[tuple[datetime, float]]]
    learned: dict[str, float | None]  # zone -> thermal error learned this cycle (if any)
    sample: dict[str, Any]
    next_change: dict[str, datetime | None]


class Engine:
    def __init__(self, zone_ids: list[str], settings: EngineSettings) -> None:
        self.zone_ids = zone_ids
        self.settings = settings
        self.models: dict[str, ZoneModels] = {z: ZoneModels() for z in zone_ids}
        self.state = DecisionState()
        self.nudges: list[Nudge] = []

    # -- persistence ---------------------------------------------------------
    def models_dict(self) -> dict[str, Any]:
        return {z: m.as_dict() for z, m in self.models.items()}

    def load_models(self, data: dict[str, Any]) -> None:
        for z in self.zone_ids:
            if z in data:
                self.models[z] = ZoneModels.from_dict(data[z])

    def state_dict(self) -> dict[str, Any]:
        return {"decision": self.state.as_dict(), "nudges": [n.to_dict() for n in self.nudges]}

    def load_state(self, data: dict[str, Any]) -> None:
        self.state = DecisionState.from_dict(data.get("decision"))
        self.nudges = []
        for n in data.get("nudges", []):
            try:
                self.nudges.append(Nudge.from_dict(n))
            except (KeyError, TypeError, ValueError):
                continue

    # -- nudges ---------------------------------------------------------------
    def add_nudge(self, delta: float, hours: float, now: datetime, zone_id: str | None = None) -> None:
        self.nudges.append(Nudge(delta=delta, expires=now + timedelta(hours=hours), zone_id=zone_id, created=now))

    def clear_nudges(self, zone_id: str | None = None) -> None:
        self.nudges = [] if zone_id is None else [n for n in self.nudges if n.zone_id != zone_id]

    def zone_nudges(self, zone_id: str, now: datetime) -> list[Nudge]:
        return active_nudges(self.nudges, zone_id, now)

    # -- cycle ------------------------------------------------------------------
    def step(
        self,
        snap: Snapshot,
        schedules: dict[str, dict[str, Any] | None],
        cloud_now: float | None,
    ) -> CycleResult:
        now = snap.time
        s = self.settings
        self.nudges = prune_nudges(self.nudges, now)
        sun = solar_proxy(now, s.latitude, s.longitude, cloud_now)
        learned = self._learn(snap, sun)

        bands = {
            z.zone_id: comfort_band(
                z.zone_id,
                schedules.get(z.zone_id),
                now,
                s.comfort,
                occupied=snap.occupied,
                arriving=snap.arriving,
                nudges=self.nudges,
            )
            for z in snap.zones
        }
        energy = classify(snap.energy, now, s.energy)

        fallback = {}
        for z in snap.zones:
            est = self.models[z.zone_id].lag.estimate_room(self._lag_state(z, snap))
            fallback[z.zone_id] = (round(est, 2) if est is not None else None, "estimated from head sensor")

        drift_cache: dict[str, list[tuple[datetime, float]]] = {}

        def drift_fn(zone_id: str, horizon: timedelta) -> float | None:
            if not self.models[zone_id].thermal.model.confident:
                return None
            traj = drift_cache.get(zone_id) or self.predict_drift(snap, zone_id, sun_now=sun)
            drift_cache[zone_id] = traj
            target = now + horizon
            for t, v in traj:
                if t >= target:
                    return v
            return traj[-1][1] if traj else None

        decision = decide(
            snap,
            bands,
            energy,
            {z: m.setpoint for z, m in self.models.items()},
            self.state,
            s.decision,
            temp_override=fallback,
            drift=drift_fn,
            future_bands=self._future_bands(snap, schedules, bands),
            ac_rate=lambda zid, direction, temp: self.ac_rate(zid, direction, temp, snap, sun),
            home_bands={
                z.zone_id: comfort_band(
                    z.zone_id, schedules.get(z.zone_id), now, s.comfort, occupied=True, arriving=False, nudges=self.nudges
                )[0]
                for z in snap.zones
            },
        )
        drift = {z.zone_id: drift_cache.get(z.zone_id) or self.predict_drift(snap, z.zone_id, sun_now=sun) for z in snap.zones}
        next_change = {z: next_schedule_change(schedules.get(z), now) for z in self.zone_ids}
        sample = self._sample(snap, sun, cloud_now, decision, bands)
        return CycleResult(decision, bands, drift, learned, sample, next_change)

    def _future_bands(
        self, snap: Snapshot, schedules: dict[str, dict[str, Any] | None], current: dict[str, tuple[ComfortBand, bool]]
    ) -> dict[str, list[tuple[datetime, ComfortBand]]]:
        """Band change points over the pre-conditioning horizon (assuming presence stays as is)."""
        out: dict[str, list[tuple[datetime, ComfortBand]]] = {}
        horizon = self.settings.decision.precondition_horizon
        for z in snap.zones:
            prev = current[z.zone_id][0]
            changes = []
            t = snap.time
            while t < snap.time + horizon:
                t += timedelta(minutes=10)
                band, _ = comfort_band(
                    z.zone_id, schedules.get(z.zone_id), t, self.settings.comfort,
                    occupied=snap.occupied, arriving=snap.arriving, nudges=self.nudges,
                )
                if (band.low, band.high) != (prev.low, prev.high):
                    changes.append((t, band))
                    prev = band
            out[z.zone_id] = changes
        return out

    def ac_rate(self, zone_id: str, direction: str, temp: float, snap: Snapshot, sun: float) -> float | None:
        """Expected °C/h toward the target with this head running, from the learned model."""
        models = self.models[zone_id]
        model = models.thermal.model
        if not model.confident or snap.outdoor_temp is None:
            return 2.0  # conservative default until the model has learned
        k_out, k_sun, _, k_heat, k_cool, bias = model.theta
        passive = k_out * (snap.outdoor_temp - temp) + k_sun * sun + bias
        kw = models.typical_kw
        rate = (k_heat * kw + passive) if direction == "heat" else -(k_cool * kw + passive)
        return max(0.0, rate)

    # -- learning -------------------------------------------------------------
    def _running_kw(self, snap: Snapshot) -> float | None:
        if snap.energy.ac_power is None:
            return None
        return max(0.0, snap.energy.ac_power - self.settings.standby_w) / 1000

    def _lag_state(self, zone: ZoneReading, snap: Snapshot) -> str:
        mode = zone.head.hvac_mode or "off"
        kw = self._running_kw(snap)
        if mode not in ACTIVE_MODES or (kw is not None and kw < 0.05):
            return "idle"
        return "heat" if mode == "heat" else "cool"

    def _learn(self, snap: Snapshot, sun: float) -> dict[str, float | None]:
        kw = self._running_kw(snap)
        heads = {z.zone_id: z.head for z in snap.zones}
        active = [zid for zid, h in heads.items() if (h.hvac_mode or "off") in ACTIVE_MODES]
        ambiguous = any((h.hvac_mode or "off") in AMBIGUOUS_MODES for h in heads.values()) and (kw is None or kw > 0.05)
        unavailable = any(not h.available for h in heads.values())
        valid_power = not ambiguous and not unavailable and (kw is not None or not active)
        share = (kw or 0.0) / len(active) if active else 0.0

        results: dict[str, float | None] = {}
        temps = {z.zone_id: z.room_temp for z in snap.zones}
        for z in snap.zones:
            models = self.models[z.zone_id]
            state = self._lag_state(z, snap)
            models.lag.observe(snap.time, state, z.head.head_temp, z.room_temp)
            head_active = (z.head.hvac_mode or "off") in ACTIVE_MODES
            models.setpoint.observe(snap.time, z.head.hvac_mode, z.head.setpoint, z.room_temp, head_active and (kw or 0) > 0.05)

            others = [t for zid, t in temps.items() if zid != z.zone_id and t is not None]
            if z.room_temp is None or snap.outdoor_temp is None or not valid_power:
                results[z.zone_id] = models.thermal.observe(None)
                continue
            mode = z.head.hvac_mode or "off"
            if mode in ACTIVE_MODES and share > 0.15:
                models.typical_kw = 0.98 * models.typical_kw + 0.02 * share
            heat_kw = share if mode == "heat" else 0.0
            cool_kw = share if mode in ("cool", "dry") else 0.0
            obs = Observation(
                time=snap.time,
                room=z.room_temp,
                outdoor=snap.outdoor_temp,
                sun=sun,
                other=sum(others) / len(others) if others else z.room_temp,
                heat_kw=heat_kw,
                cool_kw=cool_kw,
            )
            results[z.zone_id] = models.thermal.observe(obs)
        return results

    # -- prediction ---------------------------------------------------------------
    def predict_drift(
        self, snap: Snapshot, zone_id: str, *, sun_now: float, horizon: timedelta = timedelta(hours=3)
    ) -> list[tuple[datetime, float]]:
        """Room temperature trajectory with the AC off."""
        zone = next((z for z in snap.zones if z.zone_id == zone_id), None)
        if zone is None or zone.room_temp is None or snap.outdoor_temp is None:
            return []
        others = [z.room_temp for z in snap.zones if z.zone_id != zone_id and z.room_temp is not None]
        other = sum(others) / len(others) if others else zone.room_temp
        model = self.models[zone_id].thermal.model
        step = timedelta(minutes=10)
        t = snap.time
        steps = []
        times = []
        while t < snap.time + horizon:
            t += step
            outdoor, cloud = _interp_weather(snap.forecast, t, snap.outdoor_temp)
            sun = solar_proxy(t, self.settings.latitude, self.settings.longitude, cloud)
            steps.append((step.total_seconds() / 3600, outdoor, sun, other, 0.0, 0.0))
            times.append(t)
        return list(zip(times, model.simulate(zone.room_temp, steps)))

    # -- logging --------------------------------------------------------------
    def _sample(
        self,
        snap: Snapshot,
        sun: float,
        cloud: float | None,
        decision: Decision,
        bands: dict[str, tuple[ComfortBand, bool]],
    ) -> dict[str, Any]:
        e = snap.energy
        row: dict[str, Any] = {
            "time": snap.time.isoformat(),
            "outdoor": snap.outdoor_temp,
            "outdoor_humidity": snap.outdoor_humidity,
            "cloud": cloud,
            "sun": round(sun, 3),
            "occupied": int(snap.occupied),
            "arriving": int(snap.arriving),
            "grid_w": e.grid_power,
            "pv_w": e.pv_power,
            "soc": e.battery_soc,
            "battery_w": e.battery_power,
            "ac_w": e.ac_power,
            "import_price": e.import_price,
            "feed_in_price": e.feed_in_price,
            "energy": decision.energy.category,
            "marginal_price": decision.energy.marginal_price,
            "proposed_mode": decision.mode.value,
        }
        for z in snap.zones:
            p = decision.zones[z.zone_id]
            band, economy = bands[z.zone_id]
            prefix = z.zone_id + "_"
            row.update(
                {
                    prefix + "room": z.room_temp,
                    prefix + "humidity": z.room_humidity,
                    prefix + "head_mode": z.head.hvac_mode,
                    prefix + "head_setpoint": z.head.setpoint,
                    prefix + "head_temp": z.head.head_temp,
                    prefix + "head_fan": z.head.fan_mode,
                    prefix + "band_low": band.low,
                    prefix + "band_high": band.high,
                    prefix + "target": round(p.target, 2),
                    prefix + "economy": int(economy),
                    prefix + "proposed_mode": p.hvac_mode,
                    prefix + "proposed_setpoint": p.setpoint,
                }
            )
        return row


def _interp_weather(forecast: list[WeatherPoint], when: datetime, fallback: float) -> tuple[float, float | None]:
    if not forecast:
        return fallback, None
    if when <= forecast[0].time:
        return forecast[0].temperature, forecast[0].cloud_coverage
    for a, b in zip(forecast, forecast[1:]):
        if a.time <= when <= b.time:
            span = (b.time - a.time).total_seconds() or 1
            f = (when - a.time).total_seconds() / span
            cloud = None
            if a.cloud_coverage is not None and b.cloud_coverage is not None:
                cloud = a.cloud_coverage + f * (b.cloud_coverage - a.cloud_coverage)
            return a.temperature + f * (b.temperature - a.temperature), cloud
    last = forecast[-1]
    return last.temperature, last.cloud_coverage
