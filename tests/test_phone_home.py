"""Optional browser rehearsal. All network traffic, speech, and events are fixtures."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import calendar_api

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

DIST = Path(__file__).resolve().parents[1] / "dist"
CHROME = os.environ.get("DAYBOOK_TEST_CHROMIUM")
EVENT = {"id": "fixture-event", "title": "Design sync", "date": "2030-12-02",
         "time": "10:00", "endTime": "10:30", "scope": "Work"}


class CalendarGuestTests(unittest.TestCase):
    def test_google_guest_details_only_for_the_requested_view(self):
        event = {"id": "example", "start": {"date": "2030-12-02"}, "end": {"date": "2030-12-03"},
                 "attendees": [{"self": True}, {"displayName": "Fixture Guest"}]}
        self.assertNotIn("invitees", calendar_api._google_event(event))
        self.assertEqual(calendar_api._google_event(event, include_invitees=True)["invitees"], ["Fixture Guest"])
        self.assertNotIn("invitees", calendar_api._google_event({**event, "attendeesOmitted": True}, include_invitees=True))

    @unittest.skipUnless(find_spec("caldav"), "Install calendar dependencies for the CalDAV reader rehearsal")
    def test_apple_version_is_private_stable_and_covers_the_complete_event(self):
        from caldav import Event
        from caldav.lib.error import NotFoundError

        ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Daybook//EN\r\nBEGIN:VEVENT\r\n"
               "UID:fixture\r\nDTSTART:20301202T180000Z\r\nDTEND:20301202T190000Z\r\nSUMMARY:Original\r\n"
               "LOCATION:Room A\r\nATTENDEE;CN=Guest One:mailto:guest@example.invalid\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        item = Event(url="https://fixture.invalid/calendar/fixture.ics", data=ics)
        original = calendar_api._apple_event(item.component)
        self.assertNotIn("invitees", original)
        self.assertEqual(original["etag"], calendar_api._apple_event(item.component, include_invitees=True)["etag"])
        with patch.object(calendar_api, "_apple_calendar") as calendar:
            cal = calendar.return_value.__enter__.return_value
            cal.event_by_uid.return_value = item
            for old, new in (("Room A", "Room B"), ("Guest One", "Guest Two")):
                cal.client.request.reset_mock()
                cal.client.request.return_value = SimpleNamespace(status=200, headers={"ETag":'"v1"'}, raw=ics.replace(old, new))
                with self.assertRaisesRegex(calendar_api.CalendarReviewRequired, "changed"):
                    calendar_api._apple_apply("update", original)
                self.assertEqual(cal.client.request.call_count, 1)
            cal.client.request.reset_mock()
            cal.event_by_uid.side_effect = NotFoundError()
            for operation in ("update", "delete"):
                with self.assertRaisesRegex(calendar_api.CalendarReviewRequired, "changed"):
                    calendar_api._apple_apply(operation, original)
            cal.client.request.assert_not_called()

    def test_apple_writes_without_a_reviewed_version_do_not_touch_a_provider(self):
        import agent_runtime
        import assistant_tools

        with patch.object(calendar_api, "status", return_value={"apple": True, "google": True}), \
                patch.object(assistant_tools, "_extra_modules", return_value=[]):
            definitions = assistant_tools.definitions()
        with patch.object(calendar_api, "_apple_calendar") as cal:
            for op in ("update", "delete"):
                tool = next(t for t in definitions if t["name"] == "calendar_" + op)
                args = {"id": "fixture", "calendar": "apple"}
                if op == "update":
                    args.update(title="Fixture", start="2030-12-02T14:00:00Z", end="2030-12-02T15:00:00Z")
                with self.assertRaisesRegex(ValueError, "etag"):
                    agent_runtime.validate_args(args, tool["parameters"])
                with self.assertRaises(calendar_api.CalendarReviewRequired):
                    calendar_api._apple_apply(op, args)
                agent_runtime.validate_args({**args, "calendar":"google"}, tool["parameters"])
            cal.assert_not_called()

    def test_concurrent_icloud_write_is_rejected_atomically_for_moves_and_deletes(self):
        for operation, method in (("update", "PUT"), ("delete", "DELETE")):
            with self.subTest(operation=operation), patch.object(calendar_api, "_apple_calendar") as calendar, patch.object(calendar_api, "_lookup_apple_event") as lookup:
                cal = calendar.return_value.__enter__.return_value
                item = lookup.return_value
                item.url = "https://fixture.invalid/calendar/meeting.ics"
                comp = MagicMock()
                comp.to_ical.return_value = b"fixture calendar"
                comp.get.side_effect = lambda key: "fixture" if key == "UID" else None
                item.icalendar_instance.walk.return_value = [comp]
                item.wire_data = b"fixture calendar with new time"
                fetch = SimpleNamespace(status=200, headers={"ETag":'"rev-1"'}, raw="fixture")
                cal.client.request.side_effect = [fetch, SimpleNamespace(status=412)]
                with self.assertRaisesRegex(calendar_api.CalendarReviewRequired, "event changed"):
                    calendar_api._apple_apply(operation, {"id":"fixture","title":"Fixture","etag":calendar_api._apple_version(comp),
                        "start":"2030-12-02T14:30:00-08:00","end":"2030-12-02T15:00:00-08:00"})
                reads, write = cal.client.request.call_args_list
                self.assertEqual(reads.args, (item.url, "GET"))
                self.assertEqual(write.args[:2], (item.url, method))
                self.assertEqual(write.kwargs["headers"]["If-Match"], '"rev-1"')
                item.save.assert_not_called()
                item.delete.assert_not_called()


@unittest.skipUnless(sync_playwright, "Install Playwright for the phone UI rehearsal")
class PhoneHomeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.driver = sync_playwright().start()
        cls.addClassCleanup(cls.driver.stop)
        executable = CHROME or cls.driver.chromium.executable_path
        if not Path(executable).is_file():
            raise unittest.SkipTest("Install Playwright Chromium or set DAYBOOK_TEST_CHROMIUM")
        cls.browser = cls.driver.chromium.launch(executable_path=executable)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.context = self.browser.new_context(viewport={"width": 390, "height": 844},
                                                timezone_id="America/Los_Angeles", locale="en-US")
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.page.set_default_timeout(3500)
        self.page.clock.set_fixed_time("2030-12-02T17:00:00Z")
        self.posts = []
        self.events = []
        self.connected = False
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.route("**/*", self.route)
        self.page.add_init_script("""
            window.SpeechRecognition=class {
              start(){window.fixtureVoice=this;}
              abort(){}
              stop(){this.onend?.();}
            };
            window.speakFixture=text=>window.fixtureVoice.onresult({resultIndex:0,
              results:[Object.assign([{transcript:text}],{isFinal:true})]});
        """)

    def route(self, route):
        from urllib.parse import urlsplit
        url = urlsplit(route.request.url)
        if url.netloc != "daybook.invalid":
            return route.fulfill(json={"current":{"temperature_2m":58,"weather_code":1},
                                      "daily":{"temperature_2m_max":[61],"temperature_2m_min":[52]}})
        if url.path == "/api/status":
            return route.fulfill(json={"connections": [{"id":"google","connected":self.connected}]})
        if url.path == "/api/events":
            return route.fulfill(json={"events": self.events,"errors":[]})
        if url.path == "/api/workspace":
            return route.fulfill(status=404, json={})
        if url.path == "/api/agent":
            return route.fulfill(json={"session_id":"main","messages":[],"status":"ready"})
        if url.path == "/api/actions" and route.request.method == "POST":
            self.posts.append(route.request.post_data_json)
            return route.fulfill(json={"id":"fixture-action","status":"completed"})
        if url.path.startswith("/api/"):
            return route.abort()
        return route.fulfill(path=DIST / (url.path.lstrip("/") or "index.html"))

    def test_isolated_practice_day_correction_reload_approval_and_restart(self):
        self.page.goto("https://daybook.invalid/#assistant")
        self.page.get_by_role("link",name="Take a test drive").click()
        requests = []
        self.page.on("request",lambda req: requests.append(req.url))
        self.page.get_by_role("button",name="Move to 11:00 AM").click()
        self.page.locator("#request").fill("Actually, make it 2 PM")
        self.page.get_by_role("button",name="Ask",exact=True).click()
        self.page.reload()
        self.page.get_by_role("button",name="Where were we?").click()
        self.assertIn("2:00 PM",self.page.locator("#notice").inner_text())
        self.assertEqual(self.page.locator("#meeting-time").inner_text(),"10:00–10:30 AM")
        self.page.get_by_role("button",name="Confirm practice move").click()
        self.assertIn("alex@example.invalid",self.page.locator("#details").inner_text())
        self.page.get_by_role("button",name="What did I finish?").click()
        self.assertIn("still a draft",self.page.locator("#notice").inner_text())
        self.page.get_by_role("button",name="Send practice email").click()
        self.page.reload()
        self.assertIn("Sent the practice email",self.page.locator("#details").inner_text())
        self.page.get_by_role("button",name="Start over").click()
        self.assertEqual(self.page.locator("#review-title").inner_text(),"Resolve the overlap")
        self.assertFalse(any("/api/" in url or "daybook.invalid/" not in url for url in requests))
        self.assertFalse(self.errors)

    def open_home(self, events):
        workspace = json.dumps({"sample":False,"events":events,"tasks":[],"agents":[]})
        self.page.add_init_script("localStorage.setItem('daybook.workspace.v1', " + json.dumps(workspace) + ");")
        self.page.goto("https://daybook.invalid/")
        self.page.get_by_text("Good morning.").wait_for()

    def press(self, label):
        self.page.get_by_role("button", name=label, exact=True).click()

    def say(self, text):
        self.press("Dictate")
        self.page.evaluate("t=>speakFixture(t)", text)

    def test_spoken_move_correction_and_single_approval(self):
        self.open_home([EVENT])
        self.page.get_by_role("button", name="Design sync", exact=False).click()
        self.say("Move this to two")
        self.page.get_by_text("2:00 PM – 2:30 PM", exact=True).wait_for()
        self.say("Actually, two-thirty")
        self.page.get_by_text("2:30 PM – 3:00 PM", exact=True).wait_for()
        self.assertEqual(self.page.get_by_text("2:00 PM – 2:30 PM", exact=True).count(), 0)
        self.assertEqual(self.page.evaluate("DB.state.events[0].time"), "10:00")
        self.assertEqual(self.page.evaluate("DB.state.assistantDrafts?.length || 0"), 0)
        self.press("Confirm move")
        self.page.get_by_text("Good morning.").wait_for()
        self.assertEqual(self.page.evaluate("DB.state.events[0].time"), "14:30")
        self.assertEqual(self.page.evaluate("DB.state.assistantDrafts.map(d=>d.status)"), ["completed"])
        self.assertEqual(self.posts, [])
        self.assertEqual(self.errors, [])

    def test_connected_preview_shows_invitees_and_invalidates_a_stale_correction(self):
        self.connected = True
        self.events = [{**EVENT,"calendar":"google","start":"2030-12-02T10:00:00-08:00",
                        "end":"2030-12-02T10:30:00-08:00","invitees":["Fixture Guest"],"etag":"fixture-v1"}]
        self.open_home([])
        self.page.get_by_role("button", name="Design sync", exact=False).click()
        self.page.get_by_text("Fixture Guest", exact=True).wait_for()
        self.page.get_by_role("textbox").fill("two")
        self.press("Preview move")
        self.page.get_by_role("textbox").fill("actually, 2:30 pm")
        self.assertEqual(self.page.get_by_role("button",name="Confirm move").count(), 0)
        self.press("Preview move")
        self.assertEqual(self.posts, [])
        self.press("Confirm move")
        self.page.get_by_text("Good morning.").wait_for()
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.posts[0]["start"], "2030-12-02T14:30:00-08:00")
        self.assertEqual(self.posts[0]["id"], EVENT["id"])
        self.assertEqual(self.posts[0]["etag"], "fixture-v1")
        self.assertEqual(self.errors, [])

    def test_home_voice_opens_shared_composer_and_sample_is_untouched_on_cancel(self):
        self.open_home([EVENT])
        self.press("Talk to Daybook")
        self.page.evaluate("speakFixture('Add a fixture task')")
        self.assertEqual(self.page.get_by_role("textbox").input_value(), "Add a fixture task")
        self.press("View Today")
        self.page.get_by_role("button", name="Design sync", exact=False).click()
        self.say("Move it to 3 PM")
        self.press("Back to Today")
        self.assertEqual(self.page.evaluate("DB.state.events[0].time"), "10:00")
        self.assertEqual(self.posts, [])
        self.assertEqual(self.errors, [])
