"""The price outlook: what a kWh is likely to cost later, and how sure that is."""

from __future__ import annotations

from datetime import timedelta

import pytest

from custom_components.ac_optimiser.core.energy import classify
from custom_components.ac_optimiser.core.prices import MIN_CHECKS, PriceOutlook
from custom_components.ac_optimiser.core.types import EnergyReading

from .test_core import at

EXPORTING = EnergyReading(grid_power=-3000, battery_soc=100, feed_in_price=0.06, import_price=0.30)
IMPORTING = EnergyReading(grid_power=2000, battery_soc=10, feed_in_price=0.06, import_price=0.30)


def _learn(outlook: PriceOutlook, days: int = 7) -> None:
    """Exporting every afternoon until 18:00, importing in the evening."""
    for d in range(days):
        for minutes in range(12 * 60, 23 * 60, 5):
            t = at(0, day=1 + d) + timedelta(minutes=minutes)
            reading = EXPORTING if t.hour < 18 else IMPORTING
            outlook.observe(t, classify(reading, t))


def test_now_is_the_current_price_and_later_follows_the_hourly_mix():
    outlook = PriceOutlook()
    _learn(outlook)
    now = at(16)
    ctx = classify(EXPORTING, now)
    assert outlook.expect(now, now, ctx, EXPORTING) == (pytest.approx(0.06), 0.0)
    soon, _ = outlook.expect(now, now + timedelta(minutes=30), ctx, EXPORTING)
    evening, spread = outlook.expect(now, at(20), ctx, EXPORTING)
    assert soon == pytest.approx(0.06, abs=0.01)  # the next hour leans on what is happening now
    assert evening == pytest.approx(0.30, abs=0.01) and spread < 0.08


def test_the_retailer_forecast_prices_each_source():
    outlook = PriceOutlook()
    _learn(outlook)
    now = at(16)
    reading = EnergyReading(grid_power=-3000, battery_soc=100, feed_in_price=0.06, import_price=0.30,
                            import_forecast=[(at(19), 0.55), (at(21), 0.25)])
    ctx = classify(reading, now)
    assert outlook.expect(now, at(20), ctx, reading)[0] == pytest.approx(0.55, abs=0.01)
    assert outlook.expect(now, at(22), ctx, reading)[0] == pytest.approx(0.25, abs=0.01)


def test_a_mixed_hour_has_a_wide_spread():
    outlook = PriceOutlook()
    for d in range(7):  # 18:00 is exporting one day, importing the next
        t = at(18, day=1 + d)
        outlook.observe(t, classify(EXPORTING if d % 2 else IMPORTING, t))
    now = at(12)
    mean, spread = outlook.expect(now, at(18), classify(EXPORTING, now), EXPORTING)
    assert 0.1 < mean < 0.26 and spread > 0.1


def test_the_outlook_measures_its_own_error():
    outlook = PriceOutlook()
    assert outlook.error >= 0.05  # assumed until checked
    for i in range(300):
        t = at(10) + timedelta(minutes=5 * i)
        outlook.note(t, 0.20)  # always expects 20c two hours on...
        outlook.observe(t, classify(IMPORTING, t))  # ...and it is always 30c
    assert outlook.checks >= MIN_CHECKS
    assert outlook.error == pytest.approx(0.10, abs=0.02)
    again = PriceOutlook.from_dict(outlook.as_dict())
    assert again.checks == outlook.checks and again.error == pytest.approx(outlook.error)
    assert again.mix.keys() == outlook.mix.keys()


def test_the_hourly_mix_is_seeded_from_the_sample_log():
    outlook = PriceOutlook()
    rows = [{"time": (at(19, day=1 + d)).isoformat(), "energy": "importing"} for d in range(5)]
    rows.append({"time": "bad", "energy": "importing"})
    assert outlook.seed(rows) == 5
    now = at(12)
    assert outlook.expect(now, at(19), classify(EXPORTING, now), EXPORTING)[0] == pytest.approx(0.30, abs=0.005)
