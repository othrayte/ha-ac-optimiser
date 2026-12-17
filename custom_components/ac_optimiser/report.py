"""Model report: a diagnostic page showing what the model has learned about each room.

The page is a small custom panel (no sidebar entry) linked from the devices' "Visit"
link. It fetches its data over the websocket (so it uses the viewer's own login) with
`ac_optimiser/model_report`, built here from the live models.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import CONF_ZONE_ID, CONF_ZONE_NAME, DOMAIN, VERSION
from .core.thermal import FEATURES, MIN_SAMPLES, SKILL

_LOGGER = logging.getLogger(__name__)

PANEL_URL = "ac-optimiser-model"
REPORT_LINK = f"homeassistant://{PANEL_URL}"
STATIC_URL = f"/{DOMAIN}_static"
_DATA_KEY = f"{DOMAIN}_report_registered"


def build_report(coord: Any) -> dict[str, Any]:
    """Everything the page needs for one optimiser entry, as plain JSON."""
    engine = coord.engine
    bands = coord.data.bands if coord.data else {}
    zones = []
    for z in coord.zone_cfgs:
        zid = z[CONF_ZONE_ID]
        m = engine.models[zid]
        model = m.thermal.model
        sd = [math.sqrt(max(model.p[i][i], 0.0) * model.mse) for i in range(len(FEATURES))]

        def steady_sd(i: int, j: int, m: Any = model) -> float:  # of theta[i] + theta[j]
            return math.sqrt(max(m.p[i][i] + m.p[j][j] + 2 * m.p[i][j], 0.0) * m.mse)

        skill = {k: m.thermal.skill(k == "running") for k in ("off", "running")}
        band = bands.get(zid)
        zones.append(
            {
                "id": zid,
                "name": z[CONF_ZONE_NAME],
                "samples": model.samples,
                "confident": model.confident,
                "rmse": round(model.rmse, 3),
                "theta": {k: round(v, 4) for k, v in zip(FEATURES, model.theta)},
                "sd": {k: round(v, 4) for k, v in zip(FEATURES, sd)},
                "typical_kw": round(m.typical_kw, 3),
                # once a head has been running half an hour (the first half hour does more)
                "steady": {"heat": round(model.steady_heat, 3), "heat_sd": round(steady_sd(3, 5), 3),
                           "cool": round(model.steady_cool, 3), "cool_sd": round(steady_sd(4, 6), 3)},
                # [model error, no-change error, samples] over the recent samples, AC off / running
                "skill": {k: None if v is None else [round(v[0], 3), round(v[1], 3), v[2]] for k, v in skill.items()},
                "setpoint_bias": {k: round(v, 2) for k, v in m.setpoint.bias.items()},
                "setpoint_count": dict(m.setpoint.count),
                "head_offset": {s: round(offs.get(0, 0.0), 2) for s, offs in m.lag.offset.items()},
                "head_count": dict(m.lag.count),
                "head_samples": m.head_samples,
                "fit": m.thermal.recent,
                "band": {"low": round(band[0].low, 1), "high": round(band[0].high, 1)} if band else None,
            }
        )
    return {
        "entry_id": coord.config_entry.entry_id,
        "title": coord.config_entry.title,
        "version": VERSION,
        "confident_samples": MIN_SAMPLES,
        "skill_needed": SKILL,
        "standby_w": round(engine.standby_w, 1),
        # where the standby power comes from: the option, measured with every head off, or a default until measured
        "standby_from": "option" if engine.settings.standby_w is not None else "default" if engine.standby.watts is None else "measured",
        "zones": zones,
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/model_report"})
@callback
def _ws_model_report(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    entries = [build_report(e.runtime_data) for e in hass.config_entries.async_loaded_entries(DOMAIN)]
    connection.send_result(msg["id"], {"entries": entries})


async def async_setup(hass: HomeAssistant) -> None:
    """Register the command (always) and the page (when the frontend is running). Once per HA run."""
    if hass.data.get(_DATA_KEY):
        return
    hass.data[_DATA_KEY] = True
    websocket_api.async_register_command(hass, _ws_model_report)
    if getattr(hass, "http", None) is None or "frontend" not in hass.config.components:
        _LOGGER.debug("Frontend not loaded; model report page not registered")
        return
    try:
        from homeassistant.components import panel_custom
        from homeassistant.components.http import StaticPathConfig

        await hass.http.async_register_static_paths([StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "www"), False)])
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=PANEL_URL,
            webcomponent_name="ac-optimiser-report",
            module_url=f"{STATIC_URL}/report.js?v={VERSION}",
            sidebar_title=None,  # reached from the devices' "Visit" link, not the sidebar
            sidebar_icon=None,
            require_admin=False,
        )
    except Exception:  # the report must never break the optimiser
        _LOGGER.warning("Could not register the model report page", exc_info=True)
