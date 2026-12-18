"""The per-cycle pipeline shared by the HA coordinator and the offline replay tool.

observe (learn) -> comfort bands -> energy context -> decide -> sample row
"""

from __future__ import annotations

import copy
import itertools
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any

from .comfort import ComfortSettings, Nudge, active_nudges, comfort_band, next_schedule_change, prune_nudges
from .decision import Decision, DecisionSettings, DecisionState, FreePlanFn, decide
from .despike import Despike
from .energy import EnergyContext, EnergySettings, classify
from .freeplan import FLAT, Step, plan_free, plan_price
from .heads import AT_SETPOINT, LagModel, SetpointLearner
from .hourly import Cycle, ZoneCycle
from .prices import LEAD, PriceOutlook
from .savings import SavingsTracker
from .solar import solar_proxy
from .thermal import MIN_RUNNING, Observation, ThermalLearner, ThermalModel
from .timeline import bands_for, plan_fields, system_point, zone_point
from .types import ComfortBand, EnergyReading, HeadState, Snapshot, WeatherPoint, ZoneReading

ACTIVE_MODES = ("heat", "cool", "dry")
RUNNING_KW = 0.05  # kW above standby: the AC is running
PREDICTION_HORIZON = timedelta(hours=1)
MAX_TWIN_STEP = timedelta(minutes=15)
PREDICTION_KEEP = 96  # resolved 1 h predictions kept per zone for the rolling error
AMBIGUOUS_MODES = ("heat_cool", "auto", "fan_only")
AHEAD = timedelta(hours=6)  # how far the cards' prediction runs
AHEAD_STEP = timedelta(minutes=10)
FREE_HOLD = timedelta(hours=1)  # free energy is assumed to last this long; nothing forecasts it
FREE_STEP = timedelta(minutes=15)  # the free energy planner's simulation step
FREE_HORIZON = timedelta(hours=24)  # and how far it looks: a stored degree fades over about a day
FREE_GAP = timedelta(minutes=30)  # a free period resumed within this is the same one (its aims and way are kept)
PRICE_HOLD = timedelta(hours=4)  # the most a price move is held for in the cards' prediction
SLOT = timedelta(minutes=5)  # one cycle: a head's running history is kept per slot
RUN_KEEP = timedelta(minutes=70)

# A head's recent running: (end of a 5-minute slot, heating 0..1, cooling 0..1), oldest first.
Runs = list[tuple[datetime, float, float]]


def add_run(runs: Runs, end: datetime, heating: float, cooling: float, length: timedelta = SLOT) -> Runs:
    """``runs`` with ``length`` of running (or not) ending at ``end``, one entry per slot, trimmed."""
    slots = max(1, round(length / SLOT))
    new = [(end - SLOT * (slots - 1 - i), heating, cooling) for i in range(slots)]
    return [r for r in runs if r[0] > end - RUN_KEEP] + new


def ran_before(runs: Runs, t: datetime) -> tuple[float, float]:
    """Share of the 30 minutes before the half hour ending at ``t`` (t-60 to t-30 min) that the head was
    heating and cooling: the model's "before" inputs. Slots not in ``runs`` count as not running."""
    window = [r for r in runs if t - timedelta(minutes=60) < r[0] <= t - timedelta(minutes=30)]
    slots = timedelta(minutes=30) / SLOT
    return min(1.0, sum(r[1] for r in window) / slots), min(1.0, sum(r[2] for r in window) / slots)


@dataclass
class EngineSettings:
    latitude: float
    longitude: float
    standby_w: float | None = None  # AC power with the compressor off; None: measured (``Standby``)
    zone_names: dict[str, str] = field(default_factory=dict)  # zone_id -> display name, for the headline
    comfort: ComfortSettings = field(default_factory=ComfortSettings)
    energy: EnergySettings = field(default_factory=EnergySettings)
    decision: DecisionSettings = field(default_factory=DecisionSettings)


HEAD_SAMPLES = 60  # per head state
# Bump whenever what is learned, or how, changes (the thermal model's shape, a learner's gates). Stored models
# from another version are rebuilt by replaying past inputs through the current code (``Engine.relearn``).
LEARN_VERSION = 3
RELEARN_DAYS = 30
STANDBY_KEEP = 288  # AC power readings with every head off: about a day of 5-minute cycles
STANDBY_DEFAULT_W = 10.0  # until there are readings


