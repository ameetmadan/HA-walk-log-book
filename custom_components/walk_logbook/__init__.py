"""Walk Logbook: automatic, zone-aware walk logging from a door, Wi-Fi and phone location."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import WalkConfigEntry, WalkManager

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.BUTTON]


async def async_setup_entry(hass: HomeAssistant, entry: WalkConfigEntry) -> bool:
    """Set up one Walk Logbook from a config entry."""
    manager = WalkManager(hass, entry)
    await manager.async_start()
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WalkConfigEntry) -> bool:
    """Unload a config entry."""
    # Flush pending state to disk before the manager goes away.
    await entry.runtime_data._store.async_save(entry.runtime_data.engine.dump())  # noqa: SLF001
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
