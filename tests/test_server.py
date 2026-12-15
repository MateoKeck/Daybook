"""Integration checks for confirmation, deduplication, validation and read isolation."""
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server


class CompanionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.http.queue = server.ActionQueue(Path(self.tmp.name) / "queue.sqlite3")
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.api = Mock()
        self.api.connections.return_value = [{"id": key, "name": value, "connected": True}
                                             for key, value in server.PROVIDERS.items()]
        self.api.apply_action.return_value = {"id": "provider-event-1"}
        patcher = patch.object(server, "calendar_module", return_value=self.api)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.details = {"operation": "create", "calendar": "google", "title": "Workout",
                        "start": "2026-12-01T09:30:00-08:00", "end": "2026-12-01T10:30:00-08:00"}

    def call(self, path, body=None, extra=None, method=None):
        headers = {"Content-Type": "application/json", **(extra or {})}
        with_connection = http.client.HTTPConnection("127.0.0.1", self.http.server_port)
        try:
            with_connection.request(method or ("GET" if body is None else "POST"), path,
                                    None if body is None else json.dumps(body), headers)
            response = with_connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            with_connection.close()

    def test_concurrent_confirmation_executes_once(self):
        _, proposed = self.call("/api/actions", self.details)
        self.api.apply_action.assert_not_called()
        path = f"/api/actions/{proposed['id']}/confirm"
        with ThreadPoolExecutor(4) as pool:
            attempts = list(pool.map(lambda _: self.call(path, {}), range(4)))
        self.assertTrue(all(code == 200 for code, _ in attempts))
        self.api.apply_action.assert_called_once_with({**proposed["action"], "requestId": proposed["id"]})
        self.assertEqual(self.call(path, {})[1]["status"], "completed")

    def test_preauthorization_is_scope_bound_and_retryable(self):
        body = {**self.details, "preauthorized": True, "requestId": "calendar-change-1"}
        for _ in range(2):
            self.assertEqual(self.call("/api/actions", body)[1]["status"], "completed")
        self.assertEqual(self.call("/api/actions", {**body, "title": "Changed"})[0], 409)
        self.api.apply_action.assert_called_once()

    def test_cancel_and_no_edits_while_confirming(self):
        _, item = self.call("/api/actions", self.details)
        path = "/api/actions/" + item["id"]
        self.assertEqual(self.call(path + "/confirm", {"title": "Changed"})[0], 400)
        self.assertEqual(self.call(path + "/cancel", {})[1]["status"], "cancelled")
        self.assertEqual(self.call(path + "/confirm", {})[1]["status"], "cancelled")
        self.api.apply_action.assert_not_called()

    def test_uncertain_receipts_do_not_replay(self):
        self.api.apply_action.side_effect = TimeoutError("secret provider response")
        _, item = self.call("/api/actions", {**self.details, "preauthorized": True})
        self.assertEqual(item["status"], "uncertain")
        self.assertNotIn("secret", json.dumps(item))
        self.call(f"/api/actions/{item['id']}/confirm", {})
        self.api.apply_action.assert_called_once()

    def test_stale_calendar_revision_has_a_definite_cancelled_receipt(self):
        self.api.apply_action.side_effect = server.CalendarReviewRequired("Review the current iCloud event.")
        _, row = self.call("/api/actions", self.details)
        _, receipt = self.call("/api/actions/" + row["id"] + "/confirm", {})
        self.assertEqual(receipt["status"], "cancelled")
        self.assertIn("Review the current", receipt["receipt"]["message"])

    def test_invalid_input_and_origin(self):
        for change in [{"start": "2026-12-01T09:30"}, {"end": self.details["start"]},
                       {"allDay": "true"}, {"operation": "payment"}]:
            self.assertEqual(self.call("/api/actions", {**self.details, **change})[0], 400)
        for headers in [{"Origin": "https://unrelated.example"}, {"Host": "unrelated.example"},
                        {"Content-Type": "text/plain"}]:
            self.assertEqual(self.call("/api/actions", self.details, headers)[0], 403)
        self.api.apply_action.assert_not_called()

    def test_partial_calendar_outage(self):
        self.api.list_events.side_effect = [[{"start": "2026-12-01", "title": "All-day"}], IOError("private")]
        code, result = self.call("/api/events?start=2026-12-01&end=2026-12-02")
        self.assertEqual(code, 200)
        self.assertEqual(len(result["events"]), 1)
        self.assertEqual(len(result["errors"]), 1)
        self.assertNotIn("private", json.dumps(result))

    def test_workspace_concurrent_saves_preserve_winner(self):
        path = "/api/workspace"
        self.assertEqual(self.call(path), (200, {"version": 0, "state": None}))
        def save(label):
            return self.call(path, {"version": 0, "state": {"label": label}}, method="PUT")
        with ThreadPoolExecutor(2) as pool:
            responses = sorted(pool.map(save, ["first", "second"]))
        success, conflict = responses
        self.assertEqual((success[0], conflict[0]), (200, 409))
        self.assertEqual(conflict[1]["state"], success[1]["state"])
        self.assertEqual(self.call(path), success)
        self.assertEqual(success[1]["version"], 1)

    def test_tailnet_identity_and_origin(self):
        host = "daybook.example.ts.net"
        remote = {"Host": host, "Origin": "https://" + host, "Tailscale-User-Login": "owner@example.com"}
        path = "/api/workspace"
        with patch.dict(server.os.environ, {"DAYBOOK_PUBLIC_HOST": host, "DAYBOOK_TAILSCALE_LOGIN": "owner@example.com"}):
            self.assertEqual(self.call(path, extra=remote)[0], 200)
            self.assertEqual(self.call(path, extra={**remote, "Tailscale-User-Login": "other@example.com"})[0], 403)
            self.assertEqual(self.call(path, extra={**remote, "Origin": "https://unrelated.example"})[0], 403)
            self.assertEqual(self.call(path, extra={"X-Forwarded-Host": host})[0], 403)
            self.assertEqual(self.call(path, extra={"Host": host})[0], 403)
            self.assertEqual(self.call(path)[0], 200)

    def test_queue_survives_restart(self):
        _, item = self.call("/api/actions", self.details)
        queue = server.ActionQueue(Path(self.tmp.name) / "queue.sqlite3")
        self.assertEqual(queue.get(item["id"]), item)


if __name__ == "__main__":
    unittest.main()
