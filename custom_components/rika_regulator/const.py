"""Constants for RIKA Regulator."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "rika_regulator"

CONF_CLIMATE = "climate_entity"
CONF_POWER = "power_entity"
CONF_STATUS = "status_entity"
CONF_ROOM_TEMP = "room_temperature_entity"
CONF_OUTDOOR_TEMP = "outdoor_temperature_entity"
CONF_SCHEDULE = "schedule_entity"
CONF_REMOTE_WORK_END = "remote_work_end"
CONF_BOOST_DURATION = "boost_duration"
CONF_NOTIFICATIONS = "notifications"
CONF_SCHEDULE_DAY = "schedule_{}"  # built-in schedule, one text per day

DEFAULT_NAME = "RIKA"
DEFAULT_REMOTE_WORK_END = "17:30:00"
DEFAULT_BOOST_DURATION = 30  # minutes
DEFAULT_NOTIFICATIONS = True
DEFAULT_FIRENET_MAX_H = 3.0
#: In Away mode a FireNet change keeps priority this long (not cut by the schedule).
AWAY_FIRENET_MAX_H = 24.0
DEFAULT_PREHEAT_MAX_LEAD_H = 3.0

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.SELECT,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.DATETIME,
]

TICK_SECONDS = 60
RISE_MAX_S = 4 * 3600  # a rise is analysed at most 4 h after ignition
USER_COMMAND_RESYNC_S = 90
COMMAND_DELAY_S = 5
STORAGE_VERSION = 1

SIGNAL_UPDATE = f"{DOMAIN}_update_{{}}"
EVENT_FIRENET_PRIORITY = f"{DOMAIN}_firenet_priority"

# Suffixes used to suggest the Rika Firenet entities of the selected stove.
SUGGEST_POWER_SUFFIX = "heating_power"
SUGGEST_STATUS_SUFFIX = "stove_status"
SUGGEST_ROOM_TEMP_SUFFIX = "room_temperature"

# Regulation states (sensor, enum)
STATE_STOPPED = "stopped"
STATE_DISABLED = "disabled"
STATE_FIRENET = "firenet_priority"
STATE_IGNITION = "ignition"
STATE_HEATING = "heating"
STATE_CLEANING = "cleaning"
STATE_SHUTDOWN = "shutdown"
STATE_WAITING = "waiting"
STATE_STOVE_OTHER = "stove_other"
STATE_STOVE_UNAVAILABLE = "unavailable"
REGULATION_STATES = [
    STATE_STOPPED,
    STATE_DISABLED,
    STATE_FIRENET,
    STATE_IGNITION,
    STATE_HEATING,
    STATE_CLEANING,
    STATE_SHUTDOWN,
    STATE_WAITING,
    STATE_STOVE_OTHER,
    STATE_STOVE_UNAVAILABLE,
]
