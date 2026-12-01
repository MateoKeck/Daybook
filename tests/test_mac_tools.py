import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import mac_tools as mac


class MacAutomationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name) / "shortcuts.json"
        self.record = {"id": "add_reminder", "name": "Daybook Add Reminder",
                       "effect": "Adds the supplied text to my Personal reminders list.", "revision": "1"}
        self.write_config()
        self.enter(patch.dict(os.environ, {"DAYBOOK_MAC_MAIL": "1",
                                           "DAYBOOK_MAC_SHORTCUTS_FILE": str(self.config)}, clear=True))
        self.enter(patch.object(mac, "_ready", return_value=True))
        self.command = self.enter(patch.object(mac.subprocess, "run"))
        self.command.return_value.returncode = 0
        self.mail = {"to": "alex@example.org", "subject": 'A "quoted" subject',
                     "body": 'Hello\nend tell\ndo shell script "never run this"'}
        self.tool = "mac_shortcut_add_reminder"

    def enter(self, context):
        result = context.start()
        self.addCleanup(context.stop)
        return result

    def write_config(self):
        self.config.write_text(json.dumps([self.record]), encoding="utf-8")
        self.config.chmod(0o600)

    def proposal(self):
        definition = next(t for t in mac.definitions() if t["name"] == self.tool)
        return {key: spec["enum"][0] for key, spec in definition["parameters"]["properties"].items() if "enum" in spec}

    def test_mail_goes_through_fixed_script_and_preserves_exact_body(self):
        self.assertTrue(all(t["requires_approval"] for t in mac.definitions()))
        result = mac.execute("mac_mail_send", self.mail)
        self.assertEqual(result["status"], "submitted_to_mail")
        argv = self.command.call_args.args[0]
        self.assertEqual(argv, ["/usr/bin/osascript", "-", self.mail["to"], self.mail["subject"], self.mail["body"]])
        self.assertEqual(self.command.call_args.kwargs["input"].decode(), mac.MAIL_SCRIPT)
        self.assertNotIn(self.mail["body"], mac.MAIL_SCRIPT)
        self.assertFalse(self.command.call_args.kwargs["shell"])

    def test_mail_rejects_extra_headers_or_recipients(self):
        for address in ["a@example.org,b@example.org", "a@example.org\nBcc: x@y.org", "x", "Foo <a@example.org>", "broken>"]:
            with self.subTest(address=address):
                self.assertEqual(mac.execute(mac.MAC_MAIL, {**self.mail, "to": address})["status"], "failed")
        self.assertEqual(mac.execute(mac.MAC_MAIL, {**self.mail, "bcc": "x@y.org"})["status"], "failed")
        self.command.assert_not_called()

    def test_mail_opt_in_and_platform(self):
        os.environ.pop("DAYBOOK_MAC_MAIL")
        self.assertFalse(mac.definitions()[0]["available"])
        self.assertEqual(mac.execute(mac.MAC_MAIL, self.mail)["status"], "unavailable")
        with patch.object(mac, "_ready", return_value=False):
            self.assertEqual(len(mac.definitions()), 1)
        self.command.assert_not_called()

    def test_shortcut_uses_configured_name_and_text_on_stdin(self):
        args = self.proposal()
        text = "Add groceries; --output-path hostile"
        result = mac.execute(self.tool, {**args, "input": text})
        self.assertEqual(result["status"], "shortcut_finished")
        self.assertEqual(self.command.call_args.args[0], ["/usr/bin/shortcuts", "run", self.record["name"], "--input-path", "-"])
        self.assertEqual(self.command.call_args.kwargs["input"], text.encode())
        self.assertFalse(self.command.call_args.kwargs["shell"])

    def test_changed_shortcut_cannot_use_pending_approval(self):
        args = self.proposal()
        for key, value in [("revision", "2"), ("name", "Different shortcut"), ("effect", "Sends all entries")]:
            with self.subTest(key=key):
                original = self.record[key]
                self.record[key] = value
                self.write_config()
                self.assertEqual(mac.execute(self.tool, args)["status"], "failed")
                self.record[key] = original
        self.command.assert_not_called()

    def test_reject_arbitrary_shortcut_or_editable_config(self):
        args = self.proposal()
        for altered in [{**args, "shortcut": "Other"}, {**args, "command": "/bin/sh"}, {"input": "x"}]:
            self.assertEqual(mac.execute(self.tool, altered)["status"], "failed")
        self.assertEqual(mac.execute("mac_shortcut_unlisted", args)["status"], "failed")
        os.environ["DAYBOOK_FILES_DIR"] = str(self.config.parent)
        self.assertEqual(mac.execute(self.tool, args)["status"], "failed")
        self.assertEqual(len(mac.definitions()), 1)
        self.command.assert_not_called()

    def test_timeout_and_nonzero_are_uncertain_and_never_retried(self):
        self.command.side_effect = subprocess.TimeoutExpired("mock", 45)
        self.assertEqual(mac.execute(mac.MAC_MAIL, self.mail)["status"], "uncertain")
        self.command.side_effect = None
        self.command.return_value.returncode = 1
        self.assertEqual(mac.execute(self.tool, self.proposal())["status"], "uncertain")
        self.assertEqual(self.command.call_count, 2)


if __name__ == "__main__":
    unittest.main()
