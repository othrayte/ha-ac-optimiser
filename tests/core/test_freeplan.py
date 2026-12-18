"""Free energy: the planner that picks how to use it, and decide following it."""

from __future__ import annotations

from datetime import timedelta

import pytest

from custom_components.ac_optimiser.core.decision import DecisionSettings, DecisionState, decide
from custom_components.ac_optimiser.core.energy import classify
from custom_components.ac_optimiser.core.engine import Engine, EngineSettings
from custom_components.ac_optimiser.core.freeplan import Step, plan_free, plan_price
from custom_components.ac_optimiser.core.heads import SetpointLearner
from custom_components.ac_optimiser.core.solar import solar_proxy
from custom_components.ac_optimiser.core.thermal import ThermalModel
from custom_components.ac_optimiser.core.types import ComfortBand, EnergyReading, Mode, WeatherPoint

from .test_core import LAT, LON, SCHEDULE, _confident, at, bands_for, snap, zone

# A living room learned in December: strong sun through the windows, a 12 h time constant.
SUNNY_ROOM = [0.0816, 0.957, 0.0062, 2.5, -2.9706, -1.0, 1.8054, 0.3964]
FREE = EnergyReading(grid_power=0, battery_soc=100, feed_in_price=-0.05, import_price=0.3)
# A mild sunny afternoon, a cold night, a warm day after.
COLD_NIGHT = [
    WeatherPoint(at(14) + timedelta(hours=h), t, c)
    for h, t, c in [
        (0, 18.5, 30),
        (2, 18.0, 30),
        (4, 16.5, 60),
        (6, 14.0, 90),
        (8, 12.0, 40),
        (11, 11.0, 15),
        (14, 10.9, 30),
        (17, 14.0, 10),
        (20, 20.0, 10),
        (24, 24.0, 20),
    ]
]


def _engine(theta: list[float]) -> Engine:
    eng = Engine(["lr"], EngineSettings(latitude=LAT, longitude=LON))
    _confident(eng)
    eng.models["lr"].thermal.model.theta = list(theta)
    eng._learn = lambda *a, **k: {}  # the test moves the room by the model; learning from it would move the model
    return eng


def _cycle(eng: Engine, minutes: int, temp: float, occupied: bool = False):
    s = snap(at(14) + timedelta(minutes=minutes), [zone("lr", temp)], forecast=COLD_NIGHT, energy=FREE, occupied=occupied)
    s.outdoor_temp = 18.5
    return eng.step(s, {"lr": SCHEDULE}, 30).decision


def test_free_energy_cools_a_sunny_room_through_a_cold_night_forecast():
    # This afternoon's case: away (16-26), 23.3° and climbing in the sun, a cold night ahead. Each cycle
    # the planner picks again; the room is moved by the same model. It cools throughout and never heats.
    eng = _engine(SUNNY_ROOM)
    model = ThermalModel(theta=list(SUNNY_ROOM))
    temp, modes, aims = 23.3, [], set()
    for i in range(24):  # two hours of free energy
        d = _cycle(eng, 5 * i, temp)
        mode = d.zones["lr"].hvac_mode
        modes.append(mode)
        aims.add(d.zones["lr"].target)
        sun = 0.6
        temp += model.rate(temp, 18.5, sun, temp, float(mode == "heat"), float(mode == "cool"), 0.0, float(i > 6 and mode == "cool")) / 12
    assert "heat" not in modes
    assert modes.count("cool") >= 20, modes
    assert temp < 22.5
    assert max(aims) < 22 and len(aims) <= 3  # past the home band's cooling aim (the simple rules' 22), and steady
    assert eng.models["lr"].thermal.model.confident


def test_free_energy_stores_heat_for_a_cold_night_in_a_room_without_sun():
    shaded = [0.0816, 0.0, 0.0062, 2.5, -2.9706, -1.0, 1.8054, 0.0]
    d = _cycle(_engine(shaded), 0, 20.0)
    lr = d.zones["lr"]
    assert lr.hvac_mode == "heat" and d.soak == "heat" and lr.target > 21.5  # more than the simple rules store


