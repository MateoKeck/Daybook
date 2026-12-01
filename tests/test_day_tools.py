import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import day_tools as tools


class DayToolsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"DAYBOOK_DATA_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        status = patch.object(tools.calendar_api, "status", return_value={"google": False, "apple": False})
        self.status = status.start()
        self.addCleanup(status.stop)
        self.store = tools.queue()
        self.rows = {"tasks": [{"id":"x","title":"Run","date":"2026-12-01","sample":True,"done":False,"extra":4},
                               {"id":"z","title":"Read","date":"2026-11-30","done":False}],
                     "events": [{"id":"e","title":"Meet","date":"2026-12-01","time":"18:30","endTime":"19:00","sample":True}],
                     "agents":["retained"],"sample":True}
        self.store.save_workspace({"version":0,"state":self.rows})

    def brief(self):
        return tools.execute("today_brief", {"date":"2026-12-01"})

    def test_brief_marks_samples_overdue_and_outage(self):
        self.status.return_value = {"google":True,"apple":False}
        with patch.object(tools.calendar_api, "list_events", side_effect=OSError()):
            result = self.brief()
        self.assertTrue(result["localEvents"][0]["sample"])
        self.assertTrue(result["sampleNotice"])
        self.assertEqual([x["id"] for x in result["tasks"]], ["z","x"])
        self.assertEqual(result["providerCalendars"], {"apple":{"status":"disconnected"},"google":{"status":"unavailable"}})

    def test_personal_brief_combines_calendars_deadlines_and_requested_day_forecast(self):
        day = "2026-12-01"
        self.rows["tasks"].extend([
            {"title": "Completed call", "date": day, "done": True},
            *[{"title": f"Reminder {i}", "date": day, "time": f"0{i}:00", "kind": "reminder"}
              for i in range(1, 7)]])
        self.rows["events"].append({"title": "Lunch", "date": day, "time": "12:00"})
        self.store.save_workspace({"version": 1, "state": self.rows})
        self.status.return_value = {"google": True, "apple": False}
        meeting = {"title": "Review", "start": day + "T10:00:00-08:00", "end": day + "T11:00:00-08:00",
                   "scope": "work", "etag": "test-version"}
        forecast = {"status": "available", "daily": [{"date": day, "high": 61}], "current": {"temperature": 50}}
        with patch.object(tools.calendar_api, "list_events", return_value=[meeting]), \
             patch.object(tools, "forecast", return_value=forecast) as lookup:
            report = tools.execute("today_brief", {"date": day, "briefing": True})
            detailed = self.brief()
        lookup.assert_called_once_with({"date": day})
        self.assertEqual(report["forecast"], {"status": "available", "daily": forecast["daily"]})
        self.assertEqual([r["title"] for r in report["overdue"]["items"]], ["Read"])
        self.assertEqual(report["dueToday"]["total"], 6)
        self.assertEqual([r["title"] for r in report["dueToday"]["items"]], [f"Reminder {i}" for i in range(1, 6)])
        self.assertEqual(report["agenda"]["daybook"]["items"], [{"title": "Lunch", "date": day, "time": "12:00"}])
        self.assertEqual(report["agenda"]["google"]["items"][0]["title"], "Review")
        self.assertNotIn("etag", report["agenda"]["google"]["items"][0])
        self.assertEqual(report["agenda"]["apple"], {"status": "disconnected"})
        self.assertEqual(detailed["workspaceVersion"], 2)
        self.assertIn("review_token", detailed["tasks"][0])
        self.assertEqual(self.store.workspace()["version"], 2)

    def test_brief_keeps_tasks_when_calendar_or_weather_is_unavailable(self):
        self.status.return_value = {"google": True, "apple": False}
        with patch.object(tools.calendar_api, "list_events", side_effect=OSError()), \
             patch.object(tools, "forecast", side_effect=ValueError("bad coordinates")):
            report = tools.execute("today_brief", {"date": "2026-12-01", "briefing": True})
        self.assertEqual(report["overdue"]["total"], 1)
        self.assertEqual(report["agenda"]["google"], {"status": "unavailable"})
        self.assertEqual(report["forecast"]["status"], "unavailable")
        self.assertEqual(report["dueToday"]["total"], 0)

    def test_reviewed_task_mutations_preserve_unrelated_fields(self):
        row = self.brief()["tasks"][1]
        pick = {"id":"x","expected_title":"Run","review_token":row["review_token"]}
        updated = tools.execute("task_reschedule", {**pick,"date":"2026-12-03","time":"11:30"})["item"]
        self.assertTrue(updated["sample"])
        self.assertEqual(updated["extra"], 4)
        self.assertEqual(tools.execute("task_complete",pick)["status"], "failed")
        pick["review_token"] = updated["review_token"]
        self.assertTrue(tools.execute("task_complete",pick)["item"]["done"])
        self.assertEqual(self.store.workspace()["state"]["agents"], ["retained"])

    def test_create_checks_version_and_gates_local_calendar_changes(self):
        for d in tools.definitions():
            if d["name"].startswith("local_event"):
                self.assertIs(d["requires_approval"], True)
        args = {"expected_version":1, "date":"2026-12-01", "time":"23:00","endTime":"00:00",
                "endDate":"2026-12-02","title":"Focus","scope":"Work"}
        item = tools.execute("local_event_create",args)["item"]
        self.assertEqual(item["lastDate"], "2026-12-01")
        self.assertFalse(item["sample"])
        self.assertEqual(tools.execute("local_event_create",args)["status"], "failed")
        self.assertEqual(len(self.store.workspace()["state"]["events"]), 2)

    def test_all_day_and_stale_event_review(self):
        item = tools.execute("local_event_create",{"expected_version":1,"title":"Away","date":"2026-12-01",
                                                  "allDay":True,"endDate":"2026-12-03"})["item"]
        args = {"id":item["id"],"expected_title":"Away","review_token":item["review_token"],"date":"2026-12-03"}
        moved = tools.execute("local_event_update",args)["item"]
        self.assertEqual(moved["lastDate"],"2026-12-04")
        self.assertEqual(moved["endDate"],"2026-12-05")
        self.assertEqual(tools.execute("local_event_update",args)["status"],"failed")

    def test_concurrent_save_does_not_overwrite(self):
        snapshot = self.store.workspace()
        self.store.workspace = lambda: snapshot
        competing = tools.queue().workspace()
        competing["state"]["agents"].append("concurrent")
        tools.queue().save_workspace(competing)
        with patch.object(tools, "queue", return_value=self.store):
            result = tools.execute("local_event_create", {"expected_version":1,"title":"Away",
                                                        "date":"2026-12-01","allDay":True})
        self.assertEqual(result["status"],"failed")
        self.assertEqual(tools.queue().workspace()["state"]["agents"],["retained","concurrent"])

    def test_weather_matches_requested_date_and_units(self):
        data = {"current":{"time":"2026-12-01T13:00","temperature_2m":60,"weather_code":2},
                "timezone":"America/Los_Angeles","daily":{"time":["2026-12-01","2026-12-02"],
                "temperature_2m_max":[65,66],"temperature_2m_min":[45,44],
                "precipitation_probability_max":[1,2],"weather_code":[0,3]}}
        opener = Mock()
        opener.open.return_value = io.BytesIO(json.dumps(data).encode())
        with patch.object(tools, "build_opener", return_value=opener):
            result = tools.execute("weather_forecast", {"date":"2026-12-02"})
        self.assertEqual(result["source"],"Open-Meteo")
        self.assertEqual(result["temperatureUnit"],"°F")
        self.assertEqual(result["daily"][0]["high"],66)
        self.assertEqual(result["daily"][0]["condition"],"Overcast")
        self.assertEqual(len(result["daily"]),1)
        request = opener.open.call_args.args[0]
        self.assertTrue(request.full_url.startswith("https://api.open-meteo.com/v1/forecast?"))
        self.assertEqual(opener.open.call_args.kwargs["timeout"],8)

    def test_forecast_unavailable_without_inventing_data(self):
        opener = Mock()
        opener.open.side_effect = TimeoutError()
        with patch.object(tools, "build_opener", return_value=opener):
            result = tools.execute("weather_forecast", {})
        self.assertEqual(result["status"],"unavailable")
        self.assertNotIn("current",result)


if __name__ == "__main__":
    unittest.main()
