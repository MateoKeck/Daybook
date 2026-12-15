"""Read-only operations for a fixed mailbox and an owner-supplied address book."""
from contextlib import contextmanager
import csv
from email import policy
from email.headerregistry import Address
from email.errors import HeaderParseError
from email.parser import BytesParser
from html.parser import HTMLParser
import imaplib
import io
import json
import os
from pathlib import Path
import re
import ssl
import stat
import unicodedata

HEADER_LIMIT = 2048
MESSAGE_LIMIT = 65536
MAX_CONTACTS_BYTES = 1024 * 1024


def imap_readiness():
    if not all(os.getenv("DAYBOOK_IMAP_" + key) for key in ("HOST", "USER", "PASSWORD")):
        return False, "Configure the local IMAP host, username, and credential to read the inbox."
    port = os.getenv("DAYBOOK_IMAP_PORT", "993")
    if not port.isascii() or not port.isdigit() or not 1 <= int(port) <= 65535:
        return False, "Configure a valid IMAP TLS port."
    return True, "Read-only IMAP access is configured."


def contacts_readiness():
    path = Path(os.getenv("DAYBOOK_CONTACTS_FILE", ""))
    if not (path.is_absolute() and path.suffix.lower() in {".json", ".csv"} and path.is_file()
            and not path.is_symlink() and os.access(path, os.R_OK)):
        return False, "Select a readable JSON or CSV address book using DAYBOOK_CONTACTS_FILE."
    return True, "An owner-selected address book is configured."


def clean(value, limit, multiline=False):
    text = str(value or "")
    safe = "".join(c if not unicodedata.category(c).startswith("C") else
                   "\n" if multiline and c == "\n" else " " for c in text)
    if multiline:
        return "\n".join(line.rstrip() for line in safe.splitlines()).strip()[:limit]
    return " ".join(safe.split())[:limit]


def _positive_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9]\d{0,9}", value, flags=re.ASCII):
        raise ValueError("Use the identifier returned by inbox search.")
    if int(value) > 2**32 - 1:
        raise ValueError("Mailbox identifier is out of range.")
    return value


@contextmanager
def _inbox():
    ready, reason = imap_readiness()
    if not ready:
        raise ValueError(reason)
    with imaplib.IMAP4_SSL(os.environ["DAYBOOK_IMAP_HOST"], int(os.getenv("DAYBOOK_IMAP_PORT", "993")),
                           ssl_context=ssl.create_default_context(), timeout=15) as conn:
        conn.login(os.environ["DAYBOOK_IMAP_USER"], os.environ["DAYBOOK_IMAP_PASSWORD"])
        status, count = conn.select("INBOX", readonly=True)
        if status != "OK":
            raise ValueError("The inbox could not be opened read-only.")
        response = conn.response("UIDVALIDITY")[1]
        if not response or not isinstance(response[0], bytes):
            raise ValueError("The mailbox did not supply its version.")
        yield conn, int(count[0]), _positive_id(response[0].decode("ascii"))


def _literals(response, limit):
    for part in response:
        if not (isinstance(part, tuple) and len(part) == 2 and isinstance(part[0], bytes)
                and isinstance(part[1], bytes) and len(part[1]) <= limit):
            continue
        match = re.search(rb"\bUID ([1-9][0-9]{0,9})\b", part[0], re.I)
        if match:
            yield _positive_id(match[1].decode("ascii")), part[0], part[1]


def _headers(msg):
    return {k.lower(): clean(msg.get(k), 280) for k in ("From", "Subject", "Date")}


def search(query):
    needle = query.strip().casefold()
    with _inbox() as (conn, count, validity):
        results = []
        if count:
            # Use a bounded range of sequence numbers to discover immutable UIDs.
            status, data = conn.fetch(f"{max(1, count - 49)}:{count}",
                                      f"(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)]<0.{HEADER_LIMIT}>)")
            if status != "OK":
                raise ValueError("Inbox search did not complete.")
            for uid, _, raw in _literals(data, HEADER_LIMIT):
                item = _headers(BytesParser(policy=policy.default).parsebytes(raw, headersonly=True))
                if not needle or needle in " ".join(item.values()).casefold():
                    results.append({**item, "uid": uid, "uidvalidity": validity})
        results.sort(key=lambda item: int(item["uid"]), reverse=True)
        return {"messages": results[:10], "more_matches": len(results) > 10, "recent_window": min(50, count)}


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head", "template"}:
            self.hidden += 1
        if tag in {"br", "p", "li", "div", "tr"}:
            self.blocks.append("\n")

    def handle_endtag(self, tag):
        if self.hidden and tag in {"script", "style", "head", "template"}:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.blocks.append(data)


