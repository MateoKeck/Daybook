"""Conservative local routing for self-contained requests in the Assistant conversation."""
from datetime import timedelta
import os
import re


TASK = re.compile(
    r"(?:please )?(?:add|create) (?:a |an )?(?:(work|personal) )?(?:task|to-do|todo)"
    r"(?:\s*:\s*| to | for me to | )(.+)", re.I)
SUFFIX = re.compile(r" (?:due )?(today|tomorrow|on \d{4}-\d\d-\d\d)$", re.I)
# Leave scheduling details, continuations and compound instructions to the full planner.
COMPLEX = re.compile(
    r"[.,;?!\n]|\b(?:and|then|also|instead|unless|except|every|next|after|before|later|"
    r"but|not|never|don['’]t|without|if|when|until|this|that|these|those|today|tomorrow|tonight|yesterday|at|due|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"weekly|monthly|daily|recurring|repeat|sometime|weekday|weekend|january|february|march|april|may|june|july|august|september|october|november|december)\b"
    r"|\bto my (?:work|personal|task|to-do) list\b|\d[:/\-]\d|\b(?:in|on|by|for) (?:\d|the |a |my |work\b|personal\b)|"
    r"\b(?:in|within|for)\s+(?:[\w-]+\s+){1,5}(?:minutes?|hours?|days?|weeks?|months?|years?)\b", re.I)
TASK_QUERY = re.compile(
    r"(?:please )?(?:(?:list|show)(?: me)?|what are|which of) (?:all )?(?:my |the )?"
    r"(?:(?:open|pending|completed|personal|work) ){0,2}(?:tasks|to-dos|todos)"
    r"(?: (?:are |were )?(?:due |completed )?(?:today|tomorrow|yesterday|this week|next week))?[?.!]?", re.I)


CAPTURE_PREFIX = re.compile(
    r"^(?:please\s+)?(?:remind me(?: to)?|remember to|(?:add|create) (?:a |an )?"
    r"(?:(?:work|personal) )?(?:task|to-do|todo|reminder)(?: to)?|task|todo|to-do)(?:\s*:\s*|\s+)", re.I)
DEFERRED_END = re.compile(
    r"(?:\b(?:do not|don['’]t|never)\s+(?:save|add|create|record)|\bwithout\s+(?:saving|adding|creating|recording))"
    r"(?:\s+(?P<target>(?:this|that|the|a|an) (?:task|reminder)|it|this|that))?(?:\s+(?:just )?yet|\s+for now)?[.!?]*$", re.I)


def defers_capture(text):
    prefix = CAPTURE_PREFIX.match(text)
    if not prefix:
        return False
    title = text[prefix.end():].strip()
    # Quoted words belong to the task body. Also protect a cut-off dictated quotation.
    title = re.sub(
        r'"[^"]*(?:"|$)|“[^”]*(?:”|$)|'
        r"(?:^|\s)['‘](?!\d).*?(?:['’](?=\s|[.,!?:;]|$)|$)", " quoted content ", title)
    hold = DEFERRED_END.search(title)
    if not hold or hold.start()==0:
        return False
    before = title[:hold.start()].rstrip()
    if re.search(r"[,;.!?]$|\b(?:but|and)$",before,re.I):
        return True
    if not hold["target"] and not hold[0].lower().startswith("without "):
        return False
    clause = re.split(r"[,;!?]|\.(?=\s|$)|\b(?:but|and)\b",before,flags=re.I)[-1]
    return not re.search(r"\b(?:why|whether|how|if)\b|\b(?:to|say|saying|write|writing|words|phrase|called|named)$",clause,re.I)


def capture(text):
    if len(text) > 220 or '\n' in text:
        return None
    match = TASK.fullmatch(text.strip().removesuffix('.'))
    if not match:
        return None
    scope, title = match.groups()
    title = title.strip()
    due = SUFFIX.search(title)
    if due:
        title = title[:due.start()].strip()
    if not title or COMPLEX.search(title):
        return None
    from day_tools import selected_day
    try:
        day = selected_day()
        if due:
            value = due[1].lower()
            if value == "tomorrow":
                day += timedelta(days=1)
            elif value.startswith("on "):
                day = selected_day(value[3:])
    except (ValueError, KeyError, OverflowError):
        return None
    args = {"title":title,"date":day.isoformat()}
    if scope:
        args["scope"] = scope.title()
    return {"name":"task_create","arguments":args}


def task_question(text):
    return len(text) <= 140 and TASK_QUERY.fullmatch(text.strip()) is not None



def fast_local_model():
    from first_run import select_model

    primary = os.getenv("DAYBOOK_OLLAMA_MODEL", "").strip()
    small = os.getenv("DAYBOOK_OLLAMA_FAST_MODEL", "").strip()
    if not primary or not small or primary == small:
        return None
    try:
        # Metadata stays on loopback. Reject remote-backed or non-tool models before sharing the task request.
        return select_model(small, interactive=False)
    except ValueError:
        return None
