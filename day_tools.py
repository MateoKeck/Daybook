"""Workspace-backed daily brief, local agenda and forecast tools."""
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4
from zoneinfo import ZoneInfo

import calendar_api
import server

TEXT = {"type": "string", "minLength": 1, "maxLength": 500}
DATE = {**TEXT, "description": "YYYY-MM-DD", "maxLength": 10}
TIME = {**TEXT, "description": "Use a 24-hour HH:MM time, for example 10:30. Omit seconds.",
        "maxLength": 5, "pattern": r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$"}
EVENT = {"title": TEXT, "date": DATE, "endDate": DATE, "time": TIME, "endTime": TIME,
         "allDay": {"type": "boolean"}, "scope": {"type": "string", "enum": ["Work", "Personal"]}}
SELECTION = {"id": TEXT, "expected_title": TEXT, "review_token": {**TEXT, "maxLength": 64}}


def tool(name, description, props, required=(), *, approval=False, mutates=False):
    return {"name": name, "description": description, "requires_approval": approval, "mutates": mutates,
            "parameters": {"type": "object", "properties": props, "required": list(required),
                           "additionalProperties": False}}


TOOLS = [
    tool("today_brief", "Read Daybook tasks due or overdue, local events, and connected provider events "
         "for a date. For a morning briefing or 'what needs my attention', set briefing=true to get the "
         "agenda, outstanding work and forecast together. Otherwise return detailed rows, sample labels, "
         "review tokens and workspaceVersion.", {"date": DATE, "briefing": {"type": "boolean"}}),
    tool("weather_forecast", "Read current conditions and seven daily forecasts for the configured location. "
         "Optional date selects one daily forecast. Times are local to the forecast location.", {"date": DATE}),
    tool("task_complete", "Mark this exact Daybook task completed; pick its ID, expected title and "
         "review token from today_brief.", SELECTION, SELECTION, mutates=True),
    tool("task_reschedule", "Move the due date/time for this exact Daybook task. Use today_brief to obtain "
         "its ID, expected title and review token. Omitted time keeps its current time.",
         {**SELECTION, "date": DATE, "time": TIME}, [*SELECTION, "date"], mutates=True),
    tool("local_event_create", "Add an event to the local Daybook calendar. Read today_brief for the "
         "workspaceVersion before proposing. Supply time and endTime for timed events; all-day endDate "
         "is exclusive. An omitted endDate defaults to the same day (next day for all-day).",
         {**EVENT, "expected_version": {"type": "integer", "minimum": 0,
                                        "description": "Call today_brief and copy its workspaceVersion here."}},
         ["title", "date", "expected_version"], approval=True, mutates=True),
    tool("local_event_update", "Edit a selected local calendar event. Get its ID, expected title and "
         "review token from today_brief, then supply only the edited fields.",
         {**SELECTION, **EVENT}, SELECTION, approval=True, mutates=True),
]


def definitions():
    return TOOLS


def queue():
    directory = Path(os.getenv("DAYBOOK_DATA_DIR", server.APP_HOME)).expanduser()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    return server.ActionQueue(directory / "actions.sqlite3")


def selected_day(value=None):
    if value is not None:
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", value):
            raise ValueError("Use YYYY-MM-DD.")
        return date.fromisoformat(value)
    zone = os.getenv("DAYBOOK_TIMEZONE")
    return datetime.now(ZoneInfo(zone) if zone else None).date()


def token(item):
    body = json.dumps(item, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return sha256(body).hexdigest()


def display(item):
    return {**item, "sample": bool(item.get("sample")), "review_token": token(item)}


def span_end(item):
    end = item.get("endDate") or item.get("date", "")
    if item.get("lastDate"):
        return item["lastDate"]
    if end > item.get("date", "") and (item.get("allDay") or item.get("endTime") == "00:00"):
        return (selected_day(end) - timedelta(days=1)).isoformat()
    return end


def brief(args):
    when = selected_day(args.get("date"))
    day = when.isoformat()
    snapshot = queue().workspace()
    state = snapshot["state"] or {}
    events = [display(e) for e in state.get("events", [])
              if e.get("date", "") <= day <= span_end(e)]
    tasks = [display(t) for t in state.get("tasks", []) if t.get("date") and
             (t["date"] == day or (t["date"] < day and not t.get("done")))]
    calendars = {}
    try:
        configured = calendar_api.status()
    except (OSError, ValueError):
        configured = {}
    for calendar in ("google", "apple"):
        if not configured.get(calendar):
            calendars[calendar] = {"status": "disconnected" if calendar in configured else "unavailable"}
            continue
        try:
            rows = calendar_api.list_events(calendar, day, (when + timedelta(days=1)).isoformat())
            calendars[calendar] = {"status": "connected", "events": rows}
        except Exception:
            calendars[calendar] = {"status": "unavailable"}
    events.sort(key=lambda event: event.get("time", ""))
    tasks.sort(key=lambda task: (task["date"], task.get("time", "")))
    if args.get("briefing"):
        return personal_brief(day, events, tasks, calendars)
    return {"date": day, "workspaceVersion": snapshot["version"], "localEvents": events,
            "tasks": tasks, "providerCalendars": calendars,
            "sampleNotice": "Rows marked sample are examples." if any(i["sample"] for i in tasks + events) else None}


def personal_brief(day, events, tasks, calendars):
    def highlights(rows, fields):
        # Keep a busy calendar from crowding deadlines and other sources out of a spoken brief.
        return {"total": len(rows), "items": [
            {key: row[key] for key in fields if key in row} for row in rows[:5]]}

    agenda = {"daybook": highlights([e for e in events if not e["sample"]],
                                     ("title", "scope", "date", "time", "endDate", "endTime", "allDay"))}
    for provider, calendar in calendars.items():
        source = {"status": calendar["status"]}
        if source["status"] == "connected":
            source.update(highlights(calendar["events"], ("title", "scope", "start", "end", "allDay")))
        agenda[provider] = source
    outstanding = [t for t in tasks if not t["sample"] and not t.get("done")]
    task_fields = ("title", "date", "time", "kind", "scope")
    try:
        weather = forecast({"date": day})
    except ValueError:
        # Invalid location settings must not hide the day's agenda.
        weather = {"status": "unavailable", "error": "Check the Daybook weather location settings."}
    return {"date": day, "agenda": agenda,
            "overdue": highlights([t for t in outstanding if t["date"] < day], task_fields),
            "dueToday": highlights([t for t in outstanding if t["date"] == day], task_fields),
            "forecast": {key: value for key, value in weather.items() if key != "current"}}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def condition(code):
    groups = [
        ((0,), "Clear"), ((1,), "Mainly clear"), ((2,), "Partly cloudy"), ((3,), "Overcast"),
        ((45, 48), "Fog"), ((51, 53, 55), "Drizzle"), ((56, 57), "Freezing drizzle"),
        ((61, 63, 65), "Rain"), ((66, 67), "Freezing rain"), ((71, 73, 75, 77), "Snow"),
        ((80, 81, 82), "Rain showers"), ((85, 86), "Snow showers"), ((95, 96, 99), "Thunderstorm"),
    ]
    return next((name for codes, name in groups if code in codes), None)


def forecast(args):
    custom = [os.getenv("DAYBOOK_WEATHER_" + k) for k in ("CITY", "LATITUDE", "LONGITUDE")]
    if any(custom) and not all(custom):
        raise ValueError("Configure the weather city, latitude, and longitude together.")
    city, lat, lon = custom if all(custom) else ("San Francisco", "37.7749", "-122.4194")
    latitude, longitude = float(lat), float(lon)
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("Choose valid forecast coordinates.")
    wanted = selected_day(args["date"]).isoformat() if "date" in args else None
    params = {"latitude": latitude, "longitude": longitude, "current": "temperature_2m,weather_code",
              "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
              "temperature_unit": "fahrenheit", "forecast_days": 7, "timezone": "auto"}
    request = Request("https://api.open-meteo.com/v1/forecast?" + urlencode(params),
                      headers={"Accept": "application/json"})
    base = {"city": city, "source": "Open-Meteo", "sourceURL": "https://open-meteo.com/",
            "temperatureUnit": "°F", "precipitationProbabilityUnit": "%", "weatherCodeSystem": "WMO"}
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            data = json.loads(response.read(65536))
        current, daily = data["current"], data["daily"]
        def number(v):
            return v if type(v) in (int, float) and math.isfinite(v) else None
        days = [{"date": d, "high": number(daily["temperature_2m_max"][i]), "low": number(daily["temperature_2m_min"][i]),
                 "rainProbability": number(daily["precipitation_probability_max"][i]),
                 "condition": condition(daily["weather_code"][i]), "weatherCode": number(daily["weather_code"][i])} for i,d in enumerate(daily["time"]) if not wanted or d == wanted]
        return {**base, "status": "available" if days else "outside_forecast_range", "timezone": data["timezone"],
                "current": {"localTime": current["time"], "temperature": number(current["temperature_2m"]),
                            "weatherCode": number(current["weather_code"]), "condition": condition(current["weather_code"])}, "daily": days}
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return {**base, "status": "unavailable", "error": "Live forecast unavailable. Try again later."}


def event_fields(original, args):
    patch = {k:v for k,v in args.items() if k in EVENT}
    if original and "date" in patch and "endDate" not in patch:
        old = selected_day(original["date"])
        start = selected_day(patch["date"])
        if original.get("endDate"):
            patch["endDate"] = (selected_day(original["endDate"]) + (start - old)).isoformat()
    item = {**original, **patch}
    start = selected_day(item["date"])
    allday = item.get("allDay", False)
    end = selected_day(item["endDate"]) if item.get("endDate") else start + timedelta(days=int(allday))
    if allday:
        if end <= start:
            raise ValueError("All-day end must be an exclusive later date.")
        item["time"] = item["endTime"] = ""
    elif not item.get("time") or not item.get("endTime") or (end, item["endTime"]) <= (start, item["time"]):
        raise ValueError("Supply a start time and a later end.")
    item.pop("lastDate", None)
    item.update(endDate=end.isoformat(), scope=item.get("scope", "Personal"), allDay=allday)
    item["lastDate"] = span_end(item)
    return item


def change(name, args):
    store = queue()
    snapshot = store.workspace()
    state = snapshot["state"] or {"tasks": [], "events": [], "proposals": [], "agents": [], "sample": False}
    key = "tasks" if name.startswith("task_") else "events"
    rows = state.setdefault(key, [])
    if name == "local_event_create":
        if args["expected_version"] != snapshot["version"]:
            return {"status": "failed", "error": "The workspace changed. Review a fresh brief before creating the event."}
        item = event_fields({}, args)
        item.update(id=uuid4().hex, sample=False)
        rows.append(item)
    else:
        matches = [idx for idx, row in enumerate(rows) if row.get("id") == args["id"]]
        if len(matches) != 1:
            return {"status": "failed", "error": "The selected item is missing or ambiguous. Review a fresh brief."}
        index = matches[0]
        old = rows[index]
        if token(old) != args["review_token"] or old.get("title") != args["expected_title"]:
            return {"status": "failed", "error": "The selected item changed. Review a fresh brief."}
        if name == "task_complete":
            item = {**old, "done": True}
        elif name == "task_reschedule":
            item = {**old, "date": selected_day(args["date"]).isoformat()}
            if "time" in args:
                item["time"] = args["time"]
        else:
            if not set(args).intersection(EVENT):
                raise ValueError("Choose an event field to change.")
            item = event_fields(old, args)
        rows[index] = item
    try:
        saved = store.save_workspace({"version": snapshot["version"], "state": state})
    except server.Problem as exc:
        if exc.status == 409:
            return {"status": "failed", "error": "A concurrent edit won. Read the current brief and review again."}
        raise
    return {"status": "completed", "item": display(item), "workspaceVersion": saved["version"]}


def execute(name, args):
    definition = next((d for d in TOOLS if d["name"] == name), None)
    if not definition:
        raise ValueError("Unknown day tool.")
    schema = definition["parameters"]
    if not isinstance(args, dict) or set(args) - schema["properties"].keys() or set(schema["required"]) - args.keys():
        raise ValueError("Invalid day tool arguments.")
    for k,v in args.items():
        field = schema["properties"][k]
        if field["type"] == "string" and (not isinstance(v, str) or not v.strip() or len(v) > field.get("maxLength", 500)):
            raise ValueError("Invalid text argument.")
        if field["type"] == "boolean" and type(v) is not bool:
            raise ValueError("Invalid boolean.")
        if field["type"] == "integer" and (type(v) is not int or v<0):
            raise ValueError("Invalid version.")
        if "enum" in field and v not in field["enum"]:
            raise ValueError("Invalid option.")
        if k in ("date", "endDate"):
            selected_day(v)
        if k in ("time", "endTime") and not re.fullmatch(TIME["pattern"], v):
            raise ValueError("Use a 24-hour HH:MM time.")
    if name == "today_brief":
        return brief(args)
    if name == "weather_forecast":
        return forecast(args)
    try:
        return change(name, args)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}
