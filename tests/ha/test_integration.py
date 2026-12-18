"""Home Assistant level tests: config flow, setup, entities, services, read-only guarantee."""

from __future__ import annotations

import shutil
from datetime import time, timedelta
from typing import Any

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ac_optimiser.const import DEFAULT_OPTIONS, DOMAIN

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
# What schedule.get_schedule returns inside HA: datetime.time values, not the strings
# shown over the websocket API. test_reads_the_real_schedule_integration checks this.
SCHEDULE = {day: [{"from": time(0, 0), "to": time.max, "data": {"min": 19, "max": 23}}] for day in DAYS}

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


@pytest.fixture(autouse=True)
def quick_settle(monkeypatch) -> None:
    """Fake heads answer at once: don't wait for them (a frozen clock would never end the wait)."""
    from custom_components.ac_optimiser.coordinator import AcOptimiserCoordinator

    monkeypatch.setattr(AcOptimiserCoordinator, "MODE_GAP", 0)
    monkeypatch.setattr(AcOptimiserCoordinator, "SETTLE_LIMIT", 0)


@pytest.fixture
def climate_calls(hass: HomeAssistant) -> list[ServiceCall]:
    """Fake climate services: record what the optimiser sends (and prove it sends nothing while off)."""
    calls: list[ServiceCall] = []

    async def record(call: ServiceCall) -> None:
        calls.append(call)

    for svc in ("set_hvac_mode", "set_temperature", "set_fan_mode", "turn_on", "turn_off"):
        hass.services.async_register("climate", svc, record)
    return calls


@pytest.fixture
async def world(hass: HomeAssistant, climate_calls) -> dict[str, Any]:
    # The sample log goes in the shared testing config folder: start each test without one, so
    # the status cards' history isn't seeded from earlier tests.
    shutil.rmtree(hass.config.path(DOMAIN), ignore_errors=True)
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
    assert "zones" not in result["data"]
    entry = result["result"]
    assert [(s.subentry_type, s.unique_id, s.title) for s in entry.subentries.values()] == [
        ("zone", "living_room", "Living Room"), ("zone", "bedroom", "Bedroom")]
    await hass.async_block_till_done()
    assert hass.states.get("sensor.ac_optimiser_decision") is not None
    assert hass.states.get("sensor.ac_optimiser_bedroom_comfort_target") is not None


def _zone_subentries(zones: list[dict[str, Any]] = ZONES) -> list[config_entries.ConfigSubentryData]:
    return [
        config_entries.ConfigSubentryData(data=z, subentry_type="zone", title=z["name"], unique_id=z["zone_id"])
        for z in zones
    ]


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="AC Optimiser", data=dict(GLOBAL), options=dict(DEFAULT_OPTIONS), unique_id="ac_optimiser",
        version=1, minor_version=2, subentries_data=_zone_subentries(),
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_setup_creates_entities_and_proposes_without_acting(hass: HomeAssistant, world, climate_calls) -> None:
    await _setup(hass)
    decision = hass.states.get("sensor.ac_optimiser_decision")
    assert decision is not None
    # Living room 18.4 is below its 19-23 band: heat it. Bedroom at 20.0 is inside its band.
    target = decision.attributes["zones"]["living_room"]["target"]
    assert decision.state == f"Heating Living Room to {target:g}°"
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


HEAD_ATTRS = {"hvac_modes": ["cool", "heat", "dry", "heat_cool", "off"], "min_temp": 18, "max_temp": 30, "target_temp_step": 1}


def _auto_heads(hass: HomeAssistant) -> None:
    """Both heads in heat_cool, as the real ones were left by the old automations."""
    hass.states.async_set("climate.living_room", "heat_cool", {**HEAD_ATTRS, "temperature": 21, "current_temperature": 20.5})
    hass.states.async_set("climate.bedroom", "heat_cool", {**HEAD_ATTRS, "temperature": 20, "current_temperature": 20})


async def _control(hass: HomeAssistant, on: bool) -> None:
    await hass.services.async_call("switch", "turn_on" if on else "turn_off", {"entity_id": "switch.ac_optimiser_active_control"}, blocking=True)
    await hass.async_block_till_done()


