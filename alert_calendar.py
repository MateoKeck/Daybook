"""Read-only calendar observation for opted-in conversations on the Mac."""
from contextlib import closing
from datetime import date, datetime, time, timedelta
import json
from math import ceil
import os
from pathlib import Path
import sqlite3
from uuid import uuid4
from zoneinfo import ZoneInfo

import calendar_api


WINDOW = timedelta(days=7)
HALF_HOUR = 30 * 60


def _wall(day, hour, zone):
    return datetime.combine(day, time(hour), tzinfo=zone).timestamp()


def _events(rows, source, lower, upper, zone):
    """Keep only fields needed for comparisons and free-slot calculations."""
    events = {}
    for row in rows:
        if row.get("sample"):
            continue
        all_day = bool(row.get("allDay"))
        if source == "daybook":
            first = date.fromisoformat(row["date"])
            last = date.fromisoformat(row["endDate"]) if row.get("endDate") else first + timedelta(days=int(all_day))
            if last < lower or first >= upper:
                continue
            start = datetime.combine(first, time.min if all_day else time.fromisoformat(row["time"]), zone)
            end = datetime.combine(last, time.min if all_day else time.fromisoformat(row["endTime"]), zone)
        elif all_day:
            start = datetime.combine(date.fromisoformat(row["start"]), time.min, zone)
            end = datetime.combine(date.fromisoformat(row["end"]), time.min, zone)
        else:
            start, end = (datetime.fromisoformat(row[key]) for key in ("start", "end"))
            if start.tzinfo is None or end.tzinfo is None:
                raise ValueError("Provider event has no timezone.")
        a, b = start.timestamp(), end.timestamp()
        if b <= a:
            raise ValueError("Invalid event interval.")
        if a < _wall(upper, 0, zone) and b > _wall(lower, 0, zone):
            event_id = row["id"]
            if not isinstance(event_id, str) or not event_id or event_id in events:
                raise ValueError("Calendar returned ambiguous event identities.")
            title = " ".join(str(row.get("title") or "A meeting").split())[:160]
            events[event_id] = (a, b, all_day, title)
    return events


def _read_sources(path, lower, upper, zone):
    from server import ActionQueue
    available = {}
    complete = True
    try:
        workspace = ActionQueue(Path(path).with_name("actions.sqlite3")).workspace()["state"] or {}
        available["daybook"] = _events(workspace.get("events", []), "daybook", lower, upper, zone)
    except (KeyError, TypeError, ValueError, sqlite3.Error, OSError):
        complete = False
    try:
        configured = calendar_api.status()
    except (ValueError, OSError):
        return available, False, set()
    disconnected = set()
    for source in ("google", "apple"):
        if not configured[source]:
            disconnected.add(source)
            continue
        try:
            rows = calendar_api.list_events(source, lower.isoformat(), upper.isoformat())
            available[source] = _events(rows, source, lower, upper, zone)
        except Exception:
            # A failed provider cannot verify a free slot. Keep its last good baseline.
            complete = False
    return available, complete, disconnected


def _when(stamp, zone):
    return datetime.fromtimestamp(stamp, zone).strftime("%a %b %d at %I:%M %p")


def _lunch_day(start, end, now, zone):
    day = max(datetime.fromtimestamp(start, zone).date(), now.date())
    lunch = _wall(day, 12, zone)
    if max(now.timestamp(), start) >= lunch + HALF_HOUR:
        day += timedelta(days=1)
        lunch = _wall(day, 12, zone)
    return day if start < lunch + HALF_HOUR and end > lunch else None


def _free_slot(day, busy, zone):
    candidate = _wall(day, 12, zone) + HALF_HOUR
    end_of_day = _wall(day, 18, zone)
    for start, end in busy:
        if end <= candidate:
            continue
        if start >= candidate + HALF_HOUR:
            break
        candidate = ceil(end / 60) * 60
    return candidate if candidate + HALF_HOUR <= end_of_day else None