def test_free_energy_aims_stay_inside_the_band_with_someone_home():
    eng = _engine(SUNNY_ROOM)
    plan = eng.free_planner(snap(at(14), [zone("lr", 24.0)], forecast=COLD_NIGHT, energy=FREE, occupied=True), {"lr": SCHEDULE}, {})
    call, aim = plan("lr", 24.0, None)
    assert call == "cool" and 19 <= aim <= 23


def test_the_last_aim_is_kept_unless_another_is_clearly_better():
    model = ThermalModel(theta=list(SUNNY_ROOM))
    away, home = ComfortBand(16, 26, 21), ComfortBand(19, 23, 21)
    steps = [Step(0.25, 18.0, 0.5 if i < 16 else 0.0, 22.0, away, home) for i in range(96)]
    best = plan_free(model, 23.5, steps, 4)
    assert best.call == "cool"
    # Deeper aims can't be reached in the free hour, so they cost the same: last cycle's is kept.
    near = plan_free(model, 23.5, steps, 4, last_aim=best.aim - 1.0)
    assert near.aim == best.aim - 1.0
    far = plan_free(model, 23.5, steps, 4, last_aim=25.5)
    assert far.aim == best.aim


def _decide(temps: dict[str, float], free_plan, forecast=None):
    s = snap(at(14), [zone(z, t) for z, t in temps.items()], forecast=forecast, energy=FREE)
    return decide(
        s,
        bands_for(s),
        classify(s.energy, s.time),
        {z: SetpointLearner() for z in temps},
        DecisionState(),
        DecisionSettings(),
        free_plan=free_plan,
    )


def test_decide_follows_the_planner_and_falls_back_without_it():
    d = _decide({"lr": 21.0}, lambda z, t, r: ("heat", 22.5))
    assert d.zones["lr"].hvac_mode == "heat" and d.zones["lr"].target == pytest.approx(22.5) and d.soak == "heat"
    # The planner saying nothing is worth doing overrides the simple rules, which would pre-cool here.
    hot = [WeatherPoint(at(14) + timedelta(hours=h), 30) for h in range(8)]
    d = _decide({"lr": 21.4}, lambda z, t, r: (None, None), hot)
    assert d.mode == Mode.OFF and d.soak is None
    # No plan (the model isn't confident): the simple rules.
    d = _decide({"lr": 21.4}, lambda z, t, r: None, hot)
    assert d.soak == "cool"


def test_rooms_the_planner_sends_opposite_ways_share_one_outdoor_unit():
    d = _decide({"lr": 21.0, "bed": 22.0}, lambda z, t, r: ("heat", 22.5) if z == "lr" else ("cool", 20.5))
    modes = {z: p.hvac_mode for z, p in d.zones.items()}
    assert sorted(modes.values()) in (["heat", "off"], ["cool", "off"]), modes
    waiting = next(p for p in d.zones.values() if p.hvac_mode == "off")
    assert any(n.startswith("wants") for n in waiting.notes)


def test_the_prediction_uses_the_planner():
    eng = Engine(["lr", "bed"], EngineSettings(latitude=LAT, longitude=LON))
    _confident(eng)
    for m in eng.models.values():
        m.thermal.model.theta = list(SUNNY_ROOM)
    s = snap(at(14), [zone("lr", 23.5), zone("bed", 22.0)], forecast=COLD_NIGHT, energy=FREE, occupied=False)
    s.outdoor_temp = 18.5
    schedules = {"lr": SCHEDULE, "bed": SCHEDULE}
    res = eng.step(s, schedules, 30)
    pred = eng.predict_ahead(s, schedules, control="active", decision=res.decision)
    assert res.decision.zones["lr"].hvac_mode == "cool"
    assert pred["zones"]["lr"][0]["T"] < 23.5


