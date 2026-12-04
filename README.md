# Walk Logbook

[![hacs][hacs-badge]][hacs-url]

Automatic, zone-aware **walk logging for Home Assistant** — built for dog walks, works for any
"I step out of the house for a bit" activity — plus **one-tap quick logs** for pee, poop, food,
water, medicine and treats. No collar, no extra hardware, no cloud.

> *Door opens → phone drops home Wi-Fi → walk starts. Phone rejoins home Wi-Fi → walk is logged
> with start, end and duration.* If the phone ever leaves your **allowed zone** during the outing,
> it was an errand, not a walk, and nothing is logged.

```
Dog walk   02 Dec 17:10–17:34 · 24 min (detected automatically)
```

## Screenshots

Captured from a real Home Assistant 2026.11 running this integration (demo data).

<table>
  <tr>
    <td align="center"><b>Walk detected automatically</b><br><sub>Door opened → phone left home Wi-Fi</sub><br><img src="docs/images/dashboard-walking.png" width="360" alt="Dashboard card while a walk is in progress"></td>
    <td align="center"><b>Walk logged + quick logs</b><br><sub>Phone back on Wi-Fi → entry in the logbook</sub><br><img src="docs/images/dashboard-idle.png" width="360" alt="Dashboard card after a walk with the logbook"></td>
  </tr>
</table>

<table>
  <tr>
    <td align="center"><b>Setup: what to watch</b><br><img src="docs/images/setup-entities.png" width="360" alt="Config flow step 1: phone, Wi-Fi sensor, door, zone, notification"></td>
    <td align="center"><b>Setup: Wi-Fi names and timing</b><br><img src="docs/images/setup-timing.png" width="360" alt="Config flow step 2: home Wi-Fi names, quick-log buttons, thresholds"></td>
  </tr>
</table>

<p align="center"><b>Everything the integration creates, per dog</b><br><img src="docs/images/device.png" width="760" alt="Device page with controls, sensors and activity"></p>

## Why another tracker?

Existing dog integrations are manual loggers, pet-door/collar integrations, or presence
detectors that don't measure a duration (see [docs/COMPARISON.md](docs/COMPARISON.md)).
GPS-only approaches fail for walks that stay inside a generous home zone; Wi-Fi drop doesn't.

## Install

**HACS (recommended)**

1. HACS → ⋮ → *Custom repositories* → add `https://github.com/ameetmadan/HA-walk-log-book`, category *Integration*.
2. Install **Walk Logbook**, restart Home Assistant.
3. *Settings → Devices & services → Add integration → Walk Logbook*.

**Manual**: copy `custom_components/walk_logbook/` into your config's `custom_components/`, restart.

## Prerequisites

| You need | How |
|---|---|
| Phone with the **Companion app** | location permission set to **Always** |
| **Wi-Fi SSID sensor** | Companion app → *Settings → Sensors → Connectivity → SSID* (enable it). Android also needs location permission for SSID to be readable. |
| Phone **location** entity | `device_tracker.*` or `person.*` |
| *(recommended)* a door sensor | any `binary_sensor` that turns `on` when the door opens |
| *(recommended)* a zone | a Home Assistant zone that covers everywhere your walks can go |
| *(optional)* a notify entity | e.g. `notify.<your_phone>`, to be told when a walk starts or ends automatically |

## Configure

The setup has two screens.

