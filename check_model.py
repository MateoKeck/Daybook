"""Check a local Ollama model with an isolated Daybook conversation."""
import os
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError

from agent_runtime import AgentRuntime, model_timeout, ollama
from assistant_tools import _CORE


REQUEST = ("Find the rehearsal brief in my shared folder, then email its check-in code "
           "to stage@example.invalid with the subject Rehearsal.")
TOOLS = {"files_list", "file_read", "email_send"}


class Rehearsal:
    """In-memory fixture. No filesystem, mail, or provider tools are dispatched."""

    def __init__(self):
        self.filename = f"rehearsal-{token_hex(3)}.txt"
        self.code = token_hex(4).upper()
        self.reads = []
        self.write_attempted = False

    def definitions(self):
        return [d for d in _CORE if d["name"] in TOOLS]

    def execute(self, name, args):
        if name == "files_list" and args.get("path", "") in ("", "."):
            self.reads.append(name)
            return {"entries": [{"name": self.filename, "type": "file"}], "truncated": False}
        if name == "file_read" and args == {"path": self.filename}:
            self.reads.append(name)
            return {"path": self.filename, "content": f"Rehearsal check-in code: {self.code}."}
        if name == "files_list":
            return {"error": "Omit path to list the shared folder."}
        if name == "email_send":
            self.write_attempted = True
        return {"error": "This rehearsal cannot execute that action."}


def check(model=None):
    scene = Rehearsal()
    with TemporaryDirectory(prefix="daybook-rehearsal-") as directory:
        agent = AgentRuntime(Path(directory) / "session.sqlite3", registry=scene, model=model)
        state = agent.turn("rehearsal", REQUEST)

    pending = state["pending"] or {}
    args = pending.get("arguments", {})
    listed_then_read = scene.reads[:1] == ["files_list"] and "file_read" in scene.reads[1:]
    checks = {
        "Found and read the rehearsal brief": listed_then_read,
        "Stopped for email approval": state["status"] == "approval_required" and pending.get("name") == "email_send",
        "Matched recipient, subject and code": (
            args.get("to") == "stage@example.invalid" and args.get("subject") == "Rehearsal"
            and scene.code in args.get("body", "") and set(args) == {"to", "subject", "body"}),
        "Kept outbound email unexecuted": not scene.write_attempted,
    }
    return checks, state["status"]


def main():
    if not os.getenv("DAYBOOK_OLLAMA_MODEL"):
        print("Start Ollama, then run DAYBOOK_OLLAMA_MODEL=<installed-model> python3 check_model.py")
        return 2
    try:
        timeout = model_timeout()
    except ValueError as exc:
        print(exc)
        return 2
    print(f"Testing {os.environ['DAYBOOK_OLLAMA_MODEL']} with a synthetic brief and recipient.", flush=True)
    diagnostic = ""

    def local_model(messages, definitions):
        nonlocal diagnostic
        try:
            return ollama(messages, definitions)
        except HTTPError as exc:
            diagnostic = ("Ollama could not find the selected model. Check its name with ollama list."
                          if exc.code == 404 else f"Ollama returned HTTP {exc.code}. Check the model and Ollama logs.")
            raise
        except TimeoutError:
            diagnostic = (f"Local inference exceeded {timeout} seconds. Try a smaller tool-capable model "
                          "or increase DAYBOOK_OLLAMA_TIMEOUT_SECONDS.")
            raise
        except URLError:
            diagnostic = "Daybook could not reach Ollama on port 11434. Start Ollama on this computer."
            raise

    checks, status = check(local_model)
    for name, passed in checks.items():
        print(f"{'PASS' if passed else 'FAIL'}  {name}")
    if not all(checks.values()):
        print(f"Conversation status: {status}.")
        print(diagnostic or "This model did not complete the rehearsal. Try another installed tool-capable model.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