async def test_a_setpoint_the_head_drops_after_a_mode_change_is_sent_again(hass: HomeAssistant, world, climate_calls, monkeypatch) -> None:
    """Sensibo keeps its old setpoint when the temperature follows a mode change too soon."""
    from custom_components.ac_optimiser.coordinator import AcOptimiserCoordinator

    monkeypatch.setattr(AcOptimiserCoordinator, "SETTLE_QUIET", 0.05)
    monkeypatch.setattr(AcOptimiserCoordinator, "SETTLE_LIMIT", 0.5)
    monkeypatch.setattr(AcOptimiserCoordinator, "SETTLE_POLL", 0.01)
    hass.states.async_set("climate.living_room", "heat_cool", {**HEAD_ATTRS, "temperature": 18, "current_temperature": 20.5})
    hass.states.async_set("climate.bedroom", "heat_cool", {**HEAD_ATTRS, "temperature": 20, "current_temperature": 20})
    reverted: list[float] = []

    async def set_mode(call: ServiceCall) -> None:
        climate_calls.append(call)
        st = hass.states.get(call.data["entity_id"])
        hass.states.async_set(st.entity_id, call.data["hvac_mode"], dict(st.attributes))

    async def set_temp(call: ServiceCall) -> None:
        climate_calls.append(call)
        st = hass.states.get(call.data["entity_id"])
        hass.states.async_set(st.entity_id, st.state, {**st.attributes, "temperature": call.data["temperature"]})
        if not reverted:  # the first one is lost a moment later
            reverted.append(st.attributes["temperature"])
            hass.loop.call_later(0.01, lambda: hass.states.async_set(st.entity_id, st.state, dict(st.attributes)))

    hass.services.async_register("climate", "set_hvac_mode", set_mode)
    hass.services.async_register("climate", "set_temperature", set_temp)
    await _setup(hass)
    await _control(hass, True)
    lr = [(c.service, c.data.get("hvac_mode", c.data.get("temperature"))) for c in climate_calls if c.data["entity_id"] == "climate.living_room"]
    assert lr == [("set_hvac_mode", "heat"), ("set_temperature", 21.0), ("set_temperature", 21.0)], lr
    assert reverted == [18]
    assert hass.states.get("climate.living_room").attributes["temperature"] == 21.0


async def test_control_on_sends_the_plan_and_off_stops(hass: HomeAssistant, world, climate_calls) -> None:
    _auto_heads(hass)
    entry = await _setup(hass)
    assert climate_calls == []  # off by default
    assert hass.states.get("sensor.ac_optimiser_control_status").state == "off"

    await _control(hass, True)
    assert hass.states.get("switch.ac_optimiser_active_control").state == "on"
    assert hass.states.get("sensor.ac_optimiser_control_status").state == "active"
    assert hass.states.get("sensor.ac_optimiser_decision").attributes["shadow_mode"] is False
    # Living room is 18.4 against a 19-23 band: heat it. The bedroom is in band: off. Mode first, then setpoint.
    sent = [(c.service, dict(c.data)) for c in climate_calls]
    assert sent == [
        ("set_hvac_mode", {"entity_id": "climate.living_room", "hvac_mode": "heat"}),
        ("set_temperature", {"entity_id": "climate.living_room", "temperature": 21.0}),
        ("set_hvac_mode", {"entity_id": "climate.bedroom", "hvac_mode": "off"}),
    ], sent
    assert entry.runtime_data.engine.in_control  # potential savings stop accruing while in control

    # It survives a reload (options/zone changes reload the entry).
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("switch.ac_optimiser_active_control").state == "on"

    # Off: nothing more is sent, whatever the plan says.
    await _control(hass, False)
    climate_calls.clear()
    hass.states.async_set("sensor.bed_temp", "26.0", {"unit_of_measurement": "°C"})
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert climate_calls == []
    assert hass.states.get("sensor.ac_optimiser_control_status").state == "off"


