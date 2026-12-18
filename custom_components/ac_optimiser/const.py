"""Constants for the AC Optimiser integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "ac_optimiser"
VERSION = "0.6.0b3"

UPDATE_INTERVAL = timedelta(minutes=5)
FORECAST_REFRESH = timedelta(minutes=30)
SCHEDULE_REFRESH = timedelta(minutes=30)

# Config entry data keys
CONF_WEATHER = "weather"
CONF_OUTDOOR_TEMP = "outdoor_temp"
CONF_PRESENCE = "presence"
CONF_ARRIVING = "arriving"
CONF_GRID_POWER = "grid_power"
CONF_GRID_INVERT = "grid_invert"
CONF_PV_POWER = "pv_power"
CONF_BATTERY_SOC = "battery_soc"
CONF_BATTERY_CHARGE = "battery_charge_power"
CONF_BATTERY_DISCHARGE = "battery_discharge_power"
CONF_AC_POWER = "ac_power"
CONF_IMPORT_PRICE = "import_price"
CONF_FEED_IN_PRICE = "feed_in_price"
CONF_FEED_IN_FORECAST = "feed_in_forecast"
CONF_IMPORT_FORECAST = "import_forecast"
CONF_ZONES = "zones"  # pre-1.2 entries kept zones in entry.data; now one subentry each
SUBENTRY_ZONE = "zone"

# Zone keys
CONF_ZONE_NAME = "name"
CONF_ZONE_ID = "zone_id"
CONF_CLIMATE = "climate"
CONF_ROOM_TEMP = "room_temp"
CONF_ROOM_HUMIDITY = "room_humidity"
CONF_SCHEDULE = "schedule"
CONF_WEIGHT = "weight"
CONF_ADD_ANOTHER = "add_another"

# Options
OPT_IDEAL = "ideal_temperature"
OPT_DEFAULT_LOW = "default_low"
OPT_DEFAULT_HIGH = "default_high"
OPT_AWAY_WIDEN = "away_widen"
OPT_RECOVER = "recover"
OPT_HOME_TOLERANCE = "home_tolerance"
OPT_DRY_ON = "dry_on"
OPT_DRY_OFF = "dry_off"
OPT_SOAK_SHIFT = "soak_shift"
OPT_NUDGE_HOURS = "nudge_hours"
OPT_AC_STANDBY_W = "ac_standby_override_w"  # unset: measured (the old "ac_standby_w" is ignored)
OPT_MANUAL_PAUSE_H = "manual_pause_hours"
OPT_PRICE_SHIFT = "price_shift"

DEFAULT_OPTIONS = {
    OPT_IDEAL: 21.0,
    OPT_DEFAULT_LOW: 18.0,
    OPT_DEFAULT_HIGH: 26.0,
    OPT_AWAY_WIDEN: 3.0,
    OPT_RECOVER: 1.0,
    OPT_HOME_TOLERANCE: 0.0,
    OPT_DRY_ON: 65.0,
    OPT_DRY_OFF: 58.0,
    OPT_SOAK_SHIFT: 1.5,
    OPT_NUDGE_HOURS: 3.0,
    OPT_MANUAL_PAUSE_H: 2.0,
    OPT_PRICE_SHIFT: True,
}

SERVICE_NUDGE = "nudge"
SERVICE_CLEAR_NUDGES = "clear_nudges"
ATTR_DELTA = "delta"
ATTR_HOURS = "hours"
ATTR_ZONE = "zone"
