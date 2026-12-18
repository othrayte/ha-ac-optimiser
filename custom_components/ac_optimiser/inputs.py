"""Read Home Assistant state into core snapshot types (read-only)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfPower
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AC_POWER,
    CONF_BATTERY_CHARGE,
    CONF_BATTERY_DISCHARGE,
    CONF_BATTERY_SOC,
    CONF_CLIMATE,
    CONF_FEED_IN_FORECAST,
    CONF_FEED_IN_PRICE,
    CONF_GRID_INVERT,
    CONF_GRID_POWER,
    CONF_IMPORT_FORECAST,
    CONF_IMPORT_PRICE,
    CONF_OUTDOOR_TEMP,
    CONF_PV_POWER,
    CONF_ROOM_HUMIDITY,
    CONF_ROOM_TEMP,
    CONF_WEATHER,
    CONF_ZONE_ID,
    CONF_ZONES,
)
from .core.types import EnergyReading, HeadState, WeatherPoint, ZoneReading

_LOGGER = logging.getLogger(__name__)
_BAD = (None, STATE_UNAVAILABLE, STATE_UNKNOWN, "")


def _state(hass: HomeAssistant, entity_id: str | None) -> State | None:
    if not entity_id:
        return None
    st = hass.states.get(entity_id)
    if st is None or st.state in _BAD:
        return None
    return st


def num(hass: HomeAssistant, entity_id: str | None) -> float | None:
    st = _state(hass, entity_id)
    if st is None:
        return None
    try:
        return float(st.state)
    except ValueError:
        return None


def attr_num(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def power_w(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Power in watts, honouring kW/MW units."""
    st = _state(hass, entity_id)
    if st is None:
        return None
    try:
        value = float(st.state)
    except ValueError:
        return None
    unit = st.attributes.get("unit_of_measurement")
    if unit == UnitOfPower.KILO_WATT:
        value *= 1000
    elif unit == UnitOfPower.MEGA_WATT:
        value *= 1_000_000
    return value


def is_present(hass: HomeAssistant, entity_ids: list[str]) -> bool:
    for eid in entity_ids:
        st = hass.states.get(eid)
        if st is None:
            continue
        domain = eid.split(".", 1)[0]
        if domain == "zone":
            try:
                if int(float(st.state)) > 0:
                    return True
            except ValueError:
                continue
        elif st.state in ("home", "on"):
            return True
    return False


def is_arriving(hass: HomeAssistant, entity_id: str | None) -> bool:
    if not entity_id:
        return False
    st = hass.states.get(entity_id)
    return st is not None and st.state in ("active", "on")


def read_zone(hass: HomeAssistant, zone: dict[str, Any]) -> ZoneReading:
    cst = hass.states.get(zone[CONF_CLIMATE])
    if cst is None or cst.state in _BAD:
        head = HeadState(hvac_mode=None, setpoint=None, head_temp=None, available=False)
    else:
        a = cst.attributes
        head = HeadState(
            hvac_mode=cst.state,
            setpoint=attr_num(a.get("temperature")),
            head_temp=attr_num(a.get("current_temperature")),
            head_humidity=attr_num(a.get("current_humidity")) or None,  # Sensibo reports 0 when absent
            fan_mode=a.get("fan_mode"),
            min_temp=attr_num(a.get("min_temp")) or 16.0,
            max_temp=attr_num(a.get("max_temp")) or 30.0,
            step=attr_num(a.get("target_temp_step")) or 1.0,
        )
    room = _state(hass, zone.get(CONF_ROOM_TEMP))
    return ZoneReading(
        zone_id=zone[CONF_ZONE_ID],
        room_temp=num(hass, zone.get(CONF_ROOM_TEMP)),
        room_humidity=num(hass, zone.get(CONF_ROOM_HUMIDITY)),
        head=head,
        room_temp_at=None if room is None else getattr(room, "last_reported", None) or room.last_updated,
    )


def read_energy(hass: HomeAssistant, cfg: dict[str, Any]) -> EnergyReading:
    grid = power_w(hass, cfg.get(CONF_GRID_POWER))
    if grid is not None and cfg.get(CONF_GRID_INVERT):
        grid = -grid
    charge = power_w(hass, cfg.get(CONF_BATTERY_CHARGE))
    discharge = power_w(hass, cfg.get(CONF_BATTERY_DISCHARGE))
    battery = None
    if charge is not None or discharge is not None:
        battery = (charge or 0.0) - (discharge or 0.0)
    return EnergyReading(
        grid_power=grid,
        pv_power=power_w(hass, cfg.get(CONF_PV_POWER)),
        battery_soc=num(hass, cfg.get(CONF_BATTERY_SOC)),
        battery_power=battery,
        ac_power=power_w(hass, cfg.get(CONF_AC_POWER)),
        import_price=num(hass, cfg.get(CONF_IMPORT_PRICE)),
        feed_in_price=num(hass, cfg.get(CONF_FEED_IN_PRICE)),
        feed_in_forecast=_price_forecast(hass, cfg.get(CONF_FEED_IN_FORECAST)),
        import_forecast=_price_forecast(hass, cfg.get(CONF_IMPORT_FORECAST)),
    )


def _price_forecast(hass: HomeAssistant, entity_id: str | None) -> list[tuple[datetime, float]]:
    """Amber-style forecast: attribute ``forecasts`` = [{start_time, per_kwh}, ...]."""
    st = hass.states.get(entity_id) if entity_id else None
    if st is None:
        return []
    out: list[tuple[datetime, float]] = []
    for item in st.attributes.get("forecasts") or []:
        try:
            start = dt_util.parse_datetime(str(item["start_time"]))
            price = float(item["per_kwh"])
        except (KeyError, TypeError, ValueError):
            continue
        if start is not None:
            out.append((dt_util.as_local(start), price))
    return out


def outdoor_now(hass: HomeAssistant, cfg: dict[str, Any]) -> tuple[float | None, float | None, float | None]:
    """(temperature, humidity, cloud_coverage) right now."""
    temp = num(hass, cfg.get(CONF_OUTDOOR_TEMP))
    wst = _state(hass, cfg.get(CONF_WEATHER))
    hum = cloud = None
    if wst is not None:
        if temp is None:
            temp = attr_num(wst.attributes.get("temperature"))
        hum = attr_num(wst.attributes.get("humidity"))
        cloud = attr_num(wst.attributes.get("cloud_coverage"))
    return temp, hum, cloud


def parse_forecast(raw: list[dict[str, Any]], now: datetime) -> list[WeatherPoint]:
    """Parse a weather.get_forecasts list. Naive datetimes are treated as local time
    (the BOM integration returns naive local times)."""
    out: list[WeatherPoint] = []
    for item in raw:
        try:
            when = dt_util.parse_datetime(str(item["datetime"]))
            temp = float(item["temperature"])
        except (KeyError, TypeError, ValueError):
            continue
        if when is None:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt_util.get_default_time_zone())
        when = dt_util.as_local(when)
        if when < now.replace(minute=0, second=0, microsecond=0):
            continue
        out.append(
            WeatherPoint(
                time=when,
                temperature=temp,
                humidity=attr_num(item.get("humidity")),
                cloud_coverage=attr_num(item.get("cloud_coverage")),
            )
        )
    out.sort(key=lambda p: p.time)
    return out


def zones(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Zones from a flat config dict (the replay tool's format)."""
    return list(cfg.get(CONF_ZONES, []))

