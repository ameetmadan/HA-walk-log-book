"""Constants for Walk Logbook."""

from __future__ import annotations

DOMAIN = "walk_logbook"

CONF_PHONE = "phone_tracker"
CONF_SSID_SENSOR = "ssid_sensor"
CONF_HOME_SSIDS = "home_ssids"
CONF_DOOR = "door_sensor"
CONF_ZONE = "zone"
CONF_NOTIFY = "notify_entity"
CONF_DEPARTURE_DELAY = "departure_delay"  # seconds
CONF_RETURN_DELAY = "return_delay"  # seconds
CONF_DOOR_WINDOW = "door_window"  # minutes
CONF_MIN_WALK = "min_walk"  # minutes
CONF_MAX_WALK = "max_walk"  # minutes
CONF_EVENT_TYPES = "event_types"

# Quick-log event types. Order = display order. Add a key here + translations/icon to extend.
EVENT_TYPES = ["pee", "poop", "food", "water", "medicine", "treat"]
DEFAULT_EVENT_TYPES = ["pee", "poop", "food", "water"]
EVENT_ICONS = {
    "pee": "mdi:water",
    "poop": "mdi:emoticon-poop",
    "food": "mdi:food-drumstick",
    "water": "mdi:cup-water",
    "medicine": "mdi:pill",
    "treat": "mdi:bone",
}

DEFAULTS = {
    CONF_EVENT_TYPES: DEFAULT_EVENT_TYPES,
    CONF_DEPARTURE_DELAY: 60,
    CONF_RETURN_DELAY: 60,
    CONF_DOOR_WINDOW: 11,
    CONF_MIN_WALK: 2,
    CONF_MAX_WALK: 180,
}

EVENT_WALK = f"{DOMAIN}_walk"
EVENT_PET = f"{DOMAIN}_event"

SERVICE_ADD_WALK = "add_walk"
SERVICE_LOG_EVENT = "log_event"
SERVICE_SET_START = "set_start_time"
ATTR_EVENT_TYPE = "event_type"
ATTR_TIME = "time"
ATTR_START = "start"
ATTR_END = "end"

EVENT_WALK_DELETED = "walk_logbook_walk_deleted"
