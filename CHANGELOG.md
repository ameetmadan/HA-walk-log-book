# Changelog

## 0.2.0 — 2026-12-04

- The optional notification is now also sent when a walk ends automatically
  (phone back on home Wi-Fi) and is logged. Manual Finish/Cancel do not notify.
- Edit the start time of a walk in progress (`datetime.<name>_walk_start_time` entity or
  `walk_logbook.set_start_time` service) — fixes automatic starts that lag a few minutes behind
  when you actually left. The new start is used for the logged duration.

## 0.1.0 — 2026-12-02

First packaged version, extracted from a hand-written Home Assistant package.

- Automatic walk detection: door opens → phone leaves home Wi-Fi → walk starts;
  phone returns to home Wi-Fi → walk is logged.
- Optional allowed zone: any location report outside it discards the whole outing.
- Start / Finish / Cancel buttons; a manually started walk still auto-finishes.
- Logbook entries, "last walk" / "today" sensors, `add_walk` backfill service.
- Optional notification when a walk starts automatically.
- Quick-log events: pee, poop, food, water, medicine, treat — per-type button and
  "last …" sensor (with today / 7-day counts), logbook entries, `log_event` service
  (optionally backdated). Choose which types to enable; untick all for walks only.
- UI setup and options flow; state survives restarts.
