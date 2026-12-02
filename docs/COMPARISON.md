# How Walk Logbook compares to what already exists

Researched 2 Dec 2026 (HACS, the Home Assistant community forum, GitHub). Details come from each
project's README / forum post; where a page didn't say, the cell says "not documented".

## Verdict

No existing integration, blueprint or add-on **auto-detects a dog walk from a door sensor +
phone Wi-Fi + an allowed zone and writes it to the logbook with duration**. Existing options are
either *manual loggers* (you tap a button), *hardware-specific* (pet door, GPS collar) or
*presence detectors* that don't measure a duration. Walk Logbook fills that gap and is
now also covers the basic manual events (pee, poop, food, water, medicine, treat), so Pawsistant is only needed for weight, care schedules and supplies.

## Feature map

Legend: ✅ yes · ➖ partly · ❌ no · ? not documented

| Capability | **Walk Logbook** | [Pawsistant](https://github.com/prestomation/Pawsistant) | [hapetwalk](https://github.com/p0l0/hapetwalk) (PetWALK door) | [Potty timer/logger](https://community.home-assistant.io/t/home-assistant-dog-potty-training-timer-logger/963721) | [Door + Wi-Fi + GPS presence blueprint](https://community.home-assistant.io/t/blueprint-presence-detection-using-door-wi-fi-ssid-and-gps/868264) | GPS collars ([TryFi](https://github.com/ws/hass-tryfi), Tractive, Whistle) |
|---|---|---|---|---|---|---|
| Form | HACS integration | HACS integration | HACS integration | Copy-paste YAML | Blueprint | Integration + paid hardware |
| Extra hardware needed | None (phone + any door sensor) | None | PetWALK door | None | Door sensor | Collar + subscription |
| **Auto-detect walk start** | ✅ door + Wi-Fi drop | ❌ manual | ➖ pet-door events, not walks | ❌ manual | ➖ detects leaving, no walk concept | ➖ collar GPS |
| **Auto-detect walk end** | ✅ Wi-Fi return | ❌ | ➖ | ❌ | ➖ | ➖ |
| Duration recorded | ✅ | ➖ timestamp only (?) | ❌ | ➖ | ❌ | ➖ |
| **Allowed-zone rule** (outing outside zone ≠ walk) | ✅ whole outing excluded | ❌ | ❌ | ❌ | ❌ | ➖ geofence alerts |
| Manual Start / Finish / Cancel | ✅ buttons | ✅ quick-log | ❌ | ✅ | ❌ | ❌ |
| Manual start still auto-finishes | ✅ | ❌ | – | ❌ | – | – |
| Min/max duration filter, GPS-blip protection | ✅ | ❌ | – | ❌ | ➖ | – |
| Logbook entries | ✅ | ? | ❌ | ✅ (core Logbook) | ✅ optional | ❌ |
| Walk history survives restarts | ✅ (200 walks) | ✅ | – | ✅ | – | cloud |
| "Auto-started" push notification | ✅ optional | ❌ | ❌ | ✅ overdue alerts | ❌ | ➖ |
| Backfill past walks | ✅ `add_walk` | ✅ import/log_event | ❌ | ❌ | ❌ | ❌ |
| UI setup (config flow) + options | ✅ | ✅ | ✅ | ❌ | ➖ blueprint inputs | ✅ |
| Dashboard card | ➖ example YAML (built-in cards) | ✅ custom card | ❌ | ✅ button-card | ❌ | ❌ |
| Other pet events (pee, poop, food, water, meds, treats) | ✅ one-tap + service, per-type sensors | ✅ (also weight, teeth, supplies) | ❌ | ✅ (with overdue timer) | ❌ | ➖ activity |
| Weight, care schedules, supplies | ❌ | ✅ | ❌ | ❌ | ❌ | ➖ |
| Overdue reminders | ➖ via automation on `sensor.*_last_*` | ➖ via Home Keeper | ❌ | ✅ built in | ❌ | ❌ |
| Multiple dogs / people | ✅ one entry each | ✅ | ✅ | ❌ | ? | ✅ |
| Cloud-free | ✅ | ✅ | ✅ (LAN) | ✅ | ✅ | ❌ |
| License | MIT | MIT | MIT | none stated | ? | varies |

## What we have that they don't

1. Fully automatic start *and* end with no extra hardware.
2. The allowed-zone rule: a trip that leaves the zone is an errand, not a walk — and stays excluded
   even if you re-enter the zone.
3. Door + Wi-Fi works **inside** your home zone, which GPS-only approaches can't do (a 250 m home zone
   swallows a walk around the block; Wi-Fi drop is the reliable departure signal).
4. Defensive handling of flaky phone reports: confirmation delays, min/max duration, stale-walk
   protection, and restart safety.

## What they have that we don't (and might borrow)

- Pawsistant: weight tracking, care schedules/supplies, polished custom Lovelace card, edit/delete of past events.
- Potty logger: built-in overdue countdown and reminders with quiet hours (we expose the data; reminders are your automation).
- Collars: real GPS routes (we deliberately don't record routes — iOS background location is too
  sparse for short walks).

## Mapping from the original hand-written package

| Original (`packages/dog_walk.yaml`) | Walk Logbook |
|---|---|
| `input_boolean.dog_walk_tracking/_excluded/_manual` | engine state; `binary_sensor.<name>_walk_in_progress` (+ `excluded`, `excluded_reason`, `source` attributes) |
| `input_datetime.dog_walk_departed / _door_opened` | engine state (persisted in `.storage`) |
| `automation.dog_walk_local_outing_logbook` | `engine.py` state machine, driven by state-change listeners |
| `script.dog_walk_start / _finish / _cancel` | `button.<name>_start_walk / _finish_walk / _cancel_walk` |
| `input_text.dog_walk_latest` | `sensor.<name>_last_walk` (`summary` attribute) |
| `logbook.log` action | `walk_logbook_walk` event + `logbook.py` platform |
| `notify.send_message` in the automation | optional notify entity in the config flow |
| Lovelace "Dog walks" grid | `dashboard/walk-card.yaml` |
| Hard-coded entity IDs and SSIDs | config flow / options flow |
| Nothing | `add_walk` backfill service, daily counters, tests |
