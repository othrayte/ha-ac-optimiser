"""What the status cards draw: one compact point per cycle, per zone and for the whole system.

The coordinator adds a point after each cycle (after the commands are sent, so a manual pause
detected this cycle is included) and keeps the last ``KEEP`` of them. The forward prediction
produces points in the same shape. Keys are short because the whole timeline is sent to every card
on every cycle; a key is left out when its value is the default.

Zone point:
    t       unix seconds
    T       room temperature
    b       [low, high] band in force
    h       [low, high] band with someone home and no nudge, when different from ``b``
    aw      [low, high] the away band, while arriving (the band tightens from this to ``h``)
    pr      "away" | "arriving" (left out when someone is home)
    n       total nudge in °C
    m       mode the optimiser commanded (left out when "off")
    hm, hs  the head's reported mode and setpoint
    w       what the zone wants: "heat" | "cool" | "dry"
    g       where it is aiming while it wants something
    e, a    [start_low, start_high] and the act that moved them: "free" | "pre"
    d       why a want isn't being served: "waiting" | "lockout" | "control_off" | "paused"
    ho      1 when holding off (the room is expected to return to its band without AC)

System point:
    t       unix seconds
    c       control status: "active" | "off" | "paused"
    m       system mode the optimiser decided ("off" left out)
    f       1 when energy is free
    en      energy category
    s       soak direction while free energy is being used
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from .comfort import ComfortSettings, active_nudges, comfort_band
from .decision import Decision, ZonePlan
from .types import ComfortBand

KEEP = timedelta(hours=26)  # the cards show up to 24 h back
SEED_FROM = timedelta(hours=25)


def _r(v: float | None) -> float | None:
    return None if v is None else round(float(v), 2)


def _pair(band: ComfortBand) -> list[float]:
    return [round(band.low, 2), round(band.high, 2)]


def _drop_defaults(p: dict[str, Any]) -> dict[str, Any]:
    """Leave out unset values and defaults. "t" and temperatures are always kept, even at 0."""
    return {k: v for k, v in p.items() if not (v is None or v == "" or v == "off" or (k in ("n", "f", "ho") and not v))}


def bands_for(
    zone_id: str,
    schedule: dict[str, Any] | None,
    when: datetime,
    settings: ComfortSettings,
    *,
    occupied: bool,
    arriving: bool,
    nudges: list,
) -> dict[str, Any]:
    """The band fields of a zone point: in force, at home without nudges, and away while arriving."""
    band, _ = comfort_band(zone_id, schedule, when, settings, occupied=occupied, arriving=arriving, nudges=nudges)
    home, _ = comfort_band(zone_id, schedule, when, settings, occupied=True, arriving=False, nudges=[])
    out: dict[str, Any] = {"b": _pair(band)}
    if _pair(home) != out["b"]:
        out["h"] = _pair(home)
    if not occupied:
        out["pr"] = "arriving" if arriving else "away"
        if arriving:
            away, _ = comfort_band(zone_id, schedule, when, settings, occupied=False, arriving=False, nudges=[])
            out["aw"] = _pair(away)
    shift = sum(n.delta for n in active_nudges(nudges, zone_id, when))
    if shift:
        out["n"] = round(shift, 2)
    return out


def plan_fields(plan: ZonePlan, decision: Decision, control: str) -> dict[str, Any]:
    """What the optimiser wanted and did for one zone this cycle."""
    out: dict[str, Any] = {"m": plan.hvac_mode, "w": plan.call, "g": round(plan.target, 1) if plan.call else None}
    if plan.act and plan.start_low is not None and plan.start_high is not None:
        out["e"] = [_r(plan.start_low), _r(plan.start_high)]
        out["a"] = plan.act
    if plan.call:
        if control == "off":
            out["d"] = "control_off"
        elif control == "paused":
            out["d"] = "paused"
        elif plan.hvac_mode == "off":
            out["d"] = "lockout" if decision.lockout else "waiting"
    if any(n.startswith("holding off") for n in plan.notes):
        out["ho"] = 1
    return out


def zone_point(when: datetime, temp: float | None, bands: dict[str, Any], fields: dict[str, Any], head: tuple[str | None, float | None] | None) -> dict[str, Any]:
    p: dict[str, Any] = {"t": int(when.timestamp()), "T": _r(temp), **bands, **fields}
    if head is not None:
        p["hm"], p["hs"] = head[0], _r(head[1])
    return _drop_defaults(p)


def system_point(when: datetime, decision: Decision, control: str) -> dict[str, Any]:
    p = {
        "t": int(when.timestamp()),
        "c": control,
        "m": decision.mode.value,
        "f": 1 if decision.energy.free else 0,
        "en": decision.energy.category,
        "s": decision.soak,
    }
    return _drop_defaults(p) | {"c": control}  # kept even when "off"


class Timeline:
    """The last ``KEEP`` of points, oldest first."""

    def __init__(self) -> None:
        self.system: list[dict[str, Any]] = []
        self.zones: dict[str, list[dict[str, Any]]] = {}

    def add(self, now: datetime, system: dict[str, Any], zones: dict[str, dict[str, Any]]) -> None:
        self.system.append(system)
        for zid, p in zones.items():
            self.zones.setdefault(zid, []).append(p)
        self.prune(now)

    def prune(self, now: datetime) -> None:
        cutoff = int((now - KEEP).timestamp())
        self.system = [p for p in self.system if p["t"] >= cutoff]
        self.zones = {z: [p for p in pts if p["t"] >= cutoff] for z, pts in self.zones.items()}

    @property
    def empty(self) -> bool:
        return not self.system

    def as_dict(self) -> dict[str, Any]:
        return {"system": self.system, "zones": self.zones}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Timeline:
        tl = cls()
        if data:
            tl.system = list(data.get("system") or [])
            tl.zones = {z: list(pts) for z, pts in (data.get("zones") or {}).items()}
        return tl


def _f(v: Any) -> float | None:
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def seed_from_samples(rows: list[dict[str, str]], zone_ids: list[str], settings: ComfortSettings, now: datetime) -> Timeline:
    """Rebuild an approximate timeline from the per-cycle sample CSV, so the cards have history
    straight after an update. The CSV doesn't record nudges, wants, acts or the control status, so
    those are left out and the cards draw what the heads did."""
    tl = Timeline()
    cutoff = now - SEED_FROM
    for row in rows:
        try:
            when = datetime.fromisoformat(row["time"])
        except (KeyError, TypeError, ValueError):
            continue
        if when < cutoff or when > now:
            continue
        energy = row.get("energy") or None
        feed_in = _f(row.get("feed_in_price"))
        free = energy == "curtailed" or (energy == "exporting" and feed_in is not None and feed_in <= 0)
        system = _drop_defaults({"t": int(when.timestamp()), "f": 1 if free else 0, "en": energy})
        occupied = row.get("occupied") == "1"
        arriving = row.get("arriving") == "1"
        zones: dict[str, dict[str, Any]] = {}
        for zid in zone_ids:
            lo, hi = _f(row.get(f"{zid}_band_low")), _f(row.get(f"{zid}_band_high"))
            if lo is None or hi is None:
                continue
            p: dict[str, Any] = {"t": int(when.timestamp()), "T": _r(_f(row.get(f"{zid}_room"))), "b": [lo, hi]}
            if row.get(f"{zid}_economy") == "1":
                widen = settings.away_widen
                p["h"] = [round(lo + widen, 2), round(hi - widen, 2)]
                p["pr"] = "away"
            elif not occupied and arriving:
                p["pr"] = "arriving"
            p["hm"] = row.get(f"{zid}_head_mode") or None
            p["hs"] = _r(_f(row.get(f"{zid}_head_setpoint")))
            zones[zid] = _drop_defaults(p)
        tl.add(now, system, zones)
    return tl
