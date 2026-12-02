"""Shared entity base."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .coordinator import WalkManager


class WalkEntity(Entity):
    """Base class: pushes updates from the manager, no polling."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: WalkManager, key: str) -> None:
        self.manager = manager
        entry = manager.entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Subscribe to manager updates."""
        self.async_on_remove(self.manager.add_listener(self._manager_updated))

    @callback
    def _manager_updated(self) -> None:
        self.async_write_ha_state()
