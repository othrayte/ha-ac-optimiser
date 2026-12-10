"""Estimated savings: what the AC actually used vs what the proposals would have used.

In shadow mode the optimiser doesn't control anything, so "saved" is a
counterfactual estimate, computed every cycle as:

    actual kW   = measured AC power above standby
    proposed kW = the twin's heads: for each head the twin runs, the power the
                  learned thermal model says it needs to cancel the room's passive
                  gain/loss and recover toward the target over ~1 h

Both are priced at the same marginal price for that cycle (import price,
feed-in forgone, stored-energy value, or ~0 when solar is being curtailed).
Energy and money can therefore move in opposite directions: soaking up
curtailed solar costs energy but no money.

The proposed side comes from a digital twin (Engine._twin_step): simulated
rooms driven by the optimiser's own decisions through the learned thermal
model, re-synced to the real rooms each midnight. Comfort is tracked for both
sides as degree-hours outside the band, so savings can't silently come from
being less comfortable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

MAX_STEP = timedelta(minutes=15)  # don't integrate across outages
KEEP_DAYS = 400


@dataclass
class Totals:
    actual_kwh: float = 0.0
    proposed_kwh: float = 0.0
    actual_cost: float = 0.0
    proposed_cost: float = 0.0
    actual_discomfort: float = 0.0  # °C·h outside the comfort band, summed over rooms
    proposed_discomfort: float = 0.0
    hours: float = 0.0  # time covered by the estimate

    def add(
        self,
        actual_kwh: float,
        proposed_kwh: float,
        price: float | None,
        actual_dh: float = 0.0,
        proposed_dh: float = 0.0,
        hours: float = 0.0,
    ) -> None:
        self.actual_kwh += actual_kwh
        self.proposed_kwh += proposed_kwh
        self.actual_discomfort += actual_dh
        self.proposed_discomfort += proposed_dh
        self.hours += hours
        if price is not None:
            self.actual_cost += actual_kwh * price
            self.proposed_cost += proposed_kwh * price

    @property
    def energy_saved(self) -> float:
        return self.actual_kwh - self.proposed_kwh

    @property
    def money_saved(self) -> float:
        return self.actual_cost - self.proposed_cost

    FIELDS = ("actual_kwh", "proposed_kwh", "actual_cost", "proposed_cost", "actual_discomfort", "proposed_discomfort", "hours")

    def merge(self, other: Totals) -> None:
        for f in self.FIELDS:
            setattr(self, f, getattr(self, f) + getattr(other, f))

    def as_dict(self) -> dict[str, float]:
        return {f: getattr(self, f) for f in self.FIELDS}

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> Totals:
        d = d or {}
        return cls(**{f: float(d.get(f, 0.0)) for f in cls.FIELDS})


@dataclass
class SavingsTracker:
    total: Totals = field(default_factory=Totals)
    daily: dict[str, Totals] = field(default_factory=dict)  # local date -> totals
    since: datetime | None = None
    last: datetime | None = None

    def step(
        self,
        now: datetime,
        actual_kw: float | None,
        proposed_kw: float,
        price: float | None,
        actual_outside: float = 0.0,
        proposed_outside: float = 0.0,
    ) -> None:
        """Integrate from the previous call to ``now`` using this cycle's rates.

        ``*_outside``: summed °C the rooms are outside their bands right now (comfort cost).
        ``actual_kw`` None means "not estimating": the clock moves but nothing accumulates.
        """
        if self.since is None:
            self.since = now
        prev, self.last = self.last, now
        if prev is None or actual_kw is None:
            return
        dt = now - prev
        if dt <= timedelta(0) or dt > MAX_STEP:
            return
        hours = dt.total_seconds() / 3600
        args = (actual_kw * hours, proposed_kw * hours, price, actual_outside * hours, proposed_outside * hours, hours)
        self.total.add(*args)
        self.daily.setdefault(now.date().isoformat(), Totals()).add(*args)
        if len(self.daily) > KEEP_DAYS:
            for key in sorted(self.daily)[: len(self.daily) - KEEP_DAYS]:
                del self.daily[key]

    def period(self, now: datetime, days: int) -> Totals:
        """Totals over the last ``days`` local days including today."""
        out = Totals()
        for i in range(days):
            t = self.daily.get((now.date() - timedelta(days=i)).isoformat())
            if t:
                out.merge(t)
        return out

    def as_dict(self) -> dict[str, Any]:
        return {
            "total": self.total.as_dict(),
            "daily": {k: v.as_dict() for k, v in self.daily.items()},
            "since": self.since.isoformat() if self.since else None,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> SavingsTracker:
        d = d or {}
        return cls(
            total=Totals.from_dict(d.get("total")),
            daily={k: Totals.from_dict(v) for k, v in (d.get("daily") or {}).items()},
            since=datetime.fromisoformat(d["since"]) if d.get("since") else None,
        )

