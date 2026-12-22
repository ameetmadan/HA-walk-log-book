"""Integration tests: run inside a real (test) Home Assistant core."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.walk_logbook.const import DOMAIN, EVENT_PET, EVENT_WALK

PHONE = "device_tracker.phone"
SSID = "sensor.phone_ssid"
DOOR = "binary_sensor.front_door"
ZONE = "zone.dog_zone"

ENTRY = {
    "name": "Dog",
    "phone_tracker": PHONE,
    "ssid_sensor": SSID,
    "door_sensor": DOOR,
    "zone": ZONE,
    "home_ssids": ["HomeNet", "HomeNet-IOT"],
}
IN_ZONE = {"latitude": 47.0, "longitude": 8.0, "gps_accuracy": 10}
OUT_OF_ZONE = {"latitude": 47.05, "longitude": 8.0, "gps_accuracy": 10}  # ~5.5 km north


async def _setup(hass: HomeAssistant, data=None) -> MockConfigEntry:
    hass.states.async_set(ZONE, "0", {"latitude": 47.0, "longitude": 8.0, "radius": 400})
    hass.states.async_set(PHONE, "home", IN_ZONE)
    hass.states.async_set(SSID, "HomeNet")
    hass.states.async_set(DOOR, "off")
    entry = MockConfigEntry(domain=DOMAIN, data=data or ENTRY, title="Dog", unique_id="dog")
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _advance(hass: HomeAssistant, freezer, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def _leave(hass: HomeAssistant, freezer) -> None:
    hass.states.async_set(DOOR, "on")
    hass.states.async_set(DOOR, "off")
    await hass.async_block_till_done()
    hass.states.async_set(SSID, "Not Connected")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 61)


def _active(hass):
    return hass.states.get("binary_sensor.dog_walk_in_progress")


async def test_entities_created(hass: HomeAssistant) -> None:
    await _setup(hass)
    assert _active(hass).state == "off"
    assert hass.states.get("sensor.dog_walks_today").state == "0"
    for b in ("start_walk", "finish_walk", "cancel_walk"):
        assert hass.states.get(f"button.dog_{b}") is not None


async def test_auto_walk_end_to_end(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    events = async_capture_events(hass, EVENT_WALK)

    await _leave(hass, freezer)
    assert _active(hass).state == "on"
    assert _active(hass).attributes["source"] == "auto"

    await _advance(hass, freezer, 20 * 60)
    hass.states.async_set(SSID, "HomeNet-IOT")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 61)

    assert _active(hass).state == "off"
    assert len(events) == 1
    assert events[0].data["duration_minutes"] in (21, 22)
    assert events[0].data["source"] == "auto"
    assert events[0].data["entity_id"] == "binary_sensor.dog_walk_in_progress"
    assert hass.states.get("sensor.dog_walks_today").state == "1"
    last = hass.states.get("sensor.dog_last_walk")
    assert last.attributes["source"] == "auto"


async def test_notifications_on_auto_start_and_auto_end(hass: HomeAssistant, freezer) -> None:
    calls = async_mock_service(hass, "notify", "send_message")
    await _setup(hass, {**ENTRY, "notify_entity": "notify.phone"})

    await _leave(hass, freezer)
    assert [c.data["title"] for c in calls] == ["Dog started"]

    await _advance(hass, freezer, 20 * 60)
    hass.states.async_set(SSID, "HomeNet")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 61)

    assert [c.data["title"] for c in calls] == ["Dog started", "Dog finished"]
    assert calls[1].data["entity_id"] == "notify.phone"
    assert "Walk logged" in calls[1].data["message"]
    assert "min" in calls[1].data["message"]


async def test_manual_finish_and_discarded_walks_do_not_notify(hass: HomeAssistant, freezer) -> None:
    calls = async_mock_service(hass, "notify", "send_message")
    await _setup(hass, {**ENTRY, "notify_entity": "notify.phone"})

    # Manual start + manual finish: the user pressed the buttons, nothing to announce.
    for button in ("start_walk", "finish_walk"):
        await hass.services.async_call(
            "button", "press", {"entity_id": f"button.dog_{button}"}, blocking=True
        )
    assert calls == []

    # Walk that leaves the zone is discarded on return: nothing is logged, nothing is sent.
    await _leave(hass, freezer)
    calls.clear()
    hass.states.async_set(PHONE, "not_home", OUT_OF_ZONE)
    await hass.async_block_till_done()
    hass.states.async_set(PHONE, "home", IN_ZONE)
    await _advance(hass, freezer, 600)
    hass.states.async_set(SSID, "HomeNet")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 61)
    assert calls == []


async def test_no_notify_entity_means_no_notifications(hass: HomeAssistant, freezer) -> None:
    calls = async_mock_service(hass, "notify", "send_message")
    await _setup(hass)
    await _leave(hass, freezer)
    await _advance(hass, freezer, 20 * 60)
    hass.states.async_set(SSID, "HomeNet")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 61)
    assert calls == []


async def test_leaving_zone_discards_walk(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    events = async_capture_events(hass, EVENT_WALK)
    await _leave(hass, freezer)
    assert _active(hass).state == "on"

    hass.states.async_set(PHONE, "not_home", OUT_OF_ZONE)
    await hass.async_block_till_done()
    assert _active(hass).attributes["excluded"] is True
    assert _active(hass).attributes["excluded_reason"] == "left_zone"

    hass.states.async_set(PHONE, "home", IN_ZONE)  # back in zone: still excluded
    await _advance(hass, freezer, 600)
    hass.states.async_set(SSID, "HomeNet")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 61)

    assert _active(hass).state == "off"
    assert events == []


async def test_no_door_no_walk(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    hass.states.async_set(SSID, "Not Connected")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 120)
    assert _active(hass).state == "off"


async def test_manual_start_finish_and_errors(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    events = async_capture_events(hass, EVENT_WALK)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.dog_finish_walk"}, blocking=True
        )

    await hass.services.async_call(
        "button", "press", {"entity_id": "button.dog_start_walk"}, blocking=True
    )
    assert _active(hass).state == "on"
    assert _active(hass).attributes["source"] == "manual"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.dog_start_walk"}, blocking=True
        )

    await _advance(hass, freezer, 900)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.dog_finish_walk"}, blocking=True
    )
    assert _active(hass).state == "off"
    assert len(events) == 1 and events[0].data["source"] == "manual"


async def test_set_start_time_service_and_entity(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    events = async_capture_events(hass, EVENT_WALK)
    start_entity = "datetime.dog_walk_start_time"
    assert hass.states.get(start_entity).state == "unavailable"

    await _leave(hass, freezer)
    assert _active(hass).state == "on"
    assert hass.states.get(start_entity).state != "unavailable"

    now = dt_util.now()
    await hass.services.async_call(
        "walk_logbook",
        "set_start_time",
        {
            "entity_id": "binary_sensor.dog_walk_in_progress",
            "start": (now - timedelta(minutes=5)).isoformat(),
        },
        blocking=True,
    )
    started = dt_util.parse_datetime(_active(hass).attributes["started"])
    assert abs((started - (now - timedelta(minutes=5))).total_seconds()) < 1

    # The datetime entity edits the same value.
    await hass.services.async_call(
        "datetime",
        "set_value",
        {"entity_id": start_entity, "datetime": (now - timedelta(minutes=8)).isoformat()},
        blocking=True,
    )
    started = dt_util.parse_datetime(_active(hass).attributes["started"])
    assert abs((started - (now - timedelta(minutes=8))).total_seconds()) < 1

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "walk_logbook",
            "set_start_time",
            {
                "entity_id": "binary_sensor.dog_walk_in_progress",
                "start": (now + timedelta(minutes=5)).isoformat(),
            },
            blocking=True,
        )

    await _advance(hass, freezer, 20 * 60)
    hass.states.async_set(SSID, "HomeNet")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 61)
    assert len(events) == 1
    assert events[0].data["duration_minutes"] >= 28
    assert hass.states.get(start_entity).state == "unavailable"


async def test_set_start_time_requires_running_walk(hass: HomeAssistant) -> None:
    await _setup(hass)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "walk_logbook",
            "set_start_time",
            {
                "entity_id": "binary_sensor.dog_walk_in_progress",
                "start": (dt_util.now() - timedelta(minutes=5)).isoformat(),
            },
            blocking=True,
        )


async def test_cancel_logs_nothing(hass: HomeAssistant) -> None:
    await _setup(hass)
    events = async_capture_events(hass, EVENT_WALK)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.dog_start_walk"}, blocking=True
    )
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.dog_cancel_walk"}, blocking=True
    )
    assert _active(hass).state == "off" and events == []


async def test_add_walk_service(hass: HomeAssistant) -> None:
    await _setup(hass)
    events = async_capture_events(hass, EVENT_WALK)
    now = dt_util.now()
    await hass.services.async_call(
        DOMAIN,
        "add_walk",
        {
            "entity_id": "binary_sensor.dog_walk_in_progress",
            "start": (now - timedelta(minutes=50)).isoformat(),
            "end": (now - timedelta(minutes=20)).isoformat(),
        },
        blocking=True,
    )
    assert len(events) == 1 and events[0].data["source"] == "backfill"
    assert hass.states.get("sensor.dog_walks_today").state == "1"
    assert float(hass.states.get("sensor.dog_walk_time_today").state) == 30.0

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "add_walk",
            {
                "entity_id": "binary_sensor.dog_walk_in_progress",
                "start": now.isoformat(),
                "end": (now - timedelta(minutes=1)).isoformat(),
            },
            blocking=True,
        )


async def test_state_survives_reload(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass)
    await _leave(hass, freezer)
    assert _active(hass).state == "on"

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _active(hass).state == "on"  # restored from storage


async def test_logbook_describes_walk(hass: HomeAssistant) -> None:
    """The logbook platform turns our event into a readable entry."""
    from homeassistant.core import Event

    from custom_components.walk_logbook.logbook import async_describe_events

    registered = {}
    async_describe_events(
        hass, lambda domain, event, fn: registered.update({(domain, event): fn})
    )
    describe = registered[(DOMAIN, EVENT_WALK)]
    entry = describe(
        Event(
            EVENT_WALK,
            {"name": "Dog", "message": "02 Dec 17:10–17:34 · 24 min", "entity_id": "binary_sensor.x"},
        )
    )
    assert entry["name"] == "Dog"
    assert entry["message"] == "02 Dec 17:10–17:34 · 24 min"
    assert entry["entity_id"] == "binary_sensor.x"
    pet = registered[(DOMAIN, EVENT_PET)](
        Event(EVENT_PET, {"name": "Dog", "message": "Pee logged", "entity_id": "binary_sensor.x"})
    )
    assert pet["message"] == "Pee logged"


async def test_config_flow_creates_entry(hass: HomeAssistant) -> None:
    hass.states.async_set(PHONE, "home", IN_ZONE)
    hass.states.async_set(SSID, "HomeNet")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"name": "Dog", "phone_tracker": PHONE, "ssid_sensor": SSID},
    )
    assert result["step_id"] == "details"

    # Current SSID is suggested as the default home network.
    key = next(k for k in result["data_schema"].schema if k == "home_ssids")
    assert key.default() == ["HomeNet"]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "home_ssids": ["HomeNet"],
            "departure_delay": 60,
            "return_delay": 60,
            "door_window": 11,
            "min_walk": 2,
            "max_walk": 180,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Dog"
    assert result["data"]["home_ssids"] == ["HomeNet"]
    assert isinstance(result["data"]["departure_delay"], int)
    assert "door_sensor" not in result["data"]  # blank optionals are dropped


async def test_config_flow_rejects_empty_ssid_and_duplicates(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Dog", "phone_tracker": PHONE, "ssid_sensor": SSID}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "home_ssids": [],
            "departure_delay": 60,
            "return_delay": 60,
            "door_window": 11,
            "min_walk": 2,
            "max_walk": 180,
        },
    )
    assert result["errors"] == {"home_ssids": "no_home_ssid"}

    MockConfigEntry(domain=DOMAIN, data=ENTRY, unique_id="dog").add_to_hass(hass)
    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    again = await hass.config_entries.flow.async_configure(
        again["flow_id"], {"name": "Dog", "phone_tracker": PHONE, "ssid_sensor": SSID}
    )
    assert again["type"] is FlowResultType.ABORT


@pytest.mark.parametrize("min_walk,max_walk", [(10, 10), (20, 10)], ids=["equal", "reversed"])
@pytest.mark.parametrize("options_flow", [False, True], ids=["config", "options"])
async def test_flow_rejects_invalid_walk_bounds(
    hass: HomeAssistant, min_walk: int, max_walk: int, options_flow: bool
) -> None:
    """Rejected bounds leave storage unchanged and can be corrected in the same flow."""
    entities = {"phone_tracker": PHONE, "ssid_sensor": SSID}
    original_options = {"min_walk": 3, "max_walk": 120}
    if options_flow:
        entry = MockConfigEntry(
            domain=DOMAIN, data=ENTRY, options=original_options, title="Dog", unique_id="dog"
        )
        entry.add_to_hass(hass)
        manager = hass.config_entries.options
        result = await manager.async_init(entry.entry_id)
    else:
        manager = hass.config_entries.flow
        result = await manager.async_init(DOMAIN, context={"source": "user"})
        entities["name"] = "Dog"

    flow_id = result["flow_id"]
    result = await manager.async_configure(flow_id, entities)
    assert result["step_id"] == "details"
    details = {
        "home_ssids": ["HomeNet"],
        "departure_delay": 60,
        "return_delay": 60,
        "door_window": 11,
        "min_walk": min_walk,
        "max_walk": max_walk,
    }
    result = await manager.async_configure(flow_id, details)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "details"
    assert result["errors"] == {"min_walk": "min_ge_max"}
    if options_flow:
        assert hass.config_entries.async_entries(DOMAIN) == [entry]
        assert entry.options == original_options
        assert entry.data == ENTRY
    else:
        assert hass.config_entries.async_entries(DOMAIN) == []

    result = await manager.async_configure(flow_id, {**details, "min_walk": 5, "max_walk": 30})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    stored = entries[0].options if options_flow else entries[0].data
    assert stored["min_walk"] == 5
    assert stored["max_walk"] == 30


# --------------------------------------------------------------- pet events


async def test_event_entities_follow_default_selection(hass: HomeAssistant) -> None:
    await _setup(hass)
    for kind in ("pee", "poop", "food", "water"):
        assert hass.states.get(f"button.dog_log_{kind}") is not None
        assert hass.states.get(f"sensor.dog_last_{kind}") is not None
    assert hass.states.get("button.dog_log_medicine") is None  # not a default


async def test_log_event_button_updates_sensor_and_logbook(hass: HomeAssistant) -> None:
    await _setup(hass)
    events = async_capture_events(hass, EVENT_PET)
    assert hass.states.get("sensor.dog_last_pee").state == "unknown"

    for _ in range(2):
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.dog_log_pee"}, blocking=True
        )
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.dog_log_poop"}, blocking=True
    )
    await hass.async_block_till_done()

    assert len(events) == 3
    assert events[0].data["event_type"] == "pee"
    assert events[0].data["message"] == "Pee logged"
    assert events[0].data["entity_id"] == "binary_sensor.dog_walk_in_progress"
    pee = hass.states.get("sensor.dog_last_pee")
    assert pee.state != "unknown"
    assert pee.attributes["today"] == 2 and pee.attributes["last_7_days"] == 2
    assert hass.states.get("sensor.dog_last_poop").attributes["today"] == 1
    assert hass.states.get("sensor.dog_last_food").state == "unknown"


async def test_log_event_service_backdated_naive_time_uses_ha_timezone(hass: HomeAssistant) -> None:
    await _setup(hass)
    events = async_capture_events(hass, EVENT_PET)
    yesterday = (dt_util.now() - timedelta(days=1)).replace(hour=8, minute=15, second=0, microsecond=0)
    await hass.services.async_call(
        DOMAIN,
        "log_event",
        {
            "entity_id": "binary_sensor.dog_walk_in_progress",
            "event_type": "food",
            "time": yesterday.strftime("%Y-%m-%d %H:%M:%S"),  # naive
        },
        blocking=True,
    )
    assert events[0].data["time"].startswith(yesterday.strftime("%Y-%m-%dT08:15"))
    assert "at " in events[0].data["message"]
    food = hass.states.get("sensor.dog_last_food")
    assert food.attributes["today"] == 0 and food.attributes["last_7_days"] == 1


async def test_log_event_rejects_disabled_type(hass: HomeAssistant) -> None:
    await _setup(hass)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "log_event",
            {"entity_id": "binary_sensor.dog_walk_in_progress", "event_type": "medicine"},
            blocking=True,
        )


async def test_walks_only_when_no_event_types(hass: HomeAssistant) -> None:
    await _setup(hass, {**ENTRY, "event_types": []})
    assert hass.states.get("button.dog_log_pee") is None
    assert hass.states.get("button.dog_start_walk") is not None


async def test_event_history_survives_reload(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.dog_log_water"}, blocking=True
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.dog_last_water").state != "unknown"
    assert hass.states.get("sensor.dog_last_water").attributes["today"] == 1


async def test_disabling_a_type_removes_its_entities(hass: HomeAssistant) -> None:
    from homeassistant.helpers import entity_registry as er

    entry = await _setup(hass)
    reg = er.async_get(hass)
    assert reg.async_get("button.dog_log_water") is not None
    hass.config_entries.async_update_entry(
        entry, options={"event_types": ["pee", "poop", "food"]}
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert reg.async_get("button.dog_log_water") is None
    assert reg.async_get("sensor.dog_last_water") is None
    assert reg.async_get("button.dog_log_pee") is not None


async def test_add_walk_naive_time_uses_ha_timezone(hass: HomeAssistant) -> None:
    await _setup(hass)
    events = async_capture_events(hass, EVENT_WALK)
    today = dt_util.now().replace(hour=7, minute=0, second=0, microsecond=0)
    await hass.services.async_call(
        DOMAIN,
        "add_walk",
        {
            "entity_id": "binary_sensor.dog_walk_in_progress",
            "start": today.strftime("%Y-%m-%d %H:%M:%S"),
            "end": (today + timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S"),
        },
        blocking=True,
    )
    assert events[0].data["start"].startswith(today.strftime("%Y-%m-%dT07:00"))
    assert events[0].data["duration_minutes"] == 30


async def test_restart_with_missing_phone_entity_keeps_walk_valid(hass: HomeAssistant, freezer) -> None:
    """Regression: the phone entity doesn't exist yet at startup; the walk must survive."""
    entry = await _setup(hass)
    events = async_capture_events(hass, EVENT_WALK)
    await _leave(hass, freezer)
    assert _active(hass).state == "on"
    await hass.config_entries.async_unload(entry.entry_id)
    hass.states.async_remove(PHONE)
    hass.states.async_remove(SSID)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _active(hass).state == "on" and _active(hass).attributes["excluded"] is False

    hass.states.async_set(PHONE, "home", IN_ZONE)
    hass.states.async_set(SSID, "Not Connected")
    await _advance(hass, freezer, 20 * 60)
    hass.states.async_set(SSID, "HomeNet")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 61)
    assert len(events) == 1


