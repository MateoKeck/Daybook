import io
import json
import os
import unittest
from unittest.mock import patch

from agent_runtime import model_timeout, ollama


class ModelTimeoutTests(unittest.TestCase):
    def test_transport_receives_configured_or_default_timeout(self):
        for config, expected in (({}, 90), ({"DAYBOOK_OLLAMA_TIMEOUT_SECONDS": "360"}, 360)):
            with self.subTest(config=config), patch.dict(os.environ, {"DAYBOOK_OLLAMA_MODEL": "fixture", **config},
                                                       clear=True), patch("agent_runtime.build_opener") as opener:
                opener.return_value.open.return_value = io.BytesIO(b'{"message": {"content": "hello"}}')
                self.assertEqual(ollama([], [])["content"], "hello")
                self.assertEqual(opener.return_value.open.call_args.kwargs["timeout"], expected)

    def test_local_model_can_receive_only_available_tools(self):
        definitions = [{"name": "ready", "available": True, "description": "Available", "parameters": {}},
                       {"name": "offline", "available": False, "description": "Connect first", "parameters": {}},
                       {"name": "legacy", "description": "Legacy tool", "parameters": {}}]
        for setting, expected in (({}, ["ready", "offline", "legacy"]),
                                  ({"DAYBOOK_OLLAMA_AVAILABLE_TOOLS_ONLY": "0"}, ["ready", "offline", "legacy"]),
                                  ({"DAYBOOK_OLLAMA_AVAILABLE_TOOLS_ONLY": "1"}, ["ready", "legacy"])):
            with self.subTest(setting=setting), patch.dict(os.environ, {"DAYBOOK_OLLAMA_MODEL": "fixture", **setting},
                                                          clear=True), patch("agent_runtime.build_opener") as opener:
                opener.return_value.open.return_value = io.BytesIO(b'{"message": {"content": "hello"}}')
                ollama([], definitions)
                request = opener.return_value.open.call_args.args[0]
                tools = json.loads(request.data)["tools"]
                self.assertEqual([tool["function"]["name"] for tool in tools], expected)
                self.assertEqual(len(definitions), 3)

    def test_invalid_configuration(self):
        for value in ("", "0", "NaN", "-1", "3601", "2.5"):
            with self.subTest(value=value), patch.dict(os.environ, {"DAYBOOK_OLLAMA_TIMEOUT_SECONDS": value}):
                with self.assertRaisesRegex(ValueError, "DAYBOOK_OLLAMA_TIMEOUT_SECONDS"):
                    model_timeout()
