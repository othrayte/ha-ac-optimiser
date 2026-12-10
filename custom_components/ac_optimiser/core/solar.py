"""Sun position and a simple 'how much sun is hitting the house' proxy.

We deliberately do not use measured PV power as the solar-gain input: when the
battery is full the inverter curtails, PV output collapses to the house load,
and that happens on exactly the hot sunny afternoons where solar gain matters.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone


def sun_elevation(when: datetime, latitude: float, longitude: float) -> float:
    """Approximate solar elevation in degrees (NOAA low-precision formulas)."""
    utc = when.astimezone(timezone.utc)
    day_of_year = utc.timetuple().tm_yday
    hour = utc.hour + utc.minute / 60 + utc.second / 3600
    gamma = 2 * math.pi / 365 * (day_of_year - 1 + (hour - 12) / 24)
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.040849 * math.sin(2 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.00148 * math.sin(3 * gamma)
    )
    time_offset = eqtime + 4 * longitude
    true_solar_minutes = hour * 60 + time_offset
    hour_angle = math.radians(true_solar_minutes / 4 - 180)
    lat = math.radians(latitude)
    cos_zenith = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(hour_angle)
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    return 90 - math.degrees(math.acos(cos_zenith))


def solar_proxy(when: datetime, latitude: float, longitude: float, cloud_coverage: float | None) -> float:
    """0..1: clear-sky irradiance shape scaled down by cloud cover."""
    elev = sun_elevation(when, latitude, longitude)
    if elev <= 0:
        return 0.0
    clear = math.sin(math.radians(elev))
    cloud = 50.0 if cloud_coverage is None else max(0.0, min(100.0, cloud_coverage))
    return clear * (1 - 0.75 * cloud / 100)