async def test_arriving_home_acts_at_once_not_at_the_next_poll(hass: HomeAssistant, world, climate_calls) -> None:
    hass.states.async_set("person.resident", "not_home")
    hass.states.async_set("climate.living_room", "off", {**HEAD_ATTRS, "temperature": 21, "current_temperature": 20.5})
    hass.states.async_set("climate.bedroom", "off", {**HEAD_ATTRS, "temperature": 20, "current_temperature": 20})
    await _setup(hass)
    await _control(hass, True)
    # Away: 18.4 is inside the widened band, so nothing to do.
    assert climate_calls == []
    assert hass.states.get("sensor.ac_optimiser_proposed_mode").state == "off"

    # Home: no refresh is called and no time passes; the presence change alone runs a cycle.
    hass.states.async_set("person.resident", "home")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.ac_optimiser_proposed_mode").state == "heat"
    assert ("set_hvac_mode", {"entity_id": "climate.living_room", "hvac_mode": "heat"}) in [(c.service, dict(c.data)) for c in climate_calls]

    # Attribute-only updates don't trigger a cycle.
    climate_calls.clear()
    hass.states.async_set("person.resident", "home", {"gps_accuracy": 5})
    await hass.async_block_till_done()
    assert climate_calls == []


async def test_control_leaves_head_alone_without_room_temperature(hass: HomeAssistant, world, climate_calls) -> None:
    await _setup(hass)
    hass.states.async_set("sensor.lr_temp", "unavailable")
    await _control(hass, True)
    assert all(c.data["entity_id"] != "climate.living_room" for c in climate_calls)
    notes = hass.states.get("sensor.ac_optimiser_control_status").attributes["not_sent"]
    assert "no room temperature" in notes["living_room"]


async def test_a_wild_room_reading_is_not_acted_on(hass: HomeAssistant, world, climate_calls) -> None:
    hass.states.async_set("sensor.lr_temp", "21.0", {"unit_of_measurement": "°C"})
    _auto_heads(hass)
    entry = await _setup(hass)
    await _control(hass, True)
    climate_calls.clear()
    hass.states.async_set("sensor.lr_temp", "11.5", {"unit_of_measurement": "°C"})  # one wild reading
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert all(c.data["entity_id"] != "climate.living_room" for c in climate_calls), climate_calls
    assert hass.states.get("sensor.ac_optimiser_living_room_proposed_setpoint").attributes["temperature"] == 21.0


async def test_failed_command_does_not_break_the_update(hass: HomeAssistant, world, climate_calls) -> None:
    async def boom(call: ServiceCall) -> None:
        raise HomeAssistantError("cloud said no")

    hass.services.async_register("climate", "set_temperature", boom)
    hass.services.async_register("climate", "set_hvac_mode", boom)
    _auto_heads(hass)
    entry = await _setup(hass)
    await _control(hass, True)
    assert entry.runtime_data.last_update_success
    status = hass.states.get("sensor.ac_optimiser_control_status")
    assert status.state == "active"
    assert any(e["event"].startswith("failed: cloud said no") for e in status.attributes["recent"])


