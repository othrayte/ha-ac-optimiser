"""Learned thermal model of one zone (a grey-box RC model fitted online).

    dT/dt [°C/h] = k_out   * (T_outdoor - T)
                 + k_sun   * sun            (0..1 proxy, see solar.py)
                 + k_zone  * (T_other_zone - T)
                 + k_heat  * heat_kW        (electrical kW attributed to this head)
                 + k_cool  * cool_kW        (negative coefficient)
                 + bias                     (internal gains, sensor offsets)

Parameters are fitted by recursive least squares with a forgetting factor, so
the model keeps adapting to the season, and are clamped to physically
plausible ranges so a bad patch of data can't produce nonsense.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

FEATURES = ("k_out", "k_sun", "k_zone", "k_heat", "k_cool", "bias")
DEFAULT_THETA = (0.12, 0.4, 0.15, 1.2, -1.2, 0.0)
BOUNDS = ((0.0, 2.0), (-1.0, 4.0), (0.0, 2.0), (0.0, 8.0), (-8.0, 0.0), (-1.5, 1.5))
INITIAL_P = (0.05, 0.5, 0.05, 2.0, 2.0, 0.2)


@dataclass(slots=True)
class Observation:
    time: datetime
    room: float
    outdoor: float
    sun: float
    other: float
    heat_kw: float
    cool_kw: float


@dataclass
class ThermalModel:
    theta: list[float] = field(default_factory=lambda: list(DEFAULT_THETA))
    p: list[list[float]] = field(default_factory=lambda: [[INITIAL_P[i] if i == j else 0.0 for j in range(6)] for i in range(6)])
    forgetting: float = 0.998  # with 30-min samples ~ 10 days of memory
    samples: int = 0
    mse: float = 1.0  # EWMA of squared one-step error (°C/h)^2

    # -- learning -----------------------------------------------------------
    @staticmethod
    def features(o_avg: dict[str, float]) -> list[float]:
        return [
            o_avg["outdoor"] - o_avg["room"],
            o_avg["sun"],
            o_avg["other"] - o_avg["room"],
            o_avg["heat_kw"],
            o_avg["cool_kw"],
            1.0,
        ]

    def predict_rate(self, x: list[float]) -> float:
        return sum(t * xi for t, xi in zip(self.theta, x))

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
    def simulate(
        self,
        start_temp: float,
        steps: list[tuple[float, float, float, float, float, float]],
    ) -> list[float]:
        """Integrate forward. Each step: (dt_hours, outdoor, sun, other, heat_kw, cool_kw)."""
        temp = start_temp
        out = []
        for dt_h, outdoor, sun, other, heat_kw, cool_kw in steps:
            rate = self.predict_rate([outdoor - temp, sun, other - temp, heat_kw, cool_kw, 1.0])
            temp += rate * dt_h
            out.append(temp)
        return out

    @property
    def rmse(self) -> float:
        return math.sqrt(self.mse)

    @property
    def confident(self) -> bool:
        return self.samples >= 150 and self.rmse < 0.8

    def as_dict(self) -> dict[str, Any]:
        return {"theta": self.theta, "p": self.p, "samples": self.samples, "mse": self.mse, "forgetting": self.forgetting}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ThermalModel:
        model = cls()
        if not data:
            return model
        try:
            theta = [float(v) for v in data["theta"]]
            p = [[float(v) for v in row] for row in data["p"]]
            if len(theta) == 6 and len(p) == 6 and all(len(r) == 6 for r in p):
                model.theta, model.p = theta, p
            model.samples = int(data.get("samples", 0))
            model.mse = float(data.get("mse", 1.0))
            model.forgetting = float(data.get("forgetting", model.forgetting))
        except (KeyError, TypeError, ValueError):
            return cls()
        return model

    def describe(self) -> dict[str, float]:
        return {name: round(v, 4) for name, v in zip(FEATURES, self.theta)}


@dataclass
class ThermalLearner:
    """Turns irregular observations into fixed-window training samples."""

    model: ThermalModel = field(default_factory=ThermalModel)
    window: timedelta = timedelta(minutes=30)
    max_gap: timedelta = timedelta(minutes=12)
    _buffer: list[Observation] = field(default_factory=list)
    # Recent training samples as [predicted °C/h, actual °C/h, "off"|"heat"|"cool"], for the model report.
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
        avg = {
            key: sum(getattr(o, key) for o in buf) / len(buf)
            for key in ("room", "outdoor", "sun", "other", "heat_kw", "cool_kw")
        }
        y = (buf[-1].room - buf[0].room) / hours
        err = self.model.update(ThermalModel.features(avg), y)
        mode = "heat" if avg["heat_kw"] > 0.05 else "cool" if avg["cool_kw"] > 0.05 else "off"
        self.recent = [*self.recent[-(self.keep_recent - 1) :], [round(y - err, 3), round(y, 3), mode]]
        self._buffer = [obs]
        return err
