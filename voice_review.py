"""Deterministic, session-bound review for the Ask Daybook dictation shortcut."""
import re
from datetime import date, datetime
from secrets import randbelow
from concurrent.futures import Future, TimeoutError as WaitTimeout
from threading import Event, Thread
from time import time

from agent_runtime import AgentRuntime, SessionBusy
from artifact_api import restaurant_search_details

DIGITS = "zero one two three four five six seven eight nine".split()
FALLBACK = "Open Assistant on your phone to review all the details of this action."


def response(status, spoken, *, accepted=False):
    return {"accepted": accepted, "status": status, "spoken": spoken}


def action_details(pending):
    name, args = pending["name"], pending["arguments"]
    if name == "schedule_departure_alert" and set(args) == {"destination", "arrival_at", "travel_minutes", "buffer_minutes"}:
        from daily_planning import departure
        try:
            trip = departure(args)
        except (ValueError, KeyError, OSError, OverflowError):
            return None
        detail = (f"Schedule one wrap-up reminder for {trip['destination']}. Arrival: {trip['arrival_at']}. "
                  f"Travel: {trip['travel_minutes']} minutes. Buffer: {trip['buffer_minutes']} minutes. "
                  f"Alert at {trip['wrap_at']}. Leave at {trip['leave_at']}.")
        return detail if len(detail) <= 500 else None

    if name == "save_decision" and set(args) in ({"topic", "choice", "reason"}, {"topic", "choice", "reason", "revisit_at"}):
        if not all(isinstance(v, str) and v.strip() and v.isprintable() for v in args.values()):
            return None
        detail = f"Save your decision about {args['topic']}. Choice: {args['choice']}. Reason: {args['reason']}."
        if "revisit_at" in args:
            from daily_planning import stamp
            try:
                stamp(args["revisit_at"])
            except (ValueError, OverflowError, OSError):
                return None
            detail += " Schedule a revisit on " + args["revisit_at"] + "."
        return detail if len(detail) <= 500 else None

    if name in {"goal_watch_reply", "goal_check_in", "goal_finish"}:
        fields = {"goal_watch_reply":{"goal","sender","subject"}, "goal_check_in":{"goal","when"}, "goal_finish":{"goal"}}
        if set(args) != fields[name] or not all(isinstance(v,str) and v.strip() and v.isprintable() for v in args.values()):
            return None
        detail = f"For the goal: {args['goal']}. "
        if name == "goal_watch_reply":
            if not re.fullmatch(r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", args["sender"]):
                return None
            sender = args["sender"].translate(str.maketrans({"@":" at ", ".":" dot ", "+":" plus ", "-":" dash ", "_":" underscore "}))
            detail += f"Watch new mail in your configured inbox from {sender} with subject containing: {args['subject']}. Resume on the first match."
        elif name == "goal_check_in":
            try:
                stamp = datetime.fromisoformat(args["when"])
                if stamp.tzinfo is None or stamp.microsecond:
                    return None
            except ValueError:
                return None
            detail += "Check in once on " + stamp.strftime("%A, %B %d, %Y at %I:%M:%S %p, UTC offset %z") + "."
        else:
            detail += "Close this goal and stop its check-in and email watch."
        return detail if len(detail) <= 500 else None

    if name.startswith("mac_shortcut_"):
        fields = {"shortcut","effect","configuration"}
        if set(args) not in (fields,fields|{"input"}) or not all(isinstance(v,str) and v.strip() and v.isprintable() for v in args.values()):
            return None
        if not re.fullmatch(r"[0-9a-f]{64}", args["configuration"]):
            return None
        detail = f"Run the shortcut {args['shortcut']} on your Mac. Its configured effect is: {args['effect']}."
        detail += " Input begins. "+args["input"]+" End of input." if "input" in args else " No text input."
        return detail if len(detail)<=500 else None
    if name == "home_set_light" and set(args) == {"hub", "entity", "state"}:
        if (args["state"] in {"on", "off"} and isinstance(args["hub"], str) and args["hub"].isprintable()
                and isinstance(args["entity"], str) and re.fullmatch(r"light\.[a-z0-9_]{1,100}", args["entity"])):
            detail = f"Turn {args['state']} the light {args['entity']} on the Home Assistant hub {args['hub']}."
            return detail if len(detail) <= 500 else None
        return None
    if name in {"ask_claude", "ask_openai"} and set(args) == {"model", "prompt"}:
        if not all(isinstance(value, str) and value.strip() and value.isprintable() for value in args.values()):
            return None
        provider = "Anthropic" if name == "ask_claude" else "OpenAI"
        detail = (f"Send text to {provider}. API usage may be billed. Model: {args['model']}. "
                  f"Request begins. {args['prompt']} End of request.")
        return detail if len(detail) <= 500 else None

    if name in {"email_send", "mac_mail_send"} and set(args) == {"to", "subject", "body"}:
        if not all(isinstance(v, str) and v.strip() and v.isprintable() for v in args.values()):
            return None
        if not re.fullmatch(r"[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", args["to"]):
            return None
        channel = "Apple Mail" if name == "mac_mail_send" else "the configured mail server"
        punctuation = str.maketrans({"@": " at ", ".": " dot ", "+": " plus ", "-": " dash ",
                                     "_": " underscore ", "%": " percent "})
        recipient = args["to"].translate(punctuation)
        detail = (f"Send email through {channel}. Recipient: {recipient}. "
                  f"Subject: {args['subject']}. Message begins. {args['body']} End of message.")
        return detail if len(detail) <= 500 else None

    if name == "local_event_create":
        from day_tools import EVENT, event_fields
        if set(args) - (set(EVENT) | {"expected_version"}) or not args.get("title", "").isprintable():
            return None
        try:
            event = event_fields({}, args)
            start = date.fromisoformat(event["date"]).strftime("%A, %B %d, %Y")
            if event["allDay"]:
                last = date.fromisoformat(event["lastDate"]).strftime("%A, %B %d, %Y")
                when = f"All day on {start}" if start == last else f"All day from {start} through {last}"
            else:
                end = date.fromisoformat(event["endDate"]).strftime("%A, %B %d, %Y")
                begins = datetime.strptime(event["time"], "%H:%M").strftime("%I:%M %p").lstrip("0")
                ends = datetime.strptime(event["endTime"], "%H:%M").strftime("%I:%M %p").lstrip("0")
                when = f"On {start} from {begins} to {ends}" if start == end else f"From {start} at {begins} to {end} at {ends}"
                when += ", local time"
        except (ValueError, TypeError, KeyError, OverflowError):
            return None
        detail = f"Create an event on the {event['scope']} Daybook calendar. Title: {event['title']}. {when}."
        return detail if len(detail) <= 500 else None
    return None


def latest(state):
    status = state["status"]
    if state["pending"]:
        return response("approval_required", "An action is waiting. Say review pending action to hear the details.")
    if status == "busy":
        return response(status, "Daybook has a saved request. Ask for another update shortly, or open Assistant to check its status.")
    if status == "ready":
        messages = state["history"]
        if messages and messages[-1]["role"] == "assistant":
            receipts = AgentRuntime._turn_results(state)
            if len(receipts) == 1 and receipts[0].get("outcome") == "handoff":
                search = restaurant_search_details(receipts[0])
                if search:
                    return response(status, f"Your search for {search['query']} "
                                    f"in {search['city']} on {search['date']} at {search['time']}, "
                                    f"party of {search['party_size']}, is ready. Open Assistant on your phone "
                                    "and tap Check tables on OpenTable for current availability.")
            answer = messages[-1]["content"]
            if len(answer) > 800:
                answer = answer[:740] + " Open Assistant on your phone for the full response."
            return response(status, answer)
        return response(status, "You have no assistant update yet.")
    return response(status, state["detail"] or "Open Assistant on your phone to check the request.")


def review(runtime, sid):
    try:
        with runtime._lock(sid, timeout=0.1):
            state = runtime._load(sid)
            pending = state["pending"]
            if not pending:
                if state["status"] == "busy":
                    return latest(state)
                return response("no_proposal", "There is no pending action to approve in this conversation.")
            details = action_details(pending)
            if not details:
                return response("approval_required", FALLBACK)
            grant = state.get("spoken_review", {})
            if grant.get("id") != pending["id"] or grant["expires"] <= time():
                # The sequence prevents an old confirmation matching any later offer in this conversation.
                sequence = state.get("spoken_sequence", 0) + 1
                grant = {"id": pending["id"], "code": f"{sequence}{randbelow(10000):04d}", "expires": time() + 300}
                state.update(spoken_review=grant, spoken_sequence=sequence)
                runtime._save(state)
            code = " ".join(DIGITS[int(d)] for d in grant["code"])
            return response("approval_required", f"{details} To approve, say Confirm Daybook {code}. "
                            f"To decline, say Cancel Daybook {code}.")
    except SessionBusy:
        return response("busy", "Daybook is working. Ask for a Daybook update shortly.")


def decision(runtime, sid, approve, digits):
    if re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+", digits):
        digits = digits.replace(",", "")
    words = digits.split()
    code = "".join(str(DIGITS.index(w)) if w in DIGITS else w for w in words)
    refused = response("review_required", "That confirmation does not match a current review. Say review pending action.")
    if not re.fullmatch(r"[0-9]+", code):
        return refused
    result = Future()
    matched = Event()

    def apply():
        try:
            with runtime._lock(sid, timeout=0.1):
                state = runtime._load(sid)
                grant = state.get("spoken_review", {})
                pending = state["pending"]
                if (not pending or grant.get("id") != pending["id"] or grant["code"] != code
                        or grant["expires"] <= time() or not action_details(pending)):
                    result.set_result(refused)
                    return
                matched.set()
                runtime._apply_decision(state, pending["id"], approve)
                spoken = "Decision recorded. Ask for a Daybook update for the result."
                if state["status"] == "uncertain":
                    spoken = state["detail"]
                result.set_result(response(state["status"], spoken, accepted=True))
        except SessionBusy:
            result.set_result(response("busy", "Daybook is working. Ask for a Daybook update before trying again."))
        except Exception:
            # A provider call may have started. Do not invite an automatic retry.
            result.set_result(response("uncertain", "Open Assistant to check the decision and its receipt."))

    worker = Thread(target=apply, daemon=True)
    worker.start()
    try:
        return result.result(timeout=0.75)
    except WaitTimeout:
        if matched.is_set():
            return response("processing", "Decision accepted. Ask for a Daybook update for the result.", accepted=True)
        return response("checking", "Daybook is checking your decision. Ask for a Daybook update for the result.")


def control(runtime, sid, text):
    command = " ".join(text.casefold().split()).rstrip(".!?")
    import fitness
    if fitness.is_request(command):
        return response("ready",fitness.brief(),accepted=True)
    if command == "daybook update":
        return latest(runtime._load(sid))
    if command == "review pending action":
        return review(runtime, sid)
    match = re.fullmatch(r"(confirm|cancel) daybook(?: (.*))?", command)
    if match:
        return decision(runtime, sid, match[1] == "confirm", match[2] or "")
    return None
