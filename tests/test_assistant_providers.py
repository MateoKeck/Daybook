import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from time import monotonic, sleep
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import artifact_api
import assistant_providers as providers
from agent_runtime import AgentRuntime
from voice_review import action_details, control


class AssistantProvidersTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.start(patch.dict(os.environ, {"HOME": temp.name, "DAYBOOK_DATA_DIR": temp.name}, clear=True))
        self.start(patch("calendar_api.CONFIG", root / "config"))
        self.open = self.start(patch("assistant_providers.build_opener")).return_value.open
        self.open.side_effect = AssertionError("Unexpected provider call")
        self.model = Mock(side_effect=AssertionError("Addressed prompts do not need a local model"))
        self.runtime = AgentRuntime(root / "assistant.db", model=self.model)

    def start(self, context):
        mock = context.start()
        self.addCleanup(context.stop)
        return mock

    def configure(self, name):
        _, vendor, _ = providers.APIS[name]
        os.environ.update({f"DAYBOOK_{vendor}_API_KEY": "fixture-key", f"DAYBOOK_{vendor}_MODEL": "fixture-model"})

    def wait_for_voice(self, runtime, status):
        deadline = monotonic() + 5
        view = runtime.get("main")
        while view["status"] == "busy" and monotonic() < deadline:
            sleep(0.02)
            view = runtime.get("main")
        self.assertEqual(view["status"], status)
        return view

    def test_handoffs_survive_restart_and_repeated_dictation(self):
        for label in providers.DESTINATIONS:
            self.configure("ask_claude")
            text = f"Prepare for {label}: To be or not to be?"
            reply = self.runtime.voice("main", text, "fixture-" + label)
            self.assertTrue(reply["accepted"])
            self.assertTrue(self.runtime.voice("main", text, "fixture-" + label)["duplicate"])
            restored = self.wait_for_voice(AgentRuntime(self.runtime.path, model=self.model), "ready")
            self.assertEqual(restored["messages"][-1]["assistant_handoffs"],
                             [{"assistant": label, "prompt": "To be or not to be?"}])
        self.assertEqual(len(restored["messages"]), 6)
        self.model.assert_not_called()
        self.open.assert_not_called()

    def test_only_addressed_prompts_route_and_incomplete_config_falls_back(self):
        os.environ["DAYBOOK_OPENAI_API_KEY"] = "fixture"
        catalog = self.runtime._definitions()
        self.assertNotIn("ask_openai", catalog)
        self.assertIsNone(providers.directed_call("Should I ask ChatGPT to help?", catalog))
        self.assertIsNone(providers.directed_call("Ask Claude:", catalog))
        proposal = self.runtime.turn("main", "Ask ChatGPT to compare two ideas")
        self.assertEqual(proposal["messages"][-1]["assistant_handoffs"][0]["prompt"], "compare two ideas")
        self.open.assert_not_called()

    def test_apis_send_only_exact_approved_text_and_return_answer_once(self):
        for name, (label, _, url) in providers.APIS.items():
            with self.subTest(name=name):
                self.configure(name)
                self.runtime.turn(label, "Prepare for Muse: private synthetic context")
                result = self.runtime.turn(label, f"Ask {label}: Give three ideas.")
                pending = result["pending"]
                self.assertEqual((pending["name"], pending["arguments"]),
                                 (name, {"model": "fixture-model", "prompt": "Give three ideas."}))
                self.assertEqual(self.runtime.decide(label, "stale-id", True)["pending"], pending)
                self.open.assert_not_called()
                detail = action_details(pending)
                self.assertIn("may be billed", detail)
                self.assertIn("fixture-model", detail)
                self.assertIn("Give three ideas.", detail)
                data = ({"content": [{"type": "text", "text": "Fixture answer."}], "stop_reason": "end_turn"}
                        if name == "ask_claude" else {"status": "completed", "output": [{"type": "message",
                        "role": "assistant", "content": [{"type": "output_text", "text": "Fixture answer."}]}]})
                self.open.side_effect = [io.BytesIO(json.dumps(data).encode())]
                end = self.runtime.decide(label, pending["id"], True)
                display_name = "Anthropic" if name == "ask_claude" else "OpenAI"
                self.assertIn(f"{display_name} (fixture-model)", end["messages"][-1]["content"])
                self.assertIn("Fixture answer.", end["messages"][-1]["content"])
                model_input = self.runtime._history_window(self.runtime._load(label)["history"], "fixture time")
                self.assertEqual([m["role"] for m in model_input if "Fixture answer." in m["content"]], ["tool"])
                self.assertNotIn("provider_display", model_input[-1])
                self.runtime.decide(label, pending["id"], True)
                self.open.assert_called_once()
                request = self.open.call_args.args[0]
                self.assertEqual(request.full_url, url)
                body = json.loads(request.data)
                if name == "ask_claude":
                    self.assertEqual(request.get_header("X-api-key"), "fixture-key")
                    self.assertEqual(body, {"model": "fixture-model", "max_tokens": 1024,
                                            "messages": [{"role": "user", "content": "Give three ideas."}]})
                else:
                    self.assertEqual(request.get_header("Authorization"), "Bearer fixture-key")
                    self.assertEqual(body, {"model": "fixture-model", "input": "Give three ideas.",
                                            "max_output_tokens": 1024, "store": False})
                self.open.reset_mock()
        self.model.assert_not_called()

    def test_cancel_model_change_and_long_spoken_review(self):
        self.configure("ask_openai")
        pending = self.runtime.turn("main", "Ask ChatGPT: Collect ideas")["pending"]
        self.assertIn("OpenAI", control(self.runtime, "main", "Review pending action")["spoken"])
        self.assertIn("Kept", self.runtime.decide("main", pending["id"], False)["messages"][-1]["content"])
        pending = self.runtime.turn("main", "Ask ChatGPT: " + "x" * 600)["pending"]
        self.assertIsNone(action_details(pending))
        self.assertIsNone(action_details(dict(pending, arguments={"model": "fixture", "prompt": "a\nb"})))
        os.environ["DAYBOOK_OPENAI_MODEL"] = "different-model"
        self.runtime.decide("main", pending["id"], True)
        self.open.assert_not_called()

    def test_spoken_confirmation_returns_provider_answer_to_phone_once(self):
        self.configure("ask_claude")
        first = self.runtime.voice("main", "Ask Claude to name a fictional project", "fixture-spoken")
        self.assertTrue(first["accepted"])
        self.wait_for_voice(self.runtime, "approval_required")
        review = control(self.runtime, "main", "Review pending action")["spoken"]
        self.assertIn("name a fictional project", review)
        digits = review.split("say Confirm Daybook ", 1)[1].split(".", 1)[0]
        self.open.assert_not_called()
        self.open.side_effect = [io.BytesIO(b'{"content":[{"type":"text","text":"Fictional Atlas"}],"stop_reason":"end_turn"}')]
        confirmation = "Confirm Daybook " + digits
        self.assertTrue(control(self.runtime, "main", confirmation)["accepted"])
        self.wait_for_voice(self.runtime, "ready")
        self.assertFalse(control(self.runtime, "main", confirmation)["accepted"])
        self.assertIn("Fictional Atlas", control(self.runtime, "main", "Daybook update")["spoken"])
        self.assertIn("Fictional Atlas", self.runtime.get("main")["messages"][-1]["content"])
        self.open.assert_called_once()
        self.model.assert_not_called()

    def test_uncertain_request_does_not_repeat_and_rejected_request_explains_itself(self):
        self.configure("ask_openai")
        for sid, error in (("timeout", TimeoutError()), ("quota", HTTPError("https://example.invalid", 429, "", {}, None))):
            pending = self.runtime.turn(sid, "Ask ChatGPT: Suggest a title.")["pending"]
            self.open.side_effect = error
            result = self.runtime.decide(sid, pending["id"], True)
            if sid == "timeout":
                self.assertEqual(result["status"], "uncertain")
            else:
                self.assertIn("HTTP 429", result["messages"][-1]["content"])
            self.runtime.decide(sid, pending["id"], True)
            self.open.assert_called_once()
            self.open.reset_mock()

    def test_corrupt_or_untrusted_handoff_receipts_are_ignored(self):
        for content in ('[1]', '{', '{"status":"handoff","assistant":"untrusted","prompt":"Hi"}'):
            result = artifact_api.messages([{"role": "tool", "tool_name": "prepare_assistant_handoff",
                                             "outcome": "handoff", "content": content}])
            self.assertEqual(result, [])
