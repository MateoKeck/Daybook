import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from agent_runtime import AgentRuntime
from voice_review import action_details

MAIL = {"to": "fixture@example.invalid", "subject": "Rehearsal", "body": "Meet at 4 PM."}


class FixtureTools:
    def __init__(self):
        self.calls = []
        self.block = None

    def definitions(self):
        return [{"name": "email_send", "requires_approval": True, "description": "Fixture",
                 "parameters": {"type": "object", "properties": {key: {"type": "string"} for key in MAIL},
                                "required": list(MAIL), "additionalProperties": False}}]

    def execute(self, name, args):
        self.calls.append((name, args))
        if self.block:
            self.block.wait(4)
        return {"status": "accepted_by_smtp"}


class VoiceReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "fixture.sqlite"
        self.tools = FixtureTools()
        self.rt = AgentRuntime(self.db, registry=self.tools, model=lambda *_: {"content": "Fixture answer."})

    def propose(self):
        return self.rt.manual("main", "email_send", MAIL)["pending"]

    def offer(self):
        review = self.rt.voice("main", "Review pending action.")["spoken"]
        for value in ("fixture at example dot invalid", MAIL["subject"], MAIL["body"]):
            self.assertIn(value, review)
        return review.split("To approve, say ")[1].split(".")[0]

    def test_confirm_what_was_read_once_across_restart(self):
        self.propose()
        phrase = self.offer()
        self.assertEqual(self.offer(), phrase)
        self.assertEqual(self.tools.calls, [])
        self.rt = AgentRuntime(self.db, registry=self.tools, model=lambda *_: {"content": "Fixture."})
        self.assertFalse(self.rt.voice("other", phrase)["accepted"])
        self.assertTrue(self.rt.voice("main", phrase)["accepted"])
        self.assertEqual(self.tools.calls, [("email_send", MAIL)])
        self.assertFalse(self.rt.voice("main", phrase)["accepted"])
        self.assertIsNone(self.rt.get("main")["pending"])

    def test_wrong_stale_and_expired_codes_leave_exact_proposal_pending(self):
        first = self.propose()
        with patch("voice_review.time", return_value=100):
            stale = self.offer()
        with patch("voice_review.time", return_value=400):
            self.assertFalse(self.rt.voice("main", stale)["accepted"])
            renewed = self.offer()
            self.assertNotEqual(renewed, stale)
            for text in ("Confirm Daybook", "Confirm Daybook 0000", "Yes", stale, renewed + " please"):
                self.assertFalse(self.rt.voice("main", text)["accepted"])
            self.assertEqual(self.rt.get("main")["pending"], first)
            self.assertTrue(self.rt.voice("main", renewed.replace("Confirm", "Cancel"))["accepted"])
        second = self.propose()
        self.offer()
        self.assertFalse(self.rt.voice("main", renewed)["accepted"])
        self.assertEqual(self.rt.get("main")["pending"], second)
        self.assertEqual(self.tools.calls, [])

    def test_slow_decision_and_retry(self):
        self.tools.block = threading.Event()
        self.addCleanup(self.tools.block.set)
        self.propose()
        phrase = self.offer()
        receipt = self.rt.voice("main", phrase)
        self.assertEqual(receipt["status"], "processing")
        self.assertTrue(receipt["accepted"])
        self.assertFalse(self.rt.voice("main", phrase)["accepted"])
        self.tools.block.set()
        with self.rt._lock("main", timeout=3):
            pass
        self.assertEqual(len(self.tools.calls), 1)
        self.assertFalse(self.rt.voice("main", phrase)["accepted"])

    def test_update_preserves_the_conversation_and_reads_final_answer(self):
        self.rt.turn("main", "Read the fixture")
        before = self.rt.get("main")
        self.assertEqual(self.rt.voice("main", "Daybook update?")["spoken"], "Fixture answer.")
        self.assertEqual(self.rt.get("main"), before)

    def test_restaurant_handoff_reads_details_for_update_and_saved_request_retry(self):
        query = {"query": "Fixture Bistro", "city": "Test City", "date": "2030-12-12",
                 "time": "19:00", "party_size": 3}
        state = self.rt._load("main")
        user = {"role": "user", "content": "Find dinner", "voice_id": "fixture-restaurant"}
        receipt = {"role": "tool", "tool_name": "search_restaurants", "outcome": "handoff",
                   "content": json.dumps({"status": "handoff", "query": query})}
        answer = {"role": "assistant", "content": "Options are in the OpenTable app. https://fixture.invalid/"}
        state["history"] = [user, receipt, answer]
        self.rt._save(state)
        expected = self.rt.voice("main", "Daybook update")["spoken"]
        for detail in ("Fixture Bistro", "Test City", "2030-12-12", "19:00", "party of 3", "on your phone"):
            self.assertIn(detail, expected)
        self.assertNotIn("https", expected)
        self.assertEqual(self.rt.voice("main", "Find dinner", "fixture-restaurant")["spoken"], expected)
        state["history"].extend([{"role": "user", "content": "Another request"}, answer])
        self.rt._save(state)
        self.assertEqual(self.rt.voice("main", "Daybook update")["spoken"], answer["content"])
        state["history"] = [user, receipt, {"role": "tool", "tool_name": "task_list", "outcome": "read",
                                            "content": "{}"}, answer]
        self.rt._save(state)
        self.assertEqual(self.rt.voice("main", "Daybook update")["spoken"], answer["content"])

    def test_review_never_repeats_a_model_claim_as_a_pending_action(self):
        self.rt.model = lambda *_: {"content": "Waiting for confirmation of the email send operation."}
        self.rt.turn("main", "Prepare the fixture email.")
        result = self.rt.voice("main", "Review pending action.")
        self.assertEqual(result["status"], "no_proposal")
        self.assertNotIn("Confirm Daybook", result["spoken"])
        self.assertEqual(self.tools.calls, [])

    def test_complex_actions_fall_back_and_local_event_includes_full_span(self):
        for args in ({**MAIL, "attachment_path": "brief.docx"}, {**MAIL, "body": "a" * 550},
                     {**MAIL, "body": "First line\nSecond line"}):
            self.assertIsNone(action_details({"name": "email_send", "arguments": args}))
        event = {"title": "Rehearsal", "date": "2026-12-02", "allDay": True, "endDate": "2026-12-05",
                 "scope": "Work", "expected_version": 0}
        self.assertIn("Wednesday, December 02, 2026 through Friday, December 04, 2026",
                      action_details({"name": "local_event_create", "arguments": event}))
        self.assertIsNone(action_details({"name": "book_restaurant", "arguments": {}}))
