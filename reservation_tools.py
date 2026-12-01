"""Restaurant search, approval-scoped booking, and cancellation tools."""
from contextlib import closing
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, ProxyHandler
from uuid import UUID, uuid4


def tool(name, description, fields, approval=False):
    return dict(name=name, description=description, requires_approval=approval,
                parameters={"type": "object", "additionalProperties": False,
                            "required": list(fields), "properties": fields})


string = {"type": "string"}
TOOLS = [
    tool("search_restaurants", "Find dining options for a requested restaurant or cuisine, city, local date, time and party size. Call this read-only tool to show the options in the phone conversation.",
         dict(query=string, city=string, date=string, time=string, party_size={"type": "integer"})),
    tool("book_restaurant", "Book one returned offer. Show its complete terms for approval. Reuse the request UUID for retries.",
         dict(offer_id=string, terms=string, request_id=string), True),
    tool("cancel_restaurant", "Cancel a confirmed booking. Show its returned cancellation terms for approval. Reuse the request UUID for retries.",
         dict(confirmation_id=string, terms=string, request_id=string), True),
]


def definitions():
    return TOOLS


class BookingError(ValueError):
    pass


def text(value, limit=500):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise BookingError("A reservation field is missing or invalid.")
    return value.strip()


def endpoint():
    value = os.getenv("DAYBOOK_BOOKING_ENDPOINT", "").strip().rstrip("/")
    if value:
        u = urlsplit(value)
        if u.scheme != "https" or not u.hostname or u.username or u.password or u.query or u.fragment:
            raise BookingError("Configure a fixed HTTPS reservation endpoint without embedded credentials, query, or fragment.")
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post(base, route, body, key=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    token = os.getenv("DAYBOOK_BOOKING_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    if key:
        headers["Idempotency-Key"] = key
    req = Request(base + "/" + route, json.dumps(body).encode(), headers=headers, method="POST")
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=12) as response:
        raw = response.read(131073)
    if len(raw) > 131072:
        raise BookingError("Oversized reservation provider response.")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise BookingError("Invalid reservation provider response.")
    return data


def database():
    root = Path(os.environ.get("DAYBOOK_DATA_DIR", Path.home() / ".daybook")).expanduser()
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    db = sqlite3.connect(root / "reservations.sqlite", timeout=8)
    db.row_factory = sqlite3.Row
    db.executescript("""
      CREATE TABLE IF NOT EXISTS offers (id TEXT PRIMARY KEY, provider TEXT, remote TEXT, terms TEXT, expires TEXT);
      CREATE TABLE IF NOT EXISTS bookings (id TEXT, provider TEXT, terms TEXT, cancelled INTEGER DEFAULT 0, PRIMARY KEY (provider,id));
      CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, fingerprint TEXT, result TEXT);
    """)
    return db


def instant(value):
    stamp = datetime.fromisoformat(text(value, 60).replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise BookingError("Offer expiry must include a timezone.")
    return stamp.astimezone(timezone.utc)


def query_fields(args):
    day = date.fromisoformat(text(args["date"], 10)).isoformat()
    hour = text(args["time"], 5)
    party = args["party_size"]
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", hour) or type(party) is not int or not 1 <= party <= 30:
        raise BookingError("Enter a valid time and a party size of 1–30.")
    return dict(query=text(args["query"], 160), city=text(args["city"], 120),
                date=day, time=hour, party_size=party)


def search_url(query):
    term = f"{query['query']} {query['city']}"
    return "https://www.opentable.com/s/?" + urlencode({
        "term": term, "dateTime": f"{query['date']}T{query['time']}", "covers": query["party_size"]})


def search(base, args):
    query = query_fields(args)
    handoff = search_url(query)
    fallback = dict(status="handoff", url=handoff, query=query,
                    message="Open the OpenTable search in your Daybook conversation to check tables and finish booking.")
    if not base:
        return fallback
    try:
        offers = post(base, "availability", query).get("offers")
    except (ValueError, OSError):
        fallback["message"] = "Live availability is unavailable. Open restaurant search to check and book directly."
        return fallback
    if not isinstance(offers, list) or len(offers) > 100:
        raise BookingError("Invalid restaurant availability response.")
    choices = []
    with closing(database()) as db, db:
        for candidate in offers:
            if not isinstance(candidate, dict) or type(candidate.get("fee_minor")) is not int or candidate["fee_minor"] != 0:
                continue
            remote = text(candidate.get("offer_id"), 200)
            expiry = instant(candidate.get("expires_at"))
            if expiry <= datetime.now(timezone.utc):
                continue
            place = text(candidate.get("restaurant"), 160)
            when = text(candidate.get("time"), 5)
            query_fields({**query, "time": when})
            terms = f"{place}, {query['city']}, {query['date']} at {when}, party of {query['party_size']}. Booking fee: 0. " + text(candidate.get("terms"), 650)
            offer = str(uuid4())
            db.execute("INSERT INTO offers VALUES(?,?,?,?,?)", (offer, base, remote, terms, expiry.isoformat()))
            choices.append(dict(offer_id=offer, restaurant=place, time=when, terms=terms, expires_at=expiry.isoformat()))
    return dict(status="available" if choices else "no_availability", offers=choices, url=handoff, query=query)


def mutate(base, name, args):
    if not base:
        raise BookingError("An operator must configure a reservation provider for automatic booking.")
    key = str(UUID(text(args["request_id"], 36)))
    booking = name == "book_restaurant"
    subject = text(args["offer_id" if booking else "confirmation_id"], 200)
    terms = text(args["terms"], 1800)
    fingerprint = hashlib.sha256(json.dumps([base, name, subject, terms]).encode()).hexdigest()
    uncertain = dict(status="uncertain", request_id=key,
                     message="Check the provider using this request ID before attempting another reservation action.")
    with closing(database()) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM requests WHERE id=?", (key,)).fetchone()
            if row:
                if row["fingerprint"] != fingerprint:
                    raise BookingError("That request ID was used for different reservation details.")
                return json.loads(row["result"])
            if booking:
                row = db.execute("SELECT * FROM offers WHERE id=? AND provider=?", (subject, base)).fetchone()
                if not row or row["terms"] != terms or instant(row["expires"]) <= datetime.now(timezone.utc):
                    raise BookingError("Select an unexpired offer and approve its exact terms.")
                body = dict(offer_id=row["remote"], expected_terms=terms, maximum_charge_minor=0)
                # One attempt per local offer, even with another request ID.
                db.execute("DELETE FROM offers WHERE id=?", (subject,))
            else:
                row = db.execute("SELECT * FROM bookings WHERE id=? AND provider=?", (subject, base)).fetchone()
                if not row or not row["terms"] or row["terms"] != terms or row["cancelled"]:
                    raise BookingError("This booking has no available cancellation matching those terms.")
                body = dict(confirmation_id=subject, expected_terms=terms, maximum_charge_minor=0)
                db.execute("UPDATE bookings SET cancelled=1 WHERE id=? AND provider=?", (subject, base))
            db.execute("INSERT INTO requests VALUES(?,?,?)", (key, fingerprint, json.dumps(uncertain)))
        try:
            result = post(base, "bookings" if booking else "cancellations", body, key)
            status = "confirmed" if booking else "cancelled"
            receipt = text(result.get("confirmation_id"), 200)
            if result.get("status") != status or (not booking and receipt != subject):
                return uncertain
            output = dict(status=status, confirmation_id=receipt, request_id=key)
            with db:
                if booking:
                    cancel_terms = None
                    if type(result.get("cancel_fee_minor")) is int and result["cancel_fee_minor"] == 0 and result.get("cancel_terms"):
                        cancel_terms = f"Cancel reservation {receipt}. {terms} Cancellation fee: 0. " + text(result["cancel_terms"], 250)
                        output["cancel_terms"] = cancel_terms
                    db.execute("INSERT INTO bookings(id,provider,terms) VALUES(?,?,?)", (receipt, base, cancel_terms))
                db.execute("UPDATE requests SET result=? WHERE id=?", (json.dumps(output), key))
            return output
        except (ValueError, OSError, sqlite3.Error):
            return uncertain


def execute(name, args):
    definition = next((item for item in TOOLS if item["name"] == name), None)
    if not definition or not isinstance(args, dict) or set(args) != set(definition["parameters"]["required"]):
        raise BookingError("Invalid reservation tool or arguments.")
    base = endpoint()
    try:
        return search(base, args) if name == "search_restaurants" else mutate(base, name, args)
    except (OSError, URLError, sqlite3.Error):
        raise BookingError("The reservation provider or local reservation store is unavailable.") from None