def test_away_it_dips_into_the_away_band_on_the_side_cheaper_to_recover_from():
    hot = [WeatherPoint(at(14) + timedelta(hours=h), t, 10) for h, t in [(0, 30), (3, 36), (6, 34), (9, 30), (14, 24), (20, 30), (24, 36)]]
    cold = [WeatherPoint(at(14) + timedelta(hours=h), t, 10) for h, t in [(0, 16), (3, 14), (6, 10), (9, 6), (14, 4), (20, 12), (24, 16)]]

    def choose(temp, forecast, occupied):
        eng = _engine(SUNNY_ROOM)
        s = snap(at(14), [zone("lr", temp)], forecast=forecast, energy=FREE, occupied=occupied)
        s.outdoor_temp = forecast[0].temperature
        return eng.free_planner(s, {"lr": SCHEDULE}, {})("lr", temp, None)

    # The home band is 19-23. Before a hot evening the room is cooled below it, before a cold night
    # warmed above it: it will drift back toward the home band, the other way it would drift away.
    assert choose(19.5, hot, False) == ("cool", 18.5)
    assert choose(21.0, cold, False) == ("heat", 23.5)
    # With someone home it stays inside the home band.
    assert 19.5 <= choose(19.5, hot, True)[1] <= 22.5
    _, aim = choose(21.0, cold, True)
    assert aim is None or 19.5 <= aim <= 22.5


def _free_afternoon(theta, temp, outdoor, occupied, hours=6):
    """Cycles through a long free period, the room moved by the same model: (modes, aims, final temp)."""
    eng = _engine(theta)
    model = ThermalModel(theta=list(theta))
    fc = [WeatherPoint(at(14) + timedelta(hours=h), outdoor, 10) for h in range(26)]
    history: list[str | None] = []
    modes, aims = [], []
    for i in range(hours * 12):
        s = snap(at(14) + timedelta(minutes=5 * i), [zone("lr", temp)], forecast=fc, energy=FREE, occupied=occupied)
        s.outdoor_temp = outdoor
        d = eng.step(s, {"lr": SCHEDULE}, 10).decision
        mode = d.zones["lr"].hvac_mode
        modes.append(mode)
        if d.soak:
            aims.append(d.zones["lr"].target)
        before = history[-12:-6]
        heated, cooled = before.count("heat") / 6, before.count("cool") / 6
        sun = solar_proxy(s.time, LAT, LON, 10)
        temp += model.rate(temp, outdoor, sun, temp, float(mode == "heat"), float(mode == "cool"), heated, cooled) / 12
        history.append(mode)
    return modes, aims, temp


SHADED_ROOM = [0.0816, 0.0, 0.0062, 2.5, -2.9706, -1.0, 1.8054, 0.0]


@pytest.mark.parametrize("occupied", [True, False])
def test_a_long_free_period_reaches_the_aim_and_never_turns_the_head_around(occupied):
    # A warm afternoon: cooled to the aim and held there, never heated. The aim stays 0.5 inside the band in force.
    modes, aims, temp = _free_afternoon(SHADED_ROOM, 23.5 if occupied else 19.0, 26.0, occupied)
    assert "cool" in modes and "heat" not in modes, modes
    assert modes[-12:].count("cool") < 12, modes  # it got there: the head stops and starts holding the aim
    low = 19.5 if occupied else 16.5
    assert min(aims) >= low and temp >= low - 0.5
    # A cool one: heated and held, never cooled.
    modes, aims, temp = _free_afternoon(SHADED_ROOM, 20.0, 14.0, occupied)
    assert "heat" in modes and "cool" not in modes, modes
    if occupied:  # away it may keep storing heat above the home band, for the night
        assert modes[-12:].count("heat") < 12, modes
    high = 22.5 if occupied else 25.5
    assert max(aims) <= high and temp <= high + 0.5


# -- price moves (energy not free) ---------------------------------------------------------------


