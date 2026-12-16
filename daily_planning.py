"""Read-only replanning and departure calculations for the workday."""

from datetime import datetime, timedelta
from math import ceil

import alert_calendar
import workday
from assistant_tools import _tool

TEXT = {"type": "string", "minLength": 1, "maxLength": 240}
STAMP = {
    "type": "string",
    "maxLength": 40,
    "description": "ISO 8601 date and time with an explicit UTC offset.",
}
MINUTES = {"type": "integer", "minimum": 1, "maximum": 1440}
BLOCK = {
    "type": "object",
    "properties": {"title": TEXT, "minutes": MINUTES},
    "required": ["title", "minutes"],
    "additionalProperties": False,
}
DEPART = {
    "destination": TEXT,
    "arrival_at": STAMP,
    "travel_minutes": {
        **MINUTES,
        "description": "Travel estimate supplied by the owner or a verified source. Ask if missing.",
    },
    "buffer_minutes": {
        "type": "integer",
        "minimum": 0,
        "maximum": 240,
        "description": "Owner's stated or saved buffer. Ask if unknown.",
    },
}
TOOLS = [
    _tool(
        "replan_day",
        "When the day changes, propose a revised schedule around fixed calendar entries. "
        "Read tasks if needed. Order flexible priorities most important first; mark durations as estimates. "
        "Revise by calling again with the user's changes. No calendar writes.",
        {
            "finish_by": STAMP,
            "available_from": STAMP,
            "priorities": {"type": "array", "maxItems": 12, "items": BLOCK},
        },
        ("finish_by", "priorities"),
    ),
    _tool(
        "plan_departure",
        "Work backward from an arrival, travel estimate and buffer. Read the relevant "
        "reservation/calendar and saved preferences if needed. Ask for missing details.",
        DEPART,
        ("destination", "arrival_at", "travel_minutes"),
    ),
    _tool(
        "schedule_departure_alert",
        "After the owner requests a nudge, review these exact trip details and "
        "schedule one generic phone alert at wrap-up time. The Mac must be awake.",
        DEPART,
        DEPART,
        True,
    ),
]


def text(value, limit=240):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or not value.strip().isprintable()
    ):
        raise ValueError(f"Use one line of text, up to {limit} characters.")
    return value.strip()


def minutes(value, low=1, high=1440):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"Use a whole number of minutes from {low} to {high}.")
    return value


def stamp(value):
    if not isinstance(value, str):
        raise ValueError("Choose a date and time with a UTC offset.")
    dt = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    if (
        dt.tzinfo is None
        or dt.utcoffset() is None
        or dt.utcoffset().total_seconds() % 60
        or dt.second
        or dt.microsecond
    ):
        raise ValueError("Use a date and time to the minute, including its UTC offset.")
    return dt.timestamp()


def local_time(ts, zone):
    return datetime.fromtimestamp(ts, zone).astimezone(zone).isoformat(timespec="minutes")


def departure(args, preferences=None):
    _, zone = alert_calendar._clock(None)
    arrival = stamp(args["arrival_at"])
    travel = minutes(args["travel_minutes"])
    value = args.get("buffer_minutes")
    if value is None:
        import re

        saved = (preferences or {}).get("travel buffer", "")
        match = re.fullmatch(r"(\d{1,3})\s*(?:min|mins|minute|minutes)", saved, re.IGNORECASE)
        if not match:
            raise ValueError("How many extra minutes should I allow before you leave?")
        value = int(match[1])
    buffer = minutes(value, 0, 240)
    destination = text(args["destination"])
    leave = arrival - travel * 60
    wrap = leave - buffer * 60
    return {
        "destination": destination,
        "arrival_at": local_time(arrival, zone),
        "travel_minutes": travel,
        "buffer_minutes": buffer,
        "leave_at": local_time(leave, zone),
        "wrap_at": local_time(wrap, zone),
        "message": f"For {destination}, wrap up at {local_time(wrap, zone)} and leave at {local_time(leave, zone)}. "
        f"That allows {travel} minutes of travel and a {buffer}-minute wrap-up buffer.",
    }


def replan(path, args):
    clock, zone = alert_calendar._clock(None)
    today = clock.date()
    end = stamp(args["finish_by"])
    if datetime.fromtimestamp(end, zone).date() != today:
        raise ValueError("Choose a finish time today in your Daybook time zone.")
    start = max(
        ceil(clock.timestamp() / 60) * 60, stamp(args["available_from"]) if "available_from" in args else 0
    )
    if start >= end:
        raise ValueError("Your finish time must be after you are available.")
    rows = args["priorities"]
    if not isinstance(rows, list) or len(rows) > 12:
        raise ValueError("Choose at most twelve flexible priorities.")
    priorities = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"title", "minutes"}:
            raise ValueError("Each priority needs its title and estimated minutes.")
        priorities.append((text(row["title"]), minutes(row["minutes"])))
    sources, complete, _ = workday._calendar_snapshot(path, today, today + timedelta(days=1), zone)
    if not complete:
        raise ValueError("I couldn’t check all configured calendars. Ask again when they are available.")
    checked, _ = alert_calendar._clock(None)
    start = max(start, ceil(checked.timestamp() / 60) * 60)
    if start >= end:
        raise ValueError("The planning window has ended.")
    events = sorted(
        event
        for source in sources.values()
        for event in source.values()
        if event[0] < end and event[1] > start
    )
    gaps = []
    cursor = start
    for a, b, all_day, _ in events:
        if all_day:
            continue
        if a > cursor:
            gaps.append([cursor, int(a // 60) * 60])
        cursor = max(cursor, ceil(b / 60) * 60)
    if cursor < end:
        gaps.append([cursor, end])
    proposed = []
    deferred = []
    for title, length in priorities:
        gap = next((g for g in gaps if g[1] - g[0] >= length * 60), None)
        if gap is None:
            deferred.append(title)
            continue
        proposed.append(
            {"title": title, "start": local_time(gap[0], zone), "end": local_time(gap[0] + length * 60, zone)}
        )
        gap[0] += length * 60
    fixed = [
        {"title": title, "start": local_time(a, zone), "end": local_time(b, zone), "all_day": all_day}
        for a, b, all_day, title in events
    ]
    sources_read = ", ".join(
        {"daybook": "Daybook", "google": "Google", "apple": "Apple"}.get(k, k) for k in sources
    )
    proposed.sort(key=lambda item: stamp(item["start"]))
    lines = [f"Proposed day plan using {sources_read}. Your existing calendar entries stay in place."]
    all_day_titles = [title for _, _, all_day, title in events if all_day]
    if all_day_titles:
        lines.append(
            "All-day entries include "
            + ", ".join(all_day_titles[:5])
            + ". This draft assumes you can use the gaps between timed commitments."
        )
    lines.extend(f"{p['start']} to {p['end'][11:16]} — {p['title']}" for p in proposed)
    if deferred:
        lines.append("Doesn’t fit before your cutoff: " + ", ".join(deferred) + ".")
    if not priorities:
        lines.append("Tell me which flexible tasks to fit and roughly how long each takes.")
    return {
        "status": "draft",
        "fixed": fixed[:40],
        "total_fixed": len(fixed),
        "proposed": proposed,
        "deferred": deferred,
        "message": "\n".join(lines),
    }
