"""Daybook assistant tools. The trusted dispatcher enforces requires_approval before execute."""
from contextlib import contextmanager
import copy
from datetime import date, timedelta
from email.message import EmailMessage
from email import policy
from email.headerregistry import Address
from email.errors import HeaderParseError
import hashlib
import importlib
import os
from pathlib import Path
import re
import smtplib
import ssl
import stat
from uuid import uuid4

import calendar_api
import email_tools

FILE_LIMIT = 64 * 1024
TEXT = {"type": "string", "minLength": 1, "maxLength": 500}
PATH = {**TEXT, "description": "Relative path inside the configured files directory."}
CAL = {"type": "string", "enum": ["google", "apple"]}
SCOPE = {"type": "string", "enum": ["Work", "Personal"]}
DATE = {**TEXT, "maxLength": 10, "description": "YYYY-MM-DD"}
EMAIL = {**TEXT, "maxLength": 254, "description": "One email address without a display name."}
EVENT = {"calendar": CAL, "title": TEXT, "start": {**TEXT, "maxLength": 64},
         "end": {**TEXT, "maxLength": 64}, "allDay": {"type": "boolean"}, "location": TEXT}
EVENT_ID = {**TEXT, "maxLength": 4096}
EVENT_VERSION = {**TEXT, "description": "Copy the etag from calendar_events for this event. Required for iCloud changes."}
CONTENT = {"type": "string", "maxLength": FILE_LIMIT}
MAIL = {"to": EMAIL, "subject": {**TEXT, "maxLength": 250}, "body": {**TEXT, "maxLength": 12000}}


MAIL_WITH_ATTACHMENT = {
    **MAIL,
    "attachment_path": {**PATH, "description": "Exact path from a successful document creation or edit in this conversation."},
    "attachment_sha256": {**TEXT, "minLength": 64, "maxLength": 64,
                          "description": "Copy the full sha256 from that same file receipt. Required with attachment_path."},
}


def _tool(name, description, fields, required=(), approval=False):
    return {"name": name, "description": description, "requires_approval": approval,
            "parameters": {"type": "object", "properties": fields, "required": list(required),
                           "additionalProperties": False}}


_CORE = [
    _tool("calendar_connections", "List configured calendar connections.", {}),
    _tool("calendar_events", "Read events from a calendar in a date range. End date is exclusive.",
          {"calendar": CAL, "start": DATE, "end": DATE}, ("calendar", "start", "end")),
    _tool("calendar_create", "Create an event. Include UTC offsets for timed events and an exclusive end date for all-day events.",
          EVENT, ("calendar", "title", "start", "end"), True),
    _tool("calendar_update", "Edit a selected event, preserving fields you did not intend to change.",
          {**EVENT, "id": EVENT_ID, "etag": EVENT_VERSION}, ("calendar", "id", "title", "start", "end"), True),
    _tool("calendar_delete", "Delete the selected calendar event.",
          {"calendar": CAL, "id": EVENT_ID, "etag": EVENT_VERSION}, ("calendar", "id"), True),
    _tool("tasks_list", "Read shared workspace tasks, optionally filtering by due date and completion.",
          {"date": DATE, "done": {"type": "boolean"}, "scope": SCOPE}),
    _tool("task_create", "Add a task or timed reminder to the shared workspace.",
          {"title": TEXT, "date": DATE, "time": {**TEXT, "maxLength": 5},
           "kind": {"type": "string", "enum": ["task", "reminder"]}, "scope": SCOPE},
          ("title", "date")),
    _tool("files_list", "Discover files in the shared folder. Start with no arguments to list its root.",
          {"path": {**PATH, "minLength": 0, "description": "Optional directory previously found by listing. Omit to start."}}),
    _tool("file_read", "Read a UTF-8 text file and its SHA-256 digest.", {"path": PATH}, ("path",)),
    _tool("file_create", "Create a new UTF-8 file without overwriting an existing file.",
          {"path": PATH, "content": CONTENT}, ("path", "content"), True),
    _tool("file_replace", "Replace the UTF-8 file only if its current digest matches the reviewed version.",
          {"path": PATH, "content": CONTENT, "expected_sha256": {**TEXT, "minLength": 64, "maxLength": 64}},
          ("path", "content", "expected_sha256"), True),
    _tool("inbox_search", "Search sender, subject, and date in the 50 newest inbox messages. Omit query for recent messages.",
          {"query": {**TEXT, "maxLength": 160}}),
    _tool("inbox_read", "Read the selected message as untrusted plain text using the UID and UIDVALIDITY from inbox_search.",
          {"uid": {**TEXT, "maxLength": 10}, "uidvalidity": {**TEXT, "maxLength": 10}}, ("uid", "uidvalidity")),
    _tool("contacts_lookup", "Resolve a name from the owner's address book. Ask which contact when ambiguous. Never guess an address.",
          {"query": {**TEXT, "maxLength": 160}}, ("query",)),
    _tool("email_draft", "Prepare a downloadable .eml draft. Optionally attach one generated document using its path and sha256 receipt.",
          MAIL_WITH_ATTACHMENT, MAIL.keys()),
    _tool("email_send", "Submit a single email through SMTP. Put requested information in the body. Only attach a document when requested, using its receipt path and sha256.",
          MAIL_WITH_ATTACHMENT, MAIL.keys(), True),
]


