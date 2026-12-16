"""Read-only workday questions, grounded in the owner's session and calendar."""
from concurrent.futures import Future, TimeoutError as ReadTimeout
from datetime import datetime, timedelta
import json
from math import ceil
import re
from threading import BoundedSemaphore, Thread

import alert_calendar


def phrase(text):
    clean = " ".join(text.casefold().strip().rstrip(".!?").replace(",", " ").split())
    return re.sub(r"^(?:(?:hey )?jarvis )?(?:please )?", "", clean)


RECAP = {"where were we": "resume", "pick up where i left off": "resume",
         "what is waiting on me": "resume", "what's waiting on me": "resume",
         "what did i finish": "finished", "what have i finished": "finished"}
MEETING = {"brief me for my next meeting", "brief me before my next meeting", "get me ready for my next meeting"}
FOCUS = re.compile(r"find (?:me )?([0-9]+) minutes (?:to focus|of focus time)(?: (today|tomorrow))?")


# A stalled provider must not hold the conversation lock or spawn an unlimited backlog.
_CALENDAR_READS = BoundedSemaphore(2)
_CALENDAR_TIMEOUT = 12


def _calendar_snapshot(path, day, upper, zone):
    if not _CALENDAR_READS.acquire(blocking=False):
        return {}, False, set()
    result = Future()

    def read():
        try:
            result.set_result(alert_calendar._read_sources(path, day, upper, zone))
        except Exception as exc:
            result.set_exception(exc)
        finally:
            _CALENDAR_READS.release()

    try:
        Thread(target=read, daemon=True, name="daybook-workday-read").start()
    except RuntimeError:
        _CALENDAR_READS.release()
        return {}, False, set()
    try:
        return result.result(timeout=_CALENDAR_TIMEOUT)
    except ReadTimeout:
        return {}, False, set()


def brief(path, state, text, now=None):
    command = phrase(text)
    focus = FOCUS.fullmatch(command)
    if not focus and command not in MEETING:
        return None
    if focus:
        digits = focus[1].lstrip("0") or "0"
        if len(digits) > 3 or not 5 <= int(digits) <= 180:
            return "Choose a focus block of 5 to 180 minutes."
        minutes = int(digits)
    clock, zone = alert_calendar._clock(now)
    day = clock.date() + timedelta(days=int(bool(focus and focus[2] == "tomorrow")))
    upper = day + timedelta(days=1 if focus else 7)
    sources, complete, _ = _calendar_snapshot(path, day, upper, zone)
    if not complete:
        return "I couldn’t verify every configured calendar. Check the calendar connections and ask again."
    events = sorted(event for source in sources.values() for event in source.values())
    scope = "Checked " + ", ".join({"daybook": "Daybook", "google": "Google", "apple": "Apple"}[s] for s in sources) + "."
    # Provider reads can take time. Recheck the clock before suggesting a slot.
    clock, _ = alert_calendar._clock(now)
    if focus:
        duration = minutes * 60
        start = max(alert_calendar._wall(day, 9, zone), ceil(clock.timestamp() / 60) * 60)
        end = alert_calendar._wall(day, 18, zone)
        for a, b, _, _ in events:
            if a >= start + duration:
                break
            if b > start:
                start = ceil(b / 60) * 60
        if start + duration > end:
            return f"I couldn’t find {minutes} open minutes between 9 AM and 6 PM on {day:%b %d}. {scope}"
        finish = datetime.fromtimestamp(start + duration, zone).strftime("%I:%M %p")
        suggestion = datetime.fromtimestamp(start, zone)
        return (f"{alert_calendar._when(start, zone)} to {finish} is open for focus. {scope} "
                f"To request a calendar change, ask to schedule focus on {day.isoformat()} "
                f"from {suggestion:%H:%M} to {datetime.fromtimestamp(start + duration, zone):%H:%M}.")
    upcoming = [row for row in events if not row[2] and row[0] >= clock.timestamp()]
    if not upcoming:
        return f"No upcoming timed calendar entries in the next seven calendar days. {scope}"
    first = upcoming[0]
    titles = list(dict.fromkeys(row[3] for row in upcoming if row[0] == first[0]))
    if len(titles) > 1:
        return f"Your next entries overlap at {alert_calendar._when(first[0], zone)}: " + ", ".join(titles[:3]) + ". " + scope
    title = first[3]
    note = next((n["text"] for n in state.get("personal_entries", [])
                 if n["kind"] == "meeting note" and n["title"].strip().casefold() == title.casefold()), None)
    note_line = "Your saved meeting note: " + " ".join(note.split())[:300] if note else "No saved meeting note matches that title."
    return f"Next on your calendar: {title}, {alert_calendar._when(first[0], zone)}. {note_line} {scope}"


