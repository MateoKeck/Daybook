"""Single-user local calendar adapters. Importing does not require provider libraries."""
from __future__ import annotations

import argparse
import contextlib
from datetime import date, datetime, time, timezone
import getpass
import hashlib
import json
import os
import re
from pathlib import Path
import tempfile
from urllib.parse import quote
import uuid
from zoneinfo import ZoneInfo

CONFIG = Path(os.environ.get("DAYBOOK_CONFIG_DIR", "~/.config/daybook")).expanduser()
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
PROVIDERS = {"google": "Google Calendar", "apple": "Apple Calendar"}
GOOGLE_URL = "https://www.googleapis.com/calendar/v3/calendars/"


def _read(name):
    path = CONFIG / name
    value = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(value, dict):
        raise ValueError("The calendar configuration must be a JSON object.")
    return value


def _write(name, value):
    CONFIG.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=CONFIG, mode="w", delete=False) as out:
        json.dump(value, out)
    os.replace(out.name, CONFIG / name)


def _apple_config():
    stored = _read("apple.json")
    return {key: os.environ.get("DAYBOOK_APPLE_" + key.upper(), stored.get(key, ""))
            for key in ("email", "password", "calendar")}


def status():
    return {"google": bool(_read("google-token.json").get("refresh_token")),
            "apple": all(_apple_config().values())}


def connections():
    configured = status()
    return [{"id": key, "name": name, "connected": configured[key],
             "scope": _scope(key)} for key, name in PROVIDERS.items()]


def _scope(provider):
    group = os.environ.get("DAYBOOK_" + provider.upper() + "_SCOPE",
                           "work" if provider == "google" else "personal").lower()
    return group if group in ("work", "personal") else "personal"


