"""Private activity and opt-in Web Push for the Mac-backed assistant."""
import base64
from contextlib import closing
import json
import os
import re
import sqlite3
from threading import Event, Thread
from time import time
from urllib.parse import urlsplit
from uuid import uuid4


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS alert_rules(sid TEXT PRIMARY KEY, lunch INTEGER DEFAULT 0, catchup INTEGER);
        CREATE TABLE IF NOT EXISTS alert_events(id INTEGER PRIMARY KEY, sid TEXT, source_key TEXT, summary TEXT,
            created REAL, UNIQUE(sid,source_key));
        CREATE INDEX IF NOT EXISTS alert_by_session ON alert_events(sid,id);
        CREATE TABLE IF NOT EXISTS push_identity(id INTEGER PRIMARY KEY CHECK(id=1), private TEXT, public TEXT);
        CREATE TABLE IF NOT EXISTS push_devices(endpoint TEXT PRIMARY KEY, subscription TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS alert_exchanges(id INTEGER PRIMARY KEY, sid TEXT, request_id TEXT,
            place INTEGER, question TEXT, reply TEXT, UNIQUE(sid,request_id));
        CREATE TABLE IF NOT EXISTS push_queue(id INTEGER PRIMARY KEY AUTOINCREMENT, event INTEGER, endpoint TEXT, kind TEXT,
            available REAL, expires REAL, attempts INTEGER DEFAULT 0, claim TEXT, UNIQUE(event,endpoint));
    """)


def record(db, sid, key, summary, notify=False, expires=None):
    now = time()
    inserted = db.execute("INSERT OR IGNORE INTO alert_events(sid,source_key,summary,created) VALUES(?,?,?,?)",
                          (sid, key, summary, now))
    if inserted.rowcount and notify and sid == "main":
        db.execute("INSERT INTO push_queue(event,endpoint,kind,available,expires) "
                   "SELECT ?,endpoint,'activity',?,? FROM push_devices", (inserted.lastrowid, now, min(now+3600,expires) if expires is not None else now+3600))


def push_contact():
    value = os.getenv("DAYBOOK_PUSH_CONTACT", "").strip()
    return value if re.fullmatch(r"mailto:[^\s@<>?#]+@[^\s@<>?#]+\.[^\s@<>?#]+", value) else None


def push_available():
    try:
        import pywebpush
    except ImportError:
        return False
    return bool(push_contact())


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def identity(db):
    existing = db.execute("SELECT private,public FROM push_identity WHERE id=1").fetchone()
    if existing:
        return existing
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_bytes(ser.Encoding.DER, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    public = key.public_key().public_bytes(ser.Encoding.X962, ser.PublicFormat.UncompressedPoint)
    db.execute("INSERT OR IGNORE INTO push_identity VALUES(1,?,?)", (b64(private), b64(public)))
    return db.execute("SELECT private,public FROM push_identity WHERE id=1").fetchone()


def config(path):
    import calendar_api
    enabled = push_available()
    with closing(sqlite3.connect(path)) as db, db:
        public = identity(db)[1] if enabled else None
    return {"enabled": enabled, "public_key": public, "configured_calendars": calendar_api.status()}


def check_endpoint(endpoint):
    if not isinstance(endpoint, str) or len(endpoint) > 4096 or not endpoint.isascii() or any(
            ord(c) <= 32 or ord(c) >= 127 for c in endpoint):
        raise ValueError("Invalid push subscription.")
    url = urlsplit(endpoint)
    # Use only HTTPS origins operated by the browser push services supported by Daybook.
    allowed = {"web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com"}
    if (url.scheme != "https" or url.netloc not in allowed or not url.path.strip("/") or url.fragment):
        raise ValueError("Choose a subscription from Safari, Chrome or Firefox.")
    return endpoint


def subscription_data(value):
    if not isinstance(value, dict) or not isinstance(value.get("keys"), dict):
        raise ValueError("Invalid push subscription.")
    endpoint = check_endpoint(value.get("endpoint"))
    keys = {}
    for name, size in (("auth",16), ("p256dh",65)):
        encoded = value["keys"].get(name)
        if not isinstance(encoded,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", encoded):
            raise ValueError("Invalid push subscription key.")
        try:
            raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
            if len(raw) != size:
                raise ValueError()
            if name == "p256dh":
                from cryptography.hazmat.primitives.asymmetric import ec
                ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
        except ValueError:
            raise ValueError("Invalid push subscription key.") from None
        keys[name] = encoded
    return {"endpoint":endpoint, "keys":keys}


def remove_device(db, endpoint):
    db.execute("DELETE FROM push_devices WHERE endpoint=?", (endpoint,))
    db.execute("DELETE FROM push_queue WHERE endpoint=?", (endpoint,))


def queue_test(db, endpoint=None):
    if not push_available():
        return "Set up Web Push on the Mac first. Open Check my setup for instructions."
    now = time()
    devices = db.execute("SELECT endpoint FROM push_devices" + (" WHERE endpoint=?" if endpoint else ""),
                         (endpoint,) if endpoint else ()).fetchall()
    if not devices:
        return "Enable alerts on your phone first, then send a test."
    for (address,) in devices:
        if not db.execute("SELECT 1 FROM push_queue WHERE endpoint=? AND kind='test' AND expires>?",
                          (address,now)).fetchone():
            db.execute("INSERT INTO push_queue(endpoint,kind,available,expires) VALUES(?,'test',?,?)",
                       (address, now, now+300))
    return "Test alert queued. Check your Lock Screen or paired Watch."


def device_request(path, operation, body):
    field = "subscription" if operation == "subscribe" else "endpoint"
    if set(body) != {field} or operation not in {"subscribe","unsubscribe","test"}:
        raise ValueError("Unrecognized alert setup request.")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if operation == "subscribe":
            if not push_available():
                raise ValueError("Enable Web Push on your Mac first.")
            sub = subscription_data(body[field])
            if (not db.execute("SELECT 1 FROM push_devices WHERE endpoint=?", (sub["endpoint"],)).fetchone()
                    and db.execute("SELECT COUNT(*) FROM push_devices").fetchone()[0] >= 16):
                raise ValueError("Turn off an old device before adding another.")
            db.execute("INSERT OR REPLACE INTO push_devices VALUES(?,?)",
                       (sub["endpoint"], json.dumps(sub)))
            return {"message":"This device is subscribed."}
        endpoint = check_endpoint(body[field])
        if operation == "unsubscribe":
            remove_device(db,endpoint)
            return {"message":"Alerts turned off on this device."}
        return {"message":queue_test(db,endpoint)}


def deliver(subscription, private, kind, tag, ttl=300):
    import requests
    from pywebpush import WebPushException, webpush
    class PushSession(requests.Session):
        def post(self, url, **kwargs):
            return super().post(url, allow_redirects=False, **kwargs)
    try:
        with PushSession() as session:
            response = webpush(subscription, json.dumps({"kind":kind,"tag":tag}),
                               vapid_private_key=private, vapid_claims={"sub":push_contact()},
                               ttl=ttl, timeout=8, requests_session=session)
            return response.status_code
    except WebPushException as exc:
        return exc.status_code or 503
    except requests.RequestException:
        return 503


def dispatch(path):
    """Lease a delivery before leaving SQLite. A stable tag coalesces a crash retry on the phone."""
    if not push_available():
        return False
    now, claim = time(), uuid4().hex
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM push_queue WHERE expires<=?", (now,))
        row = db.execute("SELECT q.id,q.kind,q.attempts,d.subscription,q.expires FROM push_queue q "
                         "JOIN push_devices d USING(endpoint) WHERE q.available<=? ORDER BY q.id LIMIT 1",
                         (now,)).fetchone()
        if not row:
            return False
        key, kind, attempts, stored, expires = row
        db.execute("UPDATE push_queue SET available=?,claim=?,attempts=attempts+1 WHERE id=?", (now+60,claim,key))
        private = identity(db)[0]
    sub = json.loads(stored)
    remaining = expires - time()
    status = deliver(sub, private, kind, f"daybook-{kind}-{key}", ttl=min(300, int(remaining))) if remaining > 0 else 204
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM push_queue WHERE id=? AND claim=?", (key,claim)).fetchone():
            return True
        if status in {404,410}:
            remove_device(db,sub["endpoint"])
        elif status == 429 or status >= 500:
            db.execute("UPDATE push_queue SET available=?,claim=NULL WHERE id=?",
                       (time()+min(600,15*2**min(attempts,5)),key))
        else:
            db.execute("DELETE FROM push_queue WHERE id=?", (key,))
    return True


CATCH = {"catch me up", "catch me up since we last spoke", "what changed since we last spoke",
         "what did i miss", "what did i miss since we last spoke"}
LUNCH = {"if a meeting moves into my lunch break let me know and find another open half hour",
         "if a meeting takes my lunch break let me know and find another open half hour",
         "if a meeting moves into my lunch break let me know", "turn on lunch alerts", "enable lunch alerts",
         "alert me if a meeting overlaps lunch", "let me know if a meeting overlaps my lunch break"}


def intent(text):
    phrase = " ".join(text.casefold().strip().rstrip(".!?").replace(",", " ").split())
    phrase = re.sub(r"^(?:hey )?jarvis\s+", "", phrase)
    phrase = phrase.removeprefix("please ")
    if phrase in CATCH:
        return "catchup"
    if phrase in LUNCH:
        return "lunch"
    return {"check my setup":"setup", "send a test alert":"test", "send me a test alert":"test",
            "stop lunch alerts":"stop_lunch", "turn off lunch alerts":"stop_lunch",
            "stop calendar catch-up":"stop_calendar", "stop calendar catch up":"stop_calendar",
            "start calendar catch-up":"start_calendar", "start calendar catch up":"start_calendar"}.get(phrase)


def prior_exchange(db, sid, text, request_id):
    row = db.execute("SELECT question,reply FROM alert_exchanges WHERE sid=? AND request_id=?",
                     (sid,request_id)).fetchone()
    if row and row[0] != text:
        raise ValueError("This request ID already belongs to different dictation.")
    return row[1] if row else None


def answer(db, sid, state, command):
    if command == "setup":
        import calendar_api
        calendars = calendar_api.status()
        labels = ["Google Calendar " + ("configured" if calendars["google"] else "needs setup"),
                  "Apple Calendar " + ("configured" if calendars["apple"] else "needs setup")]
        devices = db.execute("SELECT COUNT(*) FROM push_devices").fetchone()[0] if sid == "main" else 0
        push = f"{devices} subscribed device(s)." if push_available() else "Web Push needs setup on the Mac."
        return "Your request reached Daybook on the Mac. " + ". ".join(labels) + ". " + push
    if command == "test":
        return queue_test(db) if sid == "main" else "Use the main conversation to test your subscribed devices."
    db.execute("INSERT OR IGNORE INTO alert_rules(sid) VALUES(?)", (sid,))
    if command == "lunch":
        db.execute("UPDATE alert_rules SET lunch=1 WHERE sid=?", (sid,))
        return ("I’ll watch your calendars for meetings overlapping noon to 12:30 PM, local time. "
                "After the first calendar check, I’ll look for a free half hour when a conflict appears. "
                "Enable alerts on your phone for an interruption.")
    if command == "stop_lunch":
        db.execute("UPDATE alert_rules SET lunch=0 WHERE sid=?", (sid,))
        return "Lunch alerts are off."
    if command in {"stop_calendar","start_calendar"}:
        on = int(command == "start_calendar")
        db.execute("UPDATE alert_rules SET catchup=? WHERE sid=?", (on,sid))
        return ("Calendar catch-up is on. Tracking starts with the next calendar check." if on else
                "Calendar catch-up is off. Your lunch alert preference is separate.")
    first = db.execute("SELECT catchup FROM alert_rules WHERE sid=?", (sid,)).fetchone()[0] is None
    if first:
        db.execute("UPDATE alert_rules SET catchup=1 WHERE sid=?", (sid,))
    cursor = state.get("attention_cursor",0)
    since = state.get("last_owner_at",0)
    # Finish the same set of updates even if another ordinary turn intervenes.
    page_end = state.get("attention_page_end")
    if page_end is None:
        page_end = db.execute("SELECT MAX(id) FROM alert_events WHERE sid=?", (sid,)).fetchone()[0] or 0
    else:
        since = 0
    rows = db.execute("SELECT id,summary FROM alert_events WHERE sid=? AND id>? AND id<=? AND created>=? "
                      "ORDER BY id LIMIT 6", (sid,cursor,page_end,since)).fetchall()
    lines = []
    for event_id, summary in rows[:5]:
        if lines and sum(map(len,lines)) + len(summary) > 560:
            break
        lines.append(summary)
        state["attention_cursor"] = event_id
    if len(rows) > len(lines):
        state["attention_page_end"] = page_end
        lines.append("Ask for another catch-up to hear more.")
    else:
        state.pop("attention_page_end",None)
    pending = state.get("pending")
    if pending:
        lines.append("Your " + pending["name"].replace("_"," ") + " is still waiting for your approval.")
    if not lines:
        lines.append("There are no new recorded updates since we last spoke.")
    if first:
        lines.append("I’ll start tracking calendar changes with the next check on your Mac.")
    return "\n".join(lines)


def start_worker(path):
    stop = Event()
    def calendars():
        import alert_calendar
        import logging
        while not stop.is_set():
            try:
                alert_calendar.scan(path)
            except Exception:
                logging.getLogger(__name__).warning("Calendar observation could not finish.")
            stop.wait(60)

    def notifications():
        import logging
        while not stop.is_set():
            try:
                from assistant_records import fire_due
                fire_due(path)
            except Exception:
                logging.getLogger(__name__).warning("Scheduled reminder check could not finish.")
            try:
                sent = dispatch(path)
            except Exception:
                sent = False
                logging.getLogger(__name__).warning("Notification delivery could not finish.")
            stop.wait(0.2 if sent else 5)

    # A slow calendar provider must not delay a test alert or a watched reply.
    Thread(target=calendars,daemon=True,name="daybook-calendar-observation").start()
    Thread(target=notifications,daemon=True,name="daybook-push").start()
    return stop
