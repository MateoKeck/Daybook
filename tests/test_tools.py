import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from assistant_tools import definitions, execute


class AssistantToolsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.dir = self.root / "files"
        self.dir.mkdir()
        cfg = patch.dict(os.environ, {"DAYBOOK_FILES_DIR": str(self.dir),
                                      "DAYBOOK_DATA_DIR": str(self.root / "state")}, clear=True)
        cfg.start()
        self.addCleanup(cfg.stop)

    def test_approval_classification(self):
        actions = {t["name"]: t["requires_approval"] for t in definitions()}
        for name in ("file_create", "file_replace", "email_send", "calendar_create", "calendar_delete", "calendar_update"):
            self.assertTrue(actions[name], name)
        self.assertFalse(actions["task_create"])
        self.assertFalse(actions["email_draft"])

    def test_paths_and_versions(self):
        (self.dir / "notes").mkdir()
        path = "notes/list.txt"
        receipt = execute("file_create", {"path": path, "content": "today"})
        self.assertEqual(receipt["sha256"], hashlib.sha256(b"today").hexdigest())
        with self.assertRaises(FileExistsError):
            execute("file_create", {"path": path, "content": "collision"})
        with self.assertRaises(ValueError):
            execute("file_replace", {"path": path, "content": "new", "expected_sha256": "0" * 64})
        self.assertEqual(execute("file_read", {"path": path})["content"], "today")
        execute("file_replace", {"path": path, "content": "new", "expected_sha256": receipt["sha256"]})
        self.assertEqual(execute("file_read", {"path": path})["content"], "new")
        self.assertEqual(execute("files_list", {"path": "notes"})["entries"], [{"name": "list.txt", "type": "file"}])

    def test_list_shared_root_with_model_generated_paths(self):
        (self.dir / "brief.txt").write_text("Fixture")
        for args in ({}, {"path": ""}, {"path": "."}):
            with self.subTest(args=args):
                self.assertEqual(execute("files_list", args)["entries"], [{"name": "brief.txt", "type": "file"}])
        for path in ("..", "/", "./..", ".hidden"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                execute("files_list", {"path": path})

    def test_reject_escape(self):
        outside = self.root / "private"
        outside.write_text("confidential")
        (self.dir / "symlink").symlink_to(outside)
        (self.dir / "nested").symlink_to(self.root)
        os.link(outside, self.dir / "hardlink")
        for path in ("../private", "/etc/passwd", "symlink", "hardlink", ".env", "nested/private"):
            with self.subTest(path=path), self.assertRaises((OSError, ValueError)):
                execute("file_read", {"path": path})
        self.assertEqual(execute("files_list", {})["entries"], [])

    def test_tasks(self):
        record = execute("task_create", {"title": "Buy apples", "date": "2026-12-01", "kind": "reminder", "time": "17:30"})
        self.assertEqual(execute("tasks_list", {"scope": "Personal", "done": False})["tasks"], [record["task"]])
        with self.assertRaises(ValueError):
            execute("task_create", {"title": "Incomplete", "date": "2026-12-01", "kind": "reminder"})

    def test_drafts_and_mail(self):
        msg = {"to": "sam@example.org", "subject": "Lunch", "body": "Can we meet Friday?"}
        self.assertIn("X-Unsent: 1", execute("email_draft", msg)["eml"])
        with self.assertRaises(ValueError):
            execute("email_send", msg)
        with self.assertRaises(ValueError):
            execute("email_draft", {**msg, "subject": "bad\r\nBcc: other@example.org"})
        with patch.dict(os.environ, {"DAYBOOK_SMTP_HOST": "smtp.example.org", "DAYBOOK_SMTP_FROM": "me@example.org"}), patch("assistant_tools.smtplib.SMTP") as smtp:
            smtp.return_value.send_message.return_value = {}
            self.assertEqual(execute("email_send", msg)["status"], "accepted_by_smtp")
            smtp.return_value.starttls.assert_called_once()
            smtp.return_value.send_message.assert_called_once()

    def test_calendar_bounds_and_types(self):
        with self.assertRaises(ValueError):
            execute("calendar_events", {"calendar": "google", "start": "2026-01-01", "end": "2026-12-31"})
        with patch("assistant_tools.calendar_api.list_events", return_value=[]) as adapter:
            self.assertEqual(execute("calendar_events", {"calendar": "google", "start": "2026-12-01", "end": "2026-12-02"}), {"events": []})
            adapter.assert_called_once()
        with self.assertRaises(ValueError):
            execute("tasks_list", {"done": "false"})
        with self.assertRaises(ValueError):
            execute("task_create", {"title": "Bad date", "date": "2026-02-31"})