async def test_delete_last_walk_button(hass: HomeAssistant, freezer) -> None:
    freezer.move_to("2026-01-15 12:00:00+00:00")
    entry = await _setup(hass)
    manager = entry.runtime_data
    now = dt_util.now()
    manager.add_walk(now - timedelta(minutes=60), now - timedelta(minutes=40))
    manager.add_walk(now - timedelta(minutes=30), now - timedelta(minutes=20))
    deleted = async_capture_events(hass, "walk_logbook_walk_deleted")
    completed = async_capture_events(hass, EVENT_WALK)
    for remaining, duration in [(1, "20.0"), (0, "unknown")]:
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.dog_delete_last_walk"}, blocking=True
        )
        await hass.async_block_till_done()
        assert len(manager.engine.state.history) == remaining
        assert hass.states.get("sensor.dog_last_walk_duration").state == duration
    assert hass.states.get("sensor.dog_last_walk").state == "unknown"
    assert hass.states.get("sensor.dog_walks_today").state == "0"
    assert float(hass.states.get("sensor.dog_walk_time_today").state) == 0
    assert len(deleted) == 2
    assert not completed
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.dog_delete_last_walk"}, blocking=True
        )


# ----------------------------------------------------------- midnight rollover


@pytest.mark.parametrize("zone", ["Europe/Zurich", "America/Los_Angeles"])
async def test_midnight_refresh_rolls_daily_sensors_without_other_changes(
    hass: HomeAssistant, freezer, zone: str
) -> None:
    """The 00:00:05 local refresh resets "today" values and drops the oldest 7-day day.

    Nothing else touches the entities between the two checks, so the new states can only
    come from the midnight listener registered in ``WalkManager.async_start``.
    """
    await hass.config.async_set_time_zone(zone)
    tz = dt_util.get_time_zone(zone)
    freezer.move_to(datetime(2026, 1, 15, 23, 30, tzinfo=tz))
    entry = await _setup(hass)
    manager = entry.runtime_data

    # A completed walk and a pet event on the same local day, before midnight.
    walk_start = datetime(2026, 1, 15, 22, 30, tzinfo=tz)
    walk_end = datetime(2026, 1, 15, 23, 0, tzinfo=tz)
    manager.add_walk(walk_start, walk_end)
    manager.log_event("pee", datetime(2026, 1, 15, 23, 15, tzinfo=tz))
    # Pet events on the oldest day inside the 7-day window (15th - 6 days = 9th), at both
    # ends of that day so the cutoff is exercised in either direction from UTC.
    manager.log_event("pee", datetime(2026, 1, 9, 0, 1, tzinfo=tz))
    manager.log_event("poop", datetime(2026, 1, 9, 23, 59, tzinfo=tz))
    await hass.async_block_till_done()

    walks_today = hass.states.get("sensor.dog_walks_today")
    walk_time = hass.states.get("sensor.dog_walk_time_today")
    last_walk = hass.states.get("sensor.dog_last_walk")
    last_duration = hass.states.get("sensor.dog_last_walk_duration")
    last_pee = hass.states.get("sensor.dog_last_pee")
    last_poop = hass.states.get("sensor.dog_last_poop")
    assert walks_today.state == "1"
    assert float(walk_time.state) == 30.0
    assert last_pee.attributes["today"] == 1 and last_pee.attributes["last_7_days"] == 2
    assert last_poop.attributes["today"] == 0 and last_poop.attributes["last_7_days"] == 1

    # One second before the refresh nothing has been rewritten yet.
    await _advance(hass, freezer, 30 * 60 + 4)
    assert dt_util.now() == datetime(2026, 1, 16, 0, 0, 4, tzinfo=tz)
    assert hass.states.get("sensor.dog_walks_today") is walks_today
    assert hass.states.get("sensor.dog_last_pee") is last_pee

    await _advance(hass, freezer, 1)  # 00:00:05 local: the scheduled refresh
    assert dt_util.now() == datetime(2026, 1, 16, 0, 0, 5, tzinfo=tz)

    # Today's totals reset ...
    assert hass.states.get("sensor.dog_walks_today").state == "0"
    assert float(hass.states.get("sensor.dog_walk_time_today").state) == 0
    pee = hass.states.get("sensor.dog_last_pee")
    assert pee.attributes["today"] == 0
    assert pee.attributes["last_7_days"] == 1  # the 9th has dropped out, the 15th remains
    poop = hass.states.get("sensor.dog_last_poop")
    assert poop.attributes["today"] == 0
    assert poop.attributes["last_7_days"] == 0

    # ... while the "last ..." timestamps and walk details are untouched.
    after_walk = hass.states.get("sensor.dog_last_walk")
    assert after_walk.state == last_walk.state != "unknown"
    assert dt_util.parse_datetime(after_walk.state) == walk_end
    assert after_walk.attributes["started"] == walk_start.isoformat()
    assert after_walk.attributes["source"] == "backfill"
    assert after_walk.attributes["duration_minutes"] == 30.0
    assert hass.states.get("sensor.dog_last_walk_duration").state == last_duration.state
    assert hass.states.get("sensor.dog_last_pee").state == last_pee.state
    assert dt_util.parse_datetime(pee.state) == datetime(2026, 1, 15, 23, 15, tzinfo=tz)
    assert hass.states.get("sensor.dog_last_poop").state == last_poop.state
    assert dt_util.parse_datetime(poop.state) == datetime(2026, 1, 9, 23, 59, tzinfo=tz)
