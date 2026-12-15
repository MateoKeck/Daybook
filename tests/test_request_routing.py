"""Measure actual Ollama request envelopes with invented tasks and no external services."""
from contextlib import closing
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from agent_runtime import AgentRuntime
import assistant_tools
import request_routing


class RoutingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        settings = patch.dict(os.environ, {"DAYBOOK_DATA_DIR":temp.name, "DAYBOOK_TIMEZONE":"UTC",
                               "DAYBOOK_OLLAMA_MODEL":"fixture-planner","DAYBOOK_OLLAMA_FAST_MODEL":"fixture-small"})
        settings.start()
        self.addCleanup(settings.stop)
        metadata = patch("first_run.ollama_metadata",return_value={"capabilities":["tools"]})
        self.metadata = metadata.start()
        self.addCleanup(metadata.stop)
        self.runtime = AgentRuntime(self.root / "agent.sqlite3")
        self.requests = []
        self.messages = []
        transport = patch("agent_runtime.build_opener", return_value=Mock(open=self.reply))
        transport.start()
        self.addCleanup(transport.stop)

    def reply(self, request, timeout):
        self.requests.append(json.loads(request.data))
        message = self.messages.pop(0)
        if isinstance(message, Exception):
            raise message
        return closing(io.BytesIO(json.dumps({"message":message}).encode()))

    def test_direct_capture_writes_one_shared_task_without_inference(self):
        result = self.runtime.turn("main","Add a work task to buy synthetic labels on 2027-02-17.")
        self.assertEqual(result["status"],"ready")
        self.assertIn("work list for 2027-02-17", result["messages"][-1]["content"])
        rows = assistant_tools.execute("tasks_list",{})["tasks"]
        self.assertEqual([(r["title"],r["scope"],r["date"]) for r in rows],
                         [("buy synthetic labels","Work","2027-02-17")])
        self.assertEqual(self.requests,[])
        for text in ("Add a task to buy labels and then email Alex","Add a task to call her on Friday",
                     "Add a task to buy milk but do not save it yet","Add a task to buy milk don’t add it yet",
                     "Add a task to buy milk. Do not save it yet.","Add a task to call Alex in eleven days",
                     "Add a task to check fixtures within twenty-six business days",
                     "Add a task to get labels at 8","Add a task to order labels on 2027-02-31",
                     "Ask Claude to add a task to buy milk"):
            self.assertIsNone(request_routing.capture(text),text)

    def test_capture_restrictions_are_distinct_from_task_content(self):
        for text in ("Remind me to never add sugar", "Remind me to say don’t save it yet",
                     "Open the memo called Expense Sheet but do not save it", "Explain task management but don't save it"):
            self.assertFalse(request_routing.defers_capture(text),text)
        for text in ("Remind me to call mom don't save it", "Please add a task to buy milk, but don't save it",
                     "Task: check synthetic labels without saving it", "Create a personal reminder to call Ana; never add this reminder"):
            self.assertTrue(request_routing.defers_capture(text),text)

    def test_spoken_capture_examples_match_browser_behavior(self):
        fixture=Path(__file__).with_name("fixtures")/"capture-phrases.json"
        for intent,phrases in json.loads(fixture.read_text()).items():
            for phrase in phrases:
                with self.subTest(phrase=phrase):
                    self.assertEqual(request_routing.defers_capture(phrase),intent=="defer")

    def test_fast_question_sends_one_read_only_schema_and_no_previous_turn(self):
        self.runtime.turn("main","Add a task to wrap the synthetic parcel")
        self.messages.extend([
            {"tool_calls":[{"function":{"name":"tasks_list","arguments":{"done":False}}}]},
            {"content":"One open task."},
            {"content":"What time works for you?"}
        ])
        self.runtime.turn("main","Which of my tasks are due tomorrow?")
        self.assertEqual([r["model"] for r in self.requests],["fixture-small"]*2)
        self.assertEqual([t["function"]["name"] for t in self.requests[0]["tools"]],["tasks_list"])
        self.assertNotIn("synthetic parcel",json.dumps(self.requests[0]))
        self.runtime.turn("main","Use my tasks and calendar to plan tomorrow.")
        self.assertEqual(self.requests[-1]["model"],"fixture-planner")
        narrow = len(json.dumps(self.requests[0]["tools"]))
        full = len(json.dumps(self.requests[-1]["tools"]))
        self.assertLess(narrow, full / 5)

    def test_missing_optional_model_falls_back_without_increasing_tool_permissions(self):
        self.messages.extend([HTTPError("http://127.0.0.1",404,"Model missing",{},None),
            {"tool_calls":[{"function":{"name":"task_create","arguments":{"date":"2027-01-01","title":"unexpected"}}}]},
            {"content":"I could not make a change."}])
        self.runtime.turn("main","Show my work tasks.")
        self.assertEqual([r["model"] for r in self.requests],["fixture-small","fixture-planner","fixture-planner"])
        self.assertTrue(all(len(r["tools"])==1 for r in self.requests))
        self.assertEqual(assistant_tools.execute("tasks_list",{})["tasks"],[])

    def test_remote_backed_small_model_never_receives_tasks(self):
        self.metadata.return_value = {"remote_model":"cloud-fixture","capabilities":["tools"]}
        self.messages.append({"content":"No pending tasks."})
        self.runtime.turn("main","What are my tasks?")
        self.assertEqual([r["model"] for r in self.requests],["fixture-planner"])
        self.assertEqual(len(self.requests[0]["tools"]),1)

    def test_explicit_assistant_keeps_its_exact_approval_and_avoids_local_planner(self):
        with patch.dict(os.environ,{"DAYBOOK_ANTHROPIC_API_KEY":"fixture","DAYBOOK_ANTHROPIC_MODEL":"named-fixture"}):
            state = self.runtime.turn("main","Ask Claude: Show my work tasks.")
        self.assertEqual(state["status"],"approval_required")
        self.assertIn("claude",state["pending"]["name"])
        self.assertEqual(self.requests,[])
