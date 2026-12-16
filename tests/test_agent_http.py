"""Exercise one compound phone request through HTTP, real files and the approval queue."""
import http.client
import json
import os
from pathlib import Path
from time import monotonic, sleep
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
                                                  "DAYBOOK_WHOOP_ACCESS_TOKEN": "",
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

    def test_share_api_retries_busy_capture_and_private_details(self):
        import followthrough
        body = {"instruction":"Summarize the example.","text":"Synthetic concert at six.","request_id":"http-share-fixture"}
        self.assertEqual(self.api("/api/agent/share",body,"https://unrelated.invalid")[0],403)
        status,receipt=self.api("/api/agent/share",body)
        self.assertEqual((status,receipt["accepted"]),(200,True))
        self.assertTrue(self.api("/api/agent/share",body)[1]["duplicate"])
        self.assertEqual(self.api("/api/agent/share",dict(body,text="Different selection"))[0],400)
        self.assertEqual(self.api("/api/agent/share",dict(body,preauthorization={}))[0],400)
        url="/api/agent/item?id="+receipt["id"]
        self.assertEqual(self.api(url)[1]["source"]["text"],body["text"])
        self.assertEqual(self.api(url+"&session_id=other")[0],404)
        with patch.dict(os.environ,{"DAYBOOK_OLLAMA_MODEL":""}):
            followthrough.tick(self.http.agent)
        _,view=self.api("/api/agent")
        item=view["follow_items"][0]
        self.assertEqual(item["status"],"attention")
        self.assertEqual(self.api("/api/agent/follow",{"action":"close","id":item["id"],"revision":item["revision"]})[1]["follow_items"],[])

    def test_private_fitness_totals_use_existing_origin_and_identity_checks(self):
        body={"day":"2025-01-18","exercise_minutes":31}
        self.assertEqual(self.api("/api/fitness/apple",body,"https://different.invalid")[0],403)
        self.assertEqual(self.api("/api/fitness/apple",dict(body,raw="unneeded data"))[0],400)
        self.assertEqual(self.api("/api/fitness/apple",body)[1]["saved"],True)
        self.assertIn("31 exercise minutes",self.api("/api/fitness/brief")[1]["spoken"])
        self.assertEqual(self.api("/api/agent")[1]["messages"],[])

    def test_watch_dictation_reviews_and_runs_one_registered_mac_shortcut(self):
        config=self.root/"allowed-shortcuts.json"
        config.write_text(json.dumps([{"id":"meeting","name":"Meeting Setup","effect":"Opens Calendar","revision":"1"}]))
        config.chmod(0o600)
        def say(text):
            code,result=self.api("/api/agent/voice",{"text":text})
            self.assertEqual(code,200)
            return result
        with patch.dict(os.environ,{"DAYBOOK_MAC_SHORTCUTS_FILE":str(config)}), \
                patch("mac_tools._ready",return_value=True),patch("mac_tools.subprocess.run") as runner:
            runner.return_value.returncode=0
            self.assertTrue(say("Run my Meeting Setup on my Mac mini")["accepted"])
            deadline=monotonic()+4
            while self.api("/api/agent")[1]["status"]=="busy" and monotonic()<deadline:
                sleep(.02)
            runner.assert_not_called()
            self.assertIn("Opens Calendar",say("Review pending action")["spoken"])
            digits=self.http.agent._load("main")["spoken_review"]["code"]
            self.assertTrue(say("Confirm Daybook "+digits)["accepted"])
            self.assertEqual(runner.call_args.args[0],["/usr/bin/shortcuts","run","Meeting Setup"])
            self.assertFalse(say("Confirm Daybook "+digits)["accepted"])
            self.assertEqual(runner.call_count,1)
            self.assertEqual(self.steps,0)

    def test_deferred_capture_from_phone_and_voice_never_calls_a_write_capable_model(self):
        before=self.api("/api/workspace")[1]["state"]
        turn="Remind me to call the fixture office but don’t save it yet"
        status,view=self.api("/api/agent/turn",{"session_id":"main","text":turn})
        self.assertEqual((status,view["status"],view["pending"]),(200,"ready",None))
        self.assertIn("unsaved",view["messages"][-1]["content"])
        voice="Please create a work task to read the fixture notes do not add this task"
        _,speech=self.api("/api/agent/voice",{"session_id":"main","text":voice,"request_id":"deferred-fixture"})
        self.assertIn("unsaved",speech["spoken"])
        self.assertTrue(self.api("/api/agent/voice",{"text":voice,"request_id":"deferred-fixture"})[1]["duplicate"])
        self.assertEqual(self.api("/api/workspace")[1]["state"],before)
        self.assertEqual(self.steps,0)

    def test_retried_phone_capture_writes_one_task_and_uses_no_model(self):
        body = {"session_id":"main","request_id":"fixture-task-labels",
                "text":"Add a work task to buy test labels tomorrow"}
        status, receipt = self.api("/api/agent/voice",body)
        self.assertEqual((status,receipt["accepted"]), (200,True))
        deadline = monotonic() + 4
        while monotonic() < deadline:
            _, view = self.api("/api/agent?session_id=main")
            if view["status"] != "busy":
                break
            sleep(0.02)
        self.assertEqual(view["status"], "ready")
        self.assertIn("work list",view["messages"][-1]["content"])
        self.assertTrue(self.api("/api/agent/voice",body)[1]["duplicate"])
        _, workspace = self.api("/api/workspace")
        self.assertEqual([t["title"] for t in workspace["state"]["tasks"]],["buy test labels"])
        self.assertEqual(self.steps,0)

    def test_siri_to_phone_assistant_handoff_without_model(self):
        body = {"session_id": "main", "request_id": "synthetic-muse", "text": "Ask Muse to compare two menus"}
        code, first = self.api("/api/agent/voice", body)
        self.assertEqual((code, first["accepted"]), (200, True))
        self.assertTrue(self.api("/api/agent/voice", body)[1]["duplicate"])
        deadline = monotonic() + 5
        status, view = self.api("/api/agent?session_id=main")
        while status == 200 and view["status"] == "busy" and monotonic() < deadline:
            sleep(0.02)
            status, view = self.api("/api/agent?session_id=main")
        self.assertEqual((status, view["status"], len(view["messages"])), (200, "ready", 2))
        self.assertEqual(view["messages"][-1]["assistant_handoffs"],
                         [{"assistant": "Muse", "prompt": "compare two menus"}])
        self.assertEqual(self.steps, 0)

    def test_home_and_shopping_share_private_phone_status_and_voice_history(self):
        with patch.dict(os.environ, {"DAYBOOK_HOME_URL": "https://home.example.invalid",
                                    "DAYBOOK_HOME_TOKEN": "synthetic-secret", "DAYBOOK_OLLAMA_MODEL": "",
                                    "DAYBOOK_HOME_ENTITIES": "light.reading_lamp"}):
            _, status = self.api("/api/status")
            self.assertEqual(status["home_entities"], ["light.reading_lamp"])
            self.assertNotIn("synthetic-secret", json.dumps(status))
            body = {"text": "Find two notebooks on Amazon", "session_id": "main", "request_id": "fixture-notebooks"}
            code, receipt = self.api("/api/agent/voice", body)
            self.assertEqual((code, receipt["accepted"]), (200, True))
            self.assertTrue(self.api("/api/agent/voice", body)[1]["duplicate"])
            deadline = monotonic() + 5
            _, view = self.api("/api/agent?session_id=main")
            while view["status"] == "busy" and monotonic() < deadline:
                sleep(0.02)
                _, view = self.api("/api/agent?session_id=main")
            self.assertEqual(view["messages"][-1]["amazon_searches"], ["two notebooks"])
            self.assertEqual(len(view["messages"]), 2)
            self.assertEqual(self.steps, 0)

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

    def test_spoken_event_review_uses_same_http_conversation_and_workspace(self):
        args = {"title": "Rehearsal", "scope": "Work", "date": "2026-12-03", "time": "10:00",
                "endTime": "11:00", "expected_version": 0}
        def event_model(messages, tools):
            if messages[-1]["role"] == "tool":
                return {"content": "The rehearsal is on your calendar."}
            return {"tool_calls": [{"function": {"name": "local_event_create", "arguments": args}}]}
        self.http.agent.model = event_model
        def say(text):
            code, reply = self.api("/api/agent/voice", {"text": text, "session_id": "main"})
            self.assertEqual(code, 200)
            return reply
        self.assertEqual(say("Schedule rehearsal on Thursday from ten to eleven.")["status"], "approval_required")
        self.assertFalse(say("Yes")["accepted"])
        review = say("Review pending action")["spoken"]
        for detail in ("Work", "Rehearsal", "Thursday, December 03, 2026", "10:00 AM to 11:00 AM"):
            self.assertIn(detail, review)
        self.assertEqual(self.api("/api/workspace")[1]["version"], 0)
        confirm = review.split("To approve, say ")[1].split(".")[0]
        self.assertEqual(self.api("/api/agent/voice", {"text": confirm}, "https://other.invalid")[0], 403)
        self.assertTrue(say(confirm)["accepted"])
        self.assertFalse(say(confirm)["accepted"])
        events = self.api("/api/workspace")[1]["state"]["events"]
        self.assertEqual([e["title"] for e in events], ["Rehearsal"])
        self.assertIn("rehearsal", say("Daybook update")["spoken"])

    def test_voice_decision_is_recalled_from_phone_after_exact_spoken_approval(self):
        args = {"topic":"Travel", "choice":"Take the train", "reason":"The station is closer"}
        def model(messages, tools):
            if messages[-1]["role"] == "tool":
                return {"content":"Saved your decision about travel."}
            return {"tool_calls":[{"function":{"name":"save_decision","arguments":args}}]}
        self.http.agent.model = model
        def say(text):
            status, receipt = self.api("/api/agent/voice", {"text":text})
            self.assertEqual(status, 200)
            return receipt
        request = say("Remember this decision about travel. I chose the train because the station is closer.")
        self.assertEqual(request["status"], "approval_required")
        review = say("Review pending action")["spoken"]
        for detail in args.values():
            self.assertIn(detail, review)
        confirm = review.split("To approve, say ")[1].split(".")[0]
        self.assertTrue(say(confirm)["accepted"])
        self.assertFalse(say(confirm)["accepted"])
        self.http.agent = AgentRuntime(self.root / "agent.sqlite3")
        code, view = self.api("/api/agent/turn", {"text":"What did I decide about travel?"})
        self.assertEqual((code, view["status"]), (200, "ready"))
        self.assertIn("The station is closer", view["messages"][-1]["content"])

    def test_tool_picker_and_bad_inputs(self):
        self.assertIn("email_draft", {x["name"] for x in self.api("/api/agent/tools")[1]["tools"]})
        self.assertEqual(self.api("/api/agent?session_id=../other")[0], 400)
        self.assertEqual(self.api("/api/agent/manual", {"name": "unknown", "arguments": {}})[0], 400)
        self.assertEqual(self.api("/api/agent/turn", {"text": ""})[0], 400)
