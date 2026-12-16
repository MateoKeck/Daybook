"""Session-scoped decisions, debriefs and scheduled private nudges."""

import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from time import time
from uuid import uuid4

from assistant_tools import _tool
from daily_planning import STAMP, TEXT, departure, stamp, text

NOTE = {"type": "string", "minLength": 1, "maxLength": 1800}
TASK = {
    "type": "object",
    "properties": {
        "title": TEXT,
        "due": {"type": "string", "description": "Known due date, YYYY-MM-DD."},
        "scope": {"type": "string", "enum": ["Work", "Personal"]},
    },
    "required": ["title", "scope"],
    "additionalProperties": False,
}
LIST = {"type": "array", "maxItems": 12, "items": TEXT}
TOOLS = [
    _tool(
        "save_meeting_debrief",
        "Review and save meeting takeaways. Extract only explicit owner tasks, named "
        "commitments and dependencies. Put others’ commitments under commitments. Draft a follow-up in the "
        "owner's voice for later review. Omit unknown due dates. Creates local tasks and keeps the draft unsent.",
        {
            "meeting": TEXT,
            "my_tasks": {"type": "array", "items": TASK, "maxItems": 12},
            "commitments": LIST,
            "waiting_on": LIST,
            "email_draft": NOTE,
        },
        ("meeting", "my_tasks", "commitments", "waiting_on", "email_draft"),
        True,
    ),
    _tool(
        "recall_meeting_debrief",
        "Read the latest saved debrief and unsent follow-up draft for an exact meeting title.",
        {"meeting": TEXT},
        ("meeting",),
    ),
    _tool(
        "save_decision",
        "Remember a decision, why the owner made it and its optional future revisit time. "
        "Use a concise stable topic. Ask before inferring a reason or a revisit date.",
        {"topic": TEXT, "choice": NOTE, "reason": NOTE, "revisit_at": STAMP},
        ("topic", "choice", "reason"),
        True,
    ),
    _tool(
        "recall_decisions",
        "Recall the owner’s decisions and reasons by topic, or list the most recent decisions.",
        {"topic": TEXT},
    ),
    _tool(
        "list_scheduled_nudges",
        "List future or outstanding departure and decision nudges for this conversation.",
        {},
    ),
    _tool(
        "cancel_scheduled_nudge",
        "Cancel this exact pending nudge after reviewing its ID and label.",
        {"id": TEXT, "label": TEXT},
        ("id", "label"),
        True,
    ),
]


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS daily_nudges (
            id TEXT PRIMARY KEY, sid TEXT NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL,
            due REAL NOT NULL, expires REAL, status TEXT NOT NULL DEFAULT 'pending');
        CREATE INDEX IF NOT EXISTS daily_nudge_due ON daily_nudges(status,due);
        CREATE UNIQUE INDEX IF NOT EXISTS daily_nudge_unique ON daily_nudges(sid,kind,label,due)
            WHERE status='pending';
        CREATE TABLE IF NOT EXISTS daily_decisions (
            sid TEXT NOT NULL, topic_key TEXT NOT NULL, topic TEXT NOT NULL, choice TEXT NOT NULL,
            reason TEXT NOT NULL, revisit_at TEXT, nudge_id TEXT, modified REAL NOT NULL,
            PRIMARY KEY(sid,topic_key));
    """)


def _nudge(db, sid, kind, label, due, expires=None):
    if due <= time():
        raise ValueError("The reminder time has passed. Choose a future time.")
    row = db.execute(
        "SELECT id,expires FROM daily_nudges WHERE sid=? AND kind=? AND label=? AND due=? AND status='pending'",
        (sid, kind, label, due),
    ).fetchone()
    if row:
        if row[1] != expires:
            raise ValueError(
                "Another reminder for this destination has the same wrap-up time. Cancel it first."
            )
        return row[0]
    key = uuid4().hex
    db.execute(
        "INSERT INTO daily_nudges(id,sid,kind,label,due,expires) VALUES(?,?,?,?,?,?)",
        (key, sid, kind, label, due, expires),
    )
    return key


def fire_due(path, now=None):
    """Commit the one-time state transition, catch-up event and any push queue entries together."""
    from daybook_alerts import record

    now = time() if now is None else now
    with closing(sqlite3.connect(path)) as db, db:
        rows = db.execute(
            "SELECT id,sid,kind,label,expires FROM daily_nudges WHERE status='pending' AND due<=? "
            "ORDER BY due LIMIT 50",
            (now,),
        ).fetchall()
        for key, sid, kind, label, expires in rows:
            expired = expires is not None and expires <= now
            changed = db.execute(
                "UPDATE daily_nudges SET status=? WHERE id=? AND status='pending'",
                ("missed" if expired else "fired", key),
            )
            if changed.rowcount:
                summary = (
                    f"The departure window for {label} has passed."
                    if expired
                    else f"Time to wrap up for {label}."
                    if kind == "departure"
                    else f"Time to revisit your decision about {label}."
                )
                record(db, sid, "nudge:" + key, summary, notify=not expired, expires=expires)


def _note(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 1800
        or any(not c.isprintable() and c not in "\n\r\t" for c in value)
    ):
        raise ValueError("Use 1 to 1,800 characters for the note.")
    return value.strip()


def _strings(rows):
    if not isinstance(rows, list) or len(rows) > 12:
        raise ValueError("Use at most twelve entries per list.")
    return [text(v) for v in rows]


def debrief(path, sid, name, args):
    from server import ActionQueue

    meeting = text(args["meeting"])
    queue = ActionQueue(Path(path).with_name("actions.sqlite3"))
    with closing(queue.connect()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS meeting_debriefs (
                   id INTEGER PRIMARY KEY, sid TEXT NOT NULL, meeting_key TEXT NOT NULL, record TEXT NOT NULL)""")
        if name == "recall_meeting_debrief":
            row = db.execute(
                "SELECT record FROM meeting_debriefs WHERE sid=? AND meeting_key=? ORDER BY id DESC LIMIT 1",
                (sid, meeting.casefold()),
            ).fetchone()
            if not row:
                return {"message": "No saved debrief for " + meeting + "."}
            report = json.loads(row[0])
        else:
            tasks = args["my_tasks"]
            if not isinstance(tasks, list) or len(tasks) > 12:
                raise ValueError("Use at most twelve owner tasks.")
            new = []
            for task in tasks:
                if (
                    not isinstance(task, dict)
                    or set(task) - {"title", "scope", "due"}
                    or task.get("scope") not in {"Work", "Personal"}
                ):
                    raise ValueError("Each task needs a title and its work or personal list.")
                due = (
                    date.fromisoformat(task["due"]).isoformat()
                    if "due" in task and isinstance(task["due"], str)
                    else ""
                )
                if "due" in task and (not due or due != task["due"]):
                    raise ValueError("Use YYYY-MM-DD or omit the due date.")
                new.append(
                    {
                        "id": uuid4().hex,
                        "title": text(task.get("title")),
                        "scope": task["scope"],
                        "kind": "task",
                        "date": due,
                        "done": False,
                    }
                )
            report = {
                "meeting": meeting,
                "my_tasks": new,
                "commitments": _strings(args["commitments"]),
                "waiting_on": _strings(args["waiting_on"]),
                "email_draft": _note(args["email_draft"]),
            }
            db.execute("BEGIN IMMEDIATE")
            if new:
                row = db.execute("SELECT state FROM workspace WHERE id=1").fetchone()
                workspace = (
                    json.loads(row[0])
                    if row[0]
                    else {"sample": False, "tasks": [], "events": [], "agents": [], "proposals": []}
                )
                workspace.setdefault("tasks", []).extend(new)
                db.execute(
                    "UPDATE workspace SET version=version+1,state=? WHERE id=1", (json.dumps(workspace),)
                )
            db.execute(
                "INSERT INTO meeting_debriefs(sid,meeting_key,record) VALUES(?,?,?)",
                (sid, meeting.casefold(), json.dumps(report)),
            )
    lines = ["Debrief for " + meeting + "."] + [
        "Your task: " + t["title"] + (" (due " + t["date"] + ")" if t["date"] else "")
        for t in report["my_tasks"]
    ]
    lines += ["Commitment: " + v for v in report["commitments"]] + [
        "Waiting on: " + v for v in report["waiting_on"]
    ]
    lines += ["Unsent follow-up:\n" + report["email_draft"]]
    return {"message": "\n".join(lines), **report}


