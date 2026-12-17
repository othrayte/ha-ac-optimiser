"""Learn how each head's own reading and setpoint relate to the real room.

Two separate things are learned per zone:

* ``SetpointLearner`` - when a head has been holding a setpoint for a while and
  the room has settled, how far is the room from the setpoint? (per mode). The
  head regulates on a sensor we can't see, so this is the number that matters
  for choosing what setpoint to send. It only counts while the head is actually
  holding its setpoint: a head running flat out that can't reach it (a hot
  afternoon) says nothing about the offset, and learning from it runs away (a
  bigger offset sends a lower setpoint, which looks like a bigger offset).

* ``LagModel`` - the controller's temperature reading responds faster than the
  room sensor (it sits in the airflow). We fit an offset plus a first-order lag
  for a handful of candidate time constants and keep the best, per head state.
  This gives a room-temperature estimate when the room sensor drops out, and a
  readable "the head reads 2.3° high while heating" diagnostic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

TAUS_MIN = (0, 10, 20, 40, 80, 160)
BIAS_LIMIT = 4.0
AT_SETPOINT = 1.0  # the head's own reading within this of its setpoint: it is holding it
SETPOINT_VERSION = 2  # stored biases from older versions learned from heads that couldn't keep up
NO_HEAD = -1  # baseline candidate: ignore the head sensor, track the room's own slow average


@dataclass
class SetpointLearner:
    alpha: float = 0.08
    settle: timedelta = timedelta(minutes=45)
    max_drift_per_30min: float = 0.3
    bias: dict[str, float] = field(default_factory=lambda: {"heat": 0.0, "cool": 0.0})
    count: dict[str, int] = field(default_factory=lambda: {"heat": 0, "cool": 0})
    _held_since: datetime | None = None
    _held_key: tuple[str, float] | None = None
    min_running_fraction: float = 0.7
    _history: list[tuple[datetime, float]] = field(default_factory=list)
    _running: list[tuple[datetime, bool]] = field(default_factory=list)

    def observe(
        self,
        when: datetime,
        mode: str | None,
        setpoint: float | None,
        room: float | None,
        running: bool,
        *,
        head_temp: float | None = None,
        limits: tuple[float, float] | None = None,
    ) -> None:
        """``running``: this head appears to be doing work (compressor power above standby).
        ``head_temp``: the head's own reading; ``limits``: its lowest and highest setpoint.

        Only periods where the head is actively regulating are informative. If the room
        is already well past the setpoint the head just idles and the room drifts with the
        weather; if the head can't reach its setpoint (its reading stays well away from it,
        or it is already at its lowest or highest setpoint) it runs flat out. Neither says
        where the head would hold the room.
        """
        cutoff = when - timedelta(minutes=35)
        if room is not None:
            self._history.append((when, room))
            self._history = [h for h in self._history if h[0] >= cutoff]
        self._running.append((when, running))
        self._running = [r for r in self._running if r[0] >= cutoff]
        family = {"heat": "heat", "cool": "cool", "dry": None}.get(mode or "")
        if family is None or setpoint is None or room is None:
            self._held_key = None
            self._held_since = None
            return
        key = (family, setpoint)
        if key != self._held_key:
            self._held_key = key
            self._held_since = when
            return
        if self._held_since is None or when - self._held_since < self.settle:
            return
        # Settled? Room hasn't moved much over the last ~30 min.
        old = [t for t in self._history if t[0] <= when - timedelta(minutes=25)]
        if not old:
            return
        if abs(room - old[0][1]) > self.max_drift_per_30min:
            return
        if sum(r for _, r in self._running) < self.min_running_fraction * len(self._running):
            return
        if head_temp is not None and abs(head_temp - setpoint) > AT_SETPOINT:
            return
        if head_temp is None and limits is not None:  # without its reading, a head at its limit may be flat out
            lowest, highest = limits
            if (family == "cool" and setpoint <= lowest + 0.01) or (family == "heat" and setpoint >= highest - 0.01):
                return
        err = room - setpoint
        self.bias[family] = (1 - self.alpha) * self.bias[family] + self.alpha * err
        self.bias[family] = max(-BIAS_LIMIT, min(BIAS_LIMIT, self.bias[family]))
        self.count[family] += 1

    def command_for(self, family: str, room_target: float) -> float:
        """Setpoint that should make the room settle at ``room_target``."""
        return room_target - self.bias.get(family, 0.0)

    def as_dict(self) -> dict[str, Any]:
        return {"bias": self.bias, "count": self.count, "version": SETPOINT_VERSION}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> SetpointLearner:
        obj = cls()
        if data and data.get("version") == SETPOINT_VERSION:
            obj.bias.update({k: float(v) for k, v in data.get("bias", {}).items()})
            obj.count.update({k: int(v) for k, v in data.get("count", {}).items()})
        return obj


@dataclass
class LagModel:
    alpha: float = 0.02
    filtered: dict[int, float] = field(default_factory=dict)
    offset: dict[str, dict[int, float]] = field(default_factory=dict)
    var: dict[str, dict[int, float]] = field(default_factory=dict)
    count: dict[str, int] = field(default_factory=dict)
    _last: datetime | None = None

    def observe(self, when: datetime, state: str, head_temp: float | None, room: float | None) -> None:
        if head_temp is None:
            self._last = None
            return
        dt_min = 5.0 if self._last is None else max(0.5, (when - self._last).total_seconds() / 60)
        if self._last is None or dt_min > 30:
            self.filtered = {tau: head_temp for tau in TAUS_MIN}
        else:
            for tau in TAUS_MIN:
                if tau == 0:
                    self.filtered[tau] = head_temp
                else:
                    f = self.filtered.get(tau, head_temp)
                    self.filtered[tau] = f + (head_temp - f) * dt_min / (tau + dt_min)
        self._last = when
        if room is None:
            return
        offs = self.offset.setdefault(state, {})
        vars_ = self.var.setdefault(state, {})
        for tau in (*TAUS_MIN, NO_HEAD):
            e = room - (0.0 if tau == NO_HEAD else self.filtered[tau])
            o = offs.get(tau, e)
            offs[tau] = (1 - self.alpha) * o + self.alpha * e
            v = vars_.get(tau, 1.0)
            vars_[tau] = (1 - self.alpha) * v + self.alpha * (e - offs[tau]) ** 2
        self.count[state] = self.count.get(state, 0) + 1

    def best(self, state: str) -> tuple[int, float, float] | None:
        """(tau_minutes, offset, residual_std) for the best-fitting head-sensor lag, if learned."""
        if self.count.get(state, 0) < 50:
            return None
        vars_ = {k: v for k, v in self.var[state].items() if k != NO_HEAD}
        if not vars_:
            return None
        tau = min(vars_, key=vars_.get)
        return tau, self.offset[state][tau], vars_[tau] ** 0.5

    def informative(self, state: str) -> bool:
        """Does the head sensor predict the room clearly better than ignoring it?"""
        b = self.best(state)
        base = self.var.get(state, {}).get(NO_HEAD)
        return b is not None and base is not None and b[2] ** 2 < 0.8 * base

    def estimate_room(self, state: str, max_residual: float = 0.7) -> float | None:
        """Room estimate from the head sensor; only when it has proven useful."""
        b = self.best(state)
        if b is None or b[0] not in self.filtered or b[2] > max_residual or b[1] is None:
            return None
        if b[0] >= max(TAUS_MIN) or not self.informative(state):
            return None  # boundary lag or no better than a constant: not a real fit
        return self.filtered[b[0]] + b[1]

    def as_dict(self) -> dict[str, Any]:
        return {
            "offset": {s: {str(k): v for k, v in d.items()} for s, d in self.offset.items()},
            "var": {s: {str(k): v for k, v in d.items()} for s, d in self.var.items()},
            "count": self.count,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> LagModel:
        obj = cls()
        if data:
            try:
                obj.offset = {s: {int(k): float(v) for k, v in d.items()} for s, d in data.get("offset", {}).items()}
                obj.var = {s: {int(k): float(v) for k, v in d.items()} for s, d in data.get("var", {}).items()}
                obj.count = {s: int(v) for s, v in data.get("count", {}).items()}
            except (TypeError, ValueError):
                return cls()
        return obj
