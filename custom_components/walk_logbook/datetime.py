"""Editable start time of the walk in progress."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import WalkConfigEntry, WalkManager
from .entity import WalkEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WalkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the start-time entity."""
    async_add_entities([WalkStartTime(entry.runtime_data)])


class WalkStartTime(WalkEntity, DateTimeEntity):
    """When the running walk began; change it to correct a late auto-detected start."""

    _attr_icon = "mdi:clock-start"

    def __init__(self, manager: WalkManager) -> None:
        super().__init__(manager, "start_time")

    @property
    def available(self) -> bool:
        """Only meaningful while a walk is being tracked."""
        return self.manager.engine.state.tracking

    @property
    def native_value(self) -> datetime | None:
        departed = self.manager.engine.state.departed
        return dt_util.utc_from_timestamp(departed) if departed is not None else None

    async def async_set_value(self, value: datetime) -> None:
        self.manager.set_start(value)
