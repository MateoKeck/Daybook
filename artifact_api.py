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


def messages(history):
    visible = []
    pending = []

    def remaining():
        if pending:
            visible.append({"role": "assistant", "content": "Your files are ready.", "artifacts": pending.copy()})
            pending.clear()

    for index, message in enumerate(history):
        role = message["role"]
        if role == "tool":
            receipt = _receipt(message)
            if receipt:
                pending.append({"item": index, "filename": receipt[0]})
        elif role in ("assistant", "user") and message.get("content"):
            if role == "user":
                remaining()
            item = {"role": role, "content": message["content"]}
            if role == "assistant" and pending:
                item["artifacts"] = pending.copy()
                pending.clear()
            visible.append(item)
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
        return filename, data["eml"].encode("utf-8")
    parts = _parts(data["path"])
    with _folder(parts[:-1]) as folder:
        if message["tool_name"] in {"docx_create", "xlsx_create"}:
            from office_tools import _input
            content = _input(folder, filename)
        else:
            text, _ = _read_file(folder, filename)
            content = text.encode("utf-8")
    if len(content) != data["bytes"] or not hmac.compare_digest(hashlib.sha256(content).hexdigest(), data["sha256"]):
        raise ValueError("The file changed since this conversation. Review the newer version.")
    return filename, content
