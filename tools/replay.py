"""Replay exported HA history through the optimiser core, offline.

Usage:
    python tools/replay.py data/replay.local.json data/ [out.csv]

Runs the exact same Engine the integration runs, every 5 minutes of history,
and prints a summary: what it would have done, how that compares with what the
AC actually did, what it learned, and how well the learned thermal model
predicts the room temperature 3 hours ahead with the AC off.

Caveats (printed in the summary too):
* weather forecasts aren't in recorder history, so the replay uses the *actual*
  outdoor temperature that followed as a perfect forecast;
* the feed-in forecast likewise uses the actual feed-in prices that followed.
"""

from __future__ import annotations

import bisect
import csv
import json
import os
import statistics
import sys
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "custom_components", "ac_optimiser"))

from core.engine import Engine, EngineSettings
from core.types import EnergyReading, HeadState, Snapshot, WeatherPoint, ZoneReading

BAD = ("unavailable", "unknown", "", None)


class History:
    def __init__(self, data_dir: str) -> None:
        self.series: dict[str, tuple[list[datetime], list[tuple[str, dict]]]] = {}
        for name in ("attrs.json", "plain.json"):
            path = os.path.join(data_dir, name)
            if not os.path.exists(path):
                continue
            with open(path) as f:
                series = json.load(f)
            for ser in series:
                if not ser:
                    continue
                eid = ser[0]["entity_id"]
                times, vals = [], []
                for x in ser:
                    t = datetime.fromisoformat(x.get("last_changed") or x.get("lu") or x.get("last_updated"))
                    times.append(t)
                    vals.append((x["state"], x.get("attributes") or {}))
                if eid in self.series:  # merge
                    old_t, old_v = self.series[eid]
                    pairs = sorted(zip(old_t + times, old_v + vals), key=lambda p: p[0])
                    times, vals = [p[0] for p in pairs], [p[1] for p in pairs]
                self.series[eid] = (times, vals)

    def at(self, eid: str | None, t: datetime) -> tuple[str, dict] | None:
        if not eid or eid not in self.series:
            return None
        times, vals = self.series[eid]
        i = bisect.bisect_right(times, t) - 1
        return vals[i] if i >= 0 else None

    def num(self, eid: str | None, t: datetime, scale: float = 1.0) -> float | None:
        v = self.at(eid, t)
        if v is None or v[0] in BAD:
            return None
        try:
            return float(v[0]) * scale
        except ValueError:
            return None

    def attr(self, eid: str | None, t: datetime, key: str) -> float | None:
        v = self.at(eid, t)
        if v is None or v[0] in BAD:
            return None
        try:
            return float(v[1].get(key))
        except (TypeError, ValueError):
            return None

    def span(self) -> tuple[datetime, datetime]:
        starts = [s[0][0] for s in self.series.values() if s[0]]
        ends = [s[0][-1] for s in self.series.values() if s[0]]
        return max(starts), max(ends)


def scale_for(cfg: dict, eid: str | None) -> float:
    return 1000.0 if cfg.get("units", {}).get(eid) == "kW" else 1.0


def build_snapshot(h: History, cfg: dict, t: datetime) -> tuple[Snapshot, float | None]:
    zones = []
    for z in cfg["zones"]:
        c = h.at(z["climate"], t)
        if c is None or c[0] in BAD:
            head = HeadState(None, None, None, available=False)
        else:
            a = c[1]

            def f(k: str, a: dict = a) -> float | None:
                try:
                    return float(a[k]) if a.get(k) is not None else None
                except (TypeError, ValueError):
                    return None

            # min/max/step are not stored by the recorder for climate entities; take them from the config.
            head = HeadState(c[0], f("temperature"), f("current_temperature"), f("current_humidity") or None, a.get("fan_mode"),
                             f("min_temp") or cfg.get("head_min", 16), f("max_temp") or cfg.get("head_max", 30),
                             f("target_temp_step") or cfg.get("head_step", 1))
        zones.append(ZoneReading(z["zone_id"], h.num(z.get("room_temp"), t), h.num(z.get("room_humidity"), t), head))

    outdoor = h.num(cfg.get("outdoor_temp"), t)
    if outdoor is None:
        outdoor = h.attr(cfg.get("weather"), t, "temperature")
    cloud = h.attr(cfg.get("weather"), t, "cloud_coverage")
    hum = h.attr(cfg.get("weather"), t, "humidity")

    # "Perfect" forecasts from what actually happened next.
    forecast = []
    fit_fc = []
    for k in range(1, 13):
        tt = t + timedelta(hours=k)
        o = h.num(cfg.get("outdoor_temp"), tt) or h.attr(cfg.get("weather"), tt, "temperature")
        if o is not None:
            forecast.append(WeatherPoint(tt, o, None, h.attr(cfg.get("weather"), tt, "cloud_coverage")))
        p = h.num(cfg.get("feed_in_price"), tt)
        if p is not None:
            fit_fc.append((tt, p))

    pres = h.at(cfg["presence"][0], t) if cfg.get("presence") else None
    occupied = any((h.at(e, t) or ("", {}))[0] == "home" for e in cfg.get("presence", [])) if pres else True
    arriving = (h.at(cfg.get("arriving"), t) or ("", {}))[0] == "active"

    charge = h.num(cfg.get("battery_charge_power"), t, scale_for(cfg, cfg.get("battery_charge_power")))
    discharge = h.num(cfg.get("battery_discharge_power"), t, scale_for(cfg, cfg.get("battery_discharge_power")))
    energy = EnergyReading(
        grid_power=h.num(cfg.get("grid_power"), t, scale_for(cfg, cfg.get("grid_power"))),
        pv_power=h.num(cfg.get("pv_power"), t, scale_for(cfg, cfg.get("pv_power"))),
        battery_soc=h.num(cfg.get("battery_soc"), t),
        battery_power=None if charge is None and discharge is None else (charge or 0) - (discharge or 0),
        ac_power=h.num(cfg.get("ac_power"), t, scale_for(cfg, cfg.get("ac_power"))),
        import_price=h.num(cfg.get("import_price"), t),
        feed_in_price=h.num(cfg.get("feed_in_price"), t),
        feed_in_forecast=fit_fc,
    )
    return Snapshot(t, zones, outdoor, hum, occupied, arriving, energy, forecast), cloud