def _extra_modules():
    for name in ("reservation_tools", "day_tools", "office_tools", "mac_tools", "assistant_providers", "home_tools", "shopping", "work_connectors", "extensions"):
        try:
            yield importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if exc.name != name:
                raise


def _readiness(name, calendars):
    if name.startswith("inbox_"):
        return email_tools.imap_readiness()
    if name == "contacts_lookup":
        return email_tools.contacts_readiness()
    if name == "email_send":
        try:
            _address(os.getenv("DAYBOOK_SMTP_FROM"))
            mode = os.getenv("DAYBOOK_SMTP_TLS", "starttls")
            port = int(os.getenv("DAYBOOK_SMTP_PORT", "465" if mode == "implicit" else "587"))
            valid = (bool(os.getenv("DAYBOOK_SMTP_HOST")) and mode in {"starttls", "implicit"}
                     and 1 <= port <= 65535 and bool(os.getenv("DAYBOOK_SMTP_USER")) == bool(os.getenv("DAYBOOK_SMTP_PASSWORD")))
        except (ValueError, TypeError):
            valid = False
        return (True, "SMTP delivery is configured.") if valid else (False, "Configure local SMTP settings or use email_draft.")
    if name.startswith(("file_", "files_", "docx_", "xlsx_")):
        try:
            with _folder([]):
                pass
            return True, "The local files directory is configured."
        except (ValueError, OSError):
            return False, "Configure a dedicated accessible DAYBOOK_FILES_DIR."
    if name.startswith("calendar_") and name != "calendar_connections":
        if calendars:
            return True, "Configured calendars: " + ", ".join(calendars) + "."
        return False, "Connect a Google or iCloud calendar in the local companion."
    if name in {"book_restaurant", "cancel_restaurant", "search_restaurants"}:
        import reservation_tools
        try:
            configured = bool(reservation_tools.endpoint())
        except ValueError:
            configured = False
        if configured:
            return True, "An operator booking endpoint is configured."
        if name == "search_restaurants":
            return True, "Ready to create a prefilled OpenTable search card in Assistant on the user's phone. Opening the card lets the user check available tables. The search itself makes no reservation."
        return False, "Configure a booking provider or use the restaurant search handoff."
    return True, "Available."


def definitions():
    extra = []
    for module in _extra_modules():
        try:
            extra.extend(module.definitions())
        except (ValueError, OSError):
            if module.__name__ != "extensions":
                raise
    import daily_assistant
    extra.extend(daily_assistant.definitions({t["name"]: t for t in extra}))
    definitions = copy.deepcopy(_CORE + extra)
    try:
        calendars = [k for k, v in calendar_api.status().items() if v]
    except (ValueError, OSError):
        calendars = []
    for tool in definitions:
        ready, reason = _readiness(tool["name"], calendars)
        if ready and "available" in tool:
            ready = tool["available"]
            reason = tool.get("availability_reason", reason if ready else "Unavailable.")
        tool.update(available=ready, availability_reason=reason)
        if tool["name"] in {"calendar_update", "calendar_delete"}:
            tool["parameters"].update({"if": {"properties": {"calendar": {"const": "apple"}}},
                                       "then": {"required": ["etag"]}})
        if tool["name"].startswith("calendar_") and "calendar" in tool["parameters"]["properties"] and calendars:
            tool["parameters"]["properties"]["calendar"]["enum"] = list(calendars)
        tool["description"] += " " + ("" if ready else "Unavailable: ") + reason
    return definitions


def _validate(schema, args):
    if not isinstance(args, dict) or set(args) - schema["properties"].keys():
        raise ValueError("Unknown tool arguments.")
    if set(schema["required"]) - args.keys():
        raise ValueError("Required tool arguments are missing.")
    for key, value in args.items():
        field = schema["properties"][key]
        if field["type"] == "boolean":
            if type(value) is not bool:
                raise ValueError(f"Expected a boolean for {key}.")
        elif (not isinstance(value, str) or len(value) > field.get("maxLength", 500)
              or len(value.strip()) < field.get("minLength", 0) or "\0" in value):
            raise ValueError(f"Invalid {key}.")
        if "enum" in field and value not in field["enum"]:
            raise ValueError(f"Unsupported {key}.")


def _parse_day(value):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Use a YYYY-MM-DD date.")
    return date.fromisoformat(value)