def records(path, sid, name, args):
    if name in {"save_meeting_debrief", "recall_meeting_debrief"}:
        return debrief(path, sid, name, args)
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        if name == "recall_decisions":
            term = text(args["topic"]).casefold() if args.get("topic") else ""
            search_term = term.removeprefix("the ") or term
            rows = db.execute(
                "SELECT topic,choice,reason,revisit_at FROM daily_decisions WHERE sid=? AND instr(topic_key,?)>0 "
                "ORDER BY modified DESC LIMIT 10",
                (sid, search_term),
            ).fetchall()
            return {
                "decisions": [dict(r) for r in rows],
                "message": "\n".join(
                    f"{r['topic']}: {r['choice']} Why: {r['reason']}"
                    + (f" Revisit: {r['revisit_at']}." if r["revisit_at"] else "")
                    for r in rows
                )
                or "No matching saved decisions.",
            }
        if name == "list_scheduled_nudges":
            rows = db.execute(
                "SELECT id,kind,label,due FROM daily_nudges WHERE sid=? AND status='pending' ORDER BY due",
                (sid,),
            ).fetchall()
            import alert_calendar
            from daily_planning import local_time

            _, zone = alert_calendar._clock(None)
            return {
                "nudges": [dict(r) for r in rows],
                "message": "\n".join(
                    f"{r['label']} — {local_time(r['due'], zone)} (ID {r['id']})" for r in rows
                )
                or "No pending nudges.",
            }
        db.execute("BEGIN IMMEDIATE")
        if name == "cancel_scheduled_nudge":
            updated = db.execute(
                "UPDATE daily_nudges SET status='cancelled' WHERE sid=? AND id=? AND label=? AND status='pending'",
                (sid, args["id"], args["label"]),
            )
            if not updated.rowcount:
                raise ValueError("That nudge is no longer pending. Check your scheduled nudges.")
            db.execute(
                "UPDATE daily_decisions SET revisit_at=NULL,nudge_id=NULL WHERE sid=? AND nudge_id=?",
                (sid, args["id"]),
            )
            return {"message": "Cancelled the nudge for " + args["label"] + "."}
        if name == "schedule_departure_alert":
            trip = departure(args)
            key = _nudge(
                db, sid, "departure", trip["destination"], stamp(trip["wrap_at"]), stamp(trip["arrival_at"])
            )
            return {
                "id": key,
                **trip,
                "message": trip["message"] + " Wrap-up reminder saved. Phone alerts require push setup.",
            }
        if name != "save_decision":
            raise ValueError("Unknown record type.")
        topic = text(args["topic"])
        choice = _note(args["choice"])
        reason = _note(args["reason"])
        revisit = args.get("revisit_at")
        old = db.execute(
            "SELECT nudge_id,revisit_at FROM daily_decisions WHERE sid=? AND topic_key=?",
            (sid, topic.casefold()),
        ).fetchone()
        key = old["nudge_id"] if old else None
        if revisit is None:
            revisit = old["revisit_at"] if old else None
        elif not old or revisit != old["revisit_at"]:
            if key:
                db.execute(
                    "UPDATE daily_nudges SET status='cancelled' WHERE id=? AND status='pending'", (key,)
                )
            key = _nudge(db, sid, "decision", topic, stamp(revisit))
        db.execute(
            "INSERT OR REPLACE INTO daily_decisions VALUES(?,?,?,?,?,?,?,?)",
            (sid, topic.casefold(), topic, choice, reason, revisit, key, time()),
        )
        return {
            "message": f"Remembered {topic}: {choice} Why: {reason}"
            + (f" Revisit on {revisit}." if revisit else "")
        }
