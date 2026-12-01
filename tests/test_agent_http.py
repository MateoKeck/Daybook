"""Exercise one compound phone request through HTTP, real files and the approval queue."""
import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from agent_runtime import AgentRuntime
import server


class AgentHTTPTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        files = self.root / "documents"
        files.mkdir()
        self.environment = patch.dict(os.environ, {"DAYBOOK_FILES_DIR": str(files),
                                                  "DAYBOOK_DATA_DIR": str(self.root)})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.file = files / "brief.txt"
        self.file.write_text("First draft")
        self.http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.http.agent = AgentRuntime(self.root / "agent.sqlite3", model=self.model)
        self.http.queue = server.ActionQueue(self.root / "actions.sqlite3")
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.steps = 0

    def model(self, messages, definitions):
        self.steps += 1
        if self.steps == 1:
            name, args = "file_read", {"path": "brief.txt"}
        elif self.steps == 2:
            read = json.loads(messages[-1]["content"])["tool_data"]
            name, args = "file_replace", {"path": read["path"], "expected_sha256": read["sha256"],
                                         "content": read["content"] + " with meeting notes"}
        elif self.steps == 3:
            name, args = "email_draft", {"to": "alex@example.invalid", "subject": "Brief",
                                         "body": "First draft with meeting notes"}
        else:
            return {"role": "assistant", "content": "The brief is updated and the email draft is ready."}
        return {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": name, "arguments": args}}]}

    def api(self, path, body=None, origin=None):
        con = http.client.HTTPConnection("127.0.0.1", self.http.server_port)
        self.addCleanup(con.close)
        headers = {"Content-Type": "application/json"}
        if origin:
            headers["Origin"] = origin
        con.request("GET" if body is None else "POST", path, headers=headers,
                    body=None if body is None else json.dumps(body))
        res = con.getresponse()
        return res.status, json.loads(res.read())

    def test_speech_request_resumes_after_phone_review(self):
        code, start = self.api("/api/agent/turn", {"text": "Update the brief and draft an email to Alex."})
        self.assertEqual(code, 200)
        self.assertEqual(start["pending"]["name"], "file_replace")
        self.assertIn("review", start["spoken"])
        self.assertEqual(self.file.read_text(), "First draft")
        code, phone = self.api("/api/agent?session_id=main")
        self.assertEqual(phone["pending"]["id"], start["pending"]["id"])
        payload = {"approval_id": phone["pending"]["id"], "approve": True}
        self.assertEqual(self.api("/api/agent/decide", payload, "https://other.invalid")[0], 403)
        code, finished = self.api("/api/agent/decide", payload)
        self.assertEqual((code, finished["status"]), (200, "ready"))
        self.assertIn("draft", finished["spoken"])
        self.assertEqual(self.file.read_text(), "First draft with meeting notes")
        self.api("/api/agent/decide", payload)
        self.assertEqual(self.steps, 4)

    def test_tool_picker_and_bad_inputs(self):
        self.assertIn("email_draft", {x["name"] for x in self.api("/api/agent/tools")[1]["tools"]})
        self.assertEqual(self.api("/api/agent?session_id=../other")[0], 400)
        self.assertEqual(self.api("/api/agent/manual", {"name": "unknown", "arguments": {}})[0], 400)
        self.assertEqual(self.api("/api/agent/turn", {"text": ""})[0], 400)