def _notice(old, event, now, zone, lunch, complete, busy):
    start, end, all_day, title = event
    if all_day or end <= now.timestamp():
        return None
    if old is None:
        summary = f"{title} was added for {_when(start, zone)}."
    elif old[0] != start or old[2]:
        summary = f"{title} moved to {_when(start, zone)}."
    elif old[1] != end:
        summary = f"{title} now ends {_when(end, zone)}."
    else:
        return None
    day = _lunch_day(start, end, now, zone) if lunch else None
    slot = None
    if day:
        summary += " It overlaps your noon lunch."
        if complete:
            slot = _free_slot(day, busy, zone)
            if slot is not None:
                summary += f" Your next free half hour starts {_when(slot, zone)}."
            else:
                summary += " There is no free half hour before 6 PM."
        else:
            summary += " I couldn't verify a free half hour across your calendars."
    return summary, bool(day), slot


def _clock(now):
    zone = ZoneInfo(os.environ["DAYBOOK_TIMEZONE"]) if os.getenv("DAYBOOK_TIMEZONE") else None
    return (now or datetime.now().astimezone()).astimezone(zone), zone


def _save_offer(db, sid, source, key, event, sources, summary, slot, zone):
    start = datetime.fromtimestamp(slot).astimezone(zone)
    end = datetime.fromtimestamp(slot + HALF_HOUR).astimezone(zone)
    public = {"id": uuid4().hex, "summary": summary, "start": start.isoformat(), "end": end.isoformat(),
              "date": start.date().isoformat(), "time": start.strftime("%H:%M"),
              "endDate": end.date().isoformat(), "endTime": end.strftime("%H:%M")}
    data = {"public": public, "source": source, "event": key, "interval": event[:2],
            "calendars": sorted(sources)}
    db.execute("INSERT OR REPLACE INTO alert_lunch_offers VALUES(?,?,?)",
               (sid, slot, json.dumps(data)))


def _saved_offer(db, sid, now):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alert_lunch_offers'").fetchone():
        return None
    row = db.execute("""SELECT data FROM alert_lunch_offers JOIN alert_rules USING(sid)
                        WHERE sid=? AND lunch=1 AND starts>?""", (sid, now.timestamp())).fetchone()
    return json.loads(row[0]) if row else None


def latest_offer(db, sid):
    """The current suggestion for display. Always check it again before taking action."""
    saved = _saved_offer(db, sid, datetime.now().astimezone())
    return saved["public"] if saved else None


def _still_free(saved, sources, now, zone):
    item = saved["public"]
    day = date.fromisoformat(item["date"])
    start = datetime.fromisoformat(item["start"]).timestamp()
    end = datetime.fromisoformat(item["end"]).timestamp()
    local = datetime.fromtimestamp(start, zone)
    original = sources.get(saved["source"], {}).get(saved["event"])
    if (not original or list(original[:2]) != saved["interval"] or original[2]
            or not set(saved["calendars"]).issubset(sources)
            or local.date() != day or local.strftime("%H:%M") != item["time"]
            or start <= now.timestamp() or start < _wall(day, 12, zone) + HALF_HOUR
            or end != start + HALF_HOUR or end > _wall(day, 18, zone)):
        return False
    lunch = _wall(day, 12, zone)
    if original[0] >= lunch + HALF_HOUR or original[1] <= lunch:
        return False
    return all(a >= end or b <= start for rows in sources.values() for a, b, _, _ in rows.values())


def review_offer(path, sid, offer_id, now=None):
    """Recheck this exact offer without reserving a slot or changing the calendar."""
    clock, zone = _clock(now)
    with closing(sqlite3.connect(path)) as db:
        saved = _saved_offer(db, sid, clock)
    if not saved or saved["public"]["id"] != offer_id:
        raise ValueError("That lunch suggestion is no longer available.")
    day = date.fromisoformat(saved["public"]["date"])
    sources, complete, _ = _read_sources(path, day, day + timedelta(days=1), zone)
    if not complete:
        raise ValueError("I couldn't verify all your calendars. Try again when they are available.")
    checked, zone = _clock(now)
    if not _still_free(saved, sources, checked, zone):
        raise ValueError("Your calendar changed. Review your current availability before scheduling lunch.")
    with closing(sqlite3.connect(path)) as db:
        if _saved_offer(db, sid, checked) != saved:
            raise ValueError("That lunch suggestion has changed. Open the latest suggestion.")
    return saved["public"]