async def test_manual_change_pauses_and_resume_button(hass: HomeAssistant, world, climate_calls, freezer) -> None:
    _auto_heads(hass)
    entry = await _setup(hass)
    await _control(hass, True)
    sent_sp = next(c.data["temperature"] for c in climate_calls if c.service == "set_temperature")
    head = HEAD_ATTRS
    # The heads report back what they were told.
    hass.states.async_set("climate.living_room", "heat", {**head, "temperature": sent_sp, "current_temperature": 20.5})
    hass.states.async_set("climate.bedroom", "off", {**head, "temperature": 20, "current_temperature": 20})
    freezer.tick(timedelta(minutes=15))
    await entry.runtime_data.async_refresh()
    assert hass.states.get("sensor.ac_optimiser_control_status").state == "active"

    # Someone switches the living room to cool with the remote.
    hass.states.async_set("climate.living_room", "cool", {**head, "temperature": 24, "current_temperature": 20.5})
    freezer.tick(timedelta(minutes=5))
    climate_calls.clear()
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    status = hass.states.get("sensor.ac_optimiser_control_status")
    assert status.state == "paused" and "living_room changed to cool" in status.attributes["pause_reason"]
    assert climate_calls == []

    await hass.services.async_call("button", "press", {"entity_id": "button.ac_optimiser_resume_control"}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.ac_optimiser_control_status").state == "active"
    assert any(c.data.get("hvac_mode") == "heat" for c in climate_calls)


async def test_unavailable_inputs_degrade_gracefully(hass: HomeAssistant, world) -> None:
    for eid in ("sensor.mains", "sensor.soc", "sensor.lr_temp", "sensor.ac_power", "weather.home"):
        hass.states.async_set(eid, "unavailable")
    await _setup(hass)
    decision = hass.states.get("sensor.ac_optimiser_decision")
    assert decision is not None
    assert decision.attributes["zones"]["living_room"]["temperature"] is None
    assert hass.states.get("sensor.ac_optimiser_marginal_energy_price").attributes["category"] == "unknown"


async def test_price_shifting_can_be_turned_off(hass: HomeAssistant, world) -> None:
    entry = await _setup(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {**DEFAULT_OPTIONS, "price_shift": False})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data.engine.settings.decision.price_shift is False
    attrs = hass.states.get("sensor.ac_optimiser_marginal_energy_price").attributes
    assert attrs["outlook_error"] >= 0.05 and attrs["outlook_checks"] == 0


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
    assert coord.engine.settings.decision.price_shift is True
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
    hass.states.async_remove("sensor.general_price")  # so the registry gives it this id again
    for uid, eid in (("fi", "site_feed_in_price"), ("fif", "site_feed_in_forecast"), ("gf", "site_general_forecast"), ("gp", "general_price")):
        reg.async_get_or_create("sensor", "price_integration", uid, suggested_object_id=eid, device_id=dev.id)
    hass.states.async_set("sensor.general_price", "0.44", {"channel_type": "general"})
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
        "import_forecast": "sensor.site_general_forecast",  # the same device, the general channel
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


async def test_learning_and_savings_sensors(hass: HomeAssistant, world) -> None:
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



async def test_model_report_over_websocket(hass: HomeAssistant, world, hass_ws_client) -> None:
    from homeassistant.helpers import device_registry as dr

    entry = await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/model_report"})
    msg = await client.receive_json()
    assert msg["success"], msg
    [report] = msg["result"]["entries"]
    assert report["entry_id"] == entry.entry_id
    assert [z["name"] for z in report["zones"]] == ["Living Room", "Bedroom"]
    zone = report["zones"][0]
    for key in ("theta", "sd", "head_offset", "head_samples", "fit", "setpoint_bias", "band"):
        assert key in zone, key
    assert set(zone["theta"]) == {"k_out", "k_sun", "k_zone", "k_heat", "k_cool", "k_heat_after", "k_cool_after", "bias"}
    assert zone["band"]["low"] == 19.0
    # Every device links to the report page.
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert devices and all(d.configuration_url == "homeassistant://ac-optimiser-model" for d in devices)


@pytest.mark.parametrize("expected_lingering_timers", [True])  # the schedule entities' next-change timers
async def test_reads_the_real_schedule_integration(hass: HomeAssistant, world) -> None:
    """The bands come from the schedule helpers' min/max, read through HA's own get_schedule."""
    hass.services.async_remove("schedule", "get_schedule")
    day = [{"from": "00:00:00", "to": "24:00:00", "data": {"min": 20, "max": 24}}]
    assert await async_setup_component(
        hass, "schedule", {"schedule": {name: {"name": name.title(), **dict.fromkeys(DAYS, day)} for name in ("house", "bedroom")}}
    )
    await _setup(hass)
    assert hass.states.get("sensor.ac_optimiser_living_room_band_low").state == "20.0"
    assert hass.states.get("sensor.ac_optimiser_living_room_band_high").state == "24.0"


async def test_schedule_card_commands(hass: HomeAssistant, world, hass_ws_client) -> None:
    """The schedule card asks for the default band, and tells the optimiser when it has saved a schedule."""
    entry = await _setup(hass)
    hass.config_entries.async_update_entry(entry, options={**entry.options, "default_low": 17.5})
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/schedule_info", "entity_id": "schedule.bedroom"})
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"] == {"default_low": 17.5, "default_high": 26.0, "zones": ["Bedroom"]}
    # A schedule no zone uses still gets the built-in defaults, so the card works with any schedule helper.
    await client.send_json_auto_id({"type": f"{DOMAIN}/schedule_info", "entity_id": "schedule.elsewhere"})
    msg = await client.receive_json()
    assert msg["result"] == {"default_low": 18.0, "default_high": 26.0, "zones": []}

    reads: list[list[str]] = []

    async def get_schedule(call: ServiceCall) -> dict[str, Any]:
        reads.append(list(call.data["entity_id"]))
        return {eid: SCHEDULE for eid in call.data["entity_id"]}

    hass.services.async_register("schedule", "get_schedule", get_schedule, supports_response=SupportsResponse.ONLY)
    # Saved: the cached schedules are dropped and re-read straight away, not at the next 30-minute refresh.
    await client.send_json_auto_id({"type": f"{DOMAIN}/schedule_changed", "entity_id": "schedule.house"})
    msg = await client.receive_json()
    assert msg["success"] and msg["result"] == {"refreshed": 1}
    await hass.async_block_till_done()
    assert reads == [["schedule.bedroom", "schedule.house"]]
    await client.send_json_auto_id({"type": f"{DOMAIN}/schedule_changed", "entity_id": "schedule.elsewhere"})
    msg = await client.receive_json()
    assert msg["result"] == {"refreshed": 0}


async def test_status_card_timeline(hass: HomeAssistant, world, hass_ws_client, hass_storage) -> None:
    """The status cards get the timeline for the optimiser an entity belongs to, and it survives a restart."""
    entry = await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/timeline", "entity_id": "sensor.ac_optimiser_bedroom_comfort_target"})
    msg = await client.receive_json()
    assert msg["success"], msg
    data = msg["result"]
    assert data["zone"] == "bedroom" and data["decision_entity"] == "sensor.ac_optimiser_decision"
    assert data["control"] == "off"
    [zone] = data["zones"]
    assert zone["name"] == "Bedroom"
    assert zone["temp_entity"] == "sensor.bed_temp" and zone["climate_entity"] == "climate.bedroom"  # shown live
    [point] = zone["history"]
    assert point["T"] == 20.0 and point["b"] == [19.0, 23.0] and "hm" not in point  # head off
    assert len(zone["prediction"]) == 36  # bands ahead even before the thermal model is confident
    [system] = data["system"]["history"]
    assert system["c"] == "off"

    await client.send_json_auto_id({"type": f"{DOMAIN}/timeline", "entity_id": "sensor.ac_optimiser_decision"})
    msg = await client.receive_json()
    assert [z["id"] for z in msg["result"]["zones"]] == ["living_room", "bedroom"]
    assert msg["result"]["zone"] is None
    living = msg["result"]["zones"][0]["history"][0]
    assert living["w"] == "heat" and living["d"] == "control_off"  # 18.4° is below 19: wanted, but control is off

    await client.send_json_auto_id({"type": f"{DOMAIN}/timeline", "entity_id": "sensor.lr_temp"})
    msg = await client.receive_json()
    assert not msg["success"] and msg["error"]["code"] == "not_found"

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await client.send_json_auto_id({"type": f"{DOMAIN}/timeline", "entity_id": "sensor.ac_optimiser_decision"})
    msg = await client.receive_json()
    assert len(msg["result"]["zones"][0]["history"]) == 2  # kept across the reload, plus the new cycle


async def test_status_card_history_from_the_sample_log(hass: HomeAssistant, world, hass_ws_client) -> None:
    """Without the recorder the dialog's older times come from the sample log, and the Decision sensor carries the cycle's points."""
    await _setup(hass)
    attrs = hass.states.get("sensor.ac_optimiser_decision").attributes
    assert attrs["card_point"]["zones"]["bedroom"]["b"] == [19.0, 23.0]
    t = attrs["card_point"]["system"]["t"]
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/history", "entity_id": "sensor.ac_optimiser_bedroom_comfort_target", "start": t - 3600, "end": t + 60}
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    data = msg["result"]
    assert [p["t"] for p in data["system"]] == [t]
    assert list(data["zones"]) == ["bedroom"]
    assert data["zones"]["bedroom"][0]["b"] == [19.0, 23.0]
    assert data["oldest"] == t

    await client.send_json_auto_id({"type": f"{DOMAIN}/history", "entity_id": "sensor.ac_optimiser_decision", "start": t - 7200, "end": t - 3600})
    msg = await client.receive_json()
    assert msg["result"] == {"system": [], "zones": {}, "hours": {}, "oldest": t}


async def test_sample_history_across_a_month_boundary(hass: HomeAssistant, world) -> None:
    """A range from late on the last day of a month into the next reads both months' files."""
    import csv
    import os
    from datetime import datetime

    from homeassistant.util import dt as dt_util

    entry = await _setup(hass)
    coord = entry.runtime_data
    tz = dt_util.get_default_time_zone()
    times = [datetime(2026, 1, 31, 23, 0, tzinfo=tz), datetime(2026, 2, 1, 1, 0, tzinfo=tz)]

    def write(folder: str) -> None:
        """Replace the sample log with one row in each month, copied from the cycle at setup."""
        with open(os.path.join(folder, os.listdir(folder)[0]), newline="", encoding="utf-8") as fh:
            row = next(csv.DictReader(fh))
        shutil.rmtree(folder)
        os.makedirs(folder)
        for when in times:
            with open(os.path.join(folder, f"samples-{when:%Y-%m}.csv"), "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(row))
                writer.writeheader()
                writer.writerow(dict(row, time=when.isoformat()))

    await hass.async_add_executor_job(write, coord.log_dir)
    system, zones = await hass.async_add_executor_job(
        coord.sample_history, datetime(2026, 1, 31, 22, 0, tzinfo=tz), datetime(2026, 2, 1, 2, 0, tzinfo=tz), None
    )
    assert [p["t"] for p in system] == [int(w.timestamp()) for w in times]
    assert all(len(pts) == 2 for pts in zones.values())


def _zone_of(hass: HomeAssistant, entity_id: str) -> tuple[str | None, str | None]:
    """(subentry id, device name) an entity is attached to."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    ent = er.async_get(hass).async_get(entity_id)
    return ent.config_subentry_id, dr.async_get(hass).async_get(ent.device_id).name


async def test_migrates_zone_list_to_subentries_keeping_entity_ids(hass: HomeAssistant, world, caplog) -> None:
    import logging

    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    old = MockConfigEntry(
        domain=DOMAIN, title="AC Optimiser", data={**GLOBAL, "zones": ZONES}, options=dict(DEFAULT_OPTIONS),
        unique_id="ac_optimiser", version=1, minor_version=1,
    )
    old.add_to_hass(hass)
    # As 0.1.3 left it: every entity on the one hub device, none on a subentry.
    hub = dr.async_get(hass).async_get_or_create(config_entry_id=old.entry_id, identifiers={(DOMAIN, old.entry_id)}, name="AC Optimiser")
    ereg = er.async_get(hass)
    ereg.async_get_or_create(
        "sensor", DOMAIN, f"{old.entry_id}_bedroom_comfort_target", config_entry=old, device_id=hub.id,
        suggested_object_id="my_bedroom_target",  # renamed by the user; must survive
    )
    ereg.async_get_or_create(
        "sensor", DOMAIN, f"{old.entry_id}_decision", config_entry=old, device_id=hub.id, suggested_object_id="ac_optimiser_decision"
    )
    with caplog.at_level(logging.WARNING):
        assert await hass.config_entries.async_setup(old.entry_id)
        await hass.async_block_till_done()
    problems = [
        r.getMessage() for r in caplog.records
        if r.levelno >= logging.WARNING and "ac_optimiser" in r.getMessage() and "has not been tested" not in r.getMessage()
    ]
    assert not problems  # e.g. registry deprecations hit on the upgrade path

    assert old.minor_version == 2 and "zones" not in old.data
    subs = {s.unique_id: s for s in old.subentries.values()}
    assert set(subs) == {"living_room", "bedroom"} and subs["bedroom"].data["climate"] == "climate.bedroom"
    assert hass.states.get("sensor.my_bedroom_target") is not None
    assert hass.states.get("sensor.ac_optimiser_bedroom_comfort_target") is None
    assert _zone_of(hass, "sensor.my_bedroom_target") == (subs["bedroom"].subentry_id, "AC Optimiser Bedroom")
    assert _zone_of(hass, "button.ac_optimiser_living_room_warmer") == (subs["living_room"].subentry_id, "AC Optimiser Living Room")
    assert ereg.async_get("sensor.ac_optimiser_decision").device_id == hub.id  # globals stay on the hub
    assert ereg.async_get("sensor.ac_optimiser_decision").config_subentry_id is None
    assert dr.async_get(hass).async_get(hub.id) is not None


async def test_reconfigure_shared_inputs(hass: HomeAssistant, world) -> None:
    entry = await _setup(hass)
    hass.config_entries.async_update_entry(entry, title="Home AC")  # renamed in the UI
    await hass.async_block_till_done()
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "reconfigure"
    # Current values are pre-filled, with the current title.
    schema = {str(k): k.description for k in result["data_schema"].schema}
    assert schema["grid_power"]["suggested_value"] == "sensor.mains"
    assert schema["name"]["suggested_value"] == "Home AC"
    new = {k: v for k, v in GLOBAL.items() if k != "grid_power"} | {"weather": "weather.other"}
    hass.states.async_set("weather.other", "sunny", {"temperature": 30})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], new)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data["weather"] == "weather.other" and "grid_power" not in entry.data
    assert entry.runtime_data.cfg["weather"] == "weather.other"  # reloaded with the new inputs
    assert len(entry.subentries) == 2


async def test_add_change_and_remove_zone(hass: HomeAssistant, world) -> None:
    entry = await _setup(hass)
    hass.states.async_set("climate.study", "off", {"current_temperature": 19})
    hass.states.async_set("sensor.study_temp", "19.5", {"unit_of_measurement": "°C"})

    # Add
    result = await hass.config_entries.subentries.async_init((entry.entry_id, "zone"), context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Study", "climate": "climate.bedroom", "room_temp": "sensor.study_temp"})
    assert result["errors"] == {"climate": "duplicate_climate"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Study", "climate": "climate.study", "room_temp": "sensor.study_temp"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert [z["zone_id"] for z in entry.runtime_data.zone_cfgs] == ["living_room", "bedroom", "study"]
    study = next(s for s in entry.subentries.values() if s.unique_id == "study")
    assert _zone_of(hass, "sensor.ac_optimiser_study_proposed_setpoint") == (study.subentry_id, "AC Optimiser Study")

    # Change: rename and swap the sensor; the zone id and entity ids stay.
    result = await entry.start_subentry_reconfigure_flow(hass, study.subentry_id)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "reconfigure"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Bedroom", "climate": "climate.study", "room_temp": "sensor.lr_temp"})
    assert result["errors"] == {"name": "duplicate_zone"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Office", "climate": "climate.study", "room_temp": "sensor.lr_temp", "weight": 2.0})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    zone = next(z for z in entry.runtime_data.zone_cfgs if z["zone_id"] == "study")
    assert zone["name"] == "Office" and zone["room_temp"] == "sensor.lr_temp"
    assert entry.runtime_data.engine.settings.decision.weights["study"] == 2.0
    assert _zone_of(hass, "sensor.ac_optimiser_study_proposed_setpoint") == (study.subentry_id, "AC Optimiser Office")

    # Remove: its entities go, the others stay.
    assert hass.config_entries.async_remove_subentry(entry, study.subentry_id)
    await hass.async_block_till_done()
    assert [z["zone_id"] for z in entry.runtime_data.zone_cfgs] == ["living_room", "bedroom"]
    assert hass.states.get("sensor.ac_optimiser_study_proposed_setpoint") is None
    assert hass.states.get("sensor.ac_optimiser_bedroom_comfort_target") is not None


