import io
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

    def test_invalid_configuration(self):
        for value in ("", "0", "NaN", "-1", "3601", "2.5"):
            with self.subTest(value=value), patch.dict(os.environ, {"DAYBOOK_OLLAMA_TIMEOUT_SECONDS": value}):
                with self.assertRaisesRegex(ValueError, "DAYBOOK_OLLAMA_TIMEOUT_SECONDS"):
                    model_timeout()
