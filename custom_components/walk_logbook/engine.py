"""Walk detection state machine.

Deliberately free of Home Assistant imports so it can be unit-tested with plain
Python. The Home Assistant glue (``coordinator.py``) feeds it events and
schedules a wake-up for ``next_deadline()``.

Detection rule (the same one the original hand-written automation used):

* **Start**   door opened, then the phone has been off every home Wi-Fi
              network for ``departure_delay`` seconds (and, if a zone is
              configured, the phone is still inside that zone).
* **Exclude** while a walk is running, any location report outside the zone
              marks the *whole* outing as "not a walk" (unknown location is ignored).
* **Finish**  the phone has been back on a home Wi-Fi network for
              ``return_delay`` seconds. Walks shorter than ``min_duration`` or
              longer than ``max_duration`` are discarded.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

SOURCE_AUTO = "auto"
SOURCE_MANUAL = "manual"
SOURCE_BACKFILL = "backfill"

EXCLUDED_LEFT_ZONE = "left_zone"
EXCLUDED_TOO_LONG = "too_long"

MAX_HISTORY = 200
MAX_PET_EVENTS = 500

# Wi-Fi sensor states that mean "no usable information", not "away".
# (Android reports "<unknown ssid>" when location permission is missing.)
_UNKNOWN_STATES = frozenset({"", "unknown", "unavailable", "none", "<unknown ssid>"})


@dataclass(frozen=True)
class Settings:
    """Tunable behaviour. Times are in seconds."""

    home_ssids: frozenset[str] = frozenset()
    require_door: bool = True
    departure_delay: int = 60
    return_delay: int = 60
    door_window: int = 660
    min_duration: int = 120
    max_duration: int = 10800


@dataclass
class Walk:
    """One completed walk."""

    start: float
    end: float
    source: str

    @property
    def duration(self) -> int:
        """Duration in whole seconds."""
        return max(0, int(self.end - self.start))


@dataclass
class PetEvent:
    """A quick-logged event such as pee, poop or a meal."""

    ts: float
    kind: str


@dataclass
class Effect:
    """Something the Home Assistant glue should react to."""

    kind: str  # "started" | "completed" | "cancelled" | "discarded"
    walk: Walk | None = None
    start: float | None = None
    source: str | None = None
    reason: str | None = None
    automatic: bool = False  # "completed" only: ended by Wi-Fi return, not a button press


class WalkError(Exception):
    """Raised for a rejected manual action; ``reason`` is a stable slug."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class State:
    """Everything that must survive a restart."""

    tracking: bool = False
    manual: bool = False
    excluded: bool = False
    excluded_reason: str | None = None
    departed: float | None = None
    door_opened: float | None = None
    history: list[Walk] = field(default_factory=list)
    pet_events: list[PetEvent] = field(default_factory=list)


def _is_away(ssid: str | None, home: frozenset[str]) -> bool | None:
    """True/False for away/home, None when the sensor gives no information."""
    if ssid is None or ssid.strip().lower() in _UNKNOWN_STATES:
        return None
    return ssid not in home


