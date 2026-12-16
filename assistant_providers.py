"""Explicit text delegation from Daybook to another assistant."""
import json
import os
import re
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from assistant_tools import _tool, _validate
from extensions import prompt_agent_name

DESTINATIONS = ("Claude", "ChatGPT", "Muse")
PROMPT = {"type": "string", "minLength": 1, "maxLength": 8000,
          "description": "The complete text the user wants to share with this assistant."}
# Operator settings are opt-in; never use unrelated SDK credentials automatically.
APIS = {
    "ask_claude": ("Claude", "ANTHROPIC", "https://api.anthropic.com/v1/messages"),
    "ask_openai": ("ChatGPT", "OPENAI", "https://api.openai.com/v1/responses"),
}
VENDOR_NAMES = {"ANTHROPIC": "Anthropic", "OPENAI": "OpenAI"}
MAX_RESPONSE = 256 * 1024
OUTPUT_TOKENS = 1024


def definitions():
    tools = [_tool("prepare_assistant_handoff", "Prepare a local request for the user's personal app. "
                   "The user copies and submits it on their phone. Use for Muse and for personal chats or projects.",
                   {"assistant": {"type": "string", "enum": list(DESTINATIONS)}, "prompt": PROMPT},
                   ("assistant", "prompt"))]
    for name, (label, vendor, _) in APIS.items():
        model = os.getenv(f"DAYBOOK_{vendor}_MODEL", "").strip()
        key = os.getenv(f"DAYBOOK_{vendor}_API_KEY", "").strip()
        if model and key:
            tools.append(_tool(name, f"Get a text reply from {label} via the {VENDOR_NAMES[vendor]} API. "
                               "Sending the reviewed prompt may incur API charges. Personal chats and projects "
                               "are accessible through an app handoff.", {"model": {"type": "string", "enum": [model]},
                               "prompt": PROMPT}, ("model", "prompt"), True))
    return tools


def directed_call(text, catalog):
    """Only direct an explicitly addressed user message; ordinary turns still use the local model."""
    if re.search(r"\band\s+(?:then\s+)?(?:ask|have)\s+(?:Claude|ChatGPT|Muse|my agent)\b", text, re.I):
        return None  # Let the planner separate independently addressed prompts.
    addressed = re.fullmatch(r"ask my agent\s+(.+)", text.strip(), re.I | re.S)
    if addressed:
        # A longer registered name can contain the word "to" or another agent's name.
        for name in sorted(catalog, key=len, reverse=True):
            label = prompt_agent_name(catalog[name])
            if not label:
                continue
            match = re.fullmatch(re.escape(label) + r"(?:\s*:\s*|\s+to\s+)(.+)", addressed[1], re.I | re.S)
            if match and match[1].strip():
                destination = catalog[name]["parameters"]["properties"]["destination"]["enum"][0]
                return {"name": name, "arguments": {"destination": destination, "prompt": match[1].strip()}}
    match = re.fullmatch(r"(ask|prepare for)\s+(Claude|ChatGPT|Muse)\b(?:\s*[:,]\s*|\s+(?:to\s+)?)(.+)",
                         text.strip(), re.I | re.S)
    if not match or "prepare_assistant_handoff" not in catalog:
        return None
    verb, recipient, prompt = match.groups()
    label = next(dest for dest in DESTINATIONS if dest.casefold() == recipient.casefold())
    prompt = prompt.strip()
    if not prompt:
        return None
    if verb.casefold() == "ask":
        for name, (provider, _, _) in APIS.items():
            if provider == label and name in catalog and catalog[name].get("available", True):
                model = catalog[name]["parameters"]["properties"]["model"]["enum"][0]
                return {"name": name, "arguments": {"model": model, "prompt": prompt}}
    return {"name": "prepare_assistant_handoff", "arguments": {"assistant": label, "prompt": prompt}}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _usage_note(name, usage):
    """Format only provider-reported token counts. Keep the answer usable without them."""
    if not isinstance(usage, dict):
        return ""
    inputs = [usage.get("input_tokens")]
    if name == "ask_claude":
        # Anthropic counts cache reads and writes separately from uncached input.
        inputs.extend(usage.get(key, 0) for key in ("cache_read_input_tokens", "cache_creation_input_tokens"))
    outputs = usage.get("output_tokens")
    if any(type(n) is not int or n < 0 or n > 2**53 - 1 for n in [*inputs, outputs]):
        return ""
    return f"Provider usage: {sum(inputs):,} input tokens, {outputs:,} output tokens."


def execute(name, args):
    definition = next((d for d in definitions() if d["name"] == name), None)
    if not definition:
        return {"error": "This assistant API is no longer configured."}
    _validate(definition["parameters"], args)
    if name == "prepare_assistant_handoff":
        return {"status": "handoff", **args}
    _, vendor, url = APIS[name]
    model, prompt = args["model"], args["prompt"]
    key = os.environ[f"DAYBOOK_{vendor}_API_KEY"].strip()
    headers = {"Content-Type": "application/json"}
    if name == "ask_claude":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        body = {"model": model, "max_tokens": OUTPUT_TOKENS, "messages": [{"role": "user", "content": prompt}]}
    else:
        headers["Authorization"] = "Bearer " + key
        body = {"model": model, "input": prompt, "max_output_tokens": OUTPUT_TOKENS, "store": False}
    req = Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with build_opener(ProxyHandler({}), _NoRedirect()).open(req, timeout=90) as response:
            raw = response.read(MAX_RESPONSE + 1)
    except HTTPError as exc:
        if exc.code in (400, 401, 403, 404, 422, 429):
            return {"error": f"{VENDOR_NAMES[vendor]} rejected this request (HTTP {exc.code}). Check the model, API access or quota."}
        return {"status": "uncertain"}
    if len(raw) > MAX_RESPONSE:
        return {"status": "uncertain"}
    data = json.loads(raw)
    if name == "ask_claude":
        blocks = [b for b in data["content"] if b.get("type") == "text"]
        incomplete = data.get("stop_reason") == "max_tokens"
    else:
        if data.get("status") not in {"completed", "incomplete"}:
            return {"status": "uncertain"}
        blocks = [b for item in data["output"] if item.get("type") == "message" and item.get("role") == "assistant"
                  for b in item.get("content", []) if b.get("type") == "output_text"]
        incomplete = data["status"] == "incomplete"
    answer = "\n".join(b["text"] for b in blocks if isinstance(b.get("text"), str)).strip()
    usage_note = _usage_note(name, data.get("usage"))
    if not answer:
        result = {"error": f"{VENDOR_NAMES[vendor]} returned no text answer. The API request may have been billed."}
    else:
        result = {"status": "answered", "provider": VENDOR_NAMES[vendor], "model": model, "answer": answer[:10000],
                  "partial": incomplete or len(answer) > 10000}
    if usage_note:
        result["usage_note"] = usage_note
    return result


def direct_reply(message):
    """Render a verbatim reply or a truthful local handoff receipt for an explicitly directed turn."""
    result = json.loads(message["content"])
    if result.get("status") == "handoff":
        return f"Your request for {result['assistant']} is ready. Open Assistant on your phone to copy it and send it in the app."
    if result.get("status") == "answered":
        ending = "\n\nPartial answer." if result["partial"] else ""
        reply = f"{result['provider']} ({result['model']}):\n{result['answer']}{ending}"
    elif result.get("status") == "declined":
        return "Kept your request in Daybook."
    else:
        reply = result.get("error", "Open Assistant to check the request.")
    return reply + ("\n\n" + result["usage_note"] if result.get("usage_note") else "")
