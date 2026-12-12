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
