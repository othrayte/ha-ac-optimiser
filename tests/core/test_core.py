"""Unit tests for the pure-Python core (no Home Assistant needed)."""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta, timezone

import pytest

from custom_components.ac_optimiser.core.comfort import ComfortSettings, Nudge, comfort_band, next_schedule_change
from custom_components.ac_optimiser.core.decision import DecisionSettings, DecisionState, ZonePlan, _headline, decide
from custom_components.ac_optimiser.core.despike import Despike
from custom_components.ac_optimiser.core.energy import EnergySettings, classify
from custom_components.ac_optimiser.core.engine import Engine, EngineSettings
from custom_components.ac_optimiser.core.heads import LagModel, SetpointLearner
from custom_components.ac_optimiser.core.solar import solar_proxy, sun_elevation
from custom_components.ac_optimiser.core.thermal import ThermalLearner, ThermalModel, features
from custom_components.ac_optimiser.core.types import (
    EnergyReading,
    HeadState,
    Mode,
    Snapshot,
    WeatherPoint,
    ZoneReading,
)

TZ = timezone(timedelta(hours=11))  # AEDT
LAT, LON = -33.87, 151.21

SCHEDULE = {
    day: [
        {"from": "00:00:00", "to": "01:00:00", "data": {"min": 19, "max": 24}},
        {"from": "01:00:00", "to": "07:00:00", "data": {"min": 16, "max": 26}},
        {"from": "07:00:00", "to": "23:59:59.999999", "data": {"min": 19, "max": 23}},
    ]
    for day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
}


def at(h: int, m: int = 0, day: int = 10) -> datetime:
    return datetime(2026, 12, day, h, m, tzinfo=TZ)


# -- comfort -------------------------------------------------------------------


def test_schedule_band_and_ideal():
    band, economy = comfort_band("lr", SCHEDULE, at(12), ComfortSettings(ideal=21), occupied=True, arriving=False, nudges=[])
    assert (band.low, band.high, band.target, economy) == (19, 23, 21, False)
    band, _ = comfort_band("lr", SCHEDULE, at(3), ComfortSettings(ideal=21), occupied=True, arriving=False, nudges=[])
    assert (band.low, band.high) == (16, 26)


def test_last_block_until_midnight_matches_late_evening():
    band, _ = comfort_band("lr", SCHEDULE, at(23, 59), ComfortSettings(), occupied=True, arriving=False, nudges=[])
    assert (band.low, band.high) == (19, 23)


def test_schedule_with_time_objects():
    """Inside HA, schedule.get_schedule returns datetime.time values, not strings."""
    sched = {
        day: [
            {"from": time(0, 0), "to": time(7, 0), "data": {"min": 16, "max": 26}},
            {"from": time(7, 0), "to": time.max, "data": {"min": 19, "max": 23}},
        ]
        for day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    }
    band, _ = comfort_band("lr", sched, at(22, 45), ComfortSettings(), occupied=True, arriving=False, nudges=[])
    assert (band.low, band.high) == (19, 23)
    assert "schedule 07:00–24:00" in band.notes
    band, _ = comfort_band("lr", sched, at(3), ComfortSettings(), occupied=True, arriving=False, nudges=[])
    assert (band.low, band.high) == (16, 26)
    assert next_schedule_change(sched, at(22)) == at(0, 0, day=11)


def test_no_schedule_uses_default_band():
    band, _ = comfort_band("lr", None, at(12), ComfortSettings(default_low=18, default_high=26), occupied=True, arriving=False, nudges=[])
    assert (band.low, band.high, band.target) == (18, 26, 22)


def test_away_widens_and_arriving_restores():
    s = ComfortSettings(ideal=21, away_widen=3)
    band, economy = comfort_band("lr", SCHEDULE, at(12), s, occupied=False, arriving=False, nudges=[])
    assert (band.low, band.high, economy) == (16, 26, True)
    band, economy = comfort_band("lr", SCHEDULE, at(12), s, occupied=False, arriving=True, nudges=[])
    assert (band.low, band.high, economy) == (19, 23, False)


def test_nudges_apply_per_zone_and_expire():
    nudges = [Nudge(delta=1, expires=at(13), zone_id="bed"), Nudge(delta=-0.5, expires=at(15))]
    band, _ = comfort_band("bed", SCHEDULE, at(12), ComfortSettings(ideal=21), occupied=True, arriving=False, nudges=nudges)
    assert band.target == pytest.approx(21.5)
    band, _ = comfort_band("lr", SCHEDULE, at(12), ComfortSettings(ideal=21), occupied=True, arriving=False, nudges=nudges)
    assert band.target == pytest.approx(20.5)
    band, _ = comfort_band("bed", SCHEDULE, at(14), ComfortSettings(ideal=21), occupied=True, arriving=False, nudges=nudges)
    assert band.target == pytest.approx(20.5)


def test_home_tolerance_narrows_band_and_nudge_moves_it():
    s = ComfortSettings(ideal=21, home_tolerance=1)
    band, _ = comfort_band("lr", SCHEDULE, at(12), s, occupied=True, arriving=False, nudges=[])
    assert (band.low, band.high) == (20, 22)
    band, _ = comfort_band("lr", SCHEDULE, at(12), s, occupied=True, arriving=False, nudges=[Nudge(delta=1, expires=at(13))])
    assert (band.low, band.high, band.target) == (21, 23, 22)
    band, _ = comfort_band("lr", SCHEDULE, at(3), s, occupied=True, arriving=False, nudges=[])
    assert (band.low, band.high) == (20, 22)  # tolerance applies within any block, incl. the wide night one
    band, _ = comfort_band("lr", SCHEDULE, at(12), s, occupied=False, arriving=False, nudges=[])
    assert (band.low, band.high) == (16, 26)  # away: schedule band widened, tolerance off


def test_next_schedule_change():
    assert next_schedule_change(SCHEDULE, at(22)) == at(0, 0, day=11)


# -- energy ----------------------------------------------------------------------


def test_curtailment_signature_is_free():
    e = EnergyReading(grid_power=-30, battery_soc=100, feed_in_price=-0.03, import_price=0.04, battery_power=0)
    ctx = classify(e, at(15))
    assert ctx.category == "curtailed" and ctx.free and ctx.marginal_price == 0


def test_exporting_costs_feed_in_and_negative_feed_in_is_free():
    ctx = classify(EnergyReading(grid_power=-4800, feed_in_price=0.196, import_price=0.44), at(20))
    assert ctx.category == "exporting" and ctx.marginal_price == pytest.approx(0.196) and not ctx.free
    ctx = classify(EnergyReading(grid_power=-2000, feed_in_price=-0.05, import_price=0.02), at(13))
    assert ctx.free


