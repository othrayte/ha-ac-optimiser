"""How to use free energy: the aim that keeps a room nearest its at-home band for longest.

Free energy is always worth using; the question is which way and how far. Each candidate aim
across the band in force (and doing nothing) is simulated with the room's thermal model over
``HORIZON``: the head runs toward the aim while energy is free, then the usual control holds the
band in force. A candidate costs, in hours of paid running:

* the running the usual control does after the free period;
* while the band in force is wider than the at-home band (away, or a night band), the running it
  would take to bring the room back into the at-home band, averaged over the horizon: someone may
  come home at any time. This is what lets the room dip into the away band, on the side that is
  cheaper to recover from;
* a little for every degree from the middle of the at-home band, so a room is kept less extreme
  when nothing else separates the candidates (food and furniture like that too).

The cheapest wins; the aim from the last cycle is kept unless another is clearly cheaper, so the
head isn't moved for nothing, and the head is only turned the other way if that is cheaper by more.

When energy isn't free, ``plan_price`` looks for a cheaper time to heat or cool: run further now
(pre-cool, pre-heat) or stop sooner (coast), toward an aim inside the band, for the next hour. Each
candidate is costed in dollars against the usual control, with the price outlook (``prices``) for
each step. It is only taken if it still saves ``MARGIN`` when the room drifts warmer or cooler
than the model says, by the model's typical error, and the prices are off by their spread the
way that hurts it most: dearer while it runs and cheaper later, or the other way round.
"""

from __future__ import annotations

from dataclasses import dataclass

from .thermal import ThermalModel
from .types import ComfortBand

AIM_STEP = 0.5  # °C between candidate aims
EDGE = 0.5  # °C: aims stay this far inside the band in force, so the overshoot doesn't start the other mode
REVERSE = 0.25  # hours: turning the head the other way within a free period must save this much more
START = 0.3  # °C past the aim before the head starts (as ``decide`` does)
EXTREME = 0.05  # hours of running per °C the room averages from the middle of the at-home band
KEEP = 0.05  # hours: the last aim stays unless another saves more than this (or 2 %)
MIN_RATE = 0.3  # °C/h: the least a head is taken to move a room by, for the recovery cost
MARGIN = 0.02  # $: what a price move must still save in its worst case
PRICE_KEEP = 0.01  # $: the last price move stays unless another is better by this
FLAT = 0.03  # $/kWh: an outlook varying less than this has nothing to shift toward


@dataclass(slots=True)
class Step:
    hours: float
    outdoor: float
    sun: float
    other: float  # the other rooms' temperature
    band: ComfortBand  # in force (presence as it is now)
    home: ComfortBand  # with someone home
    heated: float = 0.0  # share of the 30 minutes before (from t-60 to t-30 min) the head was heating, before now
    cooled: float = 0.0


@dataclass(slots=True)
class Choice:
    call: str | None  # "heat" | "cool" | None: nothing to do with it
    aim: float | None
    cost: float  # hours of paid running, as above


@dataclass(slots=True)
class _Prepared:
    """What every candidate shares, worked out once: per step, the part of the room's rate that
    doesn't depend on its temperature or the head, and the bands."""

    theta: list[float]
    heat_rate: float
    cool_rate: float
    steps: list[tuple[float, float, float, float, float, float, float, float, float, bool, float, float, int, int]]


def _prepare(model: ThermalModel, steps: list[Step], recover: float) -> _Prepared:
    th = model.theta
    out = []
    for i, st in enumerate(steps):
        rec = min(recover, max(0.0, st.band.high - st.band.low) / 2)
        base = th[0] * st.outdoor + th[1] * st.sun + th[2] * st.other + th[7]
        away = (st.band.low, st.band.high) != (st.home.low, st.home.high)
        # Step j ends (j + 1) steps from now; the "before" window is (t - 60, t - 30] for t the end of step i.
        lo, hi = i - round(1 / st.hours) + 1, i - round(0.5 / st.hours)
        out.append(
            (
                st.hours,
                base,
                st.band.low,
                st.band.high,
                rec,
                st.home.low,
                st.home.high,
                (st.home.low + st.home.high) / 2,
                st.hours / 0.5,
                away,
                st.heated,
                st.cooled,
                max(0, lo),
                max(0, hi + 1),
            )
        )
    return _Prepared(list(th), max(MIN_RATE, model.steady_heat), max(MIN_RATE, -model.steady_cool), out)