def _price_case(now_price, later_price, temp, running=None, outdoor=28.0, sun=0.3, spread=0.05):
    """15:00, home (19-23); the price changes at 17:00 and back at 21:00."""
    model = ThermalModel(theta=list(SUNNY_ROOM))
    model.mse = 0.357**2
    home = ComfortBand(19, 23, 21)
    steps, prices = [], []
    for i in range(96):
        h = 15 + i / 4
        steps.append(Step(0.25, outdoor if h < 21 else 22, sun if h < 19 else 0, 22, home, home))
        p = now_price if h < 17 or h >= 21 else later_price
        prices.append((p, 0.0 if i == 0 else 0.01 + spread * min(1, i / 8)))
    return plan_price(model, temp, steps, prices, kw=0.9, running=running)


def test_it_pre_cools_ahead_of_dear_power_only_when_that_clearly_saves():
    peak = _price_case(0.10, 0.80, 21.8)
    assert peak.call == "cool" and peak.aim < 22 and peak.cost >= 0.02  # the worst case still saves 2c
    assert _price_case(0.10, 0.20, 21.8).call is None  # too little in it to outrun the errors
    assert _price_case(0.10, 0.80, 21.8, spread=0.6).call is None  # nor when the prices are that unsure
    assert _price_case(0.30, 0.31, 21.8).call is None  # flat


def test_it_cools_less_while_power_is_dear_and_cheaper_later():
    coast = _price_case(0.80, 0.10, 22.5, running="cool", outdoor=32, sun=0.6)
    assert coast.call == "cool" and coast.aim >= 22.5  # stops short of the usual 22


def test_a_room_that_needs_cooling_regardless_is_left_alone():
    # Hot enough that the head runs flat out through the dear hours whatever it does before them.
    assert _price_case(0.10, 0.80, 21.8, outdoor=32, sun=0.6).call is None


def test_decide_applies_a_price_move():
    s = snap(at(15), [zone("lr", 21.8)], energy=EnergyReading(grid_power=2000, import_price=0.10))
    d = decide(s, bands_for(s), classify(s.energy, s.time), {"lr": SetpointLearner()}, DecisionState(), DecisionSettings(),
               price_plan=lambda z, t, r: ("cool", 20.5))
    lr = d.zones["lr"]
    assert lr.hvac_mode == "cool" and lr.target == pytest.approx(20.5) and lr.act == "price"
    assert any(n.startswith("cheaper now than later") for n in lr.notes)
    assert d.headline.endswith("while power is cheaper") and any("cheaper now" in r for r in d.reasons)
    # Coasting: dearer now, so a cooling run stops at 22.5 instead of 21.8.
    state = DecisionState()
    state.calls["lr"] = "cool"
    s = snap(at(15), [zone("lr", 22.2, mode="cool")], energy=EnergyReading(grid_power=2000, import_price=0.80))
    d = decide(s, bands_for(s), classify(s.energy, s.time), {"lr": SetpointLearner()}, state, DecisionSettings(),
               price_plan=lambda z, t, r: ("cool", 22.5))
    assert d.zones["lr"].hvac_mode == "off" and d.zones["lr"].act == "price"
    # Left alone: the usual control.
    d = _decide({"lr": 21.0}, lambda z, t, r: None)
    s = snap(at(15), [zone("lr", 22.2)], energy=EnergyReading(grid_power=2000, import_price=0.30))
    d = decide(s, bands_for(s), classify(s.energy, s.time), {"lr": SetpointLearner()}, DecisionState(), DecisionSettings(),
               price_plan=lambda z, t, r: (None, None))
    assert d.zones["lr"].act is None and d.zones["lr"].hvac_mode == "off"


