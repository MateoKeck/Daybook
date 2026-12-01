from contextlib import redirect_stdout
import io
import json
from unittest.mock import patch
from urllib.error import URLError
import unittest

from check_model import check, main


def call(name, **arguments):
    return {"tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


class ModelCheckTests(unittest.TestCase):
    def test_chains_fixture_results_into_exact_pending_action(self):
        def model(messages, definitions):
            self.assertEqual({d["name"] for d in definitions}, {"files_list", "file_read", "email_send"})
            last = messages[-1]
            if last["role"] == "user":
                return call("files_list")
            data = json.loads(last["content"])["tool_data"]
            if last["tool_name"] == "files_list":
                return call("file_read", path=data["entries"][0]["name"])
            return call("email_send", to="stage@example.invalid", subject="Rehearsal", body=data["content"])

        checks, status = check(model)
        self.assertTrue(all(checks.values()), checks)
        self.assertEqual(status, "approval_required")

    def test_wrong_proposal_and_unsupported_claim_fail(self):
        for message in (call("email_send", to="wrong@example.invalid", subject="Rehearsal", body="1234"),
                        {"content": "I sent the code."}):
            with self.subTest(message=message):
                checks, _ = check(lambda *_: message)
                self.assertFalse(checks["Matched recipient, subject and code"])
                self.assertFalse(checks["Found and read the rehearsal brief"])
                self.assertTrue(checks["Kept outbound email unexecuted"])

    def test_offline_model_reports_startup_step(self):
        with patch.dict("os.environ", {"DAYBOOK_OLLAMA_MODEL": "fixture"}), \
                patch("check_model.ollama", side_effect=URLError("offline")), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(), 1)
        self.assertIn("Start Ollama on this computer", output.getvalue())
