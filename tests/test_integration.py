"""Integration tests: run inside a real (test) Home Assistant core."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.walk_logbook.const import DOMAIN, EVENT_WALK

PHONE = "device_tracker.phone"
SSID = "sensor.phone_ssid"
DOOR = "binary_sensor.front_door"
ZONE = "zone.dog_walk_zone"

ENTRY = {
    "name": "Dog walk",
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
    entry = MockConfigEntry(domain=DOMAIN, data=data or ENTRY, title="Dog walk", unique_id="dog_walk")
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
    return hass.states.get("binary_sensor.dog_walk_walk_in_progress")


async def test_entities_created(hass: HomeAssistant) -> None:
    await _setup(hass)
    assert _active(hass).state == "off"
    assert hass.states.get("sensor.dog_walk_walks_today").state == "0"
    for b in ("start_walk", "finish_walk", "cancel_walk"):
        assert hass.states.get(f"button.dog_walk_{b}") is not None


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
    assert events[0].data["entity_id"] == "binary_sensor.dog_walk_walk_in_progress"
    assert hass.states.get("sensor.dog_walk_walks_today").state == "1"
    last = hass.states.get("sensor.dog_walk_last_walk")
    assert last.attributes["source"] == "auto"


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
            "button", "press", {"entity_id": "button.dog_walk_finish_walk"}, blocking=True
        )

    await hass.services.async_call(
        "button", "press", {"entity_id": "button.dog_walk_start_walk"}, blocking=True
    )
    assert _active(hass).state == "on"
    assert _active(hass).attributes["source"] == "manual"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.dog_walk_start_walk"}, blocking=True
        )

    await _advance(hass, freezer, 900)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.dog_walk_finish_walk"}, blocking=True
    )
    assert _active(hass).state == "off"
    assert len(events) == 1 and events[0].data["source"] == "manual"


async def test_cancel_logs_nothing(hass: HomeAssistant) -> None:
    await _setup(hass)
    events = async_capture_events(hass, EVENT_WALK)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.dog_walk_start_walk"}, blocking=True
    )
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.dog_walk_cancel_walk"}, blocking=True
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
            "entity_id": "binary_sensor.dog_walk_walk_in_progress",
            "start": (now - timedelta(minutes=50)).isoformat(),
            "end": (now - timedelta(minutes=20)).isoformat(),
        },
        blocking=True,
    )
    assert len(events) == 1 and events[0].data["source"] == "backfill"
    assert hass.states.get("sensor.dog_walk_walks_today").state == "1"
    assert float(hass.states.get("sensor.dog_walk_walk_time_today").state) == 30.0

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "add_walk",
            {
                "entity_id": "binary_sensor.dog_walk_walk_in_progress",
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
            {"name": "Dog walk", "message": "02 Dec 17:10–17:34 · 24 min", "entity_id": "binary_sensor.x"},
        )
    )
    assert entry["name"] == "Dog walk"
    assert entry["message"] == "02 Dec 17:10–17:34 · 24 min"
    assert entry["entity_id"] == "binary_sensor.x"


async def test_config_flow_creates_entry(hass: HomeAssistant) -> None:
    hass.states.async_set(PHONE, "home", IN_ZONE)
    hass.states.async_set(SSID, "HomeNet")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"name": "Dog walk", "phone_tracker": PHONE, "ssid_sensor": SSID},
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
    assert result["title"] == "Dog walk"
    assert result["data"]["home_ssids"] == ["HomeNet"]
    assert isinstance(result["data"]["departure_delay"], int)
    assert "door_sensor" not in result["data"]  # blank optionals are dropped


async def test_config_flow_rejects_empty_ssid_and_duplicates(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Dog walk", "phone_tracker": PHONE, "ssid_sensor": SSID}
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

    MockConfigEntry(domain=DOMAIN, data=ENTRY, unique_id="dog_walk").add_to_hass(hass)
    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    again = await hass.config_entries.flow.async_configure(
        again["flow_id"], {"name": "Dog walk", "phone_tracker": PHONE, "ssid_sensor": SSID}
    )
    assert again["type"] is FlowResultType.ABORT
