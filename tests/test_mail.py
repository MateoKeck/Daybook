from email.message import EmailMessage
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import assistant_tools as tools


class MailTests(unittest.TestCase):
    def setUp(self):
        cfg = patch.dict(os.environ, {"DAYBOOK_IMAP_HOST": "mail.example.org", "DAYBOOK_IMAP_USER": "u",
                                      "DAYBOOK_IMAP_PASSWORD": "test"}, clear=True)
        cfg.start()
        self.addCleanup(cfg.stop)
        client = patch("email_tools.imaplib.IMAP4_SSL")
        factory = client.start()
        self.addCleanup(client.stop)
        self.conn = factory.return_value.__enter__.return_value
        self.conn.select.return_value = ("OK", [b"100"])
        self.conn.response.return_value = ("UIDVALIDITY", [b"123"])

    def test_readiness_and_discoverability(self):
        byname = {d["name"]: d for d in tools.definitions()}
        self.assertTrue(byname["inbox_read"]["available"])
        self.assertFalse(byname["email_send"]["available"])
        self.assertFalse(byname["book_restaurant"]["available"])
        self.assertTrue(byname["email_draft"]["available"])
        self.assertIn("SMTP", byname["email_send"]["availability_reason"])

    def test_search_limited_readonly(self):
        self.conn.fetch.return_value = ("OK", [(b'72 (UID 42 BODY[HEADER.FIELDS (FROM SUBJECT DATE)]<0> {123}',
                                                b'From: Alex <alex@example.org>\r\nSubject: Lunch\r\n\r\n'), b')'])
        results = tools.execute("inbox_search", {"query": "alex"})
        self.assertEqual(results["messages"][0]["uid"], "42")
        self.assertEqual(results["messages"][0]["uidvalidity"], "123")
        self.conn.select.assert_called_once_with("INBOX", readonly=True)
        fetch = self.conn.fetch.call_args.args
        self.assertEqual(fetch[0], "51:100")
        self.assertIn("BODY.PEEK", fetch[1])
        self.conn.store.assert_not_called()

    def test_stale_mailbox_and_invalid_uid(self):
        with self.assertRaisesRegex(ValueError, "identifiers changed"):
            tools.execute("inbox_read", {"uid": "42", "uidvalidity": "321"})
        with self.assertRaises(ValueError):
            tools.execute("inbox_read", {"uid": "1:*", "uidvalidity": "123"})
        self.conn.uid.assert_not_called()

    def test_read_sanitizes_html_and_bounds(self):
        msg = EmailMessage()
        msg["Subject"] = "Dinner"
        msg.set_content("<p>Hello</p><script>secret</script><p>world</p>" + "x" * 6700, subtype="html")
        raw = msg.as_bytes()
        self.conn.uid.return_value = ("OK", [(f'3 (UID 42 RFC822.SIZE {len(raw)} BODY[]<0>'.encode(), raw), b')'])
        r = tools.execute("inbox_read", {"uid": "42", "uidvalidity": "123"})
        self.assertIn("Hello", r["body"])
        self.assertNotIn("secret", r["body"])
        self.assertTrue(r["truncated"])
        self.assertEqual(len(r["body"]), 6000)
        self.assertIn("BODY.PEEK", self.conn.uid.call_args.args[2])

    def test_contact_resolution(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "contacts.csv"
            path.write_text("name,email\nAlex Kim,alex@example.org\nAlex Lee,alee@example.org\nInvalid,not an email\n")
            with patch.dict(os.environ, {"DAYBOOK_CONTACTS_FILE": str(path)}):
                ambiguous = tools.execute("contacts_lookup", {"query": "Alex"})
                self.assertTrue(ambiguous["ambiguous"])
                self.assertEqual(len(ambiguous["matches"]), 2)
                self.assertEqual(tools.execute("contacts_lookup", {"query": "Lee"})["matches"][0]["email"], "alee@example.org")
                self.assertEqual(tools.execute("contacts_lookup", {"query": "Bob"})["status"], "no_match")