def scan(path, now=None):
    """Compare seven local days, once per source, sharing reads across opted-in sessions."""
    from daybook_alerts import record
    now, zone = _clock(now)
    lower, upper = now.date(), now.date() + WINDOW
    with closing(sqlite3.connect(path)) as db, db:
        rules = db.execute("SELECT sid,lunch,catchup FROM alert_rules WHERE lunch OR catchup").fetchall()
        db.execute("""CREATE TABLE IF NOT EXISTS alert_calendar_state
            (sid TEXT NOT NULL, source TEXT NOT NULL, revision TEXT NOT NULL,
             until REAL NOT NULL, entries TEXT NOT NULL, PRIMARY KEY(sid,source))""")
        db.execute("""CREATE TABLE IF NOT EXISTS alert_lunch_offers
            (sid TEXT PRIMARY KEY, starts REAL NOT NULL, data TEXT NOT NULL)""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS alert_lunch_disabled AFTER UPDATE ON alert_rules
            WHEN NEW.lunch=0 BEGIN DELETE FROM alert_lunch_offers WHERE sid=NEW.sid; END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS alert_lunch_removed AFTER DELETE ON alert_rules
            BEGIN DELETE FROM alert_lunch_offers WHERE sid=OLD.sid; END""")
        db.execute("DELETE FROM alert_lunch_offers WHERE starts<=?", (now.timestamp(),))
        # Clear the old baseline even when the user switches off and back on between polls.
        db.execute("""CREATE TRIGGER IF NOT EXISTS alert_calendar_disabled AFTER UPDATE ON alert_rules
            WHEN NOT (NEW.lunch OR NEW.catchup)
            BEGIN DELETE FROM alert_calendar_state WHERE sid=NEW.sid; END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS alert_calendar_removed AFTER DELETE ON alert_rules
            BEGIN DELETE FROM alert_calendar_state WHERE sid=OLD.sid; END""")
        db.execute("DELETE FROM alert_calendar_state WHERE sid NOT IN "
                   "(SELECT sid FROM alert_rules WHERE lunch OR catchup)")
        if not rules:
            return
        observed = {(sid, source): revision for sid, source, revision in
                    db.execute("SELECT sid,source,revision FROM alert_calendar_state")}
    sources, complete, disconnected = _read_sources(path, lower, upper, zone)
    busy = sorted((start, end) for rows in sources.values() for start, end, _, _ in rows.values())
    until = _wall(upper, 0, zone)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for sid, lunch, catchup in rules:
            if db.execute("SELECT lunch,catchup FROM alert_rules WHERE sid=?", (sid,)).fetchone() != (lunch, catchup):
                continue
            current = dict(db.execute("SELECT source,revision FROM alert_calendar_state WHERE sid=?", (sid,)))
            expected = {source: rev for (owner, source), rev in observed.items() if owner == sid}
            if current != expected:
                continue  # Another scan advanced before these calendar reads finished.
            saved = _saved_offer(db, sid, now)
            if saved and (set(saved["calendars"]) & disconnected or (complete and not _still_free(saved, sources, now, zone))):
                db.execute("DELETE FROM alert_lunch_offers WHERE sid=?", (sid,))
            for source in disconnected:
                db.execute("DELETE FROM alert_calendar_state WHERE sid=? AND source=? AND revision=?",
                           (sid, source, observed.get((sid, source))))
            for source, rows in sources.items():
                previous = db.execute("SELECT revision,until,entries FROM alert_calendar_state WHERE sid=? AND source=?",
                                      (sid, source)).fetchone()
                entries = json.dumps({key: row[:3] for key, row in rows.items()}, sort_keys=True)
                if previous and (until, entries) == previous[1:]:
                    continue
                revision = uuid4().hex
                if previous:
                    old = json.loads(previous[2])
                    for key, event in rows.items():
                        # A date newly entering the rolling window is not evidence of a calendar edit.
                        if key not in old and event[0] >= previous[1]:
                            continue
                        notice = _notice(old.get(key), event, now, zone, lunch, complete, busy)
                        if notice and (catchup or notice[1]):
                            summary, notify, slot = notice
                            record(db, sid, f"calendar:{uuid4().hex}", summary, notify=notify)
                            if slot is not None:
                                _save_offer(db, sid, source, key, event, sources, summary, slot, zone)
                db.execute("INSERT OR REPLACE INTO alert_calendar_state VALUES(?,?,?,?,?)",
                           (sid, source, revision, until, entries))