def test_importing_costs_import_price():
    ctx = classify(EnergyReading(grid_power=1500, feed_in_price=0.1, import_price=0.33), at(18))
    assert ctx.category == "importing" and ctx.marginal_price == pytest.approx(0.33)


def test_battery_charging_uses_stored_value_from_forecast():
    fc = [(at(18), 0.10), (at(20), 0.30)]
    ctx = classify(EnergyReading(grid_power=0, battery_power=4000, battery_soc=50, feed_in_price=-0.02, feed_in_forecast=fc), at(12))
    assert ctx.category == "battery_charging"
    assert ctx.marginal_price == pytest.approx(0.30 * EnergySettings().round_trip_efficiency)


# -- decision ------------------------------------------------------------------------
# Band 07:00-24:00 is 19-23: heat below 19 (recover to 20), cool above 23 (recover to 22).


def zone(zid: str, temp: float | None, mode: str = "off", setpoint: float | None = None, humidity: float | None = 50) -> ZoneReading:
    return ZoneReading(zid, temp, humidity, HeadState(hvac_mode=mode, setpoint=setpoint, head_temp=temp, min_temp=18, max_temp=30))


def snap(t: datetime, zones: list[ZoneReading], forecast=None, energy=None, occupied=True) -> Snapshot:
    return Snapshot(t, zones, 15.0, 60.0, occupied, False, energy or EnergyReading(grid_power=500, import_price=0.3), forecast or [])


def bands_for(snp: Snapshot, schedule=SCHEDULE):
    s = ComfortSettings(ideal=21)
    return {z.zone_id: comfort_band(z.zone_id, schedule, snp.time, s, occupied=snp.occupied, arriving=snp.arriving, nudges=[]) for z in snp.zones}


def run(snp, state=None, learners=None, settings=None, drift=None, schedule=SCHEDULE, future_bands=None, ac_rate=None):
    state = state or DecisionState()
    learners = learners or {z.zone_id: SetpointLearner() for z in snp.zones}
    energy = classify(snp.energy, snp.time)
    d = decide(snp, bands_for(snp, schedule), energy, learners, state, settings or DecisionSettings(),
               drift=drift, future_bands=future_bands, ac_rate=ac_rate)
    return d, state


def test_inside_band_is_idle():
    d, _ = run(snap(at(12), [zone("lr", 19.2), zone("bed", 22.8)]))
    assert d.mode == Mode.OFF and d.headline.startswith("Idle")


def test_both_cold_heat_both():
    d, _ = run(snap(at(12), [zone("lr", 18.5), zone("bed", 18.8)]))
    assert d.mode == Mode.HEAT
    assert d.zones["lr"].hvac_mode == "heat" and d.zones["bed"].hvac_mode == "heat"
    assert d.zones["lr"].target == 20 and d.zones["lr"].setpoint >= 20


def test_night_wide_band_does_nothing():
    d, _ = run(snap(at(3), [zone("lr", 23.5), zone("bed", 17.0)]))
    assert d.mode == Mode.OFF


def test_conflict_one_mode_only_weighted():
    d, _ = run(snap(at(12), [zone("lr", 18.0), zone("bed", 23.3)]))
    assert d.mode == Mode.HEAT
    assert d.zones["bed"].hvac_mode == "off"
    assert any("waiting" in n for n in d.zones["bed"].notes)


def test_dwell_keeps_current_family_when_rooms_disagree():
    state = DecisionState(family="cool", family_since=at(11, 55), last_active_family="cool", last_active_until=at(11, 55))
    d, _ = run(snap(at(12), [zone("lr", 18.0), zone("bed", 23.3)]), state=state)
    assert d.mode == Mode.COOL


def test_reversal_lockout():
    state = DecisionState(family="off", family_since=at(11, 57), last_active_family="cool", last_active_until=at(11, 57))
    d, _ = run(snap(at(12), [zone("lr", 18.5), zone("bed", 21)]), state=state)
    assert d.mode == Mode.OFF
    assert any("before switching" in r for r in d.reasons)
    d, _ = run(snap(at(12, 2), [zone("lr", 18.5), zone("bed", 21)]), state=state)
    assert d.mode == Mode.HEAT


def test_hysteresis_keeps_heating_until_recovered():
    d, state = run(snap(at(12), [zone("lr", 18.8), zone("bed", 21)]))
    assert d.zones["lr"].hvac_mode == "heat"
    d, state = run(snap(at(12, 5), [zone("lr", 19.6), zone("bed", 21)]), state=state)
    assert d.zones["lr"].hvac_mode == "heat"
    d, state = run(snap(at(12, 10), [zone("lr", 20.3), zone("bed", 21)]), state=state)
    assert d.zones["lr"].hvac_mode == "off"


def test_away_widens_band():
    d, _ = run(snap(at(12), [zone("lr", 17.5), zone("bed", 24.5)], occupied=False))
    assert d.mode == Mode.OFF
    d, _ = run(snap(at(12), [zone("lr", 15.5), zone("bed", 21)], occupied=False))
    assert d.mode == Mode.HEAT


def test_dry_when_humid_and_comfortable_but_not_over_heating():
    d, _ = run(snap(at(12), [zone("lr", 21.5, humidity=72), zone("bed", 21, humidity=50)]))
    assert d.mode == Mode.DRY and d.zones["lr"].hvac_mode == "dry"
    d, _ = run(snap(at(12), [zone("lr", 21.5, humidity=72), zone("bed", 18.5)]))
    assert d.mode == Mode.HEAT and d.zones["lr"].hvac_mode == "off"


def test_free_energy_precools_when_hot_forecast():
    fc = [WeatherPoint(at(12) + timedelta(hours=h), 25 + h) for h in range(8)]
    energy = EnergyReading(grid_power=0, battery_soc=100, feed_in_price=-0.03, import_price=0.04)
    d, _ = run(snap(at(12), [zone("lr", 21.4), zone("bed", 20.6)], forecast=fc, energy=energy))
    assert d.mode == Mode.COOL and d.soak == "cool"
    assert d.zones["lr"].target == pytest.approx(20.5)
    assert d.zones["bed"].hvac_mode == "off"  # already cool enough
    # A confident drift model must not cancel the soak (it starts inside the band on purpose).
    d, _ = run(snap(at(12), [zone("lr", 21.4), zone("bed", 20.6)], forecast=fc, energy=energy), drift=lambda z, h: 21.8)
    assert d.mode == Mode.COOL and d.soak == "cool"
    # Away (band widened to 16-26) but free energy: still pre-cool toward the home band for the return.
    away = snap(at(12), [zone("lr", 22.5), zone("bed", 20.6)], forecast=fc, energy=energy, occupied=False)
    home = {z.zone_id: comfort_band(z.zone_id, SCHEDULE, away.time, ComfortSettings(ideal=21), occupied=True, arriving=False, nudges=[])[0]
            for z in away.zones}
    d = decide(away, bands_for(away), classify(away.energy, away.time), {"lr": SetpointLearner(), "bed": SetpointLearner()},
               DecisionState(), DecisionSettings(), home_bands=home)
    assert d.mode == Mode.COOL and d.zones["lr"].target == pytest.approx(20.5)
    # Same free energy but a mild forecast: nothing to soak.
    mild = [WeatherPoint(at(12) + timedelta(hours=h), 20) for h in range(8)]
    d, _ = run(snap(at(12), [zone("lr", 21.4), zone("bed", 20.6)], forecast=mild, energy=energy))
    assert d.mode == Mode.OFF