def read(uid, uidvalidity):
    uid, uidvalidity = _positive_id(uid), _positive_id(uidvalidity)
    with _inbox() as (conn, _, current):
        if current != uidvalidity:
            raise ValueError("Mailbox identifiers changed. Search the inbox again.")
        status, data = conn.uid("FETCH", uid, f"(UID RFC822.SIZE BODY.PEEK[]<0.{MESSAGE_LIMIT}>)")
    if status != "OK":
        raise ValueError("The selected message is unavailable.")
    for found, meta, raw in _literals(data, MESSAGE_LIMIT):
        if found != uid:
            continue
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        part = msg.get_body(preferencelist=("plain", "html"))
        text = ""
        if part and not part.is_attachment() and part.get_content_maintype() == "text":
            value = part.get_payload(decode=True) or b""
            try:
                text = value.decode(part.get_content_charset() or "utf-8", "replace")
            except LookupError:
                text = value.decode("utf-8", "replace")
            if part.get_content_subtype() == "html":
                parser = _VisibleText()
                parser.feed(text)
                text = "".join(parser.blocks)
        size = re.search(rb"\bRFC822\.SIZE (\d+)", meta, re.I)
        return {**_headers(msg), "uid": uid, "uidvalidity": current, "body": clean(text, 6000, True),
                "truncated": (not size and len(raw) == MESSAGE_LIMIT) or
                             bool(size and int(size[1]) > len(raw)) or len(text) > 6000}
    raise ValueError("The message is no longer in this inbox.")


def contacts(query):
    ready, reason = contacts_readiness()
    if not ready:
        raise ValueError(reason)
    path = Path(os.environ["DAYBOOK_CONTACTS_FILE"])
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_CONTACTS_BYTES:
            raise ValueError("Choose an address book of at most one MiB.")
        raw = stream.read(MAX_CONTACTS_BYTES + 1)
    if len(raw) > MAX_CONTACTS_BYTES:
        raise ValueError("Address book exceeds one MiB.")
    data = raw.decode("utf-8-sig")
    if path.suffix.lower() == ".json":
        rows = json.loads(data)
        if not isinstance(rows, list):
            raise ValueError("The JSON address book must be a list of name/email objects.")
    else:
        rows = csv.DictReader(io.StringIO(data))
        if not {"name", "email"} <= set(rows.fieldnames or []):
            raise ValueError("CSV needs name and email columns.")
    matches, seen = [], set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("email"), str) or not isinstance(row.get("name"), str):
            continue
        name, address = clean(row["name"], 200), row["email"].strip()
        if not name or len(address) > 254 or any(ord(c) < 33 or ord(c) > 126 for c in address):
            continue
        try:
            parsed = Address(addr_spec=address)
        except (ValueError, HeaderParseError):
            continue
        if not parsed.domain or not parsed.username or parsed.addr_spec != address:
            continue
        if query.strip().casefold() not in f"{name} {address}".casefold() or address in seen:
            continue
        seen.add(address)
        matches.append({"name": name, "email": address})
        if len(matches) > 20:
            break
    return {"matches": matches[:20], "ambiguous": len(matches) > 1,
            "status": "ambiguous" if len(matches) > 1 else "match" if matches else "no_match",
            "truncated": len(matches) > 20}


def _next_uid(conn):
    status, rows = conn.status("INBOX", "(UIDNEXT)")
    match = re.search(rb"\bUIDNEXT ([1-9]\d*)", rows[0] if status == "OK" and rows and isinstance(rows[0],bytes) else b"")
    if not match:
        raise ValueError("The inbox could not establish a starting point.")
    return int(_positive_id(match[1].decode("ascii")))


def watch_start():
    with _inbox() as (conn, _, validity):
        return validity, _next_uid(conn)


def watch_check(watch):
    """Consider only arrivals after registration, in bounded UID batches."""
    with _inbox() as (conn, _, validity):
        if validity != watch["validity"]:
            raise ValueError("Mailbox identity changed. Set up this watch again.")
        first = watch["uid"]
        end = min(_next_uid(conn) - 1, first + 49)
        if end < first:
            return first, None
        status, rows = conn.uid("FETCH", f"{first}:{end}", f"(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)]<0.{HEADER_LIMIT}>)")
        if status != "OK":
            raise ValueError("Could not check for a reply.")
        match = None
        for uid, _, raw in sorted(_literals(rows, HEADER_LIMIT), key=lambda v:int(v[0])):
            if not first <= int(uid) <= end:
                continue
            msg = BytesParser(policy=policy.default).parsebytes(raw, headersonly=True)
            sender = msg.get("From")
            if (sender and len(sender.addresses) == 1 and sender.addresses[0].addr_spec.casefold() == watch["sender"]
                    and watch["subject"].casefold() in str(msg.get("Subject","")).casefold()):
                match = uid
                break
    return (int(match) + 1, read(match,validity)) if match else (end + 1, None)
