"""Learned thermal model of one zone (a grey-box model fitted online).

    dT/dt [°C/h] = k_out        * (T_outdoor - T)
                 + k_sun        * sun              (0..1 proxy, see solar.py)
                 + k_zone       * (T_other_zone - T)
                 + k_heat       * heating          (share of the window this head was heating, 0..1)
                 + k_cool       * cooling          (the same for cooling and drying; negative)
                 + k_heat_after * heated before    (share of the 30 min before the window it was heating)
                 + k_cool_after * cooled before
                 + bias                            (internal gains, sensor offsets)

The heads are counted as running or not, not by their share of the AC's power: the outdoor unit
adjusts its power to the load, so the cooling a head does barely changes with the power it is
given, and splitting the power between two running heads made the small head look huge. The
"before" terms are the air against the room's fabric: when a head starts, the air cools fast and
then the warm walls slow it; when it stops, the room rebounds (``k_cool_after`` > 0). A head that
keeps running cools at ``k_cool + k_cool_after``.

Parameters are fitted by recursive least squares with a forgetting factor, so the model keeps
adapting to the season, and are clamped to physically plausible ranges so a bad patch of data
can't produce nonsense.

The model is trusted ("confident") once it clearly beats predicting no change: over its recent
samples, with the AC off and (once there are enough of them) while running, its error is under
``SKILL`` of the error of assuming the temperature stays put, or small anyway.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

FEATURES = ("k_out", "k_sun", "k_zone", "k_heat", "k_cool", "k_heat_after", "k_cool_after", "bias")
N = len(FEATURES)
DEFAULT_THETA = (0.12, 0.4, 0.15, 2.5, -3.5, -1.0, 1.5, 0.0)
BOUNDS = ((0.0, 2.0), (-1.0, 4.0), (0.0, 2.0), (0.0, 10.0), (-10.0, 0.0), (-6.0, 1.0), (-1.0, 6.0), (-1.5, 1.5))
INITIAL_P = (0.05, 0.5, 0.05, 2.0, 2.0, 2.0, 2.0, 0.2)

MIN_SAMPLES = 48  # a day of 30-minute samples before it can be trusted
SKILL = 0.7  # error under this share of the no-change error
GOOD_ENOUGH = 0.3  # °C/h: or under this anyway (a room that barely moves makes no change hard to beat)
SKILL_KEEP = 96  # recent samples per AC state the test looks at
MIN_OFF, MIN_RUNNING = 24, 12


@dataclass(slots=True)
class Observation:
    time: datetime
    room: float
    outdoor: float
    sun: float
    other: float
    heating: float  # 1 while this head is heating, else 0
    cooling: float  # 1 while this head is cooling or drying, else 0


def features(
    room: float, outdoor: float, sun: float, other: float, heating: float = 0.0, cooling: float = 0.0, heated: float = 0.0, cooled: float = 0.0
) -> list[float]:
    """The model's inputs. ``heated``/``cooled``: the share of the 30 minutes before that it was running."""
    return [outdoor - room, sun, other - room, heating, cooling, heated, cooled, 1.0]


@dataclass
class ThermalModel:
    theta: list[float] = field(default_factory=lambda: list(DEFAULT_THETA))
    p: list[list[float]] = field(default_factory=lambda: [[INITIAL_P[i] if i == j else 0.0 for j in range(N)] for i in range(N)])
    forgetting: float = 0.998  # with 30-min samples ~ 10 days of memory
    samples: int = 0
    mse: float = 1.0  # EWMA of squared one-step error (°C/h)^2
    trusted: bool = False  # set by the learner from its recent samples (see ``ThermalLearner.check``)

    # -- learning -----------------------------------------------------------
    def predict_rate(self, x: list[float]) -> float:
        return sum(t * xi for t, xi in zip(self.theta, x))

    def rate(
        self, room: float, outdoor: float, sun: float, other: float, heating: float = 0.0, cooling: float = 0.0, heated: float = 0.0, cooled: float = 0.0
    ) -> float:
        return self.predict_rate(features(room, outdoor, sun, other, heating, cooling, heated, cooled))

    def update(self, x: list[float], y: float) -> float:
        """One RLS step. Returns the prior prediction error."""
        n = len(self.theta)
        err = y - self.predict_rate(x)
        px = [sum(self.p[i][j] * x[j] for j in range(n)) for i in range(n)]
        denom = self.forgetting + sum(x[i] * px[i] for i in range(n))
        if denom <= 1e-9:
            return err
        k = [v / denom for v in px]
        # Robustness: shrink the step for outliers (Huber-style).
        scale = 1.0
        sigma = math.sqrt(max(self.mse, 0.01))
        if abs(err) > 3 * sigma and self.samples > 50:
            scale = 3 * sigma / abs(err)
        for i in range(n):
            self.theta[i] += k[i] * err * scale
        for i in range(n):
            for j in range(n):
                self.p[i][j] = (self.p[i][j] - k[i] * px[j]) / self.forgetting
        # Keep P symmetric and bounded so the model can't blow up during long idle periods.
        for i in range(n):
            for j in range(i + 1, n):
                avg = (self.p[i][j] + self.p[j][i]) / 2
                self.p[i][j] = self.p[j][i] = avg
            self.p[i][i] = min(max(self.p[i][i], 1e-6), INITIAL_P[i] * 20)
        for i, (lo, hi) in enumerate(BOUNDS):
            self.theta[i] = min(hi, max(lo, self.theta[i]))
        self.samples += 1
        self.mse = 0.97 * self.mse + 0.03 * err * err
        return err

    # -- prediction ---------------------------------------------------------
    def simulate(self, start_temp: float, steps: list[tuple[float, ...]]) -> list[float]:
        """Integrate forward. Each step: (dt_hours, outdoor, sun, other, heating, cooling, heated, cooled)."""
        temp = start_temp
        out = []
        for dt_h, *inputs in steps:
            temp += self.rate(temp, *inputs) * dt_h
            out.append(temp)
        return out

    @property
    def steady_heat(self) -> float:
        """°C/h a head that keeps heating adds (on top of the room's own drift)."""
        return self.theta[3] + self.theta[5]

    @property
    def steady_cool(self) -> float:
        """°C/h a head that keeps cooling adds (negative)."""
        return self.theta[4] + self.theta[6]

    @property
    def rmse(self) -> float:
        return math.sqrt(self.mse)

    @property
    def confident(self) -> bool:
        return self.trusted

    def as_dict(self) -> dict[str, Any]:
        return {"theta": self.theta, "p": self.p, "samples": self.samples, "mse": self.mse, "forgetting": self.forgetting}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None, typical_kw: float = 1.0) -> ThermalModel:
        """``typical_kw``: for a model stored before heads were counted as running (6 parameters, the
        heating and cooling per kW): its room terms are kept, and it learns again from the start."""
        model = cls()
        if not data:
            return model
        try:
            theta = [float(v) for v in data["theta"]]
            p = [[float(v) for v in row] for row in data["p"]]
            if len(theta) == N and len(p) == N and all(len(r) == N for r in p):
                model.theta, model.p = theta, p
                model.samples = int(data.get("samples", 0))
                model.mse = float(data.get("mse", 1.0))
            elif len(theta) == 6:
                k_out, k_sun, k_zone, k_heat, k_cool, bias = theta
                old = [k_out, k_sun, k_zone, k_heat * typical_kw, k_cool * typical_kw, DEFAULT_THETA[5], DEFAULT_THETA[6], bias]
                model.theta = [min(hi, max(lo, v)) for v, (lo, hi) in zip(old, BOUNDS)]
            model.forgetting = float(data.get("forgetting", model.forgetting))
        except (KeyError, TypeError, ValueError):
            return cls()
        return model

    def describe(self) -> dict[str, float]:
        return {name: round(v, 4) for name, v in zip(FEATURES, self.theta)}


