"""Plain data types shared by the core modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class Mode(StrEnum):
    """Operating mode of the whole system (both heads share one outdoor unit)."""

    OFF = "off"
    HEAT = "heat"
    COOL = "cool"
    DRY = "dry"

    @property
    def family(self) -> str:
        """Heads can only run modes from the same refrigerant direction."""
        if self is Mode.HEAT:
            return "heat"
        if self in (Mode.COOL, Mode.DRY):
            return "cool"
        return "off"


@dataclass(slots=True)
class HeadState:
    """What a head is reported to be doing (as seen through its controller)."""

    hvac_mode: str | None  # raw HA hvac mode: heat, cool, dry, heat_cool, fan_only, off
    setpoint: float | None
    head_temp: float | None  # temperature reported by the head/controller
    head_humidity: float | None = None
    fan_mode: str | None = None
    min_temp: float = 16.0
    max_temp: float = 30.0
    step: float = 1.0
    available: bool = True


@dataclass(slots=True)
class ZoneReading:
    """One zone (one head and the room it serves) at one instant."""

    zone_id: str
    room_temp: float | None
    room_humidity: float | None
    head: HeadState
    room_temp_at: datetime | None = None  # when the room sensor last reported; None: unknown


@dataclass(slots=True)
class EnergyReading:
    """Energy context at one instant. Powers in watts; prices in $/kWh."""

    grid_power: float | None = None  # + import, - export
    pv_power: float | None = None
    battery_soc: float | None = None
    battery_power: float | None = None  # + charging, - discharging
    ac_power: float | None = None
    import_price: float | None = None
    feed_in_price: float | None = None  # + you are paid to export
    feed_in_forecast: list[tuple[datetime, float]] = field(default_factory=list)
    import_forecast: list[tuple[datetime, float]] = field(default_factory=list)


@dataclass(slots=True)
class WeatherPoint:
    time: datetime
    temperature: float
    humidity: float | None = None
    cloud_coverage: float | None = None  # percent


@dataclass(slots=True)
class Snapshot:
    """Everything the core needs for one decision cycle."""

    time: datetime  # timezone-aware, local
    zones: list[ZoneReading]
    outdoor_temp: float | None
    outdoor_humidity: float | None
    occupied: bool
    arriving: bool
    energy: EnergyReading
    forecast: list[WeatherPoint] = field(default_factory=list)


@dataclass(slots=True)
class ComfortBand:
    """Acceptable range for a zone, plus the temperature to aim for inside it."""

    low: float
    high: float
    target: float
    notes: list[str] = field(default_factory=list)

    def clamp(self, value: float) -> float:
        return min(self.high, max(self.low, value))
