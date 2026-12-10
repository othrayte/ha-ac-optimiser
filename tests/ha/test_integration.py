"""Home Assistant level tests: config flow, setup, entities, services, read-only guarantee."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ac_optimiser.const import DEFAULT_OPTIONS, DOMAIN

SCHEDULE = {
    day: [{"from": "00:00:00", "to": "23:59:59.999999", "data": {"min": 19, "max": 23}}]
    for day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
}

GLOBAL = {
    "name": "AC Optimiser",
    "weather": "weather.home",
    "presence": ["person.resident"],
    "arriving": "timer.precondition_house",
    "grid_power": "sensor.mains",
    "grid_invert": False,
    "battery_soc": "sensor.soc",
    "battery_charge_power": "sensor.batt_charge",
    "battery_discharge_power": "sensor.batt_discharge",
    "ac_power": "sensor.ac_power",
    "import_price": "sensor.general_price",
    "feed_in_price": "sensor.feed_in_price",
    "feed_in_forecast": "sensor.feed_in_forecast",
}
ZONES = [
    {"name": "Living Room", "zone_id": "living_room", "climate": "climate.living_room", "room_temp": "sensor.lr_temp",
     "room_humidity": "sensor.lr_hum", "schedule": "schedule.house", "weight": 1.0},
    {"name": "Bedroom", "zone_id": "bedroom", "climate": "climate.bedroom", "room_temp": "sensor.bed_temp",
     "room_humidity": "sensor.bed_hum", "schedule": "schedule.bedroom", "weight": 1.5},
]


@pytest.fixture
def climate_calls(hass: HomeAssistant) -> list[ServiceCall]:
    """Register fake climate services so we can prove v0.1 never calls them."""
    calls: list[ServiceCall] = []

    async def record(call: ServiceCall) -> None:
        calls.append(call)

    for svc in ("set_hvac_mode", "set_temperature", "set_fan_mode", "turn_on", "turn_off"):
        hass.services.async_register("climate", svc, record)
    return calls


@pytest.fixture
async def world(hass: HomeAssistant, climate_calls) -> dict[str, Any]:
    hass.config.latitude, hass.config.longitude = -33.87, 151.21
    head = {"hvac_modes": ["cool", "heat", "dry", "heat_cool", "off"], "min_temp": 18, "max_temp": 30, "target_temp_step": 1}
    hass.states.async_set("climate.living_room", "heat", {**head, "temperature": 21, "current_temperature": 20.5})
    hass.states.async_set("climate.bedroom", "off", {**head, "temperature": 20, "current_temperature": None})
    hass.states.async_set("sensor.lr_temp", "18.4", {"unit_of_measurement": "°C"})
    hass.states.async_set("sensor.lr_hum", "55", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.bed_temp", "20.0", {"unit_of_measurement": "°C"})
    hass.states.async_set("sensor.bed_hum", "60", {"unit_of_measurement": "%"})
    hass.states.async_set("weather.home", "sunny", {"temperature": 14.0, "humidity": 70, "cloud_coverage": 20})
    hass.states.async_set("person.resident", "home")
    hass.states.async_set("timer.precondition_house", "idle")
    hass.states.async_set("sensor.mains", "-4800", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.soc", "60", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.batt_charge", "0.0", {"unit_of_measurement": "kW"})
    hass.states.async_set("sensor.batt_discharge", "5.0", {"unit_of_measurement": "kW"})
    hass.states.async_set("sensor.ac_power", "850", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.general_price", "0.44")
    hass.states.async_set("sensor.feed_in_price", "0.196")
    hass.states.async_set(
        "sensor.feed_in_forecast", "0.09",
        {"forecasts": [{"start_time": "2026-12-10T10:00:01+00:00", "per_kwh": 0.09}, {"start_time": "2026-12-10T11:00:01+00:00", "per_kwh": 0.3}]},
    )

    async def get_forecasts(call: ServiceCall) -> dict[str, Any]:
        return {"weather.home": {"forecast": [{"datetime": "2030-01-01T00:00:00+00:00", "temperature": 15.0, "cloud_coverage": 10}]}}

    async def get_schedule(call: ServiceCall) -> dict[str, Any]:
        return {eid: SCHEDULE for eid in call.data["entity_id"]}

    hass.services.async_register("weather", "get_forecasts", get_forecasts, supports_response=SupportsResponse.ONLY)
    hass.services.async_register("schedule", "get_schedule", get_schedule, supports_response=SupportsResponse.ONLY)
    return {}


async def test_config_flow_two_zones(hass: HomeAssistant, world) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    user = {k: v for k, v in GLOBAL.items()}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], user)
    assert result["step_id"] == "zone"
    z1 = {k: v for k, v in ZONES[0].items() if k != "zone_id"} | {"add_another": True}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], z1)
    assert result["step_id"] == "zone"
    # Same head twice is rejected.
    dup = {k: v for k, v in ZONES[1].items() if k != "zone_id"} | {"climate": "climate.living_room", "add_another": False}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], dup)
    assert result["errors"] == {"climate": "duplicate_climate"}
    z2 = {k: v for k, v in ZONES[1].items() if k != "zone_id"} | {"add_another": False}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], z2)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    data = result["data"]
    assert [z["zone_id"] for z in data["zones"]] == ["living_room", "bedroom"]
    await hass.async_block_till_done()
    assert hass.states.get("sensor.ac_optimiser_decision") is not None


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="AC Optimiser", data={**GLOBAL, "zones": ZONES}, options=dict(DEFAULT_OPTIONS), unique_id="ac_optimiser")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_setup_creates_entities_and_proposes_without_acting(hass: HomeAssistant, world, climate_calls) -> None:
    await _setup(hass)
    decision = hass.states.get("sensor.ac_optimiser_decision")
    assert decision is not None
    # Living room 18.4 is below its 19-23 band: heat it. Bedroom at 20.0 is inside its band.
    assert decision.state.startswith("Heating living_room")
    assert decision.attributes["shadow_mode"] is True
    assert decision.attributes["mode"] == "heat"
    assert hass.states.get("sensor.ac_optimiser_proposed_mode").state == "heat"
    sp = hass.states.get("sensor.ac_optimiser_living_room_proposed_setpoint")
    assert sp is not None and float(sp.state) >= 21
    assert sp.attributes["actual"]["hvac_mode"] == "heat"
    price = hass.states.get("sensor.ac_optimiser_marginal_energy_price")
    assert price.attributes["category"] == "exporting" and float(price.state) == pytest.approx(0.196)
    assert hass.states.get("sensor.ac_optimiser_bedroom_comfort_target") is not None
    assert hass.states.get("sensor.ac_optimiser_bedroom_in_3_h_without_ac") is not None
    assert hass.states.get("sensor.ac_optimiser_bedroom_head_bias") is not None
    assert climate_calls == []  # read-only


async def test_nudge_service_and_buttons(hass: HomeAssistant, world) -> None:
    await _setup(hass)
    await hass.services.async_call(DOMAIN, "nudge", {"delta": 1, "zone": "bedroom", "hours": 2}, blocking=True)
    await hass.async_block_till_done()
    target = hass.states.get("sensor.ac_optimiser_bedroom_comfort_target")
    assert float(target.state) == pytest.approx(22.0)
    assert target.attributes["nudges"][0]["delta"] == 1
    await hass.services.async_call("button", "press", {"entity_id": "button.ac_optimiser_bedroom_clear_nudges"}, blocking=True)
    await hass.async_block_till_done()
    assert float(hass.states.get("sensor.ac_optimiser_bedroom_comfort_target").state) == pytest.approx(21.0)
    await hass.services.async_call("button", "press", {"entity_id": "button.ac_optimiser_living_room_cooler"}, blocking=True)
    await hass.async_block_till_done()
    assert float(hass.states.get("sensor.ac_optimiser_living_room_comfort_target").state) == pytest.approx(20.0)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "nudge", {"delta": 1, "zone": "kitchen"}, blocking=True)


async def test_control_switch_refuses_in_v01(hass: HomeAssistant, world) -> None:
    await _setup(hass)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.ac_optimiser_active_control"}, blocking=True)
    assert hass.states.get("switch.ac_optimiser_active_control").state == "off"


async def test_unavailable_inputs_degrade_gracefully(hass: HomeAssistant, world) -> None:
    for eid in ("sensor.mains", "sensor.soc", "sensor.lr_temp", "sensor.ac_power", "weather.home"):
        hass.states.async_set(eid, "unavailable")
    await _setup(hass)
    decision = hass.states.get("sensor.ac_optimiser_decision")
    assert decision is not None
    assert decision.attributes["zones"]["living_room"]["temperature"] is None
    assert hass.states.get("sensor.ac_optimiser_marginal_energy_price").attributes["category"] == "unknown"


async def test_learning_persists_across_reload(hass: HomeAssistant, world, hass_storage) -> None:
    entry = await _setup(hass)
    coord = entry.runtime_data
    coord.engine.models["living_room"].thermal.model.samples = 42
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass_storage[f"{DOMAIN}.models"]["data"]["climate.living_room"]["thermal"]["samples"] == 42
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.engine.models["living_room"].thermal.model.samples == 42


async def test_options_flow_updates_and_reloads(hass: HomeAssistant, world) -> None:
    entry = await _setup(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "init"
    new = {**DEFAULT_OPTIONS, "home_tolerance": 1.0, "away_widen": 4.0}
    result = await hass.config_entries.options.async_configure(result["flow_id"], new)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["home_tolerance"] == 1.0
    coord = entry.runtime_data
    assert coord.engine.settings.comfort.home_tolerance == 1.0
    assert coord.engine.settings.comfort.away_widen == 4.0
    target = hass.states.get("sensor.ac_optimiser_bedroom_comfort_target")
    assert (target.attributes["low"], target.attributes["high"]) == (20.0, 22.0)
