import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

import artifact_api
import home_tools
import shopping
from agent_runtime import AgentRuntime
from voice_review import control


class Hub(BaseHTTPRequestHandler):
    def finish_json(self, data, status=200):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        self.server.calls.append(("GET", self.path, self.headers.get("Authorization")))
        entity = self.path.rsplit("/", 1)[-1]
        value = self.server.light if entity.startswith("light.") else "18"
        self.finish_json({"entity_id": entity, "state": value, "attributes": {"unit_of_measurement": "°C"}
                          if entity.startswith("sensor.") else {}})

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append(("POST", self.path, data, self.headers.get("Authorization")))
        if self.server.apply_change:
            self.server.light = self.path.split("_")[-1]
        self.finish_json([], self.server.post_status)

    def log_message(self, *args):
        pass


class HomeAndShoppingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.hub = ThreadingHTTPServer(("127.0.0.1", 0), Hub)
        self.hub.calls = []
        self.hub.light = "off"
        self.hub.apply_change = True
        self.hub.post_status = 200
        threading.Thread(target=self.hub.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.hub.server_close)
        self.addCleanup(self.hub.shutdown)
        self.origin = "http://127.0.0.1:" + str(self.hub.server_port)
        env = patch.dict(os.environ, {"HOME": tmp.name, "DAYBOOK_DATA_DIR": tmp.name, "DAYBOOK_HOME_URL": self.origin,
            "DAYBOOK_HOME_TOKEN": "fixture-token", "DAYBOOK_HOME_ENTITIES": "light.desk_lamp,sensor.office_temperature"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        config = patch("calendar_api.CONFIG", self.root / "config")
        config.start()
        self.addCleanup(config.stop)
        self.model = Mock(side_effect=AssertionError("Unexpected local model call"))
        self.runtime = AgentRuntime(self.root / "sessions", model=self.model)

    def test_local_fixture_receipt_and_exact_spoken_light_decision(self):
        state = self.runtime.turn("main", "Check the office temperature.")
        self.assertIn("18 °C", state["messages"][-1]["content"])
        self.assertEqual(self.hub.calls, [("GET", "/api/states/sensor.office_temperature", "Bearer fixture-token")])
        initial = self.runtime.turn("main", "Turn on the desk lamp.")
        self.assertEqual(initial["pending"]["arguments"], {"hub": self.origin, "entity": "light.desk_lamp", "state": "on"})
        self.assertFalse(control(self.runtime, "main", "Confirm Daybook zero")["accepted"])
        self.assertEqual(len(self.hub.calls), 1)
        readback = control(self.runtime, "main", "Review pending action")["spoken"]
        for detail in ("Turn on", "light.desk_lamp", self.origin):
            self.assertIn(detail, readback)
        digits = readback.split("say Confirm Daybook ")[1].split(".")[0]
        self.assertTrue(control(self.runtime, "main", "Confirm Daybook " + digits)["accepted"])
        # The phone may poll while voice is still executing.
        with self.runtime._lock("main", timeout=5):
            pass
        end = self.runtime.get("main")
        self.assertEqual(end["status"], "ready")
        self.assertIn("is on", end["messages"][-1]["content"])
        self.runtime.decide("main", initial["pending"]["id"], True)
        self.assertEqual(self.hub.calls[1:], [("POST", "/api/services/light/turn_on", {"entity_id": "light.desk_lamp"},
                                             "Bearer fixture-token"), ("GET", "/api/states/light.desk_lamp", "Bearer fixture-token")])
        self.model.assert_not_called()

    def test_decline_changed_hub_and_removed_entity_never_dispatch(self):
        for sid, change in (("cancel", {}), ("hub", {"DAYBOOK_HOME_URL": self.origin + "0"}),
                            ("list", {"DAYBOOK_HOME_ENTITIES": "light.other"})):
            offer = self.runtime.turn(sid, "Turn the desk lamp off")["pending"]
            with patch.dict(os.environ, change):
                result = self.runtime.decide(sid, offer["id"], sid != "cancel")
            self.assertEqual(result["status"], "ready")
            self.assertEqual(self.hub.calls, [])

    def test_write_without_matching_readback_is_uncertain_and_never_replays(self):
        self.hub.apply_change = False
        offer = self.runtime.turn("main", "Turn on light.desk_lamp")["pending"]
        self.assertEqual(self.runtime.decide("main", offer["id"], True)["status"], "uncertain")
        self.runtime.decide("main", offer["id"], True)
        self.assertEqual([call[0] for call in self.hub.calls], ["POST", "GET"])

    def test_unconfigured_invalid_and_out_of_scope_devices(self):
        for settings in ({"DAYBOOK_HOME_TOKEN": ""}, {"DAYBOOK_HOME_ENTITIES": "lock.front"},
                         {"DAYBOOK_HOME_URL": "http://192.168.1.20"}, {"DAYBOOK_HOME_URL": "https://host:65536"},
                         {"DAYBOOK_HOME_URL": "https://user:secret@host"}, {"DAYBOOK_HOME_URL": "https://host/path"}):
            with patch.dict(os.environ, settings):
                self.assertEqual(home_tools.definitions(), [])
        with self.assertRaises(ValueError):
            home_tools.execute("home_set_light", {"entity": "sensor.office_temperature", "state": "off", "hub": self.origin})
        with patch.dict(os.environ, {"DAYBOOK_HOME_ENTITIES": "light.office,sensor.office"}):
            catalog = self.runtime._definitions()
            self.assertIsNone(home_tools.directed_call("Check the office", catalog))
            self.assertEqual(home_tools.directed_call("Check sensor.office", catalog)["arguments"]["entity"], "sensor.office")
        self.assertEqual(self.hub.calls, [])

    def test_amazon_handoff_is_local_persistent_and_preserves_preferences(self):
        result = self.runtime.turn("main", "Order two blue notebooks under $15 from Amazon.")
        last = result["messages"][-1]
        self.assertEqual(last["amazon_searches"], ["two blue notebooks under $15"])
        self.assertIn("choose an item", last["content"])
        self.assertEqual(AgentRuntime(self.runtime.path, model=self.model).get("main"), result)
        self.assertIsNone(shopping.directed_query("Search Amazon for pens, then check a sensor"))
        self.assertEqual(self.hub.calls, [])
        self.model.assert_not_called()

    def test_shopping_card_needs_authentic_tool_role_and_success_receipt(self):
        for role, outcome, data in (("assistant", "handoff", {"query": "notebooks", "status": "handoff"}),
                                  ("tool", "failed", {"query": "fake", "status": "handoff"}),
                                  ("tool", "handoff", []), ("tool", "handoff", {"status": "handoff", "query": "x"*301})):
            messages = artifact_api.messages([{"role": role, "outcome": outcome, "tool_name": shopping.NAME,
                                               "content": json.dumps(data)}])
            self.assertFalse(any("amazon_searches" in m for m in messages))

    def test_named_agent_requires_exact_prompt_and_destination(self):
        endpoint = "https://research.example.invalid/ask"
        config = [{"name": "app_research_desk", "description": "Draft research notes", "endpoint": endpoint,
                   "parameters": {"type": "object", "properties": {"prompt": {"type": "string"}},
                                  "required": ["prompt"], "additionalProperties": False}}]
        f = self.root / "agents.json"
        f.write_text(json.dumps(config))
        with patch.dict(os.environ, {"DAYBOOK_EXTENSIONS_FILE": str(f)}), patch("extensions._post") as send:
            send.return_value = {"answer": "Fixture notes."}
            pending = self.runtime.turn("main", "Ask my agent Research Desk to compare A and B")["pending"]
            self.assertEqual(pending["arguments"], {"prompt": "compare A and B", "destination": endpoint})
            send.assert_not_called()
            result = self.runtime.decide("main", pending["id"], True)
            self.assertIn("Fixture notes.", result["messages"][-1]["content"])
            self.runtime.decide("main", pending["id"], True)
            send.assert_called_once()
            request = send.call_args.args[0]
            self.assertEqual((request.full_url, json.loads(request.data)), (endpoint, {"prompt":"compare A and B"}))
            model_input = self.runtime._history_window(self.runtime._load("main")["history"], "now")
            self.assertEqual([m["role"] for m in model_input if "Fixture notes" in m["content"]], ["tool"])
        self.model.assert_not_called()

    def test_compound_model_turn_resumes_after_light_review_and_shows_shopping_card(self):
        def call(name, **args):
            return {"tool_calls": [{"function": {"name": name, "arguments": args}}]}
        self.model.side_effect = [
            call("home_read_state", hub=self.origin, entity="sensor.office_temperature"),
            call("home_set_light", hub=self.origin, entity="light.desk_lamp", state="on"),
            call(shopping.NAME, query="desk planner"), {"content": "I ordered the planner."}]
        with patch.dict(os.environ, {"DAYBOOK_OLLAMA_MODEL": "fixture"}):
            pending = self.runtime.turn("main", "Check the temperature, turn on my desk lamp, and find a desk planner.")["pending"]
            self.assertEqual(pending["name"], "home_set_light")
            self.assertEqual(len(self.hub.calls), 1)
            result = self.runtime.decide("main", pending["id"], True)
        self.assertEqual(result["messages"][-1]["amazon_searches"], ["desk planner"])
        self.assertNotIn("I ordered", result["messages"][-1]["content"])
        self.assertEqual(self.model.call_count, 4)
