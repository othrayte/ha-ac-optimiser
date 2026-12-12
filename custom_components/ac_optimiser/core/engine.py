"""The per-cycle pipeline shared by the HA coordinator and the offline replay tool.

observe (learn) -> comfort bands -> energy context -> decide -> sample row
"""

from __future__ import annotations

import copy
import itertools
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any

from .comfort import ComfortSettings, Nudge, active_nudges, comfort_band, next_schedule_change, prune_nudges
from .decision import Decision, DecisionSettings, DecisionState, decide
from .energy import EnergyContext, EnergySettings, classify
from .heads import LagModel, SetpointLearner
from .savings import SavingsTracker
from .solar import solar_proxy
from .thermal import Observation, ThermalLearner, ThermalModel
from .timeline import bands_for, plan_fields, system_point, zone_point
from .types import ComfortBand, Snapshot, WeatherPoint, ZoneReading

ACTIVE_MODES = ("heat", "cool", "dry")
PREDICTION_HORIZON = timedelta(hours=1)
RECOVERY_RATE_CAP = 3.0  # °C/h
MIN_RUNNING_KW = 0.1  # a running head never draws less than this (fan + minimum compressor)
DRY_MIN_KW = 0.3
MAX_HEAD_KW_FACTOR = 2.5
MAX_TWIN_STEP = timedelta(minutes=15)
PREDICTION_KEEP = 96  # resolved 1 h predictions kept per zone for the rolling error
AMBIGUOUS_MODES = ("heat_cool", "auto", "fan_only")
AHEAD = timedelta(hours=6)  # how far the cards' prediction runs
AHEAD_STEP = timedelta(minutes=10)
FREE_HOLD = timedelta(hours=1)  # free energy is assumed to last this long; nothing forecasts it


@dataclass
class EngineSettings:
    latitude: float
    longitude: float
    standby_w: float = 60.0
    zone_names: dict[str, str] = field(default_factory=dict)  # zone_id -> display name, for the headline
    comfort: ComfortSettings = field(default_factory=ComfortSettings)
    energy: EnergySettings = field(default_factory=EnergySettings)
    decision: DecisionSettings = field(default_factory=DecisionSettings)


HEAD_SAMPLES = 60  # per head state


