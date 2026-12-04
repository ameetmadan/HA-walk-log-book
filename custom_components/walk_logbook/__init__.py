"""Walk Logbook: automatic, zone-aware walk logging from a door, Wi-Fi and phone location."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import EVENT_TYPES
from .coordinator import WalkConfigEntry, WalkManager

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.BUTTON, Platform.DATETIME]


async def async_setup_entry(hass: HomeAssistant, entry: WalkConfigEntry) -> bool:
    """Set up one Walk Logbook from a config entry."""
    manager = WalkManager(hass, entry)
    await manager.async_start()
    entry.runtime_data = manager
    _remove_disabled_event_entities(hass, entry, manager)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WalkConfigEntry) -> bool:
    """Unload a config entry."""
    # Flush pending state to disk before the manager goes away.
    await entry.runtime_data._store.async_save(entry.runtime_data.engine.dump())  # noqa: SLF001
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _remove_disabled_event_entities(
    hass: HomeAssistant, entry: WalkConfigEntry, manager: WalkManager
) -> None:
    """Remove log/last entities for event types the user has since switched off."""
    registry = er.async_get(hass)
    enabled = set(manager.event_types)
    for ent in er.async_entries_for_config_entry(registry, entry.entry_id):
        for kind in EVENT_TYPES:
            if kind not in enabled and ent.unique_id in (
                f"{entry.entry_id}_log_{kind}",
                f"{entry.entry_id}_last_{kind}",
            ):
                registry.async_remove(ent.entity_id)
