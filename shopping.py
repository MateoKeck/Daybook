"""Prepare a local product search for checkout on Amazon US."""
import re

from assistant_tools import _tool, _validate

NAME = "prepare_amazon_search"
FIELD = {"type": "string", "minLength": 1, "maxLength": 300, "description": "Item with quantity and shopping preferences."}


def definitions():
    return [_tool(NAME, "Prepare an Amazon US search card. The user chooses the item and completes checkout on Amazon.",
                  {"query": FIELD}, ("query",))]


def execute(name, args):
    if name != NAME:
        raise ValueError("Unknown shopping tool.")
    _validate(definitions()[0]["parameters"], args)
    query = args["query"].strip()
    if not query.isprintable():
        raise ValueError("Enter a single-line item description.")
    return {"status": "handoff", "query": query}


def directed_query(text):
    match = re.fullmatch(r"(?:search amazon for (.+)|(?:find|buy|order) (.+?) (?:on|from) amazon)[.!?]?",
                         text.strip(), re.I)
    compound = re.search(r"\bthen\b|[;\n]|\band\s+(?:(?:also|please)\s+)*(?:check|tell|read|turn|switch|"
                         r"set|ask|send|email|text|remind|schedule|book|open|add|find|search|buy|order|show|look)\b",
                         text, re.I)
    if not match or compound:
        return None
    query = (match[1] or match[2]).strip().rstrip(".!?").strip()
    return query if 0 < len(query) <= 300 and query.isprintable() else None