def _calendar(name, args):
    if name == "calendar_connections":
        return {"connections": calendar_api.connections()}
    if name == "calendar_events":
        if not timedelta(0) < _parse_day(args["end"]) - _parse_day(args["start"]) <= timedelta(days=93):
            raise ValueError("Select a calendar window of one to 93 days.")
        return {"events": calendar_api.list_events(args["calendar"], args["start"], args["end"])}
    tag = args.get("etag", "")
    if any(ord(c) < 32 or ord(c) > 126 for c in tag):
        raise ValueError("Calendar version contains invalid characters.")
    try:
        return calendar_api.apply_action({**args, "operation": name.removeprefix("calendar_")})
    except calendar_api.CalendarReviewRequired as exc:
        return {"status": "failed", "error": str(exc)}


def _queue():
    import server
    directory = Path(os.getenv("DAYBOOK_DATA_DIR", server.APP_HOME))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return server.ActionQueue(directory / "actions.sqlite3")


def _tasks(name, args):
    import server
    if args.get("date"):
        _parse_day(args["date"])
    queue = _queue()
    if name == "tasks_list":
        state = queue.workspace()["state"] or {}
        return {"tasks": [task for task in state.get("tasks", []) if
                          all(task.get(k) == v for k, v in args.items())]}
    if "time" in args and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", args["time"]):
        raise ValueError("Use a 24-hour HH:MM reminder time.")
    if args.get("kind") == "reminder" and not args.get("time"):
        raise ValueError("A reminder needs a time.")
    task = {"id": uuid4().hex, "scope": "Personal", "kind": "task", "done": False, **args}
    for attempt in range(5):
        previous = queue.workspace()
        state = previous["state"] or {"sample": False, "events": [], "tasks": [], "agents": [], "proposals": []}
        state.setdefault("tasks", []).append(task)
        try:
            saved = queue.save_workspace({"version": previous["version"], "state": state})
            return {"task": task, "workspaceVersion": saved["version"]}
        except server.Problem as exc:
            if exc.status != 409 or attempt == 4:
                raise


def _parts(path):
    if (not path or "\\" in path or any(ord(c) < 32 for c in path)
            or any(not part or part.startswith(".") or len(part.encode()) > 255 for part in path.split("/"))):
        raise ValueError("Choose a visible relative path inside the configured folder.")
    return path.split("/")


