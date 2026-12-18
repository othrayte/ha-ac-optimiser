"""Coordinator: reads HA state every cycle, runs the engine, persists learning.

Climate services are only called from `_act`, and only while Active control is on.
"""

from __future__ import annotations

import asyncio
import csv
import logging
import os
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Context, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import inputs, long_term
from .const import (
    CONF_ARRIVING,
    CONF_CLIMATE,
    CONF_PRESENCE,
    CONF_ROOM_TEMP,
    CONF_SCHEDULE,
    CONF_WEATHER,
    CONF_WEIGHT,
    CONF_ZONE_ID,
    CONF_ZONE_NAME,
    DEFAULT_OPTIONS,
    DOMAIN,
    FORECAST_REFRESH,
    OPT_AC_STANDBY_W,
    OPT_AWAY_WIDEN,
    OPT_DEFAULT_HIGH,
    OPT_DEFAULT_LOW,
    OPT_DRY_OFF,
    OPT_DRY_ON,
    OPT_HOME_TOLERANCE,
    OPT_IDEAL,
    OPT_MANUAL_PAUSE_H,
    OPT_PRICE_SHIFT,
    OPT_RECOVER,
    OPT_SOAK_SHIFT,
    SCHEDULE_REFRESH,
    SUBENTRY_ZONE,
    UPDATE_INTERVAL,
)
from .core.comfort import ComfortSettings
from .core.control import Command, Controller, ControlSettings, HeadNow, Want
from .core.decision import DecisionSettings
from .core.engine import RELEARN_DAYS, CycleResult, Engine, EngineSettings
from .core.history import fill_from
from .core.hourly import HOUR
from .core.timeline import Timeline, bands_for, plan_fields, sample_points, seed_from_samples, system_point, zone_point
from .core.types import Snapshot, WeatherPoint
from .recorded import async_recorded_rows as recorded_rows

_LOGGER = logging.getLogger(__name__)
STORAGE_VERSION = 1
MODELS_KEY = f"{DOMAIN}.models"  # keyed by climate entity, survives re-adding the entry


