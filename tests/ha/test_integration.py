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


async def test_setup_form_prefilled_from_energy_dashboard(hass: HomeAssistant, world, hass_storage) -> None:
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    # A price integration exposing price + forecast on the same device (Amber-style).
    price_entry = MockConfigEntry(domain="price_integration")
    price_entry.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=price_entry.entry_id, identifiers={("price_integration", "site")})
    reg = er.async_get(hass)
    for uid, eid in (("fi", "site_feed_in_price"), ("fif", "site_feed_in_forecast"), ("gf", "site_general_forecast")):
        reg.async_get_or_create("sensor", "price_integration", uid, suggested_object_id=eid, device_id=dev.id)
    hass.states.async_set("sensor.site_feed_in_price", "0.1", {"channel_type": "feedIn"})
    hass.states.async_set("sensor.site_general_forecast", "0.3", {"channel_type": "general", "forecasts": []})
    hass.states.async_set("sensor.site_feed_in_forecast", "0.1", {"channel_type": "feedIn", "forecasts": []})
    hass.states.async_set("sensor.pv", "1200", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.ev_power", "0", {"unit_of_measurement": "W"})

    hass_storage["energy"] = {
        "version": 1,
        "minor_version": 3,
        "key": "energy",
        "data": {
            "energy_sources": [
                {"type": "grid", "stat_energy_from": "sensor.e_in", "stat_energy_to": "sensor.e_out", "stat_cost": None,
                 "entity_energy_price": "sensor.general_price", "number_energy_price": None, "stat_compensation": None,
                 "entity_energy_price_export": "sensor.site_feed_in_price", "number_energy_price_export": None,
                 "stat_rate": "sensor.mains", "power_config": {"stat_rate": "sensor.mains"}, "cost_adjustment_day": 0.0},
                {"type": "battery", "stat_energy_from": "sensor.b_out", "stat_energy_to": "sensor.b_in",
                 "power_config": {"stat_rate_from": "sensor.batt_discharge", "stat_rate_to": "sensor.batt_charge"},
                 "stat_soc": "sensor.soc", "stat_rate": "sensor.generated_net"},
                {"type": "solar", "stat_energy_from": "sensor.pv_energy", "config_entry_solar_forecast": None, "stat_rate": "sensor.pv"},
            ],
            "device_consumption": [
                {"stat_consumption": "sensor.ev_energy", "name": "EV Charger", "stat_rate": "sensor.ev_power"},
                {"stat_consumption": "sensor.ac_energy", "name": "Air Conditioner", "stat_rate": "sensor.ac_power"},
            ],
            "device_consumption_water": [],
        },
    }
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    suggested = {
        str(k): k.description["suggested_value"]
        for k in result["data_schema"].schema
        if isinstance(getattr(k, "description", None), dict) and "suggested_value" in k.description
    }
    assert suggested == {
        "grid_power": "sensor.mains",
        "grid_invert": False,
        "import_price": "sensor.general_price",
        "feed_in_price": "sensor.site_feed_in_price",
        "feed_in_forecast": "sensor.site_feed_in_forecast",
        "battery_soc": "sensor.soc",
        "battery_discharge_power": "sensor.batt_discharge",
        "battery_charge_power": "sensor.batt_charge",
        "pv_power": "sensor.pv",
        "ac_power": "sensor.ac_power",
    }


async def test_setup_form_without_energy_dashboard(hass: HomeAssistant, world) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert not any(
        isinstance(getattr(k, "description", None), dict) and "suggested_value" in k.description for k in result["data_schema"].schema
    )


async def test_zone_form_suggests_head_sensors_and_schedule_by_area(hass: HomeAssistant, world) -> None:
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    src = MockConfigEntry(domain="test_src")
    src.add_to_hass(hass)
    areg, dreg, ereg = ar.async_get(hass), dr.async_get(hass), er.async_get(hass)

    def device(name: str, area: str) -> str:
        return dreg.async_get_or_create(
            config_entry_id=src.entry_id, identifiers={("test_src", name)}, name=name, suggested_area=area
        ).id

    def entity(domain: str, uid: str, device_id: str | None, state: str, attrs: dict, area_id: str | None = None) -> str:
        e = ereg.async_get_or_create(domain, "test_src", uid, suggested_object_id=uid, device_id=device_id)
        if area_id:
            ereg.async_update_entity(e.entity_id, area_id=area_id)
        hass.states.async_set(e.entity_id, state, attrs)
        return e.entity_id

    study = areg.async_create("Study")
    nursery = areg.async_create("Nursery")
    head_s, head_n = device("Study head", "Study"), device("Nursery head", "Nursery")
    sens_s, sens_n = device("Study multisensor", "Study"), device("Nursery multisensor", "Nursery")
    cl_s = entity("climate", "study_ac", head_s, "off", {})
    cl_n = entity("climate", "nursery_ac", head_n, "off", {})
    t_s = entity("sensor", "study_temp", sens_s, "20", {"device_class": "temperature"})
    h_s = entity("sensor", "study_hum", sens_s, "50", {"device_class": "humidity"})
    t_n = entity("sensor", "nursery_temp", sens_n, "20", {"device_class": "temperature"})
    # Not room sensors: the head's own reading, and a device-less template in the area.
    entity("sensor", "study_head_temp", head_s, "22", {"device_class": "temperature"})
    entity("sensor", "study_target", None, "21", {"device_class": "temperature"}, area_id=study.id)
    hass.states.async_set("schedule.target_nursery_temp", "on", {"friendly_name": "Target Nursery Temp"})
    hass.states.async_set("schedule.target_house_temp", "on", {"friendly_name": "Target House Temp"})

    def suggested(result) -> dict:
        return {
            str(k): k.description["suggested_value"]
            for k in result["data_schema"].schema
            if isinstance(getattr(k, "description", None), dict) and "suggested_value" in k.description
        }

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], dict(GLOBAL))
    first = suggested(result)
    assert first == {"climate": cl_n, "name": "Nursery", "room_temp": t_n, "schedule": "schedule.target_nursery_temp"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {k: v for k, v in first.items()} | {"weight": 1.0, "add_another": True}
    )
    second = suggested(result)
    assert second == {"climate": cl_s, "name": "Study", "room_temp": t_s, "room_humidity": h_s}
    assert study.id and nursery.id


