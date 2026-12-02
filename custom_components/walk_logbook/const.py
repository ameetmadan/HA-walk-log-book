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

DEFAULTS = {
    CONF_DEPARTURE_DELAY: 60,
    CONF_RETURN_DELAY: 60,
    CONF_DOOR_WINDOW: 11,
    CONF_MIN_WALK: 2,
    CONF_MAX_WALK: 180,
}

EVENT_WALK = f"{DOMAIN}_walk"

SERVICE_ADD_WALK = "add_walk"
ATTR_START = "start"
ATTR_END = "end"
