"""One decision cycle: what should each head be doing right now, and why.

Semantics of a comfort band [low, high]: the room should stay inside it. When it
drifts out, the zone calls for heat/cool and recovers a little way back inside
(``recover``, capped at half the band width) before stopping.

This is the reactive layer (v0.1). On top of that it already does the things
that don't need a full forecast/price planner:

* one system mode for both heads, with dwell times and a reversal lockout so the
  outdoor unit never flip-flops between heating and cooling;
* setpoints translated through the learned head bias, with a bounded boost;
* auto-dry when it's humid and no heating/cooling is needed;
* pre-heat / pre-cool ahead of a schedule change (e.g. a warm 6am wake-up block)
  using the learned heating/cooling rate;
* "soak" free energy (curtailed solar / negative feed-in) by pre-cooling or
  pre-heating within the band when the forecast says it'll be useful;
* hold off when a room is only just outside its band and the learned model says
  it will drift back by itself soon.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .energy import EnergyContext
from .heads import SetpointLearner
from .types import ComfortBand, Mode, Snapshot, WeatherPoint, ZoneReading


@dataclass(slots=True)
class DecisionSettings:
    recover: float = 1.0  # after leaving the band, recover this far back inside it
    overshoot: float = 0.2  # stop this far past the recovery point
    min_mode_dwell: timedelta = timedelta(minutes=20)
    min_reversal: timedelta = timedelta(minutes=15)
    dry_on: float = 65.0
    dry_off: float = 58.0
    boost_gain: float = 0.7
    boost_max: float = 2.0
    setpoint_hysteresis: float = 0.75
    soak_shift: float = 1.5
    soak_lookahead: timedelta = timedelta(hours=8)
    precool_margin: float = 3.0  # forecast max must exceed the band top by this to pre-cool
    preheat_margin: float = 5.0  # forecast min must be below the band bottom by this to pre-heat
    hold_off_window: timedelta = timedelta(minutes=60)
    hold_off_max_excursion: float = 0.5
    precondition_horizon: timedelta = timedelta(hours=2)
    precondition_margin: timedelta = timedelta(minutes=15)
    weights: dict[str, float] = field(default_factory=dict)


@dataclass
class DecisionState:
    """Persisted between cycles."""

    family: str = "off"  # heat | cool | off
    family_since: datetime | None = None
    last_active_family: str = "off"
    last_active_until: datetime | None = None
    calls: dict[str, str | None] = field(default_factory=dict)
    last_setpoint: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "family": self.family,
            "family_since": self.family_since.isoformat() if self.family_since else None,
            "last_active_family": self.last_active_family,
            "last_active_until": self.last_active_until.isoformat() if self.last_active_until else None,
            "calls": self.calls,
            "last_setpoint": self.last_setpoint,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> DecisionState:
        if not data:
            return cls()

        def _dt(v: str | None) -> datetime | None:
            return datetime.fromisoformat(v) if v else None

        return cls(
            family=data.get("family", "off"),
            family_since=_dt(data.get("family_since")),
            last_active_family=data.get("last_active_family", "off"),
            last_active_until=_dt(data.get("last_active_until")),
            calls=dict(data.get("calls", {})),
            last_setpoint={k: float(v) for k, v in data.get("last_setpoint", {}).items()},
        )


@dataclass
class ZonePlan:
    zone_id: str
    temp: float | None
    temp_source: str
    band: ComfortBand
    economy: bool
    target: float  # where we're aiming if we act (recovery point, soak or pre-conditioning target)
    call: str | None  # heat | cool | dry | None (what the zone wants)
    urgency: float = 0.0
    hvac_mode: str = "off"  # what we'd command
    setpoint: float | None = None
    notes: list[str] = field(default_factory=list)
    # Where the zone starts heating/cooling this cycle. They differ from the band edges when an act
    # moves them: free energy ("free") or pre-conditioning for the next band ("pre"). For the cards.
    start_low: float | None = None
    start_high: float | None = None
    act: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "temperature": self.temp,
            "temperature_source": self.temp_source,
            "band_low": round(self.band.low, 2),
            "band_high": round(self.band.high, 2),
            "target": round(self.target, 2),
            "economy": self.economy,
            "wants": self.call,
            "urgency": round(self.urgency, 2),
            "hvac_mode": self.hvac_mode,
            "setpoint": self.setpoint,
            "notes": self.notes,
        }


@dataclass
class Decision:
    time: datetime
    mode: Mode
    zones: dict[str, ZonePlan]
    headline: str
    reasons: list[str]
    energy: EnergyContext
    soak: str | None
    lockout: bool = False  # the reversal lockout is holding the system off this cycle

    def as_dict(self) -> dict[str, Any]:
        return {
            "time": self.time.isoformat(),
            "mode": self.mode.value,
            "headline": self.headline,
            "reasons": self.reasons,
            "soak": self.soak,
            "energy": {
                "category": self.energy.category,
                "marginal_price": self.energy.marginal_price,
                "free": self.energy.free,
                "explanation": self.energy.explanation,
            },
            "zones": {z: p.as_dict() for z, p in self.zones.items()},
        }


DriftFn = Callable[[str, timedelta], float | None]
RateFn = Callable[[str, str, float], float | None]  # (zone, "heat"/"cool", temp) -> °C/h magnitude when running
FutureBands = dict[str, list[tuple[datetime, ComfortBand]]]


def soak_direction(forecast: list[WeatherPoint], now: datetime, band: ComfortBand, s: DecisionSettings) -> str | None:
    upcoming = [p.temperature for p in forecast if now <= p.time <= now + s.soak_lookahead]
    if not upcoming:
        return None
    if max(upcoming) >= band.high + s.precool_margin:
        return "cool"
    if min(upcoming) <= band.low - s.preheat_margin:
        return "heat"
    return None


def _round_setpoint(raw: float, last: float | None, step: float, lo: float, hi: float, hysteresis: float) -> float:
    raw = min(hi, max(lo, raw))
    if last is not None and abs(raw - last) < hysteresis:
        return round(min(hi, max(lo, last)), 2)
    stepped = round(round(raw / step) * step, 2)  # round(…, 2): no 20.400000000000002 sent to a head
    return min(hi, max(lo, stepped))


@dataclass(slots=True)
class _Thresholds:
    heat_start: float
    heat_aim: float
    cool_start: float
    cool_aim: float


def thresholds(band: ComfortBand, s: DecisionSettings) -> _Thresholds:
    rec = min(s.recover, max(0.0, band.high - band.low) / 2)
    return _Thresholds(band.low, band.low + rec, band.high, band.high - rec)


def decide(
    snap: Snapshot,
    bands: dict[str, tuple[ComfortBand, bool]],
    energy: EnergyContext,
    learners: dict[str, SetpointLearner],
    state: DecisionState,
    settings: DecisionSettings,
    *,
    temp_override: dict[str, tuple[float | None, str]] | None = None,
    drift: DriftFn | None = None,
    future_bands: FutureBands | None = None,
    ac_rate: RateFn | None = None,
    home_bands: dict[str, ComfortBand] | None = None,
    names: dict[str, str] | None = None,
) -> Decision:
    """``home_bands``: the band each zone would have if someone were home. Free energy is
    used toward these even when away, so the house is comfortable on return at no cost.
    ``names``: zone_id -> display name for the headline (defaults to the zone_id)."""
    now = snap.time
    s = settings
    reasons: list[str] = []
    plans: dict[str, ZonePlan] = {}
    soak_used: set[str] = set()

    for zone in snap.zones:
        band, economy = bands[zone.zone_id]
        temp, source = _zone_temp(zone, temp_override)
        plan = ZonePlan(zone.zone_id, temp, source, band, economy, band.target, None)
        plans[zone.zone_id] = plan
        if temp is None:
            plan.notes.append("no room temperature available")
            continue
        th = thresholds(band, s)
        plan.start_low, plan.start_high = th.heat_start, th.cool_start

        # Free energy: tighten toward the useful side of the (home) band if the forecast says it'll pay off.
        hb = (home_bands or {}).get(zone.zone_id, band)
        soak = soak_direction(snap.forecast, now, hb, s) if energy.free else None
        if soak == "cool":
            th.cool_aim = max(hb.low + 0.5, thresholds(hb, s).cool_aim - s.soak_shift)
            th.cool_start = min(th.cool_start, th.cool_aim + 0.3)
        elif soak == "heat":
            th.heat_aim = min(hb.high - 0.5, thresholds(hb, s).heat_aim + s.soak_shift)
            th.heat_start = max(th.heat_start, th.heat_aim - 0.3)
        if (th.heat_start, th.cool_start) != (plan.start_low, plan.start_high):
            plan.start_low, plan.start_high, plan.act = th.heat_start, th.cool_start, "free"

        prev = state.calls.get(zone.zone_id)
        plan.call, plan.urgency, aim, why = _zone_call(temp, th, prev, zone.room_humidity, economy, band, s)
        if aim is not None:
            plan.target = aim
        if why:
            plan.notes.append(why)
        if soak and plan.call == soak:
            soak_used.add(soak)
            plan.notes.append(f"free energy: pre-{soak}ing toward {plan.target:.1f}°")

        # Pre-condition for an upcoming band (schedule change) if we'd otherwise be late.
        if plan.call is None and not economy and future_bands and ac_rate:
            pre = _precondition(zone.zone_id, temp, now, future_bands.get(zone.zone_id, []), ac_rate, s, drift)
            if pre:
                plan.call, plan.target, plan.urgency, note, edge = pre
                plan.notes.append(note)
                if plan.call == "heat":
                    plan.start_low = edge
                else:
                    plan.start_high = edge
                plan.act = "pre"

        # Hold off if we're only just outside the band and the room will drift back by itself.
        if plan.call in ("heat", "cool") and prev != plan.call and drift is not None and not any(n.startswith("pre-") for n in plan.notes):
            excursion = (band.low - temp) if plan.call == "heat" else (temp - band.high)
            # Only for band-driven calls; soak and pre-conditioning calls start inside the band on purpose.
            if 0 <= excursion <= s.hold_off_max_excursion:
                future = drift(zone.zone_id, s.hold_off_window)
                mins = int(s.hold_off_window.total_seconds() // 60)
                if future is not None and plan.call == "heat" and future >= band.low + 0.2:
                    plan.notes.append(f"holding off: expected to warm to {future:.1f}° within {mins} min without AC")
                    plan.call, plan.urgency = None, 0.0
                elif future is not None and plan.call == "cool" and future <= band.high - 0.2:
                    plan.notes.append(f"holding off: expected to cool to {future:.1f}° within {mins} min without AC")
                    plan.call, plan.urgency = None, 0.0

    family, arb_reasons, lockout = _arbitrate(plans, state, now, s)
    reasons.extend(arb_reasons)

    any_active = False
    for zone in snap.zones:
        plan = plans[zone.zone_id]
        call_family = {"heat": "heat", "cool": "cool", "dry": "cool"}.get(plan.call or "", "off")
        if plan.call and call_family == family:
            any_active = True
            plan.hvac_mode = plan.call
            plan.setpoint = _setpoint_for(zone, plan, learners.get(zone.zone_id), state, s)
            state.last_setpoint[zone.zone_id] = plan.setpoint
        else:
            plan.hvac_mode = "off"
            plan.setpoint = None
            if plan.call and call_family != family:
                plan.notes.append(f"wants {plan.call} but system is {family}; waiting")
        # Only remember calls we are actually serving; hysteresis applies to running heads.
        state.calls[zone.zone_id] = plan.call if plan.hvac_mode != "off" else None

    if family != state.family:
        if state.family != "off":
            state.last_active_family = state.family
            state.last_active_until = now
        state.family = family
        state.family_since = now
    if family != "off":
        state.last_active_family = family
        state.last_active_until = now

    if family == "heat":
        mode = Mode.HEAT
    elif family == "cool":
        mode = Mode.DRY if all(p.hvac_mode in ("dry", "off") for p in plans.values()) and any_active else Mode.COOL
    else:
        mode = Mode.OFF

    if energy.free and soak_used:
        reasons.append(f"energy is free ({energy.explanation}); using it to pre-{'/'.join(sorted(soak_used))}")
    elif energy.free:
        reasons.append(f"energy is free ({energy.explanation}) but nothing useful to do with it")

    headline = _headline(plans, names or {})
    return Decision(now, mode, plans, headline, reasons, energy, "/".join(sorted(soak_used)) or None, lockout)


def _zone_temp(zone: ZoneReading, override: dict[str, tuple[float | None, str]] | None) -> tuple[float | None, str]:
    if zone.room_temp is not None:
        return zone.room_temp, "room sensor"
    if override and zone.zone_id in override and override[zone.zone_id][0] is not None:
        return override[zone.zone_id]
    return None, "unavailable"


def _zone_call(
    t: float,
    th: _Thresholds,
    prev: str | None,
    humidity: float | None,
    economy: bool,
    band: ComfortBand,
    s: DecisionSettings,
) -> tuple[str | None, float, float | None, str | None]:
    """(call, urgency, aim, why)."""
    heat_stop = th.heat_aim + s.overshoot
    cool_stop = th.cool_aim - s.overshoot
    if prev == "heat" and t < heat_stop:
        return "heat", heat_stop - t + 0.5, th.heat_aim, f"heating until {heat_stop:.1f}° (now {t:.1f}°)"
    if prev == "cool" and t > cool_stop:
        return "cool", t - cool_stop + 0.5, th.cool_aim, f"cooling until {cool_stop:.1f}° (now {t:.1f}°)"
    if t < th.heat_start:
        return "heat", th.heat_start - t + 0.1, th.heat_aim, f"{t:.1f}° is below {th.heat_start:.1f}°"
    if t > th.cool_start:
        return "cool", t - th.cool_start + 0.1, th.cool_aim, f"{t:.1f}° is above {th.cool_start:.1f}°"
    if humidity is not None and not economy and t >= th.heat_aim:
        if humidity >= s.dry_on or (prev == "dry" and humidity > s.dry_off):
            return "dry", 0.05, max(th.heat_aim, min(th.cool_aim, t)), f"humidity {humidity:.0f}% (dry on ≥{s.dry_on:.0f}%, off ≤{s.dry_off:.0f}%)"
    return None, 0.0, None, None


def _precondition(
    zone_id: str,
    t: float,
    now: datetime,
    future: list[tuple[datetime, ComfortBand]],
    ac_rate: RateFn,
    s: DecisionSettings,
    drift: DriftFn | None = None,
) -> tuple[str, float, float, str, float] | None:
    """Start early if the next band needs a change we can't make in time.

    Returns (direction, aim, urgency, note, the next band's start edge on that side)."""
    for when, fb in future:
        lead = when - now
        if lead <= timedelta(0) or lead > s.precondition_horizon:
            continue
        th = thresholds(fb, s)
        passive = drift(zone_id, lead) if drift else None  # where the room drifts by then, AC off
        for direction, gap, aim, edge in (
            ("heat", th.heat_start - t, th.heat_aim, th.heat_start),
            ("cool", t - th.cool_start, th.cool_aim, th.cool_start),
        ):
            if gap <= 0:
                continue
            if passive is not None and (
                (direction == "heat" and passive >= th.heat_start) or (direction == "cool" and passive <= th.cool_start)
            ):
                continue  # it will get there on its own
            rate = ac_rate(zone_id, direction, t)
            if not rate or rate <= 0.05:
                continue
            need = timedelta(hours=(abs(aim - t)) / rate)
            if need + s.precondition_margin >= lead:
                local = when.strftime("%H:%M")
                note = (
                    f"pre-{direction}ing for {local} ({fb.low:g}–{fb.high:g}°): "
                    f"~{int(need.total_seconds() // 60)} min needed at {rate:.1f}°/h"
                )
                return direction, aim, 0.3 + gap, note, edge
        break  # only the next band change matters
    return None


def _arbitrate(plans: dict[str, ZonePlan], state: DecisionState, now: datetime, s: DecisionSettings) -> tuple[str, list[str], bool]:
    """(family, reasons, held off by the reversal lockout)."""
    reasons: list[str] = []
    totals = {"heat": 0.0, "cool": 0.0}
    has_thermal_cool = False
    for p in plans.values():
        if p.call is None:
            continue
        w = s.weights.get(p.zone_id, 1.0)
        fam = "heat" if p.call == "heat" else "cool"
        totals[fam] += w * p.urgency
        if p.call == "cool":
            has_thermal_cool = True
    # Dry is opportunistic: never let it hold the system out of heating.
    if totals["heat"] > 0 and not has_thermal_cool:
        totals["cool"] = 0.0
    wanted = [f for f, v in totals.items() if v > 0]
    if not wanted:
        return "off", reasons, False
    if len(wanted) == 1:
        choice = wanted[0]
    else:
        choice = max(totals, key=totals.get)
        current = state.family
        if current in wanted and state.family_since and now - state.family_since < s.min_mode_dwell:
            choice = current
            reasons.append(f"rooms disagree (heat {totals['heat']:.1f} vs cool {totals['cool']:.1f}); staying in {current} for minimum dwell")
        else:
            reasons.append(f"rooms disagree (heat {totals['heat']:.1f} vs cool {totals['cool']:.1f}); {choice} wins on weighted need")

    # Reversal lockout: don't swap heat<->cool within min_reversal of the last active period.
    opposite = {"heat": "cool", "cool": "heat"}[choice]
    if (
        state.last_active_family == opposite
        and state.last_active_until is not None
        and now - state.last_active_until < s.min_reversal
        and state.family != choice
    ):
        mins = int((s.min_reversal - (now - state.last_active_until)).total_seconds() // 60) + 1
        reasons.append(f"waiting {mins} min before switching from {opposite} to {choice}")
        return "off", reasons, True
    return choice, reasons, False


def _setpoint_for(zone: ZoneReading, plan: ZonePlan, learner: SetpointLearner | None, state: DecisionState, s: DecisionSettings) -> float:
    head = zone.head
    family = "heat" if plan.hvac_mode == "heat" else "cool"
    base = learner.command_for(family, plan.target) if learner else plan.target
    boost = 0.0
    if plan.temp is not None and plan.hvac_mode in ("heat", "cool"):
        err = plan.target - plan.temp  # + means room is colder than wanted
        boost = max(-s.boost_max, min(s.boost_max, s.boost_gain * err))
        boost = max(0.0, boost) if plan.hvac_mode == "heat" else min(0.0, boost)
    raw = base + boost
    if learner and abs(learner.bias.get(family, 0.0)) > 0.05:
        plan.notes.append(f"learned {family} bias {learner.bias[family]:+.1f}° → setpoint {raw:.1f}° before rounding")
    return _round_setpoint(raw, state.last_setpoint.get(zone.zone_id), head.step or 1.0, head.min_temp, head.max_temp, s.setpoint_hysteresis)


def _join(items: list[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _headline(plans: dict[str, ZonePlan], names: dict[str, str]) -> str:
    """One line for the dashboard, e.g. "Cooling Bedroom to 19° and Living Room to 22°".

    The mode is said once per verb, zones are in config order, and the details (temperatures,
    setpoints, notes) are left to the attributes.
    """

    def name(p: ZonePlan) -> str:
        return names.get(p.zone_id, p.zone_id)

    active = [p for p in plans.values() if p.hvac_mode != "off"]
    waiting = [p for p in plans.values() if p.hvac_mode == "off" and p.call]
    waits = [f"{_join([name(p) for p in waiting if p.call == c])} waiting to {c}" for c in dict.fromkeys(p.call for p in waiting)]
    if not active:
        if waits:
            return "Idle: " + _join(waits)
        held = [name(p) for p in plans.values() if any(n.startswith("holding off") for n in p.notes)]
        if held:
            band = "its band" if len(held) == 1 else "their bands"
            return f"Idle: {_join(held)} will return to {band} without AC"
        return "Idle: all rooms within their bands"

    groups: dict[str, list[str]] = {}
    for p in active:
        verb = {"heat": "heating", "cool": "cooling", "dry": "drying"}[p.hvac_mode]
        if any(n.startswith("pre-") for n in p.notes):
            verb = "pre-" + verb
        groups.setdefault(verb, []).append(name(p) if p.hvac_mode == "dry" else f"{name(p)} to {round(p.target, 1):g}°")
    phrases = [f"{verb} {_join(items)}" for verb, items in groups.items()]
    # "and" inside a group would be ambiguous next to an "and" between groups.
    text = _join(phrases) if all(len(i) == 1 for i in groups.values()) else "; ".join(phrases)
    if any(n.startswith("free energy") for p in active for n in p.notes):
        text += " on free energy"
    text = text[0].upper() + text[1:]
    if waits:
        text += ". " + _join(waits)
    return text