class Standby:
    """The AC's power with the compressor off, measured while every head is off: the median of the
    last ``STANDBY_KEEP`` such readings (a fan running on after a stop doesn't move it)."""

    def __init__(self, samples: list[float] | None = None) -> None:
        self.samples = list(samples or [])[-STANDBY_KEEP:]
        self.seen = 0  # readings taken since this was made

    def observe(self, snap: Snapshot) -> None:
        if snap.energy.ac_power is None or not snap.zones:
            return
        if all(z.head.available and (z.head.hvac_mode or "off") == "off" for z in snap.zones):
            self.samples = [*self.samples[-(STANDBY_KEEP - 1) :], round(float(snap.energy.ac_power), 1)]
            self.seen += 1

    def since(self, seen: int) -> list[float]:
        """The readings taken after the first ``seen``."""
        n = min(self.seen - seen, len(self.samples))
        return self.samples[-n:] if n > 0 else []

    @property
    def watts(self) -> float | None:
        if len(self.samples) < 12:
            return None
        ordered = sorted(self.samples)
        return ordered[len(ordered) // 2]


@dataclass
class Relearned:
    """Models learned again from past rows (see ``Engine.relearn``)."""

    models: dict[str, ZoneModels]
    standby: list[float]  # standby readings: the rows' ones, or the engine's if the rows had none
    standby_seen: int  # how many readings the engine had taken when it started: the ones after are newer
    rows: int


@dataclass
class ZoneModels:
    thermal: ThermalLearner = field(default_factory=ThermalLearner)
    setpoint: SetpointLearner = field(default_factory=SetpointLearner)
    lag: LagModel = field(default_factory=LagModel)
    typical_kw: float = 1.0  # electrical kW this head draws when running on its own (EWMA)
    runs: Runs = field(default_factory=list)  # its recent running, for the model's "before" inputs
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
            "learn_version": LEARN_VERSION,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ZoneModels:
        data = data or {}
        typical_kw = float(data.get("typical_kw", 1.0))
        model = ThermalModel.from_dict(data.get("thermal"), typical_kw)
        # Samples from the model's older shape (6 parameters) say nothing about this one.
        old_shape = len((data.get("thermal") or {}).get("theta") or []) == 6
        fit = [] if old_shape else [r for r in data.get("fit") or [] if isinstance(r, list) and len(r) == 3]
        heads = {str(k): [float(x) for x in v][-HEAD_SAMPLES:] for k, v in (data.get("head_samples") or {}).items() if isinstance(v, list)}
        learner = ThermalLearner(model=model, recent=fit)
        learner.check()
        return cls(
            thermal=learner,
            setpoint=SetpointLearner.from_dict(data.get("setpoint")),
            lag=LagModel.from_dict(data.get("lag")),
            typical_kw=typical_kw,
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
        self.runs: dict[str, Runs] = {}
        self.state = DecisionState()
        self.free_aims: dict[str, tuple[float | None, str | None]] = {}
        self.price_moves: dict[str, tuple[str, float] | None] = {}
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
        self.despike = Despike()  # room readings that jump too far, left out (``clean``)
        self.free_aims: dict[str, tuple[float | None, str | None]] = {}  # zone -> (free energy aim, way) last cycle
        self.prices = PriceOutlook()  # what a kWh is likely to cost later today
        self.price_moves: dict[str, tuple[str, float] | None] = {}  # zone -> the price move chosen last cycle
        self.free_ended: datetime | None = None  # when energy stopped being free
        self.nudges: list[Nudge] = []
        self.savings = SavingsTracker()
        self.twin = Twin()
        self.predictions: dict[str, PredictionCheck] = {z: PredictionCheck() for z in zone_ids}
        self.standby = Standby()
        # Zones whose stored models are missing or were learned by another version: to relearn from past inputs.
        self.stale: set[str] = set(zone_ids)
        # While the optimiser is in control, "actual" is the optimiser, so potential savings would be noise.
        self.in_control = False

    # -- persistence ---------------------------------------------------------
    def models_dict(self) -> dict[str, Any]:
        # A zone not yet relearned isn't marked as this version's, so the next start tries again.
        return {z: m.as_dict() | ({"learn_version": None} if z in self.stale else {}) for z, m in self.models.items()}

    def load_models(self, data: dict[str, Any]) -> None:
        for z in self.zone_ids:
            if z in data:
                self.models[z] = ZoneModels.from_dict(data[z])
                if data[z].get("learn_version") == LEARN_VERSION:
                    self.stale.discard(z)

    def relearn(self, rows: list[dict[str, str]], zone_ids: set[str]) -> Relearned:
        """Learn ``zone_ids`` again from the start by replaying rows of the sample log's format (oldest
        first) through the current learning code, so a change to what or how it learns keeps what the past
        taught it. The standby power readings are taken from the rows too. Learns into new models and changes nothing
        here, so cycles can carry on meanwhile: ``adopt`` puts the result in place."""
        scratch = copy.copy(self)
        scratch.models = {**self.models, **{z: ZoneModels() for z in zone_ids}}
        scratch.standby = Standby()  # the rows cover the time the stored readings came from
        seen, stored = self.standby.seen, list(self.standby.samples)
        used = 0
        despike = Despike()
        for row in rows:
            snap = snapshot_from_sample(row, self.zone_ids)
            if snap is None:
                continue
            snap = despike.clean(snap)
            scratch.standby.observe(snap)
            sun = _f(row.get("sun"))
            if sun is None:
                sun = solar_proxy(snap.time, self.settings.latitude, self.settings.longitude, _f(row.get("cloud")))
            scratch._learn(snap, sun, only=zone_ids)
            used += 1
        return Relearned({z: scratch.models[z] for z in zone_ids}, scratch.standby.samples or stored, seen, used)

    def adopt(self, relearned: Relearned) -> None:
        """Use relearned models in place of the ones learned meanwhile, and the rebuilt standby readings
        followed by those taken meanwhile."""
        self.models.update(relearned.models)
        self.standby = Standby(relearned.standby + self.standby.since(relearned.standby_seen))
        self.stale -= set(relearned.models)

    def state_dict(self) -> dict[str, Any]:
        return {
            "decision": self.state.as_dict(),
            "nudges": [n.to_dict() for n in self.nudges],
            "savings": self.savings.as_dict(),
            "predictions": {z: p.as_dict() for z, p in self.predictions.items()},
            "standby": self.standby.samples,
            "prices": self.prices.as_dict(),
        }

    def load_state(self, data: dict[str, Any]) -> None:
        self.state = DecisionState.from_dict(data.get("decision"))
        self.savings = SavingsTracker.from_dict(data.get("savings"))
        self.prices = PriceOutlook.from_dict(data.get("prices"))
        try:
            self.standby = Standby([float(v) for v in data.get("standby") or []])
        except (TypeError, ValueError):
            self.standby = Standby()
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
        self.standby.observe(snap)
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
        self.prices.observe(now, energy)
        ahead = self.prices.expect(now, now + LEAD, energy, snap.energy)
        if ahead is not None:
            self.prices.note(now, ahead[0])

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
        if energy.free:
            self.free_ended = None
        elif self.free_ended is None:
            self.free_ended = now
        elif now - self.free_ended > FREE_GAP:
            self.free_aims.clear()  # a new free period starts afresh
            self.twin.free_aims.clear()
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
            free_plan=self.free_planner(snap, schedules, self.free_aims) if energy.free else None,
            price_plan=None if energy.free else self.price_planner(snap, schedules, energy, self.price_moves),
        )
        drift = {z.zone_id: drift_cache.get(z.zone_id) or self.predict_drift(snap, z.zone_id, sun_now=sun) for z in snap.zones}
        next_change = {z: next_schedule_change(schedules.get(z), now) for z in self.zone_ids}
        self._account(snap, decision, drift, sun, bands, energy, future, home, schedules)
        sample = self._sample(snap, sun, cloud_now, decision, bands)
        return CycleResult(decision, bands, drift, learned, sample, next_change)

    def proposed_kw(self, snap: Snapshot, decision: Decision, sun: float) -> dict[str, float]:
        """Electrical kW the proposal would draw: each running head at the power it typically draws
        when running on its own (the outdoor unit sets its power by the load, which the model doesn't
        predict). ``sun`` is unused, kept for the callers."""
        return {z.zone_id: 0.0 if decision.zones[z.zone_id].hvac_mode == "off" else self.models[z.zone_id].typical_kw for z in snap.zones}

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
        schedules: dict[str, dict[str, Any] | None] | None = None,
    ) -> None:
        """Savings estimate (via the digital twin) and the 1 h prediction check."""
        kw = self._running_kw(snap)
        twin_kw = self._twin_step(snap, sun, bands, energy, future, home, schedules)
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
            if traj:  # checked before the model is confident too, so its error shows while it learns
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
        schedules: dict[str, dict[str, Any] | None] | None = None,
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
            twin.runs = {z.zone_id: list(self.models[z.zone_id].runs) for z in snap.zones}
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
                    on = twin.kw.get(zid, 0.0) > 0
                    mode = twin.modes.get(zid, "off")
                    heating, cooling = float(on and mode == "heat"), float(on and mode == "cool")
                    runs = twin.runs.get(zid, [])
                    rate = model.rate(t, snap.outdoor_temp, sun, other, heating, cooling, *ran_before(runs, now))
                    twin.temps[zid] = t + rate * hours
                    twin.runs[zid] = add_run(runs, now, heating, cooling, dt)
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
            free_plan=self.free_planner(twin_snap, schedules or {}, twin.free_aims, runs=twin.runs) if energy.free else None,
            price_plan=None if energy.free else self.price_planner(twin_snap, schedules or {}, energy, twin.price_moves, runs=twin.runs),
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
        """Band change points over the pre-conditioning horizon (assuming presence stays as is), to the minute."""
        out: dict[str, list[tuple[datetime, ComfortBand]]] = {}
        horizon = self.settings.decision.precondition_horizon
        step = timedelta(minutes=10)
        for z in snap.zones:

            def band_at(t: datetime, zid: str = z.zone_id) -> ComfortBand:
                return comfort_band(
                    zid, schedules.get(zid), t, self.settings.comfort, occupied=snap.occupied, arriving=snap.arriving, nudges=self.nudges
                )[0]

            prev = current[z.zone_id][0]
            changes = []
            t = snap.time
            while t < snap.time + horizon:
                t += step
                band = band_at(t)
                if (band.low, band.high) != (prev.low, prev.high):
                    # Blocks start on whole minutes (a nudge ends within one): find the minute it changed.
                    m = (t - step).replace(second=0, microsecond=0) + timedelta(minutes=1)
                    while m < t and (band_at(m).low, band_at(m).high) == (prev.low, prev.high):
                        m += timedelta(minutes=1)
                    when = min(m, t)
                    changes.append((when, band_at(when) if when < t else band))
                    prev = band
            out[z.zone_id] = changes
        return out

    def free_planner(
        self,
        snap: Snapshot,
        schedules: dict[str, dict[str, Any] | None],
        last: dict[str, tuple[float | None, str | None]],
        *,
        runs: dict[str, Runs] | None = None,
        free_for: timedelta = FREE_HOLD,
    ) -> FreePlanFn:
        """``decide``'s ``free_plan`` for this snapshot: the use of free energy ``freeplan`` picks, for zones
        whose thermal model is confident (others get None: the simple rules). Free energy is taken to last
        ``free_for``. ``last``: zone -> (the aim chosen last cycle, the way the head was last turned), updated. ``runs``: the heads' recent
        running (default: the real heads')."""
        steps: dict[str, list[Step]] = {}
        free_steps = max(1, round(free_for / FREE_STEP))

        def plan(zone_id: str, temp: float, running: str | None) -> tuple[str | None, float | None] | None:
            models = self.models.get(zone_id)
            if models is None or snap.outdoor_temp is None or not models.thermal.model.confident:
                return None
            if zone_id not in steps:
                history = runs.get(zone_id, models.runs) if runs is not None else models.runs
                steps[zone_id] = self._free_steps(snap, schedules, zone_id, history)
            last_aim, last_call = last.get(zone_id, (None, None))
            choice = plan_free(
                models.thermal.model, temp, steps[zone_id], free_steps,
                running=running, recover=self.settings.decision.recover, last_aim=last_aim, last_call=last_call,
            )
            last[zone_id] = (choice.aim, choice.call or last_call)
            return choice.call, choice.aim

        return plan

    def price_planner(
        self,
        snap: Snapshot,
        schedules: dict[str, dict[str, Any] | None],
        energy: EnergyContext,
        last: dict[str, tuple[str, float] | None],
        *,
        runs: dict[str, Runs] | None = None,
    ) -> FreePlanFn | None:
        """``decide``'s ``price_plan`` for this snapshot (see ``freeplan.plan_price``), or None when price
        shifting is off. Zones whose model isn't confident, or with no prices to go on, are left alone.
        ``last``: zone -> the move chosen last cycle, updated."""
        if not self.settings.decision.price_shift:
            return None
        steps: dict[str, list[Step]] = {}
        prices: list[tuple[float, float]] | None = None
        priced = False

        def plan(zone_id: str, temp: float, running: str | None) -> tuple[str | None, float | None] | None:
            nonlocal prices, priced
            models = self.models.get(zone_id)
            if models is None or snap.outdoor_temp is None or not models.thermal.model.confident:
                return None
            if zone_id not in steps:
                history = runs.get(zone_id, models.runs) if runs is not None else models.runs
                steps[zone_id] = self._free_steps(snap, schedules, zone_id, history)
            if not priced:
                priced = True
                expected = [self.prices.expect(snap.time, snap.time + FREE_STEP * i, energy, snap.energy) for i in range(len(steps[zone_id]))]
                prices = None if any(e is None for e in expected) else [e for e in expected if e is not None]
            if prices is None:
                return None
            choice = plan_price(
                models.thermal.model, temp, steps[zone_id], prices,
                kw=models.typical_kw, running=running, recover=self.settings.decision.recover,
                overshoot=self.settings.decision.overshoot, last=last.get(zone_id),
            )
            last[zone_id] = (choice.call, choice.aim) if choice.call is not None and choice.aim is not None else None
            return choice.call, choice.aim

        return plan

    def _free_steps(self, snap: Snapshot, schedules: dict[str, dict[str, Any] | None], zone_id: str, runs: Runs) -> list[Step]:
        """The free energy planner's horizon for one zone: weather, bands (presence as it is, and with
        someone home) and what the head ran before now."""
        s = self.settings
        others = [z.room_temp for z in snap.zones if z.zone_id != zone_id and z.room_temp is not None]
        own = next((z.room_temp for z in snap.zones if z.zone_id == zone_id), None)
        other = sum(others) / len(others) if others else own if own is not None else 21.0
        hours = FREE_STEP.total_seconds() / 3600
        out = []
        t = snap.time
        while t < snap.time + FREE_HORIZON:
            t += FREE_STEP
            outdoor, cloud = _interp_weather(snap.forecast, t, snap.outdoor_temp if snap.outdoor_temp is not None else 20.0)
            band = comfort_band(zone_id, schedules.get(zone_id), t, s.comfort, occupied=snap.occupied, arriving=snap.arriving, nudges=self.nudges)[0]
            home = comfort_band(zone_id, schedules.get(zone_id), t, s.comfort, occupied=True, arriving=False, nudges=self.nudges)[0]
            heated, cooled = ran_before(runs, t)
            out.append(Step(hours, outdoor, solar_proxy(t, s.latitude, s.longitude, cloud), other, band, home, heated, cooled))
        return out

    def ac_rate(self, zone_id: str, direction: str, temp: float, snap: Snapshot, sun: float) -> float | None:
        """Expected °C/h toward the target with this head running, from the learned model."""
        learner = self.models[zone_id].thermal
        model = learner.model
        learned = sum(1 for r in learner.recent if r[2] == direction) >= MIN_RUNNING
        if not model.confident or not learned or snap.outdoor_temp is None:
            return 2.0  # conservative default until the model has learned this direction
        passive = model.rate(temp, snap.outdoor_temp, sun, temp)  # the room on its own (no pull from the other rooms)
        rate = (model.steady_heat + passive) if direction == "heat" else -(model.steady_cool + passive)
        return max(0.0, rate)

    # -- learning -------------------------------------------------------------
    def running_modes(self, snap: Snapshot) -> dict[str, str]:
        """The heads actually running, and in which mode: a head in an active mode is running while the AC
        draws power (or always, without a meter)."""
        kw = self._running_kw(snap)
        if kw is not None and kw <= RUNNING_KW:
            return {}
        return {z.zone_id: z.head.hvac_mode for z in snap.zones if (z.head.hvac_mode or "off") in ACTIVE_MODES}

    def cycles(self, rows: list[dict[str, str]], edges: Callable[[str, float, dict[str, str]], tuple[float, float] | None]) -> list[Cycle]:
        """What the hourly statistics are made from, one per row of the sample log's format. ``edges(zone,
        time, row)``: the edges in force for that zone then."""
        out = []
        despike = Despike()
        for row in rows:
            snap = snapshot_from_sample(row, self.zone_ids)
            if snap is None:
                continue
            snap = despike.clean(snap)
            t = snap.time.timestamp()
            sun = _f(row.get("sun"))
            if sun is None:
                sun = solar_proxy(snap.time, self.settings.latitude, self.settings.longitude, _f(row.get("cloud")))
            running = self.running_modes(snap)
            zones = {}
            for z in snap.zones:
                e = edges(z.zone_id, t, row)
                zones[z.zone_id] = ZoneCycle(z.room_temp, e[0] if e else None, e[1] if e else None, running.get(z.zone_id))
            out.append(Cycle(t, snap.outdoor_temp, round(sun, 3), zones))
        return out

    def _running_kw(self, snap: Snapshot) -> float | None:
        if snap.energy.ac_power is None:
            return None
        return max(0.0, snap.energy.ac_power - self.standby_w) / 1000

    @property
    def standby_w(self) -> float:
        """The set override, else the measured standby power, else a small default."""
        if self.settings.standby_w is not None:
            return self.settings.standby_w
        measured = self.standby.watts
        return STANDBY_DEFAULT_W if measured is None else measured

    def _lag_state(self, zone: ZoneReading, snap: Snapshot) -> str:
        mode = zone.head.hvac_mode or "off"
        kw = self._running_kw(snap)
        if mode not in ACTIVE_MODES or (kw is not None and kw < 0.05):
            return "idle"
        return "heat" if mode == "heat" else "cool"

    def _learn(self, snap: Snapshot, sun: float, only: set[str] | None = None) -> dict[str, float | None]:
        kw = self._running_kw(snap)
        heads = {z.zone_id: z.head for z in snap.zones}
        active = [zid for zid, h in heads.items() if (h.hvac_mode or "off") in ACTIVE_MODES]
        ambiguous = any((h.hvac_mode or "off") in AMBIGUOUS_MODES for h in heads.values()) and (kw is None or kw > RUNNING_KW)
        unavailable = any(not h.available for h in heads.values())
        valid_power = not ambiguous and not unavailable and (kw is not None or not active)
        running = list(self.running_modes(snap))

        results: dict[str, float | None] = {}
        temps = {z.zone_id: z.room_temp for z in snap.zones}
        for z in snap.zones:
            if only is not None and z.zone_id not in only:
                continue
            models = self.models[z.zone_id]
            state = self._lag_state(z, snap)
            models.lag.observe(snap.time, state, z.head.head_temp, z.room_temp)
            models.note_head(snap.time, state, z.head.head_temp, z.room_temp)
            head_active = (z.head.hvac_mode or "off") in ACTIVE_MODES
            models.setpoint.observe(
                snap.time, z.head.hvac_mode, z.head.setpoint, z.room_temp, head_active and (kw or 0) > 0.05,
                head_temp=z.head.head_temp, limits=(z.head.min_temp, z.head.max_temp),
            )

            mode = z.head.hvac_mode or "off"
            on = z.zone_id in running
            heating, cooling = float(on and mode == "heat"), float(on and mode in ("cool", "dry"))
            models.runs = add_run(models.runs, snap.time, heating, cooling)
            if on and running == [z.zone_id] and kw is not None and kw > 0.15:  # running on its own: all the power is its
                models.typical_kw = 0.98 * models.typical_kw + 0.02 * kw
            others = [t for zid, t in temps.items() if zid != z.zone_id and t is not None]
            # A head holding its setpoint throttles down but still counts as running: the room barely moves,
            # which would teach the model that the head does little. Those samples are left out.
            holding = on and z.head.head_temp is not None and z.head.setpoint is not None and abs(z.head.head_temp - z.head.setpoint) <= AT_SETPOINT
            if z.room_temp is None or snap.outdoor_temp is None or not valid_power or holding:
                results[z.zone_id] = models.thermal.observe(None)
                continue
            obs = Observation(
                time=snap.time,
                room=z.room_temp,
                outdoor=snap.outdoor_temp,
                sun=sun,
                other=sum(others) / len(others) if others else z.room_temp,
                heating=heating,
                cooling=cooling,
            )
            results[z.zone_id] = models.thermal.observe(obs)
        return results

    # -- prediction ---------------------------------------------------------------
    def predict_drift(
        self, snap: Snapshot, zone_id: str, *, sun_now: float, horizon: timedelta = timedelta(hours=3)
    ) -> list[tuple[datetime, float]]:
        """Room temperature trajectory with the AC off (including the rebound after a run)."""
        zone = next((z for z in snap.zones if z.zone_id == zone_id), None)
        if zone is None or zone.room_temp is None or snap.outdoor_temp is None:
            return []
        others = [z.room_temp for z in snap.zones if z.zone_id != zone_id and z.room_temp is not None]
        other = sum(others) / len(others) if others else zone.room_temp
        model = self.models[zone_id].thermal.model
        runs = self.models[zone_id].runs
        step = timedelta(minutes=10)
        t = snap.time
        steps = []
        times = []
        while t < snap.time + horizon:
            t += step
            outdoor, cloud = _interp_weather(snap.forecast, t, snap.outdoor_temp)
            sun = solar_proxy(t, self.settings.latitude, self.settings.longitude, cloud)
            steps.append((step.total_seconds() / 3600, outdoor, sun, other, 0.0, 0.0, *ran_before(runs, t)))
            times.append(t)
        return list(zip(times, model.simulate(zone.room_temp, steps)))

    def predict_ahead(
        self, snap: Snapshot, schedules: dict[str, dict[str, Any] | None], *, control: str, decision: Decision | None = None
    ) -> dict[str, Any]:
        """The cards' prediction: timeline points (see timeline.py) every 10 minutes for 6 hours.

        With control active this runs the decision logic on simulated rooms, like the twin, on a copy
        of the decision state so the real state (and with it what is sent to the AC) is untouched.
        With control off or paused it shows what happens if nothing changes: each head keeps its
        current mode and setpoint and runs as a thermostat. A zone's room temperatures are left out
        until its thermal model is confident (it then stays at its current temperature as the other
        zones' neighbour); the band and presence fields are always there.
        Assumes presence stays as it is, and free energy lasts at most ``FREE_HOLD``. ``decision`` is
        this cycle's real decision: the first step runs what it commanded.
        """
        s = self.settings
        now = snap.time
        sure = {
            z.zone_id
            for z in snap.zones
            if snap.outdoor_temp is not None and z.room_temp is not None and self.models[z.zone_id].thermal.model.confident
        }
        temps: dict[str, float] = {z.zone_id: z.room_temp for z in snap.zones if z.room_temp is not None} if sure else {}
        state = copy.deepcopy(self.state)
        energy_now = classify(snap.energy, now, s.energy)
        energy_later = replace(energy_now, free=False, category="unknown", explanation="not forecast")
        learners = {z: m.setpoint for z, m in self.models.items()}
        kw: dict[str, float] = {}
        modes: dict[str, str] = {}
        runs: dict[str, Runs] = {z.zone_id: list(self.models[z.zone_id].runs) for z in snap.zones}
        free_aims = dict(self.free_aims)

        def held_moves(zone_id: str, temp: float, running: str | None) -> tuple[str | None, float | None]:
            """This cycle's price moves, held while the price stays as it is now (planning again each step is too slow)."""
            move = self.price_moves.get(zone_id)
            return move if move is not None else (None, None)

        price_now = self.prices.expect(now, now, energy_now, snap.energy)

        def same_price(t: datetime) -> bool:
            later = self.prices.expect(now, t, energy_now, snap.energy)
            return price_now is not None and later is not None and abs(later[0] - price_now[0]) < FLAT

        def thermostats(temps_now: dict[str, float]) -> None:
            """Control off or paused: each head keeps its mode and setpoint and runs until the room reaches it."""
            for z in snap.zones:
                mode = z.head.hvac_mode or "off"
                running = False
                if z.zone_id in sure and mode in ACTIVE_MODES and z.head.setpoint is not None:
                    family = "heat" if mode == "heat" else "cool"
                    target = z.head.setpoint + self.models[z.zone_id].setpoint.bias.get(family, 0.0)
                    temp = temps_now[z.zone_id]
                    running = mode == "dry" or (temp < target if family == "heat" else temp > target)
                modes[z.zone_id] = mode if running else "off"
                kw[z.zone_id] = self.models[z.zone_id].typical_kw if running else 0.0

        if control != "active":
            thermostats(temps)
        elif decision is not None and sure:
            kw = self.proposed_kw(snap, decision, solar_proxy(now, s.latitude, s.longitude, _interp_weather(snap.forecast, now, snap.outdoor_temp)[1]))
            modes = {z: p.hvac_mode for z, p in decision.zones.items()}
        out: dict[str, Any] = {"system": [], "zones": {z.zone_id: [] for z in snap.zones}}
        t = now
        while t < now + AHEAD:
            t += AHEAD_STEP
            outdoor, cloud = _interp_weather(snap.forecast, t, snap.outdoor_temp) if snap.outdoor_temp is not None else (None, None)
            sun = solar_proxy(t, s.latitude, s.longitude, cloud)
            if sure:
                hours = AHEAD_STEP.total_seconds() / 3600
                prev = dict(temps)
                for zid in sure:
                    temp = prev[zid]
                    others = [v for k, v in prev.items() if k != zid]
                    other = sum(others) / len(others) if others else temp
                    mode, on = modes.get(zid, "off"), kw.get(zid, 0.0) > 0
                    heating, cooling = float(on and mode == "heat"), float(on and mode == "cool")  # dry is left out, as in the twin
                    rate = self.models[zid].thermal.model.rate(temp, outdoor, sun, other, heating, cooling, *ran_before(runs[zid], t))
                    temps[zid] = temp + rate * hours
                    runs[zid] = add_run(runs[zid], t, heating, cooling, AHEAD_STEP)
            sim = replace(
                snap,
                time=t,
                outdoor_temp=outdoor,
                zones=[replace(z, room_temp=round(temps[z.zone_id], 3) if z.zone_id in sure else None) for z in snap.zones],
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
                    if zone_id not in sure:
                        return None
                    if zone_id not in cache:
                        cache[zone_id] = self.predict_drift(sim, zone_id, sun_now=sun)
                    traj = cache[zone_id]
                    return next((v for when, v in traj if when >= t + horizon), traj[-1][1] if traj else None)

                free = energy_now.free and t - now <= FREE_HOLD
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
                    free_plan=self.free_planner(sim, schedules, free_aims, runs=runs, free_for=FREE_HOLD - (t - now)) if free else None,
                    price_plan=held_moves if not free and t - now <= PRICE_HOLD and same_price(t) else None,
                )
                kw = self.proposed_kw(sim, step, sun)
                modes = {z: p.hvac_mode for z, p in step.zones.items()}
                out["system"].append(system_point(t, step, control))
                for z in snap.zones:
                    fields = plan_fields(step.zones[z.zone_id], step, control)
                    out["zones"][z.zone_id].append(
                        zone_point(t, temps.get(z.zone_id) if z.zone_id in sure else None, band_fields[z.zone_id], fields, None)
                    )
            else:
                thermostats(temps)
                for z in snap.zones:
                    out["zones"][z.zone_id].append(
                        zone_point(
                            t, temps.get(z.zone_id) if z.zone_id in sure else None, band_fields[z.zone_id], {}, (z.head.hvac_mode, z.head.setpoint)
                        )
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


def _f(value: Any) -> float | None:
    try:
        return None if value in (None, "") else float(value)
    except (TypeError, ValueError):
        return None


def snapshot_from_sample(row: dict[str, str], zone_ids: list[str]) -> Snapshot | None:
    """What learning needs from one row of the sample log (see ``Engine._sample``): the time, the
    outdoor temperature, the AC's power and each room's temperature and head. Decisions aren't replayed."""
    try:
        when = datetime.fromisoformat(row["time"])
    except (KeyError, TypeError, ValueError):
        return None
    zones = []
    for zid in zone_ids:
        mode = row.get(f"{zid}_head_mode") or None
        head = HeadState(
            hvac_mode=mode, setpoint=_f(row.get(f"{zid}_head_setpoint")), head_temp=_f(row.get(f"{zid}_head_temp")),
            fan_mode=row.get(f"{zid}_head_fan") or None, available=mode not in (None, "unavailable", "unknown"),
        )
        zones.append(ZoneReading(zid, _f(row.get(f"{zid}_room")), _f(row.get(f"{zid}_humidity")), head))
    return Snapshot(
        when, zones, _f(row.get("outdoor")), _f(row.get("outdoor_humidity")), row.get("occupied") == "1", row.get("arriving") == "1",
        EnergyReading(ac_power=_f(row.get("ac_w"))),
    )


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
