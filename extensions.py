"""Operator-defined HTTPS app tools. The dispatcher owns approval collection."""
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


MAX_CONFIG = 65536
MAX_BODY = 32768
TYPES = {"boolean": (bool,), "integer": (int,), "number": (int, float), "string": (str,)}


class Invalid(ValueError):
    pass


def _name(value, pattern):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise Invalid("Invalid name in extension configuration.")
    return value


def _text(value, maxlen):
    if not isinstance(value, str) or not value.strip() or len(value) > maxlen or any(ord(c) < 32 for c in value):
        raise Invalid("Invalid text in extension configuration.")
    return value


def _endpoint(value):
    value = _text(value, 500)
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
        or parsed.password is not None or parsed.query or parsed.fragment or not value.isascii()
        or any(c in value for c in " \\?#") or parsed.port == 0):
        raise Invalid("Use a fixed HTTPS endpoint without credentials, query, or fragment.")
    return value


def _parse(entry):
    if not isinstance(entry, dict) or set(entry) - {"name", "description", "endpoint", "token_env", "parameters"}:
        raise Invalid("Unknown app tool settings.")
    name = _name(entry.get("name"), r"app_[a-z][a-z0-9_]{0,47}")
    url = _endpoint(entry.get("endpoint"))
    desc = _text(entry.get("description"), 450)
    token = _name(entry["token_env"], r"[A-Z][A-Z0-9_]{0,100}") if "token_env" in entry else None
    spec = entry.get("parameters")
    if not isinstance(spec, dict) or spec.get("type") != "object" or set(spec) - {"type","properties","required","additionalProperties"}:
        raise Invalid("App parameters must use an object schema.")
    props = spec.get("properties")
    if not isinstance(props, dict) or len(props) > 15 or "destination" in props or spec.get("additionalProperties", False) is not False:
        raise Invalid("Declare up to 15 fixed parameters. The destination field belongs to Daybook.")
    fields = {}
    for key, field in props.items():
        _name(key, r"[a-z][a-z0-9_]{0,47}")
        if not isinstance(field, dict) or set(field) - {"type","description","enum"}:
            raise Invalid("Unsupported scalar parameter schema.")
        kind = field.get("type")
        if not isinstance(kind, str) or kind not in TYPES:
            raise Invalid("Use string, integer, number, or boolean parameters.")
        if "description" in field:
            _text(field["description"], 250)
        if "enum" in field:
            options = field["enum"]
            if not isinstance(options,list) or not 1 <= len(options) <= 30:
                raise Invalid("Invalid enumeration.")
            for val in options:
                _scalar(kind,val)
        fields[key] = dict(field)
    required = spec.get("required", [])
    if not isinstance(required,list) or not all(isinstance(v,str) and v in fields for v in required) or len(required) != len(set(required)):
        raise Invalid("Every required parameter must be declared once.")
    # Include a fixed, visible destination in approval arguments. Changing the endpoint
    # invalidates a pending call even if its tool name remains the same.
    fields["destination"] = {"type":"string", "enum":[url], "description":"Approved destination. Copy the fixed URL."}
    definition = {"name":name, "description":f"{desc} Destination: {url}", "requires_approval":True,
                  "parameters":{"type":"object","properties":fields,"required":[*required,"destination"],"additionalProperties":False}}
    return definition, url, token


def _scalar(kind, value):
    if type(value) not in TYPES[kind] or (type(value) is float and not math.isfinite(value)):
        raise Invalid("An app tool argument has the wrong type.")
    if type(value) is str and (len(value) > 8192 or "\x00" in value):
        raise Invalid("Invalid app tool argument.")
    if type(value) is int and abs(value) > 2**53 - 1:
        raise Invalid("Integer outside the supported JSON range.")


def _load():
    name = os.getenv("DAYBOOK_EXTENSIONS_FILE")
    if not name:
        return {}
    path = Path(name).expanduser()
    if not path.is_absolute():
        raise Invalid("Use an absolute path for DAYBOOK_EXTENSIONS_FILE.")
    path = path.resolve(strict=True)
    excluded = [Path(__file__).resolve().parent]
    if os.getenv("DAYBOOK_FILES_DIR"):
        excluded.append(Path(os.environ["DAYBOOK_FILES_DIR"]).expanduser().resolve())
    if not path.is_file() or any(path.is_relative_to(folder) for folder in excluded):
        raise Invalid("Keep extension configuration outside the source tree and assistant-writable directory.")
    with path.open("rb") as stream:
        raw = stream.read(MAX_CONFIG+1)
    if len(raw) > MAX_CONFIG:
        raise Invalid("App tool configuration is too large.")
    entries = json.loads(raw)
    if not isinstance(entries,list) or len(entries) > 20:
        raise Invalid("Declare up to 20 app tools in a JSON array.")
    result = {}
    for entry in entries:
        definition, url, token = _parse(entry)
        key = definition["name"]
        if key in result:
            raise Invalid("Each app tool must have a unique name.")
        result[key] = (definition, url, token)
    return result


def definitions():
    result = []
    for definition, _, token in _load().values():
        if token and not re.fullmatch(r"[!-~]{1,4096}", os.getenv(token, "")):
            definition.update(available=False, availability_reason="Set this app's bearer credential on the Mac running Daybook.")
        result.append(definition)
    return result


def prompt_agent_name(tool):
    name = tool.get("name", "")
    fields = tool.get("parameters", {}).get("properties", {})
    if (re.fullmatch(r"app_[a-z][a-z0-9]*(?:_[a-z0-9]+)*", name)
            and set(fields) == {"prompt", "destination"} and fields["prompt"].get("type") == "string"
            and fields["destination"].get("enum")):
        return name[4:].replace("_", " ")
    return None


def registered_agents():
    try:
        return sorted(label for tool in definitions() if (label := prompt_agent_name(tool)))
    except (ValueError, OSError):
        return []


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _post(req):
    with build_opener(ProxyHandler({}), _NoRedirect()).open(req, timeout=10) as response:
        raw = response.read(MAX_BODY+1)
    if len(raw) > MAX_BODY:
        raise Invalid("App tool response is too large.")
    if not raw:
        return {"status":"accepted","message":"The destination accepted the request without a response body."}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise Invalid("Expected a JSON object from the app.")
    return data


def execute(name, args):
    tool = _load().get(name)
    if tool is None:
        raise Invalid("Unknown app tool.")
    definition, url, token = tool
    schema = definition["parameters"]
    fields = schema["properties"]
    if not isinstance(args,dict) or set(args)-fields.keys() or set(schema["required"])-args.keys():
        raise Invalid("Check the app tool's required and declared parameters.")
    for key, value in args.items():
        field = fields[key]
        _scalar(field["type"], value)
        if "enum" in field and value not in field["enum"]:
            raise Invalid("App argument differs from its declared choices or fixed destination.")
    body = json.dumps({k:v for k,v in args.items() if k != "destination"},allow_nan=False).encode()
    if len(body) > MAX_BODY:
        raise Invalid("App tool payload is too large.")
    headers = {"Content-Type":"application/json","Accept":"application/json"}
    if token:
        secret = os.getenv(token, "")
        if not re.fullmatch(r"[!-~]{1,4096}", secret):
            raise Invalid("App credential missing or invalid.")
        headers["Authorization"] = "Bearer " + secret
    req = Request(url, data=body, headers=headers, method="POST")
    try:
        return _post(req)
    except (ValueError, OSError):
        # Includes lost confirmations. The trusted dispatcher stops and avoids replay.
        return {"status":"uncertain","message":"Check the app before trying this action again."}