def completed(message):
    if message.get("role") != "tool" or message.get("outcome") != "completed":
        return None
    name = message.get("tool_name")
    try:
        receipt = json.loads(message["content"])
    except (KeyError, ValueError, TypeError):
        return None
    if not isinstance(receipt, dict) or receipt.get("error"):
        return None
    if receipt.get("truncated") is True and isinstance(name, str):
        return "Completed action: " + name.replace("_", " ")
    if name == "task_create" and isinstance(receipt.get("task"), dict) and isinstance(receipt["task"].get("title"), str):
        return "Added task: " + receipt["task"]["title"]
    labels = {"task_complete": "Completed task", "task_reschedule": "Rescheduled task",
              "local_event_create": "Added calendar entry", "local_event_update": "Updated calendar entry"}
    item = receipt.get("item")
    if name in labels and receipt.get("status") == "completed" and isinstance(item, dict) and isinstance(item.get("title"), str):
        return labels[name] + ": " + receipt["item"]["title"]
    if name in {"calendar_create", "calendar_update"} and receipt.get("id") and isinstance(receipt.get("title"), str):
        verb = "Created" if name == "calendar_create" else "Updated"
        return verb + " calendar entry: " + receipt["title"]
    if name == "calendar_delete" and receipt.get("deleted") is True:
        return "Deleted calendar entry"
    if name == "email_send" and receipt.get("status") == "accepted_by_smtp":
        return "Mail server accepted: " + str(receipt.get("subject") or "email")
    if name == "book_restaurant" and receipt.get("status") == "confirmed" and receipt.get("confirmation_id"):
        return "Restaurant confirmed booking " + str(receipt["confirmation_id"])
    return None


def recap(state, items, command):
    if command == "finished":
        lines = []
        for message in reversed(state["history"]):
            line = completed(message)
            if line:
                lines.append(" ".join(line.split())[:145])
                if len(lines) == 4:
                    break
        return ("Recent confirmed actions in this conversation:\n" + "\n".join(lines) if lines else
                "No confirmed task, calendar, email or booking actions in this conversation yet.")
    lines = []
    pending = state.get("pending")
    if pending:
        args = pending["arguments"]
        subject = args.get("subject") or args.get("title") or args.get("expected_title")
        lines.append("Waiting for your approval: " + pending["name"].replace("_", " ") +
                     (" — " + str(subject)[:90] if subject else "") + ". Say “Review pending action” for the details.")
    elif state.get("executing") or state["status"] == "uncertain":
        lines.append("One action has an unverified outcome. Check its destination before trying again.")
    elif state["status"] in {"model_error", "model_unavailable", "busy"}:
        lines.append("Your last request is unfinished. Open Assistant to check its status.")
    else:
        last = next((m for m in reversed(state["history"]) if m.get("role") == "assistant"), {})
        question = last.get("content", "").strip()
        if question.endswith("?") and not last.get("provider_display") and not last.get("personal_control"):
            lines.append("The conversation paused at: " + question[:180])
    for item in sorted(items, key=lambda i: i["status"] != "attention")[:3]:
        lines.append(item["reason"] + ": " + " ".join(item["instruction"].split())[:110])
    return "\n".join(lines) or "You have no pending approval, open follow-up or unanswered question here."
