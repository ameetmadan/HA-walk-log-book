"""Start / Finish / Cancel buttons."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import EVENT_ICONS
from .coordinator import WalkConfigEntry, WalkManager
from .entity import WalkEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WalkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    m = entry.runtime_data
    async_add_entities(
        [
            WalkButton(m, "start"),
            WalkButton(m, "finish"),
            WalkButton(m, "cancel"),
            WalkButton(m, "delete_last_walk"),
            *(LogEventButton(m, kind) for kind in m.event_types),
        ]
    )


class WalkButton(WalkEntity, ButtonEntity):
    """One manual control."""

    def __init__(self, manager: WalkManager, action: str) -> None:
        super().__init__(manager, action)
        self._action = action

    async def async_press(self) -> None:
        getattr(self.manager, self._action)()


class LogEventButton(WalkEntity, ButtonEntity):
    """One-tap "pee / poop / food ..." logger."""

    def __init__(self, manager: WalkManager, kind: str) -> None:
        super().__init__(manager, f"log_{kind}")
        self._kind = kind
        self._attr_icon = EVENT_ICONS[kind]

    async def async_press(self) -> None:
        self.manager.log_event(self._kind)
