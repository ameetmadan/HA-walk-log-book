"""Describe walk events in the Home Assistant Logbook."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.logbook import (
    LOGBOOK_ENTRY_ENTITY_ID,
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
)
from homeassistant.core import Event, HomeAssistant, callback

from .const import DOMAIN, EVENT_PET, EVENT_WALK, EVENT_WALK_DELETED


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[[str, str, Callable[[Event], dict[str, Any]]], None],
) -> None:
    """Register logbook descriptions for walks and pet events."""

    @callback
    def _describe(event: Event) -> dict[str, Any]:
        data = event.data
        return {
            LOGBOOK_ENTRY_NAME: data.get("name", "Walk"),
            LOGBOOK_ENTRY_MESSAGE: data.get("message", ""),
            LOGBOOK_ENTRY_ENTITY_ID: data.get("entity_id"),
        }

    async_describe_event(DOMAIN, EVENT_WALK, _describe)
    async_describe_event(DOMAIN, EVENT_PET, _describe)
    async_describe_event(DOMAIN, EVENT_WALK_DELETED, _describe)
