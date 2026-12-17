"""Hourly summaries of each cycle, for HA's long-term statistics (no HA imports).

HA keeps a sensor's states for about 10 days, but hourly statistics for good. These are the
optimiser's own: what the cards show for older times, and what learning can use beyond the
recorder's 10 days. Per room: its temperature, the edges in force (where heating and cooling
start), and the share of each hour its head actually ran heating, cooling and drying. For the
house: the outdoor temperature and the sun input.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

HOUR = 3600
HOLD = 600  # seconds a cycle's values count for at most (cycles are 5 minutes apart)
HELD = 60  # seconds a value must hold to count towards an hour's min and max (a band replaced in the same cycle never held)
MIN_COVER = 0.5  # share of an hour the cycles must cover for it to be written
MODES = {"heat": "heating", "cool": "cooling", "dry": "drying"}


@dataclass
class ZoneCycle:
    temp: float | None = None
    heat_edge: float | None = None  # where heating starts: the edge in force
    cool_edge: float | None = None
    running: str | None = None  # "heat", "cool" or "dry" while the head is actually running


@dataclass
class Cycle:
    t: float  # unix seconds
    outdoor: float | None = None
    sun: float | None = None
    zones: dict[str, ZoneCycle] = field(default_factory=dict)


def keys(zone_ids: list[str]) -> list[str]:
    """Every statistic, by key (the part after ``ac_optimiser:``)."""
    out = ["outdoor_temperature", "sun"]
    for z in zone_ids:
        out += [f"{z}_temperature", f"{z}_heat_edge", f"{z}_cool_edge", *(f"{z}_{v}" for v in MODES.values())]
    return out


def is_share(key: str) -> bool:
    return key.rsplit("_", 1)[-1] in MODES.values()


def summarise(cycles: list[Cycle], zone_ids: list[str], start: float, end: float) -> dict[str, list[dict[str, float]]]:
    """Each whole hour from ``start`` to ``end`` (hour marks), by statistic key: ``{"start", "mean",
    "min", "max"}``, time-weighted. Each cycle's values hold until the next cycle, or ``HOLD`` at most.
    Shares are percent of the hour, with no min or max. Hours the cycles cover less than half of are
    left out (HA wasn't running)."""
    acc: dict[str, dict[float, list[float]]] = {}  # key -> hour -> [weight, weighted sum, min, max]

    def add(key: str, hour: float, value: float | None, w: float, held: bool) -> None:
        if value is None or w <= 0 or (isinstance(value, float) and math.isnan(value)):
            return
        a = acc.setdefault(key, {}).setdefault(hour, [0.0, 0.0, math.inf, -math.inf])
        a[0] += w
        a[1] += value * w
        if held:
            a[2], a[3] = min(a[2], value), max(a[3], value)

    ordered = sorted(cycles, key=lambda c: c.t)
    for i, c in enumerate(ordered):
        until = min(ordered[i + 1].t if i + 1 < len(ordered) else c.t + HOLD, c.t + HOLD)
        held = until - c.t >= HELD
        t = max(c.t, start)
        while t < min(until, end):
            hour = t // HOUR * HOUR
            e = min(until, hour + HOUR, end)
            w = e - t
            add("outdoor_temperature", hour, c.outdoor, w, held)
            add("sun", hour, c.sun, w, held)
            for z in zone_ids:
                zc = c.zones.get(z)
                if zc is None:
                    continue
                add(f"{z}_temperature", hour, zc.temp, w, held)
                add(f"{z}_heat_edge", hour, zc.heat_edge, w, held)
                add(f"{z}_cool_edge", hour, zc.cool_edge, w, held)
                for mode, name in MODES.items():
                    add(f"{z}_{name}", hour, 100.0 if zc.running == mode else 0.0, w, False)
            t = e

    out: dict[str, list[dict[str, float]]] = {}
    for key, hours in acc.items():
        rows = []
        for hour in sorted(hours):
            w, total, lo, hi = hours[hour]
            if w < MIN_COVER * HOUR:
                continue
            row = {"start": hour, "mean": round(total / w, 3)}
            if not is_share(key) and lo <= hi:
                row["min"], row["max"] = round(lo, 3), round(hi, 3)
            rows.append(row)
        if rows:
            out[key] = rows
    return out