def _run(prep: _Prepared, temp: float, free_steps: int, aim: float | None, running: str | None) -> tuple[float, str | None]:
    """(cost, the first mode run while free) for one candidate."""
    k_out, _, k_zone, k_heat, k_cool, k_heated, k_cooled, _ = prep.theta
    k_temp = -(k_out + k_zone)
    mode = running if running in ("heat", "cool") and aim is not None else None
    first = None
    own_h: list[float] = []
    own_c: list[float] = []
    paid = recovery = extreme = total = 0.0
    for i, (hours, base, low, high, rec, home_low, home_high, mid, per, away, heated0, cooled0, lo, hi) in enumerate(prep.steps):
        if i < free_steps:
            if aim is None:
                mode = None
            else:
                if (mode == "cool" and temp <= aim) or (mode == "heat" and temp >= aim):
                    mode = None
                if mode is None:
                    mode = "cool" if temp >= aim + START else "heat" if temp <= aim - START else None
            first = first or mode
        else:
            if (mode == "cool" and temp <= high - rec) or (mode == "heat" and temp >= low + rec):
                mode = None
            if mode is None:
                mode = "cool" if temp > high else "heat" if temp < low else None
            if mode:
                paid += hours
        heating, cooling = float(mode == "heat"), float(mode == "cool")
        # The model's "before" inputs: what ran before now, plus this candidate's own running since.
        heated = min(1.0, heated0 + sum(own_h[lo:hi]) * per)
        cooled = min(1.0, cooled0 + sum(own_c[lo:hi]) * per)
        rate = base + k_temp * temp + k_heat * heating + k_cool * cooling + k_heated * heated + k_cooled * cooled
        temp += rate * hours
        own_h.append(heating)
        own_c.append(cooling)
        if away:
            if temp < home_low:
                recovery += (home_low - temp) / prep.heat_rate * hours
            elif temp > home_high:
                recovery += (temp - home_high) / prep.cool_rate * hours
        extreme += abs(temp - mid) * hours
        total += hours
    if not total:
        return 0.0, first
    return paid + (recovery + EXTREME * extreme) / total, first


def plan_free(
    model: ThermalModel,
    temp: float,
    steps: list[Step],
    free_steps: int,
    *,
    running: str | None = None,
    recover: float = 1.0,
    last_aim: float | None = None,
    last_call: str | None = None,
) -> Choice:
    """The best use of free energy for one room. ``steps``: the horizon, the first ``free_steps`` of
    them free. ``running``: the head's current call, carried into the simulation. ``last_aim``,
    ``last_call``: the aim chosen earlier in this free period, and the way the head was last turned."""
    if not steps:
        return Choice(None, None, 0.0)
    band = steps[0].band
    lowest, highest = band.low + EDGE, band.high - EDGE
    aims: list[float | None] = [None]
    a = lowest
    while a <= highest + 1e-9:
        aims.append(round(a, 2))
        a += AIM_STEP
    if last_aim is not None and lowest <= last_aim <= highest and last_aim not in aims:
        aims.append(last_aim)
    prep = _prepare(model, steps, recover)
    results = {aim: _run(prep, temp, free_steps, aim, running) for aim in aims}

    def cost(aim: float | None) -> float:
        reverses = last_call is not None and results[aim][1] not in (None, last_call)
        return results[aim][0] + (REVERSE if reverses else 0.0)

    best = min(aims, key=lambda x: (cost(x), x is not None and abs(x - temp)))
    if last_aim in results and cost(last_aim) <= cost(best) + max(KEEP, 0.02 * results[best][0]):
        best = last_aim
    cost, first = results[best]
    if best is None or first is None:
        return Choice(None, best, cost)
    return Choice(first, best, cost)


def _sim_price(
    prep: _Prepared, temp: float, act_steps: int, cand: tuple[str, float] | None, running: str | None, overshoot: float, bias: float
) -> list[float]:
    """Hours run in each step for one price candidate, under the usual control (as ``decide``)
    with the candidate's aim on its side for the first ``act_steps``."""
    k_out, _, k_zone, k_heat, k_cool, k_heated, k_cooled, _ = prep.theta
    k_temp = -(k_out + k_zone)
    mode = running if running in ("heat", "cool") else None
    own_h: list[float] = []
    own_c: list[float] = []
    ran = []
    for i, (hours, base, low, high, rec, _hl, _hh, _mid, per, _away, heated0, cooled0, lo, hi) in enumerate(prep.steps):
        heat_start, heat_aim, cool_start, cool_aim = low, low + rec, high, high - rec
        if cand is not None and i < act_steps:
            side, aim = cand
            if side == "cool":
                if aim < cool_aim:
                    cool_start = min(cool_start, aim + START)
                cool_aim = aim
            else:
                if aim > heat_aim:
                    heat_start = max(heat_start, aim - START)
                heat_aim = aim
        if mode == "cool" and temp <= cool_aim - overshoot or mode == "heat" and temp >= heat_aim + overshoot:
            mode = None
        if mode is None:
            mode = "heat" if temp < heat_start else "cool" if temp > cool_start else None
        heating, cooling = float(mode == "heat"), float(mode == "cool")
        heated = min(1.0, heated0 + sum(own_h[lo:hi]) * per)
        cooled = min(1.0, cooled0 + sum(own_c[lo:hi]) * per)
        rate = base + bias + k_temp * temp + k_heat * heating + k_cool * cooling + k_heated * heated + k_cooled * cooled
        temp += rate * hours
        own_h.append(heating)
        own_c.append(cooling)
        ran.append(hours if mode else 0.0)
    return ran


