"""Local setup checks for Daybook's conversational server."""
import http.client
from importlib.util import find_spec
import json
import os
import re
import sys


def ollama_metadata(path, payload=None):
    # Match the conversational runtime's fixed loopback endpoint. Metadata checks never run a model.
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=5)
    try:
        body = json.dumps(payload) if payload is not None else None
        conn.request("POST" if body else "GET", path, body=body, headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            if response.status == 404 and payload is not None:
                raise ValueError("Model not found. Choose an installed name from ollama list.")
            raise ValueError(f"Ollama returned HTTP {response.status}. Check that Ollama is running locally.")
        raw = response.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            raise ValueError("Ollama returned too much model metadata.")
        try:
            data = json.loads(raw)
        except (UnicodeError, ValueError) as exc:
            raise ValueError("Ollama returned unreadable metadata. Check the service on port 11434.") from exc
        if not isinstance(data, dict):
            raise ValueError("Ollama returned an unexpected metadata format.")
        return data
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError("Open Ollama on your Mac, or start ollama serve, and try again.") from exc
    finally:
        conn.close()


def select_model(configured, interactive):
    if configured:
        name = configured
    else:
        models = ollama_metadata("/api/tags").get("models")
        if not isinstance(models, list):
            raise ValueError("Ollama did not return its list of installed models.")
        names = sorted({m["name"] for m in models if isinstance(m, dict)
                        and isinstance(m.get("name"), str) and m["name"].strip() and m["name"].isprintable()})
        if not names:
            raise ValueError("Install a tool-capable model first, for example with ollama pull qwen3:4b-instruct.")
        if len(names) == 1:
            name = names[0]
        else:
            print("Installed Ollama models")
            for index, option in enumerate(names, 1):
                print(f"  {index}. {option}")
            if not interactive:
                raise ValueError("Choose one of the installed models with --model NAME.")
            try:
                choice = input("Select a model number: ").strip()
            except EOFError as exc:
                raise ValueError("Use --model NAME to select a model without a prompt.") from exc
            if choice not in {str(i) for i in range(1, len(names) + 1)}:
                raise ValueError("Choose a listed model number or run again with --model NAME.")
            name = names[int(choice) - 1]
    if not name.strip() or not name.isprintable():
        raise ValueError("Choose a printable model name from ollama list.")
    info = ollama_metadata("/api/show", {"model": name})
    if info.get("remote_model") or info.get("remote_host"):
        raise ValueError("This model uses remote inference. Choose an installed local model for setup.")
    capabilities = info.get("capabilities")
    if not isinstance(capabilities, list) or "tools" not in capabilities:
        raise ValueError("Ollama did not report tool support for this model. Choose a tool-capable model.")
    return name


def phone_hostname(host):
    labels = host.split(".")
    return (len(host) <= 253 and len(labels) > 1 and
            all(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) for label in labels))


def report_connections():
    from assistant_tools import definitions
    print("\nOptional connections (local configuration)")
    try:
        catalog = {item["name"]: item for item in definitions()}
    except (ValueError, TypeError, AttributeError, OSError):
        print("  Could not read adapter settings. Check the connection guides in README.md.")
    else:
        calendar = catalog["calendar_events"]
        calendars = calendar["parameters"]["properties"]["calendar"]["enum"] if calendar["available"] else []
        for key, label, package in (("google", "Google Calendar", "google_auth_oauthlib"),
                                    ("apple", "Apple iCloud Calendar", "caldav")):
            state = "not configured"
            if key in calendars:
                state = "configured" if find_spec(package) else "settings found; install requirements.txt"
            print(f"  {label}: {state} (CALENDARS.md)")
        for key, label, guide in (("files_list", "Shared files", "TOOLS.md"), ("inbox_read", "Inbox", "TOOLS.md"),
                                  ("email_send", "SMTP delivery", "TOOLS.md"), ("mac_mail_send", "Apple Mail", "MAC.md"),
                                  ("book_restaurant", "Restaurant booking provider", "RESERVATIONS.md"),
                                  ("home_read_state", "Home Assistant", "HOME.md"),
                                  ("ask_claude", "Claude API", "ASSISTANTS.md"), ("ask_openai", "OpenAI API", "ASSISTANTS.md")):
            state = "configured" if catalog.get(key, {}).get("available") else "not configured"
            print(f"  {label}: {state} ({guide})")

    host = os.getenv("DAYBOOK_PUBLIC_HOST", "")
    owner = os.getenv("DAYBOOK_TAILSCALE_LOGIN", "")
    if not host and not owner:
        print("  Phone: local computer only. Follow PHONE.md for private access.")
    elif not owner.strip() or not phone_hostname(host):
        print("  Phone: check DAYBOOK_PUBLIC_HOST (hostname only) and DAYBOOK_TAILSCALE_LOGIN in PHONE.md.")
    else:
        print(f"  Phone: open https://{host} on your connected phone to verify the private route.")
        print(f"  Siri shortcut URL: https://{host}/api/agent/voice (WATCH.md)")


def setup(*, check_only=False):
    try:
        model = select_model(os.getenv("DAYBOOK_OLLAMA_MODEL"), not check_only and sys.stdin.isatty())
    except ValueError as exc:
        model = None
        print(f"Conversation setup: {exc}")
    else:
        print(f"Conversation model: {model} (Ollama reports tool support)")
        small = os.getenv("DAYBOOK_OLLAMA_FAST_MODEL", "").strip()
        if small and small != model:
            try:
                select_model(small, interactive=False)
            except ValueError as exc:
                print(f"Task questions will use the conversation model. {exc}")
            else:
                print(f"Read-only task questions: {small} (local, tool-capable)")
    report_connections()
    return model
