"""The optimiser's hourly statistics in HA's recorder (see ``core.hourly``).

They are written as external statistics (``ac_optimiser:<key>``), so HA keeps them like any
sensor's long-term statistics: for good, untouched by the recorder's purge. Each hour is made from
what the recorder holds for it: the rooms, heads, weather and AC power (``recorded``), with the
edges in force from the Decision sensor's recorded points. A few minutes past each hour the hour
just ended is written; on start, every hour missing since the last one written, as far back as
the recorder (or, before it, the sample log) has data.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import CONF_ZONE_ID, CONF_ZONE_NAME, DOMAIN
from .core.engine import RELEARN_DAYS
from .core.history import value_at
from .core.hourly import HOUR, MODES, is_share, keys, summarise
from .core.timeline import edges_in_force

if TYPE_CHECKING:
    from .coordinator import AcOptimiserCoordinator

_LOGGER = logging.getLogger(__name__)
LEAD = timedelta(minutes=10)  # read a little before the first hour, for the values in force at its start
HOUSE = {"outdoor_temperature", "sun"}  # the statistics that aren't a room's
POINT_AGE = 900  # seconds: a Decision point older than this says nothing about the edges


def statistic_id(key: str) -> str:
    return f"{DOMAIN}:{key}"


def _name(key: str, zone_names: dict[str, str]) -> str:
    if key == "outdoor_temperature":
        return "AC Optimiser outdoor temperature"
    if key == "sun":
        return "AC Optimiser sun"
    for zid in sorted(zone_names, key=len, reverse=True):  # "bed" and "bed_2": the longer first
        if key.startswith(f"{zid}_"):
            return f"{zone_names[zid]} {key[len(zid) + 1 :].replace('_', ' ')}"
    return key


def _metadata(hass: HomeAssistant, key: str, zone_names: dict[str, str]) -> Any:
    from homeassistant.components.recorder.models import StatisticMeanType, StatisticMetaData

    temp = key.endswith(("temperature", "edge"))
    return StatisticMetaData(
        mean_type=StatisticMeanType.ARITHMETIC,
        has_sum=False,
        name=_name(key, zone_names),
        source=DOMAIN,
        statistic_id=statistic_id(key),
        unit_class="temperature" if temp else None,
        unit_of_measurement=hass.config.units.temperature_unit if temp else "%" if is_share(key) else None,
    )


def _hour(t: float) -> datetime:
    return dt_util.utc_from_timestamp(t // HOUR * HOUR)


async def _recorder(hass: HomeAssistant) -> Any:
    if "recorder" not in hass.config.components:
        return None
    from homeassistant.components.recorder import get_instance

    instance = get_instance(hass)
    return instance if await instance.async_db_ready else None


async def async_last_hour(hass: HomeAssistant, zone_ids: list[str]) -> float | None:
    """When the last hour written starts (unix seconds), or None if none has been."""
    instance = await _recorder(hass)
    if instance is None or not zone_ids:
        return None
    from homeassistant.components.recorder import statistics

    sid = statistic_id(f"{zone_ids[0]}_temperature")
    last = await instance.async_add_executor_job(statistics.get_last_statistics, hass, 1, sid, False, {"mean"})
    rows = last.get(sid) or []
    return float(rows[0]["start"]) if rows else None


async def async_write_hours(coord: AcOptimiserCoordinator, since: float | None) -> float | None:
    """Write every whole hour from ``since`` (unix seconds; None: as far back as there is data) up to
    the current hour. Returns where the next run starts, or None if nothing could be read."""
    from homeassistant.components.recorder.models import StatisticData
    from homeassistant.components.recorder.statistics import async_add_external_statistics

    from .status_cards import recorded_points

    hass = coord.hass
    if await _recorder(hass) is None:
        return None
    now = dt_util.now()
    end = now.timestamp() // HOUR * HOUR
    start = since if since is not None else (now - timedelta(days=RELEARN_DAYS)).timestamp() // HOUR * HOUR
    if start >= end:
        return since
    a, b = dt_util.as_local(_hour(start)), dt_util.as_local(_hour(end))
    older, rows = await coord.async_past_rows(a - LEAD, b)

    # The edges in force: from the Decision sensor's recorded points, else the sample log's band.
    _, points = await recorded_points(hass, coord, coord.own_entity("decision"), coord.own_entity("control_status"), None, a - LEAD, b)
    by_zone = {z: [(float(p["t"]), edges_in_force(p)) for p in pts if "t" in p] for z, pts in points.items()}

    def edges(zone: str, t: float, row: dict[str, str]) -> tuple[float, float] | None:
        series = by_zone.get(zone) or []
        found = value_at(series, t + 5, POINT_AGE)  # written in the cycle, just after the row's time
        if found is not None:
            return found  # type: ignore[return-value]
        try:
            return float(row[f"{zone}_band_low"]), float(row[f"{zone}_band_high"])
        except (KeyError, TypeError, ValueError):
            return None

    zone_ids = coord.engine.zone_ids

    def build() -> dict[str, list[dict[str, float]]]:
        return summarise(coord.engine.cycles(older + rows, edges), zone_ids, start, end)

    summary = await hass.async_add_executor_job(build)
    names = {z[CONF_ZONE_ID]: z.get(CONF_ZONE_NAME) or z[CONF_ZONE_ID] for z in coord.zone_cfgs}
    for key, hours in summary.items():
        stats = [StatisticData(start=_hour(h["start"]), **{k: v for k, v in h.items() if k != "start"}) for h in hours]
        async_add_external_statistics(hass, _metadata(hass, key, names), stats)
    _LOGGER.debug("Wrote %d hourly statistics from %s to %s", sum(len(h) for h in summary.values()), a, b)
    return end


async def async_read_hours(hass: HomeAssistant, zone_ids: list[str], start: datetime, end: datetime) -> dict[str, list[dict[str, Any]]]:
    """Each zone's hours from ``start`` to ``end``, oldest first, for the cards: ``t``, and ``T``, ``lo``,
    ``hi`` as [min, mean, max], and ``heat``, ``cool``, ``dry`` as the share of the hour (0 to 1)."""
    instance = await _recorder(hass)
    if instance is None:
        return {}
    from homeassistant.components.recorder import statistics

    want = {statistic_id(k) for k in keys(zone_ids) if k not in HOUSE}
    found = await instance.async_add_executor_job(
        partial(statistics.statistics_during_period, hass, start, end, want, "hour", None, {"mean", "min", "max"})
    )
    out: dict[str, list[dict[str, Any]]] = {}
    for zid in zone_ids:
        hours: dict[int, dict[str, Any]] = {}
        for field, key in (("T", "temperature"), ("lo", "heat_edge"), ("hi", "cool_edge"), *((m, MODES[m]) for m in MODES)):
            for r in found.get(statistic_id(f"{zid}_{key}"), []):
                h = hours.setdefault(int(r["start"]), {"t": int(r["start"])})
                if r.get("mean") is None:
                    continue
                if field in MODES:
                    h[field] = round(r["mean"] / 100, 3)
                else:
                    lo, hi = r.get("min"), r.get("max")
                    h[field] = [r["mean"] if lo is None else lo, round(r["mean"], 2), r["mean"] if hi is None else hi]
        if hours:
            out[zid] = [hours[t] for t in sorted(hours)]
    return out


async def async_first_hour(hass: HomeAssistant, zone_ids: list[str], since: datetime) -> int | None:
    """When the oldest hour since ``since`` starts, if any."""
    instance = await _recorder(hass)
    if instance is None or not zone_ids:
        return None
    from homeassistant.components.recorder import statistics

    sid = statistic_id(f"{zone_ids[0]}_temperature")
    found = await instance.async_add_executor_job(
        partial(statistics.statistics_during_period, hass, since, None, {sid}, "hour", None, {"mean"})
    )
    rows = found.get(sid) or []
    return int(rows[0]["start"]) if rows else None
