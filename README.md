# AC Optimiser for Home Assistant

One brain for a multi-head split system: a single shared mode for all heads, comfort bands from your schedule helpers, presence-aware setback, temporary nudges, solar/battery/price awareness, and a thermal model of each room that learns from your own history.

> **It starts in observe-only mode.** It reads your entities, learns, and publishes what it *would* do and why, without touching the AC. Turn on **Active control** to let it run the heads (see [Active control](#active-control)).

## What it does

| Problem | How |
| --- | --- |
| Two heads on one outdoor unit can't heat and cool at once | One system mode (heat / cool / dry / off). When rooms disagree, the higher weighted need wins. There is a minimum dwell time and a 5-minute reversal lockout. The other head waits, and the reason sensor says so. |
| Less conditioning when away, but not none | Each zone's schedule band (min/max) is widened by `away_widen` on each side while nobody is home. An "arriving soon" entity, for example `timer.precondition_house`, restores the full band. |
| Use solar that would otherwise be curtailed | Every kWh is priced at its opportunity cost: import price, feed-in forgone, value of stored battery energy, or ~0 when the battery is full and export isn't wanted. Free energy is always used; the question is which way and how far. Once a room's thermal model is confident, the optimiser tries every aim across the band in force, and doing nothing. It simulates the next 24 hours of each (weather, sun and schedule), and picks the one that keeps the room nearest its at-home band for longest. While away it may take the room into the away band, on the side that is cheaper to recover from if someone comes home: below the home band before a hot evening, above it before a cold night. With someone home it stays inside the band. Until the model is confident, simpler rules apply: cool a room warmer than the home band's cooling aim, heat one colder than its heating aim, otherwise pre-cool or pre-heat when the forecast says it will help. |
| Power costs more at some times than others | When energy isn't free, the optimiser looks for a cheaper time to heat or cool: run further now while power is cheap (pre-cool, pre-heat), or stop sooner while it is dear. Each option is simulated over the next 24 hours and costed with a price outlook: the retailer's import and feed-in forecasts, weighted by how often the house imports, exports or runs on the battery at each hour (learned, and started from the sample log). A move is only made if it still saves at least 2c when the room drifts warmer or cooler than the model says, by the model's typical error, and the prices are off by their spread the way that hurts it most. It stays inside the band in force, and assumes presence stays as it is, so it doesn't pre-cool for an arrival it can't see coming. Turn it off with the *price shift* option. |
| The head's sensor isn't the room | Per head, it learns where the room settles relative to the setpoint (per mode) and sends a compensated setpoint. It also learns how the head's own reading tracks the room, for diagnostics and as a fallback when the room sensor drops out. |
| Pre-heat, pre-cool, hold off, dry | Pre-conditions ahead of a band change, such as a warm 6am wake-up block, using the learned heating or cooling rate. It skips that if the room will drift there by itself. Once pre-conditioning starts, it carries on until the band change, with heating or cooling starting at the next block's edge. When the room would need the AC again within 45 minutes, the head stays on at its aim and holds the room itself, instead of stopping and starting again. It holds off when a room is only just outside its band and the model says it will recover. Auto-dry runs when humidity is high and no heating or cooling is needed. |
| Get better over time | A grey-box thermal model per room (outdoor, sun, other room, whether the head is heating or cooling now and in the half hour before, bias) is fitted online by recursive least squares, with a forgetting factor and physical bounds. |
| Daily schedules with nudges | Uses `schedule` helpers whose blocks carry `min`/`max` data (optionally `target`). Nudges shift a zone ±°C for a set time (3 h by default) via buttons or the `ac_optimiser.nudge` action. |

## Entities

On the "AC Optimiser" device:

- `sensor.ac_optimiser_decision`: a one-line headline, such as "Cooling Bedroom to 19° and Living Room to 22°". Attributes hold the mode, the reasons, the per-zone plan (temperature, band, target, what each zone wants, proposed mode and setpoint, notes), the energy context, the actual head state, and whether the proposal agrees with it. `card_point` is what the status cards draw for this cycle; HA records it, and the cards' larger view reads it back for older times.
- `sensor.ac_optimiser_proposed_mode`: `off` / `heat` / `cool` / `dry`.
- `sensor.ac_optimiser_marginal_energy_price`: $/kWh for the next kWh of AC, plus a category and an explanation. `outlook_error` is the price outlook's typical error two hours ahead ($/kWh, 5c assumed until it has checked itself 24 times), and `outlook_checks` how many times it has.
- Per zone, on its own device (e.g. "AC Optimiser Bedroom"):
  - `…_proposed_setpoint`
  - `…_comfort_target`: band, nudges and next schedule change
  - `…_in_3_h_without_ac`: learned drift prediction, model parameters and fit
  - `…_head_bias` (diagnostic): learned setpoint bias and head-sensor lag/offset
  - `…_band_low` / `…_band_high`: the current comfort band, as lines for graphs
  - `…_optimiser_twin_temperature`: the simulated room under the optimiser's control (see *Potential savings*)
  - Learned data (diagnostic, recorded so it can be graphed):
    - `…_heat_loss_time_constant` (h)
    - `…_sun_gain` (°C/h)
    - `…_heating_effect` / `…_cooling_effect` (°C/h once a head has run for half an hour)
    - `…_model_error` (°C/h)
    - `…_1_h_prediction_error` (°C, checked against what really happened while the AC was off)
    - `…_heat_setpoint_bias` / `…_cool_setpoint_bias` (°C)
- `sensor.ac_optimiser_potential_energy_savings` (kWh) and `sensor.ac_optimiser_potential_cost_savings` (currency): see below.
- `sensor.ac_optimiser_optimiser_twin_ac_power` (kW): what the optimiser's twin would be drawing right now.
- Buttons: `<zone> warmer`, `<zone> cooler`, `<zone> clear nudges`, `Clear all nudges`.
- `switch.ac_optimiser_active_control`: the master switch. Off = observe only; on = the optimiser runs the heads.
- `sensor.ac_optimiser_control_status`: `off`, `active` or `paused` (after a manual change), with the pause reason and end time, why a head wasn't commanded (`not_sent`), and the last commands sent (`recent`).
- `button.ac_optimiser_resume_control`: end a pause now.

## Active control

With **Active control** on, every 5 minutes (and straight after a nudge) the optimiser sends its plan to the heads: one shared mode, and a setpoint per head.

**Before you turn it on:**
- **Disable your own AC automations** and anything else that sets the heads' mode or temperature, including Sensibo's **Climate React**. Anything that changes a head looks like a manual change and pauses control (see below). Automations that only change the fan speed are fine.
- It works from the first day. The comfort bands, schedule, presence, solar soak and the shared mode don't depend on learned data. A few things improve as it learns:
  - **hold-off** (leaving the AC off when the room will drift back by itself) starts once a room's thermal model is confident, after at least a day of data;
  - **pre-conditioning** works from the start, but assumes a conservative 2 °C/h until it has learned how fast each room really heats or cools;
  - **setpoint correction** starts at zero, so at first the setpoint is the target plus a boost while the room is short of it. Heads typically read warm while heating, so the first heating runs may stop a little early until it has learned that.

**When it decides.** Every 5 minutes, and immediately when presence, the "arriving soon" entity or a zone's schedule changes. Arriving home triggers a decision within seconds, not at the next 5-minute cycle.

**What it sends:**
- Only what differs from what the head is already doing. The mode goes first, then the temperature, as two calls. For dry, only the mode is sent.
- At most 6 commands per head per hour, whatever happens. Turning a head off is never blocked by this cap.
- Nothing for a head whose room temperature is unavailable, or that is itself unavailable. The head is left as it is.
- After sending, it waits up to 10 minutes for the head to report the change before sending again (cloud-controlled heads report back slowly).

**Manual changes.** If a head's mode or setpoint changes to something the optimiser didn't ask for (the remote, the app, or another automation), control **pauses for the whole system** for 2 hours (option *Pause after someone changes a head by hand*), then takes over again. The heads share an outdoor unit, so it doesn't keep running the other one. Press **Resume control** to end the pause early. A head snapping a setpoint to its own allowed values for the new mode (Sensibo rounds up) doesn't count as a manual change. A head that keeps its old setpoint after the optimiser asks for a new one (Sensibo can lose it right after a mode change) is asked again once, and that doesn't count as a manual change either.

**Turning it off** stops commands immediately and leaves the heads exactly as they are. The switch keeps its state across restarts and reloads.

**What to watch the first time:** `sensor.ac_optimiser_control_status` (the `recent` attribute lists every command and whether it failed) and the decision sensor's headline and reasons. If anything looks wrong, turn the switch off.

## Potential savings (observe-only mode)

While the optimiser only observes, nothing has actually been saved. These sensors therefore show **potential** savings: what would change if the optimiser were in control.

- **How it's estimated.** A *digital twin* of each room runs the optimiser's own decisions on simulated room temperatures, moved by the learned thermal model with the real weather. Its AC power is each running head at the power it typically draws when running on its own, learned from the AC power sensor.
  - The twin's energy and cost are compared with what your AC actually used.
  - Both sides are priced at the same marginal price each 5 minutes. Soaking up curtailed solar therefore costs energy but no money.
- **Comfort is part of the comparison.** The attributes also give each side's *degree-hours outside the comfort band*. A negative saving alongside much better comfort means your current setup is cheaper because it lets rooms drift outside your schedule.
- **Limits:**
  - It only runs once each room's thermal model is confident, which takes at least a day of data.
  - The twin is re-synced to the real rooms at midnight, so model error can't build up for more than a day.
  - It is an estimate. It is as good as the learned model, and the *1 h prediction error* sensor shows how good that is.

The attributes break the estimate down for today, the last 7 and 30 days, and in total.

**While Active control is on, potential savings stop accumulating.** The "actual" side would then be the optimiser itself, so the difference would only be model noise. Estimated savings under control need a baseline for what your old setup would have used. That's planned (see the roadmap), as separate *estimated savings* sensors.

## Comfort schedule card

<img src="docs/images/schedule-card.png" alt="Two comfort schedule cards" width="524">

A dashboard card for a zone's comfort schedule. It shows the band now, the next change, and a small graph of the last couple of hours and the next few. Tap it to open the schedule editor. The card comes with the integration, so there is no resource to add. To add it, open **Add to dashboard**. On **By card** it is **Comfort schedule** under **Community cards**. On **By entity** it is suggested when you pick a schedule.

```yaml
type: custom:ac-optimiser-schedule-card
entity: schedule.living_room_comfort   # the zone's schedule helper
name: Living Room                      # default: the helper's name
icon: mdi:calendar-clock               # default
hours_back: 2                          # graph window: hours before now
hours_ahead: 4                         #   and after now
show_graph: true                       # false: just the values
show_fade: false                       # the soft fade outside the band, on the card and in the editor
```

<img src="docs/images/schedule-editor.png" alt="The schedule editor in the Weekends view, with an uncovered block selected" width="792">

**The editor** shows the week as one row (Daily), weekdays and weekend (Weekends), or each day (7 day).

- **Select a block:** tap it.
- **Change its limits:** drag the blue pill (upper limit) or the orange pill (lower limit).
- **Move its start or end:** drag the arrows on its edges.
- **Split or delete a block, or copy a row to other days:** use the bar at the top, which stays in view while you scroll. Undo and redo are there too.
- **Save or discard:** nothing is written until you press **Save**. Close or Cancel throws the edits away.

Saving writes the schedule helper directly, and the optimiser applies the change immediately.

- **Times the schedule doesn't cover** use the optimiser's default band (options *Band low/high when no schedule block applies*). The card and editor draw them with dashed lines.
  - **Changing their temperatures** in the editor makes them real blocks.
  - **Reset to the default band** (the circular arrow) turns any block back to dashed. Once saved, those times are uncovered again.
- **Other data on a block,** such as `target`, is kept.
- **Read-only cases:** schedules defined in YAML, or opened by a user who isn't an administrator, open read-only. HA only lets administrators change helpers.

Times are the schedule's own, which means the HA server's time zone, shown in your 12- or 24-hour format.

## Optimiser card

<img src="docs/images/optimiser-card.png" alt="The optimiser card: a day of cooling, with free solar at midday and the prediction after now" width="500">

A dashboard card for the whole system: what the AC did over the last 24 hours, which rooms needed it, when energy was free, and what the optimiser expects to do over the next 6 hours. It is **AC Optimiser** under **Community cards** on **By card**, and is suggested on **By entity** when you pick the *Decision* sensor.

```yaml
type: custom:ac-optimiser-card
entity: sensor.ac_optimiser_decision   # any of the optimiser's entities
name: AC Optimiser                     # default
hours_back: 24                         # hours before now (1 to 24)
hours_ahead: 6                         # hours after now (1 to 6)
```

- **Header:** the system's mode now, a pill for each room it is for (faded for a room that is waiting), the energy source, and a chip for Active control: *Active*, *Observing* (Active control off) or *Paused* (after a manual change).
- **AC row:** one block per mode, in HA's climate colours. Free energy is green with a lightning icon, pre-conditioning for a schedule change is purple with a clock, heating or cooling moved to a cheaper time is teal with a dollar sign, and holding off (the room is expected to return to its band without AC) is grey. Hatching marks times Active control was off. Blocks after "now" are the prediction, drawn faded.
- **A row per room:** when the room needed heating, cooling or drying. Faded where it wasn't served (waiting for the other mode, the reversal lockout, or Active control off). Diamonds mark schedule changes ahead.
- **Energy row:** green while energy is free (solar curtailed, or a feed-in price at or below zero), which is the only energy state that changes a decision. Blue while solar is exported or the battery charges. Grey while importing from the grid or the battery supplies the house. No block while balanced (nothing flowing to or from the grid or the battery) or when there is no data.

Hover over anything, or tap it in the larger view, for a short description.

## Room card

<img src="docs/images/room-card.png" alt="Two room cards, one idle and one cooling, with the band, the temperature and the prediction" width="500">

A dashboard card for one room: its temperature, its band, what the optimiser did there and why, and what it expects next. The temperature is the room sensor's current value (the head's own reading if the room has no sensor); the graph moves on every 5-minute cycle. It is **AC Optimiser room** under **Community cards** on **By card**, and is suggested on **By entity** when you pick a room's *Comfort target* sensor.

```yaml
type: custom:ac-optimiser-room-card
entity: sensor.ac_optimiser_living_room_comfort_target   # any of the room's entities
name: Living Room                                         # default: the room's name
hours_back: 6                                             # hours before now (1 to 24)
hours_ahead: 3                                            # hours after now (1 to 6)
show_controls: false                                      # cooler and warmer buttons around the band
show_natural: true                                        # the natural change line after "now"
```

With `show_controls: true`, a cooler (−) and a warmer (+) button go either side of the band, next to the temperature. While the room is nudged, the band is in the heating or cooling colour with the time left under it; tap it to go back to the schedule. On a card too narrow for the buttons (about 290 px), a faint ± follows the band; tap the band to open the buttons in a small popup. These do the same as the room's *cooler*, *warmer* and *clear nudges* buttons.

- **Lines:** the blue line is where cooling starts and the orange line is where heating starts. The side whose mode is running is drawn strong, with a fade beyond it.
- **Striped:** the band was loosened: nobody home, the loose side of a nudge, or the far side while pre-conditioning for the next block.
- **Tinted, with an icon:** something tightened the band. A thin dashed line marks where the edge would be from the schedule and presence alone, including its steps at schedule changes. The tint shows while that mode runs; the icon stays.
  - Lightning: free energy.
  - Clock: pre-conditioning for the next schedule block.
  - Dollar: heating or cooling sooner while power is cheaper than later.
  - Arrow: a nudge.
  - House: arriving soon.
  - Thermostat: a manual change, which pauses control. The other side is drawn dashed.
- **Orange tint with a drop:** drying.
- **Striped fade:** the room wanted heating or cooling that didn't run (waiting for the other mode, the reversal lockout, or Active control off).
- **After "now":** *Prediction* (dashed) is what the optimiser expects with its plan, and *Natural change* (dotted) is where the room drifts with the AC off (`show_natural: false` hides it). With Active control off, the prediction is what happens if the heads are left as they are.

A room's predicted temperature appears once its thermal model is confident (at least a day of learning). It assumes presence stays as it is and that free energy lasts at most an hour. The cards keep 26 hours of history. On the first start with the cards, the last day is rebuilt from the sample log; that history shows what the heads did, without the reasons.

## Larger view

<img src="docs/images/room-dialog.png" alt="The larger view of a room card: the band, the temperature, the values in force and clock times" width="580">

Tap or click the optimiser card or a room card to open a larger view, like HA's own entity dialogs.

- **Controls:** the room view has the cooler and warmer buttons around the band. While nudged, the band shows the time left under it; tap it to go back to the schedule. The optimiser view has the Active control switch, **Resume** while paused, and **Clear all nudges**.
- **Clock times** along the bottom.
- **Values:** the room view labels the edge in force with its temperature. The optimiser view shows each room's target in its row and an icon for the energy source.
- **Wide view:** the expand button widens the dialog at the same scale, so it shows more hours.
- **Scrolling back:** drag or scroll the graph to see older times, up to 31 days back. Older times load a day at a time: first from HA's recorder (10 days unless `purge_keep_days` is set), then, in a room's view, from its [hourly statistics](#hourly-statistics), and in the optimiser's view from the sample log. An hour from the statistics shows the room's mean temperature with its range, the edges in force, and how much of the hour each mode ran, without the marks or reasons. Times from the sample log show what the heads did, without the reasons. Times recorded before this version have none of the room card's tinted marks (free energy, pre-conditioning, nudges, arriving soon, manual changes), and show a lockout as waiting.
- The gear button opens the AC Optimiser device page.

<img src="docs/images/optimiser-dialog.png" alt="The larger view of the optimiser card, with the Active control switch and a row per room" width="580">

## Targets card

<img src="docs/images/targets-card.png" alt="Two targets cards: one room on its schedule, one nudged a degree warmer" width="500">

A small card for one room's comfort band, with cooler (−) and warmer (+) buttons. Each press nudges the band by 1 °C for the nudge duration (3 h by default), as the room's *cooler* and *warmer* buttons do, and nudges add up. While the room is nudged, the icon and the band are in the heating or cooling colour, and triangles after the band show by how much: one to three for 1 to 3 °C (up for warmer, down for cooler), or one three-tier triangle for 4 °C or more. Tap the band to go back to the schedule. The time left until the band is back on the schedule shows at the top right, as H:mm. It is **AC Optimiser targets** under **Community cards** on **By card**, and is suggested on **By entity** when you pick a room's *Comfort target* sensor.

```yaml
type: custom:ac-optimiser-targets-card
entity: sensor.ac_optimiser_living_room_comfort_target   # the room's comfort target
name: Living Room                                         # default: the room's name
```

Tap the name or icon to open the comfort target's dialog.

## Model report: what it has learned

Open any AC Optimiser device (Settings → Devices & services → AC Optimiser) and click **Visit**. This opens a page, not in the sidebar, that shows what the thermal model has learned about each room. It is rebuilt from the live model every time you open it.

1. **The model:** a diagram of what moves each room's temperature. It shows heat lost to outside, sun, a running AC head, people and appliances, and heat borrowed from the other rooms. Thicker arrows mean stronger effects.
2. **Balance point:** where each room would settle with the AC off at any outside temperature, at night and on a sunny day, against your current comfort band. Where a line crosses the band, no AC is needed.
3. **Drift:** how fast each room drifts with the AC off from a starting temperature you pick.
4. **AC strength:** what a running head does to each room's temperature, with how sure the model is.
5. **Head vs room:** how far each head's own reading is from the room, while idle, cooling and heating. It also shows how far each room settles from its setpoint.
6. **Trust:** every recent 30-minute sample, comparing predicted and actual change, coloured by what the AC was doing. It shows how much of each room's behaviour the model explains.

On a new install the page shows learning progress until there is enough data.

On first start, for a new zone, and after an update that changes how the optimiser learns, the optimiser learns from what HA's recorder already holds: the rooms' temperatures, the heads, the outdoor temperature, the cloud cover and the AC's power. It reads up to 30 days back, as far as the recorder keeps them (10 days unless `purge_keep_days` is set), and the sample log before that. With enough of that history, the thermal model can be confident once this learning finishes, shortly after setup.

Every 5-minute cycle is also appended to `<config>/ac_optimiser/samples-YYYY-MM.csv`, which HA backups include. The optimiser card's larger view, learning from past data, and the hourly statistics read the sample log for times older than the recorder keeps. Learned parameters are kept in `.storage/ac_optimiser.models`, keyed by climate entity, so they survive removing and re-adding the integration.

## Hourly statistics

The optimiser writes its own hourly statistics to HA's recorder, named `ac_optimiser:…`. HA keeps them like any sensor's long-term statistics, with no time limit. A room's larger view shows them for times older than the recorder's states. They are also kept so that later versions can learn from more than the recorder's 10 days.

| Statistic | Each hour |
|---|---|
| `ac_optimiser:<zone>_temperature` | The room's temperature: mean, min and max. |
| `ac_optimiser:<zone>_heat_edge`, `ac_optimiser:<zone>_cool_edge` | Where heating and cooling start, including free energy and pre-conditioning: mean, min and max. Hours filled in from the sample log have the band without free energy or pre-conditioning. |
| `ac_optimiser:<zone>_heating`, `_cooling`, `_drying` | The share of the hour the head was running in that mode, in %. A head counts as running while it is in that mode and the AC draws more than 50 W above its standby power (without an AC power sensor, whenever it is in that mode). |
| `ac_optimiser:outdoor_temperature` | Mean, min and max. |
| `ac_optimiser:sun` | The sun input the thermal model uses, from 0 to 1. |

`<zone>` is the zone id, set from the zone's name when the zone was added, for example `living_room`. Each hour is written 3 minutes after it ends. On start, the integration also writes every hour missing since the last one written, from what the recorder holds and the sample log before that (on first start, or for a zone just added, up to 30 days back). HA's **Statistics graph** card can show them.

## Install

**Home Assistant 2026.11+ (built-in Marketplace)**
1. Go to Settings → Marketplace → **Add from link**.
2. Enter `https://github.com/othrayte/ha-ac-optimiser`.
3. Install it and restart Home Assistant.

The icon shows once the integration is installed.

**HACS (older Home Assistant)**
1. Go to HACS → ⋮ → Custom repositories, and add this repo as an *Integration*.
2. Install it and restart Home Assistant.

**Then:** Settings → Devices & services → Add integration → **AC Optimiser**. Setup has two kinds of screen:
- **Shared inputs**, asked once.
- **One zone per AC head.** Tick *Add another zone after this one* until every head is added.

Nothing touches your AC until you turn on **Active control**. Until then, a wrong pick only makes the proposals or the learning worse. You can change any of it later without removing the integration (see [Changing things later](#changing-things-later)).

## Setting it up: what to pick

### Before you start

- **One schedule helper per zone.** Go to Settings → Devices & services → Helpers → Create helper → Schedule. For each time block, add this as the block's additional data:
  ```yaml
  min: 19
  max: 23
  ```
  The room is kept inside this band while someone is home.
  - Use a wide band (e.g. `min: 16, max: 26`) for times you don't care about, such as overnight in rooms nobody uses.
  - Use a narrow band (e.g. `min: 23, max: 24`) for a warm wake-up. It pre-heats ahead of time to meet it.
  - You can also add `target: 21` to say where in the band you'd like to be. It is used for display, for nudges, and with the *home tolerance* option.
- **A room temperature sensor in each zone**, away from the head's airflow. The head's own reading isn't the room, which is the whole point.
- **A power meter on the AC circuit, strongly recommended.** Without one it can't tell whether a head is actually running, which limits what it can learn (see below).

### Shared inputs

If you've set up the **Energy dashboard** (Settings → Dashboards → Energy), the energy fields below are filled in for you:
- grid power and its sign;
- import and feed-in price;
- battery charge level and charge/discharge power;
- solar power;
- AC power, taken from an individual device named like *Air Conditioner*, *AC*, *HVAC* or *Heat pump* that has a power sensor;
- the feed-in price forecast, when your price integration provides one on the same device as the feed-in price (as Amber does).

Check them, then fill in the rest. A field is left empty when the Energy dashboard is ambiguous, for example two batteries or two AC-like devices. Adding power sensors to your Energy dashboard sources is the easiest way to get these prefilled.

| Field | Pick | What it's used for | If you leave it empty |
| --- | --- | --- | --- |
| **Weather entity** *(required)* | A weather entity with an **hourly** forecast that includes **cloud coverage**, such as Met.no (`weather.home` from the Meteorologisk institutt integration). Avoid daily-only entities. | The hourly forecast (temperature, cloud) for pre-cooling or pre-heating on free energy and for 3-hour drift predictions. Cloud cover estimates how much sun is hitting the house. It is also the fallback for the current outdoor temperature. | Required. Without cloud cover, the sun estimate assumes 50% cloud. |
| **Outdoor temperature sensor** | Your best measured outdoor temperature: a local weather station, a sensor in shade, or a nearby official observation such as a BOM station sensor. | The current outdoor temperature, overriding the weather entity's. This is the key input to the learned model. | The weather entity's current temperature is used. |
| **Presence entities** *(required)* | Everyone who counts as "someone's home": `person.*`, a `zone` (home if it has anyone in it), or a `binary_sensor`/`input_boolean` that is `on` when occupied. | Home vs away. Away widens every band by *away widen* (default 3° each side). | Required. |
| **"Arriving soon" entity** | A `timer`, `binary_sensor` or `input_boolean` that your own automations turn on (or start) when someone is heading home, e.g. a timer started when you leave work. | While it's active the full home band applies even though nobody is home yet, so the house is ready when you arrive. Keep the triggers in your own automations. | No early pre-conditioning; the house recovers after you arrive. |
| **Grid power sensor** | Whole-house grid import/export power, in W or kW. | Tells it whether the next kWh would be imported, exported or covered by the battery. This decides its price. | Every kWh is assumed to cost the import price. |
| **Grid sensor is positive when exporting** | Tick this only if your meter reads **positive while exporting**. Most read positive when importing. | Fixes the sign. | — |
| **Solar (PV) power sensor** | Inverter PV output. | Logged only, for future use. PV output is deliberately *not* used to measure sunshine: when a full battery curtails solar, the PV figure drops even though the sun is still out. | Nothing changes. |
| **Battery state of charge** | Battery SoC in %. | Curtailment detection. A full battery (≥ 98%), a feed-in price at or below zero, and the grid near zero together mean solar is being thrown away, so the AC is free. | It can't recognise curtailment, but it still notices negative feed-in while exporting. |
| **Battery charging power** / **discharging power** | Two sensors, both positive, in W or kW. A single signed sensor (positive when discharging, like the Energy dashboard's) can go in *discharging power* alone. | When the grid is near zero, tells it whether solar is charging the battery or the battery is supplying the house. Either way the AC is using stored energy, valued at the best upcoming feed-in price. | That situation is treated as importing. |
| **AC power sensor** | Power of the whole split system, outdoor unit included, e.g. a clamp meter on the AC circuit. | Whether a head is actually running, which drives most of the learning (the thermal model and the setpoint correction), and the power it draws (for the savings estimate). | The thermal model only learns while all heads are off. The setpoint correction never learns. Pre-heat timing uses a default rate. |
| **Import (general) price** | Your current import price in $/kWh, e.g. Amber's *General Price*. | The price of a kWh when importing. | Shown as unknown. |
| **Feed-in price** | Your current feed-in price in $/kWh, **positive when you are paid**, e.g. Amber's *Feed In Price*. | What exporting a kWh earns instead. A price at or below zero means energy is free to use. | It can't recognise free energy from prices. |
| **Import price forecast** | A sensor with a `forecasts` attribute listing `start_time` and `per_kwh`, e.g. Amber's *General Forecast*. Suggested from the Energy dashboard when it is on the same device as the import price. | Prices the hours ahead that the house is likely to import in, for price shifting. | The current import price is assumed for every hour ahead. |
| **Feed-in price forecast** | A sensor with a `forecasts` attribute listing `start_time` and `per_kwh`, e.g. Amber's *Feed In Forecast*. | Values stored battery energy at the best feed-in price in the next 12 h, less 10% round-trip losses. | A flat 15c/kWh is assumed. |

### Each zone (one per AC head)

Each zone screen suggests the next AC head you haven't added yet, named after its area. If the head is assigned to an area, it also suggests:
- the room's temperature and humidity sensors: sensors in that area that belong to a physical device other than the head itself;
- the schedule whose name contains the room name, e.g. *Target Bedroom Temp* for *Bedroom*.

A suggestion is left blank if more than one sensor or schedule fits. Assigning your room sensors to the same area as the head is the easiest way to get these prefilled.

| Field | Pick | Notes |
| --- | --- | --- |
| **Zone name** | A short room name, e.g. *Living Room*. | Becomes the zone id (`living_room`) used in entity names and in the `ac_optimiser.nudge` action. |
| **AC head** *(required)* | The `climate` entity for this head. | Each head can be in only one zone. |
| **Room temperature sensor** *(required)* | A sensor **in the room**, not the head's own reading. | The control temperature. A reading more than 3° from the last one is set aside, and the last one used instead, until a later report agrees with it. One wild reading isn't acted on or learned from. If it goes unavailable, the zone is skipped. A head-reading fallback is only used once it has proven accurate, and it rarely does. |
| **Room humidity sensor** | Humidity sensor in the room. | Needed for auto-dry (dries above *dry on*, stops at *dry off*, only when someone is home). |
| **Comfort schedule** | The schedule helper for this room (see *Before you start*). | Without one, the default band from the options is used all day. |
| **Priority weight** | 1.0 by default. Raise it for the room that should win, e.g. 1.5 for a bedroom. | When one room needs heat and another needs cooling, the outdoor unit can only do one. Each room's need is multiplied by its weight, and the bigger total wins. |

### Options (the integration's **Configure** button, any time)

| Option | Default | What it does |
| --- | --- | --- |
| Preferred temperature | 21° | Where you'd like to be inside a band when the schedule block has no `target`. Clamped into the band. |
| Band low / high when no schedule block applies | 18° / 26° | Used for zones without a schedule, or for gaps between blocks. |
| Widen the band when away | 3° | Added to each side of the band while nobody is home. Never goes beyond 12–32°. |
| Home tolerance | 0 (off) | 0 uses the schedule band as is. Set e.g. 1° to hold *preferred ± 1°* inside the schedule band while home. That is tighter comfort, but it also overrides wide overnight blocks. |
| Recover | 1° | After a room leaves its band, heat or cool this far back inside before stopping (capped at half the band width). Bigger means fewer, longer runs. |
| Dry on / off | 65% / 58% | Humidity hysteresis for auto-dry. |
| Soak shift | 1.5° | On free energy, before the room's thermal model is confident: how much further toward the cool (or warm) side of the band to pre-condition. |
| Price shift | on | Heat or cool at cheaper times when the price outlook clearly makes it worth it (see [What it does](#what-it-does)). Off leaves the usual control alone whenever energy isn't free. |
| Nudge duration | 3 h | Default length of the warmer/cooler buttons and of the nudge action when no duration is given. |
| AC standby power | measured | What the AC draws with every head off. A head counts as running when the AC draws more than 50 W above it. Left empty, it is measured while every head is off; the model report's AC strength card shows the value. Set it only if that value is wrong. |
| Pause after someone changes a head by hand | 2 h | How long Active control backs off after a mode or setpoint change it didn't make. |

### Changing things later

On Settings → Devices & services → **AC Optimiser**:

- **Shared inputs:** ⋮ next to the entry → **Reconfigure**. The form opens with your current picks.
- **A zone:** each AC head is listed under the entry as its own zone. Use its ⋮ → **Reconfigure** to change the head, sensors, schedule, weight or name. The zone id and entity ids stay the same when you rename it, so history and graphs carry on.
- **Add a zone:** **Add zone** on the integration page. It suggests the next head you haven't added yet.
- **Remove a zone:** its ⋮ → **Delete**. Only that zone's entities go.
- **Options:** the **Configure** button, as above.

Every change reloads the optimiser immediately. Learned models are stored per AC head (climate entity), so they survive all of the above, including removing and re-adding a zone.

Upgrading from 0.1.3 or earlier moves your zones into this layout automatically. Entity ids, history and learned models are kept. The zone entities move from the main device onto one device per zone.

### After setup

- Watch `sensor.ac_optimiser_decision`. Its attributes show each zone's plan, the reasons, and whether the proposal matches what the AC is actually doing.
- The thermal model needs at least a day of data, and must predict clearly better than assuming no change, before its predictions are trusted. Learning from HA's history at setup can cover that. Until then, *in 3 h without AC* shows `confident: false` and hold-off is disabled.
- The setpoint correction learns only while a head holds a fixed setpoint for 45+ minutes with the compressor running, and the head's own reading is within 1 °C of its setpoint. If your current automations keep changing setpoints, it learns slowly.

## Offline replay / backtest

`tools/replay.example.json` shows the shape of the replay config. Copy it to `data/replay.local.json` (gitignored) and fill in your own entity ids and location.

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

`tests/core` covers the pure-Python core, including the control safety rules. `tests/ha` covers the config flow, setup, entities, services and persistence. It also checks that nothing is sent to the AC while Active control is off, and what is sent when it's on.

## Roadmap

- **Estimated savings under control:** a baseline for what the previous setup would have used, so savings can be measured while the optimiser is in control.
- **v0.3, planner:** a 24 h forecast and price planner (dynamic programming over both rooms, sharing one mode). It decides when to pre-condition based on cost, not just to meet a schedule.
