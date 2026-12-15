"""Opt-in Apple Mail and operator-selected Shortcuts on the local Mac."""
from email.errors import HeaderParseError
from email.headerregistry import Address
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

OSASCRIPT = "/usr/bin/osascript"
SHORTCUTS = "/usr/bin/shortcuts"
MAC_MAIL = "mac_mail_send"
PREFIX = "mac_shortcut_"
MAIL_SCRIPT = """on run argv
    set destination to item 1 of argv
    set messageSubject to item 2 of argv
    set messageBody to item 3 of argv
    tell application id "com.apple.mail"
        set draftMessage to make new outgoing message with properties {subject:messageSubject, content:messageBody, visible:false}
        tell draftMessage to make new to recipient at end of to recipients with properties {address:destination}
        if (send draftMessage) is false then error "Mail did not accept the message."
    end tell
end run
"""


def _ready(binary):
    return sys.platform == "darwin" and os.access(binary, os.X_OK)


def _text(value, limit, multiline=False):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("A field is empty or too long.")
    if any((ord(c) < 32 and not (multiline and c in "\n\r\t")) or ord(c) == 127 for c in value):
        raise ValueError("A field contains unsupported characters.")
    return value


def _entries():
    setting = os.getenv("DAYBOOK_MAC_SHORTCUTS_FILE")
    if not setting:
        return {}
    path = Path(setting).expanduser()
    if not path.is_absolute():
        raise ValueError("Select an absolute shortcut configuration path.")
    files_dir = os.getenv("DAYBOOK_FILES_DIR")
    if files_dir and path.resolve().is_relative_to(Path(files_dir).expanduser().resolve()):
        raise ValueError("Keep the shortcut allowlist outside the writable files directory.")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError("The shortcut allowlist must be an owner-controlled regular file.")
        raw = stream.read(32769)
    if len(raw) > 32768:
        raise ValueError("Keep the shortcut allowlist under 32 KiB.")
    config = json.loads(raw)
    if not isinstance(config, list) or len(config) > 32:
        raise ValueError("List up to 32 local shortcuts.")
    entries = {}
    for item in config:
        if not isinstance(item, dict) or set(item) != {"id", "name", "effect", "revision"}:
            raise ValueError("Each shortcut needs an id, name, effect and revision.")
        key = _text(item["id"], 40)
        if not re.fullmatch(r"[a-z][a-z0-9_]*", key) or key in entries:
            raise ValueError("Shortcut IDs must be unique lowercase identifiers.")
        name = _text(item["name"], 128)
        if name.startswith("-") or name != name.strip():
            raise ValueError("Use the exact, non-option name of a local shortcut.")
        effect = _text(item["effect"], 320)
        revision = _text(item["revision"], 64)
        digest = sha256(json.dumps([key, name, effect, revision], ensure_ascii=True).encode()).hexdigest()
        entries[key] = {"shortcut": name, "effect": effect, "configuration": digest}
    return entries


def _definition(name, description, properties, required, ready, reason):
    return {"name": name, "description": description, "requires_approval": True,
            "available": ready, "availability_reason": reason,
            "parameters": {"type": "object", "properties": properties,
                           "required": required, "additionalProperties": False}}


def definitions():
    mail_ready = os.getenv("DAYBOOK_MAC_MAIL") == "1" and _ready(OSASCRIPT)
    mail = {"to": {"type": "string", "minLength": 1, "maxLength": 254},
            "subject": {"type": "string", "minLength": 1, "maxLength": 250},
            "body": {"type": "string", "minLength": 1, "maxLength": 12000}}
    result = [_definition(MAC_MAIL, "Submit the exact message to one recipient using the configured Apple Mail account.",
                          mail, list(mail), mail_ready, "Enable DAYBOOK_MAC_MAIL=1 on the Mac running Daybook.")]
    if not _ready(SHORTCUTS):
        return result
    try:
        entries = _entries()
    except (ValueError, OSError):
        return result
    for key, entry in entries.items():
        fields = {k: {"type": "string", "enum": [v]} for k, v in entry.items()}
        fields["input"] = {"type": "string", "minLength": 1, "maxLength": 4000,
                           "description": "Optional plain text passed to Shortcut Input."}
        result.append(_definition(PREFIX + key, f'Run the local shortcut "{entry["shortcut"]}". Effect: {entry["effect"]}',
                                  fields, list(entry), True, "Configured on this Mac."))
    return result