def test_hold_off_when_just_outside_and_model_says_it_will_recover():
    d, _ = run(snap(at(9), [zone("lr", 18.7), zone("bed", 21)]), drift=lambda z, h: 19.5)
    assert d.mode == Mode.OFF and d.headline == "Idle: lr will return to its band without AC"
    d, _ = run(snap(at(9), [zone("lr", 17.5), zone("bed", 21)]), drift=lambda z, h: 19.5)
    assert d.mode == Mode.HEAT  # too far out to wait


def test_preheat_ahead_of_schedule_change():
    wake = {day: [{"from": "00:00:00", "to": "06:00:00", "data": {"min": 16, "max": 26}},
                  {"from": "06:00:00", "to": "07:00:00", "data": {"min": 23, "max": 24}},
                  {"from": "07:00:00", "to": "23:59:59.999999", "data": {"min": 16, "max": 26}}]
            for day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")}
    cs = ComfortSettings(ideal=21)

    def fut(t):
        return {"bed": [(at(6), comfort_band("bed", wake, at(6), cs, occupied=True, arriving=False, nudges=[])[0])] if t < at(6) else []}

    rate = lambda z, d, temp: 2.0
    d, _ = run(snap(at(3, 30), [zone("bed", 19.0)]), schedule=wake, future_bands=fut(at(3, 30)), ac_rate=rate)
    assert d.mode == Mode.OFF  # 2.5 h away: beyond the 2 h horizon
    d, _ = run(snap(at(4, 30), [zone("bed", 19.0)]), schedule=wake, future_bands=fut(at(4, 30)), ac_rate=rate)
    assert d.mode == Mode.HEAT and "pre-heating for 06:00" in " ".join(d.zones["bed"].notes)
    assert d.zones["bed"].target == pytest.approx(23.5)
    # If the model says the room will be warm enough by then on its own, don't bother.
    d, _ = run(snap(at(4, 30), [zone("bed", 19.0)]), schedule=wake, future_bands=fut(at(4, 30)), ac_rate=rate,
               drift=lambda z, h: 23.2)
    assert d.mode == Mode.OFF


def test_setpoint_uses_learned_bias_and_hysteresis():
    learner = SetpointLearner()
    learner.bias["heat"] = -2.0  # room settles 2° below the heat setpoint
    learners = {"lr": learner, "bed": SetpointLearner()}
    d, state = run(snap(at(12), [zone("lr", 18.8), zone("bed", 21)]), learners=learners)
    first = d.zones["lr"].setpoint
    assert first >= 22  # aim 20 + 2 bias (+ small boost)
    d, state = run(snap(at(12, 5), [zone("lr", 18.9), zone("bed", 21)]), state=state, learners=learners)
    assert d.zones["lr"].setpoint == first  # small change -> no new command


def test_setpoint_clamped_to_head_limits():
    learner = SetpointLearner()
    learner.bias["cool"] = 5.0
    d, _ = run(snap(at(14), [zone("lr", 24.5), zone("bed", 21)]), learners={"lr": learner, "bed": SetpointLearner()})
    assert d.zones["lr"].setpoint == 18


def test_missing_room_sensor_skips_zone():
    d, _ = run(snap(at(12), [zone("lr", None), zone("bed", 18.0)]))
    assert d.zones["lr"].hvac_mode == "off" and d.zones["bed"].hvac_mode == "heat"


# -- learners ---------------------------------------------------------------------------


def test_thermal_rls_recovers_parameters():
    rng = random.Random(1)
    true = [0.2, 0.8, 0.1, 2.0, -2.5, -0.8, 1.2, 0.1]
    model = ThermalModel()
    for _ in range(3000):
        room = rng.uniform(16, 28)
        heat = rng.choice([0, 0, 1, rng.uniform(0, 1)])
        cool = 0 if heat else rng.choice([0, 0, 1, rng.uniform(0, 1)])
        x = features(room, rng.uniform(5, 35), rng.uniform(0, 1), room + rng.uniform(-2, 2), heat, cool, rng.choice([0, heat]), rng.choice([0, cool]))
        y = sum(a * b for a, b in zip(true, x)) + rng.gauss(0, 0.1)
        model.update(x, y)
    for est, tru in zip(model.theta, true):
        assert est == pytest.approx(tru, abs=0.15)
    assert model.steady_cool == pytest.approx(-1.3, abs=0.2)


def test_thermal_model_roundtrip_and_older_shape():
    m = ThermalModel()
    m.update(features(21, 22, 0.5, 21, cooling=1), 0.3)
    m2 = ThermalModel.from_dict(m.as_dict())
    assert m2.theta == m.theta and m2.samples == 1
    # A model stored with heating and cooling per kW keeps its room terms and learns again.
    old = ThermalModel.from_dict({"theta": [0.1, 1.0, 0.02, 1.2, -4.0, 0.5], "p": [[0.0] * 6] * 6, "samples": 300, "mse": 0.5}, typical_kw=0.5)
    assert old.theta[:5] == [0.1, 1.0, 0.02, 0.6, -2.0] and old.theta[-1] == 0.5 and old.samples == 0 and not old.confident


def test_thermal_model_is_trusted_when_it_beats_no_change():
    learner = ThermalLearner()
    learner.model.samples = 100
    learner.recent = [[0.9, 1.0, "off"]] * 30  # off: error 0.1 against no-change 1.0
    assert learner.check()
    learner.recent += [[-0.5, -2.5, "cool"]] * 12  # running: 2.0 against 2.5, not good enough
    assert not learner.check()
    learner.recent += [[-2.4, -2.5, "cool"]] * 60
    assert learner.check()
    learner.model.samples = 20  # too few samples since it started learning
    assert not learner.check()
    learner.model.samples, learner.recent = 100, [[0.0, 0.1, "off"]] * 30  # a still room: no-change is hard to beat
    assert learner.check()


def test_setpoint_learner_learns_settled_offset():
    sl = SetpointLearner()
    t = at(10)
    for i in range(40):
        sl.observe(t + timedelta(minutes=5 * i), "heat", 24, 21.5, True)
    assert sl.count["heat"] > 0
    assert sl.bias["heat"] < -0.5


def test_lag_model_picks_lagged_tau():
    lm = LagModel()
    t = at(0)
    room = 20.0
    for i in range(600):
        head = 20 + 3 * ((i // 30) % 2)  # head sensor steps up and down
        room += (head - 1.0 - room) * 5 / (20 + 5)  # room follows with ~20 min lag, 1° below
        lm.observe(t + timedelta(minutes=5 * i), "heat", head, room)
    tau, offset, _ = lm.best("heat")
    assert tau in (10, 20, 40)
    assert offset == pytest.approx(-1.0, abs=0.6)
    assert lm.informative("heat")


def test_lag_model_flags_uninformative_head_sensor():
    lm = LagModel()
    rng = random.Random(3)
    for i in range(600):  # head reading is noise unrelated to the room
        lm.observe(at(0) + timedelta(minutes=5 * i), "idle", 20 + rng.uniform(-3, 3), 21.0 + 0.01 * (i % 7))
    assert not lm.informative("idle")
    assert lm.estimate_room("idle") is None


def test_sun_proxy_day_and_night():
    noon = datetime(2026, 12, 21, 13, 15, tzinfo=TZ)
    assert sun_elevation(noon, LAT, LON) > 70
    assert solar_proxy(noon, LAT, LON, 0) > 0.9
    assert solar_proxy(datetime(2026, 12, 21, 23, 0, tzinfo=TZ), LAT, LON, 0) == 0


# -- engine ------------------------------------------------------------------------------


def test_engine_excludes_ambiguous_heat_cool_samples_and_roundtrips():
    eng = Engine(["lr", "bed"], EngineSettings(latitude=LAT, longitude=LON))
    for i in range(20):
        s = snap(at(10) + timedelta(minutes=5 * i), [zone("lr", 21 + i * 0.01, "heat_cool", 22), zone("bed", 21, "off")],
                 energy=EnergyReading(grid_power=100, ac_power=900, import_price=0.3))
        eng.step(s, {"lr": SCHEDULE, "bed": SCHEDULE}, 20)
    assert eng.models["lr"].thermal.model.samples == 0
    for i in range(20):
        s = snap(at(12) + timedelta(minutes=5 * i), [zone("lr", 18 + i * 0.02, "heat", 22), zone("bed", 21, "off")],
                 energy=EnergyReading(grid_power=100, ac_power=900, import_price=0.3))
        res = eng.step(s, {"lr": SCHEDULE, "bed": SCHEDULE}, 20)
    assert eng.models["lr"].thermal.model.samples >= 2
    assert res.sample["lr_head_mode"] == "heat"
    eng2 = Engine(["lr", "bed"], EngineSettings(latitude=LAT, longitude=LON))
    eng2.load_models(eng.models_dict())
    eng2.load_state(eng.state_dict())
    assert eng2.models["lr"].thermal.model.theta == eng.models["lr"].thermal.model.theta


def test_setpoint_learner_ignores_idle_head():
    sl = SetpointLearner()
    t = at(10)
    for i in range(40):  # cool setpoint 27, room 21, compressor idle: says nothing about the bias
        sl.observe(t + timedelta(minutes=5 * i), "cool", 27, 21.0, False)
    assert sl.count["cool"] == 0 and sl.bias["cool"] == 0


# -- savings, twin, prediction check ---------------------------------------------------------

from custom_components.ac_optimiser.core.engine import PredictionCheck
from custom_components.ac_optimiser.core.savings import SavingsTracker


def test_savings_tracker_integrates_and_skips_gaps():
    sv = SavingsTracker()
    sv.step(at(10), 1.0, 0.5, 0.2, 1.0, 0.0)
    sv.step(at(10, 5), 1.0, 0.5, 0.2, 1.0, 0.0)
    assert sv.total.actual_kwh == pytest.approx(1 / 12)
    assert sv.total.energy_saved == pytest.approx(0.5 / 12)
    assert sv.total.money_saved == pytest.approx(0.1 / 12)
    assert sv.total.actual_discomfort == pytest.approx(1 / 12)
    sv.step(at(11), 1.0, 0.5, 0.2)  # 55 min gap: not integrated
    sv.step(at(11, 5), None, 0.5, 0.2)  # not estimating: clock moves only
    assert sv.total.hours == pytest.approx(1 / 12)
    again = SavingsTracker.from_dict(sv.as_dict())
    assert again.total.actual_kwh == pytest.approx(sv.total.actual_kwh)
    assert again.period(at(12), 1).actual_kwh == pytest.approx(1 / 12)


def test_prediction_check_only_scores_ac_off_hours():
    pc = PredictionCheck()
    pc.add(at(11), 20.0, 19.5)
    pc.resolve(at(11, 2), 20.3)
    assert pc.errors == [pytest.approx(0.3)]
    assert pc.baseline_mae == pytest.approx(0.8)
    pc.add(at(12), 20.0, 19.5)
    pc.note_ac(True)
    pc.resolve(at(12, 2), 22.0)
    assert len(pc.errors) == 1


def _confident(eng: Engine) -> None:
    for m in eng.models.values():
        m.thermal.model.samples = 500
        m.thermal.model.mse = 0.04
        m.thermal.recent = [[0.5, 0.5, "off"]] * 60 + [[-2.0, -2.0, "cool"]] * 60
        assert m.thermal.check()
        m.typical_kw = 1.0


def test_twin_heats_a_cold_room_the_real_ac_ignored():
    eng = Engine(["lr", "bed"], EngineSettings(latitude=LAT, longitude=LON))
    _confident(eng)
    res = None
    for i in range(36):  # 3 h; real AC off, rooms stay cold
        s = snap(at(9) + timedelta(minutes=5 * i), [zone("lr", 17.0), zone("bed", 17.5)],
                 energy=EnergyReading(grid_power=500, ac_power=0, import_price=0.3))
        s.outdoor_temp = 8.0
        res = eng.step(s, {"lr": SCHEDULE, "bed": SCHEDULE}, 80)
    assert res is not None
    assert eng.twin.temps["lr"] > 18.5  # the twin warmed up toward the band
    sv = eng.savings.total
    assert sv.proposed_kwh > sv.actual_kwh == 0  # it would have used energy...
    assert sv.proposed_discomfort < sv.actual_discomfort  # ...to keep the rooms comfortable
    assert sv.money_saved < 0


def test_twin_resyncs_at_midnight_and_pauses_without_model():
    eng = Engine(["lr"], EngineSettings(latitude=LAT, longitude=LON))
    _confident(eng)
    eng.step(snap(at(23, 55), [zone("lr", 21.0)], energy=EnergyReading(grid_power=0, ac_power=0)), {"lr": SCHEDULE}, 50)
    eng.twin.temps["lr"] = 30.0  # pretend it drifted
    eng.step(snap(at(0, 0, day=11), [zone("lr", 21.0)], energy=EnergyReading(grid_power=0, ac_power=0)), {"lr": SCHEDULE}, 50)
    assert eng.twin.temps["lr"] == pytest.approx(21.0, abs=0.2)
    eng.models["lr"].thermal.model.samples, eng.models["lr"].thermal.model.trusted = 0, False
    eng.step(snap(at(0, 5, day=11), [zone("lr", 21.0)], energy=EnergyReading(grid_power=0, ac_power=0)), {"lr": SCHEDULE}, 50)
    assert eng.twin.temps == {}


def test_report_evidence_is_kept_and_persisted() -> None:
    from custom_components.ac_optimiser.core.engine import HEAD_SAMPLES, ZoneModels
    from custom_components.ac_optimiser.core.thermal import Observation

    m = ZoneModels()
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    for i in range(200):
        when = t0 + timedelta(minutes=5 * i)
        m.note_head(when, "heat", 24.0, 21.0)  # every 30 min at most
        m.thermal.observe(Observation(when, 21.0 + i * 0.01, 10.0, 0.0, 21.0, 1.0, 0.0))
    assert len(m.head_samples["heat"]) == min(HEAD_SAMPLES, 200 * 5 // 30 + 1)
    assert m.head_samples["heat"][0] == -3.0
    assert len(m.thermal.recent) > 10 and all(r[2] == "heat" for r in m.thermal.recent)
    again = ZoneModels.from_dict(m.as_dict())
    assert again.head_samples == m.head_samples
    assert again.thermal.recent == m.thermal.recent
    # Junk in storage is dropped rather than breaking the load.
    junk = ZoneModels.from_dict({"fit": [[1, 2], "x", [0.1, 0.2, "off"]], "head_samples": {"idle": "nope"}})
    assert junk.thermal.recent == [[0.1, 0.2, "off"]] and junk.head_samples == {}


# -- headline ------------------------------------------------------------------


def _plan(zid: str, mode: str = "off", target: float = 21.0, call: str | None = None, notes: list[str] | None = None) -> ZonePlan:
    from custom_components.ac_optimiser.core.types import ComfortBand

    return ZonePlan(zid, 22.0, "room sensor", ComfortBand(19, 23, 21), False, target,
                    call or (None if mode == "off" else mode), hvac_mode=mode, notes=notes or [])


NAMES = {"bed": "Bedroom", "lr": "Living Room", "study": "Study"}


@pytest.mark.parametrize(
    ("plans", "expected"),
    [
        ([_plan("bed", "cool", 19), _plan("lr", "cool", 22)], "Cooling Bedroom to 19° and Living Room to 22°"),
        ([_plan("bed"), _plan("lr", "cool", 22)], "Cooling Living Room to 22°"),
        ([_plan("lr", "cool", 22), _plan("bed", "dry")], "Cooling Living Room to 22° and drying Bedroom"),
        ([_plan("bed", "cool", 21, notes=["pre-cooling for 07:00 (19–21°): ..."]), _plan("lr", "cool", 22)],
         "Pre-cooling Bedroom to 21° and cooling Living Room to 22°"),
        ([_plan("bed", "heat", 21, notes=["free energy: pre-heating toward 21.0°"]), _plan("lr", "heat", 21.25)],
         "Heating Bedroom to 21° and Living Room to 21.2° on free energy"),
        ([_plan("bed", "heat", 20), _plan("lr", call="cool")], "Heating Bedroom to 20°. Living Room waiting to cool"),
        ([_plan("bed", call="cool"), _plan("lr")], "Idle: Bedroom waiting to cool"),
        ([_plan("bed", notes=["holding off: expected to cool to 22.5° within 60 min without AC"]), _plan("lr")],
         "Idle: Bedroom will return to its band without AC"),
        ([_plan("bed"), _plan("lr")], "Idle: all rooms within their bands"),
        ([_plan("bed", "cool", 19), _plan("lr", "dry"), _plan("study", "cool", 22)],
         "Cooling Bedroom to 19° and Study to 22°; drying Living Room"),
    ],
)
def test_headline(plans, expected):
    assert _headline({p.zone_id: p for p in plans}, NAMES) == expected


def test_headline_falls_back_to_zone_id():
    assert _headline({"lr": _plan("lr", "cool", 22)}, {}) == "Cooling lr to 22°"



# -- pre-conditioning that keeps going, keeping a head on at its aim, free energy for a warm room ------

MORNING = {
    day: [
        {"from": "00:00:00", "to": "06:58:00", "data": {"min": 16, "max": 21}},
        {"from": "06:58:00", "to": "23:59:59.999999", "data": {"min": 23, "max": 24}},
    ]
    for day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
}


def _morning_future(t: datetime, schedule=MORNING):
    band = comfort_band("bed", schedule, at(6, 58), ComfortSettings(ideal=21), occupied=True, arriving=False, nudges=[])[0]
    return {"bed": [(at(6, 58), band)] if t < at(6, 58) else []}


def test_preheat_keeps_going_until_the_band_change():
    rate = lambda z, d, temp: 2.0
    state = DecisionState()

    def step(t, temp, humidity=50, future=None):
        d, _ = run(snap(t, [zone("bed", temp, humidity=humidity)]), state=state, schedule=MORNING,
                   future_bands=_morning_future(t) if future is None else future, ac_rate=rate)
        return d.zones["bed"]

    p = step(at(5, 0), 19.0)
    assert p.hvac_mode == "heat" and p.act == "pre" and state.pre["bed"]["until"] == at(6, 58).isoformat()
    assert (p.start_low, p.start_high) == (23, 24)  # the far edge moves out to the next band's
    # Past the current band's top (21) and humid: still pre-heating, not cooling or drying.
    p = step(at(5, 30), 21.6, humidity=80)
    assert p.hvac_mode == "heat" and p.notes[0] == "pre-heating for 06:58 (23–24°)" and p.target == pytest.approx(23.5)
    # Warm enough before the change: the usual rules inside the moved band, so humid means drying.
    p = step(at(6, 30), 23.8, humidity=80)
    assert p.hvac_mode == "dry" and p.act == "pre" and (p.start_low, p.start_high) == (23, 24)
    assert not any(n.startswith("pre-") for n in p.notes)  # the headline says drying, not pre-drying
    # Cooled back below the moved edge: heating again.
    p = step(at(6, 40), 22.9)
    assert p.hvac_mode == "heat" and p.notes[0].startswith("pre-heating")
    # After the change the next band is in force and the latch is gone.
    p = step(at(7, 0), 23.0)
    assert "bed" not in state.pre and p.hvac_mode == "heat" and p.act is None


def test_preheat_stops_when_its_band_change_goes_away():
    rate = lambda z, d, temp: 2.0
    state = DecisionState()
    run(snap(at(5, 0), [zone("bed", 19.0)]), state=state, schedule=MORNING, future_bands=_morning_future(at(5, 0)), ac_rate=rate)
    assert "bed" in state.pre
    d, _ = run(snap(at(5, 10), [zone("bed", 19.5)]), state=state, schedule=MORNING, future_bands={"bed": []}, ac_rate=rate)
    assert "bed" not in state.pre and d.zones["bed"].hvac_mode == "off"


def test_band_change_times_are_to_the_minute():
    assert next_schedule_change(MORNING, at(5, 1)) == at(6, 58)
    eng = Engine(["bed"], EngineSettings(latitude=LAT, longitude=LON))
    s = snap(at(5, 1), [zone("bed", 19.0)])
    current = {"bed": comfort_band("bed", MORNING, s.time, ComfortSettings(), occupied=True, arriving=False, nudges=[])}
    (when, band), = eng._future_bands(s, {"bed": MORNING}, current)["bed"]
    assert when == at(6, 58) and (band.low, band.high) == (23, 24)


def test_cooling_keeps_the_head_on_at_its_aim_when_the_room_would_soon_be_back():
    state = DecisionState(calls={"lr": "cool"}, family="cool", family_since=at(11))
    # Cooled to 21.7 (stop point 21.8); without AC it would be back above 23 within 45 min.
    d, _ = run(snap(at(12), [zone("lr", 21.7, "cool", 18)]), state=state, drift=lambda z, h: 23.4)
    p = d.zones["lr"]
    assert p.hvac_mode == "cool" and p.keep and p.target == pytest.approx(22)
    assert p.setpoint == 22  # at its aim, trimmed up a little as the room is below it: not 18
    assert p.notes[-1] == "keeping at 22.0°: would be back above 23.0° within 45 min without AC"
    # It would stay in the band on its own: stop.
    d, _ = run(snap(at(12), [zone("lr", 21.7, "cool", 22)]), state=DecisionState(calls={"lr": "cool"}), drift=lambda z, h: 22.6)
    assert d.zones["lr"].hvac_mode == "off"
    # The head is taking the room well past its aim: stop.
    d, _ = run(snap(at(12), [zone("lr", 21.4, "cool", 22)]), state=DecisionState(calls={"lr": "cool"}), drift=lambda z, h: 23.4)
    assert d.zones["lr"].hvac_mode == "off"


def test_cooling_keeps_the_head_on_after_it_cycled_without_a_model():
    state = DecisionState()
    t = at(12)

    def step(minutes, temp):
        d, _ = run(snap(t + timedelta(minutes=minutes), [zone("lr", temp)]), state=state)
        return d.zones["lr"]

    assert step(0, 23.2).hvac_mode == "cool"
    assert step(30, 21.7).hvac_mode == "off"  # first stop: nothing says it will be back soon
    assert step(50, 23.2).hvac_mode == "cool"  # back above 23 within 20 min
    assert state.cycling == {"lr": "cool"}
    p = step(80, 21.7)
    assert p.hvac_mode == "cool" and p.keep and p.notes[-1].startswith("keeping at 22.0°: was back above 23.0°")


def test_free_energy_cools_a_room_already_warmer_than_the_home_band_aims():
    mild = [WeatherPoint(at(14) + timedelta(hours=h), 22) for h in range(8)]
    away = snap(at(14), [zone("lr", 24.5), zone("bed", 21.0)], forecast=mild,
                energy=EnergyReading(grid_power=-20, battery_soc=100, feed_in_price=-0.02, import_price=0.05), occupied=False)
    home = {z.zone_id: comfort_band(z.zone_id, SCHEDULE, away.time, ComfortSettings(ideal=21), occupied=True, arriving=False, nudges=[])[0]
            for z in away.zones}
    d = decide(away, bands_for(away), classify(away.energy, away.time), {"lr": SetpointLearner(), "bed": SetpointLearner()},
               DecisionState(), DecisionSettings(), home_bands=home)
    assert d.soak == "cool" and d.zones["lr"].hvac_mode == "cool" and d.zones["lr"].target == pytest.approx(22)
    assert d.zones["bed"].hvac_mode == "off"


def _away_on_free_energy(temps, forecast, state=None, minutes=0):
    away = snap(at(14) + timedelta(minutes=minutes), [zone(z, t) for z, t in temps.items()], forecast=forecast,
                energy=EnergyReading(grid_power=-20, battery_soc=100, feed_in_price=-0.06, import_price=0.05), occupied=False)
    home = {z.zone_id: comfort_band(z.zone_id, SCHEDULE, away.time, ComfortSettings(ideal=21), occupied=True, arriving=False, nudges=[])[0]
            for z in away.zones}
    return decide(away, bands_for(away), classify(away.energy, away.time), {z: SetpointLearner() for z in temps},
                  state or DecisionState(), DecisionSettings(), home_bands=home)


COLD_NIGHT = [WeatherPoint(at(14) + timedelta(hours=h), 22 - 1.5 * h) for h in range(8)]
HOT_DAY = [WeatherPoint(at(14) + timedelta(hours=h), 24 + 1.5 * h) for h in range(8)]


def test_free_energy_cools_a_room_above_the_home_band_even_with_a_cold_night_ahead():
    # The forecast alone says pre-heat; the room, above the home band (19-23), says cool. The room wins.
    d = _away_on_free_energy({"lr": 24.3, "bed": 22.0}, COLD_NIGHT)
    lr = d.zones["lr"]
    assert d.mode == Mode.COOL and d.soak == "cool"
    assert lr.hvac_mode == "cool" and lr.target == pytest.approx(22) and lr.start_low == 16 and lr.start_high < 23
    assert d.zones["bed"].hvac_mode == "off"  # inside the home band: it keeps its warmth for the night
    # A room inside the home band still pre-heats for the cold night, and one at 22.5 isn't cooled.
    d = _away_on_free_energy({"lr": 21.0, "bed": 22.5}, COLD_NIGHT)
    assert d.mode == Mode.HEAT and d.zones["lr"].hvac_mode == "heat" and d.zones["lr"].start_low > 21
    assert d.zones["bed"].hvac_mode == "off" and d.zones["bed"].start_high == 26
    # Likewise a room at 19.5 isn't heated before a hot day.
    d = _away_on_free_energy({"lr": 19.5, "bed": 22.0}, HOT_DAY)
    assert d.zones["lr"].hvac_mode != "heat"


def test_free_energy_cooling_against_the_forecast_carries_on_to_the_aim():
    state = DecisionState()
    calls = [_away_on_free_energy({"lr": t}, COLD_NIGHT, state, minutes=5 * i).zones["lr"].hvac_mode
             for i, t in enumerate([24.3, 23.5, 22.5, 22.1, 21.9, 22.1])]
    assert calls == ["cool", "cool", "cool", "cool", "off", "off"]


def test_setpoint_learner_ignores_a_head_that_cannot_reach_its_setpoint():
    hot, pinned, ok = SetpointLearner(), SetpointLearner(), SetpointLearner()
    for i in range(40):
        when = at(14) + timedelta(minutes=5 * i)
        hot.observe(when, "cool", 20, 24.5, True, head_temp=24.0, limits=(18, 30))  # flat out, room stuck at 24.5
        pinned.observe(when, "cool", 18, 23.0, True, limits=(18, 30))  # no reading of its own, at its lowest setpoint
        ok.observe(when, "cool", 22, 22.4, True, head_temp=22.3, limits=(18, 30))
    assert hot.count["cool"] == 0 and pinned.count["cool"] == 0
    # At its lowest setpoint but its own reading is there: it is holding it, so that counts.
    low = SetpointLearner()
    for i in range(40):
        low.observe(at(2) + timedelta(minutes=5 * i), "cool", 18, 19.2, True, head_temp=18.2, limits=(18, 30))
    assert low.count["cool"] > 0
    assert ok.count["cool"] > 0 and ok.bias["cool"] == pytest.approx(0.4, abs=0.2)


def test_setpoint_learner_forgets_biases_learned_by_older_versions():
    assert SetpointLearner.from_dict({"bias": {"cool": 5.98}, "count": {"cool": 148}}).bias["cool"] == 0
    sl = SetpointLearner()
    sl.bias["cool"] = 1.2
    assert SetpointLearner.from_dict(sl.as_dict()).bias["cool"] == 1.2


def test_standby_power_is_measured_while_every_head_is_off_unless_set():
    eng = Engine(["lr"], EngineSettings(latitude=LAT, longitude=LON))
    assert eng.standby_w == 10.0  # nothing measured yet
    for i in range(20):
        eng.step(snap(at(10) + timedelta(minutes=5 * i), [zone("lr", 21.0)], energy=EnergyReading(grid_power=0, ac_power=2.0 + (i % 3))), {"lr": SCHEDULE}, 50)
    eng.step(snap(at(12), [zone("lr", 21.0, "cool", 20)], energy=EnergyReading(grid_power=0, ac_power=400)), {"lr": SCHEDULE}, 50)  # running: not counted
    assert eng.standby_w == 3.0
    again = Engine(["lr"], EngineSettings(latitude=LAT, longitude=LON))
    again.load_state(eng.state_dict())
    assert again.standby_w == 3.0
    assert Engine(["lr"], EngineSettings(latitude=LAT, longitude=LON, standby_w=60)).standby_w == 60


def test_drift_includes_the_rebound_after_a_run():
    from custom_components.ac_optimiser.core.engine import add_run, ran_before

    runs = []
    for i in range(12):  # cooled for the last hour
        runs = add_run(runs, at(11) + timedelta(minutes=5 * (i + 1)), 0.0, 1.0)
    assert ran_before(runs, at(12)) == (0.0, 1.0)
    assert ran_before(runs, at(12, 30)) == (0.0, 1.0)  # 11:30-12:00
    assert ran_before(runs, at(13)) == (0.0, 0.0)
    eng = Engine(["lr"], EngineSettings(latitude=LAT, longitude=LON))
    s = snap(at(12), [zone("lr", 22.0)])
    s.outdoor_temp = 22.0
    still = eng.predict_drift(s, "lr", sun_now=0.0)
    eng.models["lr"].runs = runs
    after = eng.predict_drift(s, "lr", sun_now=0.0)
    assert after[5][1] > still[5][1] + 0.5  # an hour on, it has rebounded


def test_models_from_another_learning_version_are_relearned_from_past_rows():
    from custom_components.ac_optimiser.core.engine import LEARN_VERSION

    eng = Engine(["lr", "bed"], EngineSettings(latitude=LAT, longitude=LON))
    eng.stale.clear()  # as after its first start's relearn
    rows = []
    for i in range(12 * 12):  # 12 h of cycles, the living room cooling now and then
        cooling = (i // 12) % 2 == 1
        s = snap(at(8) + timedelta(minutes=5 * i), [zone("lr", 24.0 - (0.5 if cooling else 0) + 0.01 * (i % 12), "cool" if cooling else "off", 22),
                                                    zone("bed", 21.0)],
                 energy=EnergyReading(grid_power=0, ac_power=400 if cooling else 3))
        rows.append({k: "" if v is None else str(v) for k, v in eng.step(s, {"lr": SCHEDULE, "bed": SCHEDULE}, 20).sample.items()})
    learned = eng.models["lr"].thermal.model.samples
    assert learned > 10

    stored = eng.models_dict()
    later = Engine(["lr", "bed"], EngineSettings(latitude=LAT, longitude=LON))
    later.load_models(stored)
    assert later.stale == set()  # same version: kept as stored
    older = {z: {**m, "learn_version": LEARN_VERSION - 1} for z, m in stored.items()}
    again = Engine(["lr", "bed"], EngineSettings(latitude=LAT, longitude=LON))
    again.load_models(older)
    assert again.stale == {"lr", "bed"}
    before = again.models["lr"]
    again.standby.samples = [50.0] * 20  # stored readings from the rows' time, by an older version
    relearned = again.relearn(rows, again.stale)
    off = snap(at(21), [zone("lr", 21.0), zone("bed", 21.0)], energy=EnergyReading(grid_power=0, ac_power=7.0))
    again.standby.observe(off)  # a live cycle while it relearned
    unsaved = Engine(["lr", "bed"], EngineSettings(latitude=LAT, longitude=LON))
    unsaved.load_models(again.models_dict())  # saved before the relearned models were adopted
    assert unsaved.stale == {"lr", "bed"}  # so the next start relearns them
    assert relearned.rows == len(rows)
    assert again.models["lr"] is before and again.stale == {"lr", "bed"}  # nothing changes until adopted
    again.adopt(relearned)
    assert again.stale == set()
    assert again.models["lr"].thermal.model.samples == learned  # the same samples, learned again by this version
    assert again.models["lr"].thermal.model.theta == pytest.approx(eng.models["lr"].thermal.model.theta, abs=1e-3)  # sun is logged to 3 places
    assert again.standby_w == pytest.approx(3.0)
    assert 50.0 not in again.standby.samples  # replaced by the rows' readings
    assert again.standby.samples[-1] == 7.0  # with the live one after them


def test_recorded_rows_take_what_the_recorder_lacks_from_the_sample_log():
    from custom_components.ac_optimiser.core.history import fill_from

    rows = [{"time": at(8).isoformat(), "lr_room": "21.0", "lr_band_low": ""}, {"time": at(8, 5).isoformat(), "lr_room": "21.2"}]
    logged = [
        {"time": (at(8) - timedelta(seconds=20)).isoformat(), "lr_room": "20.0", "lr_band_low": "20.5"},
        {"time": (at(8) - timedelta(minutes=9)).isoformat(), "lr_band_low": "19.0"},
    ]
    filled = fill_from(rows, logged)
    assert filled[0] == {"time": at(8).isoformat(), "lr_room": "21.0", "lr_band_low": "20.5"}  # the recorder's value kept
    assert filled[1] == rows[1]  # nothing logged in the 5 minutes before it


def test_rows_from_history_sample_each_entity_and_skip_gaps():
    from custom_components.ac_optimiser.core.history import rows_from_history

    t0 = at(8).timestamp()
    columns = {
        "lr_room": [(t0 - 60, 21.0), (t0 + 420, 21.5)],
        "lr_head_mode": [(t0 - 3600, "heat")],
        "ac_w": [(t0, 400.0), (t0 + 300, 380.0), (t0 + 600, 390.0)],  # 5-minute statistics, by when each starts
    }
    # Recorded every minute until 08:20, then nothing until 09:40 (HA was down), then every minute again.
    heard = [t0 + 60 * i for i in range(21)] + [t0 + 6000 + 60 * i for i in range(10)]
    rows = rows_from_history(at(8), at(9, 50), columns, heard, max_age={"ac_w": 60})
    times = [r["time"][11:16] for r in rows]
    assert times[:5] == ["08:05", "08:10", "08:15", "08:20", "08:25"]
    assert "09:20" in times and "09:25" not in times and "09:40" in times  # an hour after the last state, rows stop until HA is back
    by = {r["time"][11:16]: r for r in rows}
    assert by["08:05"]["lr_room"] == "21.0" and by["08:10"]["lr_room"] == "21.5"
    assert by["08:10"]["lr_head_mode"] == "heat"  # states hold until they change
    assert by["08:05"]["ac_w"] == "380.0" and by["08:10"]["ac_w"] == "390.0"  # the 5 minutes after each row
    assert by["08:15"]["ac_w"] == ""  # no statistic for these 5 minutes: missing, not repeated


def test_hourly_summaries_are_time_weighted_with_shares_and_held_extremes():
    from custom_components.ac_optimiser.core.hourly import Cycle, ZoneCycle, summarise

    h0 = at(8).timestamp()
    cycles = []
    for i in range(12):  # 08:00-09:00 every 5 min: heating for the first 20 min, the band 19-23
        cycles.append(Cycle(h0 + 300 * i, 15.0, 0.4, {"lr": ZoneCycle(20.0 + 0.1 * i, 19.0, 23.0, "heat" if i < 4 else None)}))
    cycles.append(Cycle(h0 + 1800 - 10, 15.0, 0.4, {"lr": ZoneCycle(20.6, 16.0, 26.0, None)}))  # replaced 10 s later: never held
    cycles.append(Cycle(h0 + 3600 + 1200, 15.0, 0.4, {"lr": ZoneCycle(21.0, 19.0, 23.0, None)}))  # 09:20: too little of 09:00-10:00
    out = summarise(cycles, ["lr"], h0, h0 + 2 * 3600)
    temp = out["lr_temperature"]
    assert [r["start"] for r in temp] == [h0]  # the second hour is mostly missing
    assert temp[0]["min"] == 20.0 and temp[0]["max"] == pytest.approx(21.1)
    assert temp[0]["mean"] == pytest.approx(20.55, abs=0.01)
    assert out["lr_heat_edge"][0] == {"start": h0, "mean": pytest.approx(19.0, abs=0.01), "min": 19.0, "max": 19.0}  # the 10 s band left out of min/max
    assert out["lr_heating"][0] == {"start": h0, "mean": pytest.approx(33.3, abs=0.1)}  # 20 of 60 min, no min/max
    assert out["lr_cooling"][0]["mean"] == 0
    assert out["outdoor_temperature"][0]["mean"] == 15.0 and out["sun"][0]["mean"] == 0.4


def test_edges_in_force_follow_free_energy_and_pre_conditioning():
    from custom_components.ac_optimiser.core.timeline import edges_in_force

    assert edges_in_force({"b": [19.0, 23.0]}) == (19.0, 23.0)
    assert edges_in_force({"b": [19.0, 23.0], "e": [21.0, 22.0], "a": "free"}) == (21.0, 22.0)  # free energy tightens both
    assert edges_in_force({"b": [16.0, 21.0], "e": [23.0, 24.0], "a": "pre"}) == (23.0, 24.0)  # pre-heating: the next band's
    assert edges_in_force({"b": [16.0, 25.0], "e": [16.0, 20.0], "a": "pre"}) == (16.0, 20.0)  # pre-cooling
    assert edges_in_force({"T": 20.0}) is None


def test_cycles_count_a_head_as_running_only_while_the_ac_draws_power():
    eng = Engine(["lr", "bed"], EngineSettings(latitude=LAT, longitude=LON))
    rows = []
    for i, (mode, watts) in enumerate((("heat", 900), ("heat", 4), ("dry", 300), ("off", 3))):
        s = snap(at(8) + timedelta(minutes=5 * i), [zone("lr", 20.0, mode, 22), zone("bed", 21.0)], energy=EnergyReading(grid_power=0, ac_power=watts))
        rows.append({k: "" if v is None else str(v) for k, v in eng.step(s, {"lr": SCHEDULE, "bed": SCHEDULE}, 20).sample.items()})
    cycles = eng.cycles(rows, lambda z, t, row: (18.0, 24.0) if z == "lr" else None)
    assert [c.zones["lr"].running for c in cycles] == ["heat", None, "dry", None]  # heat at 4 W: the head is idle
    assert cycles[0].zones["lr"].heat_edge == 18.0 and cycles[0].zones["bed"].cool_edge is None
    assert cycles[0].zones["lr"].temp == 20.0 and cycles[0].outdoor is not None and cycles[0].sun is not None


def test_a_room_reading_that_jumps_too_far_is_set_aside_until_a_later_report_agrees():
    d = Despike()
    t0 = at(15)

    def read(minutes, temp, reported=None):
        now = t0 + timedelta(minutes=minutes)
        z = replace(zone("lr", temp), room_temp_at=None if reported is None else t0 + timedelta(minutes=reported))
        return d.clean(snap(now, [z])).zones[0].room_temp

    assert read(0, 24.2) == 24.2
    assert read(5, 11.5) == 24.2 and d.left_out == {"lr": 11.5}  # one wild reading: the last is kept
    assert read(10, 24.3) == 24.3 and d.left_out == {}
    assert read(15, 19.0) == 24.3  # a real step: used once a later report says the same
    assert read(20, 19.2) == 19.2
    assert read(25, None) is None
    assert read(50, 12.0) == 12.0  # nothing used for 25 minutes: any reading is used
    # A cycle run early (a presence change) reads the same report again: that confirms nothing.
    assert read(55, 20.0, reported=54) == 12.0
    assert read(56, 20.0, reported=54) == 12.0
    assert read(60, 20.1, reported=59) == 20.1
