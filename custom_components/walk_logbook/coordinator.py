"""Home Assistant glue around :class:`~.engine.WalkEngine`."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.components.zone import in_zone
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DEPARTURE_DELAY,
    CONF_DOOR,
    CONF_DOOR_WINDOW,
    CONF_EVENT_TYPES,
    CONF_HOME_SSIDS,
    CONF_MAX_WALK,
    CONF_MIN_WALK,
    CONF_NOTIFY,
    CONF_PHONE,
    CONF_RETURN_DELAY,
    CONF_SSID_SENSOR,
    CONF_ZONE,
    DEFAULTS,
    DOMAIN,
    EVENT_PET,
    EVENT_WALK,
    EVENT_WALK_DELETED,
)
from .engine import (
    SOURCE_AUTO,
    SOURCE_BACKFILL,
    SOURCE_MANUAL,
    Effect,
    Settings,
    Walk,
    WalkEngine,
    WalkError,
)

_LOGGER = logging.getLogger(__name__)
STORAGE_VERSION = 1

type WalkConfigEntry = ConfigEntry[WalkManager]


def _local(ts: float) -> datetime:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts))


def _to_ts(value: datetime) -> float:
    """POSIX timestamp; a naive datetime is read in Home Assistant's time zone."""
    return dt_util.as_utc(value).timestamp()


