# AC Optimiser for Home Assistant

One brain for a multi-head split system: a single shared mode for all heads, comfort bands from your schedule helpers, presence-aware setback, temporary nudges, solar/battery/price awareness, and a thermal model of each room that learns from your own history.

> **v0.1 is shadow mode.** It reads your entities, learns, and publishes what it *would* do and why. It never calls a climate service. The "Active control" switch refuses to turn on until the control layer ships.

## What it does

| Problem | How |
| --- | --- |
| Two heads on one outdoor unit can't heat and cool at once | One system mode (heat / cool / dry / off). When rooms disagree, the higher weighted need wins. There is a minimum dwell time and a 15-minute reversal lockout. The other head waits, and the reason sensor says so. |
| Less conditioning when away, but not none | Each zone's schedule band (min/max) is widened by `away_widen` on each side while nobody is home. An "arriving soon" entity, for example `timer.precondition_house`, restores the full band. |
| Use solar that would otherwise be curtailed | Every kWh is priced at its opportunity cost: import price, feed-in forgone, value of stored battery energy, or ~0 when the battery is full and export isn't wanted. On free energy, if the forecast says it will help, it pre-cools or pre-heats toward the useful side of the band. |
| The head's sensor isn't the room | Per head, it learns where the room settles relative to the setpoint (per mode) and sends a compensated setpoint. It also learns how the head's own reading tracks the room, for diagnostics and as a fallback when the room sensor drops out. |
| Pre-heat, pre-cool, hold off, dry | Pre-conditions ahead of a band change, such as a warm 6am wake-up block, using the learned heating or cooling rate. It skips that if the room will drift there by itself. It holds off when a room is only just outside its band and the model says it will recover. Auto-dry runs when humidity is high and no heating or cooling is needed. |
| Get better over time | A grey-box thermal model per room (outdoor, sun, other room, AC heat or cool kW, bias) is fitted online by recursive least squares, with a forgetting factor and physical bounds. |
| Daily schedules with nudges | Uses `schedule` helpers whose blocks carry `min`/`max` data (optionally `target`). Nudges shift a zone ±°C for a set time (3 h by default) via buttons or the `ac_optimiser.nudge` action. |

## Entities

On the "AC Optimiser" device:

- `sensor.ac_optimiser_decision`: a one-line headline. Attributes hold the mode, the reasons, the per-zone plan (temperature, band, target, what each zone wants, proposed mode and setpoint, notes), the energy context, the actual head state, and whether the proposal agrees with it.
- `sensor.ac_optimiser_proposed_mode`: `off` / `heat` / `cool` / `dry`.
- `sensor.ac_optimiser_marginal_energy_price`: $/kWh for the next kWh of AC, plus a category and an explanation.
- Per zone:
  - `…_proposed_setpoint`
  - `…_comfort_target`: band, nudges and next schedule change
  - `…_in_3_h_without_ac`: learned drift prediction, model parameters and fit
  - `…_head_bias` (diagnostic): learned setpoint bias and head-sensor lag/offset
- Buttons: `<zone> warmer`, `<zone> cooler`, `<zone> clear nudges`, `Clear all nudges`.
- `switch.ac_optimiser_active_control`: reserved for v0.2.

Every 5-minute cycle is also appended to `<config>/ac_optimiser/samples-YYYY-MM.csv`, which HA backups include. The recorder keeps only about 10 days, so this is the long-term training and backtest record. Learned parameters are kept in `.storage/ac_optimiser.models`, keyed by climate entity, so they survive removing and re-adding the integration.

## Install (HACS)

1. HACS → ⋮ → Custom repositories → add this repo as an *Integration*.
2. Install **AC Optimiser** and restart Home Assistant.
3. Settings → Devices & services → Add integration → AC Optimiser. Pick the shared entities, then add one zone per head.

`tools/replay.example.json` shows the shape of the replay config; copy it to `data/replay.local.json` (gitignored) with your own entity ids.

## Offline replay / backtest

```bash
python -m venv .venv && .venv/bin/pip install pytest-homeassistant-custom-component  # tests only
HA_URL=http://homeassistant.local:8123 HA_TOKEN_FILE=~/.ha_token DAYS=12 \
  python tools/fetch_history.py data/replay.local.json data/
python -I tools/replay.py data/replay.local.json data/
```

This runs the same engine over your history and prints:
- the proposed mode mix,
- the energy situations,
- heat↔cool reversals compared with what actually happened,
- the learned parameters,
- a 3-hour drift backtest against a "no change" baseline.

The replay uses the actual outdoor temperatures and feed-in prices that followed as its "forecast", so it is optimistic about forecast quality.

## Tests

```bash
.venv/bin/python -m pytest tests -q
```

`tests/core` covers the pure-Python core. `tests/ha` covers the config flow, setup, entities, services and persistence, and checks that no climate service is ever called.

## Roadmap

- **v0.2, control:** actuate behind the master switch, with:
  - rate limits and compressor minimum on/off times;
  - detection of changes made with the remote or app, and backing off for a while after one;
  - handling of other actors, such as Climate React and the night quiet-fan automation.
- **v0.3, planner:** a 24 h forecast and price planner (dynamic programming over both rooms, sharing one mode). It decides when to pre-condition based on cost, not just to meet a schedule.