def _rms(values: list[float]) -> float:
    return math.sqrt(sum(v * v for v in values) / len(values))


@dataclass
class ThermalLearner:
    """Turns irregular observations into fixed-window training samples."""

    model: ThermalModel = field(default_factory=ThermalModel)
    window: timedelta = timedelta(minutes=30)
    max_gap: timedelta = timedelta(minutes=12)
    _buffer: list[Observation] = field(default_factory=list)
    _last: tuple[datetime, float, float] | None = None  # the last window: (its end, share heating, share cooling)
    # Recent training samples as [predicted °C/h, actual °C/h, "off"|"heat"|"cool"], for the model report
    # and the confidence test.
    recent: list[list[Any]] = field(default_factory=list)
    keep_recent: int = 400

    def observe(self, obs: Observation | None) -> float | None:
        """Add an observation (None = invalid/unusable instant). Returns error if a sample was learned."""
        if obs is None:
            self._buffer.clear()
            return None
        if self._buffer and obs.time - self._buffer[-1].time > self.max_gap:
            self._buffer.clear()
        self._buffer.append(obs)
        span = obs.time - self._buffer[0].time
        if span < self.window:
            return None
        buf = self._buffer
        hours = span.total_seconds() / 3600
        avg = {key: sum(getattr(o, key) for o in buf) / len(buf) for key in ("room", "outdoor", "sun", "other", "heating", "cooling")}
        before = self._last if self._last and self._last[0] == buf[0].time else None
        self._last = (obs.time, avg["heating"], avg["cooling"])
        self._buffer = [obs]
        if before is None:
            return None  # what ran before this window isn't known (just started, or after a gap)
        y = (buf[-1].room - buf[0].room) / hours
        x = features(avg["room"], avg["outdoor"], avg["sun"], avg["other"], avg["heating"], avg["cooling"], before[1], before[2])
        err = self.model.update(x, y)
        mode = "heat" if avg["heating"] > 0.05 else "cool" if avg["cooling"] > 0.05 else "off"
        self.recent = [*self.recent[-(self.keep_recent - 1) :], [round(y - err, 3), round(y, 3), mode]]
        self.check()
        return err

    def skill(self, running: bool) -> tuple[float, float, int] | None:
        """(model error, no-change error, samples) over the recent samples with the AC off or running."""
        rows = [r for r in self.recent if (r[2] != "off") == running][-SKILL_KEEP:]
        if not rows:
            return None
        return _rms([r[1] - r[0] for r in rows]), _rms([r[1] for r in rows]), len(rows)

    def check(self) -> bool:
        """Decide whether the model can be trusted (``model.confident``), from the recent samples."""

        def passes(s: tuple[float, float, int] | None, needed: int) -> bool | None:
            if s is None or s[2] < needed:
                return None
            return s[0] < SKILL * s[1] or s[0] < GOOD_ENOUGH

        off, running = passes(self.skill(False), MIN_OFF), passes(self.skill(True), MIN_RUNNING)
        self.model.trusted = self.model.samples >= MIN_SAMPLES and off is True and running is not False
        return self.model.trusted
