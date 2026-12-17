"""Learning rows from what Home Assistant's recorder already holds (read-only).

So a new install, or a change to how the optimiser learns, starts from the history HA kept rather
than from nothing. Each entity's recorded states are sampled every 5 minutes (``core.history``);
the AC's power comes from HA's 5-minute statistics where it has them (a meter can record
thousands of states a day), else from its states.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfPower
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .const import CONF_AC_POWER, CONF_CLIMATE, CONF_OUTDOOR_TEMP, CONF_ROOM_TEMP, CONF_WEATHER, CONF_ZONE_ID
from .core.engine import SLOT
from .core.history import Series, rows_from_history
from .inputs import attr_num

_LOGGER = logging.getLogger(__name__)
_BAD = (None, STATE_UNAVAILABLE, STATE_UNKNOWN, "")
CHUNK = timedelta(days=1)  # states are read a day at a time
STAT_AGE = 60.0  # seconds: each row is on a 5-minute mark, where its statistic starts; an older one is missing


async def async_recorded_rows(
    hass: HomeAssistant,
    cfg: dict[str, Any],
    zone_cfgs: list[dict[str, Any]],
    start: datetime,
    end: datetime,
    heartbeat: list[str] | None = None,
) -> list[dict[str, str]]:
    """Rows in the sample log's format from ``start`` to ``end``, as far back as the recorder has them.
    ``heartbeat``: more entities recorded regularly (the Decision sensor, every cycle), which only show
    that HA was running. Empty without the recorder."""
    if "recorder" not in hass.config.components:
        return []
    from homeassistant.components.recorder import get_instance

    instance = get_instance(hass)
    if not await instance.async_db_ready:
        return []
    return await instance.async_add_executor_job(_rows, hass, cfg, zone_cfgs, start, end, heartbeat or [])


def _num(st: State | dict[str, Any]) -> float | None:
    value = st.state if isinstance(st, State) else st.get("state")
    if value in _BAD:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _when(st: State | dict[str, Any]) -> float:
    if isinstance(st, State):
        return st.last_updated.timestamp()
    t = st.get("last_changed")
    return t if isinstance(t, (int, float)) else datetime.fromisoformat(str(t)).timestamp()


def _rows(
    hass: HomeAssistant, cfg: dict[str, Any], zone_cfgs: list[dict[str, Any]], start: datetime, end: datetime, heartbeat: list[str]
) -> list[dict[str, str]]:
    from homeassistant.components.recorder import history, statistics

    slot = SLOT.total_seconds()
    power = cfg.get(CONF_AC_POWER)
    from_stats: Series = []
    if power:
        stats = statistics.statistics_during_period(hass, start, end, {power}, "5minute", {"power": UnitOfPower.WATT}, {"mean"})
        # Each by when it starts: the row at a 5-minute mark holds for the 5 minutes after it.
        from_stats = [(float(r["start"]), r.get("mean")) for r in stats.get(power, [])]
    # The meter's states only where it has no statistics (before they start): it can record thousands a day.
    meter_until = (from_stats[0][0] if from_stats else end.timestamp()) if power else start.timestamp()

    # Which recorded entity feeds which row column.
    sensors: dict[str, list[str]] = {}  # entity -> columns its state is the number for
    climates: dict[str, str] = {}  # entity -> zone id
    for z in zone_cfgs:
        climates[z[CONF_CLIMATE]] = z[CONF_ZONE_ID]
        if z.get(CONF_ROOM_TEMP):
            sensors.setdefault(z[CONF_ROOM_TEMP], []).append(f"{z[CONF_ZONE_ID]}_room")
    outdoor, weather = cfg.get(CONF_OUTDOOR_TEMP), cfg.get(CONF_WEATHER)
    if outdoor:
        sensors.setdefault(outdoor, []).append("outdoor")
    ids = [*climates, *sensors] + ([weather] if weather else [])
    scale = 1.0  # the meter's states are read without attributes: its unit is today's
    if power and (live := hass.states.get(power)) is not None:
        unit = live.attributes.get("unit_of_measurement")
        scale = 1000.0 if unit == UnitOfPower.KILO_WATT else 1e6 if unit == UnitOfPower.MEGA_WATT else 1.0

    columns: dict[str, Series] = {"ac_w": list(from_stats)} if power else {}
    heard: list[float] = []

    def add(key: str, t: float, value: Any) -> None:
        columns.setdefault(key, []).append((t, value))

    a = start
    while a < end:
        b = min(a + CHUNK, end)
        edge = a.timestamp()  # each chunk starts with the state at its start, timed then: not a sign HA was running
        found = history.get_significant_states(hass, a, b, ids, significant_changes_only=False) if ids else {}
        if heartbeat:
            for states in history.get_significant_states(hass, a, b, heartbeat, minimal_response=True, no_attributes=True).values():
                heard.extend(t for st in states if (t := _when(st)) > edge)
        if power and edge < meter_until:
            # Only the last state before each 5-minute mark matters: keep those, not every state.
            states = history.get_significant_states(hass, a, min(b, dt_util.utc_from_timestamp(meter_until)), [power], minimal_response=True, no_attributes=True)
            last: dict[float, tuple[float, float | None]] = {}
            for st in states.get(power, []):
                t = _when(st)
                last[-(-t // slot) * slot] = (t, _num(st))
            for t, value in last.values():
                if t > edge:
                    heard.append(t)
                add("ac_w", t, None if value is None else value * scale)
        for eid, states in found.items():
            for st in states:
                t = _when(st)
                if t > edge:
                    heard.append(t)
                if eid in climates:
                    zid, ok = climates[eid], st.state not in _BAD
                    attrs = st.attributes if ok else {}
                    add(f"{zid}_head_mode", t, st.state if ok else STATE_UNAVAILABLE)
                    add(f"{zid}_head_setpoint", t, attr_num(attrs.get("temperature")))
                    add(f"{zid}_head_temp", t, attr_num(attrs.get("current_temperature")))
                    add(f"{zid}_head_fan", t, attrs.get("fan_mode"))
                elif eid == weather:
                    ok = st.state not in _BAD
                    add("cloud", t, attr_num(st.attributes.get("cloud_coverage")) if ok else None)
                    if not outdoor:
                        add("outdoor", t, attr_num(st.attributes.get("temperature")) if ok else None)
                for key in sensors.get(eid, []):
                    add(key, t, _num(st))
        a = b

    for series in columns.values():
        series.sort(key=lambda p: p[0])
    heard.sort()
    # A statistic older than its own 5 minutes is missing; the meter's states, before them, hold until they change.
    rows = rows_from_history(start, end, columns, heard, max_age={"ac_w": STAT_AGE} if from_stats else None, max_age_from=meter_until)
    _LOGGER.debug("Rebuilt %d cycles from the recorder (%d states)", len(rows), len(heard))
    return rows
