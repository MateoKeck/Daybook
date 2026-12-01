"""Exercise the full assistant approval path using a temporary folder and a simulated SMTP server."""
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from importlib.util import find_spec
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_runtime import AgentRuntime
from artifact_api import download


class AttachmentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.files = root / "shared"
        self.files.mkdir()
        env = patch.dict(os.environ, {"DAYBOOK_FILES_DIR": str(self.files),
                                     "DAYBOOK_SMTP_HOST": "smtp.example.invalid",
                                     "DAYBOOK_SMTP_FROM": "owner@example.invalid",
                                     "DAYBOOK_SMTP_TLS": "starttls"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        mock = patch("assistant_tools.smtplib.SMTP", autospec=True)
        self.smtp = mock.start()
        self.addCleanup(mock.stop)
        self.send = self.smtp.return_value.send_message
        self.send.return_value = {}
        self.db = root / "assistant.sqlite3"
        self.rt = AgentRuntime(self.db)
        self.mail = {"to": "alex@example.invalid", "subject": "Brief", "body": "Please review."}

    def create(self, tool="file_create", args=None):
        args = args or {"path": "brief.md", "content": "Synthetic meeting notes."}
        proposed = self.rt.manual("main", tool, args)
        self.rt.decide("main", proposed["pending"]["id"], True)
        path = self.files / args["path"]
        return {**self.mail, "attachment_path": args["path"], "attachment_sha256": sha256(path.read_bytes()).hexdigest()}

    def test_compound_request_approval_and_duplicate_decision(self):
        def model(messages, definitions):
            if messages[-1]["role"] == "user":
                name, args = "file_create", {"path": "brief.md", "content": "Synthetic meeting notes."}
            elif messages[-1].get("tool_name") == "file_create":
                receipt = json.loads(messages[-1]["content"])["tool_data"]
                name, args = "email_send", {**self.mail, "attachment_path": receipt["path"],
                                            "attachment_sha256": receipt["sha256"]}
            else:
                return {"content": "The mail server accepted the brief."}
            return {"content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}

        self.rt = AgentRuntime(self.db, model=model)
        first = self.rt.turn("main", "Create a brief from these notes and email it to Alex.")
        second = self.rt.decide("main", first["pending"]["id"], True)
        details = second["pending"]["arguments"]
        self.assertEqual(details["attachment_path"], "brief.md")
        self.assertEqual(details["to"], self.mail["to"])
        self.smtp.assert_not_called()
        rt = AgentRuntime(self.db, model=model)
        done = rt.decide("main", second["pending"]["id"], True)
        self.assertEqual(done["status"], "ready")
        rt.decide("main", second["pending"]["id"], True)
        self.send.assert_called_once()
        msg = self.send.call_args.args[0]
        attachment, = msg.iter_attachments()
        self.assertEqual(attachment.get_filename(), "brief.md")
        self.assertEqual(attachment.get_payload(decode=True), (self.files / "brief.md").read_bytes())
        self.assertEqual(self.send.call_args.kwargs["to_addrs"], [self.mail["to"]])

    def test_stale_between_review_and_send(self):
        args = self.create()
        pending = self.rt.manual("main", "email_send", args)["pending"]
        (self.files / "brief.md").write_text("Someone edited this.")
        done = self.rt.decide("main", pending["id"], True)
        self.assertIn("could not be verified", done["messages"][-1]["content"])
        self.smtp.assert_not_called()

    def test_unrelated_session_missing_digest_and_forged_path(self):
        args = self.create()
        for sid, data in [("other", args), ("main", {**args, "attachment_path": "../brief.md"}),
                          ("main", {k: v for k, v in args.items() if k != "attachment_sha256"})]:
            with self.subTest(sid=sid, data=data):
                result = self.rt.manual(sid, "email_draft", data)
                self.assertIn("could not be verified", result["messages"][-1]["content"])
                self.assertFalse(result["messages"][-1].get("artifacts"))
        self.smtp.assert_not_called()

    @unittest.skipUnless(find_spec("docx"), "Install office-requirements.txt")
    def test_office_draft_download_then_file_replaced(self):
        args = self.create("docx_create", {"path": "Review.docx", "title": "Team review",
                                          "paragraphs": ["Synthetic content."]})
        result = self.rt.manual("main", "email_draft", args)
        item, = result["messages"][-1]["artifacts"]
        _, data = download(self.rt, "main", item["item"])
        msg = BytesParser(policy=policy.default).parsebytes(data)
        self.assertEqual(msg["X-Unsent"], "1")
        attachment, = msg.iter_attachments()
        self.assertEqual(attachment.get_content_subtype(),
                         "vnd.openxmlformats-officedocument.wordprocessingml.document")
        path = self.files / "Review.docx"
        self.assertEqual(attachment.get_payload(decode=True), path.read_bytes())
        self.assertLess(len(result["messages"][-1]["content"]), 2000)
        path.write_bytes(b"A newer document")
        with self.assertRaises(ValueError):
            download(self.rt, "main", item["item"])
        self.smtp.assert_not_called()

    def test_decline_preserves_workspace_without_sending(self):
        pending = self.rt.manual("main", "email_send", self.create())["pending"]
        self.rt.decide("main", pending["id"], False)
        self.smtp.assert_not_called()
        self.assertTrue((self.files / "brief.md").is_file())
