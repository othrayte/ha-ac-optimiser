"""The status cards' data: timeline points, the forward prediction and seeding from the sample log."""

from __future__ import annotations

import time as clock
from datetime import timedelta

import pytest

from custom_components.ac_optimiser.core.comfort import ComfortSettings, Nudge
from custom_components.ac_optimiser.core.decision import DecisionState
from custom_components.ac_optimiser.core.engine import Engine, EngineSettings
from custom_components.ac_optimiser.core.timeline import (
    Timeline,
    bands_for,
    decision_points,
    plan_fields,
    seed_from_samples,
    system_point,
    zone_point,
)
from custom_components.ac_optimiser.core.types import EnergyReading, WeatherPoint

from .test_core import LAT, LON, SCHEDULE, _confident, at, run, snap, zone

FREE = EnergyReading(grid_power=0, battery_soc=100, feed_in_price=-0.03, import_price=0.04)


def test_free_energy_moves_the_start_edge():
    fc = [WeatherPoint(at(12) + timedelta(hours=h), 25 + h) for h in range(8)]
    d, _ = run(snap(at(12), [zone("lr", 21.4), zone("bed", 20.6)], forecast=fc, energy=FREE))
    lr = d.zones["lr"]
    assert lr.act == "free"
    assert lr.start_high == pytest.approx(20.8)  # aim 20.5 + 0.3, instead of the band top (23)
    assert lr.start_low == 19
    assert plan_fields(lr, d, "active")["e"] == [19, 20.8]


def test_no_act_leaves_the_band_edges():
    d, _ = run(snap(at(12), [zone("lr", 21.0), zone("bed", 21.0)]))
    p = d.zones["lr"]
    assert (p.start_low, p.start_high, p.act) == (19, 23, None)
    assert "e" not in plan_fields(p, d, "active")


def test_preconditioning_moves_the_edge_to_the_next_band():
    sched = {
        day: [
            {"from": "00:00:00", "to": "06:00:00", "data": {"min": 16, "max": 26}},
            {"from": "06:00:00", "to": "23:59:59.999999", "data": {"min": 20, "max": 23}},
        ]
        for day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    }
    s = snap(at(5, 15), [zone("lr", 17.0)])
    from custom_components.ac_optimiser.core.comfort import comfort_band

    future = {"lr": [(at(6), comfort_band("lr", sched, at(6), ComfortSettings(ideal=21), occupied=True, arriving=False, nudges=[])[0])]}
    d, _ = run(s, schedule=sched, future_bands=future, ac_rate=lambda z, direction, t: 1.5)
    p = d.zones["lr"]
    assert (p.call, p.act, p.start_low) == ("heat", "pre", 20)


def test_why_a_want_is_not_served():
    state = DecisionState(family="off", family_since=at(11, 57), last_active_family="cool", last_active_until=at(11, 57))
    d, _ = run(snap(at(12), [zone("lr", 18.5), zone("bed", 21)]), state=state)
    assert d.lockout
    assert plan_fields(d.zones["lr"], d, "active")["d"] == "lockout"
    d, _ = run(snap(at(12), [zone("lr", 18.5), zone("bed", 21)]))
    assert plan_fields(d.zones["lr"], d, "off")["d"] == "control_off"
    assert plan_fields(d.zones["lr"], d, "paused")["d"] == "paused"
    assert "d" not in plan_fields(d.zones["lr"], d, "active")  # being served


def test_band_fields_for_presence_and_nudges():
    s = ComfortSettings(ideal=21)
    home = bands_for("lr", SCHEDULE, at(12), s, occupied=True, arriving=False, nudges=[])
    assert home == {"b": [19, 23]}
    away = bands_for("lr", SCHEDULE, at(12), s, occupied=False, arriving=False, nudges=[])
    assert away == {"b": [16, 26], "h": [19, 23], "pr": "away"}
    arriving = bands_for("lr", SCHEDULE, at(12), s, occupied=False, arriving=True, nudges=[])
    assert arriving == {"b": [19, 23], "pr": "arriving", "aw": [16, 26]}
    nudge = Nudge(delta=-1, expires=at(13), zone_id="lr", created=at(11))
    nudged = bands_for("lr", SCHEDULE, at(12), s, occupied=True, arriving=False, nudges=[nudge])
    assert nudged == {"b": [18, 22], "h": [19, 23], "n": -1}


