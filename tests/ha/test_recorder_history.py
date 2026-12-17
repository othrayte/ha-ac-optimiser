"""The dialog's older times from the recorder. In its own module: the recorder has to start before hass."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant

from custom_components.ac_optimiser.const import DOMAIN

from .test_integration import _setup, climate_calls, world  # noqa: F401 (fixtures)


@pytest.fixture(autouse=True)
def mock_recorder_before_hass(async_test_recorder) -> None:
    """Prepare the recorder's database before hass starts."""


async def test_status_card_history_from_the_recorder(recorder_mock, hass: HomeAssistant, world, hass_ws_client, freezer) -> None:  # noqa: F811
    """With the recorder, older times come from the Decision sensor's recorded points, one per cycle."""
    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

    entry = await _setup(hass)
    for _ in range(2):
        freezer.tick(timedelta(minutes=5))
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    live = entry.runtime_data.timeline
    assert len(live.system) == 3
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/history", "entity_id": "sensor.ac_optimiser_decision", "start": live.system[0]["t"] - 60, "end": live.system[-1]["t"] + 60}
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["system"] == live.system
    assert msg["result"]["zones"] == live.zones


def _write_samples(folder: str, rows: list[dict[str, str]]) -> None:
    """Replace the sample log with these rows, each in its month's file, in order."""
    import csv
    import os
    import shutil

    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    for row in rows:
        path = os.path.join(folder, f"samples-{row['time'][:7]}.csv")
        new = not os.path.exists(path)
        with open(path, "a", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(row))
            if new:
                writer.writeheader()
            writer.writerow(row)


def _read_samples(folder: str) -> list[dict[str, str]]:
    """Every row of the sample log, oldest month first."""
    import csv
    import glob

    rows: list[dict[str, str]] = []
    for path in sorted(glob.glob(f"{folder}/samples-*.csv")):
        with open(path, newline="", encoding="utf-8") as fh:
            rows += list(csv.DictReader(fh))
    return rows


async def test_status_card_history_from_the_sample_log_then_the_recorder(
    recorder_mock, hass: HomeAssistant, world, hass_ws_client, freezer  # noqa: F811
) -> None:
    """A day that starts before the recorder's oldest state: the sample log fills the start, and the
    cycles the recorder has aren't repeated from the sample log."""
    from datetime import datetime

    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

    entry = await _setup(hass)
    for _ in range(2):
        freezer.tick(timedelta(minutes=5))
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    coord = entry.runtime_data
    live = coord.timeline
    rows = await hass.async_add_executor_job(_read_samples, coord.log_dir)
    assert len(rows) == 3  # the same cycles as the recorder
    older = dict(rows[0], time=(datetime.fromisoformat(rows[0]["time"]) - timedelta(hours=1)).isoformat())
    await hass.async_add_executor_job(_write_samples, coord.log_dir, [older, *rows])
    t_old = live.system[0]["t"] - 3600

    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/history", "entity_id": "sensor.ac_optimiser_decision", "start": t_old - 60, "end": live.system[-1]["t"] + 60}
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    data = msg["result"]
    assert [p["t"] for p in data["system"]] == [t_old] + [p["t"] for p in live.system]
    assert data["system"][1:] == live.system
    for zid, pts in live.zones.items():
        assert [p["t"] for p in data["zones"][zid]] == [t_old] + [p["t"] for p in pts]
        assert data["zones"][zid][1:] == pts
    assert data["oldest"] == t_old