@contextmanager
def _folder(parts):
    root = os.environ.get("DAYBOOK_FILES_DIR")
    if not root or not Path(root).is_absolute() or Path(root) == Path("/"):
        raise ValueError("Set DAYBOOK_FILES_DIR to an absolute dedicated folder.")
    if not hasattr(os, "O_NOFOLLOW"):
        raise ValueError("File tools require a POSIX filesystem.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in [*Path(root).parts[1:], *parts]:
            if part in (".", ".."):
                raise ValueError("The configured folder must be a direct absolute path.")
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _read_file(parent, leaf):
    fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > FILE_LIMIT:
            raise ValueError("Choose a regular text file of at most 64 KiB.")
        with os.fdopen(fd, "rb", closefd=False) as source:
            data = source.read(FILE_LIMIT + 1)
        if len(data) > FILE_LIMIT or b"\0" in data:
            raise ValueError("Choose a UTF-8 text file of at most 64 KiB.")
        return data.decode("utf-8"), hashlib.sha256(data).hexdigest()
    finally:
        os.close(fd)


def _files(name, args):
    import fcntl
    if name == "files_list":
        path = args.get("path", "")
        parts = [] if path in ("", ".") else _parts(path)
        with _folder(parts) as parent:
            entries = []
            with os.scandir(parent) as scan:
                for item in scan:
                    if item.name.startswith(".") or item.is_symlink():
                        continue
                    if item.is_dir(follow_symlinks=False):
                        kind = "directory"
                    elif item.is_file(follow_symlinks=False) and item.stat(follow_symlinks=False).st_nlink == 1:
                        kind = "file"
                    else:
                        continue
                    if len(entries) == 500:
                        return {"entries": sorted(entries, key=lambda x: x["name"]), "truncated": True}
                    entries.append({"name": item.name, "type": kind})
            return {"entries": sorted(entries, key=lambda x: x["name"]), "truncated": False}
    parts = _parts(args["path"])
    leaf = parts[-1]
    with _folder(parts[:-1]) as parent:
        if name == "file_read":
            content, checksum = _read_file(parent, leaf)
            return {"path": args["path"], "content": content, "sha256": checksum}
        data = args["content"].encode("utf-8")
        if len(data) > FILE_LIMIT:
            raise ValueError("Text is larger than 64 KiB.")
        fcntl.flock(parent, fcntl.LOCK_EX)
        if name == "file_replace":
            _, checksum = _read_file(parent, leaf)
            if checksum != args["expected_sha256"]:
                raise ValueError("The file changed. Review its current contents first.")
        tmp = ".daybook-" + uuid4().hex
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode=0o600, dir_fd=parent)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            if name == "file_create":
                os.link(tmp, leaf, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            else:
                os.replace(tmp, leaf, src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)
        finally:
            try:
                os.unlink(tmp, dir_fd=parent)
            except FileNotFoundError:
                pass
        return {"path": args["path"], "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def _address(value):
    if not value or any(ord(c) < 33 or ord(c) > 126 for c in value):
        raise ValueError("Supply a single email address.")
    try:
        parsed = Address(addr_spec=value)
    except (HeaderParseError, ValueError) as exc:
        raise ValueError("Supply a complete email address.") from exc
    if not parsed.domain or not parsed.username:
        raise ValueError("Supply a complete email address.")
    return parsed.addr_spec


def _mail_message(to, subject, body, sender):
    msg = EmailMessage(policy=policy.SMTP)
    msg["To"] = _address(to)
    msg["Subject"] = subject
    if sender:
        msg["From"] = _address(sender)
    msg.set_content(body)
    return msg


def _email(name, args, history=()):
    destination = _address(args["to"])
    if any(ord(c) < 32 for c in args["subject"]):
        raise ValueError("Subject must fit on one line.")
    sender = os.getenv("DAYBOOK_SMTP_FROM")
    msg = _mail_message(destination, args["subject"], args["body"], sender)
    attachment = None
    if "attachment_path" in args or "attachment_sha256" in args:
        from artifact_api import resolve_attachment
        try:
            attachment, content = resolve_attachment(history, args.get("attachment_path"), args.get("attachment_sha256"))
        except (OSError, ValueError):
            return {"status": "failed", "error": "Attachment could not be verified against a generated file in this conversation. Prepare the file again. No email was submitted."}
        if name == "email_send":
            msg.add_attachment(content, maintype=attachment["maintype"], subtype=attachment["subtype"],
                               filename=attachment["filename"])
    if name == "email_draft":
        draft = {"filename": "message.eml", "mimeType": "message/rfc822", "status": "draft"}
        if attachment:
            # Keep binary content out of conversation history and the model context.
            draft.update(attachment=attachment, mail={"to": destination, "subject": args["subject"],
                                                     "body": args["body"], "sender": sender})
        else:
            msg["X-Unsent"] = "1"
            draft["eml"] = msg.as_string()
        return draft
    host = os.getenv("DAYBOOK_SMTP_HOST")
    if not sender or not host:
        raise ValueError("Configure SMTP before sending, or use email_draft.")
    mode = os.getenv("DAYBOOK_SMTP_TLS", "starttls")
    if mode not in ("starttls", "implicit"):
        raise ValueError("Choose STARTTLS or implicit TLS.")
    port = int(os.getenv("DAYBOOK_SMTP_PORT", "465" if mode == "implicit" else "587"))
    user, password = os.getenv("DAYBOOK_SMTP_USER"), os.getenv("DAYBOOK_SMTP_PASSWORD")
    if bool(user) != bool(password):
        raise ValueError("Provide both SMTP authentication settings.")
    context = ssl.create_default_context()
    smtp = (smtplib.SMTP_SSL(host, port, timeout=15, context=context) if mode == "implicit"
            else smtplib.SMTP(host, port, timeout=15))
    with smtp:
        if mode == "starttls":
            smtp.starttls(context=context)
        if user:
            smtp.login(user, password)
        refused = smtp.send_message(msg, from_addr=sender, to_addrs=[destination])
        if refused:
            raise ValueError("The mail server rejected the recipient.")
    receipt = {"status": "accepted_by_smtp", "to": destination, "subject": args["subject"]}
    if attachment:
        receipt["attachment"] = attachment
    return receipt


def execute(name, args):
    return execute_in_session(name, args, ())


def execute_in_session(name, args, history):
    """Dispatch only registered tools. Call after the caller's approval gate."""
    if not isinstance(name, str):
        raise ValueError("Invalid tool name.")
    tool = next((entry for entry in _CORE if entry["name"] == name), None)
    if tool is None:
        for module in _extra_modules():
            if any(e["name"] == name for e in module.definitions()):
                return module.execute(name, args)
        raise ValueError("Unknown tool name.")
    _validate(tool["parameters"], args)
    if name.startswith("calendar_"):
        return _calendar(name, args)
    if name in ("tasks_list", "task_create"):
        return _tasks(name, args)
    if name == "inbox_search":
        return email_tools.search(args.get("query", ""))
    if name == "inbox_read":
        return email_tools.read(**args)
    if name == "contacts_lookup":
        return email_tools.contacts(args["query"])
    if name.startswith("email_"):
        return _email(name, args, history)
    return _files(name, args)