class WalkManager:
    """Owns the engine, persistence, subscriptions and the notification side effects."""

    def __init__(self, hass: HomeAssistant, entry: WalkConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.conf: dict[str, Any] = {**DEFAULTS, **entry.data, **entry.options}
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._listeners: list[Callable[[], None]] = []
        self._unsub_timer: Callable[[], None] | None = None
        self.engine = WalkEngine(self._settings(), self._zone_probe)

    # ------------------------------------------------------------------ setup

    def _settings(self) -> Settings:
        c = self.conf
        return Settings(
            home_ssids=frozenset(c.get(CONF_HOME_SSIDS, [])),
            require_door=bool(c.get(CONF_DOOR)),
            departure_delay=int(c[CONF_DEPARTURE_DELAY]),
            return_delay=int(c[CONF_RETURN_DELAY]),
            door_window=int(c[CONF_DOOR_WINDOW]) * 60,
            min_duration=int(c[CONF_MIN_WALK]) * 60,
            max_duration=int(c[CONF_MAX_WALK]) * 60,
        )

    async def async_start(self) -> None:
        """Load saved state, subscribe to sources, and read the current Wi-Fi."""
        self.engine.state = WalkEngine.load_state(await self._store.async_load())
        c = self.conf

        watched = [c[CONF_SSID_SENSOR], c[CONF_PHONE]]
        if c.get(CONF_ZONE):
            watched.append(c[CONF_ZONE])
        self.entry.async_on_unload(
            async_track_state_change_event(self.hass, watched, self._handle_change)
        )
        if c.get(CONF_DOOR):
            self.entry.async_on_unload(
                async_track_state_change_event(self.hass, [c[CONF_DOOR]], self._handle_door)
            )
        self.entry.async_on_unload(
            async_track_time_change(self.hass, self._handle_midnight, hour=0, minute=0, second=5)
        )
        self.entry.async_on_unload(self._cancel_timer)

        ssid = self.hass.states.get(c[CONF_SSID_SENSOR])
        effects = self.engine.on_ssid(ssid.state if ssid else None, self._now(), initial=True)
        self._process(effects)

    # --------------------------------------------------------------- helpers

    @staticmethod
    def _now() -> float:
        return dt_util.utcnow().timestamp()

    def _zone_probe(self) -> bool | None:
        zone_id = self.conf.get(CONF_ZONE)
        if not zone_id:
            return True
        zone = self.hass.states.get(zone_id)
        phone = self.hass.states.get(self.conf[CONF_PHONE])
        if zone is None or phone is None:
            return None
        lat = phone.attributes.get("latitude")
        lon = phone.attributes.get("longitude")
        if lat is None or lon is None:
            return None
        accuracy = phone.attributes.get("gps_accuracy") or 0
        try:
            return in_zone(zone, float(lat), float(lon), float(accuracy))
        except (TypeError, ValueError):
            return None

    # ----------------------------------------------------------- subscriptions

    @callback
    def _handle_change(self, event: Event[EventStateChangedData]) -> None:
        now = self._now()
        if event.data["entity_id"] == self.conf[CONF_SSID_SENSOR]:
            new = event.data["new_state"]
            effects = self.engine.on_ssid(new.state if new else None, now)
        else:
            effects = self.engine.on_location(now)
        self._process(effects)

    @callback
    def _handle_door(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if new is not None and new.state == "on" and (old is None or old.state == "off"):
            self.engine.on_door_opened(self._now())
            self._process([])

    @callback
    def _handle_midnight(self, _now: datetime) -> None:
        self._notify_entities()

    @callback
    def _handle_timer(self, _when: datetime) -> None:
        self._unsub_timer = None
        self._process(self.engine.tick(self._now()))

    # ------------------------------------------------------------ side effects

    @callback
    def _process(self, effects: list[Effect]) -> None:
        for effect in effects:
            if effect.kind == "completed" and effect.walk:
                self._log(effect.walk)
                if effect.automatic:
                    self._send_end_notification(effect.walk)
            elif effect.kind == "started" and effect.source == SOURCE_AUTO:
                self._send_start_notification(effect.start or self._now())
        self._reschedule()
        self._store.async_delay_save(self.engine.dump, 5)
        self._notify_entities()

    def _reschedule(self) -> None:
        self._cancel_timer()
        deadline = self.engine.next_deadline()
        if deadline is not None:
            self._unsub_timer = async_track_point_in_utc_time(
                self.hass, self._handle_timer, dt_util.utc_from_timestamp(deadline + 0.5)
            )

    @callback
    def _cancel_timer(self) -> None:
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None

    def _status_entity_id(self) -> str | None:
        return er.async_get(self.hass).async_get_entity_id(
            "binary_sensor", DOMAIN, f"{self.entry.entry_id}_active"
        )

    def _log(self, walk: Walk) -> None:
        start, end = _local(walk.start), _local(walk.end)
        minutes = round(walk.duration / 60)
        how = {
            SOURCE_AUTO: "detected automatically",
            SOURCE_MANUAL: "confirmed manually",
            SOURCE_BACKFILL: "added manually",
        }.get(walk.source, walk.source)
        message = (
            f"{start:%d %b %H:%M}–{end:%H:%M} · {minutes} min ({how})"
        )
        self.hass.bus.async_fire(
            EVENT_WALK,
            {
                "name": self.entry.title,
                "message": message,
                "entity_id": self._status_entity_id(),
                "start": start.isoformat(),
                "end": end.isoformat(),
                "duration_minutes": minutes,
                "source": walk.source,
            },
        )

    def _send_start_notification(self, start: float) -> None:
        self._send_notification(
            f"{self.entry.title} started",
            f"Started tracking at {_local(start):%H:%M}. If this isn't a walk, press Cancel.",
        )

    def _send_end_notification(self, walk: Walk) -> None:
        start, end = _local(walk.start), _local(walk.end)
        self._send_notification(
            f"{self.entry.title} finished",
            f"Walk logged: {start:%H:%M}–{end:%H:%M} · {round(walk.duration / 60)} min.",
        )

    def _send_notification(self, title: str, message: str) -> None:
        target = self.conf.get(CONF_NOTIFY)
        if not target:
            return
        self.entry.async_create_background_task(
            self.hass, self._async_notify(target, title, message), f"{DOMAIN}_notify"
        )

    async def _async_notify(self, target: str, title: str, message: str) -> None:
        try:
            await self.hass.services.async_call(
                "notify",
                "send_message",
                {"entity_id": target, "title": title, "message": message},
                blocking=True,
            )
        except Exception:  # noqa: BLE001 - a failed notification must never break tracking
            _LOGGER.warning("Could not send notification via %s", target, exc_info=True)

    # --------------------------------------------------------------- entities

    def add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        """Register an entity update callback; returns an unsubscribe function."""
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    @callback
    def _notify_entities(self) -> None:
        for update in list(self._listeners):
            update()

    # --------------------------------------------------------- user actions

    def _guard(self, fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except WalkError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key=err.reason
            ) from err

    @callback
    def start(self) -> None:
        """Start a walk by hand."""
        self._process(self._guard(lambda: self.engine.start_manual(self._now())))

    @callback
    def finish(self) -> None:
        """Finish a walk by hand."""
        self._process(self._guard(lambda: self.engine.finish_manual(self._now())))

    @callback
    def cancel(self) -> None:
        """Cancel the running walk without logging it."""
        self._process(self._guard(self.engine.cancel))

    @callback
    def set_start(self, start: datetime) -> None:
        """Change the start time of the running walk."""
        self._process(self._guard(lambda: self.engine.set_start(_to_ts(start), self._now())))

    @callback
    def add_walk(self, start: datetime, end: datetime) -> None:
        """Backfill a walk."""
        walk = self._guard(lambda: self.engine.add_walk(_to_ts(start), _to_ts(end)))
        self._log(walk)
        self._process([])

    @callback
    def delete_last_walk(self) -> None:
        """Undo the latest completed walk without changing active tracking."""
        walk = self._guard(self.engine.delete_last_walk)
        self._process([])
        self.hass.bus.async_fire(
            EVENT_WALK_DELETED,
            {
                "name": self.entry.title,
                "message": f"Walk removed: {_local(walk.start):%d %b %H:%M}",
                "entity_id": self._status_entity_id(),
                "start": _local(walk.start).isoformat(),
                "end": _local(walk.end).isoformat(),
                "duration_minutes": round(walk.duration / 60),
                "source": walk.source,
            },
        )

    @property
    def event_types(self) -> list[str]:
        """Quick-log event types enabled for this entry."""
        return list(self.conf.get(CONF_EVENT_TYPES, []))

    @callback
    def log_event(self, kind: str, when: datetime | None = None) -> None:
        """Quick-log a pet event (pee, poop, food, ...), now or at ``when``."""
        if kind not in self.event_types:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="event_not_tracked",
                translation_placeholders={"event_type": kind},
            )
        ts = _to_ts(when) if when else self._now()
        self.engine.log_pet_event(kind, ts)
        label = kind.capitalize()
        suffix = f" at {_local(ts):%d %b %H:%M}" if when else ""
        self.hass.bus.async_fire(
            EVENT_PET,
            {
                "name": self.entry.title,
                "message": f"{label} logged{suffix}",
                "entity_id": self._status_entity_id(),
                "event_type": kind,
                "time": _local(ts).isoformat(),
            },
        )
        self._process([])

    def last_event(self, kind: str) -> float | None:
        """Timestamp of the most recent event of this kind."""
        for e in reversed(self.engine.state.pet_events):
            if e.kind == kind:
                return e.ts
        return None

    def event_count(self, kind: str, *, days: int = 1) -> int:
        """How many events of this kind in the last ``days`` calendar days (1 = today)."""
        cutoff = dt_util.start_of_local_day() - timedelta(days=days - 1)
        return sum(
            1 for e in self.engine.state.pet_events if e.kind == kind and _local(e.ts) >= cutoff
        )

    # ------------------------------------------------------- derived values

    def walks_today(self) -> list[Walk]:
        """Walks that ended today (local time)."""
        today = dt_util.now().date()
        return [w for w in self.engine.state.history if _local(w.end).date() == today]