@dataclass
class ZoneModels:
    thermal: ThermalLearner = field(default_factory=ThermalLearner)
    setpoint: SetpointLearner = field(default_factory=SetpointLearner)
    lag: LagModel = field(default_factory=LagModel)
    typical_kw: float = 1.0  # electrical kW this head draws when running (EWMA)
    # Room minus head reading, sampled every 30 min per head state, for the model report.
    head_samples: dict[str, list[float]] = field(default_factory=dict)
    head_sampled_at: datetime | None = None

    def note_head(self, when: datetime, state: str, head_temp: float | None, room: float | None) -> None:
        if head_temp is None or room is None:
            return
        if self.head_sampled_at is not None and when - self.head_sampled_at < timedelta(minutes=30):
            return
        self.head_sampled_at = when
        samples = self.head_samples.setdefault(state, [])
        self.head_samples[state] = [*samples[-(HEAD_SAMPLES - 1) :], round(room - head_temp, 2)]

    def as_dict(self) -> dict[str, Any]:
        return {
            "thermal": self.thermal.model.as_dict(),
            "setpoint": self.setpoint.as_dict(),
            "lag": self.lag.as_dict(),
            "typical_kw": self.typical_kw,
            "fit": self.thermal.recent,
            "head_samples": self.head_samples,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ZoneModels:
        data = data or {}
        fit = [r for r in data.get("fit") or [] if isinstance(r, list) and len(r) == 3]
        heads = {str(k): [float(x) for x in v][-HEAD_SAMPLES:] for k, v in (data.get("head_samples") or {}).items() if isinstance(v, list)}
        return cls(
            thermal=ThermalLearner(model=ThermalModel.from_dict(data.get("thermal")), recent=fit),
            setpoint=SetpointLearner.from_dict(data.get("setpoint")),
            lag=LagModel.from_dict(data.get("lag")),
            typical_kw=float(data.get("typical_kw", 1.0)),
            head_samples=heads,
        )


class PredictionCheck:
    """Checks the thermal model's 1 h AC-off prediction against what actually happened."""

    def __init__(self) -> None:
        self.pending: list[tuple[datetime, float, bool, float]] = []  # (due, predicted, ac_ran_meanwhile, start temp)
        self.errors: list[float] = []  # actual - predicted, most recent last (rolling window)
        self.baseline_errors: list[float] = []  # actual - start temp ("no change" forecast), same window
        self.count = 0  # all-time resolved predictions
        self.abs_sum = 0.0
        self.baseline_abs_sum = 0.0

    def note_ac(self, ran: bool) -> None:
        if ran:
            self.pending = [(due, pred, True, start) for due, pred, _, start in self.pending]

    def add(self, due: datetime, predicted: float, start: float) -> None:
        self.pending.append((due, predicted, False, start))

    def resolve(self, now: datetime, actual: float | None) -> None:
        keep = []
        for due, pred, ran, start in self.pending:
            if due > now:
                keep.append((due, pred, ran, start))
            elif not ran and actual is not None and now - due < timedelta(minutes=15):
                self.errors = (self.errors + [actual - pred])[-PREDICTION_KEEP:]
                self.baseline_errors = (self.baseline_errors + [actual - start])[-PREDICTION_KEEP:]
                self.count += 1
                self.abs_sum += abs(actual - pred)
                self.baseline_abs_sum += abs(actual - start)
        self.pending = keep

    @property
    def mae(self) -> float | None:
        return sum(abs(e) for e in self.errors) / len(self.errors) if self.errors else None

    @property
    def baseline_mae(self) -> float | None:
        return sum(abs(e) for e in self.baseline_errors) / len(self.baseline_errors) if self.baseline_errors else None

    @property
    def bias(self) -> float | None:
        return sum(self.errors) / len(self.errors) if self.errors else None

    def as_dict(self) -> dict[str, Any]:
        return {
            "errors": self.errors,
            "baseline_errors": self.baseline_errors,
            "count": self.count,
            "abs_sum": self.abs_sum,
            "baseline_abs_sum": self.baseline_abs_sum,
        }

    def load(self, data: dict[str, Any] | list[float]) -> None:
        if isinstance(data, list):  # v0.1.3 format
            self.errors = [float(e) for e in data][-PREDICTION_KEEP:]
            return
        self.errors = [float(e) for e in data.get("errors", [])][-PREDICTION_KEEP:]
        self.baseline_errors = [float(e) for e in data.get("baseline_errors", [])][-PREDICTION_KEEP:]
        self.count = int(data.get("count", 0))
        self.abs_sum = float(data.get("abs_sum", 0.0))
        self.baseline_abs_sum = float(data.get("baseline_abs_sum", 0.0))


class Twin:
    """Simulated rooms under the optimiser's own control (for the savings estimate)."""

    def __init__(self) -> None:
        self.temps: dict[str, float] = {}
        self.kw: dict[str, float] = {}
        self.modes: dict[str, str] = {}
        self.state = DecisionState()
        self.day: date | None = None
        self.last: datetime | None = None

    def reset(self) -> None:
        self.__init__()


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
        self.savings = SavingsTracker()
        self.twin = Twin()
        self.predictions: dict[str, PredictionCheck] = {z: PredictionCheck() for z in zone_ids}
        # While the optimiser is in control, "actual" is the optimiser, so potential savings would be noise.
        self.in_control = False

    # -- persistence ---------------------------------------------------------
    def models_dict(self) -> dict[str, Any]:
        return {z: m.as_dict() for z, m in self.models.items()}

    def load_models(self, data: dict[str, Any]) -> None:
        for z in self.zone_ids:
            if z in data:
                self.models[z] = ZoneModels.from_dict(data[z])

    def state_dict(self) -> dict[str, Any]:
        return {
            "decision": self.state.as_dict(),
            "nudges": [n.to_dict() for n in self.nudges],
            "savings": self.savings.as_dict(),
            "predictions": {z: p.as_dict() for z, p in self.predictions.items()},
        }

    def load_state(self, data: dict[str, Any]) -> None:
        self.state = DecisionState.from_dict(data.get("decision"))
        self.savings = SavingsTracker.from_dict(data.get("savings"))
        for z, pdata in (data.get("predictions") or data.get("prediction_errors") or {}).items():
            if z in self.predictions:
                self.predictions[z].load(pdata)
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

        future = self._future_bands(snap, schedules, bands)
        home = {
            z.zone_id: comfort_band(z.zone_id, schedules.get(z.zone_id), now, s.comfort, occupied=True, arriving=False, nudges=self.nudges)[0]
            for z in snap.zones
        }
        decision = decide(
            snap,
            bands,
            energy,
            {z: m.setpoint for z, m in self.models.items()},
            self.state,
            s.decision,
            temp_override=fallback,
            drift=drift_fn,
            future_bands=future,
            ac_rate=lambda zid, direction, temp: self.ac_rate(zid, direction, temp, snap, sun),
            home_bands=home,
            names=s.zone_names,
        )
        drift = {z.zone_id: drift_cache.get(z.zone_id) or self.predict_drift(snap, z.zone_id, sun_now=sun) for z in snap.zones}
        next_change = {z: next_schedule_change(schedules.get(z), now) for z in self.zone_ids}
        self._account(snap, decision, drift, sun, bands, energy, future, home)
        sample = self._sample(snap, sun, cloud_now, decision, bands)
        return CycleResult(decision, bands, drift, learned, sample, next_change)

    def proposed_kw(self, snap: Snapshot, decision: Decision, sun: float) -> dict[str, float]:
        """Electrical kW the proposal would draw, from the learned thermal model.

        For each head the proposal runs: the power that cancels the room's passive
        gain/loss plus a recovery toward the target over about an hour, divided by the
        learned heating/cooling effect per kW. Falls back to half the head's typical
        running power until the model is confident.
        """
        temps = {z.zone_id: z.room_temp for z in snap.zones}
        out: dict[str, float] = {}
        for z in snap.zones:
            plan = decision.zones[z.zone_id]
            out[z.zone_id] = 0.0
            if plan.hvac_mode == "off":
                continue
            models = self.models[z.zone_id]
            model = models.thermal.model
            t = plan.temp
            if not model.confident or t is None or snap.outdoor_temp is None:
                out[z.zone_id] = 0.5 * models.typical_kw
                continue
            k_out, k_sun, k_zone, k_heat, k_cool, bias = model.theta
            others = [v for zid, v in temps.items() if zid != z.zone_id and v is not None]
            other = sum(others) / len(others) if others else t
            passive = k_out * (snap.outdoor_temp - t) + k_sun * sun + k_zone * (other - t) + bias
            desired = max(-RECOVERY_RATE_CAP, min(RECOVERY_RATE_CAP, plan.target - t))  # °C/h, reach target in ~1 h
            if plan.hvac_mode == "heat":
                kw = (desired - passive) / max(k_heat, 0.2)
            else:  # cool and dry
                kw = (passive - min(desired, 0.0 if plan.hvac_mode == "dry" else desired)) / max(-k_cool, 0.2)
            kw = max(MIN_RUNNING_KW, min(MAX_HEAD_KW_FACTOR * models.typical_kw, kw))
            if plan.hvac_mode == "dry":
                kw = max(kw, DRY_MIN_KW)
            out[z.zone_id] = kw
        return out

    def _account(
        self,
        snap: Snapshot,
        decision: Decision,
        drift: dict[str, list[tuple[datetime, float]]],
        sun: float,
        bands: dict[str, tuple[ComfortBand, bool]],
        energy: EnergyContext,
        future: dict[str, list[tuple[datetime, ComfortBand]]],
        home: dict[str, ComfortBand],
    ) -> None:
        """Savings estimate (via the digital twin) and the 1 h prediction check."""
        kw = self._running_kw(snap)
        twin_kw = self._twin_step(snap, sun, bands, energy, future, home)
        if twin_kw is None or kw is None or self.in_control:
            self.savings.step(snap.time, None, 0.0, None)  # not estimating right now; just move the clock
        else:
            actual_out = _outside_band({z.zone_id: z.room_temp for z in snap.zones}, bands)
            twin_out = _outside_band(self.twin.temps, bands)
            self.savings.step(snap.time, kw, sum(twin_kw.values()), energy.marginal_price, actual_out, twin_out)

        # Without an AC meter, fall back to "any head in an active mode".
        ac_ran = kw > 0.05 if kw is not None else any((z.head.hvac_mode or "off") in ACTIVE_MODES for z in snap.zones)
        for z in snap.zones:
            check = self.predictions[z.zone_id]
            check.note_ac(ac_ran)
            check.resolve(snap.time, z.room_temp)
            traj = drift.get(z.zone_id) or []
            if self.models[z.zone_id].thermal.model.confident and traj:
                due = snap.time + PREDICTION_HORIZON
                value = next((v for t, v in traj if t >= due), None)
                if value is not None and z.room_temp is not None:
                    check.add(due, value, z.room_temp)

    def _twin_step(
        self,
        snap: Snapshot,
        sun: float,
        bands: dict[str, tuple[ComfortBand, bool]],
        energy: EnergyContext,
        future: dict[str, list[tuple[datetime, ComfortBand]]],
        home: dict[str, ComfortBand],
    ) -> dict[str, float] | None:
        """Advance the digital twin: each room as it would be if the optimiser had been in control.

        The twin runs the same decision logic on its own simulated room temperatures, moved by the
        learned thermal model with the power its own decisions imply. It is re-synced to the real
        rooms at local midnight (and whenever it can't run) so model error can't accumulate for long.
        Returns the twin's per-head electrical kW, or None when it can't estimate.
        """
        twin = self.twin
        now = snap.time
        if snap.outdoor_temp is None or any(
            z.room_temp is None or not self.models[z.zone_id].thermal.model.confident for z in snap.zones
        ):
            twin.reset()
            return None
        if twin.day != now.date() or set(twin.temps) != {z.zone_id for z in snap.zones}:
            twin.temps = {z.zone_id: z.room_temp for z in snap.zones}
            twin.day = now.date()
            twin.last = now
        # Advance from the previous update using the power decided then.
        if twin.last is not None and twin.kw:
            dt = now - twin.last
            if timedelta(0) < dt <= MAX_TWIN_STEP:
                hours = dt.total_seconds() / 3600
                temps = dict(twin.temps)
                for zid, t in temps.items():
                    model = self.models[zid].thermal.model
                    others = [v for k, v in temps.items() if k != zid]
                    other = sum(others) / len(others) if others else t
                    kw = twin.kw.get(zid, 0.0)
                    mode = twin.modes.get(zid, "off")
                    heat_kw = kw if mode == "heat" else 0.0
                    cool_kw = kw if mode in ("cool", "dry") else 0.0
                    rate = model.predict_rate([snap.outdoor_temp - t, sun, other - t, heat_kw, cool_kw, 1.0])
                    twin.temps[zid] = t + rate * hours
        twin.last = now
        twin_snap = replace(
            snap,
            zones=[replace(z, room_temp=round(twin.temps[z.zone_id], 3)) for z in snap.zones],
        )
        twin_decision = decide(
            twin_snap,
            bands,
            energy,
            {z: m.setpoint for z, m in self.models.items()},
            twin.state,
            self.settings.decision,
            future_bands=future,
            ac_rate=lambda zid, direction, temp: self.ac_rate(zid, direction, temp, twin_snap, sun),
            home_bands=home,
        )
        twin.kw = self.proposed_kw(twin_snap, twin_decision, sun)
        twin.modes = {z: p.hvac_mode for z, p in twin_decision.zones.items()}
        # Dry is open-loop in the twin (its drying never lowers the real humidity it reads), so leave it out.
        for zid, mode in twin.modes.items():
            if mode == "dry":
                twin.kw[zid] = 0.0
                twin.modes[zid] = "off"
        return twin.kw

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
            models.note_head(snap.time, state, z.head.head_temp, z.room_temp)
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

    def predict_ahead(
        self, snap: Snapshot, schedules: dict[str, dict[str, Any] | None], *, control: str, decision: Decision | None = None
    ) -> dict[str, Any]:
        """The cards' prediction: timeline points (see timeline.py) every 10 minutes for 6 hours.

        With control active this runs the decision logic on simulated rooms, like the twin, on a copy
        of the decision state so the real state (and with it what is sent to the AC) is untouched.
        With control off or paused it shows what happens if nothing changes: each head keeps its
        current mode and setpoint and runs as a thermostat. Room temperatures are left out unless
        every zone's thermal model is confident; the band and presence fields are always there.
        Assumes presence stays as it is, and free energy lasts at most ``FREE_HOLD``. ``decision`` is
        this cycle's real decision: the first step runs what it commanded.
        """
        s = self.settings
        now = snap.time
        confident = snap.outdoor_temp is not None and all(
            z.room_temp is not None and self.models[z.zone_id].thermal.model.confident for z in snap.zones
        )
        temps: dict[str, float] = {z.zone_id: z.room_temp for z in snap.zones} if confident else {}
        state = copy.deepcopy(self.state)
        energy_now = classify(snap.energy, now, s.energy)
        energy_later = replace(energy_now, free=False, category="unknown", explanation="not forecast")
        learners = {z: m.setpoint for z, m in self.models.items()}
        kw: dict[str, float] = {}
        modes: dict[str, str] = {}

        def thermostats(temps_now: dict[str, float]) -> None:
            """Control off or paused: each head keeps its mode and setpoint and runs until the room reaches it."""
            for z in snap.zones:
                mode = z.head.hvac_mode or "off"
                running = False
                if confident and mode in ACTIVE_MODES and z.head.setpoint is not None:
                    family = "heat" if mode == "heat" else "cool"
                    target = z.head.setpoint + self.models[z.zone_id].setpoint.bias.get(family, 0.0)
                    temp = temps_now[z.zone_id]
                    running = mode == "dry" or (temp < target if family == "heat" else temp > target)
                modes[z.zone_id] = mode if running else "off"
                kw[z.zone_id] = self.models[z.zone_id].typical_kw if running else 0.0

        if control != "active":
            thermostats(temps)
        elif decision is not None and confident:
            kw = self.proposed_kw(snap, decision, solar_proxy(now, s.latitude, s.longitude, _interp_weather(snap.forecast, now, snap.outdoor_temp)[1]))
            modes = {z: p.hvac_mode for z, p in decision.zones.items()}
        out: dict[str, Any] = {"system": [], "zones": {z.zone_id: [] for z in snap.zones}}
        t = now
        while t < now + AHEAD:
            t += AHEAD_STEP
            outdoor, cloud = _interp_weather(snap.forecast, t, snap.outdoor_temp) if snap.outdoor_temp is not None else (None, None)
            sun = solar_proxy(t, s.latitude, s.longitude, cloud)
            if confident:
                hours = AHEAD_STEP.total_seconds() / 3600
                prev = dict(temps)
                for zid, temp in prev.items():
                    others = [v for k, v in prev.items() if k != zid]
                    other = sum(others) / len(others) if others else temp
                    mode = modes.get(zid, "off")
                    heat_kw = kw.get(zid, 0.0) if mode == "heat" else 0.0
                    cool_kw = kw.get(zid, 0.0) if mode == "cool" else 0.0  # dry is left out, as in the twin
                    rate = self.models[zid].thermal.model.predict_rate([outdoor - temp, sun, other - temp, heat_kw, cool_kw, 1.0])
                    temps[zid] = temp + rate * hours
            sim = replace(
                snap,
                time=t,
                outdoor_temp=outdoor,
                zones=[replace(z, room_temp=round(temps[z.zone_id], 3) if confident else None) for z in snap.zones],
            )
            band_fields = {
                z.zone_id: bands_for(
                    z.zone_id, schedules.get(z.zone_id), t, s.comfort, occupied=snap.occupied, arriving=snap.arriving, nudges=self.nudges
                )
                for z in snap.zones
            }
            if control == "active":
                bands = {
                    z.zone_id: comfort_band(
                        z.zone_id, schedules.get(z.zone_id), t, s.comfort,
                        occupied=snap.occupied, arriving=snap.arriving, nudges=self.nudges,
                    )
                    for z in snap.zones
                }
                home = {
                    z.zone_id: comfort_band(z.zone_id, schedules.get(z.zone_id), t, s.comfort, occupied=True, arriving=False, nudges=self.nudges)[0]
                    for z in snap.zones
                }
                drift_cache: dict[str, list[tuple[datetime, float]]] = {}

                def drift_fn(
                    zone_id: str, horizon: timedelta, sim: Snapshot = sim, sun: float = sun, t: datetime = t, cache: dict = drift_cache
                ) -> float | None:
                    if not confident:
                        return None
                    if zone_id not in cache:
                        cache[zone_id] = self.predict_drift(sim, zone_id, sun_now=sun)
                    traj = cache[zone_id]
                    return next((v for when, v in traj if when >= t + horizon), traj[-1][1] if traj else None)

                step = decide(
                    sim,
                    bands,
                    energy_now if t - now <= FREE_HOLD else energy_later,
                    learners,
                    state,
                    s.decision,
                    drift=drift_fn,
                    future_bands=self._future_bands(sim, schedules, bands),
                    ac_rate=lambda zid, direction, temp, sim=sim, sun=sun: self.ac_rate(zid, direction, temp, sim, sun),
                    home_bands=home,
                )
                kw = self.proposed_kw(sim, step, sun)
                modes = {z: p.hvac_mode for z, p in step.zones.items()}
                out["system"].append(system_point(t, step, control))
                for z in snap.zones:
                    fields = plan_fields(step.zones[z.zone_id], step, control)
                    out["zones"][z.zone_id].append(zone_point(t, temps.get(z.zone_id), band_fields[z.zone_id], fields, None))
            else:
                thermostats(temps)
                for z in snap.zones:
                    out["zones"][z.zone_id].append(
                        zone_point(t, temps.get(z.zone_id), band_fields[z.zone_id], {}, (z.head.hvac_mode, z.head.setpoint))
                    )
                out["system"].append({"t": int(t.timestamp()), "c": control})
        return out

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
    for a, b in itertools.pairwise(forecast):
        if a.time <= when <= b.time:
            span = (b.time - a.time).total_seconds() or 1
            f = (when - a.time).total_seconds() / span
            cloud = None
            if a.cloud_coverage is not None and b.cloud_coverage is not None:
                cloud = a.cloud_coverage + f * (b.cloud_coverage - a.cloud_coverage)
            return a.temperature + f * (b.temperature - a.temperature), cloud
    last = forecast[-1]
    return last.temperature, last.cloud_coverage


def _outside_band(temps: dict[str, float | None], bands: dict[str, tuple[ComfortBand, bool]]) -> float:
    """Sum over zones of how far (°C) each room is outside its band right now."""
    total = 0.0
    for zid, t in temps.items():
        if t is None or zid not in bands:
            continue
        band = bands[zid][0]
        total += max(0.0, band.low - t) + max(0.0, t - band.high)
    return total
