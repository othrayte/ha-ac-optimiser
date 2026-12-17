"""Comfort bands: schedule + presence + temporary nudges.

The schedule format is the response of Home Assistant's ``schedule.get_schedule``
action for one schedule helper::

    {"monday": [{"from": time(7, 0), "to": time.max,
                 "data": {"min": 19, "max": 23}}], ...}

Called inside Home Assistant the times are ``datetime.time`` objects. Over the
websocket API they are strings such as ``"07:00:00"``. Both are accepted.

``data`` may also contain ``target``. Blocks without ``min``/``max`` fall back to
the configured default band.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any

from .types import ComfortBand

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MAX_TOTAL_NUDGE = 3.0


@dataclass(slots=True)
class Nudge:
    """A temporary shift of a zone's comfort band (zone_id None = all zones)."""

    delta: float
    expires: datetime
    zone_id: str | None = None
    created: datetime | None = None

    def applies_to(self, zone_id: str) -> bool:
        return self.zone_id is None or self.zone_id == zone_id

    def to_dict(self) -> dict[str, Any]:
        return {
            "delta": self.delta,
            "expires": self.expires.isoformat(),
            "zone_id": self.zone_id,
            "created": self.created.isoformat() if self.created else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Nudge:
        return cls(
            delta=float(data["delta"]),
            expires=datetime.fromisoformat(data["expires"]),
            zone_id=data.get("zone_id"),
            created=datetime.fromisoformat(data["created"]) if data.get("created") else None,
        )


@dataclass(slots=True)
class ComfortSettings:
    default_low: float = 18.0
    default_high: float = 26.0
    ideal: float | None = None  # preferred temperature inside the band; None = midpoint
    away_widen: float = 3.0  # degrees added to each side of the band when nobody is home
    away_floor: float = 12.0  # never let the house drift beyond these, even when away
    away_ceiling: float = 32.0
    # 0 = use the schedule band as is. >0 = when home, narrow it to target ± this
    # (still inside the schedule band), i.e. "hold ~21° ±1 within the 19-23 limits".
    home_tolerance: float = 0.0


def _parse_time(value: time | str) -> time:
    if isinstance(value, time):
        return value
    if str(value).startswith("24:00"):
        return time.max
    return time.fromisoformat(str(value))


def _hm(value: time | str) -> str:
    t = _parse_time(value)
    return "24:00" if t == time.max else t.strftime("%H:%M")


def _block_matches(block: dict[str, Any], t: time) -> bool:
    start = _parse_time(block["from"])
    end = _parse_time(block["to"])
    if end <= start:  # "to" of 00:00 means end of day
        return t >= start
    return start <= t < end


def scheduled_block(schedule: dict[str, list[dict[str, Any]]] | None, when: datetime) -> dict[str, Any] | None:
    """Return the schedule block active at ``when`` (local time), or None."""
    if not schedule:
        return None
    blocks = schedule.get(WEEKDAYS[when.weekday()], [])
    t = when.time()
    for block in blocks:
        if _block_matches(block, t):
            return block
    return None


def next_schedule_change(
    schedule: dict[str, list[dict[str, Any]]] | None, when: datetime, horizon: timedelta = timedelta(days=2)
) -> datetime | None:
    """First time after ``when`` where the active block (or its data) changes."""
    if not schedule:
        return None
    current = scheduled_block(schedule, when)
    step = timedelta(minutes=5)
    t = when.replace(second=0, microsecond=0) + step
    end = when + horizon
    def changed(at: datetime) -> bool:
        blk = scheduled_block(schedule, at)
        return (blk or {}).get("data") != (current or {}).get("data") or (blk is None) != (current is None)

    while t <= end:
        if changed(t):
            # to the minute: blocks start on whole minutes, the 5-minute steps don't
            m = t - step + timedelta(minutes=1)
            while m < t and not changed(m):
                m += timedelta(minutes=1)
            return m
        t += step
    return None


def base_band(schedule: dict[str, list[dict[str, Any]]] | None, when: datetime, settings: ComfortSettings) -> ComfortBand:
    block = scheduled_block(schedule, when)
    data = (block or {}).get("data") or {}
    notes: list[str] = []
    try:
        low = float(data["min"])
        high = float(data["max"])
    except (KeyError, TypeError, ValueError):
        low, high = settings.default_low, settings.default_high
        notes.append("default band (no schedule block)")
    else:
        notes.append(f"schedule {_hm(block['from'])}–{_hm(block['to'])}")
    if high < low:
        low, high = high, low
    if "target" in data:
        try:
            target = float(data["target"])
        except (TypeError, ValueError):
            target = (low + high) / 2
    elif settings.ideal is not None:
        target = settings.ideal
    else:
        target = (low + high) / 2
    target = min(high, max(low, target))
    return ComfortBand(low=low, high=high, target=target, notes=notes)


def active_nudges(nudges: list[Nudge], zone_id: str, when: datetime) -> list[Nudge]:
    return [n for n in nudges if n.applies_to(zone_id) and n.expires > when]


def comfort_band(
    zone_id: str,
    schedule: dict[str, list[dict[str, Any]]] | None,
    when: datetime,
    settings: ComfortSettings,
    *,
    occupied: bool,
    arriving: bool,
    nudges: list[Nudge],
) -> tuple[ComfortBand, bool]:
    """Return (band, economy). ``economy`` means only hold the band edges."""
    band = base_band(schedule, when, settings)

    shift = sum(n.delta for n in active_nudges(nudges, zone_id, when))
    shift = max(-MAX_TOTAL_NUDGE, min(MAX_TOTAL_NUDGE, shift))
    if shift:
        band.low += shift
        band.high += shift
        band.target += shift
        band.notes.append(f"nudged {shift:+.1f}°")

    if settings.home_tolerance > 0 and (occupied or arriving):
        low = max(band.low, band.target - settings.home_tolerance)
        high = min(band.high, band.target + settings.home_tolerance)
        if (low, high) != (band.low, band.high):
            band.low, band.high = low, high
            band.notes.append(f"holding {band.target:g}° ±{settings.home_tolerance:g}")

    economy = False
    if not occupied and not arriving:
        economy = True
        band.low = max(settings.away_floor, band.low - settings.away_widen)
        band.high = min(settings.away_ceiling, band.high + settings.away_widen)
        band.notes.append(f"away: band widened ±{settings.away_widen:g}°")
    elif not occupied and arriving:
        band.notes.append("arriving soon: full comfort")
    return band, economy


def prune_nudges(nudges: list[Nudge], when: datetime) -> list[Nudge]:
    return [n for n in nudges if n.expires > when]
