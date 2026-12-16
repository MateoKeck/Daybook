"""Daybook local companion. Run python3 server.py, then open the printed address."""
import argparse
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agent_runtime import model_timeout
from calendar_api import CalendarReviewRequired

STATIC = Path(__file__).resolve().parent / "dist"
APP_HOME = Path(os.getenv("DAYBOOK_DATA_DIR", Path.home() / ".daybook"))
PROVIDERS = {"google": "Google Calendar", "apple": "Apple Calendar"}
INTENTS = ["task", "reminder", "calendar", "message", "reservation", "payment", "unknown"]
MAX_REQUEST = 32768


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status
        self.fields = {}


def bounded_text(value, field, limit=500):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Problem(f"Enter a valid {field}.")
    return value.strip()


def day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        raise Problem("Use a date in YYYY-MM-DD format.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise Problem("Enter a valid date.") from exc


def timestamp(value):
    try:
        stamp = datetime.fromisoformat(bounded_text(value, "time", 64))
        if stamp.utcoffset() is None:
            raise ValueError()
        return stamp
    except ValueError as exc:
        raise Problem("Include the timezone offset in each time.") from exc


def calendar_module():
    try:
        import calendar_api
        return calendar_api
    except ImportError as exc:
        raise Problem("Install calendar dependencies from requirements.txt.", 503) from exc


def connections():
    try:
        return calendar_module().connections()
    except Exception:
        return [dict(id=k, name=v, connected=False) for k, v in PROVIDERS.items()]


def action_details(body):
    operation, calendar = body.get("operation"), body.get("calendar")
    if not isinstance(operation, str) or operation not in {"create", "update", "delete"}:
        raise Problem("Choose a calendar operation.")
    if not isinstance(calendar, str) or calendar not in PROVIDERS:
        raise Problem("Choose Google or Apple Calendar.")
    action = dict(operation=operation, calendar=calendar)
    if operation != "create":
        action["id"] = bounded_text(body.get("id"), "event ID", 4096)
    if calendar == "apple" and operation != "create" and not re.fullmatch(r"[0-9a-f]{64}", str(body.get("etag") or "")):
        raise Problem("Read the iCloud event again and review its current version.")
    if operation != "create" and body.get("etag"):
        tag = bounded_text(body["etag"], "event version", 256)
        if any(ord(char) < 32 or ord(char) > 126 for char in tag):
            raise Problem("Invalid event version.")
        action["etag"] = tag
    if operation != "delete":
        action["title"] = bounded_text(body.get("title"), "event title")
        all_day = body.get("allDay", False)
        if type(all_day) is not bool:
            raise Problem("Choose an all-day or timed event.")
        parse = day if all_day else timestamp
        if parse(body.get("end")) <= parse(body.get("start")):
            raise Problem("End must come after start.")
        action.update(start=body["start"], end=body["end"], allDay=all_day)
    elif body.get("title"):
        action["title"] = bounded_text(body["title"], "event title")
    return action


class ActionQueue:
    def __init__(self, dbpath):
        self.dbpath = dbpath
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS actions (
                id TEXT PRIMARY KEY, created TEXT NOT NULL, status TEXT NOT NULL,
                action TEXT NOT NULL, receipt TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS workspace (
                id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL, state TEXT)""")
            db.execute("INSERT OR IGNORE INTO workspace VALUES(1,0,NULL)")

    def connect(self):
        db = sqlite3.connect(self.dbpath, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def workspace(self):
        with closing(self.connect()) as db:
            row = db.execute("SELECT version,state FROM workspace WHERE id=1").fetchone()
        return {"version": row["version"], "state": json.loads(row["state"]) if row["state"] else None}

    def save_workspace(self, body):
        version, state = body.get("version"), body.get("state")
        if type(version) is not int or not 0 <= version < 2**63 - 1 or not isinstance(state, dict):
            raise Problem("Submit the observed version and complete workspace object.")
        encoded = json.dumps(state, ensure_ascii=False, allow_nan=False)
        with closing(self.connect()) as db, db:
            changed = db.execute("UPDATE workspace SET state=?, version=version+1 WHERE id=1 AND version=?",
                                 (encoded, version)).rowcount
        if not changed:
            exc = Problem("Workspace changed on another device.", 409)
            exc.fields = self.workspace()
            raise exc
        return {"version": version + 1, "state": state}

    @staticmethod
    def decode(row):
        obj = dict(row)
        obj["action"] = json.loads(obj["action"])
        obj["receipt"] = json.loads(obj["receipt"]) if obj["receipt"] else None
        return obj

    def get(self, key):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM actions WHERE id=?", (key,)).fetchone()
        if row is None:
            raise Problem("Action was not found.", 404)
        return self.decode(row)

    def recent(self):
        with closing(self.connect()) as db:
            rows = db.execute("SELECT * FROM actions ORDER BY created DESC").fetchall()
        return [self.decode(row) for row in rows]

    def propose(self, details, key=None):
        key = key or uuid4().hex
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO actions VALUES(?,?,?,?,NULL)",
                       (key, datetime.now(timezone.utc).isoformat(), "pending", json.dumps(details)))
        result = self.get(key)
        if result["action"] != details:
            raise Problem("This request ID already belongs to a different change.", 409)
        return result

    def cancel(self, key):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE actions SET status='cancelled' WHERE id=? AND status='pending'", (key,))
        result = self.get(key)
        if result["status"] != "cancelled":
            raise Problem("Only pending actions can be cancelled.", 409)
        return result

    def confirm(self, key, executor):
        with closing(self.connect()) as db, db:
            claimed = db.execute("UPDATE actions SET status='executing' WHERE id=? AND status='pending'",
                                 (key,)).rowcount
        result = self.get(key)
        if not claimed:
            return result
        # A crash or timeout after transmission must never trigger automatic replay.
        try:
            receipt = json.dumps(executor({**result["action"], "requestId": key}))
            status = "completed"
        except CalendarReviewRequired as exc:
            status = "cancelled"
            receipt = json.dumps({"message": str(exc)})
        except Exception:
            status = "uncertain"
            receipt = json.dumps({"message": "Check your calendar before creating another request. The provider did not confirm the outcome."})
        with closing(self.connect()) as db, db:
            db.execute("UPDATE actions SET status=?, receipt=? WHERE id=?", (status, receipt, key))
        return self.get(key)


def assistant(body):
    text = bounded_text(body.get("text"), "request", 8000)
    today = day(body.get("date", date.today().isoformat()))
    zone = bounded_text(body.get("timezone", "UTC"), "timezone", 80)
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise Problem("Use an IANA timezone such as America/Los_Angeles.") from exc
    model = os.getenv("DAYBOOK_OLLAMA_MODEL")
    if not model:
        raise Problem("Set DAYBOOK_OLLAMA_MODEL to an installed local Ollama model.", 503)
    fields = {k: {"type": "string"} for k in ("title", "date", "time", "start", "end", "reply")}
    fields["intent"] = {"type": "string", "enum": INTENTS}
    schema = {"type": "object", "properties": fields, "required": ["intent", "title"],
              "additionalProperties": False}
    prompt = (f"Extract a proposed action for a personal assistant. Today is {today} in {zone}. "
              "Provide a short title. Resolve dates to YYYY-MM-DD and local time to HH:MM. "
              "For calendar events with clear times, use ISO datetimes with timezone offsets. "
              "Omit unknown details. For ambiguous or multiple requests use unknown and ask a "
              "clarifying question in reply. Never claim you executed anything. "
              "The returned JSON must follow this schema: " + json.dumps(schema))
    payload = {"model": model, "stream": False, "format": schema, "options": {"temperature": 0},
               "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": text}]}
    req = Request("http://127.0.0.1:11434/api/chat", data=json.dumps(payload).encode(),
                  headers={"Content-Type": "application/json"})
    try:
        with build_opener(ProxyHandler({})).open(req, timeout=model_timeout()) as res:
            parsed = json.loads(json.loads(res.read(131072))["message"]["content"])
        if not isinstance(parsed, dict) or parsed.get("intent") not in INTENTS:
            raise ValueError()
        bounded_text(parsed.get("title"), "assistant title", 1000)
        return {k: v[:2000] for k, v in parsed.items() if k in fields and isinstance(v, str)}
    except Exception as exc:
        raise Problem("The local AI could not interpret that request. Check Ollama and the model name.", 503) from exc


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def check_origin(self, writing=False):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host, origin = self.headers.get("Host"), self.headers.get("Origin")
        login = self.headers.get("Tailscale-User-Login")
        # Serve sets forwarding headers. Treat a forwarded request even with a rewritten
        # loopback Host as remote, and require the configured user's asserted identity.
        forwarded = any(self.headers.get(k) for k in ("X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto"))
        if host not in hosts or login is not None or forwarded:
            public = os.getenv("DAYBOOK_PUBLIC_HOST", "")
            owner = os.getenv("DAYBOOK_TAILSCALE_LOGIN", "")
            if not (public and owner and login and login.casefold() == owner.casefold()
                    and (host == public or host in hosts)):
                raise Problem("Private phone access is unavailable for this account.", 403)
            expected = "https://" + public
        else:
            expected = "http://" + host
        if origin and origin != expected:
            raise Problem("Open Daybook from its own address.", 403)
        if writing and (self.headers.get("Sec-Fetch-Site") == "cross-site"
                        or self.headers.get_content_type() != "application/json"):
            raise Problem("Use a same-origin JSON request.", 403)

    def send_json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        super().end_headers()

    def log_message(self, fmt, *args):
        # Keep task names, calendar contents and provider query parameters out of logs.
        pass

    def list_directory(self, path):
        self.send_error(HTTPStatus.NOT_FOUND)
        return None

    def dispatch(self, method):
        try:
            self.check_origin(method in {"POST", "PUT"})
            url = urlsplit(self.path)
            if method == "GET" and url.path == "/api/agent/artifact":
                from artifact_api import download
                params = parse_qs(url.query)
                try:
                    filename, content = download(self.server.agent, params.get("session_id", ["main"])[0],
                                                 int(params.get("item", [""])[0]))
                except (ValueError, LookupError, OSError) as exc:
                    raise Problem("This output is missing or has changed. Request a fresh copy.", 404) from exc
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(filename, safe=""))
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(content)
                return
            if method == "GET" and not url.path.startswith("/api/"):
                return super().do_GET()
            if method == "GET":
                result = self.api_get(url.path, parse_qs(url.query))
            else:
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    raise Problem("Invalid request length.")
                limit = 4 * 1024 * 1024 if method == "PUT" and url.path == "/api/workspace" else MAX_REQUEST
                if method == "POST" and url.path == "/api/agent/share":
                    limit = 6 * 1024 * 1024
                if not 0 < length <= limit:
                    raise Problem("Send a small JSON object.", 413)
                try:
                    body = json.loads(self.rfile.read(length))
                except (ValueError, UnicodeError):
                    raise Problem("Request contains invalid JSON.")
                if not isinstance(body, dict):
                    raise Problem("Send a JSON object.")
                if method == "PUT":
                    if url.path != "/api/workspace":
                        raise Problem("This endpoint was not found.", 404)
                    result = self.server.queue.save_workspace(body)
                else:
                    result = self.api_post(url.path, body)
            self.send_json(result)
        except Problem as exc:
            self.send_json({"error": str(exc), **exc.fields}, exc.status)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.send_json({"error": "Daybook could not complete this request."}, 500)

    def do_GET(self):
        self.dispatch("GET")

    def do_HEAD(self):
        try:
            self.check_origin()
            super().do_HEAD()
        except Problem as exc:
            self.send_error(exc.status)

    def do_PUT(self):
        self.dispatch("PUT")

    def do_POST(self):
        self.dispatch("POST")

    def agent_reply(self, result):
        """Return a short speech response alongside the full phone conversation."""
        status = result.get("status")
        if status == "approval_required":
            name = result["pending"]["name"].replace("_", " ")
            spoken = f"Your {name} action is ready for review. Open Daybook on your phone to check the details."
        elif status == "ready":
            spoken = next((item["content"] for item in reversed(result["messages"])
                           if item["role"] == "assistant"), "Ready.")
        else:
            spoken = result.get("detail") or "Open Daybook to check the request."
        return {**result, "spoken": spoken[:800]}

    def agent_post(self, path, body):
        runtime = self.server.agent
        sid = body.get("session_id", "main")
        try:
            if path in {"/api/agent/share", "/api/agent/goal"}:
                import followthrough
                import share_capture
                runtime._check_id(sid)
                goal = path.endswith("/goal")
                allowed = {"session_id", "request_id", "instruction"} | (set() if goal else {"text", "file_base64"})
                if set(body) - allowed:
                    raise ValueError("Unexpected capture field.")
                instruction = followthrough.clean_instruction(body.get("instruction"))
                source = None if goal else share_capture.normalize(body)
                item_id, duplicate = runtime.follow.create(sid,instruction,source,body.get("request_id"),goal=goal)
                return {"accepted":True, "id":item_id, "duplicate":duplicate,
                        "spoken":"Saved in Daybook. Open Assistant to follow its progress."}
            if path == "/api/agent/follow":
                runtime._check_id(sid)
                try:
                    with runtime._lock(sid):
                        state = runtime._load(sid)
                        if (state.get("work", {}).get("id") == body.get("id") and
                                (state["pending"] or state["queue"] or state["status"] == "busy")):
                            raise Problem("Review or finish this item's current turn first.",409)
                        runtime.follow.edit(sid,body)
                except runtime.busy_error as exc:
                    raise Problem("The assistant is working. Try this change again in a moment.",409) from exc
                return self.agent_reply(runtime.get(sid))
            if path == "/api/agent/voice":
                if set(body) - {"text", "session_id", "request_id"}:
                    raise Problem("Voice requests accept text, session_id and an optional request_id.")
                return runtime.voice(sid, body.get("text"), body.get("request_id"))
            if path == "/api/agent/turn":
                result = runtime.turn(sid, body.get("text"), body.get("preauthorization"))
            elif path == "/api/agent/decide":
                result = runtime.decide(sid, body.get("approval_id"), body.get("approve"))
            elif path == "/api/agent/resume":
                result = runtime.resume(sid)
            elif path == "/api/agent/manual":
                result = runtime.manual(sid, body.get("name"), body.get("arguments"))
            else:
                raise Problem("This endpoint was not found.", 404)
        except (ValueError, TypeError) as exc:
            raise Problem(str(exc)) from exc
        return self.agent_reply(result)

    def api_get(self, path, params):
        if path == "/api/alerts/lunch":
            import alert_calendar
            try:
                return {"offer":alert_calendar.review_offer(self.server.agent.path,"main",params.get("id",[""])[0])}
            except ValueError as exc:
                raise Problem(str(exc),409) from exc
        if path == "/api/alerts/config":
            import daybook_alerts
            return daybook_alerts.config(self.server.agent.path)
        if path == "/api/agent/item":
            try:
                sid = params.get("session_id", ["main"])[0]
                self.server.agent._check_id(sid)
                item = self.server.agent.follow.get(sid, params.get("id", [None])[0])
                return {"source":item.get("source"), "reply":item.get("last_reply"), "instruction":item["instruction"]}
            except ValueError as exc:
                raise Problem(str(exc),404) from exc

        if path == "/api/fitness/brief":
            import fitness
            return {"spoken":fitness.brief()}
        if path == "/api/agent/tools":
            return {"tools": self.server.agent.registry.definitions()}
        if path == "/api/agent":
            try:
                return self.agent_reply(self.server.agent.get(params.get("session_id", ["main"])[0]))
            except ValueError as exc:
                raise Problem(str(exc)) from exc
        if path == "/api/workspace":
            return self.server.queue.workspace()
        if path == "/api/status":
            model = os.getenv("DAYBOOK_OLLAMA_MODEL")
            from fitness import readiness as fitness_readiness
            from home_tools import configured_entities
            from extensions import registered_agents
            return {"connections": connections(), "assistant": {"model": model, "enabled": bool(model)},
                    "fitness": fitness_readiness(),
                    "home_entities": configured_entities(), "registered_agents": registered_agents()}
        if path == "/api/actions":
            return {"actions": self.server.queue.recent()}
        if path == "/api/events":
            start, end = (day(params.get(k, [None])[0]) for k in ("start", "end"))
            if not timedelta(0) < end - start <= timedelta(days=93):
                raise Problem("Choose a date range of one to 93 days.")
            events, errors = [], []
            for provider in connections():
                if provider.get("connected"):
                    try:
                        events.extend(calendar_module().list_events(provider["id"], start.isoformat(), end.isoformat(), include_invitees=True))
                    except Exception:
                        errors.append(f"{provider['name']} could not be read. Check your calendar configuration.")
            return {"events": sorted(events, key=lambda e: str(e.get("start", ""))), "errors": errors}
        raise Problem("This endpoint was not found.", 404)

    def api_post(self, path, body):
        if path.startswith("/api/alerts/"):
            import daybook_alerts
            try:
                return daybook_alerts.device_request(self.server.agent.path, path.removeprefix("/api/alerts/"), body)
            except ValueError as exc:
                raise Problem(str(exc)) from exc
        if path == "/api/fitness/apple":
            import fitness
            try:
                return fitness.save_phone(body)
            except (ValueError, OverflowError) as exc:
                raise Problem("Send a valid date and exercise minutes between 0 and 1440.") from exc
        if path.startswith("/api/agent/"):
            return self.agent_post(path, body)
        if path == "/api/assistant":
            return assistant(body)
        queue = self.server.queue
        if path == "/api/actions":
            details = action_details(body)
            if not any(c["id"] == details["calendar"] and c["connected"] for c in connections()):
                raise Problem("Connect the selected calendar before proposing a change.", 409)
            key = body.get("requestId")
            if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,80}", key)):
                raise Problem("Invalid request ID.")
            item = queue.propose(details, key)
            if body.get("preauthorized") is True:
                return queue.confirm(item["id"], calendar_module().apply_action)
            return item
        match = re.fullmatch(r"/api/actions/([a-zA-Z0-9_-]{8,80})/(confirm|cancel)", path)
        if match:
            if body:
                raise Problem("Change details require a new proposal.")
            key, operation = match.groups()
            if operation == "cancel":
                return queue.cancel(key)
            return queue.confirm(key, calendar_module().apply_action)
        raise Problem("This endpoint was not found.", 404)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--setup", action="store_true", help="Check local connections, select a model and start Daybook.")
    mode.add_argument("--check-setup", action="store_true", help="Report local configuration and exit before starting.")
    parser.add_argument("--model", help="Use this Ollama model for this process.")
    args = parser.parse_args()
    if args.model:
        os.environ["DAYBOOK_OLLAMA_MODEL"] = args.model
    try:
        model_timeout()
    except ValueError as exc:
        parser.error(str(exc))
    if args.setup or args.check_setup:
        from first_run import setup
        model = setup(check_only=args.check_setup)
        if not model:
            raise SystemExit(1)
        if args.check_setup:
            return
        os.environ["DAYBOOK_OLLAMA_MODEL"] = model
    os.umask(0o077)
    APP_HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        from agent_runtime import AgentRuntime
        server.queue = ActionQueue(APP_HOME / "actions.sqlite3")
        server.agent = AgentRuntime(APP_HOME / "assistant.sqlite3")
        server.agent.recover_saved_voice()
        from followthrough import start_worker
        stop_follow = start_worker(server.agent)
        import daybook_alerts
        stop_alerts = daybook_alerts.start_worker(server.agent.path)
        print(f"Open Daybook at http://localhost:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop_follow.set()
            stop_alerts.set()


if __name__ == "__main__":
    main()