def directed_shortcut(text, catalog):
    """Resolve a spoken name against the shortcuts explicitly enabled on this Mac."""
    match = re.fullmatch(r"(?:please )?run (.+?) on my (?:mac(?: mini)?|computer)(?: with input (.+))?[.!]?",
                         text.strip(),re.I)
    if not match:
        return None
    label = match[1].casefold()
    exact, prefixed = [], []
    for name, tool in catalog.items():
        if not name.startswith(PREFIX) or tool.get("available") is False:
            continue
        fields = tool["parameters"]["properties"]
        args = {key:fields[key]["enum"][0] for key in ("shortcut","effect","configuration")}
        names = {args["shortcut"].casefold(),args["shortcut"].casefold()+" shortcut"}
        if label in names:
            choices = exact
        elif re.sub(r"^(?:my|the) ","",label,count=1) in names:
            choices = prefixed
        else:
            continue
        if match[2]:
            args["input"] = match[2]
        choices.append({"name":name,"arguments":args})
    choices = exact or prefixed
    return choices[0] if len(choices)==1 else None


def _run(argv, input_text, receipt):
    try:
        proc = subprocess.run(argv, input=input_text.encode("utf-8"), stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=45, check=False, shell=False)
    except (FileNotFoundError, PermissionError):
        return {"status": "unavailable", "error": "The Mac automation executable could not start."}
    except (subprocess.TimeoutExpired, OSError):
        return {"status": "uncertain", "message": "Check the Mac app before requesting another run."}
    if proc.returncode:
        return {"status": "uncertain", "message": "The Mac did not confirm completion. Check the app and its permissions."}
    return receipt


def execute(name, args):
    """Called by the agent runtime after exact-action authorization."""
    if not isinstance(args, dict) or not isinstance(name, str):
        return {"status": "failed", "error": "Invalid automation request."}
    if name == MAC_MAIL:
        if os.getenv("DAYBOOK_MAC_MAIL") != "1" or not _ready(OSASCRIPT):
            return {"status": "unavailable", "error": "Apple Mail automation is disabled on this computer."}
        try:
            if set(args) != {"to", "subject", "body"}:
                raise ValueError()
            recipient = _text(args["to"], 254)
            subject = _text(args["subject"], 250)
            body = _text(args["body"], 12000, True)
            address = Address(addr_spec=recipient)
            if (not address.username or not address.domain or address.addr_spec != recipient
                    or not recipient.isascii() or recipient.startswith("-") or any(c in recipient for c in ',;<>:"\\ ()')):
                raise ValueError()
        except (ValueError, IndexError, HeaderParseError):
            return {"status": "failed", "error": "Supply one plain email address, subject and message body."}
        # The only AppleScript source is MAIL_SCRIPT. Message values are run-handler arguments.
        return _run([OSASCRIPT, "-", recipient, subject, body], MAIL_SCRIPT,
                    {"status": "submitted_to_mail", "to": recipient, "subject": subject,
                     "message": "Submitted to Apple Mail."})
    if not name.startswith(PREFIX) or not _ready(SHORTCUTS):
        return {"status": "unavailable", "error": "This Mac shortcut is unavailable."}
    try:
        entry = _entries().get(name[len(PREFIX):])
        if not entry or set(args) - {*entry, "input"} or any(args.get(k) != v for k, v in entry.items()):
            raise ValueError("The current shortcut configuration differs from the reviewed action.")
        text = _text(args["input"], 4000, True) if "input" in args else ""
    except (ValueError, OSError):
        return {"status": "failed", "error": "Review the current allowlist, effect and input before running this shortcut."}
    command = [SHORTCUTS, "run", entry["shortcut"]]
    if text:
        command.extend(["--input-path", "-"])
    return _run(command, text, {"status": "shortcut_finished", "shortcut": entry["shortcut"],
                                "message": "The Shortcuts command finished successfully."})
