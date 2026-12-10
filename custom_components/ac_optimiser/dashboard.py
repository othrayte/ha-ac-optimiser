"""Build a ready-to-paste dashboard (built-in cards only) with this entry's real entity ids."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import CONF_AC_POWER, CONF_CLIMATE, CONF_ROOM_HUMIDITY, CONF_ROOM_TEMP, CONF_ZONE_ID, CONF_ZONE_NAME, DOMAIN
from .coordinator import AcOptimiserCoordinator


def build_dashboard(hass: HomeAssistant, coord: AcOptimiserCoordinator) -> dict[str, Any]:
    reg = er.async_get(hass)
    entry_id = coord.config_entry.entry_id

    def eid(platform: str, key: str, zone: str | None = None) -> str | None:
        uid = f"{entry_id}_{zone + '_' if zone else ''}{key}"
        return reg.async_get_entity_id(platform, DOMAIN, uid)

    def keep(items: list[Any]) -> list[Any]:
        return [i for i in items if i]

    zones = coord.zone_cfgs
    overview = {
        "type": "entities",
        "title": "AC Optimiser (shadow mode)",
        "entities": keep(
            [
                eid("sensor", "decision"),
                eid("sensor", "mode"),
                eid("sensor", "marginal_price"),
                eid("sensor", "potential_energy_savings"),
                eid("sensor", "potential_cost_savings"),
                eid("switch", "control"),
            ]
        ),
    }
    nudges = {
        "type": "grid",
        "columns": 3,
        "square": False,
        "cards": [
            {
                "type": "button",
                "entity": e,
                "show_state": False,
                "tap_action": {"action": "perform-action", "perform_action": "button.press", "target": {"entity_id": e}},
            }
            for z in zones
            for e in keep(
                [
                    eid("button", "nudge_warmer", z[CONF_ZONE_ID]),
                    eid("button", "nudge_cooler", z[CONF_ZONE_ID]),
                    eid("button", "clear_nudges", z[CONF_ZONE_ID]),
                ]
            )
        ],
    }
    zone_temps = [
        {
            "type": "history-graph",
            "title": f"{z[CONF_ZONE_NAME]}: room vs band (and the optimiser's twin)",
            "hours_to_show": 48,
            "entities": keep(
                [
                    {"entity": z[CONF_ROOM_TEMP], "name": "Room"},
                    {"entity": eid("sensor", "twin_temperature", z[CONF_ZONE_ID]), "name": "Twin (optimiser in control)"},
                    {"entity": eid("sensor", "band_low", z[CONF_ZONE_ID]), "name": "Band low"},
                    {"entity": eid("sensor", "band_high", z[CONF_ZONE_ID]), "name": "Band high"},
                    {"entity": eid("sensor", "proposed_setpoint", z[CONF_ZONE_ID]), "name": "Proposed setpoint"},
                ]
            ),
        }
        for z in zones
    ]
    for card in zone_temps:
        card["entities"] = [e for e in card["entities"] if e.get("entity")]
    humidity = keep([z.get(CONF_ROOM_HUMIDITY) for z in zones])
    modes = {
        "type": "history-graph",
        "title": "What the AC did vs what the optimiser proposed",
        "hours_to_show": 48,
        "entities": keep([*(z[CONF_CLIMATE] for z in zones), eid("sensor", "mode")]),
    }
    power = {
        "type": "history-graph",
        "title": "AC power: actual vs optimiser twin",
        "hours_to_show": 48,
        "entities": keep([coord.cfg.get(CONF_AC_POWER), eid("sensor", "twin_ac_power"), eid("sensor", "marginal_price")]),
    }
    savings = [
        {
            "type": "statistics-graph",
            "title": title,
            "chart_type": "bar",
            "period": "day",
            "days_to_show": 30,
            "stat_types": ["change"],
            "entities": keep([eid("sensor", key)]),
        }
        for title, key in (
            ("Potential energy savings per day (if the optimiser were in control)", "potential_energy_savings"),
            ("Potential cost savings per day (if the optimiser were in control)", "potential_cost_savings"),
        )
    ]
    main_cards: list[dict[str, Any]] = [overview, nudges, *zone_temps, modes, power, *savings]
    if humidity:
        main_cards.insert(2 + len(zone_temps), {"type": "history-graph", "title": "Humidity", "hours_to_show": 48, "entities": humidity})

    def learned(title: str, keys: list[str], unit_hint: str) -> dict[str, Any]:
        return {
            "type": "statistics-graph",
            "title": f"{title} ({unit_hint})",
            "chart_type": "line",
            "period": "day",
            "days_to_show": 60,
            "stat_types": ["mean"],
            "entities": keep([eid("sensor", k, z[CONF_ZONE_ID]) for z in zones for k in keys]),
        }

    learning_cards = [
        {
            "type": "markdown",
            "content": (
                "**What the model has learned about each room.** Daily means of the learned parameters; "
                "they should settle down as data accumulates.\n\n"
                "- *Heat loss time constant*: hours for the room to close ~63% of the gap to outdoors with no AC. Higher = better insulated.\n"
                "- *Sun gain*: warming rate in full sun.\n"
                "- *Heating / cooling effect*: °C per hour per kW of AC power.\n"
                "- *Model error* (one-step) and *1 h prediction error* (checked against what actually happened, AC off).\n"
                "- *Setpoint bias*: where the room settles relative to the head's setpoint."
            ),
        },
        learned("Heat loss time constant", ["heat_loss_time_constant"], "h"),
        learned("Sun gain", ["sun_gain"], "°C/h"),
        learned("Heating and cooling effect", ["heating_effect", "cooling_effect"], "°C/h per kW"),
        learned("Model error, one step", ["model_error"], "°C/h"),
        learned("1 h prediction error vs reality", ["prediction_error_1h"], "°C"),
        learned("Setpoint bias", ["heat_setpoint_bias", "cool_setpoint_bias"], "°C"),
    ]
    return {
        "title": "AC Optimiser",
        "views": [
            {"title": "Overview", "path": "overview", "icon": "mdi:air-conditioner", "cards": main_cards},
            {"title": "Learning", "path": "learning", "icon": "mdi:school-outline", "cards": learning_cards},
        ],
    }