class WalkEngine:
    """Pure state machine. All times are POSIX timestamps (seconds)."""

    def __init__(
        self,
        settings: Settings,
        zone_probe: Callable[[], bool | None],
        state: State | None = None,
    ) -> None:
        self.settings = settings
        # True: phone inside zone. False: outside. None: unknown/unverifiable.
        self._zone_probe = zone_probe
        self.state = state or State()
        # Volatile (re-derived after a restart, never persisted)
        self._away_since: float | None = None
        self._home_since: float | None = None
        self._departure_pending = False
        self._ssid_away: bool | None = None

    # ------------------------------------------------------------------ input

    def on_door_opened(self, now: float) -> None:
        """The door sensor went from closed to open."""
        self.state.door_opened = now

    def on_ssid(self, ssid: str | None, now: float, *, initial: bool = False) -> list[Effect]:
        """The phone's Wi-Fi SSID sensor changed (or was first read)."""
        away = _is_away(ssid, self.settings.home_ssids)
        if away is None or away == self._ssid_away:
            return self.tick(now)
        self._ssid_away = away
        if away:
            self._home_since = None
            self._away_since = now
            # A restart while already away must never start a walk.
            self._departure_pending = not initial
        else:
            self._away_since = None
            self._departure_pending = False
            self._home_since = now
        return self.tick(now)

    def on_location(self, now: float) -> list[Effect]:
        """The phone's location (or the zone itself) changed."""
        return self.tick(now)

    # ----------------------------------------------------------- user actions

    def start_manual(self, now: float) -> list[Effect]:
        """User pressed *Start walk*."""
        if self.state.tracking:
            raise WalkError("already_tracking")
        if self._zone_probe() is not True:
            raise WalkError("outside_zone")
        self._begin(now, manual=True)
        # Auto-finish only on a *fresh* return to home Wi-Fi.
        self._home_since = None
        return [Effect("started", start=now, source=SOURCE_MANUAL)]

    def finish_manual(self, now: float) -> list[Effect]:
        """User pressed *Finish walk*; logs it unless the outing is excluded."""
        if not self.state.tracking:
            raise WalkError("not_tracking")
        self._refresh_exclusion(now)
        effects: list[Effect]
        if self.state.excluded:
            effects = [Effect("discarded", reason=self.state.excluded_reason)]
        else:
            walk = Walk(self.state.departed or now, now, SOURCE_MANUAL)
            self._record(walk)
            effects = [Effect("completed", walk=walk)]
        self._clear()
        return effects

    def cancel(self) -> list[Effect]:
        """User pressed *Cancel*: forget the running outing without logging."""
        if not self.state.tracking:
            raise WalkError("not_tracking")
        self._clear()
        return [Effect("cancelled")]

    def set_start(self, start: float, now: float) -> list[Effect]:
        """Correct when the running walk began (e.g. auto-detection lagged behind).

        The new start may be earlier or later than the current one, but not in the future.
        """
        if not self.state.tracking:
            raise WalkError("not_tracking")
        if start > now:
            raise WalkError("start_in_future")
        s = self.state
        s.departed = start
        # A "too long" exclusion only reflected the old start; tick() re-applies it if still true.
        if s.excluded_reason == EXCLUDED_TOO_LONG:
            s.excluded = False
            s.excluded_reason = None
        return self.tick(now)

    def add_walk(self, start: float, end: float) -> Walk:
        """Backfill a walk after the fact."""
        if end <= start:
            raise WalkError("end_before_start")
        walk = Walk(start, end, SOURCE_BACKFILL)
        self._record(walk)
        return walk

    def delete_last_walk(self) -> Walk:
        """Remove the completed walk with the latest start time."""
        if not self.state.history:
            raise WalkError("no_walks")
        return self.state.history.pop()

    def log_pet_event(self, kind: str, ts: float) -> PetEvent:
        """Record a quick-log event (pee, poop, food, ...)."""
        event = PetEvent(ts, kind)
        events = self.state.pet_events
        events.append(event)
        events.sort(key=lambda e: e.ts)
        del events[:-MAX_PET_EVENTS]
        return event

    # ------------------------------------------------------------------ clock

    def tick(self, now: float) -> list[Effect]:
        """Advance time-based rules. Safe to call as often as you like."""
        s, cfg = self.state, self.settings
        effects: list[Effect] = []

        # 1. Auto-start
        if (
            self._departure_pending
            and not s.tracking
            and self._away_since is not None
            and now - self._away_since >= cfg.departure_delay
        ):
            self._departure_pending = False  # decide once per absence
            door_ok = not cfg.require_door or (
                s.door_opened is not None and 0 <= now - s.door_opened <= cfg.door_window
            )
            if door_ok and self._zone_probe() is True:
                self._begin(self._away_since, manual=False)
                effects.append(Effect("started", start=self._away_since, source=SOURCE_AUTO))

        # 2. Exclusion + stale protection
        if s.tracking:
            self._refresh_exclusion(now)
            if s.departed is not None and now - s.departed > cfg.max_duration:
                self._exclude(EXCLUDED_TOO_LONG)

        # 3. Auto-finish
        if (
            s.tracking
            and self._ssid_away is False
            and self._home_since is not None
            and now - self._home_since >= cfg.return_delay
        ):
            end = self._home_since
            start = s.departed if s.departed is not None else end
            walk = Walk(start, end, SOURCE_MANUAL if s.manual else SOURCE_AUTO)
            if not s.excluded and cfg.min_duration <= walk.duration <= cfg.max_duration:
                self._record(walk)
                effects.append(Effect("completed", walk=walk, automatic=True))
            else:
                reason = s.excluded_reason or (
                    "too_short" if walk.duration < cfg.min_duration else EXCLUDED_TOO_LONG
                )
                effects.append(Effect("discarded", reason=reason))
            self._clear()
        return effects

    def next_deadline(self) -> float | None:
        """When ``tick`` next needs to run, or None if nothing is pending."""
        s, cfg = self.state, self.settings
        candidates: list[float] = []
        if self._departure_pending and not s.tracking and self._away_since is not None:
            candidates.append(self._away_since + cfg.departure_delay)
        if s.tracking:
            if self._ssid_away is False and self._home_since is not None:
                candidates.append(self._home_since + cfg.return_delay)
            if s.departed is not None and not s.excluded:
                candidates.append(s.departed + cfg.max_duration + 1)
        return min(candidates) if candidates else None

    # -------------------------------------------------------------- internals

    def _begin(self, start: float, *, manual: bool) -> None:
        s = self.state
        s.tracking = True
        s.manual = manual
        s.excluded = False
        s.excluded_reason = None
        s.departed = start

    def _clear(self) -> None:
        s = self.state
        s.tracking = False
        s.manual = False
        s.excluded = False
        s.excluded_reason = None
        s.departed = None
        self._home_since = None

    def _exclude(self, reason: str) -> None:
        if not self.state.excluded:
            self.state.excluded = True
            self.state.excluded_reason = reason

    def _refresh_exclusion(self, now: float) -> None:  # noqa: ARG002
        # Only a *positive* "outside the zone" report excludes the outing. A missing or
        # unusable location (e.g. right after a Home Assistant restart, before the phone
        # entity exists) is "no information", not evidence that you left.
        if self._zone_probe() is False:
            self._exclude(EXCLUDED_LEFT_ZONE)

    def _record(self, walk: Walk) -> None:
        history = self.state.history
        history.append(walk)
        history.sort(key=lambda w: w.start)
        del history[:-MAX_HISTORY]

    # ------------------------------------------------------------ persistence

    def dump(self) -> dict[str, Any]:
        """JSON-serialisable snapshot of the persistent state."""
        data = asdict(self.state)
        return data

    @staticmethod
    def load_state(data: dict[str, Any] | None) -> State:
        """Rebuild :class:`State` from :meth:`dump` output, tolerating junk."""
        if not data:
            return State()
        try:
            history = [Walk(float(w["start"]), float(w["end"]), str(w["source"])) for w in data.get("history", [])]
            pet_events = [PetEvent(float(e["ts"]), str(e["kind"])) for e in data.get("pet_events", [])]
            return State(
                tracking=bool(data.get("tracking")),
                manual=bool(data.get("manual")),
                excluded=bool(data.get("excluded")),
                excluded_reason=data.get("excluded_reason"),
                departed=data.get("departed"),
                door_opened=data.get("door_opened"),
                history=history,
                pet_events=pet_events,
            )
        except (KeyError, TypeError, ValueError):
            return State()
