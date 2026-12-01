from email import message_from_bytes
import json
from importlib.util import find_spec
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_runtime import AgentRuntime
from artifact_api import download, messages
import assistant_tools


class ArtifactsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.files = self.root / "files"
        self.files.mkdir()
        env = patch.dict(os.environ, {"DAYBOOK_FILES_DIR": str(self.files)})
        env.start()
        self.addCleanup(env.stop)
        self.runtime = AgentRuntime(self.root / "sessions.db")

    def test_restaurant_handoff_survives_reopen_without_model_supplied_links(self):
        from reservation_tools import execute
        query = {"query": "Noodles & tea", "city": "Test City", "date": "2030-01-02",
                 "time": "19:00", "party_size": 3}
        with patch.dict(os.environ, {"DAYBOOK_BOOKING_ENDPOINT": ""}):
            result = execute("search_restaurants", query)
        result["url"] = "https://untrusted.invalid/"
        text = json.dumps(result)
        receipt = {"role": "tool", "tool_name": "search_restaurants", "outcome": "handoff", "content": text}
        state = self.runtime._load("main")
        state["history"] = [{"role": "user", "content": "Find dinner."}, receipt, receipt,
                            {"role": "assistant", "content": "Finish the search on your phone."},
                            {"role": "user", "content": "Another question."}]
        self.runtime._save(state)
        reopened = AgentRuntime(self.root / "sessions.db").get("main")["messages"]
        self.assertEqual(reopened[1]["restaurant_searches"], [query])
        self.assertNotIn("untrusted.invalid", json.dumps(reopened))
        self.assertNotIn("restaurant_searches", reopened[-1])
        for bad in ({**receipt, "role": "assistant"}, {**receipt, "tool_name": "file_read"},
                    {**receipt, "outcome": "failed"}, {**receipt, "content": "{}"},
                    {**receipt, "content": json.dumps({**result, "status": "confirmed"})}):
            self.assertFalse(any("restaurant_searches" in item for item in messages([bad])))
        self.assertEqual(messages([receipt])[0]["restaurant_searches"], [query])

    def test_provider_search_results_keep_the_phone_handoff(self):
        query = {"query": "Fixture Bistro", "city": "Test City", "date": "2030-12-12",
                 "time": "18:30", "party_size": 2}
        for status, offers in (("available", [{"offer_id": "fixture-id"}]), ("no_availability", [])):
            with self.subTest(status=status):
                result = {"status": status, "offers": offers, "query": query}
                receipt = {"role": "tool", "tool_name": "search_restaurants", "outcome": "read",
                           "content": json.dumps(result)}
                visible = messages([receipt, {"role": "assistant", "content": "Check your dining options."}])
                self.assertEqual(visible[0]["restaurant_searches"], [query])

    def test_large_availability_receipt_keeps_complete_offers_and_its_search_card(self):
        from agent_runtime import MAX_RESULT
        query = {"query": "Noodles", "city": "Test City", "date": "2030-12-12",
                 "time": "18:30", "party_size": 2}
        offers = [{"offer_id": str(i), "terms": "Fixture cancellation terms. " * 18} for i in range(100)]
        state = {"history": []}
        self.runtime._tool_result(state, "search_restaurants",
                                  {"status": "available", "query": query, "offers": offers}, "read")
        content = state["history"][0]["content"]
        self.assertLessEqual(len(content), MAX_RESULT)
        stored = json.loads(content)
        self.assertTrue(stored["truncated"])
        self.assertEqual(stored["total_offers"], 100)
        self.assertTrue(0 < len(stored["offers"]) < 100)
        self.assertEqual(stored["offers"], offers[:len(stored["offers"])])
        self.assertEqual(messages(state["history"])[0]["restaurant_searches"], [query])

    def test_download_from_confirmed_create_only(self):
        args = {"path": "Notes.md", "content": "Coffee ☕\r\n"}
        response = self.runtime.manual("main", "file_create", args)
        self.assertFalse(any(m.get("artifacts") for m in response["messages"]))
        response = self.runtime.decide("main", response["pending"]["id"], True)
        artifact, = response["messages"][-1]["artifacts"]
        self.assertEqual(artifact["filename"], "Notes.md")
        self.assertEqual(download(self.runtime, "main", str(artifact["item"])), ("Notes.md",args["content"].encode()))
        with self.assertRaises(ValueError):
            download(self.runtime, "other", artifact["item"])
        dest = self.files / "Notes.md"
        dest.write_text("Other contents")
        with self.assertRaisesRegex(ValueError, "changed"):
            download(self.runtime, "main", artifact["item"])
        dest.unlink()
        os.symlink(self.root / "sessions.db",dest)
        with self.assertRaises(OSError):
            download(self.runtime, "main", artifact["item"])

    @unittest.skipUnless(find_spec("docx") and find_spec("openpyxl"), "Install office-requirements.txt")
    def test_download_office_outputs(self):
        for name, args in (
            ("docx_create", {"path": "Brief.docx", "title": "Brief", "paragraphs": ["Plan"]}),
            ("xlsx_create", {"path": "Plan.xlsx", "sheet": "Plan", "rows": [["Day"], ["Friday"]]}),
        ):
            with self.subTest(tool=name):
                pending = self.runtime.manual("main", name, args)["pending"]
                view = self.runtime.decide("main", pending["id"], True)
                item, = view["messages"][-1]["artifacts"]
                filename, contents = download(self.runtime, "main", item["item"])
                self.assertEqual(filename, args["path"])
                self.assertEqual(contents, (self.files / filename).read_bytes())

    def test_download_email_draft(self):
        args = {"to": "test@example.com", "subject": "Test", "body": "Draft only"}
        response = self.runtime.manual("main", "email_draft", args)
        item, = response["messages"][-1]["artifacts"]
        filename, content = download(self.runtime, "main", item["item"])
        self.assertEqual(filename,"message.eml")
        message = message_from_bytes(content)
        self.assertEqual(message["To"],args["to"])
        self.assertEqual(message["X-Unsent"],"1")

    def test_only_originating_tool_messages_generate_links(self):
        receipt=assistant_tools.execute("file_create", {"path":"output.txt","content":"hello"})
        text=json.dumps(receipt)
        base={"role":"tool","tool_name":"file_create","outcome":"completed","content":text}
        hist=[{"role":"user","content":text},{"role":"assistant","content":text},
              {**base,"tool_name":"file_read"},{**base,"outcome":"unavailable"},base,
              {"role":"assistant","content":"Here you go."},{"role":"user","content":"Next turn"},
              {"role":"assistant","content":"Ready."}]
        view=messages(hist)
        self.assertEqual([m["artifacts"] for m in view if "artifacts" in m],[[{"filename":"output.txt","item":4}]])
        state=self.runtime._load("main")
        state["history"]=hist
        self.runtime._save(state)
        for invalid in [-1,True,0,1,2,3,5,"../../output.txt","99999999999"]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                download(self.runtime,"main",invalid)

    def test_completed_file_remains_visible_during_pending_approval(self):
        receipt=assistant_tools.execute("file_create", {"path":"output.txt","content":"hello"})
        history=[{"role":"user","content":"Create two files."},
                 {"role":"tool","tool_name":"file_create","outcome":"completed","content":json.dumps(receipt)}]
        self.assertEqual(messages(history)[-1]["artifacts"],[{"item":1,"filename":"output.txt"}])