def plan_price(
    model: ThermalModel,
    temp: float,
    steps: list[Step],
    prices: list[tuple[float, float]],
    *,
    kw: float,
    max_act_steps: int = 16,
    running: str | None = None,
    recover: float = 1.0,
    overshoot: float = 0.2,
    last: tuple[str, float] | None = None,
) -> Choice:
    """A cheaper time to heat or cool one room, or nothing. ``prices``: (expected $/kWh, spread) for
    each step. The move lasts while the price stays near the first step's (at most ``max_act_steps``).
    ``Choice.cost`` is the worst-case saving in dollars over the usual control."""
    nothing = Choice(None, None, 0.0)
    if not steps or len(prices) != len(steps) or kw <= 0:
        return nothing
    means = [p for p, _ in prices]
    if max(means) - min(means) < FLAT:
        return nothing
    act_steps = 1
    while act_steps < min(max_act_steps, len(means)) and abs(means[act_steps] - means[0]) < FLAT:
        act_steps += 1
    band = steps[0].band
    aims = []
    a = band.low + EDGE
    while a <= band.high - EDGE + 1e-9:
        aims.append(round(a, 2))
        a += AIM_STEP
    cands: list[tuple[str, float] | None] = [None]
    for a in aims:
        if running != "heat" and (a <= temp + 1.0 or running == "cool"):
            cands.append(("cool", a))
        if running != "cool" and (a >= temp - 1.0 or running == "heat"):
            cands.append(("heat", a))
    if last is not None and last not in cands:
        cands.append(last)
    prep = _prepare(model, steps, recover)
    error = model.rmse
    # Per candidate and model case: (dearer-now sum, cheaper-later sum, cheaper-now sum, dearer-later sum)
    sums: dict[tuple[str, float] | None, list[tuple[float, float]]] = {}
    for cand in cands:
        cases = []
        for bias in (-error, 0.0, error):
            ran = _sim_price(prep, temp, act_steps, cand, running, overshoot, bias)
            up_now = sum(r * (p + sd) for r, (p, sd) in zip(ran[:act_steps], prices[:act_steps]))
            down_now = sum(r * (p - sd) for r, (p, sd) in zip(ran[:act_steps], prices[:act_steps]))
            up_later = sum(r * (p + sd) for r, (p, sd) in zip(ran[act_steps:], prices[act_steps:]))
            down_later = sum(r * (p - sd) for r, (p, sd) in zip(ran[act_steps:], prices[act_steps:]))
            cases.append((kw * (up_now + down_later), kw * (down_now + up_later)))
        sums[cand] = cases
    base = sums[None]

    def worst(cand: tuple[str, float] | None) -> float:
        # The saving with the prices off against it: each model case, both ways round.
        return min(min(b[0] - c[0], b[1] - c[1]) for b, c in zip(base, sums[cand]))

    scored = {c: worst(c) for c in cands if c is not None}
    if not scored:
        return nothing
    top = max(scored.values())
    rec = min(recover, max(0.0, band.high - band.low) / 2)
    usual = {"cool": band.high - rec, "heat": band.low + rec}
    # Of the moves about as good as the best, the one nearest the usual aim: the head isn't moved for pennies.
    near = [c for c in scored if scored[c] >= top - max(PRICE_KEEP, 0.1 * top)]
    best = min(near, key=lambda c: (abs(c[1] - usual[c[0]]), -scored[c]))
    # A move under way stays while it still saves and nothing is clearly better; a new one must clear the margin.
    if last in scored and scored[last] > 0 and scored[last] >= top - max(2 * PRICE_KEEP, 0.25 * top):
        best = last
    if scored[best] < (0.0 if best == last else MARGIN):
        return nothing
    return Choice(best[0], best[1], scored[best])
