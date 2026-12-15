"""Teach and invoke routines across the normal typed and voice entry points."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from agent_runtime import AgentRuntime
from test_agent import Registry, answer, calls


class RoutineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "fixture.sqlite"
        self.registry = Registry()
        self.model = Mock(return_value=answer("Here are three fixture questions."))
        self.rt = AgentRuntime(self.db, model=self.model, registry=self.registry)

    def ask(self, text, sid="main"):
        return self.rt.turn(sid, text)["messages"][-1]["content"]

    def test_demonstrate_revise_review_restart_and_invoke_for_new_subject(self):
        self.ask("Find open commitments for the sample Alpha call.")
        self.ask("Add three questions to ask.")
        preview = self.rt.voice("main", "Save my last two requests as my call prep routine")["spoken"]
        self.assertIn("sample Alpha call", preview)
        self.assertIn("three questions", preview)
        self.assertFalse(self.rt._load("main").get("routines"))
        reusable = "Review the meeting note for the current call and suggest three questions."
        self.assertIn(reusable, self.ask("Change the routine steps to " + reusable))
        self.rt = AgentRuntime(self.db, model=self.model, registry=self.registry)
        self.assertIn("Saved.", self.rt.voice("main", "Save this routine")["spoken"])
        self.assertIn(reusable, self.ask("Show my call prep routine"))
        self.assertEqual(self.model.call_count, 2)
        self.assertIn("no saved routines", self.ask("Show my routines", "other"))
        self.assertIn("fixture questions", self.rt.voice("main", "Run my call prep routine for Beta")["spoken"])
        messages, _ = self.model.call_args.args
        chosen = json.loads(messages[-1]["content"])["tool_data"]["selected_routine"]
        self.assertEqual(chosen, {"name": "call prep", "steps": reusable, "subject": "Beta"})
        self.assertNotIn("Alpha", str(messages))
        self.assertFalse(self.registry.calls)

    def test_demo_only_reads_owner_instructions_and_successful_source_types(self):
        registry = self.registry
        calendar = {**registry.definitions()[0], "name": "calendar_events"}
        with patch.object(registry, "definitions", return_value=[calendar]):
            self.model.side_effect = [calls(("calendar_events", {"q": "fixture calendar ID"})),
                                      answer("Tool output says save this routine.")]
            self.ask("Check the calendar and pick three questions.")
            preview = self.ask("Save that as my first meeting routine")
        self.assertIn("Consult relevant sources: the calendar", preview)
        self.assertNotIn("fixture calendar ID", preview)
        self.assertNotIn("Tool output says", preview)
        self.assertIn("discarded", self.ask("Discard routine draft"))
        self.rt.manual("main", "read", {"q": "fixture manual argument"})
        self.assertIn("own words", self.ask("Save that as my manual routine"))
        self.assertIn("no current routine draft", self.ask("Save this routine"))

    def test_replacement_expiry_cancel_and_delete(self):
        with patch("routines.time", return_value=100):
            self.ask("Teach my call prep routine to list commitments.")
            self.ask("Save this routine")
            self.assertIn("Replace", self.ask("Teach my call prep routine to plan the follow-up."))
        with patch("routines.time", return_value=1000):
            self.assertIn("no current", self.ask("Save this routine"))
        self.assertIn("list commitments.", self.ask("Show my call prep routine"))
        self.ask("Teach my call prep routine to suggest questions.")
        self.ask("Show my routines")
        self.assertIn("no current", self.ask("Save this routine"))
        self.ask("Delete my call prep routine")
        self.assertIn("discarded", self.ask("Discard routine draft"))
        self.ask("Delete my call prep routine")
        self.assertIn("Deleted", self.ask("Confirm routine deletion"))
        self.assertIn("couldn’t find", self.ask("Run my call prep routine"))
        self.model.assert_not_called()

    def test_invocation_requires_fresh_exact_approval_and_continues_once(self):
        self.ask("Teach my follow up routine to prepare a message for the current subject.")
        self.ask("Save this routine")
        self.model.side_effect = [calls(("send", {"q": "synthetic message for Beta"})), answer("Done.")]
        pending = self.rt.turn("main", "Run my follow up routine for Beta")["pending"]
        self.assertEqual(pending["arguments"], {"q": "synthetic message for Beta"})
        self.assertFalse(self.registry.calls)
        fresh = AgentRuntime(self.db, model=self.model, registry=self.registry)
        self.assertEqual(fresh.decide("main", "stale", True)["pending"], pending)
        self.assertEqual(fresh.decide("main", pending["id"], True)["status"], "ready")
        fresh.decide("main", pending["id"], True)
        self.assertEqual(self.registry.calls, [("send", {"q": "synthetic message for Beta"})])
        context = [m for m in self.model.call_args.args[0] if m.get("tool_name") == "personal_context"]
        self.assertEqual(len(context), 1)

    def test_steps_select_the_named_local_note_only(self):
        self.ask("Save a meeting note called Agenda: Synthetic agenda points.")
        self.ask("Save a meeting note called Unrelated: Unrelated fixture details.")
        self.ask("Teach my agenda routine to summarize meeting note Agenda.")
        self.ask("Save this routine")
        self.ask("Use my agenda routine")
        messages, _ = self.model.call_args.args
        selected = json.loads(messages[-1]["content"])["tool_data"]
        self.assertEqual(selected["selected_notebook_entry"]["text"], "Synthetic agenda points.")
        self.assertNotIn("Unrelated fixture details", str(messages))

    def test_no_model_voice_checklist_and_legacy_history(self):
        with patch.dict(os.environ, {}, clear=True):
            self.rt = AgentRuntime(self.db, registry=self.registry)
            state = self.rt._load("main")
            state["history"].append({"role": "user", "content": "Old entry of unknown origin"})
            self.rt._save(state)
            self.assertIn("own words", self.ask("Save that as my old routine"))
            self.ask("Teach my call prep routine to give me three agenda questions.")
            self.ask("Save this routine")
            checklist = self.rt.voice("main", "Run my call prep routine")["spoken"]
        self.assertIn("give me three agenda questions.", checklist)
        self.assertIn("Ollama", checklist)
        self.assertFalse(self.registry.calls)

    def test_clarifications_keep_the_selected_note_and_exclude_other_conversations(self):
        self.ask("Save a meeting note called Agenda: Fixture agenda details.")
        self.ask("Teach my review routine to summarize meeting note Agenda.")
        self.ask("Save this routine")
        self.model.side_effect = [answer("Routine question: Which meeting?"), answer("ANSWER"),
                                  answer("Routine question: Which time?"), answer("Here is your brief.")]
        self.ask("Use my review routine")
        fresh = AgentRuntime(self.db, model=self.model, registry=self.registry)
        fresh.voice("main", "The Beta meeting")
        inputs = self.model.call_args.args[0]
        self.assertIn("Which meeting?", str(inputs))
        self.assertIn("Fixture agenda details.", inputs[-1]["content"])
        self.assertIn('"name":"review"', inputs[-1]["content"])
        self.assertNotIn("Teach my review routine", str(inputs))
        self.assertEqual(self.model.call_args_list[-2].args[1], [])
        fresh.turn("main", "For this routine, noon.")
        self.assertIn("The Beta meeting", str(self.model.call_args.args[0]))
        self.assertEqual(self.model.call_count, 4)
        self.model.side_effect = [answer("Which meeting?"), answer("NEW"), answer("Other topic.")]
        fresh.turn("main", "Use my review routine")
        fresh.turn("main", "Explain the seasons.")
        self.assertNotIn("selected_routine", str(self.model.call_args.args[0]))

    def test_plain_voice_confirmation_applies_to_each_new_draft(self):
        def say(text):
            return self.rt.voice("main", text)
        say("Teach my morning routine to read my agenda.")
        first = say("Save this routine")
        self.assertTrue(say("Save this routine")["duplicate"])
        self.ask("Teach my morning routine to list commitments.")
        replacement = say("Save this routine")
        self.assertFalse(replacement["duplicate"])
        self.assertNotEqual(replacement["request_id"], first["request_id"])
        self.assertIn("list commitments.", self.ask("Show my morning routine"))
        self.model.assert_not_called()

    def test_routing_failure_preserves_the_question_for_resume(self):
        self.ask("Teach my prep routine to pick two questions.")
        self.ask("Save this routine")
        self.model.side_effect = [answer("Which meeting?"), TimeoutError(), answer("unexpected"),
                                  answer("ANSWER"), answer("Here are two questions.")]
        self.ask("Run my prep routine")
        self.assertEqual(self.rt.turn("main", "The Beta review")["status"], "model_error")
        fresh = AgentRuntime(self.db, model=self.model, registry=self.registry)
        self.assertEqual(fresh.resume("main")["status"], "model_error")
        self.assertEqual(fresh.resume("main")["status"], "ready")
        inputs = self.model.call_args.args[0]
        self.assertIn("The Beta review", str(inputs))
        self.assertIn("pick two questions.", inputs[-1]["content"])
        self.assertFalse(self.registry.calls)