async def test_learning_and_savings_sensors_and_dashboard(hass: HomeAssistant, world) -> None:
    await _setup(hass)
    for eid in (
        "sensor.ac_optimiser_potential_energy_savings",
        "sensor.ac_optimiser_potential_cost_savings",
        "sensor.ac_optimiser_optimiser_twin_ac_power",
        "sensor.ac_optimiser_living_room_band_low",
        "sensor.ac_optimiser_living_room_band_high",
        "sensor.ac_optimiser_living_room_heat_loss_time_constant",
        "sensor.ac_optimiser_bedroom_heating_effect",
        "sensor.ac_optimiser_bedroom_cooling_effect",
        "sensor.ac_optimiser_bedroom_model_error",
        "sensor.ac_optimiser_bedroom_1_h_prediction_error",
        "sensor.ac_optimiser_bedroom_heat_setpoint_bias",
        "sensor.ac_optimiser_bedroom_optimiser_twin_temperature",
    ):
        assert hass.states.get(eid) is not None, eid
    assert hass.states.get("sensor.ac_optimiser_living_room_band_low").state == "19.0"
    # Twin power uses the AC meter's unit (W here) so they share one graph.
    assert hass.states.get("sensor.ac_optimiser_optimiser_twin_ac_power").attributes["unit_of_measurement"] == "W"
    savings = hass.states.get("sensor.ac_optimiser_potential_energy_savings")
    assert savings.attributes["basis"].startswith("shadow estimate")
    assert "last_7_days" in savings.attributes

    resp = await hass.services.async_call(DOMAIN, "get_dashboard", {}, blocking=True, return_response=True)
    assert "sensor.ac_optimiser_living_room_band_low" in resp["yaml"]
    assert "sensor.lr_temp" in resp["yaml"]
    views = resp["dashboard"]["views"]
    assert [v["title"] for v in views] == ["Overview", "Learning"]
    all_entities = str(resp["dashboard"])
    assert "None" not in all_entities