def _instant(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        if len(value) != 10:
            raise ValueError("Timed events require a UTC offset.")
        if zone := os.environ.get("DAYBOOK_TIMEZONE"):
            dt = dt.replace(tzinfo=ZoneInfo(zone))
        else:
            dt = dt.astimezone()
    return dt


def _times(payload):
    if not str(payload.get("title") or "").strip():
        raise ValueError("A calendar event needs a title.")
    parser = date.fromisoformat if payload.get("allDay", False) else _instant
    if parser is _instant and any(len(payload[k]) == 10 for k in ("start", "end")):
        raise ValueError("Timed events need a start and end time.")
    start, end = parser(payload["start"]), parser(payload["end"])
    if end <= start:
        raise ValueError("The event must end after its start.")
    return start, end


def _google_session():
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.credentials import Credentials

    data = _read("google-token.json")
    if not data:
        raise ValueError("Connect Google Calendar first.")
    return AuthorizedSession(Credentials.from_authorized_user_info(data, SCOPES))


def _google_base():
    calendar_id = os.environ.get("DAYBOOK_GOOGLE_CALENDAR", "primary")
    return GOOGLE_URL + quote(calendar_id, safe="") + "/events"


def _google_event(item, *, include_invitees=False):
    start, end = item["start"], item["end"]
    guests = {}
    if include_invitees and not item.get("attendeesOmitted") and item.get("visibility") != "private":
        guests["invitees"] = [a.get("displayName") or a.get("email") or "Unnamed guest"
                              for a in item.get("attendees", []) if not a.get("self")]
    return {**guests, "id": item["id"], "title": item.get("summary") or "Busy",
            "allDay": "date" in start, "start": start.get("dateTime", start.get("date")),
            "end": end.get("dateTime", end.get("date")), "provider": "google",
            "calendar": "google", "scope": _scope("google"),
            "location": item.get("location", ""), "etag": item.get("etag", "")}


@contextlib.contextmanager
def _apple_calendar():
    import caldav

    config = _apple_config()
    if not all(config.values()):
        raise ValueError("Connect Apple Calendar first.")
    with caldav.DAVClient(url="https://caldav.icloud.com", username=config["email"],
                          password=config["password"], timeout=15) as client:
        matches = [c for c in client.principal().calendars()
                   if str(c.name) == config["calendar"]]
        if len(matches) != 1:
            raise ValueError("Select a unique iCloud calendar name in setup.")
        yield matches[0]


class CalendarReviewRequired(ValueError):
    """The provider rejected a stale change before modifying the event."""


def _apple_version(component):
    # The canonical VEVENT includes location, guest addresses and their parameters.
    return hashlib.sha256(component.to_ical()).hexdigest()


def _lookup_apple_event(cal, uid):
    from caldav.lib.error import NotFoundError

    try:
        return cal.event_by_uid(uid)
    except NotFoundError as exc:
        raise CalendarReviewRequired("The iCloud event changed. Review its current details.") from exc


def _apple_event(component, *, include_invitees=False):
    start, end = component.start, component.end
    recurrence = component.get("RECURRENCE-ID")
    uid = str(component["UID"])
    recurring = recurrence is not None or "RRULE" in component or "RDATE" in component
    event_id = uid if not recurring else json.dumps([uid, start.isoformat()])
    guests = {}
    if include_invitees:
        attendees = component.get("ATTENDEE", [])
        if not isinstance(attendees, list):
            attendees = [attendees]
        guests["invitees"] = [str(a.params.get("CN") or str(a).removeprefix("mailto:")) for a in attendees]
    return {**guests, "etag": _apple_version(component), "id": event_id,
            "title": str(component.get("SUMMARY") or "Busy"),
            "start": start.isoformat(), "end": end.isoformat(),
            "allDay": not isinstance(start, datetime), "provider": "apple",
            "calendar": "apple", "scope": _scope("apple"), "readOnly": recurring,
            "location": str(component.get("LOCATION", ""))}


def events(provider, start, end, *, include_invitees=False):
    lower, upper = _instant(start), _instant(end)
    if upper <= lower:
        raise ValueError("The calendar window must have a positive duration.")
    if provider == "apple":
        with _apple_calendar() as cal:
            items = cal.search(event=True, start=lower, end=upper, expand=True)
            return [_apple_event(item.component, include_invitees=include_invitees) for item in items
                    if str(item.component.get("STATUS", "")) != "CANCELLED"]
    if provider != "google":
        raise ValueError("Unknown calendar provider.")
    params = {"timeMin": lower.isoformat(), "timeMax": upper.isoformat(),
              "singleEvents": "true", "orderBy": "startTime", "maxResults": 2500}
    result = []
    with _google_session() as session:
        while True:
            response = session.get(_google_base(), params=params, timeout=15)
            response.raise_for_status()
            page = response.json()
            result.extend(_google_event(item, include_invitees=include_invitees) for item in page.get("items", [])
                          if item.get("status") != "cancelled")
            if not page.get("nextPageToken"):
                return result
            params["pageToken"] = page["nextPageToken"]


def _request_uid(payload):
    key = payload.get("requestId") or str(uuid.uuid4())
    return hashlib.sha256(str(key).encode()).hexdigest()


def _google_apply(op, data):
    url = _google_base()
    headers = {}
    if op != "create":
        url += "/" + quote(data["id"], safe="")
        if data.get("etag"):
            headers["If-Match"] = data["etag"]
    with _google_session() as session:
        if op == "delete":
            response = session.delete(url, headers=headers, timeout=15)
            response.raise_for_status()
            return {"deleted": True}
        start, end = _times(data)
        key = "date" if data.get("allDay") else "dateTime"
        body = {"summary": data["title"], "start": {key: start.isoformat()},
                "end": {key: end.isoformat()}}
        if "location" in data:
            body["location"] = data["location"]
        if op == "create":
            body["id"] = _request_uid(data)
        response = session.request("POST" if op == "create" else "PATCH", url,
                                   headers=headers, json=body, timeout=15)
        response.raise_for_status()
        return _google_event(response.json())


def _apple_apply(op, data):
    tag = data.get("etag")
    if op in {"update", "delete"} and not (isinstance(tag, str) and re.fullmatch(r"[0-9a-f]{64}", tag)):
        raise CalendarReviewRequired("Read the iCloud event again and review its current version.")
    with _apple_calendar() as cal:
        if op == "create":
            start, end = _times(data)
            item = cal.save_event(uid=_request_uid(data), summary=data["title"],
                                  dtstart=start, dtend=end, location=data.get("location", ""),
                                  no_overwrite=True)
            return _apple_event(item.component)
        item = _lookup_apple_event(cal, data["id"])
        # Read data and the strong DAV ETag together. The digest checks the
        # user's preview; If-Match covers the race between this GET and write.
        resource = str(item.url)
        current = cal.client.request(resource, "GET")
        if current.status == 404:
            raise CalendarReviewRequired("The iCloud event changed. Review its current details.")
        if current.status != 200:
            raise ValueError("Could not read the current iCloud event.")
        dav_etag = current.headers.get("ETag", "")
        if not re.fullmatch(r'"[!#-~]*"', dav_etag):
            raise CalendarReviewRequired("iCloud supplied no usable event version. Open Apple Calendar to edit this event.")
        item.data = current.raw
        parts = item.icalendar_instance.walk("VEVENT")
        if len(parts) != 1 or any(key in parts[0] for key in ("RRULE", "RDATE", "RECURRENCE-ID")):
            raise ValueError("Edit individual iCloud recurring events in Apple Calendar.")
        if str(parts[0].get("UID")) != data["id"] or _apple_version(parts[0]) != data["etag"]:
            raise CalendarReviewRequired("The iCloud event changed. Review its current details.")
        headers = {"If-Match": dav_etag}
        comp = parts[0]
        if op == "delete":
            result = cal.client.request(resource, "DELETE", headers=headers)
        else:
            start, end = _times(data)
            for name in ("SUMMARY", "DTSTART", "DTEND", "DURATION", "DTSTAMP"):
                comp.pop(name, None)
            for key, value in (("summary", data["title"]), ("dtstart", start), ("dtend", end),
                               ("dtstamp", datetime.now(timezone.utc))):
                comp.add(key, value)
            if "location" in data:
                comp.pop("LOCATION", None)
                comp.add("location", data["location"])
            headers["Content-Type"] = "text/calendar; charset=utf-8"
            result = cal.client.request(resource, "PUT", item.wire_data, headers=headers)
        if result.status in (404, 412):
            raise CalendarReviewRequired("The iCloud event changed. Review its current details.")
        if result.status not in (200, 204):
            raise ValueError("iCloud did not confirm the calendar change.")
        return {"deleted": True} if op == "delete" else _apple_event(comp)


def apply(provider, operation, payload):
    """Caller must obtain confirmation or explicit upfront approval before invoking."""
    if operation not in {"create", "update", "delete"}:
        raise ValueError("Unsupported calendar operation.")
    if operation != "create" and not payload.get("id"):
        raise ValueError("Select an existing calendar event.")
    if provider == "google":
        return _google_apply(operation, payload)
    if provider == "apple":
        return _apple_apply(operation, payload)
    raise ValueError("Unknown calendar provider.")


list_events = events


def apply_action(action):
    return apply(action["calendar"], action["operation"], action)


def main():
    args = argparse.ArgumentParser(description="Configure Daybook calendars on this computer.")
    args.add_argument("command", choices=["connect-google", "connect-apple", "status"])
    args.add_argument("--client", help="Google desktop OAuth client JSON file")
    selected = args.parse_args()
    if selected.command == "status":
        print(json.dumps(connections(), indent=2))
    elif selected.command == "connect-google":
        from google_auth_oauthlib.flow import InstalledAppFlow

        if not selected.client:
            args.error("Provide --client /path/to/downloaded-client.json")
        flow = InstalledAppFlow.from_client_secrets_file(selected.client, SCOPES)
        credentials = flow.run_local_server(host="127.0.0.1", port=0, prompt="consent")
        if not credentials.refresh_token:
            raise RuntimeError("Google did not supply a refresh token. Reconnect to continue.")
        _write("google-token.json", json.loads(credentials.to_json()))
        print("Google Calendar connected.")
    else:
        import caldav

        email = input("Apple Account email: ").strip()
        password = getpass.getpass("App-specific password: ").strip()
        with caldav.DAVClient(url="https://caldav.icloud.com", username=email,
                              password=password, timeout=15) as client:
            names = [str(c.name) for c in client.principal().calendars()]
        print("\n".join(names))
        selected_calendar = input("Calendar name (exactly as listed): ").strip()
        if names.count(selected_calendar) != 1:
            args.error("Choose one uniquely named calendar.")
        _write("apple.json", {"email": email, "password": password, "calendar": selected_calendar})
        print("Apple Calendar connected.")


if __name__ == "__main__":
    main()
