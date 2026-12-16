"""Workday summaries use per-session records and synthetic calendars."""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from agent_runtime import AgentRuntime
import workday


class WorkdayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "assistant.sqlite3"
        settings = patch.dict(os.environ, {"DAYBOOK_DATA_DIR":tmp.name, "DAYBOOK_CONFIG_DIR":tmp.name,
                                                  "DAYBOOK_TIMEZONE":"America/Los_Angeles"})
        settings.start()
        self.addCleanup(settings.stop)
        self.model = Mock(side_effect=AssertionError("Unexpected model call"))
        self.rt = AgentRuntime(self.path, model=self.model)
        self.now = datetime(2030,12,2,10,5,20,tzinfo=ZoneInfo("America/Los_Angeles"))

    def test_recaps_from_voice_and_web_leave_approval_intact(self):
        self.rt.turn("main","Add a work task to buy fixture paper tomorrow")
        self.rt.follow.create("main","Choose the rehearsal date",goal=True)
        self.rt.follow.create("elsewhere","Other session",goal=True)
        state = self.rt._load("main")
        pending = {"name":"email_send","id":"practice-approval","arguments":{"subject":"Rehearsal date"}}
        state.update(status="approval_required",pending=pending)
        self.rt._save(state)
        voice = self.rt.voice("main","Jarvis, where were we?","resume-001")
        self.assertIn("Waiting for your approval",voice["spoken"])
        self.assertIn("Choose the rehearsal date",voice["spoken"])
        self.assertNotIn("Other session",voice["spoken"])
        fresh = AgentRuntime(self.path, model=self.model)
        self.assertTrue(fresh.voice("main","Jarvis, where were we?","resume-001")["duplicate"])
        web = fresh.turn("main","What did I finish?")
        self.assertIn("Added task: buy fixture paper",web["messages"][-1]["content"])
        self.assertNotIn("Rehearsal date",web["messages"][-1]["content"])
        self.assertEqual(web["pending"],pending)
        self.assertEqual(fresh._load("main")["history"],state["history"])
        self.model.assert_not_called()

    def test_no_unverified_completion_claims(self):
        def tool(outcome,receipt):
            return {"role":"tool","tool_name":"email_send","outcome":outcome,"content":json.dumps(receipt)}
        good = {"status":"accepted_by_smtp","subject":"A fixture"}
        self.assertIn("Mail server accepted",workday.completed(tool("completed",good)))
        large = {"history":[]}
        AgentRuntime._tool_result(large, "task_complete", {"status":"completed", "item":{"body":"x"*35000}}, "completed")
        self.assertEqual(workday.completed(large["history"][0]), "Completed action: task complete")
        for bad in [tool("failed",good),tool("completed",{"status":"uncertain"}),tool("draft",good),
                    {"role":"assistant","content":"I sent it."}]:
            self.assertIsNone(workday.completed(bad))

    def test_focus_and_meeting_use_same_available_calendars(self):
        start = self.now.replace(hour=10,minute=15,second=0).timestamp()
        sources = {"daybook":{"one":(start,start+30*60,False,"Design review")},
                   "google":{"two":(start+30*60,start+55*60,False,"Next meeting")}}
        state = self.rt._load("main")
        state["personal_entries"] = [{"kind":"meeting note","title":"Design review","text":"Check the battery estimate."},
                                     {"kind":"social draft","title":"Design review","text":"Unrelated draft"}]
        with patch("alert_calendar._read_sources",return_value=(sources,True,set())):
            focus = workday.brief(self.path,state,"Find me 30 minutes to focus",self.now)
            self.assertIn("11:10 AM to 11:40 AM",focus)
            prep = workday.brief(self.path,state,"Brief me for my next meeting",self.now)
            self.assertIn("Design review",prep)
            self.assertIn("Check the battery estimate",prep)
            self.assertNotIn("Unrelated",prep)
            sources["google"]["collision"]=(start,start+60,False,"Planning")
            self.assertIn("overlap",workday.brief(self.path,state,"Get me ready for my next meeting",self.now))
            sources["daybook"]["prior-away"]=(start-2*86400,start-86400,True,"Past all-day entry")
            self.assertIn("11:10 AM",workday.brief(self.path,state,"Find 30 minutes to focus",self.now))
            sources["daybook"]["away"]=(start-3600,start+86400,True,"Away")
            self.assertIn("couldn’t find",workday.brief(self.path,state,"Find 30 minutes of focus time",self.now))
        with patch("alert_calendar._read_sources",return_value=({},False,set())):
            self.assertIn("couldn’t verify",workday.brief(self.path,state,"Find 30 minutes of focus time",self.now))
        self.assertIsNone(workday.brief(self.path,state,"Find me 30 minutes to focus and email Alex",self.now))

    def test_planning_works_through_normal_conversation(self):
        with patch("alert_calendar._read_sources",return_value=({"daybook":{}},True,set())) as reads:
            view = self.rt.turn("main","Please find me 45 minutes to focus tomorrow.")
            self.assertIn("09:00 to 09:45",view["messages"][-1]["content"])
            self.assertIsNone(view["pending"])
            self.assertEqual(reads.call_args.args[2]-reads.call_args.args[1],timedelta(days=1))
            for duration in ["0", "1000", "9" * 4500]:
                invalid = self.rt.turn("main",f"Find me {duration} minutes to focus")
                self.assertIn("5 to 180",invalid["messages"][-1]["content"])
            self.assertEqual(reads.call_count,1)
        self.model.assert_not_called()

    def test_malformed_provider_config_prevents_free_time_claim(self):
        with patch("calendar_api.CONFIG",self.path.parent):
            for name in ["google-token.json", "apple.json"]:
                config = self.path.with_name(name)
                config.write_text("[]")
                try:
                    view = self.rt.turn("main","Brief me for my next meeting")
                    self.assertIn("couldn’t verify",view["messages"][-1]["content"])
                    self.assertEqual(view["status"], "ready")
                finally:
                    config.unlink()

    def test_slow_provider_releases_conversation_within_deadline(self):
        release = Event()
        finished = Event()
        def slow(*args):
            try:
                release.wait(3)
                return {}, False, set()
            finally:
                finished.set()
        try:
            with patch("workday._CALENDAR_TIMEOUT",0.02), patch("alert_calendar._read_sources",side_effect=slow):
                view=self.rt.turn("main","Find me 30 minutes to focus")
                self.assertFalse(finished.is_set())
                self.assertEqual(view["status"],"ready")
                self.assertIn("couldn’t verify",view["messages"][-1]["content"])
        finally:
            release.set()
            self.assertTrue(finished.wait(2))