def test_the_engine_shifts_cooling_to_cheaper_power_and_the_option_turns_it_off():
    def run(price_shift: bool):
        eng = _engine(SUNNY_ROOM)
        eng.settings.decision.price_shift = price_shift
        eng.models["lr"].thermal.model.mse = 0.357**2
        eng.models["lr"].typical_kw = 0.9
        # A known evening: importing at 80c from 17:00 to 21:00, 10c otherwise.
        forecast = [(at(15), 0.10), (at(17), 0.80), (at(21), 0.10)]
        reading = EnergyReading(grid_power=2000, battery_soc=10, import_price=0.10, feed_in_price=0.05, import_forecast=forecast)
        warm = [WeatherPoint(at(15) + timedelta(hours=h), 28 if h < 6 else 22, 30) for h in range(26)]
        s = snap(at(15), [zone("lr", 21.8)], forecast=warm, energy=reading)
        s.outdoor_temp = 28.0
        return eng.step(s, {"lr": SCHEDULE}, 30).decision.zones["lr"]

    on = run(True)
    assert on.act == "price" and on.hvac_mode == "cool" and on.target < 22, (on.act, on.notes)
    off = run(False)
    assert off.act is None and off.hvac_mode == "off"


def test_a_pre_cool_on_cheap_power_holds_steady_and_hands_over_when_power_turns_dear():
    eng = _engine(SUNNY_ROOM)
    eng.models["lr"].thermal.model.mse = 0.357**2
    eng.models["lr"].typical_kw = 0.9
    model = ThermalModel(theta=list(SUNNY_ROOM))
    forecast = [(at(15), 0.10), (at(17), 0.80), (at(21), 0.10)]
    warm = [WeatherPoint(at(15) + timedelta(hours=h), 28 if h < 6 else 22, 30) for h in range(26)]
    temp, history, acts, setpoints = 21.8, [], [], []
    for i in range(36):  # 15:00 to 18:00
        t = at(15) + timedelta(minutes=5 * i)
        price = 0.10 if t < at(17) else 0.80
        reading = EnergyReading(grid_power=2000, battery_soc=10, import_price=price, feed_in_price=0.05, import_forecast=forecast)
        s = snap(t, [zone("lr", temp, mode=history[-1] if history and history[-1] else "off")], forecast=warm, energy=reading)
        s.outdoor_temp = 28.0
        z = eng.step(s, {"lr": SCHEDULE}, 30).decision.zones["lr"]
        mode = z.hvac_mode if z.hvac_mode in ("heat", "cool") else None
        acts.append((t.hour, z.act, mode, z.target))
        if mode and z.act == "price":
            setpoints.append(z.setpoint)
        before = history[-12:-6]
        sun = solar_proxy(t, LAT, LON, 30)
        temp += model.rate(temp, 28.0, sun, temp, float(mode == "heat"), float(mode == "cool"), before.count("heat") / 6, before.count("cool") / 6) / 12
        history.append(mode)
    assert "heat" not in history
    assert any(h < 17 and a == "price" and m == "cool" for h, a, m, _ in acts)  # pre-cooled on the cheap power
    assert len(set(setpoints)) <= 3, setpoints  # not a new setpoint every cycle
    assert not any(h >= 17 and a == "price" and aim < 22 for h, a, _, aim in acts)  # no pre-cooling once power is dear


def test_a_short_break_in_free_energy_keeps_the_way_the_head_was_turned():
    eng = _engine(SUNNY_ROOM)
    t = at(14)
    _cycle(eng, 0, 23.3)
    way = eng.free_aims["lr"][1]
    assert way == "cool"
    s = snap(t + timedelta(minutes=5), [zone("lr", 22.9)], forecast=COLD_NIGHT, energy=EnergyReading(grid_power=2000, import_price=0.3), occupied=False)
    s.outdoor_temp = 18.5
    eng.step(s, {"lr": SCHEDULE}, 30)  # a cloud: not free for a cycle
    assert eng.free_aims["lr"][1] == "cool"
    s.time = t + timedelta(minutes=50)
    eng.step(s, {"lr": SCHEDULE}, 30)  # not free for 45 minutes: a new free period starts afresh
    assert eng.free_aims == {}
