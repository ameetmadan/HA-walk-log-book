"""Summary sensors."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import EVENT_ICONS
from .coordinator import WalkConfigEntry, WalkManager
from .entity import WalkEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WalkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    m = entry.runtime_data
    async_add_entities(
        [
            LastWalkSensor(m),
            LastWalkDurationSensor(m),
            WalksTodaySensor(m),
            WalkTimeTodaySensor(m),
            *(LastEventSensor(m, kind) for kind in m.event_types),
        ]
    )


def _minutes(seconds: float) -> float:
    return round(seconds / 60, 1)


class LastWalkSensor(WalkEntity, SensorEntity):
    """When the most recent walk ended; details in attributes."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:dog-side"

    def __init__(self, manager: WalkManager) -> None:
        super().__init__(manager, "last_walk")

    @property
    def native_value(self) -> datetime | None:
        h = self.manager.engine.state.history
        return dt_util.utc_from_timestamp(h[-1].end) if h else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        h = self.manager.engine.state.history
        if not h:
            return {}
        w = h[-1]
        start, end = (dt_util.as_local(dt_util.utc_from_timestamp(t)) for t in (w.start, w.end))
        return {
            "started": start.isoformat(),
            "duration_minutes": _minutes(w.duration),
            "source": w.source,
            "summary": f"{start:%d %b %H:%M}–{end:%H:%M} · {round(w.duration / 60)} min",
        }


class LastWalkDurationSensor(WalkEntity, SensorEntity):
    """Duration of the most recent walk."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_display_precision = 0

    def __init__(self, manager: WalkManager) -> None:
        super().__init__(manager, "last_walk_duration")

    @property
    def native_value(self) -> float | None:
        h = self.manager.engine.state.history
        return _minutes(h[-1].duration) if h else None


class WalksTodaySensor(WalkEntity, SensorEntity):
    """Number of walks completed today."""

    _attr_icon = "mdi:counter"

    def __init__(self, manager: WalkManager) -> None:
        super().__init__(manager, "walks_today")

    @property
    def native_value(self) -> int:
        return len(self.manager.walks_today())


class WalkTimeTodaySensor(WalkEntity, SensorEntity):
    """Total minutes walked today."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_display_precision = 0

    def __init__(self, manager: WalkManager) -> None:
        super().__init__(manager, "walk_time_today")

    @property
    def native_value(self) -> float:
        return _minutes(sum(w.duration for w in self.manager.walks_today()))


class LastEventSensor(WalkEntity, SensorEntity):
    """When a quick-log event (pee, poop, ...) last happened; counts in attributes."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, manager: WalkManager, kind: str) -> None:
        super().__init__(manager, f"last_{kind}")
        self._kind = kind
        self._attr_icon = EVENT_ICONS[kind]

    @property
    def native_value(self) -> datetime | None:
        ts = self.manager.last_event(self._kind)
        return dt_util.utc_from_timestamp(ts) if ts is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "today": self.manager.event_count(self._kind, days=1),
            "last_7_days": self.manager.event_count(self._kind, days=7),
        }
