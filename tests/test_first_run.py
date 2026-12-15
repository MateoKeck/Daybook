from contextlib import redirect_stdout
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import first_run
import server


class Metadata(BaseHTTPRequestHandler):
    def respond(self, status, data):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        self.server.calls.append(self.path)
        self.respond(200, {"models": [{"name": name} for name in self.server.models]})

    def do_POST(self):
        self.server.calls.append(self.path)
        name = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"]
        self.respond(200 if name in self.server.models else 404, self.server.models.get(name, {}))

    def log_message(self, *args):
        pass


class FirstRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.start_patch(patch.dict(os.environ, {"HOME": str(self.root)}, clear=True))
        self.start_patch(patch("server.APP_HOME", self.root / "data"))
        self.start_patch(patch("calendar_api.CONFIG", self.root / "config"))
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Metadata)
        self.http.models = {"fixture:latest": {"capabilities": ["tools"]}}
        self.http.calls = []
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        real_connection = http.client.HTTPConnection
        def connect(host, port, timeout):
            self.assertEqual((host, port), ("127.0.0.1", 11434))
            return real_connection(host, self.http.server_port, timeout=timeout)
        self.start_patch(patch("first_run.http.client.HTTPConnection", side_effect=connect))

    def start_patch(self, context):
        obj = context.start()
        self.addCleanup(context.stop)
        return obj

    def command(self, *args):
        with patch.object(sys, "argv", ["server.py", *args]), redirect_stdout(io.StringIO()) as output:
            try:
                server.main()
            except SystemExit as exc:
                return exc.code, output.getvalue()
            return 0, output.getvalue()

    def test_check_lists_configured_options_without_writing_or_contacting_providers(self):
        os.environ.update(DAYBOOK_PUBLIC_HOST="mac.fixture.ts.net", DAYBOOK_TAILSCALE_LOGIN="private-owner",
                          DAYBOOK_SMTP_HOST="fixture.invalid", DAYBOOK_SMTP_FROM="sender@example.invalid",
                          DAYBOOK_SMTP_USER="fixture", DAYBOOK_SMTP_PASSWORD="fixture-secret")
        code, output = self.command("--check-setup")
        self.assertEqual(code, 0)
        self.assertIn("fixture:latest", output)
        self.assertIn("SMTP delivery: configured", output)
        self.assertIn("https://mac.fixture.ts.net/api/agent/voice", output)
        self.assertNotIn("private-owner", output)
        self.assertNotIn("fixture-secret", output)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(self.http.calls, ["/api/tags", "/api/show"])

    def test_optional_task_model_is_checked_without_blocking_regular_model(self):
        os.environ["DAYBOOK_OLLAMA_FAST_MODEL"] = "small"
        self.http.models["small"] = {"capabilities":["tools"]}
        code, output = self.command("--check-setup", "--model", "fixture:latest")
        self.assertEqual(code, 0)
        self.assertIn("Read-only task questions: small", output)
        self.http.models["small"]["remote_host"] = "example.invalid"
        code, output = self.command("--check-setup", "--model", "fixture:latest")
        self.assertEqual(code, 0)
        self.assertIn("Task questions will use the conversation model", output)
        self.assertNotIn("/api/chat", self.http.calls)

    def test_offline_ollama_still_reports_optional_connections(self):
        with patch("first_run.http.client.HTTPConnection") as connection:
            connection.return_value.request.side_effect = ConnectionRefusedError()
            code, output = self.command("--check-setup")
        self.assertEqual(code, 1)
        self.assertIn("start ollama serve", output)
        self.assertIn("Phone: local computer only", output)
        self.assertFalse((self.root / "data").exists())

    def test_calendar_settings_and_optional_packages(self):
        config = self.root / "config"
        config.mkdir()
        (config / "google-token.json").write_text('{"refresh_token":"synthetic-token"}')
        os.environ.update(DAYBOOK_APPLE_EMAIL="fixture@example.invalid", DAYBOOK_APPLE_PASSWORD="private-password",
                          DAYBOOK_APPLE_CALENDAR="Fixture")
        with patch("first_run.find_spec", side_effect=lambda name: name == "caldav"):
            code, output = self.command("--check-setup", "--model", "fixture:latest")
        self.assertEqual(code, 0)
        self.assertIn("Google Calendar: settings found", output)
        self.assertIn("Apple iCloud Calendar: configured", output)
        self.assertNotIn("synthetic-token", output)
        self.assertNotIn("private-password", output)

    def test_select_model_and_launch_on_loopback(self):
        self.http.models["another"] = {"capabilities": ["completion"]}
        with patch.object(sys.stdin, "isatty", return_value=True), patch("builtins.input", return_value="2"):
            with patch.object(server.ThreadingHTTPServer, "serve_forever", autospec=True) as serve:
                code, output = self.command("--setup", "--port", "0")
        self.assertEqual(code, 0)
        self.assertEqual(os.environ["DAYBOOK_OLLAMA_MODEL"], "fixture:latest")
        self.assertEqual(serve.call_args.args[0].server_address[0], "127.0.0.1")
        self.assertIn("Open Daybook at http://localhost:", output)
        self.assertTrue((self.root / "data" / "assistant.sqlite3").exists())

    def test_missing_unsupported_or_remote_model_does_not_launch(self):
        self.http.models.update(remote={"remote_model": "remote", "capabilities": ["tools"]}, embed={"capabilities": ["embedding"]})
        for name, reason in (("missing", "Model not found"), ("embed", "did not report tool support"), ("remote", "remote inference")):
            with self.subTest(name=name):
                code, output = self.command("--setup", "--model", name)
                self.assertEqual(code, 1)
                self.assertIn(reason, output)
        self.assertFalse((self.root / "data").exists())
        self.assertNotIn("/api/chat", self.http.calls)

    def test_no_guess_in_noninteractive_setup_and_invalid_phone_config(self):
        self.http.models["second"] = {"capabilities": ["tools"]}
        os.environ["DAYBOOK_PUBLIC_HOST"] = "https://invalid.example/path"
        with patch.object(sys.stdin, "isatty", return_value=False):
            code, output = self.command("--setup")
        self.assertEqual(code, 1)
        self.assertIn("--model NAME", output)
        self.assertIn("hostname only", output)
        self.assertNotIn("/api/show", self.http.calls)

    def test_plain_server_keeps_manual_default_without_probing_ollama(self):
        with patch.object(server.ThreadingHTTPServer, "serve_forever"):
            self.assertEqual(self.command("--port", "0")[0], 0)
        self.assertNotIn("DAYBOOK_OLLAMA_MODEL", os.environ)
        self.assertEqual(self.http.calls, [])