async def test_a_new_install_learns_from_what_the_recorder_already_holds(recorder_mock, hass: HomeAssistant, world, freezer) -> None:  # noqa: F811
    """Before the optimiser is set up, HA has recorded the rooms and heads for half a day: setting it up
    learns from that history in the background, so its models don't start empty."""
    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

    head = {"hvac_modes": ["cool", "heat", "dry", "heat_cool", "off"], "min_temp": 18, "max_temp": 30, "target_temp_step": 1}
    lr = 18.0
    for i in range(12 * 12):  # every 5 minutes for 12 h: the living room heats for an hour, then is off for an hour
        heating = (i // 12) % 2 == 0
        lr += 0.15 if heating else -0.08
        hass.states.async_set("climate.living_room", "heat" if heating else "off", {**head, "temperature": 23, "current_temperature": round(lr + 1, 1)})
        hass.states.async_set("sensor.lr_temp", str(round(lr, 2)), {"unit_of_measurement": "°C"})
        hass.states.async_set("sensor.bed_temp", str(round(20 + 0.01 * (i % 7), 2)), {"unit_of_measurement": "°C"})
        hass.states.async_set("sensor.ac_power", "0.9" if heating else "0.004", {"unit_of_measurement": "kW"})
        hass.states.async_set("weather.home", "sunny", {"temperature": round(14 + 0.02 * i, 2), "humidity": 70, "cloud_coverage": 20})
        await hass.async_block_till_done()
        freezer.tick(timedelta(minutes=5))
    await async_wait_recording_done(hass)

    entry = await _setup(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    engine = entry.runtime_data.engine
    assert engine.stale == set()
    lr_model = engine.models["living_room"]
    assert lr_model.thermal.model.samples > 10  # 30-minute samples from the recorded half day
    assert 0.89 < lr_model.typical_kw < 0.95  # moving from 1 kW toward the 0.9 kW it drew (recorded in kW)
    assert engine.standby.watts == pytest.approx(4.0)  # the meter's 0.004 kW with every head off
    assert any(r[2] == "heat" for r in lr_model.thermal.recent)


@pytest.mark.parametrize("enable_statistics", [True])
async def test_recorded_rows_take_the_ac_power_from_its_5_minute_statistics(recorder_mock, hass: HomeAssistant, world, freezer) -> None:  # noqa: F811
    """A meter with statistics: each row's AC power is the mean of the 5 minutes after it, in watts."""
    from homeassistant.setup import async_setup_component
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done, do_adhoc_statistics

    from custom_components.ac_optimiser.recorded import async_recorded_rows

    from .test_integration import GLOBAL, ZONES

    await async_setup_component(hass, "sensor", {})
    meter = {"unit_of_measurement": "kW", "device_class": "power", "state_class": "measurement"}
    start = dt_util.now().replace(second=0, microsecond=0)
    start = start - timedelta(minutes=start.minute % 5) + timedelta(minutes=5)
    freezer.move_to(start)
    for i in range(20):  # a minute apart: 0.6 kW for 10 minutes, then 1.2 kW
        hass.states.async_set("sensor.ac_power", "0.6" if i < 10 else "1.2", meter)
        hass.states.async_set("sensor.lr_temp", str(20 + 0.01 * i), {"unit_of_measurement": "°C"})
        await hass.async_block_till_done()
        freezer.tick(timedelta(minutes=1))
    await async_wait_recording_done(hass)
    freezer.tick(timedelta(minutes=1))  # the last 5 minutes have ended
    for k in range(5):  # each compiles the 5 minutes before its start
        do_adhoc_statistics(hass, start=start + timedelta(minutes=5 * k))
    await async_wait_recording_done(hass)

    rows = await async_recorded_rows(hass, GLOBAL, ZONES, start - timedelta(minutes=1), start + timedelta(minutes=20))
    by = {r["time"][11:16]: r for r in rows}
    at = lambda m: (start + timedelta(minutes=m)).strftime("%H:%M")
    assert float(by[at(0)]["ac_w"]) == pytest.approx(600)  # the 5 minutes after each row
    assert float(by[at(5)]["ac_w"]) == pytest.approx(600)
    assert float(by[at(10)]["ac_w"]) == pytest.approx(1200)
    assert float(by[at(15)]["ac_w"]) == pytest.approx(1200)
    assert by[at(10)]["living_room_room"] == "20.1"


@pytest.mark.parametrize("enable_statistics", [True])
async def test_hourly_statistics_from_the_recorded_history(recorder_mock, hass: HomeAssistant, world, hass_ws_client, freezer) -> None:  # noqa: F811
    """On start, the hours HA already recorded are written as the optimiser's hourly statistics, and a
    room's dialog gets them for times older than the Decision sensor's points."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

    head = {"hvac_modes": ["cool", "heat", "dry", "heat_cool", "off"], "min_temp": 18, "max_temp": 30, "target_temp_step": 1}
    client = await hass_ws_client(hass)  # before moving the clock, while its token is valid
    start = dt_util.now().replace(minute=0, second=0, microsecond=0) - timedelta(hours=6)
    freezer.move_to(start)
    for i in range(6 * 12):  # every 5 minutes for 6 h: the living room heats for the first half of each hour
        heating = i % 12 < 6
        hass.states.async_set("climate.living_room", "heat" if heating else "off", {**head, "temperature": 23, "current_temperature": 20})
        hass.states.async_set("sensor.lr_temp", str(20 + i * 0.01), {"unit_of_measurement": "°C"})
        hass.states.async_set("sensor.ac_power", "900" if heating else "3", {"unit_of_measurement": "W"})
        hass.states.async_set("weather.home", "sunny", {"temperature": 14.0 + 0.02 * (i % 2), "humidity": 70, "cloud_coverage": 20})
        await hass.async_block_till_done()
        freezer.tick(timedelta(minutes=5))
    freezer.tick(timedelta(minutes=3))
    await async_wait_recording_done(hass)

    entry = await _setup(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    await async_wait_recording_done(hass)
    coord = entry.runtime_data
    assert coord.hours_next == dt_util.now().replace(minute=0, second=0, microsecond=0).timestamp()

    ids = {"ac_optimiser:living_room_temperature", "ac_optimiser:living_room_heating", "ac_optimiser:outdoor_temperature"}
    found = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, dt_util.now(), ids, "hour", None, {"mean", "min", "max"}
    )
    temps = found["ac_optimiser:living_room_temperature"]
    assert len(temps) == 6
    assert temps[1]["mean"] == pytest.approx(20.175, abs=0.01) and temps[1]["min"] == pytest.approx(20.12) and temps[1]["max"] == pytest.approx(20.23)
    assert all(r["mean"] == pytest.approx(50) for r in found["ac_optimiser:living_room_heating"][1:])  # half of each hour
    assert found["ac_optimiser:outdoor_temperature"][2]["mean"] == pytest.approx(14.01, abs=0.005)

    # A room's dialog: hours older than the Decision sensor's points come from the statistics.
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/history", "entity_id": "sensor.ac_optimiser_living_room_comfort_target",
         "start": int(start.timestamp()), "end": int(dt_util.now().timestamp()) - 60}
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    hours = msg["result"]["hours"]["living_room"]
    assert [h["t"] for h in hours] == [int(start.timestamp()) + 3600 * k for k in range(6)]
    assert hours[1]["T"][1] == pytest.approx(20.18, abs=0.01) and hours[1]["heat"] == pytest.approx(0.5)
    assert msg["result"]["oldest"] == int(start.timestamp())

    # The next hour is written a few minutes past it, without writing the earlier ones again.
    freezer.tick(timedelta(hours=1))
    await coord.async_write_hours()
    assert coord.hours_next == dt_util.now().replace(minute=0, second=0, microsecond=0).timestamp()
