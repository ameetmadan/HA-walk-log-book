"""Unit tests for the HA-independent walk engine (run with plain pytest)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

# Load engine.py directly so the tests don't import Home Assistant.
_path = Path(__file__).parents[1] / "custom_components" / "walk_logbook" / "engine.py"
_spec = importlib.util.spec_from_file_location("walk_engine", _path)
engine = importlib.util.module_from_spec(_spec)
sys.modules["walk_engine"] = engine
_spec.loader.exec_module(engine)

HOME = frozenset({"HomeNet", "HomeNet-IOT"})
T0 = 1_000_000.0
MIN = 60.0


class Zone:
    """Mutable stand-in for the HA zone probe."""

    def __init__(self, value: bool | None = True) -> None:
        self.value = value

    def __call__(self) -> bool | None:
        return self.value


def make(zone: Zone | None = None, **kw):
    zone = zone or Zone()
    eng = engine.WalkEngine(engine.Settings(home_ssids=HOME, **kw), zone)
    return eng, zone


def leave(eng, t, door_at=None):
    """Door opens at ``door_at`` (default ``t``), phone drops Wi-Fi at ``t``."""
    eng.on_door_opened(t if door_at is None else door_at)
    eng.on_ssid("Not Connected", t)


def kinds(effects):
    return [e.kind for e in effects]


def test_full_auto_walk_is_logged():
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 3600, initial=True)
    leave(eng, T0)
    assert eng.state.tracking is False  # not yet: needs the 60s confirmation
    assert kinds(eng.tick(T0 + 60)) == ["started"]
    assert eng.state.tracking and not eng.state.manual
    assert eng.state.departed == T0  # backdated to when Wi-Fi dropped

    eng.on_ssid("HomeNet-IOT", T0 + 25 * MIN)  # either home network counts
    assert eng.next_deadline() == T0 + 25 * MIN + 60
    effects = eng.tick(T0 + 25 * MIN + 60)
    assert kinds(effects) == ["completed"]
    assert effects[0].walk.duration == 25 * 60
    assert effects[0].walk.source == "auto"
    assert effects[0].automatic is True
    assert eng.state.tracking is False
    assert len(eng.state.history) == 1



def test_interrupted_return_requires_a_fresh_confirmation():
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    leave(eng, T0)
    assert kinds(eng.tick(T0 + 60)) == ["started"]

    first_return = T0 + 20 * MIN
    delay = eng.settings.return_delay
    assert eng.on_ssid("HomeNet", first_return) == []
    assert eng.next_deadline() == first_return + delay
    assert eng.on_ssid("Not Connected", first_return + 20) == []
    # The away guard masks a stale timer publicly; verify it is cleared too.
    assert eng._home_since is None
    assert eng.next_deadline() == T0 + eng.settings.max_duration + 1
    assert eng.tick(first_return + delay + 1) == []
    assert eng.state.tracking
    assert eng.state.departed == T0
    assert eng.state.history == []

    second_return = T0 + 25 * MIN
    assert eng.on_ssid("HomeNet", second_return) == []
    assert eng.next_deadline() == second_return + delay
    assert eng.tick(second_return + delay - 1) == []
    assert eng.state.tracking
    assert eng.state.departed == T0
    assert eng.state.history == []
    effects = eng.tick(second_return + delay)
    assert kinds(effects) == ["completed"]
    assert effects[0].walk.start == T0
    assert effects[0].walk.end == second_return
    assert effects[0].walk.source == "auto"
    assert eng.state.history == [effects[0].walk]
    assert not eng.state.tracking
    assert eng.next_deadline() is None
    assert eng.tick(second_return + delay + 1) == []
    assert len(eng.state.history) == 1


def test_switching_home_network_preserves_return_confirmation():
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    leave(eng, T0)
    assert kinds(eng.tick(T0 + 60)) == ["started"]

    returned = T0 + 20 * MIN
    deadline = returned + eng.settings.return_delay
    assert eng.on_ssid("HomeNet", returned) == []
    assert eng.next_deadline() == deadline
    assert eng.on_ssid("HomeNet-IOT", returned + 20) == []
    assert eng.next_deadline() == deadline
    assert eng.tick(deadline - 1) == []
    assert eng.state.tracking
    assert eng.state.departed == T0
    assert eng.state.history == []
    effects = eng.tick(deadline)
    assert kinds(effects) == ["completed"]
    assert effects[0].walk.start == T0
    assert effects[0].walk.end == returned
    assert effects[0].walk.source == "auto"
    assert eng.state.history == [effects[0].walk]
    assert not eng.state.tracking
    assert eng.next_deadline() is None


def test_no_start_without_recent_door_opening():
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    leave(eng, T0, door_at=T0 - 20 * MIN)  # door opened 20 min before: too old
    assert eng.tick(T0 + 60) == []
    assert not eng.state.tracking


def test_door_not_required_when_disabled():
    eng, _ = make(require_door=False)
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    eng.on_ssid("Not Connected", T0)
    assert kinds(eng.tick(T0 + 60)) == ["started"]


def test_flaky_wifi_blip_shorter_than_delay_does_not_start():
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    leave(eng, T0)
    eng.on_ssid("HomeNet", T0 + 20)  # reconnected within 60s
    assert eng.tick(T0 + 120) == []
    assert not eng.state.tracking


def test_decision_made_once_per_absence():
    """If the door check fails at the deadline, a later door event must not start it."""
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    eng.on_ssid("Not Connected", T0)
    assert eng.tick(T0 + 60) == []  # no door -> rejected
    eng.on_door_opened(T0 + 90)
    assert eng.tick(T0 + 200) == []
    assert not eng.state.tracking


def test_leaving_zone_excludes_whole_outing_even_if_it_returns():
    eng, zone = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    leave(eng, T0)
    eng.tick(T0 + 60)
    zone.value = False
    eng.on_location(T0 + 10 * MIN)
    assert eng.state.excluded and eng.state.excluded_reason == "left_zone"
    zone.value = True  # comes back into the zone...
    eng.on_location(T0 + 20 * MIN)
    assert eng.state.excluded  # ...still excluded

    eng.on_ssid("HomeNet", T0 + 30 * MIN)
    effects = eng.tick(T0 + 31 * MIN)
    assert kinds(effects) == ["discarded"]
    assert effects[0].reason == "left_zone"
    assert eng.state.history == []
    assert not eng.state.tracking and not eng.state.excluded


def test_unknown_location_does_not_exclude():
    """E.g. right after a restart, before the phone entity exists."""
    eng, zone = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    leave(eng, T0)
    eng.tick(T0 + 60)
    zone.value = None
    eng.on_location(T0 + 5 * MIN)
    assert eng.state.tracking and not eng.state.excluded
    eng.on_ssid("HomeNet", T0 + 20 * MIN)
    assert kinds(eng.tick(T0 + 21 * MIN)) == ["completed"]


def test_phone_outside_zone_at_departure_does_not_start():
    eng, zone = make(Zone(False))
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    leave(eng, T0)
    assert eng.tick(T0 + 60) == []


def test_too_short_and_too_long_are_discarded():
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    leave(eng, T0)
    eng.tick(T0 + 60)
    eng.on_ssid("HomeNet", T0 + 90)  # 90s walk < 2 min
    out = eng.tick(T0 + 150)
    assert kinds(out) == ["discarded"] and out[0].reason == "too_short"

    leave(eng, T0 + 1000)
    eng.tick(T0 + 1060)
    assert eng.state.tracking
    eng.on_ssid("HomeNet", T0 + 1000 + 4 * 3600)
    out = eng.tick(T0 + 1000 + 4 * 3600 + 60)
    assert kinds(out) == ["discarded"] and out[0].reason == "too_long"


def test_stale_walk_is_flagged_after_max_duration():
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    leave(eng, T0)
    eng.tick(T0 + 60)
    assert eng.next_deadline() == T0 + 10800 + 1
    eng.tick(T0 + 10800 + 2)
    assert eng.state.excluded_reason == "too_long"


def test_manual_start_then_auto_finish_on_fresh_return():
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)  # pressing Start while still home
    assert kinds(eng.start_manual(T0)) == ["started"]
    assert eng.state.manual
    # Already on home Wi-Fi: must NOT instantly auto-finish.
    assert eng.tick(T0 + 10 * MIN) == []
    assert eng.state.tracking
    eng.on_ssid("Not Connected", T0 + 11 * MIN)
    eng.on_ssid("HomeNet", T0 + 40 * MIN)
    out = eng.tick(T0 + 41 * MIN)
    assert kinds(out) == ["completed"] and out[0].walk.source == "manual"
    assert out[0].walk.duration == 40 * 60


def test_double_start_rejected_and_auto_does_not_reset_manual_walk():
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    eng.start_manual(T0)
    with pytest.raises(engine.WalkError) as err:
        eng.start_manual(T0 + 5)
    assert err.value.reason == "already_tracking"
    leave(eng, T0 + 2 * MIN)
    assert eng.tick(T0 + 3 * MIN) == []  # automation sees tracking already on
    assert eng.state.departed == T0


def test_manual_start_requires_zone():
    eng, _ = make(Zone(False))
    with pytest.raises(engine.WalkError) as err:
        eng.start_manual(T0)
    assert err.value.reason == "outside_zone"


def test_manual_finish_logs_any_duration_unless_excluded():
    eng, zone = make()
    eng.start_manual(T0)
    out = eng.finish_manual(T0 + 30)
    assert kinds(out) == ["completed"] and out[0].walk.duration == 30
    assert out[0].automatic is False  # a button press is not an automatic end
    eng.start_manual(T0 + 1000)
    zone.value = False
    out = eng.finish_manual(T0 + 1500)
    assert kinds(out) == ["discarded"]
    assert len(eng.state.history) == 1


def test_cancel_and_errors():
    eng, _ = make()
    with pytest.raises(engine.WalkError):
        eng.cancel()
    with pytest.raises(engine.WalkError):
        eng.finish_manual(T0)
    eng.start_manual(T0)
    assert kinds(eng.cancel()) == ["cancelled"]
    assert not eng.state.tracking and eng.state.history == []


def test_restart_while_away_never_starts_a_walk():
    eng, _ = make()
    eng.on_door_opened(T0)
    eng.on_ssid("Not Connected", T0 + 5, initial=True)
    assert eng.tick(T0 + 300) == []
    assert not eng.state.tracking


def test_restart_mid_walk_resumes_and_finishes_when_home():
    eng, zone = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    leave(eng, T0)
    eng.tick(T0 + 60)
    snapshot = eng.dump()

    eng2 = engine.WalkEngine(
        engine.Settings(home_ssids=HOME), zone, engine.WalkEngine.load_state(snapshot)
    )
    assert eng2.state.tracking and eng2.state.departed == T0
    eng2.on_ssid("Not Connected", T0 + 20 * MIN, initial=True)
    assert eng2.tick(T0 + 25 * MIN) == []  # still out
    eng2.on_ssid("HomeNet", T0 + 30 * MIN)
    assert kinds(eng2.tick(T0 + 31 * MIN)) == ["completed"]


def test_unknown_ssid_states_are_ignored():
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    eng.on_door_opened(T0)
    for junk in ("unavailable", "unknown", "", None, "<unknown ssid>"):
        eng.on_ssid(junk, T0 + 1)
    assert eng.tick(T0 + 200) == []


def test_android_not_connected_counts_as_away():
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    eng.on_door_opened(T0)
    eng.on_ssid("<not connected>", T0)
    assert kinds(eng.tick(T0 + 60)) == ["started"]


def test_other_wifi_counts_as_away():
    eng, _ = make()
    eng.on_ssid("HomeNet", T0 - 100, initial=True)
    eng.on_door_opened(T0)
    eng.on_ssid("NeighbourNet", T0)
    assert kinds(eng.tick(T0 + 60)) == ["started"]


def test_add_walk_backfill_sorted_and_validated():
    eng, _ = make()
    eng.add_walk(T0 + 100, T0 + 200)
    eng.add_walk(T0, T0 + 50)
    assert [w.start for w in eng.state.history] == [T0, T0 + 100]
    with pytest.raises(engine.WalkError):
        eng.add_walk(T0, T0)


def test_history_is_capped():
    eng, _ = make()
    for i in range(engine.MAX_HISTORY + 25):
        eng.add_walk(T0 + i * 10, T0 + i * 10 + 5)
    assert len(eng.state.history) == engine.MAX_HISTORY
    assert eng.state.history[-1].start == T0 + (engine.MAX_HISTORY + 24) * 10


def test_corrupt_saved_state_falls_back_to_empty():
    assert engine.WalkEngine.load_state({"history": [{"start": "x"}]}).history == []
    assert engine.WalkEngine.load_state(None).tracking is False


def test_pet_events_sorted_capped_and_persisted():
    eng, _ = make()
    eng.log_pet_event("pee", T0 + 10)
    eng.log_pet_event("poop", T0)
    assert [e.kind for e in eng.state.pet_events] == ["poop", "pee"]
    restored = engine.WalkEngine.load_state(eng.dump())
    assert [(e.ts, e.kind) for e in restored.pet_events] == [(T0, "poop"), (T0 + 10, "pee")]
    for i in range(engine.MAX_PET_EVENTS + 5):
        eng.log_pet_event("food", T0 + 100 + i)
    assert len(eng.state.pet_events) == engine.MAX_PET_EVENTS


def test_old_saved_state_without_pet_events_loads():
    assert engine.WalkEngine.load_state({"tracking": False, "history": []}).pet_events == []


def test_delete_last_walk_preserves_active_walk_and_persists():
    eng, _ = make()
    latest = eng.add_walk(T0 + 100, T0 + 200)
    earlier = eng.add_walk(T0, T0 + 60)
    event = eng.log_pet_event("pee", T0)
    eng.start_manual(T0 + 300)
    assert eng.delete_last_walk() == latest
    restored = engine.WalkEngine.load_state(eng.dump())
    assert restored.history == [earlier]
    assert restored.tracking
    assert restored.departed == T0 + 300
    assert restored.pet_events == [event]
    assert eng.delete_last_walk() == earlier
    with pytest.raises(engine.WalkError, match="no_walks"):
        eng.delete_last_walk()


def _auto_walk(eng):
    eng.on_ssid("HomeNet", T0 - 3600, initial=True)
    leave(eng, T0)
    eng.tick(T0 + 60)
    assert eng.state.tracking


def test_set_start_moves_running_walk_and_is_logged_with_new_start():
    eng, _ = make()
    _auto_walk(eng)
    assert kinds(eng.set_start(T0 - 5 * MIN, T0 + 2 * MIN)) == []
    assert eng.state.departed == T0 - 5 * MIN
    eng.on_ssid("HomeNet", T0 + 20 * MIN)
    effects = eng.tick(T0 + 21 * MIN)
    assert kinds(effects) == ["completed"]
    assert effects[0].walk.start == T0 - 5 * MIN
    assert effects[0].walk.duration == 25 * MIN


def test_set_start_can_move_later_and_survives_restart():
    eng, _ = make()
    _auto_walk(eng)
    eng.set_start(T0 + MIN, T0 + 2 * MIN)
    restored = engine.WalkEngine.load_state(eng.dump())
    assert restored.tracking and restored.departed == T0 + MIN


def test_set_start_rejects_future_and_idle():
    eng, _ = make()
    with pytest.raises(engine.WalkError) as err:
        eng.set_start(T0, T0 + MIN)
    assert err.value.reason == "not_tracking"
    _auto_walk(eng)
    with pytest.raises(engine.WalkError) as err:
        eng.set_start(T0 + 10 * MIN, T0 + 2 * MIN)
    assert err.value.reason == "start_in_future"
    assert eng.state.departed == T0


def test_set_start_recomputes_too_long_exclusion():
    eng, _ = make(max_duration=600)
    _auto_walk(eng)
    eng.tick(T0 + 700)
    assert eng.state.excluded and eng.state.excluded_reason == engine.EXCLUDED_TOO_LONG
    eng.set_start(T0 + 300, T0 + 700)  # now only 400 s long
    assert not eng.state.excluded
    eng.set_start(T0 - 300, T0 + 700)  # 1000 s long: excluded again
    assert eng.state.excluded_reason == engine.EXCLUDED_TOO_LONG


def test_set_start_reschedules_stale_deadline():
    eng, _ = make(max_duration=600)
    _auto_walk(eng)
    eng.set_start(T0 + 300, T0 + 301)
    assert eng.next_deadline() == T0 + 300 + 600 + 1
