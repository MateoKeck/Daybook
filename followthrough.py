"""Persistent, one-shot wakeups for the user's goals and shared items."""
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
import logging
import os
import imaplib
import re
import sqlite3
from threading import Event, Thread
from time import time
from uuid import uuid4

import email_tools
import daybook_alerts

GOAL = re.compile(r"^(?:own this until (?:it['’]s|it is) done|follow (?:through|up) on|track (?:this|a) goal)\s*[:,\-]?\s+(.+)$", re.I | re.S)


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def clean_instruction(value):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= 2000:
        raise ValueError("Give Daybook an instruction of up to 2,000 characters.")
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise ValueError("Enter valid text.") from None
    return value.strip()


class Store:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS follow_items
                (id TEXT PRIMARY KEY, sid TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL,
                 request_key TEXT, digest TEXT NOT NULL, created REAL NOT NULL, UNIQUE(sid,request_key))""")
            db.execute("CREATE INDEX IF NOT EXISTS follow_session ON follow_items(sid,created)")

    @staticmethod
    def decode(row):
        return {**json.loads(row[2]), "id": row[0], "revision": row[1]}

    def list(self, sid):
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute("SELECT id,revision,data FROM follow_items WHERE sid=? AND json_extract(data,'$.status')!='closed' ORDER BY created",
                              (sid,)).fetchall()
        return [self.decode(row) for row in rows]

    def create(self, sid, instruction, source=None, key=None, goal=False):
        instruction = clean_instruction(instruction)
        if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,100}", key)):
            raise ValueError("Invalid capture ID.")
        digest = sha256(compact([instruction, source, goal]).encode()).hexdigest()
        now = time()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if key:
                old = db.execute("SELECT id,digest FROM follow_items WHERE sid=? AND request_key=?", (sid, key)).fetchone()
            else:
                old = db.execute("SELECT id,digest FROM follow_items WHERE sid=? AND digest=? AND created>? ORDER BY created DESC LIMIT 1",
                                 (sid, digest, now - 90)).fetchone()
            if old:
                if old[1] != digest:
                    raise ValueError("This capture ID is already used for another request.")
                return old[0], True
            count = db.execute("SELECT COUNT(*) FROM follow_items WHERE sid=? AND json_extract(data,'$.status')!='closed'", (sid,)).fetchone()[0]
            if count >= 40:
                raise ValueError("Finish or dismiss an open item before adding another.")
            item_id = uuid4().hex
            data = {"kind": "goal" if goal else "share", "instruction": instruction, "source": source,
                    "status": "queued", "due": now + 86400 if goal else None, "watch": None,
                    "reason": "New goal" if goal else "Shared item", "signal": None}
            db.execute("INSERT INTO follow_items VALUES(?,?,1,?,?,?,?)", (item_id, sid, compact(data), key, digest, now))
        return item_id, False

    def get(self, sid, item_id):
        if not isinstance(item_id, str):
            raise ValueError("Choose an existing item.")
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT id,revision,data FROM follow_items WHERE sid=? AND id=?", (sid,item_id)).fetchone()
        if not row:
            raise ValueError("Item not found in this conversation.")
        return self.decode(row)

    @staticmethod
    def update(db, sid, item):
        data = {k:v for k,v in item.items() if k not in {"id","revision"}}
        change = db.execute("UPDATE follow_items SET revision=revision+1,data=? WHERE sid=? AND id=? AND revision=?",
                            (compact(data),sid,item["id"],item["revision"]))
        return change.rowcount == 1

    def save_poll(self, sid, item):
        # Routine cursor movement should not invalidate a user editing the watch.
        with closing(sqlite3.connect(self.path)) as db, db:
            result = db.execute("""UPDATE follow_items SET data=json_set(data,
                '$.watch.uid',?, '$.poll_after',?, '$.reason',?) WHERE sid=? AND id=? AND revision=?
                AND COALESCE(json_extract(data,'$.poll_after'),0) < ?""",
                (item["watch"]["uid"],item["poll_after"],item["reason"],sid,item["id"],
                 item["revision"],item["poll_after"]))
            if not result.rowcount:
                raise ValueError("The watch changed during this check.")

    def save(self, sid, item):
        with closing(sqlite3.connect(self.path)) as db, db:
            if not self.update(db, sid, item):
                raise ValueError("This item changed. Refresh it before continuing.")
            if item["status"] == "queued" and item["reason"] in {"Matching email reply", "Scheduled check-in"}:
                summary = (f'{item["reason"]} for your goal: {item["instruction"][:160]}.')
                daybook_alerts.record(db, sid, f'follow:{item["id"]}:{item["revision"]}', summary, notify=True)

    def edit(self, sid, body):
        item = self.get(sid, body.get("id"))
        if type(body.get("revision")) is not int or body["revision"] != item["revision"] or item["status"] == "closed":
            raise ValueError("This item changed. Refresh it before continuing.")
        action = body.get("action")
        if action == "close":
            item.update(status="closed", due=None, watch=None)
        elif action == "continue":
            note = body.get("note", "")
            if not isinstance(note,str) or len(note)>2000:
                raise ValueError("Give an update of up to 2,000 characters.")
            if item["status"] != "queued":
                item.update(status="queued", reason="User requested a follow-up", signal=None)
            item["user_note"] = note.strip()
        elif action == "schedule":
            try:
                when = body["when"]
                if isinstance(when, str) and when.endswith("Z"):
                    when = when[:-1] + "+00:00"
                stamp = datetime.fromisoformat(when)
                if stamp.tzinfo is None or stamp.timestamp() <= time():
                    raise ValueError()
            except (ValueError, KeyError, TypeError, OverflowError):
                raise ValueError("Choose a future check-in time with a time zone.") from None
            item.update(kind="goal", due=stamp.timestamp())
            if item["status"] != "queued":
                item.update(status="waiting", reason="Scheduled check-in", signal=None)
        elif action == "watch":
            sender, subject = body.get("sender"), body.get("subject")
            if not isinstance(sender, str) or not re.fullmatch(r"[\w.+-]+@[\w.-]+\.[\w-]+", sender) or len(sender)>254:
                raise ValueError("Enter one sender email address.")
            if not isinstance(subject, str) or not subject.strip() or len(subject)>180 or not subject.isprintable():
                raise ValueError("Enter a subject phrase of up to 180 characters.")
            try:
                validity, uid = email_tools.watch_start()
            except (OSError, imaplib.IMAP4.error) as exc:
                raise ValueError("Could not connect to the configured inbox. Check the IMAP settings.") from exc
            if item["status"] != "queued":
                item.update(status="waiting", signal=None, reason="Waiting for an email reply")
            item.update(kind="goal", poll_after=0, watch={"sender":sender.casefold(), "subject":subject.strip(), "validity":validity, "uid":uid})
        else:
            raise ValueError("Unknown follow-up action.")
        self.save(sid, item)

    def attention(self, sid, item, now):
        if item["status"] == "queued":
            return True
        if item["status"] != "waiting":
            return False
        watch = item.get("watch")
        if watch and item.get("poll_after", 0) <= now:
            try:
                uid, message = email_tools.watch_check(watch)
            except (ValueError, OSError, imaplib.IMAP4.error):
                item.update(reason="Check the mailbox connection or set up the reply watch again.", poll_after=now+300)
            else:
                item["poll_after"] = now + 60
                watch["uid"] = uid
                item["reason"] = "Waiting for an email reply"
                if message:
                    item.update(reason="Matching email reply", signal=message, status="queued", watch=None, due=None)
            if item["status"] == "queued":
                self.save(sid,item)
                item["revision"] += 1
            else:
                self.save_poll(sid,item)
        if item["status"] != "queued" and item.get("due") is not None and item["due"] <= now:
            item.update(status="queued", reason="Scheduled check-in", due=None, signal=None)
            self.save(sid,item)
        return item["status"] == "queued"


def public(item):
    watch = item.get("watch") or {}
    source = item.get("source") or {}
    return {k:item[k] for k in ("id","revision","kind","instruction","status","due","reason")} | {
        "source_kind": source.get("kind"), "source_text": source.get("text", "")[:600],
        "limited": source.get("limited", False), "sender": watch.get("sender"), "subject": watch.get("subject")}


MANAGEMENT = {"goal_check_in": "schedule", "goal_watch_reply": "watch", "goal_finish": "close"}


def management_tools(item):
    from assistant_tools import _tool
    goal = {"type": "string", "enum": [item["instruction"]]}
    text = {"type": "string", "minLength": 1, "maxLength": 180}
    watch = _tool("goal_watch_reply", "Watch INBOX for the first new email from this exact sender with this subject phrase, then revisit this goal.",
                  {"goal": goal, "sender": text, "subject": text}, ("goal", "sender", "subject"), True)
    watch["available"], watch["availability_reason"] = email_tools.imap_readiness()
    return [_tool("goal_check_in", "Schedule a single future check-in for this tracked goal.",
                  {"goal": goal, "when": {**text, "description": "Future ISO 8601 date and time with numeric UTC offset."}},
                  ("goal", "when"), True), watch,
            _tool("goal_finish", "Close the completed goal and stop its timer and reply watch.",
                  {"goal": goal}, ("goal",), True)]


def status_request(text):
    return text.casefold().strip().rstrip(".!?") in {
        "what am i following up on", "show my goals", "what are my open goals", "show my follow-ups"}


def start_item(runtime, state, item, *, user_already_present=False):
    """Commit the wakeup and its conversation turn together before any provider work."""
    sid, item_id = state["session_id"], item["id"]
    recent = [m for m in state["history"] if m.get("work_id") == item_id and m.get("tool_name") != "follow_context"]
    progress = [{"role":m["role"], "tool":m.get("tool_name"), "outcome":m.get("outcome"),
                 "text":m.get("content","")[:1200]} for m in recent[-12:] if m.get("content")]
    reason = item["reason"]
    source = item.get("source")
    data = {"reason":reason, "earlier_progress":progress, "source":source,
            "matched_reply":item.get("signal") or item.get("last_reply"),
            "next_check_in":datetime.fromtimestamp(item["due"]).astimezone().isoformat() if item.get("due") else None}
    start = len(state["history"]) - int(user_already_present)
    if not user_already_present:
        instruction = item["instruction"]
        note = item.pop("user_note","")
        if note:
            instruction += "\nMy update: " + note
        message = {"role":"user", "content":instruction}
        if reason in {"Scheduled check-in","Matching email reply"}:
            message["follow_reason"] = reason
        state["history"].append(message)
    state["history"].extend([{"role":"assistant","content":"","tool_calls":[{"type":"function",
        "function":{"name":"follow_context","arguments":{}}}]},
        {"role":"tool","tool_name":"follow_context","content":compact(data),"outcome":"read"}])
    state.update(steps=0, preauth=None, manual=False, status="busy", detail="", work={"id":item_id,"start":start})
    if item.get("signal"):
        item["last_reply"] = item["signal"]
    item.update(status="waiting" if item.get("due") or item.get("watch") else "attention", signal=None)
    if not os.getenv("DAYBOOK_OLLAMA_MODEL"):
        info = ("Goal saved." if reason=="New goal" else "Shared item saved." if reason=="Shared item" else reason+".")
        if reason == "Matching email reply":
            info += " A new matching message is ready for review."
        state["history"].append({"role":"assistant","content":info+" Open the item in Assistant to continue or choose a check-in."})
        state.update(status="ready")
    runtime._tag_work(state)
    with closing(sqlite3.connect(runtime.path)) as db, db:
        if not runtime.follow.update(db,sid,item):
            raise ValueError("This item changed before it could run.")
        db.execute("INSERT INTO agent_sessions VALUES(?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state",
                   (sid,compact(state)))
    return state["status"] == "busy"


def tick(runtime):
    with closing(sqlite3.connect(runtime.path)) as db:
        sessions = [r[0] for r in db.execute("SELECT DISTINCT sid FROM follow_items WHERE json_extract(data,'$.status') IN ('queued','waiting')")]
    for sid in sessions:
        for item in runtime.follow.list(sid):
            try:
                if not runtime.follow.attention(sid,item,time()):
                    continue
                with runtime._lock(sid):
                    state = runtime._load(sid)
                    if state["pending"] or state["queue"] or state["executing"] or state["status"] != "ready":
                        break
                    current = runtime.follow.get(sid,item["id"])
                    if current["status"] == "queued" and start_item(runtime,state,current):
                        runtime._drive(state)
                break
            except (ValueError, sqlite3.OperationalError, runtime.busy_error):
                continue


def start_worker(runtime):
    stop = Event()
    def run():
        while not stop.is_set():
            try:
                tick(runtime)
            except Exception:
                # A provider failure must not kill future checks or log captured data.
                logging.getLogger(__name__).warning("A follow-up check was interrupted; saved items will be retried.")
            stop.wait(5)
    Thread(target=run, daemon=True, name="daybook-follow-up").start()
    return stop
