"""What does one more kWh of AC cost right now?

The answer depends on where that kWh would come from:

* importing from the grid           -> the import price
* exporting to the grid             -> the feed-in price we'd give up (can be negative)
* battery full and solar curtailed  -> ~free (it would otherwise be thrown away)
* battery charging/discharging      -> the value of stored energy later in the day

The curtailment signature was taken from this house's history: the battery sits at
100 %, the feed-in price is at or below zero, and the grid meter hovers around
zero while the PV output collapses to roughly the house load.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .types import EnergyReading


@dataclass(slots=True)
class EnergySettings:
    full_soc: float = 98.0
    grid_deadband_w: float = 250.0  # |grid| below this counts as "balanced"
    round_trip_efficiency: float = 0.9
    stored_value_horizon_h: float = 12.0
    default_stored_value: float = 0.15  # $/kWh if no feed-in forecast is available


@dataclass(slots=True)
class EnergyContext:
    category: str  # curtailed | exporting | importing | battery_charging | battery_discharging | unknown
    marginal_price: float | None  # $/kWh
    stored_value: float | None
    free: bool
    explanation: str
    details: dict[str, float | str | None] = field(default_factory=dict)


def stored_energy_value(energy: EnergyReading, now: datetime, settings: EnergySettings) -> float:
    """Value of a kWh sitting in the battery: the best feed-in price coming up, after losses."""
    end = now + timedelta(hours=settings.stored_value_horizon_h)
    upcoming = [p for t, p in energy.feed_in_forecast if now <= t <= end]
    if not upcoming:
        return settings.default_stored_value
    return max(0.0, max(upcoming) * settings.round_trip_efficiency)


def classify(energy: EnergyReading, now: datetime, settings: EnergySettings | None = None) -> EnergyContext:
    settings = settings or EnergySettings()
    stored = stored_energy_value(energy, now, settings)
    grid = energy.grid_power
    fit = energy.feed_in_price
    imp = energy.import_price
    soc = energy.battery_soc
    details = {"grid_w": grid, "soc": soc, "pv_w": energy.pv_power, "import": imp, "feed_in": fit, "stored_value": round(stored, 4)}

    if grid is None:
        return EnergyContext("unknown", imp, stored, False, "grid power unavailable; assuming import price", details)

    balanced = abs(grid) <= settings.grid_deadband_w

    if balanced and soc is not None and soc >= settings.full_soc and fit is not None and fit <= 0:
        return EnergyContext(
            "curtailed",
            0.0,
            stored,
            True,
            f"battery full ({soc:.0f}%) and export not wanted (feed-in {fit * 100:.1f}c) — solar is being curtailed",
            details,
        )

    if grid < -settings.grid_deadband_w:
        price = fit
        free = price is not None and price <= 0
        expl = f"exporting {-grid / 1000:.1f} kW; using it forgoes feed-in of {price * 100:.1f}c" if price is not None else "exporting; feed-in price unknown"
        return EnergyContext("exporting", price, stored, free, expl, details)

    if grid > settings.grid_deadband_w:
        expl = f"importing {grid / 1000:.1f} kW at {imp * 100:.1f}c" if imp is not None else "importing; price unknown"
        return EnergyContext("importing", imp, stored, False, expl, details)

    # Balanced: the battery is absorbing or supplying the difference.
    bp = energy.battery_power
    if bp is not None and bp > settings.grid_deadband_w:
        return EnergyContext(
            "battery_charging",
            stored,
            stored,
            False,
            f"solar is charging the battery; that energy is worth ~{stored * 100:.1f}c later",
            details,
        )
    if bp is not None and bp < -settings.grid_deadband_w:
        return EnergyContext(
            "battery_discharging",
            stored,
            stored,
            False,
            f"battery is supplying the house; stored energy is worth ~{stored * 100:.1f}c",
            details,
        )
    price = imp if imp is not None else stored
    return EnergyContext("balanced", price, stored, False, "grid balanced; assuming import price at the margin", details)
