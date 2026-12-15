"""Resolve conversation downloads from durable tool receipts, never from model-supplied paths."""
import hashlib
import hmac
import json
import re

from assistant_tools import _folder, _parts, _read_file

FILE_TOOLS = {"file_create", "file_replace", "docx_create", "xlsx_create"}


def _receipt(message):
    if message.get("role") != "tool":
        return None
    name = message.get("tool_name")
    if name not in FILE_TOOLS and name != "email_draft":
        return None
    try:
        data = json.loads(message["content"])
    except (KeyError, TypeError, ValueError):
        return None
    if not isinstance(data, dict) or "error" in data or data.get("truncated"):
        return None
    if name == "email_draft":
        if (message.get("outcome") == "draft" and data.get("status") == "draft"
                and isinstance(data.get("attachment"), dict) and isinstance(data.get("mail"), dict)):
            return "message.eml", data
        # Older runtimes marked the successful "draft" status as an unsuccessful send.
        # The RFC message is a stored draft from the local generator, never an SMTP receipt.
        if (data.get("status") == "draft" and data.get("mimeType") == "message/rfc822"
                and data.get("filename") == "message.eml" and isinstance(data.get("eml"), str)
                and data["eml"].startswith("To:") and "\nX-Unsent: 1" in data["eml"]
                and message.get("outcome") in {"read", "completed", "failed", "draft"}):
            return "message.eml", data
        return None
    if (message.get("outcome") != "completed" or not isinstance(data.get("path"), str)
            or not isinstance(data.get("sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", data["sha256"])
            or type(data.get("bytes")) is not int):
        return None
    try:
        parts = _parts(data["path"])
    except ValueError:
        return None
    leaf = parts[-1]
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in leaf):
        return None
    if name in {"docx_create", "xlsx_create"} and not leaf.lower().endswith("." + name.split("_")[0]):
        return None
    return leaf, data


def restaurant_search_details(message):
    if (message.get("role") != "tool" or message.get("tool_name") != "search_restaurants"
            or message.get("outcome") not in {"handoff", "read"}):
        return None
    from reservation_tools import query_fields
    try:
        result = json.loads(message["content"])
        if not isinstance(result, dict) or result.get("status") not in {"available", "handoff", "no_availability"}:
            return None
        return query_fields(result["query"])
    except (TypeError, ValueError, KeyError):
        return None


def messages(history):
    visible = []
    pending = []
    searches = []
    handoffs = []
    products = []

    def attach(item):
        if pending:
            item["artifacts"] = pending.copy()
            pending.clear()
        if searches:
            item["restaurant_searches"] = searches.copy()
            searches.clear()
        if products:
            item["amazon_searches"] = products.copy()
            products.clear()
        if handoffs:
            item["assistant_handoffs"] = handoffs.copy()
            handoffs.clear()
        return item

    def remaining():
        if pending or searches or handoffs or products:
            summary = "Your files are ready." if pending else (
                "Your restaurant search is ready." if searches else
                "Your Amazon search is ready." if products else "Your assistant request is ready.")
            visible.append(attach({"role": "assistant", "content": summary}))

    for index, message in enumerate(history):
        role = message["role"]
        if role == "tool":
            if message.get("tool_name") == "prepare_amazon_search" and message.get("outcome") == "handoff":
                try:
                    data = json.loads(message["content"])
                except (KeyError, TypeError, ValueError):
                    data = None
                if isinstance(data, dict) and data.get("status") == "handoff":
                    query = data.get("query")
                    if isinstance(query, str) and 0 < len(query) <= 300 and query.isprintable() and query not in products:
                        products.append(query)
            if message.get("tool_name") == "prepare_assistant_handoff" and message.get("outcome") == "handoff":
                from assistant_providers import DESTINATIONS
                try:
                    data = json.loads(message["content"])
                except (KeyError, TypeError, ValueError):
                    data = None
                if (isinstance(data, dict) and data.get("status") == "handoff" and data.get("assistant") in DESTINATIONS
                        and isinstance(data.get("prompt"), str) and 0 < len(data["prompt"]) <= 8000):
                    handoffs.append({"assistant": data["assistant"], "prompt": data["prompt"]})
            search = restaurant_search_details(message)
            if search and search not in searches:
                searches.append(search)
            receipt = _receipt(message)
            if receipt:
                pending.append({"item": index, "filename": receipt[0]})
        elif role in ("assistant", "user") and message.get("content"):
            if role == "user":
                remaining()
            item = {"role": role, "content": message["content"]}
            if role == "user" and message.get("follow_reason") in {"Scheduled check-in","Matching email reply"}:
                item["follow_reason"] = message["follow_reason"]
            if role == "assistant" and message.get("news_stories"):
                item["news_stories"] = message["news_stories"]
            if role == "assistant" and message.get("spotify_handoff") is True:
                item["spotify_handoff"] = True
            visible.append(attach(item) if role == "assistant" else item)
    remaining()
    return visible


def download(runtime, sid, item):
    runtime._check_id(sid)
    if type(item) is int:
        index = item
    elif isinstance(item, str) and re.fullmatch(r"[0-9]{1,9}", item):
        index = int(item)
    else:
        raise ValueError("Invalid artifact.")
    history = runtime._load(sid)["history"]
    if not 0 <= index < len(history):
        raise ValueError("Artifact unavailable.")
    message = history[index]
    receipt = _receipt(message)
    if not receipt:
        raise ValueError("Artifact unavailable.")
    filename, data = receipt
    if message["tool_name"] == "email_draft":
        if "attachment" in data:
            from assistant_tools import _mail_message
            meta = data["attachment"]
            verified, content = resolve_attachment(history[:index], meta["path"], meta["sha256"])
            msg = _mail_message(**data["mail"])
            msg["X-Unsent"] = "1"
            msg.add_attachment(content, maintype=verified["maintype"], subtype=verified["subtype"],
                               filename=verified["filename"])
            return filename, msg.as_bytes()
        return filename, data["eml"].encode("utf-8")
    return filename, _verified_bytes(message["tool_name"], filename, data)


def resolve_attachment(history, path, digest):
    """Resolve only earlier outputs of trusted file-writing tools in this session."""
    if not isinstance(path, str) or not isinstance(digest, str):
        raise ValueError("Supply the path and digest from the same file receipt.")
    for message in reversed(history):
        tool = message.get("tool_name")
        if tool not in FILE_TOOLS:
            continue
        receipt = _receipt(message)
        if not receipt:
            continue
        filename, data = receipt
        if path != data["path"] or digest != data["sha256"]:
            continue
        content = _verified_bytes(tool, filename, data)
        media = {"docx_create": ("application", "vnd.openxmlformats-officedocument.wordprocessingml.document"),
                 "xlsx_create": ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        maintype, subtype = media.get(tool, ("text", "plain"))
        return {"path": path, "filename": filename, "sha256": digest, "bytes": len(content),
                "maintype": maintype, "subtype": subtype}, content
    raise ValueError("This conversation has no matching generated file.")


def _verified_bytes(tool_name, filename, data):
    parts = _parts(data["path"])
    with _folder(parts[:-1]) as folder:
        if tool_name in {"docx_create", "xlsx_create"}:
            from office_tools import _input
            content = _input(folder, filename)
        else:
            text, _ = _read_file(folder, filename)
            content = text.encode("utf-8")
    if len(content) != data["bytes"] or not hmac.compare_digest(hashlib.sha256(content).hexdigest(), data["sha256"]):
        raise ValueError("The file changed since this conversation. Review the newer version.")
    return content
