"""Rehearse the five assistant requests against synthetic calendars, agents and time."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import agent_team
import assistant_providers
import assistant_records
from agent_runtime import AgentRuntime
from server import ActionQueue


class DailyAssistantTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "agent.sqlite3"
        self.start(
            patch.dict(
                os.environ,
                {
                    "HOME": temp.name,
                    "DAYBOOK_DATA_DIR": temp.name,
                    "DAYBOOK_CONFIG_DIR": temp.name,
                    "DAYBOOK_TIMEZONE": "America/Los_Angeles",
                },
                clear=True,
            )
        )
        self.start(patch("calendar_api.CONFIG", self.root / "config"))
        self.model = Mock(side_effect=AssertionError("Unexpected model call"))
        self.rt = AgentRuntime(self.path, model=self.model)
        self.zone = ZoneInfo("America/Los_Angeles")
        self.now = datetime(2035, 6, 4, 13, tzinfo=self.zone)
        self.start(patch("alert_calendar._clock", return_value=(self.now, self.zone)))
        self.start(patch("assistant_records.time", return_value=self.now.timestamp()))
        self.start(patch("daybook_alerts.time", return_value=self.now.timestamp()))

    def start(self, p):
        result = p.start()
        self.addCleanup(p.stop)
        return result

    def rows(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(sql).fetchall()

    @staticmethod
    def last(view):
        return view["messages"][-1]["content"]

    def accept(self, name, args):
        view = self.rt.manual("main", name, args)
        self.assertEqual(view["pending"]["arguments"], args)
        return self.rt.decide("main", view["pending"]["id"], True)

    def test_revise_around_commitments_without_writing_calendar(self):
        start = self.now.timestamp()
        calendar = {"google": {"fixed": (start + 3600, start + 5400, False, "Design review")}}
        args = {
            "finish_by": "2035-06-04T15:00:00-07:00",
            "priorities": [{"title": "errands", "minutes": 60}, {"title": "workout", "minutes": 45}],
        }
        self.model.side_effect = [
            {"tool_calls": [{"function": {"name": "replan_day", "arguments": args}}]},
            {"content": "Errands fit before the design review. The workout needs a different slot."},
            {
                "tool_calls": [
                    {
                        "function": {
                            "name": "replan_day",
                            "arguments": {**args, "priorities": args["priorities"][::-1]},
                        }
                    }
                ]
            },
            {"content": "Keep the workout at 1. Push the errands."},
        ]
        with patch("workday._calendar_snapshot", return_value=(calendar, True, set())):
            self.rt.turn("main", "My day just changed. Fit errands and a workout before three.")
            self.rt.turn("main", "Keep the workout, push the errands.")
        receipts = [json.loads(m["content"]) for m in self.rt._load("main")["history"] if m["role"] == "tool"]
        self.assertEqual([r["deferred"] for r in receipts], [["workout"], ["errands"]])
        self.assertTrue(
            all(r["status"] == "draft" and r["fixed"][0]["title"] == "Design review" for r in receipts)
        )
        self.assertEqual(receipts[1]["proposed"][0]["end"], "2035-06-04T13:45-07:00")
        self.assertFalse((self.root / "actions.sqlite3").exists())
        with patch("workday._calendar_snapshot", return_value=({}, False, set())):
            self.assertIn(
                "check all configured calendars", self.last(self.rt.manual("main", "replan_day", args))
            )

    def test_all_day_entry_is_visible_and_timed_commitment_still_blocks(self):
        now = self.now.timestamp()
        sources = {
            "apple": {
                "birthday": (now - 13 * 3600, now + 11 * 3600, True, "Fixture birthday"),
                "sync": (now, now + 1800, False, "Daily meeting"),
            }
        }
        args = {"finish_by": "2035-06-04T14:00-07:00", "priorities": [{"title": "walk", "minutes": 30}]}
        with patch("workday._calendar_snapshot", return_value=(sources, True, set())):
            view = self.rt.manual("main", "replan_day", args)
        self.assertIn("Fixture birthday", self.last(view))
        result = json.loads(self.rt._load("main")["history"][-2]["content"])
        self.assertEqual([e["all_day"] for e in result["fixed"]], [True, False])
        self.assertEqual(result["proposed"][0]["start"], "2035-06-04T13:30-07:00")

    def test_wake_phrase_preserves_recall_and_long_result_notice(self):
        model = self.model
        for question, expected in (
            ("Hey Jarvis, show my decisions", "No matching saved decisions"),
            ("Jarvis, what did I decide about the desk?", "No matching saved decisions"),
            ("Hey Jarvis, read my debrief for Atlas", "No saved debrief for Atlas"),
        ):
            self.assertIn(expected, self.last(self.rt.turn("main", question)))
        model.assert_not_called()
        state = {"history": []}
        AgentRuntime._tool_result(state, "recall_decisions", {"message": "x" * 45000}, "read")
        self.assertIn("\nOnly part", AgentRuntime._manual_reply(state["history"][0])["content"])

    def test_meeting_debrief_creates_only_owned_tasks_after_approval(self):
        args = {
            "meeting": "Fixture kickoff",
            "my_tasks": [{"title": "Draft agenda", "scope": "Work", "due": "2035-06-05"}],
            "commitments": ["Avery will confirm dates"],
            "waiting_on": ["Confirmed dates from Avery"],
            "email_draft": "Hi Avery,\nI’ll draft the agenda. Please confirm the dates.",
        }
        queue = ActionQueue(self.root / "actions.sqlite3")
        proposal = self.rt.manual("main", "save_meeting_debrief", args)["pending"]
        self.assertIsNone(queue.workspace()["state"])
        self.rt.decide("main", proposal["id"], False)
        self.assertIsNone(queue.workspace()["state"])
        reply = self.accept("save_meeting_debrief", args)
        self.assertIn("Unsent follow-up", self.last(reply))
        self.rt.decide("main", proposal["id"], True)
        self.assertEqual([t["title"] for t in queue.workspace()["state"]["tasks"]], ["Draft agenda"])
        self.rt = AgentRuntime(self.path, model=self.model)
        self.assertIn(
            args["email_draft"], self.last(self.rt.turn("main", "Show my debrief for Fixture kickoff"))
        )
        self.assertIn(
            "No saved debrief", self.last(self.rt.turn("other", "Show my debrief for Fixture kickoff"))
        )
        self.assertIn(
            "Use at most",
            self.last(self.accept("save_meeting_debrief", {**args, "waiting_on": ["Invalid"] * 13})),
        )
        self.assertEqual(queue.workspace()["version"], 1)
        self.assertEqual(queue.recent(), [])
        self.model.assert_not_called()

    def test_departure_uses_saved_buffer_and_fires_once_across_restart(self):
        trip = {"destination": "Fixture Bistro", "arrival_at": "2035-06-04T17:30-07:00", "travel_minutes": 35}
        self.assertIn("How many extra", self.last(self.rt.manual("main", "plan_departure", trip)))
        self.rt.turn("main", "Remember my travel buffer is 15 minutes")
        planned = self.last(self.rt.manual("main", "plan_departure", trip))
        self.assertIn("16:40", planned)
        self.assertIn("16:55", planned)
        args = {**trip, "buffer_minutes": 15}
        self.accept("schedule_departure_alert", args)
        self.accept("schedule_departure_alert", args)
        self.assertEqual(len(self.rows("SELECT id FROM daily_nudges")), 1)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO push_devices VALUES('fixture','{}')")
        due = self.rows("SELECT due FROM daily_nudges")[0][0]
        with patch("daybook_alerts.time", return_value=due):
            assistant_records.fire_due(self.path, due - 1)
            self.assertEqual(self.rows("SELECT id FROM push_queue"), [])
            assistant_records.fire_due(self.path, due)
            AgentRuntime(self.path, model=self.model)
            assistant_records.fire_due(self.path, due + 1)
        self.assertEqual(self.rows("SELECT status FROM daily_nudges"), [("fired",)])
        self.assertEqual(self.rows("SELECT expires FROM push_queue"), [(due + 50 * 60,)])
        self.assertIn(
            "Time to wrap up",
            self.rows("SELECT summary FROM alert_events WHERE source_key LIKE 'nudge:%'")[0][0],
        )

    def test_missed_departure_is_visible_without_a_push(self):
        trip = {
            "destination": "Fixture",
            "arrival_at": "2035-06-04T17:30-07:00",
            "travel_minutes": 35,
            "buffer_minutes": 5,
        }
        self.accept("schedule_departure_alert", trip)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO push_devices VALUES('fixture','{}')")
        assistant_records.fire_due(self.path, self.rows("SELECT expires FROM daily_nudges")[0][0])
        self.assertEqual(self.rows("SELECT status FROM daily_nudges"), [("missed",)])
        self.assertEqual(self.rows("SELECT id FROM push_queue"), [])

    def test_decisions_keep_reasons_revisits_and_session_ownership(self):
        args = {"topic": "Workspace", "choice": "Stay local", "reason": "Lower recurring cost"}
        self.accept("save_decision", {**args, "revisit_at": "2035-07-01T09:00-07:00"})
        self.accept("save_decision", {**args, "reason": "Also works offline"})
        self.assertIn("Also works offline", self.last(self.rt.turn("main", "What did I decide about space?")))
        self.assertIn("2035-07-01", self.last(self.rt.turn("main", "Show my decisions")))
        self.assertIn("No matching", self.last(self.rt.turn("other", "Show my decisions")))
        key = self.rows("SELECT id FROM daily_nudges")[0][0]
        self.assertIn(
            "no longer pending",
            self.last(self.accept("cancel_scheduled_nudge", {"id": key, "label": "Other"})),
        )
        self.accept("cancel_scheduled_nudge", {"id": key, "label": "Workspace"})
        self.assertNotIn("Revisit:", self.last(self.rt.turn("main", "Show my decisions")))
        self.assertIn("No pending", self.last(self.rt.turn("main", "Show my nudges")))

    def test_spoken_approval_includes_the_exact_trip_or_decision(self):
        from voice_review import action_details

        trip = {
            "destination": "Fixture",
            "arrival_at": "2035-06-04T17:30-07:00",
            "travel_minutes": 35,
            "buffer_minutes": 15,
        }
        spoken = action_details({"name": "schedule_departure_alert", "arguments": trip})
        for field in ("Fixture", "17:30", "16:55", "16:40", "35 minutes", "15 minutes"):
            self.assertIn(field, spoken)
        self.assertIsNone(
            action_details(
                {"name": "schedule_departure_alert", "arguments": {**trip, "buffer_minutes": None}}
            )
        )
        decision = {
            "topic": "Desk",
            "choice": "Keep it",
            "reason": "Fits",
            "revisit_at": "2035-07-01T07:00-07:00",
        }
        spoken = action_details({"name": "save_decision", "arguments": decision})
        for v in decision.values():
            self.assertIn(v, spoken)
        self.assertIsNone(
            action_details({"name": "save_decision", "arguments": {**decision, "reason": "x" * 520}})
        )

    def team(self):
        os.environ.update(
            DAYBOOK_ANTHROPIC_API_KEY="fixture",
            DAYBOOK_ANTHROPIC_MODEL="fixture-claude",
            DAYBOOK_OPENAI_API_KEY="fixture",
            DAYBOOK_OPENAI_MODEL="fixture-openai",
        )
        return self.rt.turn("main", "Coordinate agents: Claude: Suggest a route | ChatGPT: Compare timings")

    def test_team_reviews_each_prompt_and_attributes_actual_receipts(self):
        transport = self.start(patch("assistant_providers.build_opener")).return_value.open
        first = self.team()["pending"]
        self.assertEqual((first["name"], first["arguments"]["prompt"]), ("ask_claude", "Suggest a route"))
        transport.assert_not_called()
        data = {"content": [{"type": "text", "text": "Take the train."}], "stop_reason": "end_turn"}
        transport.side_effect = [
            io.BytesIO(json.dumps(data).encode()),
            io.BytesIO(
                json.dumps(
                    {
                        "status": "completed",
                        "output": [
                            {
                                "type": "message",
                                "role": "assistant",
                                "content": [{"type": "output_text", "text": "The bus arrives earlier."}],
                            }
                        ],
                    }
                ).encode()
            ),
        ]
        second = self.rt.decide("main", first["id"], True)["pending"]
        self.assertEqual(transport.call_count, 1)
        self.assertEqual(second["arguments"]["prompt"], "Compare timings")
        self.rt = AgentRuntime(self.path, model=self.model)
        self.assertEqual(self.rt.decide("main", first["id"], True)["pending"], second)
        self.model.side_effect = [{"content": "Claude suggests the train. ChatGPT favors the bus on timing."}]
        result = self.last(self.rt.decide("main", second["id"], True))
        self.assertIn("Claude: Take the train.", result)
        self.assertIn("ChatGPT: The bus arrives earlier.", result)
        self.assertIn("Comparison:", result)
        self.assertEqual(self.model.call_args.args[1], [])
        self.assertEqual(transport.call_count, 2)
        self.assertNotIn(b"Take the train", transport.call_args.args[0].data)

    def test_declines_remain_separate_and_uncertain_dispatch_stops(self):
        transport = self.start(patch("assistant_providers.build_opener")).return_value.open
        first = self.team()["pending"]
        second = self.rt.decide("main", first["id"], False)["pending"]
        result = self.last(self.rt.decide("main", second["id"], False))
        self.assertIn("Claude: no verified reply (declined)", result)
        self.assertIn("ChatGPT: no verified reply (declined)", result)
        transport.assert_not_called()
        first = self.team()["pending"]
        transport.side_effect = TimeoutError("fixture disconnect")
        stopped = self.rt.decide("main", first["id"], True)
        self.assertEqual(stopped["status"], "uncertain")
        self.assertIn("ChatGPT: no verified reply (skipped)", self.last(stopped))
        self.rt.get("main")
        self.assertEqual(transport.call_count, 1)

    def test_registered_agent_must_have_a_fixed_prompt_destination(self):
        tool = {
            "name": "app_research",
            "parameters": {
                "properties": {
                    "prompt": {"type": "string"},
                    "destination": {"enum": ["https://research.example.invalid/fixture"]},
                }
            },
        }
        catalog = {
            tool["name"]: tool,
            "app_unrelated": {"name": "app_unrelated", "parameters": {"properties": {}}},
        }
        self.assertEqual(set(agent_team.destinations(catalog)), {"my agent research"})
        with self.assertRaises(ValueError):
            agent_team.prepare([{"agent": "my agent research", "prompt": "Check it"}] * 2, catalog)
        self.assertIsNone(
            assistant_providers.directed_call("Ask Claude to draft and ask ChatGPT to critique", catalog)
        )
