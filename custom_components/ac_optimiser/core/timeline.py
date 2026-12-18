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
    n       total nudge in °C, as applied (capped like the band)
    m       mode the optimiser commanded (left out when "off")
    hm, hs  the head's reported mode and setpoint
    w       what the zone wants: "heat" | "cool" | "dry"
    g       where it is aiming while it wants something
    e, a    [start_low, start_high] and the act that moved them: "free" | "pre" | "price"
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

from .comfort import MAX_TOTAL_NUDGE, ComfortSettings, active_nudges, comfort_band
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
    shift = max(-MAX_TOTAL_NUDGE, min(MAX_TOTAL_NUDGE, shift))  # as applied to the band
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


Points = tuple[dict[str, Any], dict[str, dict[str, Any]]]  # one cycle: the system point and the zone points


def edges_in_force(p: dict[str, Any]) -> tuple[float, float] | None:
    """Where heating and cooling start at a zone point, as the room card draws its edges: the band
    (schedule, presence and nudge), moved by free energy, pre-conditioning or cheaper power."""
    band = p.get("b")
    if not band:
        return None
    bot, top = float(band[0]), float(band[1])
    e = p.get("e")
    if e:
        pre = p.get("a") == "pre"
        if e[1] < top:
            top = float(e[1])
        if e[0] > bot:
            bot = float(e[0])
        if pre and e[1] > top:  # pre-conditioning moves the far edge out to the next band's
            top = float(e[1])
        if pre and e[0] < bot:
            bot = float(e[0])
    return bot, top


def sample_points(row: dict[str, str], zone_ids: list[str], settings: ComfortSettings) -> Points | None:
    """Approximate points from one row of the per-cycle sample CSV. The CSV doesn't record nudges,
    wants, acts or the control status, so those are left out and the cards draw what the heads did."""
    try:
        when = datetime.fromisoformat(row["time"])
    except (KeyError, TypeError, ValueError):
        return None
    t = int(when.timestamp())
    energy = row.get("energy") or None
    feed_in = _f(row.get("feed_in_price"))
    free = energy == "curtailed" or (energy == "exporting" and feed_in is not None and feed_in <= 0)
    system = _drop_defaults({"t": t, "f": 1 if free else 0, "en": energy})
    occupied = row.get("occupied") == "1"
    arriving = row.get("arriving") == "1"
    zones: dict[str, dict[str, Any]] = {}
    for zid in zone_ids:
        lo, hi = _f(row.get(f"{zid}_band_low")), _f(row.get(f"{zid}_band_high"))
        if lo is None or hi is None:
            continue
        p: dict[str, Any] = {"t": t, "T": _r(_f(row.get(f"{zid}_room"))), "b": [lo, hi]}
        if row.get(f"{zid}_economy") == "1":
            widen = settings.away_widen
            p["h"] = [round(lo + widen, 2), round(hi - widen, 2)]
            p["pr"] = "away"
        elif not occupied and arriving:
            p["pr"] = "arriving"
        p["hm"] = row.get(f"{zid}_head_mode") or None
        p["hs"] = _r(_f(row.get(f"{zid}_head_setpoint")))
        zones[zid] = _drop_defaults(p)
    return system, zones


def seed_from_samples(rows: list[dict[str, str]], zone_ids: list[str], settings: ComfortSettings, now: datetime) -> Timeline:
    """Rebuild an approximate timeline from the sample CSV, so the cards have history straight after an update."""
    tl = Timeline()
    cutoff, end = int((now - SEED_FROM).timestamp()), int(now.timestamp())
    for row in rows:
        pts = sample_points(row, zone_ids, settings)
        if pts and cutoff <= pts[0]["t"] <= end:
            tl.add(now, *pts)
    return tl


def decision_points(attrs: dict[str, Any], settings: ComfortSettings, control: str | None = None) -> Points | None:
    """The points of one recorded Decision sensor state. Newer states carry them in ``card_point``.
    Older states are converted, with the Control status sensor's state at the time if known: they
    have no nudges or acts, and "waiting" stands for a lockout too."""
    stored = attrs.get("card_point")
    if isinstance(stored, dict) and isinstance(stored.get("system"), dict):
        return stored["system"], dict(stored.get("zones") or {})
    try:
        t = int(datetime.fromisoformat(attrs["time"]).timestamp())
    except (KeyError, TypeError, ValueError):
        return None
    if control not in ("active", "paused", "off"):
        control = "off" if attrs.get("shadow_mode") else "active"
    energy = attrs.get("energy") or {}
    system = _drop_defaults(
        {"t": t, "m": attrs.get("mode"), "f": 1 if energy.get("free") else 0, "en": energy.get("category"), "s": attrs.get("soak")}
    ) | {"c": control}
    actual = attrs.get("actual") or {}
    zones: dict[str, dict[str, Any]] = {}
    for zid, z in (attrs.get("zones") or {}).items():
        lo, hi = _f(z.get("band_low")), _f(z.get("band_high"))
        if lo is None or hi is None:
            continue
        want = z.get("wants")
        p: dict[str, Any] = {"t": t, "T": _r(_f(z.get("temperature"))), "b": [lo, hi], "m": z.get("hvac_mode"), "w": want}
        if z.get("economy"):
            widen = settings.away_widen
            p["h"] = [round(lo + widen, 2), round(hi - widen, 2)]
            p["pr"] = "away"
        if want:
            target = _f(z.get("target"))
            p["g"] = None if target is None else round(target, 1)
            if control == "off":
                p["d"] = "control_off"
            elif control == "paused":
                p["d"] = "paused"
            elif p["m"] == "off":
                p["d"] = "waiting"
        if any(str(n).startswith("holding off") for n in z.get("notes") or []):
            p["ho"] = 1
        head = actual.get(zid) or {}
        p["hm"], p["hs"] = head.get("hvac_mode"), _r(_f(head.get("setpoint")))
        zones[zid] = _drop_defaults(p)
    return system, zones
