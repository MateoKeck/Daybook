"""Offline calendar observations. No account, OS calendar, or push service is used."""
from contextlib import closing
from datetime import datetime, timedelta
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import alert_calendar
from server import ActionQueue


class AlertsCalendarTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "assistant.sqlite3"
        self.workspace = ActionQueue(self.path.with_name("actions.sqlite3"))
        self.enter(patch.dict(os.environ, {"DAYBOOK_TIMEZONE": "America/Los_Angeles"}))
        self.providers = self.enter(patch("calendar_api.status", return_value={"google": True, "apple": False}))
        self.provider_events = self.enter(patch("calendar_api.list_events", return_value=[]))
        self.record = self.enter(patch("daybook_alerts.record"))
        self.now = datetime.fromisoformat("2040-05-01T07:00:00-07:00")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE alert_rules(sid TEXT PRIMARY KEY,lunch INTEGER,catchup INTEGER)")

    def enter(self, patcher):
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def enable(self, lunch, catchup, sid="main"):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO alert_rules VALUES(?,?,?)", (sid, lunch, catchup))

    def local_events(self, *events):
        self.workspace.save_workspace({"version": self.workspace.workspace()["version"], "state": {"events": events}})

    @staticmethod
    def meeting(key, start, end, day="2040-05-01", **flags):
        return dict(id=key, title=key, date=day, time=start, endTime=end, **flags)

    def scan(self, after=timedelta()):
        alert_calendar.scan(self.path, self.now + after)

    def test_first_baseline_window_rollover_and_optout_are_quiet(self):
        self.local_events(self.meeting("Fixture", "12:00", "12:30"),
                          self.meeting("Future", "12:00", "12:30", day="2040-05-08"))
        self.scan()
        self.providers.assert_not_called()
        self.enable(1, 1)
        self.scan()
        self.scan(timedelta(days=1))
        self.enable(0, 0)
        self.scan(timedelta(days=1))
        self.providers.assert_called()
        self.assertEqual(self.providers.call_count, 2)
        self.record.assert_not_called()

    def test_move_to_tomorrow_uses_other_calendars_and_survives_repeat_scans(self):
        # A 19:30 UTC event ends at 1 PM local. No suggestion can overlap it.
        self.provider_events.return_value = [dict(id="other", title="Block", start="2040-05-02T19:30:00Z",
                                                   end="2040-05-02T20:00:00Z")]
        self.enable(1, 0)
        self.enable(0, 1, "other-conversation")
        self.local_events(self.meeting("Fixture meeting", "16:00", "16:30"))
        self.scan()
        self.local_events(self.meeting("Fixture meeting", "12:00", "12:25", day="2040-05-02"),
                          self.meeting("Sample event", "13:00", "17:00", day="2040-05-02", sample=True))
        self.scan()
        self.scan()
        self.assertEqual(self.record.call_count, 2)
        reports = {args[1]: (args[3], kwargs["notify"]) for args, kwargs in self.record.call_args_list}
        lunch, push = reports["main"]
        self.assertTrue(push)
        self.assertIn("moved", lunch)
        self.assertIn("May 02", lunch)
        self.assertIn("01:00 PM", lunch)
        self.assertNotIn("Sample", lunch)
        digest, push = reports["other-conversation"]
        self.assertFalse(push)
        self.assertNotIn("lunch", digest)

    def test_provider_outage_never_suggests_a_free_slot_and_preserves_last_comparison(self):
        self.enable(1, 1)
        self.provider_events.return_value = [dict(id="p", title="Provider event", start="2040-05-01T17:00:00Z",
                                                 end="2040-05-01T17:30:00Z")]
        self.scan()
        self.provider_events.side_effect = OSError("fixture")
        self.local_events(self.meeting("New conflict", "11:50", "12:20"))
        self.scan()
        self.assertIn("couldn't verify", self.record.call_args.args[3])
        self.assertTrue(self.record.call_args.kwargs["notify"])
        self.provider_events.side_effect = None
        self.provider_events.return_value[0].update(start="2040-05-01T23:00:00Z", end="2040-05-01T23:30:00Z")
        self.scan()
        self.assertIn("Provider event moved", self.record.call_args.args[3])
        self.assertFalse(self.record.call_args.kwargs["notify"])
        self.assertEqual(self.record.call_count, 2)

    def test_fully_booked_day_prevents_suggestion_and_nonconflicts_stay_quiet(self):
        self.enable(1, 0)
        self.local_events(self.meeting("Away", "", "", allDay=True), self.meeting("Design", "11:30", "12:00"))
        self.scan()
        self.local_events(self.meeting("Away", "", "", allDay=True), self.meeting("Design", "12:00", "12:15"),
                          self.meeting("After lunch", "12:30", "12:45"))
        self.scan()
        self.assertEqual(self.record.call_count, 1)
        self.assertIn("no free half hour", self.record.call_args.args[3])

    def test_changes_during_optout_do_not_appear_on_reenable(self):
        self.enable(1, 0)
        self.scan()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE alert_rules SET lunch=0 WHERE sid='main'")
            db.execute("UPDATE alert_rules SET lunch=1 WHERE sid='main'")
        self.local_events(self.meeting("While away", "12:00", "12:25"))
        self.scan()
        self.record.assert_not_called()

    def test_failed_delivery_record_rolls_back_baseline_for_retry(self):
        self.enable(1, 0)
        self.scan()
        self.local_events(self.meeting("Retry", "12:00", "12:25"))
        self.record.side_effect = sqlite3.OperationalError("fixture")
        with self.assertRaises(sqlite3.OperationalError):
            self.scan()
        self.record.reset_mock()
        self.record.side_effect = None
        self.scan()
        self.scan()
        self.record.assert_called_once()
        self.assertIn("Retry was added", self.record.call_args.args[3])

    def offer(self):
        with closing(sqlite3.connect(self.path)) as db:
            return alert_calendar.latest_offer(db, "main")

    def make_offer(self):
        self.enable(1, 0)
        self.scan()
        self.local_events(self.meeting("Fixture review", "12:00", "12:40"))
        self.scan()
        return self.offer()

    def test_reviewed_offer_is_stable_across_scans_and_only_visible_to_its_session(self):
        self.assertIsNone(self.offer())
        first = self.make_offer()
        self.scan()
        self.assertEqual(self.offer(), first)
        reviewed = alert_calendar.review_offer(self.path, "main", first["id"], self.now)
        self.assertEqual(first, reviewed)
        self.assertEqual((reviewed["time"], reviewed["endTime"]), ("12:40", "13:10"))
        self.assertEqual(reviewed["start"], "2040-05-01T12:40:00-07:00")
        self.assertEqual(reviewed["date"], reviewed["endDate"])
        with self.assertRaises(ValueError):
            alert_calendar.review_offer(self.path, "other", first["id"], self.now)
        with self.assertRaises(ValueError):
            alert_calendar.review_offer(self.path, "main", first["id"], self.now + timedelta(hours=7))
        self.assertEqual(len(self.workspace.workspace()["state"]["events"]), 1)

    def test_offer_review_withdraws_for_reschedule_or_new_slot_conflict(self):
        offer = self.make_offer()
        self.provider_events.return_value = [dict(id="p", title="Slot taken", start="2040-05-01T20:00:00Z",
                                                 end="2040-05-01T20:30:00Z")]
        with self.assertRaisesRegex(ValueError, "calendar changed"):
            alert_calendar.review_offer(self.path, "main", offer["id"], self.now)
        self.scan()
        self.assertIsNone(self.offer())
        self.local_events(self.meeting("Fixture review", "12:05", "12:50"))
        self.scan()
        replacement = self.offer()
        self.assertNotEqual(offer["id"], replacement["id"])
        self.local_events(self.meeting("Fixture review", "11:00", "11:15"))
        with self.assertRaisesRegex(ValueError, "calendar changed"):
            alert_calendar.review_offer(self.path, "main", replacement["id"], self.now)
        self.scan()
        self.assertIsNone(self.offer())

    def test_disconnected_and_unavailable_sources_cannot_verify_offers(self):
        offer = self.make_offer()
        self.provider_events.side_effect = OSError("fixture")
        with self.assertRaisesRegex(ValueError, "verify"):
            alert_calendar.review_offer(self.path, "main", offer["id"], self.now)
        self.provider_events.side_effect = None
        self.providers.return_value["google"] = False
        with self.assertRaisesRegex(ValueError, "changed"):
            alert_calendar.review_offer(self.path, "main", offer["id"], self.now)
        self.scan()
        self.assertIsNone(self.offer())

    def test_withdrawing_lunch_rule_immediately_retires_offer_even_with_catchup_enabled(self):
        offer = self.make_offer()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE alert_rules SET lunch=0,catchup=1 WHERE sid='main'")
            db.execute("UPDATE alert_rules SET lunch=1 WHERE sid='main'")
        self.assertIsNone(self.offer())
        self.provider_events.reset_mock()
        with self.assertRaises(ValueError):
            alert_calendar.review_offer(self.path, "main", offer["id"], self.now)
        self.provider_events.assert_not_called()

    def test_disconnecting_and_reconnecting_skips_existing_private_events(self):
        self.enable(1, 1)
        self.scan()
        self.providers.return_value["google"] = False
        self.scan()
        self.providers.return_value["google"] = True
        self.provider_events.return_value = [dict(id="p", title="Unobserved", start="2040-05-01T19:00:00Z",
                                                 end="2040-05-01T19:30:00Z")]
        self.scan()
        self.record.assert_not_called()
