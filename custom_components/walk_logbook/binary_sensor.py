"""Walk-in-progress binary sensor (also the target of the add_walk service)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.config_validation import datetime as cv_datetime
from homeassistant.util import dt as dt_util

from .compat import vol
from .const import (
    ATTR_END,
    ATTR_EVENT_TYPE,
    ATTR_START,
    ATTR_TIME,
    EVENT_TYPES,
    SERVICE_ADD_WALK,
    SERVICE_LOG_EVENT,
)
from .coordinator import WalkConfigEntry
from .entity import WalkEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WalkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensor and register the entity service."""
    async_add_entities([WalkActiveBinarySensor(entry.runtime_data)])
    entity_platform.async_get_current_platform().async_register_entity_service(
        SERVICE_ADD_WALK,
        {vol.Required(ATTR_START): cv_datetime, vol.Required(ATTR_END): cv_datetime},
        "async_add_walk",
    )
    entity_platform.async_get_current_platform().async_register_entity_service(
        "edit_last_walk",
        {vol.Optional(ATTR_START): cv_datetime, vol.Required(ATTR_END): cv_datetime},
        "async_edit_last_walk",
    )
    entity_platform.async_get_current_platform().async_register_entity_service(
        SERVICE_LOG_EVENT,
        {vol.Required(ATTR_EVENT_TYPE): vol.In(EVENT_TYPES), vol.Optional(ATTR_TIME): cv_datetime},
        "async_log_event",
    )


class WalkActiveBinarySensor(WalkEntity, BinarySensorEntity):
    """On while a walk is being tracked."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_icon = "mdi:dog-side"

    def __init__(self, manager) -> None:
        super().__init__(manager, "active")

    @property
    def is_on(self) -> bool:
        return self.manager.engine.state.tracking

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self.manager.engine.state
        attrs: dict[str, Any] = {"started": None, "source": None}
        if s.tracking and s.departed is not None:
            attrs["started"] = dt_util.utc_from_timestamp(s.departed).isoformat()
            attrs["source"] = "manual" if s.manual else "auto"
        attrs["excluded"] = s.excluded
        attrs["excluded_reason"] = s.excluded_reason
        return attrs

    async def async_add_walk(self, start, end) -> None:
        """Entity service: backfill a walk."""
        self.manager.add_walk(start, end)

    async def async_edit_last_walk(self, end, start=None) -> None:
        """Correct the latest recorded walk."""
        self.manager.edit_last_walk(end, start)

    async def async_log_event(self, event_type: str, time=None) -> None:
        """Entity service: log a pet event now or at ``time``."""
        self.manager.log_event(event_type, time)