class AcOptimiserCoordinator(DataUpdateCoordinator[CycleResult]):
    config_entry: ConfigEntry
    # Waiting for a head to take a command (seconds; see _settled).
    MODE_GAP = 1.0  # between a mode change and the temperature that follows it
    SETTLE_QUIET = 3.0
    SETTLE_LIMIT = 15.0
    SETTLE_POLL = 0.5

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=UPDATE_INTERVAL)
        self.cfg = dict(entry.data)
        # One subentry per AC head; zone_id -> subentry_id lets platforms attach entities to the right device.
        zone_subs = [s for s in entry.subentries.values() if s.subentry_type == SUBENTRY_ZONE]
        self.zone_cfgs = [dict(s.data) for s in zone_subs]
        self.zone_subentry = {s.data[CONF_ZONE_ID]: s.subentry_id for s in zone_subs}
        opts = {**DEFAULT_OPTIONS, **entry.options}
        self.engine = Engine([z[CONF_ZONE_ID] for z in self.zone_cfgs], self._settings(opts))
        self._models_store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, MODELS_KEY)
        self._state_store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._timeline_store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.timeline")
        self.timeline = Timeline()  # what the status cards draw (core/timeline.py)
        self.card_point: dict[str, Any] | None = None  # this cycle's timeline points
        self.prediction: dict[str, Any] | None = None
        self._models_all: dict[str, Any] = {}
        self.hours_next: float | None = None  # where the next run of the hourly statistics starts (unix seconds)
        self.hours_zones: list[str] | None = None  # the zones it was written for
        self._hours_lock = asyncio.Lock()
        self._forecast: list[WeatherPoint] = []
        self._forecast_raw: list[dict[str, Any]] = []
        self._forecast_at: datetime | None = None
        self._schedules: dict[str, dict[str, Any] | None] = {}
        self._schedules_at: datetime | None = None
        self.log_dir = hass.config.path(DOMAIN)
        self.last_error: str | None = None
        self.hub_device_id: str | None = None  # set in async_setup_entry
        self.controller = Controller()
        self.control_settings = ControlSettings(manual_pause=timedelta(hours=float(opts[OPT_MANUAL_PAUSE_H])))

    def _settings(self, opts: dict[str, Any]) -> EngineSettings:
        weights = {z[CONF_ZONE_ID]: float(z.get(CONF_WEIGHT, 1.0)) for z in self.zone_cfgs}
        return EngineSettings(
            zone_names={z[CONF_ZONE_ID]: z.get(CONF_ZONE_NAME) or z[CONF_ZONE_ID] for z in self.zone_cfgs},
            latitude=self.hass.config.latitude,
            longitude=self.hass.config.longitude,
            standby_w=None if opts.get(OPT_AC_STANDBY_W) in (None, "") else float(opts[OPT_AC_STANDBY_W]),
            comfort=ComfortSettings(
                default_low=float(opts[OPT_DEFAULT_LOW]),
                default_high=float(opts[OPT_DEFAULT_HIGH]),
                ideal=float(opts[OPT_IDEAL]),
                away_widen=float(opts[OPT_AWAY_WIDEN]),
                home_tolerance=float(opts[OPT_HOME_TOLERANCE]),
            ),
            decision=DecisionSettings(
                recover=float(opts[OPT_RECOVER]),
                dry_on=float(opts[OPT_DRY_ON]),
                dry_off=float(opts[OPT_DRY_OFF]),
                soak_shift=float(opts[OPT_SOAK_SHIFT]),
                price_shift=bool(opts.get(OPT_PRICE_SHIFT, True)),
                weights=weights,
            ),
        )

    # -- persistence ------------------------------------------------------------
    async def async_load(self) -> None:
        self._models_all = await self._models_store.async_load() or {}
        by_zone = {}
        for z in self.zone_cfgs:
            data = self._models_all.get(z[CONF_CLIMATE])
            if data:
                by_zone[z[CONF_ZONE_ID]] = data
        self.engine.load_models(by_zone)
        state = await self._state_store.async_load() or {}
        self.engine.load_state(state)
        self.hours_next = state.get("hours_next") if isinstance(state.get("hours_next"), (int, float)) else None
        self.hours_zones = state.get("hours_zones") if isinstance(state.get("hours_zones"), list) else None
        self.controller = Controller.from_dict(state.get("control"))
        self.engine.in_control = self.controller.enabled
        self.timeline = Timeline.from_dict(await self._timeline_store.async_load())
        self.timeline.prune(dt_util.now())
        if self.timeline.empty:
            # First start with the cards: rebuild the last day from the sample log.
            try:
                self.timeline = await self.hass.async_add_executor_job(self._seed_timeline, dt_util.now())
            except Exception:  # history is only for the cards
                _LOGGER.debug("Could not rebuild the timeline from the sample log", exc_info=True)

    async def async_relearn(self) -> None:
        """Learn new zones, or models learned by another version, again from past inputs: what HA's
        recorder holds, and the sample log for the time before that. Runs in the background; cycles
        carry on meanwhile."""
        stale = set(self.engine.stale)
        if not stale:
            return
        try:
            now = dt_util.now()
            older, recorded = await self.async_past_rows(now - timedelta(days=RELEARN_DAYS), now)
            relearned = await self.hass.async_add_executor_job(self.engine.relearn, older + recorded, stale)
        except Exception:  # keep what was loaded
            _LOGGER.warning("Could not relearn from past data", exc_info=True)
            return
        if not relearned.rows:  # nothing to learn from: keep what was loaded, and try again next start
            return
        self.engine.adopt(relearned)
        _LOGGER.info(
            "Learned %s from past data: %d cycles from the recorder, %d older ones from the sample log",
            ", ".join(sorted(stale)), len(recorded), len(older),
        )
        self.schedule_save()

    async def async_past_rows(self, start: datetime, end: datetime) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
        """Past inputs from ``start`` to ``end`` as sample-log rows: the sample log's rows from before
        the recorder's first, and the recorder's rows with any gaps filled from the sample log."""
        decision = self.own_entity("decision")
        recorded = await recorded_rows(self.hass, self.cfg, self.zone_cfgs, start, end, [decision] if decision else None)
        logged = await self.hass.async_add_executor_job(self._recent_samples, start, end)
        if not recorded:
            return logged, []
        first = recorded[0]["time"]
        older = [r for r in logged if datetime.fromisoformat(r["time"]) < datetime.fromisoformat(first)]
        return older, await self.hass.async_add_executor_job(fill_from, recorded, logged)

    def own_entity(self, key: str) -> str | None:
        """The entity id of one of this entry's sensors (``decision``, ``control_status``), if registered."""
        return er.async_get(self.hass).async_get_entity_id("sensor", DOMAIN, f"{self.config_entry.entry_id}_{key}")

    async def async_write_hours(self) -> None:
        """Write the hourly statistics for every whole hour not yet written (see ``long_term``)."""
        async with self._hours_lock:
            try:
                zones = sorted(self.engine.zone_ids)
                since = self.hours_next if self.hours_zones == zones else None  # a new room: back-fill it too
                if since is None and self.hours_zones is None:
                    last = await long_term.async_last_hour(self.hass, zones)
                    since = None if last is None else last + HOUR
                # The last hour again too: the recorder may have had more of it since.
                done = await long_term.async_write_hours(self, None if since is None else since - HOUR)
            except Exception:  # the statistics must never break the optimiser
                _LOGGER.warning("Could not write the hourly statistics", exc_info=True)
                return
            if done is not None and (done != self.hours_next or zones != self.hours_zones):
                self.hours_next, self.hours_zones = done, zones
                self.schedule_save()

    async def async_start_background(self) -> None:
        """After setup: learn again from past data if needed, then catch up the hourly statistics."""
        await self.async_seed_prices()
        await self.async_relearn()
        await self.async_write_hours()

    async def async_seed_prices(self) -> None:
        """Start the price outlook's hourly mix from the sample log's last two weeks, if it has none yet."""
        if self.engine.prices.mix:
            return
        now = dt_util.now()
        try:
            rows = await self.hass.async_add_executor_job(self._recent_samples, now - timedelta(days=14), now)
        except Exception:  # the outlook learns as it goes anyway
            _LOGGER.warning("Could not read the sample log for the price outlook", exc_info=True)
            return
        if self.engine.prices.seed(rows):
            self.schedule_save()

    def _models_to_save(self) -> dict[str, Any]:
        out = dict(self._models_all)
        models = self.engine.models_dict()
        for z in self.zone_cfgs:
            out[z[CONF_CLIMATE]] = models[z[CONF_ZONE_ID]]
        self._models_all = out
        return out

    def _state_to_save(self) -> dict[str, Any]:
        return {**self.engine.state_dict(), "control": self.controller.as_dict(), "hours_next": self.hours_next, "hours_zones": self.hours_zones}

    def schedule_save(self) -> None:
        self._models_store.async_delay_save(self._models_to_save, 60)
        self._state_store.async_delay_save(self._state_to_save, 10)
        self._timeline_store.async_delay_save(self.timeline.as_dict, 120)

    def _recent_samples(self, start: datetime, end: datetime) -> list[dict[str, str]]:
        """The sample log's rows from ``start`` up to ``end``, oldest first. Runs in an executor."""
        rows: list[dict[str, str]] = []
        month = start.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        while month <= end:
            path = os.path.join(self.log_dir, f"samples-{month.strftime('%Y-%m')}.csv")
            if os.path.exists(path):
                with open(path, newline="", encoding="utf-8") as fh:
                    for row in csv.DictReader(fh):
                        try:
                            if start <= datetime.fromisoformat(row["time"]) < end:
                                rows.append(row)
                        except (KeyError, TypeError, ValueError):
                            continue
            month = (month + timedelta(days=32)).replace(day=1)
        return rows

    def _seed_timeline(self, now: datetime) -> Timeline:
        rows: list[dict[str, str]] = []
        for month in sorted({(now - timedelta(days=2)).strftime("%Y-%m"), now.strftime("%Y-%m")}):
            path = os.path.join(self.log_dir, f"samples-{month}.csv")
            if os.path.exists(path):
                with open(path, newline="", encoding="utf-8") as fh:
                    rows.extend(csv.DictReader(fh))
        return seed_from_samples(rows, self.engine.zone_ids, self.engine.settings.comfort, now)

    def sample_history(self, start: datetime, end: datetime, zone_id: str | None) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
        """Timeline points from the sample log between start and end, for the dialog's older times. Runs in an executor."""
        system: list[dict[str, Any]] = []
        zones: dict[str, list[dict[str, Any]]] = {}
        ids = [z for z in self.engine.zone_ids if zone_id is None or z == zone_id]
        a, b = int(start.timestamp()), int(end.timestamp())
        month = start.replace(day=1, hour=0, minute=0, second=0, microsecond=0)  # every month the range touches
        while month <= end:
            path = os.path.join(self.log_dir, f"samples-{month.strftime('%Y-%m')}.csv")
            if os.path.exists(path):
                with open(path, newline="", encoding="utf-8") as fh:
                    for row in csv.DictReader(fh):
                        pts = sample_points(row, ids, self.engine.settings.comfort)
                        if pts and a <= pts[0]["t"] < b:
                            system.append(pts[0])
                            for zid, p in pts[1].items():
                                zones.setdefault(zid, []).append(p)
            month = (month + timedelta(days=32)).replace(day=1)
        return system, zones

    def first_sample_time(self) -> int | None:
        """When the sample log starts, in unix seconds. Runs in an executor."""
        try:
            names = sorted(n for n in os.listdir(self.log_dir) if n.startswith("samples-") and n.endswith(".csv"))
        except OSError:
            return None
        for name in names:
            with open(os.path.join(self.log_dir, name), newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    try:
                        return int(datetime.fromisoformat(row["time"]).timestamp())
                    except (KeyError, TypeError, ValueError):
                        continue
        return None

    @callback
    def async_watch_triggers(self) -> CALLBACK_TYPE:
        """Run a cycle as soon as presence, the arriving signal or a schedule changes, not at the next poll.

        Arriving home shouldn't wait up to 5 minutes for the AC. Bursts (two people arriving together)
        are collapsed by the coordinator's refresh debouncer.
        """
        ids = [*self.cfg.get(CONF_PRESENCE, []), self.cfg.get(CONF_ARRIVING), *(z.get(CONF_SCHEDULE) for z in self.zone_cfgs)]
        ids = sorted({i for i in ids if i})
        if not ids:
            return lambda: None

        @callback
        def _changed(event: Event[EventStateChangedData]) -> None:
            old, new = event.data["old_state"], event.data["new_state"]
            if old is None or new is None or old.state == new.state:
                return  # attribute-only updates don't change the decision
            _LOGGER.debug("%s changed (%s -> %s): running a cycle now", new.entity_id, old.state, new.state)
            self.hass.async_create_task(self.async_request_refresh())

        return async_track_state_change_event(self.hass, ids, _changed)

    async def async_shutdown(self) -> None:
        await self._models_store.async_save(self._models_to_save())
        await self._state_store.async_save(self._state_to_save())
        await self._timeline_store.async_save(self.timeline.as_dict())
        await super().async_shutdown()

    # -- cached inputs ------------------------------------------------------------
    async def _refresh_forecast(self, now: datetime) -> None:
        if self._forecast_at and now - self._forecast_at < FORECAST_REFRESH:
            self._forecast = inputs.parse_forecast(self._forecast_raw, now)
            return
        weather = self.cfg.get(CONF_WEATHER)
        try:
            resp = await self.hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": weather, "type": "hourly"},
                blocking=True,
                return_response=True,
            )
            self._forecast_raw = list(((resp or {}).get(weather) or {}).get("forecast") or [])
            self._forecast_at = now
        except Exception as err:  # noqa: BLE001 - forecast is optional input
            _LOGGER.debug("Hourly forecast unavailable from %s: %s", weather, err)
        self._forecast = inputs.parse_forecast(self._forecast_raw, now)

    async def _refresh_schedules(self, now: datetime) -> None:
        if self._schedules_at and now - self._schedules_at < SCHEDULE_REFRESH:
            return
        ids = {z[CONF_ZONE_ID]: z.get(CONF_SCHEDULE) for z in self.zone_cfgs}
        wanted = sorted({e for e in ids.values() if e})
        resp: dict[str, Any] = {}
        if wanted:
            try:
                resp = (
                    await self.hass.services.async_call(
                        "schedule", "get_schedule", {"entity_id": wanted}, blocking=True, return_response=True
                    )
                    or {}
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Could not read schedules %s: %s", wanted, err)
                return
        self._schedules = {zid: resp.get(eid) if eid else None for zid, eid in ids.items()}
        self._schedules_at = now

    def invalidate_schedules(self) -> None:
        self._schedules_at = None

    # -- cycle --------------------------------------------------------------------
    async def _async_update_data(self) -> CycleResult:
        now = dt_util.now()
        await self._refresh_forecast(now)
        await self._refresh_schedules(now)
        snap = self.engine.despike.clean(self.build_snapshot(now))
        for zid, value in self.engine.despike.left_out.items():
            _LOGGER.info("%s read %s°, too far from the last reading to be real: kept the last until another report agrees", zid, value)
        _, _, cloud = inputs.outdoor_now(self.hass, self.cfg)
        result = self.engine.step(snap, self._schedules, cloud)
        await self._act(result, snap, now)
        self._record(result, snap, now)
        await self.hass.async_add_executor_job(self._append_sample, result.sample)
        self.schedule_save()
        return result

    def build_snapshot(self, now: datetime) -> Snapshot:
        temp, hum, _ = inputs.outdoor_now(self.hass, self.cfg)
        return Snapshot(
            time=now,
            zones=[inputs.read_zone(self.hass, z) for z in self.zone_cfgs],
            outdoor_temp=temp,
            outdoor_humidity=hum,
            occupied=inputs.is_present(self.hass, list(self.cfg.get(CONF_PRESENCE, []))),
            arriving=inputs.is_arriving(self.hass, self.cfg.get(CONF_ARRIVING)),
            energy=inputs.read_energy(self.hass, self.cfg),
            forecast=self._forecast,
        )

    def _append_sample(self, row: dict[str, Any]) -> None:
        """Append to a monthly CSV in <config>/ac_optimiser/ (kept in HA backups)."""
        os.makedirs(self.log_dir, exist_ok=True)
        path = os.path.join(self.log_dir, f"samples-{row['time'][:7]}.csv")
        new = not os.path.exists(path)
        fields = list(row.keys())
        if not new:  # keep to the file's own header, so a new column can't shift the rows under it
            with open(path, newline="", encoding="utf-8") as fh:
                fields = next(csv.reader(fh), None) or fields
        with open(path, "a", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            if new:
                writer.writeheader()
            writer.writerow(row)

    # -- status cards -------------------------------------------------------------
    def _record(self, result: CycleResult, snap: Snapshot, now: datetime) -> None:
        """Add this cycle to the timeline and refresh the prediction. After _act, so a manual
        change detected this cycle shows as paused. The cards must never break a cycle."""
        try:
            self._record_cycle(result, snap, now)
        except Exception:
            _LOGGER.warning("Recording the cycle for the status cards failed", exc_info=True)
            self.prediction = None
            self.card_point = None

    def _record_cycle(self, result: CycleResult, snap: Snapshot, now: datetime) -> None:
        control = self.controller.status(now)
        decision = result.decision
        comfort = self.engine.settings.comfort
        zones = {}
        for z in snap.zones:
            plan = decision.zones[z.zone_id]
            bands = bands_for(
                z.zone_id, self._schedules.get(z.zone_id), now, comfort,
                occupied=snap.occupied, arriving=snap.arriving, nudges=self.engine.nudges,
            )
            zones[z.zone_id] = zone_point(now, plan.temp, bands, plan_fields(plan, decision, control), (z.head.hvac_mode, z.head.setpoint))
        system = system_point(now, decision, control)
        self.timeline.add(now, system, zones)
        self.card_point = {"system": system, "zones": zones}  # recorded with the Decision sensor
        self.prediction = None
        self.prediction = self.engine.predict_ahead(snap, self._schedules, control=control, decision=decision)

    def card_data(self, zone_id: str | None) -> dict[str, Any]:
        """What the status cards draw: the timeline, the prediction and the natural change."""
        names = {z[CONF_ZONE_ID]: z.get(CONF_ZONE_NAME) or z[CONF_ZONE_ID] for z in self.zone_cfgs}
        cfgs = {z[CONF_ZONE_ID]: z for z in self.zone_cfgs}
        drift = self.data.drift if self.data else {}
        pred = self.prediction or {}
        zones = []
        for zid in self.engine.zone_ids:
            if zone_id is not None and zid != zone_id:
                continue
            zones.append(
                {
                    "id": zid,
                    "name": names.get(zid, zid),
                    "history": self.timeline.zones.get(zid, []),
                    "prediction": (pred.get("zones") or {}).get(zid),
                    "natural": [[int(t.timestamp()), round(v, 2)] for t, v in drift.get(zid) or []],
                    # the cards show the room's temperature live, between cycles
                    "temp_entity": cfgs.get(zid, {}).get(CONF_ROOM_TEMP),
                    "climate_entity": cfgs.get(zid, {}).get(CONF_CLIMATE),
                }
            )
        now = dt_util.now()
        return {
            "now": int(now.timestamp()),
            "control": self.controller.status(now),
            "zones": zones,
            "system": {"history": self.timeline.system, "prediction": pred.get("system")},
        }

    # -- control ------------------------------------------------------------------
    async def _act(self, result: CycleResult, snap: Snapshot, now: datetime) -> None:
        """Send the plan to the heads (only when control is on; see core/control.py for the rules)."""
        if not self.controller.enabled:
            return
        wants = {
            zid: Want(plan.hvac_mode, plan.setpoint, plan.temp is not None)
            for zid, plan in result.decision.zones.items()
        }
        heads = {}
        for z in snap.zones:
            st = self.hass.states.get(self._climate(z.zone_id))
            modes = tuple(st.attributes.get("hvac_modes") or ()) if st else ()
            heads[z.zone_id] = HeadNow(z.head.hvac_mode, z.head.setpoint, z.head.available, modes, z.head.step or 1.0)
        for cmd in self.controller.plan(now, wants, heads, self.control_settings):
            try:
                async with asyncio.timeout(60):
                    await self._send(cmd)
            except Exception as err:  # noqa: BLE001 - a failed command must never break the update
                _LOGGER.warning("Command to %s failed: %s", self._climate(cmd.zone_id), err)
                self.controller.failed(now, cmd, str(err) or type(err).__name__)
            else:
                self.controller.sent(now, cmd, wants[cmd.zone_id], heads[cmd.zone_id].setpoint)
        self.schedule_save()

    async def _send(self, cmd: Command) -> None:
        entity_id = self._climate(cmd.zone_id)
        ctx = Context()
        # Mode first (the valid setpoints can depend on the mode), then the temperature. Sensibo keeps
        # its old setpoint if the temperature follows a mode change at once (tested: 3 of 3 lost with no
        # gap, kept with 1 s), so wait MODE_GAP between them, and check that the temperature held.
        if cmd.mode is not None:
            await self.hass.services.async_call(
                "climate", "set_hvac_mode", {"entity_id": entity_id, "hvac_mode": cmd.mode}, blocking=True, context=ctx
            )
            if cmd.setpoint is not None and self.MODE_GAP:
                await asyncio.sleep(self.MODE_GAP)
        if cmd.setpoint is None:
            return
        for _ in range(2):
            before = self._head_setpoint(entity_id)
            await self.hass.services.async_call(
                "climate", "set_temperature", {"entity_id": entity_id, "temperature": cmd.setpoint}, blocking=True, context=ctx
            )
            if before is None or abs(before - cmd.setpoint) < 0.5:
                return
            await self._settled(entity_id, None)
            after = self._head_setpoint(entity_id)
            if after is None or abs(after - before) >= 0.01:  # it took (perhaps snapped to a value of its own)
                return
            _LOGGER.debug("%s kept %s after being asked for %s: asking again", entity_id, after, cmd.setpoint)

    def _head_setpoint(self, entity_id: str) -> float | None:
        st = self.hass.states.get(entity_id)
        try:
            return float(st.attributes["temperature"]) if st else None
        except (KeyError, TypeError, ValueError):
            return None

    async def _settled(self, entity_id: str, mode: str | None) -> None:
        """Wait until the head reports ``mode`` (if given) and nothing new for ``SETTLE_QUIET`` seconds,
        at most ``SETTLE_LIMIT`` seconds. Counts polls rather than reading the clock."""
        quiet = 0.0
        last = self.hass.states.get(entity_id)
        for _ in range(round(self.SETTLE_LIMIT / self.SETTLE_POLL) if self.SETTLE_LIMIT else 0):
            await asyncio.sleep(self.SETTLE_POLL)
            st = self.hass.states.get(entity_id)
            if st is not None and (last is None or st.last_updated != last.last_updated):
                last, quiet = st, 0.0
            else:
                quiet += self.SETTLE_POLL
            if (mode is None or (last is not None and last.state == mode)) and quiet >= self.SETTLE_QUIET:
                return

    def _climate(self, zone_id: str) -> str:
        return next(z[CONF_CLIMATE] for z in self.zone_cfgs if z[CONF_ZONE_ID] == zone_id)

    async def async_set_control(self, on: bool) -> None:
        self.controller.set_enabled(on, dt_util.now())
        self.engine.in_control = on
        await self._state_store.async_save(self._state_to_save())  # survive a restart straight away
        await self.async_refresh()  # act (or stop) now, not in 5 minutes

    async def async_resume_control(self) -> None:
        self.controller.resume(dt_util.now())
        await self.async_refresh()

    # -- actions ------------------------------------------------------------------
    def add_nudge(self, delta: float, hours: float, zone_id: str | None) -> None:
        self.engine.add_nudge(delta, hours, dt_util.now(), zone_id)
        self.schedule_save()

    def clear_nudges(self, zone_id: str | None) -> None:
        self.engine.clear_nudges(zone_id)
        self.schedule_save()

    def actual(self, zone_id: str) -> dict[str, Any]:
        zone = next(z for z in self.zone_cfgs if z[CONF_ZONE_ID] == zone_id)
        st = self.hass.states.get(zone[CONF_CLIMATE])
        if st is None:
            return {}
        return {"hvac_mode": st.state, "setpoint": st.attributes.get("temperature"), "fan_mode": st.attributes.get("fan_mode")}
