"""Learning rows rebuilt from Home Assistant's recorded history (no HA imports).

HA records each entity on its own, whenever it changes. Learning needs every input side by side
at each cycle, as in the sample log. This samples each entity's recorded values every 5 minutes
into rows of the sample log's format, so the same replay learns from either source.
"""

from __future__ import annotations

import bisect
from datetime import datetime, timedelta

from .engine import SLOT

# (unix seconds, value), oldest first. None while the entity was unavailable.
Series = list[tuple[float, float | str | None]]

# A row with nothing at all recorded in the time before it is left out: HA wasn't running, and
# the last values before the gap would look like a room that didn't change. Long enough for a quiet
# night, when on-change sensors can go half an hour without a new state.
QUIET = timedelta(minutes=60)


def value_at(series: Series, when: float, max_age: float | None = None) -> float | str | None:
    """The last value recorded at or before ``when``, or None if there is none (or it's too old)."""
    i = bisect.bisect_right(series, when, key=lambda p: p[0])
    if i == 0:
        return None
    t, value = series[i - 1]
    if max_age is not None and when - t > max_age:
        return None
    return value


def rows_from_history(
    start: datetime,
    end: datetime,
    columns: dict[str, Series],
    heard: list[float],
    *,
    max_age: dict[str, float] | None = None,
    max_age_from: float | None = None,
    step: timedelta = SLOT,
    quiet: timedelta = QUIET,
) -> list[dict[str, str]]:
    """One row every ``step`` from ``start`` to ``end`` in the sample log's format (see
    ``snapshot_from_sample``). ``columns``: each row key's recorded values. ``max_age``: per key,
    how old (seconds) a value may be, for values that should be recorded regularly (from
    ``max_age_from``, unix seconds, on if given). ``heard``: when anything was recorded, sorted; rows
    with nothing recorded in the ``quiet`` time before them are left out."""
    max_age = max_age or {}
    size = step.total_seconds()
    t = (start.timestamp() // size + 1) * size  # on the 5-minute marks, like the statistics
    stop, gap = end.timestamp(), quiet.total_seconds()
    rows: list[dict[str, str]] = []
    while t <= stop:
        i = bisect.bisect_right(heard, t)
        if i and t - heard[i - 1] <= gap:
            row = {"time": datetime.fromtimestamp(t, start.tzinfo).isoformat()}
            for key, series in columns.items():
                value = value_at(series, t, max_age.get(key) if max_age_from is None or t >= max_age_from else None)
                row[key] = "" if value is None else str(value)
            rows.append(row)
        t += size
    return rows


def fill_from(rows: list[dict[str, str]], logged: list[dict[str, str]], step: timedelta = SLOT) -> list[dict[str, str]]:
    """``rows`` (from ``rows_from_history``) with their empty or missing values taken from the newest
    ``logged`` row (the sample log) in the ``step`` before each, for what the recorder lacks."""
    times = [_time(r) for r in logged]
    pairs = sorted((t, r) for t, r in zip(times, logged, strict=True) if t is not None)
    at = [t for t, _ in pairs]
    size = step.total_seconds()
    out: list[dict[str, str]] = []
    for row in rows:
        t = _time(row)
        i = bisect.bisect_right(at, t) if t is not None else 0
        if not i or t - at[i - 1] >= size:  # type: ignore[operator]
            out.append(row)
            continue
        merged = dict(row)
        for key, value in pairs[i - 1][1].items():
            if value not in ("", None) and merged.get(key) in ("", None):
                merged[key] = value
        out.append(merged)
    return out


def _time(row: dict[str, str]) -> float | None:
    try:
        return datetime.fromisoformat(row["time"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None