def _engine() -> Engine:
    eng = Engine(["lr", "bed"], EngineSettings(latitude=LAT, longitude=LON))
    _confident(eng)
    return eng


def _cold(minutes: int = 0):
    s = snap(at(9) + timedelta(minutes=minutes), [zone("lr", 17.0), zone("bed", 21.0)],
             energy=EnergyReading(grid_power=500, ac_power=0, import_price=0.3))
    s.outdoor_temp = 8.0
    return s


def test_prediction_does_not_change_what_is_sent():
    """The prediction runs the decision logic on a copy of the state: the real decisions are the same with or without it."""
    plain, predicted = _engine(), _engine()
    schedules = {"lr": SCHEDULE, "bed": SCHEDULE}
    for i in range(12):
        a = plain.step(_cold(5 * i), schedules, 80)
        predicted.predict_ahead(_cold(5 * i), schedules, control="active")
        b = predicted.step(_cold(5 * i), schedules, 80)
        predicted.predict_ahead(_cold(5 * i), schedules, control="active")
        assert [(p.hvac_mode, p.setpoint) for p in a.decision.zones.values()] == [(p.hvac_mode, p.setpoint) for p in b.decision.zones.values()]
    assert plain.state.as_dict() == predicted.state.as_dict()


def test_prediction_with_control_active_heats_the_cold_room():
    eng = _engine()
    schedules = {"lr": SCHEDULE, "bed": SCHEDULE}
    eng.step(_cold(), schedules, 80)
    started = clock.perf_counter()
    pred = eng.predict_ahead(_cold(), schedules, control="active")
    assert clock.perf_counter() - started < 0.5
    lr = pred["zones"]["lr"]
    assert len(lr) == 36 and len(pred["system"]) == 36
    assert lr[0]["m"] == "heat" and lr[0]["w"] == "heat"
    assert lr[5]["T"] > 17.0
    assert pred["system"][0]["m"] == "heat"
    assert all(p["b"] for p in lr)


def test_prediction_with_control_off_keeps_the_heads_as_they_are():
    eng = _engine()
    s = snap(at(9), [zone("lr", 17.0, mode="heat", setpoint=21), zone("bed", 21.0)])
    s.outdoor_temp = 8.0
    pred = eng.predict_ahead(s, {"lr": SCHEDULE, "bed": SCHEDULE}, control="off")
    lr = pred["zones"]["lr"]
    assert lr[0]["hm"] == "heat" and lr[0]["hs"] == 21
    assert "m" not in lr[0]  # nothing is commanded
    assert lr[5]["T"] > 17.0
    assert pred["system"][0]["c"] == "off"


def test_prediction_without_a_confident_model_has_bands_but_no_temperatures():
    eng = Engine(["lr"], EngineSettings(latitude=LAT, longitude=LON))
    pred = eng.predict_ahead(snap(at(9), [zone("lr", 17.0)]), {"lr": SCHEDULE}, control="active")
    assert all("T" not in p and p["b"] for p in pred["zones"]["lr"])


def test_timeline_keeps_26_hours_and_roundtrips():
    tl = Timeline()
    for i in range(30 * 12):
        t = at(0) + timedelta(minutes=5 * i)
        tl.add(t, {"t": int(t.timestamp()), "c": "off"}, {"lr": {"t": int(t.timestamp()), "T": 20.0}})
    now = at(0) + timedelta(minutes=5 * (30 * 12 - 1))
    assert tl.system[0]["t"] >= int((now - timedelta(hours=26)).timestamp())
    assert len(tl.zones["lr"]) == len(tl.system)
    again = Timeline.from_dict(tl.as_dict())
    assert again.as_dict() == tl.as_dict()


