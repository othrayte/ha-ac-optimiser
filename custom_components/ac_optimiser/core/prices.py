"""What a kWh of AC is likely to cost later today, and how sure that is.

The marginal price depends on where the next kWh would come from (see ``energy``), which nothing
forecasts directly. So the outlook learns, for each hour of the day, how often the house has been
importing, exporting, curtailing or running on the battery, and prices each of those from the
retailer's forecasts (Amber's import and feed-in ``forecasts``) where there are any:

    expected price = sum over sources of  P(source at that hour) * price of that source then
    spread         = how much those prices differ, weighted the same way

The next hour leans on what is happening now. On top of the spread is the outlook's own measured
error: each cycle it notes what it expects ``LEAD`` ahead, and checks it when that time comes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .energy import EnergyContext
from .types import EnergyReading

SOURCES = ("importing", "exporting", "curtailed", "battery_charging", "battery_discharging", "balanced")
HALF_LIFE_DAYS = 7.0  # how fast the hourly mix forgets
PERSIST = timedelta(hours=1)  # the source now carries on for about this long
LEAD = timedelta(hours=2)  # the lead time the outlook's error is measured at
DEFAULT_ERROR = 0.05  # $/kWh: the error assumed until enough checks are in
MIN_CHECKS = 24
ERROR_WEIGHT = 0.02  # EWMA weight of each check


def _decay() -> float:
    # One observation per hour slot per cycle (12 a day); the weight halves every HALF_LIFE_DAYS.
    return 0.5 ** (1 / (12 * HALF_LIFE_DAYS))


def _at(forecast: list[tuple[datetime, float]], when: datetime) -> float | None:
    """The forecast price for the interval containing ``when`` (intervals start at each entry)."""
    price = None
    for start, value in forecast:
        if start <= when:
            price = value
        else:
            break
    return price


@dataclass
class PriceOutlook:
    mix: dict[int, dict[str, float]] = field(default_factory=dict)  # hour -> source -> weight
    pending: list[tuple[datetime, float]] = field(default_factory=list)  # (due, expected price)
    mse: float = DEFAULT_ERROR**2
    checks: int = 0

    # -- learning ------------------------------------------------------------
    def observe(self, now: datetime, ctx: EnergyContext) -> None:
        """One cycle: what the house is doing now, and checks of what was expected for now."""
        if ctx.category in SOURCES:
            self._count(now.hour, ctx.category)
        if ctx.marginal_price is not None:
            due = [p for p in self.pending if p[0] <= now]
            self.pending = [p for p in self.pending if p[0] > now]
            for when, expected in due[-1:]:  # the latest one due; older ones went stale (a gap)
                if now - when <= timedelta(minutes=15):
                    err = ctx.marginal_price - expected
                    self.mse = (1 - ERROR_WEIGHT) * self.mse + ERROR_WEIGHT * err * err
                    self.checks += 1

    def note(self, now: datetime, expected: float) -> None:
        """What the outlook expects ``LEAD`` from ``now``, to check then."""
        self.pending = [*self.pending[-40:], (now + LEAD, expected)]

    def seed(self, rows: list[dict[str, str]]) -> int:
        """Learn the hourly mix from rows of the sample log's format (its ``energy`` column)."""
        used = 0
        for row in rows:
            source = row.get("energy")
            try:
                when = datetime.fromisoformat(row["time"])
            except (KeyError, TypeError, ValueError):
                continue
            if source in SOURCES:
                self._count(when.hour, source)
                used += 1
        return used

    def _count(self, hour: int, source: str) -> None:
        slot = self.mix.setdefault(hour, {})
        k = _decay()
        for s in list(slot):
            slot[s] *= k
        slot[source] = slot.get(source, 0.0) + (1 - k)

    @property
    def error(self) -> float:
        """$/kWh: the outlook's typical error ``LEAD`` ahead (the default until it has checked enough)."""
        return math.sqrt(self.mse) if self.checks >= MIN_CHECKS else max(DEFAULT_ERROR, math.sqrt(self.mse))

    # -- the outlook ---------------------------------------------------------
    def expect(self, now: datetime, when: datetime, ctx: EnergyContext, reading: EnergyReading) -> tuple[float, float] | None:
        """(expected $/kWh, spread) for a kWh used at ``when``; None without any price to go on."""
        lead = when - now
        if lead <= timedelta(0):
            return (ctx.marginal_price, 0.0) if ctx.marginal_price is not None else None
        prices = self._source_prices(when, ctx, reading)
        if not prices:
            return None
        weights = dict.fromkeys(prices, 0.0)
        hist = {s: w for s, w in self.mix.get(when.hour, {}).items() if s in prices}
        total = sum(hist.values())
        stay = math.exp(-lead / PERSIST)
        now_source = ctx.category if ctx.category in prices else None
        if now_source is None and not total:
            return None
        if now_source is not None:
            weights[now_source] += stay if total else 1.0
        if total:
            for s, w in hist.items():
                weights[s] += (1 - stay if now_source is not None else 1.0) * w / total
        norm = sum(weights.values())
        mean = sum(weights[s] * prices[s] for s in prices) / norm
        spread = math.sqrt(sum(weights[s] * (prices[s] - mean) ** 2 for s in prices) / norm)
        own = self.error * min(1.0, lead / LEAD)
        return mean, math.sqrt(spread * spread + own * own)

    def _source_prices(self, when: datetime, ctx: EnergyContext, reading: EnergyReading) -> dict[str, float]:
        imp = _at(reading.import_forecast, when)
        if imp is None:
            imp = reading.import_price
        fit = _at(reading.feed_in_forecast, when)
        if fit is None:
            fit = reading.feed_in_price
        out: dict[str, float] = {"curtailed": 0.0}
        if imp is not None:
            out["importing"] = out["balanced"] = imp
        if fit is not None:
            out["exporting"] = max(0.0, fit)  # paid to take it: no better than free for the plan
        if ctx.stored_value is not None:
            out["battery_charging"] = out["battery_discharging"] = ctx.stored_value
        return out

    # -- persistence ---------------------------------------------------------
    def as_dict(self) -> dict[str, Any]:
        return {
            "mix": {str(h): {s: round(w, 5) for s, w in slot.items()} for h, slot in self.mix.items()},
            "pending": [[t.isoformat(), round(p, 5)] for t, p in self.pending],
            "mse": self.mse,
            "checks": self.checks,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> PriceOutlook:
        out = cls()
        if not data:
            return out
        try:
            out.mix = {int(h): {s: float(w) for s, w in slot.items() if s in SOURCES} for h, slot in (data.get("mix") or {}).items()}
            out.pending = [(datetime.fromisoformat(t), float(p)) for t, p in data.get("pending") or []]
            out.mse = float(data.get("mse", out.mse))
            out.checks = int(data.get("checks", 0))
        except (TypeError, ValueError, AttributeError):
            return cls()
        return out
