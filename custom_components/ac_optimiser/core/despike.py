"""Leave out room temperature readings that jump further than a room can move.

A sensor can report one wild value (11.5° for a minute in a 24° room).
Acted on, that turns on the wrong mode and teaches the models nonsense. A reading more than ``JUMP``
from the last one used, within ``FRESH`` of it, is replaced by that last one until a later report
agrees with it, so a real change is used a report late. The last one is used rather than none, so a
run in progress carries on as it was.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from .types import Snapshot

JUMP = 3.0  # °C: further than a room moves between two reports
AGREE = 1.0  # °C: a later report this close to a left-out reading confirms it
FRESH = timedelta(minutes=20)  # after this long without a reading used, any reading is used


class Despike:
    def __init__(self) -> None:
        self.last: dict[str, tuple[datetime, float]] = {}  # zone -> (when, value) of the last reading used
        self.held: dict[str, tuple[datetime, float]] = {}  # zone -> (reported, value) of the reading left out
        self.left_out: dict[str, float] = {}  # zone -> the reading left out this cycle

    def clean(self, snap: Snapshot) -> Snapshot:
        self.left_out = {}
        zones = []
        for z in snap.zones:
            value = self._one(z.zone_id, snap.time, z.room_temp, z.room_temp_at or snap.time)
            zones.append(z if value == z.room_temp else replace(z, room_temp=value))
        return replace(snap, zones=zones)

    def _one(self, zone: str, now: datetime, value: float | None, reported: datetime) -> float | None:
        if value is None:
            self.held.pop(zone, None)
            return None
        last = self.last.get(zone)
        if last is not None and now - last[0] <= FRESH and abs(value - last[1]) > JUMP:
            held = self.held.get(zone)
            # The same report read again (a cycle run early by a presence change) is no confirmation.
            confirmed = held is not None and reported > held[0] and abs(value - held[1]) <= AGREE
            if not confirmed:
                if held is None or abs(value - held[1]) > AGREE:
                    self.held[zone] = (reported, value)
                self.left_out[zone] = value
                return last[1]
        self.held.pop(zone, None)
        self.last[zone] = (now, value)
        return value
