"""Read selected Home Assistant entities and request explicit light changes."""
import http.client
import json
import os
import re
from urllib.parse import urlsplit

from assistant_tools import _tool, _validate

ENTITY = re.compile(r"(?:light|sensor|binary_sensor)\.[a-z0-9_]{1,100}")
MAX_BODY = 256 * 1024


def _settings():
    origin = os.getenv("DAYBOOK_HOME_URL", "").strip().rstrip("/")
    token = os.getenv("DAYBOOK_HOME_TOKEN", "")
    entities = [e.strip() for e in os.getenv("DAYBOOK_HOME_ENTITIES", "").split(",")]
    if not (origin and token and 1 <= len(entities) <= 32 and all(ENTITY.fullmatch(e) for e in entities)):
        return None
    if not re.fullmatch(r"https?://(?:[a-zA-Z0-9.-]+|\[[a-fA-F0-9:]+\])(?::[0-9]{1,5})?", origin):
        return None
    if not re.fullmatch(r"[!-~]{1,8192}", token):
        return None
    try:
        url = urlsplit(origin)
        if not url.hostname or url.port == 0:
            return None
    except ValueError:
        return None
    if url.scheme == "http" and url.hostname not in {"127.0.0.1", "::1"}:
        return None
    return origin, token, sorted(set(entities))


def configured_entities():
    settings = _settings()
    return settings[2] if settings else []


def definitions():
    return _definitions(_settings())


def _definitions(settings):
    if not settings:
        return []
    origin, _, entities = settings
    hub = {"type": "string", "enum": [origin], "description": "The configured Home Assistant origin."}
    field = {"type": "string", "enum": entities}
    tools = [_tool("home_read_state", "Read one configured light or sensor from Home Assistant.",
                   {"hub": hub, "entity": field}, ("hub", "entity"))]
    lights = [e for e in entities if e.startswith("light.")]
    if lights:
        tools.append(_tool("home_set_light", "Turn one configured Home Assistant light on or off and read its reported state.",
                           {"hub": hub, "entity": {"type": "string", "enum": lights},
                            "state": {"type": "string", "enum": ["on", "off"]}}, ("hub", "entity", "state"), True))
    return tools


def _request(origin, token, path, body=None):
    url = urlsplit(origin)
    client = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    conn = client(url.hostname, url.port, timeout=8)
    try:
        conn.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body).encode(),
                     {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            return response.status, None
        raw = response.read(MAX_BODY + 1)
        if len(raw) > MAX_BODY:
            raise ValueError("Home Assistant response is too large.")
        return response.status, json.loads(raw)
    finally:
        conn.close()


def execute(name, args):
    settings = _settings()
    if not settings:
        return {"error": "Check your Home Assistant connection settings."}
    origin, token, entities = settings
    # Pin the destination and entity to this snapshot, including during approval replay.
    if args.get("hub") != origin or args.get("entity") not in entities:
        return {"error": "The selected hub or entity has changed. Make a new request."}
    tool = next((item for item in _definitions(settings) if item["name"] == name), None)
    if not tool:
        return {"error": "Home Assistant tool unavailable."}
    _validate(tool["parameters"], args)
    entity = args["entity"]
    write = name == "home_set_light"
    try:
        if write:
            code, result = _request(origin, token, "/api/services/light/turn_" + args["state"], {"entity_id": entity})
            if code in {400, 401, 403, 404, 405, 422}:
                return {"error": f"Home Assistant rejected the light request (HTTP {code})."}
            if code != 200 or not isinstance(result, list):
                return {"status": "uncertain"}
        code, data = _request(origin, token, "/api/states/" + entity)
        if code != 200 or not isinstance(data, dict) or data.get("entity_id") != entity:
            raise ValueError("No matching entity state.")
        value = data.get("state")
        if not isinstance(value, str) or not value.isprintable() or not 0 < len(value) <= 255:
            raise ValueError("Invalid entity state.")
        if write and value != args["state"]:
            return {"status": "uncertain"}
        result = {"entity": entity, "state": value, "status": "confirmed" if write else "read"}
        attributes = data.get("attributes")
        unit = attributes.get("unit_of_measurement") if isinstance(attributes, dict) else None
        if isinstance(unit, str) and unit.isprintable() and len(unit) <= 32:
            result["unit"] = unit
        return result
    except (OSError, ValueError, http.client.HTTPException):
        return {"status": "uncertain"} if write else {"error": "Could not read this entity from Home Assistant."}


def directed_call(text, catalog):
    command = text.casefold().strip().rstrip(".!?")
    for name in ("home_set_light", "home_read_state"):
        if name not in catalog:
            continue
        fields = catalog[name]["parameters"]["properties"]
        for entity in fields["entity"]["enum"]:
            label = entity.split(".", 1)[1].replace("_", " ")
            for target in (entity, label, "the " + label):
                args = {"hub": fields["hub"]["enum"][0], "entity": entity}
                if name == "home_set_light":
                    for state in ("on", "off"):
                        if command in (f"turn {state} {target}", f"turn {target} {state}"):
                            return {"name": name, "arguments": {**args, "state": state}}
                elif command == "check " + target:
                    # When two domains share a name, require the unambiguous full ID.
                    if target != entity and sum(e.split(".", 1)[1] == entity.split(".", 1)[1]
                                                for e in fields["entity"]["enum"]) > 1:
                        return None
                    return {"name": name, "arguments": args}
    return None