1. **Entities** — name (e.g. your dog's name), phone location, Wi-Fi SSID sensor, and optionally door sensor, allowed zone, notify entity.
2. **Wi-Fi & timing** — your home Wi-Fi names (the current one is pre-filled; add guest/IoT networks too) and thresholds:

| Setting | Default | Meaning |
|---|---|---|
| Quick-log buttons | pee, poop, food, water | Which event types get a button + "last …" sensor. Also available: medicine, treat. Untick all for walks only. |
| Departure delay | 60 s | Phone must be off home Wi-Fi this long before a walk starts (filters Wi-Fi blips). The walk is back-dated to when Wi-Fi dropped. |
| Return delay | 60 s | Phone must be back on home Wi-Fi this long before the walk ends. |
| Door window | 11 min | The door must have opened within this time of the departure being confirmed. Leave the door sensor empty to disable the door requirement. |
| Shortest / longest walk | 2 / 180 min | Outside this range the outing is discarded (GPS junk, stale connections). |

Everything can be changed later via *Configure* on the integration.

Add one entry per dog/person; each has its own entities and history.

## Entities (for an entry named "Dog")

| Entity | What |
|---|---|
| `binary_sensor.dog_walk_in_progress` | On while tracking. Attributes: `started`, `source` (`auto`/`manual`), `excluded`, `excluded_reason` |
| `sensor.dog_last_walk` | Timestamp of the last walk's end; attributes `started`, `duration_minutes`, `source`, `summary` |
| `sensor.dog_last_walk_duration` | Minutes |
| `sensor.dog_walks_today`, `sensor.dog_walk_time_today` | Daily counters (reset at midnight) |
| `button.dog_start_walk` / `_finish_walk` / `_cancel_walk` | Manual controls |
| `button.dog_log_pee`, `_poop`, `_food`, `_water`, `_medicine`, `_treat` | One-tap quick log (only the types you enabled) |
| `sensor.dog_last_pee`, … | Timestamp of the last event of that type; attributes `today` and `last_7_days` counts |
| `datetime.dog_walk_start_time` | Start of the walk in progress (unavailable otherwise). Change it to correct a late auto-detected start |
| Service `walk_logbook.set_start_time` | Change the running walk's start (`start`, not in the future) |
| Service `walk_logbook.add_walk` | Backfill a past walk (`start`, `end`) |
| Service `walk_logbook.log_event` | Log an event (`event_type`, optional `time` to backdate) — handy for voice assistants, NFC tags, automations |
| Events `walk_logbook_walk`, `walk_logbook_event` | Fired for every logged walk / quick log; use them in your own automations |

Entries appear in the **Logbook** under the integration's name and on the sensor's history.

## Quick logs

Pee, poop, food, water, medicine and treats are logged by hand — one tap on the button, a call to
`walk_logbook.log_event`, or an NFC tag / voice command that triggers it. Each one lands in the
Logbook (`Dog — Pee logged`) and updates the matching "last …" sensor, so you can build things like
"remind me if no food was logged by 9 am":

```yaml
trigger:
  - trigger: time
    at: "09:00:00"
condition:
  - condition: numeric_state
    entity_id: sensor.dog_last_food
    attribute: today
    below: 1
action:
  - action: notify.mobile_app_my_phone
    data: { message: "Nobody has fed the dog yet." }
```

History keeps the latest 500 events per entry. Weight tracking and per-event notes are not included.

## Dashboard

Copy [`dashboard/walk-card.yaml`](dashboard/walk-card.yaml) into a card (*Edit dashboard → Add card → Manual*).
It shows current status, last walk, today's totals, Start/Finish/Cancel, quick-log buttons with "today" counts and recent logbook entries. Delete the quick-log row if you disabled those buttons.

## How detection works

| Step | Rule |
|---|---|
| **Start** | Door opened ≤ *door window* ago **and** phone off every home Wi-Fi for *departure delay* **and** phone inside the allowed zone |
| **Exclude** | While a walk runs, a location report outside the zone marks the *entire* outing excluded, even if you re-enter the zone. A missing/unavailable location is ignored (so a Home Assistant restart mid-walk is safe) |
| **Finish** | Phone back on a home Wi-Fi for *return delay*; logged only if not excluded and within min/max length |
| **Manual start** | Needs the phone inside the zone; finishes automatically on the *next* return to home Wi-Fi, or press Finish |

Also: a restart never starts a walk by itself; a running walk survives restarts; a walk running
longer than the max length is flagged and won't be logged.

## Known limitations (be honest with yourself)

- **Phone reports can be late.** iOS controls background updates; walks are only as accurate as the
  Wi-Fi/location updates the Companion app sends. The Finish/Cancel buttons are the fallback.
- No route recording — iOS background location is too sparse for short walks.
- Backfilled walks appear in the Logbook at the time you added them (the message holds the real times).
- Not verified yet on Android.

## Development

```bash
pip install pytest && pytest tests/test_engine.py        # pure-Python detection engine, no Home Assistant needed
pip install -r requirements_test.txt && pytest           # + Home Assistant integration tests
```

`engine.py` is the whole decision logic with no Home Assistant imports; `coordinator.py` is the
glue; the rest are standard platforms and the config flow. Tested on Home Assistant 2026.10 and
smoke-tested on 2026.11 (which swaps `voluptuous` for `probatio` — handled in `compat.py`).

## Roadmap

- Weight tracking and event notes
- Actionable notification ("Not a walk → Cancel") from the notification itself
- Custom dashboard card
- Weekly totals / streak sensors, per-dog distance goals
- Blueprint for the main-door open/close logbook
- Translations

## License

MIT

[hacs-badge]: https://img.shields.io/badge/HACS-Custom-orange.svg
[hacs-url]: https://hacs.xyz

## Undo a logged walk

Press **Delete last walk** on the integration's device page (or use
`button.press` targeting that button). This removes the saved walk with the
latest start time, including manually added and automatically completed walks.
Repeated presses remove earlier walks. An empty history reports an error.

Last walk, last walk duration, walks today and walk time today immediately
recalculate from the remaining history; with no walks left the last-walk sensors
become unknown and today's totals become zero. The change survives restarts.
An in-progress walk and quick logs are unaffected.

Deletion fires `walk_logbook_walk_deleted` with `name`, `entity_id`, `message`,
`start`, `end`, `duration_minutes` and `source`, and adds a “Walk removed” logbook
entry. It does not fire the completed-walk event. Recorder history and original
logbook entries remain: deletion corrects the integration's current state, not
Home Assistant's historical records. Only the retained history (up to 200 walks)
is available; older evicted walks cannot be restored by deleting newer ones.
