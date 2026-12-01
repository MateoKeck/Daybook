import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from agent_runtime import AgentRuntime
import server


class VoiceDeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "conversations.db"
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls = 0
        self.runtime = AgentRuntime(self.db, model=self.model)
        self.http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.http.agent = self.runtime
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.addCleanup(self.release.set)

    def model(self, messages, definitions):
        self.calls += 1
        self.entered.set()
        if not self.release.wait(timeout=5):
            raise AssertionError("The receipt did not arrive before the model finished.")
        return {"content": "Your synthetic brief is ready to read."}

    def post(self, body):
        con = http.client.HTTPConnection("127.0.0.1", self.http.server_port, timeout=3)
        try:
            con.request("POST", "/api/agent/voice", json.dumps(body),
                        headers={"Content-Type": "application/json"})
            response = con.getresponse()
            return response.status, json.loads(response.read())
        finally:
            con.close()

    def wait_for_worker(self):
        self.assertTrue(self.entered.wait(2))
        self.release.set()
        with self.runtime._lock("main", timeout=3):
            pass

    def test_lost_ack_retry_and_new_turn_while_model_busy(self):
        body = {"text": "Summarize my calendar", "request_id": "fixture-01"}
        code, first = self.post(body)
        self.assertEqual((code, first["accepted"], first["status"]), (200, True, "busy"))
        self.assertIn("saved", first["spoken"])
        self.assertTrue(self.entered.is_set())
        retry = self.post(body)[1]
        self.assertEqual((retry["duplicate"], retry["request_id"]), (True, first["request_id"]))
        self.assertFalse(self.post({"text": "Another request"})[1]["accepted"])
        self.assertEqual(self.post({**body, "text":"Reused ID, different text"})[0], 400)
        self.wait_for_worker()
        self.assertEqual(self.post(body)[1]["spoken"], "Your synthetic brief is ready to read.")
        self.assertEqual(self.calls, 1)
        self.assertEqual(len(self.runtime.get("main")["messages"]), 2)

    def test_restarted_server_recovers_only_saved_work(self):
        with patch.object(self.runtime, "_start_voice"):
            ack = self.runtime.voice("main", "Prepare a brief.")
        self.assertTrue(ack["accepted"])
        self.assertFalse(self.entered.is_set())
        self.runtime = AgentRuntime(self.db, model=self.model)
        self.runtime.recover_saved_voice()
        self.wait_for_worker()
        self.runtime.recover_saved_voice()
        repeat = self.runtime.voice("main", "Prepare a brief.")
        self.assertTrue(repeat["duplicate"])
        self.assertEqual(repeat["request_id"], ack["request_id"])
        self.assertEqual(self.calls, 1)

    def test_fast_reply_dedup_window_and_session_scope(self):
        self.release.set()
        with patch("agent_runtime.time",return_value=1000):
            first = self.runtime.voice("main", "Read the brief.")
            self.assertEqual(first["spoken"], "Your synthetic brief is ready to read.")
        with patch("agent_runtime.time",return_value=1089):
            self.assertTrue(self.runtime.voice("main", "Read the brief.")["duplicate"])
        with patch("agent_runtime.time",return_value=1091):
            self.assertFalse(self.runtime.voice("main", "Read the brief.")["duplicate"])
        self.assertFalse(self.runtime.voice("other", "Read the brief.")["duplicate"])
        self.assertEqual(self.calls, 3)

    def test_no_voice_approval_or_stale_reply(self):
        self.release.set()
        self.assertEqual(self.post({"text": "Approve", "preauthorization": {}})[0], 400)
        self.runtime.voice("main", "First", "fixture-01")
        self.runtime.turn("main", "Second")
        reply = self.runtime.voice("main", "First", "fixture-01")
        self.assertEqual(reply["status"], "previous")
        pending = self.runtime.manual("main","local_event_create", {
            "title":"Synthetic meeting", "date":"2026-12-02", "time":"10:00",
            "endTime":"11:00", "scope":"Work", "expected_version":0})
        if pending["pending"] is None:
            self.fail("Expected the local calendar tool to propose an action")
        self.assertFalse(self.runtime.voice("main","Yes, go ahead.")["accepted"])
        self.assertEqual(self.runtime.get("main")["pending"], pending["pending"])
