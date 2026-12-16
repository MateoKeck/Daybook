"""Tools available in the single Daybook session and through the manual chooser."""

import re

import agent_team
import assistant_records
import daily_planning

NAMES = {t["name"] for t in daily_planning.TOOLS + assistant_records.TOOLS}


def definitions(catalog):
    return [*daily_planning.TOOLS, *assistant_records.TOOLS, agent_team.definition(catalog)]


def directed(text):
    request = re.sub(r"^(?:hey\s+)?jarvis\b[,\s]+", "", text.strip(), flags=re.IGNORECASE)
    clean = request.rstrip(".!?")
    if clean.casefold() in {"show my decisions", "what decisions have i saved"}:
        return {"name": "recall_decisions", "arguments": {}}
    if clean.casefold() in {"show my nudges", "what nudges are scheduled"}:
        return {"name": "list_scheduled_nudges", "arguments": {}}
    for pattern, name, key in [
        (
            r"(?:why did i decide about|what did i decide about|why did i put off) (.+)",
            "recall_decisions",
            "topic",
        ),
        (r"(?:show|read) (?:my |the )?debrief for (.+)", "recall_meeting_debrief", "meeting"),
    ]:
        match = re.fullmatch(pattern, clean, re.IGNORECASE)
        if match:
            return {"name": name, "arguments": {key: match[1].strip()}}
    return agent_team.directed(request)


def execute(path, sid, name, args, preferences):
    if name == "replan_day":
        return daily_planning.replan(path, args)
    if name == "plan_departure":
        return daily_planning.departure(args, preferences)
    return assistant_records.records(path, sid, name, args)