def test_seed_from_the_sample_log():
    rows = [
        {"time": at(10).isoformat(), "occupied": "1", "arriving": "0", "energy": "curtailed", "feed_in_price": "0.0",
         "lr_room": "22.5", "lr_band_low": "19", "lr_band_high": "23", "lr_economy": "0", "lr_head_mode": "cool", "lr_head_setpoint": "21"},
        {"time": at(10, 5).isoformat(), "occupied": "0", "arriving": "0", "energy": "exporting", "feed_in_price": "-0.01",
         "lr_room": "22.4", "lr_band_low": "16", "lr_band_high": "26", "lr_economy": "1", "lr_head_mode": "off", "lr_head_setpoint": ""},
        {"time": at(10, 10).isoformat(), "occupied": "0", "arriving": "0", "energy": "exporting", "feed_in_price": "0.05",
         "lr_room": "", "lr_band_low": "16", "lr_band_high": "26", "lr_economy": "1", "lr_head_mode": "off"},
        {"time": (at(10) - timedelta(days=2)).isoformat(), "energy": "importing", "lr_band_low": "19", "lr_band_high": "23"},
    ]
    tl = seed_from_samples(rows, ["lr"], ComfortSettings(), at(10, 15))
    assert [p.get("f") for p in tl.system] == [1, 1, None]
    lr = tl.zones["lr"]
    assert lr[0] == {"t": int(at(10).timestamp()), "T": 22.5, "b": [19.0, 23.0], "hm": "cool", "hs": 21.0}
    assert lr[1]["h"] == [19.0, 23.0] and lr[1]["pr"] == "away"
    assert "T" not in lr[2]


def test_points_from_a_recorded_decision():
    """Newer Decision states carry their points; older ones convert to the same points, less what they didn't record."""
    fc = [WeatherPoint(at(12) + timedelta(hours=h), 25 + h) for h in range(8)]
    s = snap(at(12), [zone("lr", 24.0, "cool", 22), zone("bed", 20.6)], forecast=fc)
    d, _ = run(s)
    settings = ComfortSettings(ideal=21)
    live_system = system_point(at(12), d, "active")
    live_zones = {}
    for z in s.zones:
        bands = bands_for(z.zone_id, SCHEDULE, at(12), settings, occupied=True, arriving=False, nudges=[])
        live_zones[z.zone_id] = zone_point(at(12), d.zones[z.zone_id].temp, bands, plan_fields(d.zones[z.zone_id], d, "active"),
                                           (z.head.hvac_mode, z.head.setpoint))
    attrs = d.as_dict() | {"shadow_mode": False, "actual": {z.zone_id: {"hvac_mode": z.head.hvac_mode, "setpoint": z.head.setpoint} for z in s.zones}}

    stored = decision_points(attrs | {"card_point": {"system": live_system, "zones": live_zones}}, settings)
    assert stored == (live_system, live_zones)

    system, zones = decision_points(attrs, settings)
    assert system == live_system
    assert live_zones["lr"]["w"] == "cool"
    for zid, p in live_zones.items():
        assert zones[zid] == {k: v for k, v in p.items() if k not in ("e", "a", "n")}, zid

    system, zones = decision_points(attrs | {"shadow_mode": True}, settings)
    assert system["c"] == "off" and zones["lr"]["d"] == "control_off"
    system, zones = decision_points(attrs, settings, "paused")
    assert system["c"] == "paused" and zones["lr"]["d"] == "paused"
    assert decision_points({"time": "not a time"}, settings) is None


def test_prediction_holds_off_when_the_real_decision_does():
    """A room just over its band that will cool by itself: neither the decision nor the prediction cools it."""
    eng = _engine()
    s = snap(at(12), [zone("lr", 23.45), zone("bed", 21.0)], energy=EnergyReading(grid_power=500, ac_power=0, import_price=0.3))
    s.outdoor_temp = 8.0
    res = eng.step(s, {"lr": SCHEDULE, "bed": SCHEDULE}, 80)
    lr = res.decision.zones["lr"]
    assert lr.hvac_mode == "off" and any(n.startswith("holding off") for n in lr.notes)
    pred = eng.predict_ahead(s, {"lr": SCHEDULE, "bed": SCHEDULE}, control="active", decision=res.decision)
    assert "m" not in pred["zones"]["lr"][0]
    assert pred["zones"]["lr"][0].get("ho") == 1


def test_prediction_draws_the_confident_zone_while_another_is_still_learning():
    eng = _engine()
    eng.models["bed"].thermal.model.samples, eng.models["bed"].thermal.model.trusted = 10, False
    pred = eng.predict_ahead(_cold(), {"lr": SCHEDULE, "bed": SCHEDULE}, control="active")
    assert pred["zones"]["lr"][5]["T"] > 17.0
    assert all("T" not in p for p in pred["zones"]["bed"])


def test_nudge_in_a_point_is_capped_like_the_band():
    nudges = [Nudge(delta=2, expires=at(13)), Nudge(delta=3, expires=at(13))]
    out = bands_for("lr", SCHEDULE, at(12), ComfortSettings(ideal=21), occupied=False, arriving=False, nudges=nudges)
    assert out["n"] == 3 and out["b"] == [19.0, 29.0]
