"""Unit tests for the pure-Python core (no Home Assistant needed)."""

from __future__ import annotations

import random
from datetime import datetime, time, timedelta, timezone

import pytest

from custom_components.ac_optimiser.core.comfort import ComfortSettings, Nudge, comfort_band, next_schedule_change
from custom_components.ac_optimiser.core.decision import DecisionSettings, DecisionState, ZonePlan, _headline, decide
from custom_components.ac_optimiser.core.energy import EnergySettings, classify
from custom_components.ac_optimiser.core.engine import Engine, EngineSettings
from custom_components.ac_optimiser.core.heads import LagModel, SetpointLearner
from custom_components.ac_optimiser.core.solar import solar_proxy, sun_elevation
from custom_components.ac_optimiser.core.thermal import ThermalModel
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
    state = DecisionState(family="off", family_since=at(11, 55), last_active_family="cool", last_active_until=at(11, 55))
    d, _ = run(snap(at(12), [zone("lr", 18.5), zone("bed", 21)]), state=state)
    assert d.mode == Mode.OFF
    assert any("before switching" in r for r in d.reasons)
    d, _ = run(snap(at(12, 20), [zone("lr", 18.5), zone("bed", 21)]), state=state)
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

    rate = lambda z, d, temp: 2.0  # noqa: E731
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
    true = [0.2, 0.8, 0.1, 2.0, -2.5, 0.1]
    model = ThermalModel()
    for _ in range(3000):
        room = rng.uniform(16, 28)
        x = [rng.uniform(5, 35) - room, rng.uniform(0, 1), rng.uniform(-2, 2), rng.choice([0, 0, rng.uniform(0, 1.5)]), rng.choice([0, 0, rng.uniform(0, 1.5)]), 1.0]
        y = sum(a * b for a, b in zip(true, x)) + rng.gauss(0, 0.1)
        model.update(x, y)
    for est, tru in zip(model.theta, true):
        assert est == pytest.approx(tru, abs=0.15)
    assert model.confident


def test_thermal_model_roundtrip():
    m = ThermalModel()
    m.update([1, 0.5, 0, 0, 0, 1], 0.3)
    m2 = ThermalModel.from_dict(m.as_dict())
    assert m2.theta == m.theta and m2.samples == 1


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

from custom_components.ac_optimiser.core.engine import PredictionCheck  # noqa: E402
from custom_components.ac_optimiser.core.savings import SavingsTracker  # noqa: E402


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
    eng.models["lr"].thermal.model.samples = 0
    eng.step(snap(at(0, 5, day=11), [zone("lr", 21.0)], energy=EnergyReading(grid_power=0, ac_power=0)), {"lr": SCHEDULE}, 50)
    assert eng.twin.temps == {}


def test_report_evidence_is_kept_and_persisted() -> None:
    from custom_components.ac_optimiser.core.engine import HEAD_SAMPLES, ZoneModels
    from custom_components.ac_optimiser.core.thermal import Observation

    m = ZoneModels()
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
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