def family(mode: str | None) -> str:
    return {"heat": "heat", "cool": "cool", "dry": "cool"}.get(mode or "", "off")


def reversals(seq: list[str]) -> int:
    last = None
    n = 0
    for f in seq:
        if f == "off":
            continue
        if last is not None and f != last:
            n += 1
        last = f
    return n


def main() -> None:
    with open(sys.argv[1]) as f:
        cfg = json.load(f)
    data_dir = sys.argv[2]
    out_path = sys.argv[3] if len(sys.argv) > 3 else os.path.join(data_dir, "replay.csv")
    tz = ZoneInfo(cfg.get("timezone", "UTC"))
    h = History(data_dir)
    schedules_path = os.path.join(data_dir, "schedules.json")
    schedules_raw = {}
    if os.path.exists(schedules_path):
        with open(schedules_path) as f:
            schedules_raw = json.load(f)
    schedules = {z["zone_id"]: schedules_raw.get(z.get("schedule")) for z in cfg["zones"]}

    eng = Engine([z["zone_id"] for z in cfg["zones"]], EngineSettings(latitude=cfg["latitude"], longitude=cfg["longitude"]))
    start, end = h.span()
    t = start.astimezone(tz).replace(second=0, microsecond=0)
    t += timedelta(minutes=(5 - t.minute % 5) % 5)
    end = end.astimezone(tz)

    rows = []
    drift_checks: dict[str, list[tuple[float, float, float]]] = {z["zone_id"]: [] for z in cfg["zones"]}
    pending: list[tuple[datetime, str, float, float]] = []  # (due, zone, predicted, start temp)
    zone_ids = [z["zone_id"] for z in cfg["zones"]]
    actual_fams: dict[str, list[str]] = {z: [] for z in zone_ids}
    proposed_fams: list[str] = []
    energy_counts: Counter[str] = Counter()
    mode_counts: Counter[str] = Counter()
    agree = Counter()
    headlines: Counter[str] = Counter()
    twin_by_hour: dict[str, Counter[int]] = {z: Counter() for z in zone_ids}

    while t <= end:
        snap, cloud = build_snapshot(h, cfg, t)
        res = eng.step(snap, schedules, cloud)
        d = res.decision
        row = dict(res.sample)
        row["headline"] = d.headline
        rows.append(row)
        energy_counts[d.energy.category] += 1
        if eng.twin.temps:
            for z, kw in eng.twin.kw.items():
                twin_by_hour[z][t.hour] += kw * 5 / 60
        mode_counts[d.mode.value] += 1
        proposed_fams.append(d.mode.family)
        headlines[d.headline.split(" ")[0]] += 1
        for z in snap.zones:
            actual_fams[z.zone_id].append(family(z.head.hvac_mode))
            p = d.zones[z.zone_id]
            agree[(z.zone_id, family(z.head.hvac_mode) == family(p.hvac_mode))] += 1
            model = eng.models[z.zone_id].thermal.model
            traj = res.drift.get(z.zone_id) or []
            if model.confident and traj and z.room_temp is not None:
                pending.append((t + timedelta(hours=3), z.zone_id, traj[-1][1], z.room_temp))
        # Resolve drift checks whose horizon has passed, only if both heads stayed off throughout.
        still = []
        for due, zid, pred, t0 in pending:
            if due > t:
                still.append((due, zid, pred, t0))
                continue
            window_start = due - timedelta(hours=3)
            heads_off = all(
                family((h.at(z["climate"], window_start + timedelta(minutes=m)) or ("off", {}))[0]) == "off"
                or (h.num(cfg.get("ac_power"), window_start + timedelta(minutes=m)) or 0) < 60
                for z in cfg["zones"]
                for m in range(0, 181, 15)
            )
            actual = h.num(next(z for z in cfg["zones"] if z["zone_id"] == zid)["room_temp"], due)
            if heads_off and actual is not None:
                drift_checks[zid].append((pred, actual, t0))
        pending = still
        t += timedelta(minutes=5)

    with open(out_path, "w", newline="") as fh:
        keys = list(dict.fromkeys(k for r in rows for k in r))
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)

    n = len(rows)
    print(f"Replayed {n} cycles ({n * 5 / 60 / 24:.1f} days) from {rows[0]['time'][:16]} to {rows[-1]['time'][:16]}")
    print("Caveat: forecasts in replay are the actual outdoor temps / feed-in prices that followed (perfect foresight).\n")
    print("Proposed system mode share:", {k: f"{v / n:.0%}" for k, v in mode_counts.most_common()})
    print("Energy situation share:   ", {k: f"{v / n:.0%}" for k, v in energy_counts.most_common()})
    print("Headline kinds:           ", dict(headlines.most_common()))
    print()
    print("Heat<->cool reversals (ignoring off periods):")
    for z in zone_ids:
        print(f"  actual {z:12s}: {reversals(actual_fams[z])}")
    print(f"  proposed system   : {reversals(proposed_fams)}")
    both_active_conflict = sum(
        1 for i in range(n) if {actual_fams[z][i] for z in zone_ids} >= {"heat", "cool"}
    )
    print(f"  cycles where the heads were actually in opposite modes: {both_active_conflict} ({both_active_conflict * 5 / 60:.1f} h)")
    print()
    for z in zone_ids:
        a, b = agree[(z, True)], agree[(z, False)]
        print(f"Agreement with actual mode family, {z}: {a / (a + b):.0%}")
    print()
    for z in zone_ids:
        m = eng.models[z]
        tm = m.thermal.model
        print(f"[{z}] thermal model: samples={tm.samples} one-step rmse={tm.rmse:.2f} °C/h confident={tm.confident}")
        print(f"    params: {tm.describe()}")
        bias = {k: round(v, 2) for k, v in m.setpoint.bias.items()}
        print(f"    setpoint bias (room - setpoint once settled): {bias} samples={m.setpoint.count}")
        for st in ("idle", "heat", "cool"):
            b = m.lag.best(st)
            if b:
                base = m.lag.var[st].get(-1, float("nan")) ** 0.5
                print(
                    f"    head sensor ({st}): room = head lagged {b[0]} min {b[1]:+.2f}° (resid {b[2]:.2f}° vs {base:.2f}° ignoring head; "
                    f"informative={m.lag.informative(st)}, usable={m.lag.estimate_room(st) is not None}, n={m.lag.count[st]})"
                )
        checks = drift_checks[z]
        if checks:
            mae = statistics.mean(abs(p - a) for p, a, _ in checks)
            base = statistics.mean(abs(t0 - a) for _, a, t0 in checks)
            print(f"    3h drift backtest (AC off): n={len(checks)} MAE={mae:.2f}° vs 'no change' baseline {base:.2f}°")
        else:
            print("    3h drift backtest: model not yet confident or no AC-off windows")
    sv = eng.savings.total
    print(f"\nPotential savings if the optimiser had been in control (digital twin; covers {sv.hours:.0f} h where the model was confident):")
    print(f"  AC energy: actual {sv.actual_kwh:.1f} kWh vs optimiser {sv.proposed_kwh:.1f} kWh -> potential saving {sv.energy_saved:.1f} kWh")
    print(f"  AC cost at marginal price: actual ${sv.actual_cost:.2f} vs optimiser ${sv.proposed_cost:.2f} -> potential saving ${sv.money_saved:.2f}")
    print(f"  Comfort (°C·h outside band, all rooms): actual {sv.actual_discomfort:.1f} vs optimiser {sv.proposed_discomfort:.1f}")
    for day in sorted(eng.savings.daily)[-12:]:
        d = eng.savings.daily[day]
        print(f"    {day}: actual {d.actual_kwh:5.2f} kWh ${d.actual_cost:5.2f} out {d.actual_discomfort:5.1f}°h | "
              f"optimiser {d.proposed_kwh:5.2f} kWh ${d.proposed_cost:5.2f} out {d.proposed_discomfort:5.1f}°h")
    print("  Where the twin's energy goes (kWh by zone and local hour):")
    for z in zone_ids:
        by = twin_by_hour[z]
        top = ", ".join(f"{h:02d}h {v:.1f}" for h, v in sorted(by.items(), key=lambda kv: -kv[1])[:6])
        print(f"    {z}: total {sum(by.values()):.1f} kWh; top hours: {top}")
    for z in zone_ids:
        p = eng.predictions[z]
        if p.count:
            print(
                f"  [{z}] 1 h prediction check (AC off, all {p.count} resolved): MAE {p.abs_sum / p.count:.2f}° "
                f"vs 'no change' {p.baseline_abs_sum / p.count:.2f}°"
            )
    print(f"\nPer-cycle output written to {out_path}")


if __name__ == "__main__":
    main()
